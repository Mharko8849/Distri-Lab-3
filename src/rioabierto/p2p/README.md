# Red P2P

Cada proceso escucha en una dirección y un puerto TCP. Para enviar un mensaje, abre una conexión al par, escribe un sobre y cierra la conexión. El receptor lee hasta el primer salto de línea y entrega el mensaje a su función `on_message`.

## Formato del mensaje

Cada sobre es un objeto JSON en UTF-8, en una sola línea terminada por `LF` (`\n`). El tamaño máximo es 1 MiB incluido el delimitador. Los tres campos son obligatorios.

| Campo | Tipo | Significado |
|---|---|---|
| `type` | Cadena no vacía | Tipo de mensaje que usa el receptor para elegir el procesamiento. |
| `sender` | Cadena no vacía | Identificador declarado por el nodo que envió el mensaje en esta conexión. La identidad de una estación que firma una lectura pertenece a la propia lectura. |
| `payload` | Objeto JSON | Datos del mensaje. Cada capa define y valida los campos correspondientes a su tipo. |

Ejemplo de un sobre de lectura. La estación firma la lectura antes de entregarla al transporte. El valor de `signature` de este ejemplo es ilustrativo.

```json
{"type":"READING","sender":"S5","payload":{"station_id":"S5","seq":96,"timestamp":28800,"mn":2.970348,"cu":0.178392,"ph":6.666643,"signature":"..."}}
```

`transport.start_listener(host, port, on_message)` devuelve un servidor `asyncio.Server`. El proceso puede usar `async with server` para cerrar el puerto al salir. `on_message` es una función asíncrona y puede recibir mensajes de varias conexiones concurrentes.

`transport.send_message(host, port, Message(...))` escribe el sobre al flujo TCP. La confirmación de recepción o de procesamiento debe ser un mensaje del protocolo de nivel superior. El plazo de espera predeterminado es de cinco segundos. Los sobres inválidos, truncados o que excedan el límite se descartan en el receptor.

## Incorporación y vista parcial

Cada nodo inicia su listener TCP y anuncia un descriptor `peer` con `node_id`, `host` y `port`. Si su vista está vacía, envía `JOIN` a las direcciones semilla configuradas y reintenta en el intervalo de gossip. La semilla incorpora al solicitante y le envía su vista por TCP al puerto que anunció. La dirección semilla se configura como un par `("host", puerto)` y se puede arrancar cualquier nodo sin semillas para que sirva como punto de entrada.

| Tipo | Campos de `payload` |
|---|---|
| `JOIN` | `peer` contiene el descriptor de quien solicita incorporarse. |
| `GOSSIP` | `peer` contiene el descriptor del emisor y `peers` contiene una lista de descriptores de su vista. También se usa como respuesta a `JOIN`. |

Después de incorporarse, el nodo envía `GOSSIP` periódicamente a una muestra aleatoria de su vista. Al recibir uno, incorpora los contactos que aprende, se excluye a sí mismo y conserva al emisor directo. Si quedan más contactos que cupos, selecciona al azar entre los restantes. La vista se limita a 8 contactos, el fanout de membresía a 2 y el intervalo es de 1 segundo por defecto. Se pueden ajustar con `view_size`, `gossip_fanout` y `gossip_interval`.

## Detección de caídas

En cada ronda de heartbeat, el nodo envía un `PING` a cada contacto de su vista. El receptor responde con un `PONG` al puerto anunciado por el emisor. El emisor espera una respuesta del par consultado con el mismo `probe_id`. El `PONG` confirma que el proceso está atendiendo mensajes de membresía.

| Tipo | Campos de `payload` |
|---|---|
| `PING` | `peer` contiene el descriptor del emisor y `probe_id` identifica la comprobación. |
| `PONG` | `probe_id` copia el identificador del `PING`. |

`peer_timeout` fija el plazo desde que comienza la comprobación. Por defecto son 3 segundos. Las comprobaciones de una ronda se ejecutan en paralelo y `heartbeat_interval` fija la pausa entre rondas. Por defecto es de 1 segundo.

