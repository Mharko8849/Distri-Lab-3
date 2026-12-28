# Cadena y Consenso PoA · Rol 3

Implementación de la capa de cadena permisionada de RíoAbierto: serialización JSON canónica, firmas Ed25519, árbol de Merkle con pruebas de inclusión, almacenamiento local atómico, consenso PoA por quórum con propositor rotativo y sincronización verificada (`ChainBackend`).

## Componentes principales (`src/rioabierto/chain/`)

| Módulo | Responsabilidad |
|---|---|
| `canonical.py` | Normalización JSON (`-0.0 → 0.0`, rechazo de `NaN`/`Inf`), serialización canónica UTF-8 y `SHA-256` |
| `crypto.py` | Claves Ed25519 deterministas o aleatorias, firmado/verificación de lecturas y hashes de bloque |
| `merkle.py` | Árbol de Merkle con prefijos `0x00`/`0x01`, `compute_merkle_root`, `build_merkle_proof`, `verify_merkle_proof` |
| `models.py` | Identificadores de lectura (`<station_id>:<seq>`), orden canónico, quórum `floor(2V/3)+1` y rotación `(h+r) mod V` |
| `genesis.py` | Construcción y validación del bloque génesis desde `config/scenarios/*.json` (`build_seeded_network_keys`) |
| `validation_port.py` | Protocolo `SpatialValidator` (puerto para Rol 4), `AcceptAllValidator` y `validate_flags_structure` |
| `storage.py` | Persistencia local atómica en `chain.jsonl` por nodo |
| `ledger.py` | Verificación de bloques, regla de elección de cadena, `ChainBackend` y consultas para Rol 5 |
| `consensus.py` | Máquina de estados PoA (`ConsensusEngine`) acoplada a `Membership.broadcast` y `Membership.synchronize_chain` |

### Formato de mensajes de difusión P2P (`Broadcast`)

Todos los mensajes de la capa de cadena circulan dentro del sobre `BROADCAST` del Rol 2 (`type` + `payload`):

| `type` | Campos de `payload` | Significado |
|---|---|---|
| `READING` | `station_id`, `seq`, `timestamp`, `mn`, `cu`, `ph`, `signature` | Lectura simulada firmada con la clave Ed25519 de la estación registrada en génesis. |
| `PROPOSE` | `header`, `block_hash`, `readings`, `proposer_signature` | Propuesta de bloque emitida por el propositor `(h + r) mod V`; `proposer_signature` firma `block_hash`. |
| `VOTE` | `height`, `round`, `block_hash`, `approve`, `reason`, `validator_id`, `signature` | Voto de un validador. Si `approve` es `true`, `signature` firma `block_hash`; si es `false`, firma el JSON canónico de rechazo `{approve, block_hash, height, round}`. |
| `COMMIT` | `header`, `block_hash`, `readings`, `signatures` | Bloque confirmado con al menos `q = floor(2V/3) + 1` firmas válidas `[{validator_id, signature}]`. |

### Ventanas y fin del episodio

`Ledger.block_window(h)` calcula el inicio y el fin del bloque `h` con los tiempos del génesis.
Cada lectura debe cumplir `window_start <= timestamp < window_end`. Por ejemplo, la muestra de
las 00:55 pertenece al primer bloque horario y la de las 01:00 al segundo. Tanto el propositor
como los validadores comprueban la ventana, incluso al recuperar una cadena desde disco o por red.

Cuando se confirma una ventana, cada nodo descarta las lecturas pendientes de esa ventana que
quedaron fuera del bloque y rechaza las que lleguen después. Las muestras de ventanas futuras
siguen pendientes. Al adoptar otra cadena se aplica el mismo criterio.

El escenario base termina al confirmar el bloque 24. Si la duración del episodio es de 90 minutos
y los bloques son horarios, la segunda ventana termina a los 90 minutos. Tras confirmar el último
bloque, `get_status()` devuelve `state="finished"` y `current_proposer=None`. Se detienen las
propuestas y los cambios de ronda. Las consultas y la sincronización siguen disponibles.

### Desempate al recibir un `COMMIT`

Si llega un `COMMIT` de la misma altura con un hash menor, el motor comprueba el hash de la
cabecera y las firmas del quórum antes de llamar a `request_sync`. El nodo consulta al menos
dos pares y `Ledger.verify_and_apply()` verifica las cadenas completas. Gana la válida de mayor
altura y, en empate, la de menor hash final. Los mensajes repetidos no disparan otra descarga.

---

## Guía de integración para Rol 4 (Validación espacial y ataques A1–A5)

### 1. Inyección de reglas R1, R2 y R3 (`SpatialValidator`)

Implementa una clase con el método `evaluate_block` y pásala a `Ledger(genesis, spatial_validator=tu_validador)`:

```python
from rioabierto.p2p.chain_sync import ChainBlock

class RiverSpatialValidator:
    def evaluate_block(
        self,
        genesis_header: dict,
        prior_blocks: tuple[ChainBlock, ...],
        candidate_readings: tuple[dict, ...],
    ) -> list[dict]:
        ...
```

