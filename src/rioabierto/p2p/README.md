# Transporte P2P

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

Desde la raíz del repositorio, las pruebas de transporte se ejecutan con `PYTHONPATH=src python -m pytest -q tests/unit/p2p`.