Si se cumple el plazo, el contacto se retira de la vista. `member.peers` y los siguientes anuncios de gossip excluyen ese contacto. Una referencia recibida de otro par queda como candidata hasta que responda a su propio heartbeat. Así, un anuncio atrasado puede iniciar una nueva comprobación, pero solo una respuesta válida o un anuncio directo del nodo lo vuelve a hacer disponible.

## Difusión de lecturas y mensajes de consenso

`await member.broadcast("READING", lectura_firmada, ttl=8)` genera un `message_id` nuevo y lo devuelve. Los tipos de aplicación como `READING`, `PROPOSE`, `VOTE` y `COMMIT` viajan en un sobre `BROADCAST`. La aplicación puede pasar una corrutina `on_broadcast` a `Membership` para recibir el evento `Broadcast`, tanto al publicarlo localmente como al recibirlo de otro nodo. `on_message` sigue recibiendo los envíos directos de aplicación.

```json
{"type":"BROADCAST","sender":"S4","payload":{"message_id":"2f767cc466294a68aa5fc443e7549401","origin":"S5","type":"READING","payload":{"station_id":"S5","seq":96,"timestamp":28800,"mn":2.970348,"cu":0.178392,"ph":6.666643,"signature":"..."},"ttl":6}}
```

`message_id` tiene 32 dígitos hexadecimales en minúsculas. `origin` conserva el identificador del publicador y `sender` identifica al par que hizo el último envío. Cada nodo registra el ID antes de entregar o reenviar el evento y descarta las copias de ese ID durante la ejecución del nodo, aunque lleguen desde otro vecino o con un TTL distinto.

El TTL indica cuántos saltos quedan. Cada envío consume un salto y un nodo que recibe TTL `0` entrega el evento localmente sin reenviarlo. El origen usa `8` saltos por defecto y puede ajustar el TTL en cada publicación. En cada envío se elige una muestra aleatoria de hasta `broadcast_fanout` pares disponibles, por defecto `3`. Se excluyen el emisor del último salto y el publicador original. La cobertura depende de la vista, el TTL, el fanout y los pares disponibles durante la difusión. El ID identifica el evento difundido y la validación de firmas sigue a cargo de la aplicación.

La opción `preferred_peer(event)` permite reservar uno de esos cupos para un identificador que esté entre los destinos elegibles. Si devuelve `None` o el par no está disponible, se conserva la selección aleatoria. El [proceso de nodo](../node/README.md) usa esta opción para incluir al propositor al difundir lecturas, con un máximo de cuatro destinatarios.

## Sincronización de bloques

Configura `Membership(..., chain_backend=backend)` y llama a `await member.synchronize_chain()` cuando el nodo se incorpore o vuelva a conectarse y su vista tenga al menos dos pares disponibles. `ChainUnavailable` indica que hay menos de dos fuentes disponibles o que se completaron menos de dos descargas. La llamada puede reintentarse cuando cambie la vista o los pares estabilicen sus cadenas.

| Tipo | Campos de `payload` |
|---|---|
| `CHAIN_GET` | `peer` describe al solicitante. `request_id` identifica la solicitud. `height` comienza en `0` y `tip` es `null` en la primera página y la punta esperada en las siguientes. |
| `CHAIN_PAGE` | El mismo `request_id` de la solicitud, junto con `height`, `tip`, `length`, `header` y `block`. Si el par carece de una página utilizable, responde con `request_id` y `error`. |

La sincronización consulta en paralelo los destinos TCP distintos de la vista y pide una cabecera y un bloque por página. Descarga cada copia desde génesis para que el verificador pueda comparar bifurcaciones. Cada página debe caber en el límite de 1 MiB del transporte. Una copia se descarta si queda incompleta, cambia de punta o de longitud durante la descarga, o agota `chain_sync_timeout` (15 segundos por fuente de forma predeterminada).