**Qué recibe exactamente `evaluate_block`:**
- `genesis_header`: diccionario del génesis con:
  - `stations`: lista de `{"station_id", "sensor_class", "position_km", "public_key"}` **ya ordenada por `position_km`**.
  - `nominal_params`: contiene `"time"` (`duration_hours`, `sample_interval_minutes`, `samples_per_block`), `"river"` (parámetros nominales **sin** `segment_variability`) y `"sensor_noise_stddev"` (desviaciones nominales `ph`, `mn_mg_per_l`, `cu_mg_per_l` por clase).
- `prior_blocks`: tupla inmutable de bloques ya confirmados desde génesis.
  - `prior_blocks[0]` es el bloque génesis (`height == 0`, sin lecturas).
  - Los bloques con datos están en `prior_blocks[1:]`: sus lecturas firmadas están en `blk.block["readings"]` y sus flags en `blk.header["flags"]`.
- `candidate_readings`: tupla de lecturas **firmadas** (tienen los 6 campos físicos + `"signature"`) del bloque `h = len(prior_blocks)`, ya ordenadas por `(timestamp, station_id, seq)`.

**Invariantes estrictas del retorno (`validate_flags_structure`):**
Si alguna invariante se incumple, los validadores votarán en contra del bloque:
1. Cada entrada debe tener exactamente las 5 claves:
   `{"station_id": str, "seq": int, "status": "ACCEPTED" | "FLAGGED", "rules": list[str], "retroactive": bool}`.
2. Primero van **exactamente** `len(candidate_readings)` entradas con `"retroactive": False`, en el **mismo orden** `(station_id, seq)` que `candidate_readings`.
3. Si `"status" == "ACCEPTED"`, `"rules"` debe ser `[]`. Si `"status" == "FLAGGED"`, `"rules"` debe ser una lista no vacía de códigos sin duplicados y **ordenada alfabéticamente** (ej. `["R1", "R2"]`).
4. Luego (opcionalmente) van los **flags retroactivos** (`"retroactive": True`), todos con `"status": "FLAGGED"`, `"rules"` no vacía y ordenada, referenciando únicamente pares `(station_id, seq)` que ya existan en `prior_blocks[1:]`, sin duplicados y ordenados por `(station_id, seq)`.
5. Al consultar `ledger.query_readings(...)`, si una lectura ya estaba marcada con `["R1"]` y un bloque posterior agrega un flag retroactivo con `["R2"]`, `Ledger` fusiona automáticamente las reglas en `["R1", "R2"]` sin modificar el bloque anterior.

> **Nota para pruebas de R1**: `crypto.py` valida el rango físico duro de la Sección 4.3 (`mn >= 0`, `cu >= 0`, `0 <= ph <= 14`) al firmar y verificar lecturas. Los umbrales de R1 (rango plausible del río y salto máximo en $\Delta t = 5$ min) deben definirse dentro de ese dominio físico admitido.

### 2. Puntos de apoyo para ataques A1–A5
- **A1 (Subreporte de `S0`)**: las lecturas modificadas de `S0` se firman normalmente con la clave privada de `S0` (`sign_reading`); la detección ocurre vía flags normales o retroactivos (`retroactive: True`) en bloques posteriores.
- **A2 (Alteración retroactiva)**: `ChainStorage(dir)` persiste la cadena en `chain.jsonl`; alterar una lectura en disco o en una instantánea hace que `Ledger(..., storage=...)` o `verify_and_apply(...)` rechacen la cadena y registren `(peer_id, motivo)` en `ledger.rejected_candidates`.
- **A3 (Partición de red)**: con $V = 5, q = 4$, una partición `3 vs 2` detiene ambos grupos (safety); una partición `4 vs 1` permite avanzar al grupo de 4 rotando ronda cuando el propositor está en la minoría, y al reconectar el nodo aislado sincroniza vía `member.synchronize_chain()`.
- **A4 (Sybil)**: `ledger.add_reading(reading)` devuelve `False` inmediatamente ante cualquier `station_id` o clave pública no registrada en el bloque génesis.
- **A5 (Nodo mentiroso en sincronización)**: `ChainSync` descarga desde $\ge 2$ pares TCP distintos y `ledger.verify_and_apply(candidates)` descarta copias con hashes, Merkle, flags o quórum inválidos, dejando registro en `ledger.rejected_candidates`.

---

## Guía de integración para Rol 5 (API HTTP, `verify.py` y Docker/Compose)

### 1. Conexión de un nodo completo (`Membership` + `Ledger` + `ConsensusEngine`)

