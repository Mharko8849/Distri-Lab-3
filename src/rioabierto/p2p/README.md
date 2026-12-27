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
