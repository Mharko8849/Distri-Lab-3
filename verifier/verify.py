"""Verifica una lectura de RíoAbierto fuera de la red"""

import argparse
import json
import sys
from hashlib import sha256
from math import isfinite
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def read_number(text):
    number = float(text)
    if not isfinite(number):
        raise ValueError("El JSON contiene un número no finito")

    # Los nodos firman el cero decimal sin signo
    if number == 0:
        return 0.0
    return number


def read_object(pairs):
    obj = {}
    i = 0
    while i < len(pairs):
        name, value = pairs[i]
        if name in obj:
            raise ValueError("El JSON contiene campos repetidos")
        obj[name] = value
        i += 1
    return obj


def load_json(path):
    with path.open(encoding="utf-8") as file:
        return json.load(file, parse_float=read_number, parse_constant=read_number,
                         object_pairs_hook=read_object)


def canonical(data):
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return text.encode("utf-8")


def decode_hex(text, size):
    if not isinstance(text, str) or len(text) != 2 * size:
        raise ValueError("Longitud hexadecimal incorrecta")
    data = bytes.fromhex(text)
    if data.hex() != text:
        raise ValueError("Se esperaba hexadecimal en minúsculas")
    return data


def public_keys(entries, id_field):
    if not isinstance(entries, list) or not entries:
        raise ValueError("Registro vacío o inválido en el génesis")

    keys = {}
    seen = set()
    i = 0
    while i < len(entries):
        identity = entries[i][id_field]
        key = decode_hex(entries[i]["public_key"], 32)
        if not isinstance(identity, str) or not identity.strip() or identity in keys or key in seen:
            raise ValueError("Identidad inválida o clave repetida en el génesis")

        keys[identity] = Ed25519PublicKey.from_public_bytes(key)
        seen.add(key)
        i += 1
    return keys


def verify_reading(reading, reading_id, stations):
    if set(reading) != {"station_id", "seq", "timestamp", "mn", "cu", "ph", "signature"}:
        raise ValueError("Campos de lectura incorrectos")

    station = reading["station_id"]
    seq = reading["seq"]
    if station not in stations:
        raise ValueError("Estación no registrada")
    if type(seq) is not int or seq < 0 or reading_id != f"{station}:{seq}":
        raise ValueError("El identificador no corresponde a la lectura")

    # La firma se comprueba sin incluirla en el mensaje que firmó la estación
    unsigned = reading.copy()
    signature = decode_hex(unsigned.pop("signature"), 64)
    try:
        stations[station].verify(signature, canonical(unsigned))
    except InvalidSignature:
        raise ValueError("Firma de la estación inválida") from None


def verify_merkle(reading, path, root):
    if not isinstance(path, list):
        raise ValueError("Camino de Merkle inválido")

    # La hoja sí incluye la firma de la estación
    current = sha256(b"\x00" + canonical(reading)).digest()
    i = 0
    while i < len(path):
        step = path[i]
        if set(step) != {"position", "hash"}:
            raise ValueError("Paso de Merkle inválido")
        sibling = decode_hex(step["hash"], 32)

        if step["position"] == "left":
            current = sha256(b"\x01" + sibling + current).digest()
        elif step["position"] == "right":
            current = sha256(b"\x01" + current + sibling).digest()
        else:
            raise ValueError("Posición de Merkle inválida")
        i += 1

    if current.hex() != root:
        raise ValueError("La raíz de Merkle no coincide")


def verify_quorum(signatures, block_hash, validators):
    if not isinstance(signatures, list):
        raise ValueError("Lista de firmas inválida")

    votes = set()
    i = 0
    while i < len(signatures):
        vote = signatures[i]
        if set(vote) != {"validator_id", "signature"}:
            raise ValueError("Campos de voto incorrectos")
        identity = vote["validator_id"]
        if identity not in validators or identity in votes:
            raise ValueError("Validador no autorizado o repetido")

        signature = decode_hex(vote["signature"], 64)
        try:
            validators[identity].verify(signature, block_hash.encode("utf-8"))
        except InvalidSignature:
            raise ValueError("Firma de validador inválida") from None

        votes.add(identity)
        i += 1

    quorum = (2 * len(validators)) // 3 + 1
    if len(votes) < quorum:
        raise ValueError("Faltan firmas para alcanzar el quórum")


def verify_proof(proof, genesis):
    fields = {"reading_id", "reading", "merkle_proof", "header", "block_hash", "signatures", "genesis_header"}
    if not isinstance(proof, dict) or set(proof) != fields:
        raise ValueError("Campos de la prueba incorrectos")

    # Las claves salen del archivo de confianza que guardamos al iniciar la red
    if type(genesis["height"]) is not int or genesis["height"] != 0:
        raise ValueError("Se esperaba la cabecera del génesis")
    if canonical(proof["genesis_header"]) != canonical(genesis):
        raise ValueError("El génesis recibido no coincide con el de confianza")

    stations = public_keys(genesis["stations"], "station_id")
    validators = public_keys(genesis["validators"], "validator_id")
    verify_reading(proof["reading"], proof["reading_id"], stations)

    header = proof["header"]
    if type(header["height"]) is not int or header["height"] < 1:
        raise ValueError("Altura de bloque inválida")
    verify_merkle(proof["reading"], proof["merkle_proof"], header["merkle_root"])

    block_hash = sha256(canonical(header)).hexdigest()
    if block_hash != proof["block_hash"]:
        raise ValueError("El hash de la cabecera no coincide")

    verify_quorum(proof["signatures"], block_hash, validators)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proof", type=Path, help="Archivo JSON de la prueba de inclusión")
    parser.add_argument("--genesis", required=True, type=Path, help="Cabecera del génesis de confianza")
    args = parser.parse_args()

    try:
        genesis = load_json(args.genesis)
        proof = load_json(args.proof)
        verify_proof(proof, genesis)
    except OSError as error:
        print(f"No se pudo leer el archivo: {error}", file=sys.stderr)
        return 2
    except ValueError as error:
        print(f"Prueba inválida: {error}", file=sys.stderr)
        return 1
    except (KeyError, TypeError, RecursionError):
        print("Prueba inválida: estructura JSON incorrecta", file=sys.stderr)
        return 1

    print(f"Prueba válida: {proof['reading_id']} en el bloque {proof['header']['height']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