```python
from rioabierto.chain import ConsensusEngine, Ledger, build_seeded_network_keys
from rioabierto.p2p.membership import Membership

keypairs, genesis = build_seeded_network_keys(scenario, seed=42)
ledger = Ledger(genesis, spatial_validator=validator, storage=storage)

async def send_bc(msg_type: str, payload: dict) -> str:
    return await member.broadcast(msg_type, payload, ttl=8)

async def req_sync() -> None:
    await member.synchronize_chain()

engine = ConsensusEngine(
    node_id,
    ledger,
    private_key_hex=keypairs[node_id][0],  # requerido si es validador
    send_broadcast=send_bc,
    request_sync=req_sync,
    round_timeout=2.0,
    time_scale=scenario["time"]["time_scale"],
)

async with Membership(
    node_id, host, port,
    seeds=seeds,
    advertised_host=service_name,
    on_broadcast=engine.handle_broadcast,
    chain_backend=ledger,
) as member:
    await engine.start(start_at=shared_unix_start_at)
    ...
```

- **12 procesos del escenario base**: `build_seeded_network_keys(scenario, seed)` deriva de forma reproducible las claves de `S0..S9` más los dos validadores fiscalizadores sin sensor `N1` y `N2` ($V = 5$ validadores: `S2, S5, S8, N1, N2`, $q = 4$). En despliegue Docker, entrega a cada contenedor únicamente su clave privada y el bloque génesis público.
- **Reloj sincronizado**: pasa el mismo `start_at` (segundos Unix) a `SimulationClock.play(..., start_at=start_at)` y a `await engine.start(start_at=start_at)`.
- **Dependencias en Docker**: `requirements.txt` en la raíz ya declara `cryptography>=42.0.0,<47.0.0` (referenciado también desde `requirements-dev.txt` para CI).

### 2. Mapeo exacto para los 5 endpoints de la API HTTP (Sección 6)

| Endpoint | Método en Rol 3 | Campos relevantes |
|---|---|---|
| `GET /stations` | `ledger.get_stations()` | Lista de `{station_id, sensor_class, position_km, public_key}` |
| `GET /readings?station=&from=&to=` | `ledger.query_readings(station_id=..., from_ts=..., to_ts=...)` | Lista de `{reading_id, reading, block_height, status, rules, retroactive, flag_block_height}` |
| `GET /proof/<reading_id>` | `ledger.get_reading_proof("S5:96")` | Paquete autocontenido (ver formato abajo) o `None` si no existe |
| `GET /chain/headers?from=` | `ledger.get_headers(from_height=0)` | Lista de `{block_hash, header}` desde `from_height` |
| `GET /status` | `consensus.get_status()` | `{node_id, height, tip, round, state, current_proposer, is_validator, quorum_size, pending_readings}` (complementar con `member.peers`) |

### 3. Formato de `GET /proof/<reading_id>` y receta para `verify.py` independiente

`ledger.get_reading_proof("S0:0")` devuelve:

```json
{
  "reading_id": "S0:0",
  "reading": {
    "station_id": "S0",
    "seq": 0,
    "timestamp": 0,
    "mn": 0.02,
    "cu": 0.005,
    "ph": 7.8,
    "signature": "<128-hex>"
  },
  "merkle_proof": [
    {"position": "right", "hash": "<64-hex>"}
  ],
  "header": {
    "height": 1,
    "round": 0,
    "prev_hash": "<64-hex>",
    "window_start": 0,
    "window_end": 3600,
    "merkle_root": "<64-hex>",
    "proposer": "S5",
    "flags": [ ... ]
  },
  "block_hash": "<64-hex>",
  "signatures": [
    {"validator_id": "N1", "signature": "<128-hex>"},
    {"validator_id": "N2", "signature": "<128-hex>"},
    {"validator_id": "S2", "signature": "<128-hex>"},
    {"validator_id": "S5", "signature": "<128-hex>"}
  ],
  "genesis_header": { ... }
}
```

Para verificar **sin importar código de `rioabierto`** (`verify.py`):
1. **Serialización canónica**: normalizar `-0.0 → 0.0` (y rechazar `NaN`/`Inf`), luego `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")`.
2. **(a) Firma de estación**: buscar `reading["station_id"]` en el génesis de confianza, quitar `"signature"` de `reading` y verificar `bytes.fromhex(reading["signature"])` con Ed25519 sobre `canonical(unsigned_reading)`.
3. **(b) Inclusión de Merkle**: calcular `cur = SHA256(b"\x00" + canonical(reading))` (**con** `"signature"`). Por cada paso en `merkle_proof`, tomar `sib = bytes.fromhex(step["hash"])` (32 bytes) y actualizar `cur = SHA256(b"\x01" + sib + cur)` si `"left"` o `SHA256(b"\x01" + cur + sib)` si `"right"`. Comprobar `cur.hex() == header["merkle_root"]`.
4. **(c) Hash de cabecera**: comprobar `SHA256(canonical(header)).hexdigest() == block_hash`.
5. **(d) Quórum de validadores**: comprobar que `signatures` tenga al menos `floor(2*V/3) + 1` entradas de `validator_id` **distintos** registrados en el génesis de confianza, cada una con firma Ed25519 válida sobre `block_hash.encode("utf-8")`.

---

## Pruebas

Desde la raíz del repositorio:

```bash
PYTHONPATH=src .venv/bin/python -m pytest -q tests/unit/chain tests/integration/
```
