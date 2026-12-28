# API HTTP y cinco endpoints

N1 y N2 atienden consultas públicas de solo lectura, sin autenticación. Cada proceso
usa FastAPI y Uvicorn para consultar su propia cadena y su vista de la red.
Si pierden la conexión entre sí, pueden mostrar alturas distintas hasta sincronizarse.

## Arranque

Con `docker compose up --build` las dos API ya se inician dentro de N1 y N2.
Para usar Python directamente en el equipo, sigue estos pasos.

Desde la raíz del repositorio, con el entorno virtual activo:

```bash
python -m pip install -r requirements.txt
make api
```

El escenario base usa `data/runs/base-42/`. La red sigue disponible para consultas
después del bloque 24. Pulsa `Ctrl+C` en la terminal del lanzador para cerrarla.

Para probar un solo bloque en unos segundos, puedes usar esta ejecución corta:

```bash
PYTHONPATH=src python -m rioabierto.node.prepare --duration-hours 1 --time-scale 3000 \
  --output-dir data/runs/api-01
PYTHONPATH=src python -m rioabierto.node.local --run-dir data/runs/api-01 --keep-alive
```

Inicia una sola red a la vez con los puertos predeterminados. En otra terminal usa
`API=http://127.0.0.1:8001` para N1 o `API=http://127.0.0.1:8002` para N2.

## Consultas

```bash
API=http://127.0.0.1:8001
curl -fsS "$API/status"
curl -fsS "$API/stations"
curl -fsS "$API/readings?station=S5&from=0&to=600"
curl -fsS "$API/readings?station=S5&from=0&to=600&format=csv" -o data/S5.csv
curl -fsS "$API/chain/headers?from=0"
curl -fsS "$API/proof/S5:0" -o data/S5-0.json
```

| GET | Respuesta |
|---|---|
| `/status` | Identificador del nodo, altura, hash final, ronda, estado del consenso, propositor, quórum, cantidad de lecturas pendientes e identificadores de los pares disponibles |
| `/stations` | Identificador, clase de sensor, posición en km y clave pública de cada estación del génesis |
| `/readings` | Lecturas firmadas y confirmadas, con identificador, altura del bloque, estado `ACCEPTED` o `FLAGGED`, reglas y posibles marcas retroactivas |
| `/chain/headers` | Cabeceras con su hash desde la altura `from` incluida. El valor predeterminado es `0`, el génesis |
| `/proof/{reading_id}` | Lectura firmada, camino de Merkle, cabecera, hash del bloque, firmas del quórum y cabecera del génesis |

En `/readings`, `station` es obligatorio. `from` y `to` son segundos simulados desde
el inicio, con ambos extremos incluidos. Si se omiten, se consulta todo el historial
confirmado de la estación. El ejemplo de `0` a `600` incluye las muestras de los minutos
0, 5 y 10 que hayan llegado al bloque. Mn y Cu se expresan en mg/L y el pH es adimensional.

El formato predeterminado es `json`. Con `format=csv`, los campos de `reading` pasan a
columnas de la misma fila. `rules` conserva la lista en JSON y `retroactive` vale `true`
o `false`. `block_height` indica dónde se incluyó la lectura y `flag_block_height` dónde
se registró el estado vigente.

## Verificar la respuesta

Espera a que `/status` muestre `height` de al menos 1 antes de pedir `S5:0`.
El identificador tiene la forma `estación:secuencia`, con la secuencia desde cero.
Para comprobar el archivo descargado usa el [verificador independiente](../../../verifier/README.md)
con el génesis de confianza guardado durante la preparación:

```bash
python -I verifier/verify.py data/S5-0.json --genesis data/runs/base-42/genesis.json
```

Para la ejecución corta cambia el génesis a `data/runs/api-01/genesis.json`.
Dos ejecuciones nuevas tienen claves distintas aunque compartan semilla.

### Verificar una lectura del despliegue con Compose

Antes de cerrar el proyecto, copia el génesis desde el preparador. En una instalación
limpia crea primero `data/` en el host. El verificador requiere las dependencias de
`verifier/requirements.txt`.

```bash
mkdir -p data
docker compose cp prepare:/data/run/genesis.json data/compose-genesis.json
curl -fsS http://127.0.0.1:8001/proof/S5:0 -o data/compose-proof.json
python -I verifier/verify.py data/compose-proof.json --genesis data/compose-genesis.json
```

## Consultas sin resultados y errores

- `200`: un intervalo sin lecturas confirmadas devuelve `[]` o solo la cabecera del CSV
- `404`: estación desconocida o prueba de una lectura inexistente o aún pendiente
- `405`: intento de escribir en una ruta de consulta
- `422`: falta un parámetro obligatorio, el formato es inválido o el intervalo está invertido