El contrato `ChainBackend` se define en `chain_sync.py`. `committed_snapshot()` entrega un `ChainSnapshot` con la punta y sus `ChainBlock` ordenados, desde génesis. `verify_and_apply(candidates)` recibe juntas las copias completas y el identificador de su fuente. El backend del rol 3 verifica enlaces y firmas de quórum, compara las cadenas válidas con la local y aplica la regla de selección del enunciado. La capa P2P comprueba la coherencia de las páginas y entrega las copias sin modificar la cadena local.

## Métricas de red

Crea `metrics = NetworkMetrics(node_id)` y pasa `metrics=metrics` al construir `Membership`. Al terminar el experimento, llama a `metrics.write_csv("results/<escenario>/<nodo>")` con un directorio distinto para cada nodo.

- `frames.csv` tiene una fila por trama de aplicación enviada o recibida correctamente, incluidos los duplicados y los mensajes de control. `size_bytes` cuenta los bytes UTF-8 del sobre y su salto de línea. Cuenta filas y suma `size_bytes` en la dirección `sent` para calcular el volumen de envío. Para lecturas difundidas, agrupa por `message_id` y filtra `application_type=READING`. Las tramas de sincronización incluyen `request_id`, y las páginas que contienen un bloque registran su `block_height`.
- `propagation.csv` registra la emisión y la primera recepción de cada ID. Para calcular latencia de propagación, une la fila `emitted` con las filas `received` del mismo `message_id` y resta `timestamp_ns`. Los relojes deben estar sincronizados si los procesos corren en equipos distintos.

### Comparación con y sin deduplicación

Desde la raíz del repositorio, ejecuta el [experimento de reenvío](../../../experiments/performance/compare_dedup.py) con Python 3.11 o posterior. En PowerShell, usa estos comandos.

```powershell
$env:PYTHONPATH = "src"
python -m experiments.performance.compare_dedup --seed 42 --readings 24
```

En Linux, ejecuta `PYTHONPATH=src python -m experiments.performance.compare_dedup --seed 42 --readings 24`.

Los dos modos difunden las mismas lecturas simuladas de S5 por TCP local. La vista inicial fija dos rutas de S5 a C que pasan por A y B, seguidas del tramo C → D → E → F. El TTL inicial es `4` y el fanout máximo es `2` en ambos casos. E recibe con TTL `0` y F queda fuera del alcance. El modo `without_dedup` permite que una copia repetida vuelva a salir por la red. La entrega a la aplicación y la primera recepción para métricas se registran una sola vez en ambos modos. La configuración ordinaria mantiene la deduplicación de reenvíos activa.

La salida predeterminada es `results/deduplication/`. `summary.csv` resume mensajes y bytes enviados por lectura. `readings.csv` permite comparar cada secuencia en ambos modos. Las subcarpetas de cada nodo conservan los CSV de tramas y propagación. El conteo usa solo tramas enviadas de tipo `READING`. En esta topología se esperan **6 mensajes por lectura con deduplicación** y **8 sin deduplicación de reenvíos**.

## Uso desde un proceso

Ejemplo de configuración para dos procesos ejecutados en la misma máquina, cada uno dentro de su propia corrutina principal. `member.peers` devuelve una copia de la vista, que se va poblando mientras el contexto sigue abierto.

```python
from rioabierto.p2p.membership import Membership

# Proceso semilla
async with Membership("S0", "127.0.0.1", 9000) as member:
    await run_node(member)

# Otro proceso
async with Membership("S1", "127.0.0.1", 9001, seeds=[("127.0.0.1", 9000)]) as member:
    await run_node(member)
```

En contenedores se puede escuchar en `0.0.0.0` y pasar `advertised_host` con el nombre de servicio que pueden resolver los demás nodos. `on_message` permite entregar a otra capa los sobres que no son de membresía. La membresía usa direcciones declaradas por los pares y la autorización de lecturas o votos corresponde a la capa de cadena.

Desde la raíz del repositorio, las pruebas de P2P se ejecutan con `PYTHONPATH=src python -m pytest -q tests/unit/p2p`.
