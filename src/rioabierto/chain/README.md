# Cadena y Consenso PoA · Rol 3

Implementación de la capa de cadena permisionada de RíoAbierto: serialización JSON canónica, firmas Ed25519, árbol de Merkle con pruebas de inclusión, almacenamiento local, consenso PoA por quórum con propositor rotativo y sincronización verificada (`ChainBackend`).

## Componentes principales (`src/rioabierto/chain/`)

| Módulo | Responsabilidad |
|---|---|
| `canonical.py` | Normalización JSON, serialización canónica UTF-8 y SHA-256 (`canonical_bytes`, `canonical_hash`) |
| `crypto.py` | Claves Ed25519 deterministas o aleatorias, firmado/verificación de lecturas y hashes de bloque |
| `merkle.py` | Árbol de Merkle con prefijos `0x00`/`0x01`, `compute_merkle_root`, `build_merkle_proof`, `verify_merkle_proof` |
| `genesis.py` | Construcción y validación del bloque génesis desde escenarios JSON (`build_seeded_network_keys`) |
| `validation_port.py` | Protocolo `SpatialValidator` para Rol 4 y `AcceptAllValidator` por defecto |
| `storage.py` | Persistencia local atómica en `chain.jsonl` por nodo |
| `ledger.py` | Verificación de bloques, regla de elección de cadena, `ChainBackend` y consultas para Rol 5 |
| `consensus.py` | Máquina de estados PoA (`ConsensusEngine`) sobre `Membership.broadcast` |

## Ejemplo rápido: génesis, firma y consenso

```bash
PYTHONPATH=src .venv/bin/python - <<'PY'
import json
from pathlib import Path
from rioabierto.chain import Ledger, build_seeded_network_keys, sign_reading

scenario = json.loads(Path("config/scenarios/base.json").read_text(encoding="utf-8"))
keypairs, genesis = build_seeded_network_keys(scenario, seed=42)
ledger = Ledger(genesis)

reading = {"station_id": "S0", "seq": 0, "timestamp": 0, "mn": 0.02, "cu": 0.005, "ph": 7.8}
signed = sign_reading(reading, keypairs["S0"][0])
print("Lectura aceptada:", ledger.add_reading(signed))
print("Quórum PoA:", ledger.quorum, "de", len(ledger.validators), "validadores")
PY
```

## Integración con Rol 4 (Validación espacial)

Inyecta una implementación de `SpatialValidator` al instanciar `Ledger(genesis, spatial_validator=tu_validador)`:

```python
def evaluate_block(
    self,
    genesis_header: dict,
    prior_blocks: tuple[ChainBlock, ...],
    candidate_readings: tuple[dict, ...],
) -> list[dict]:
    ...
```

- Debe devolver una entrada `{"station_id": str, "seq": int, "status": "ACCEPTED" | "FLAGGED", "rules": list[str], "retroactive": False}` por cada lectura en `candidate_readings` en el mismo orden.
- Los flags retroactivos sobre bloques anteriores llevan `"retroactive": True`, `"status": "FLAGGED"` y `"rules"` no vacía, ordenados por `(station_id, seq)` al final de la lista.

## Integración con Rol 5 (API HTTP y `verify.py`)

El `Ledger` y `ConsensusEngine` exponen los datos requeridos por los endpoints de la Sección 6:
- `ledger.get_stations()` → `GET /stations`
- `ledger.query_readings(station_id=..., from_ts=..., to_ts=...)` → `GET /readings`
- `ledger.get_reading_proof("<station_id>:<seq>")` → `GET /proof/<reading_id>`
- `ledger.get_headers(from_height=...)` → `GET /chain/headers`
- `consensus.get_status()` → `GET /status`

La prueba de `get_reading_proof` es autocontenida para `verify.py`: firma Ed25519 de la estación sobre `canonical_bytes(reading_sin_signature)`, hoja `SHA256(0x00 || canonical_bytes(reading))`, nodos internos `SHA256(0x01 || left || right)`, hash de cabecera `SHA256(canonical_bytes(header))` y al menos `floor(2V/3)+1` firmas Ed25519 válidas sobre `block_hash.encode("utf-8")`.

## Pruebas

Desde la raíz del repositorio:

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q tests/unit/chain tests/integration/
```
