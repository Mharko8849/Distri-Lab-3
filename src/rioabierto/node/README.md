# Preparar una ejecución de RíoAbierto

Desde la raíz, con las dependencias de `requirements.txt` instaladas:

```bash
make prepare
```

Esto prepara el escenario base con semilla 42 en `data/runs/base-42/`. El comando termina
cuando están listos los archivos de los doce nodos. La emisión y el consenso arrancan después.

Para preparar un episodio corto en otra carpeta:

```bash
PYTHONPATH=src python -m rioabierto.node.prepare \
  --scenario config/scenarios/base.json --seed 42 \
  --duration-hours 0.25 --time-scale 3000 --output-dir data/runs/prueba-01
```

`--scenario` también admite `config/scenarios/scale_20.json` y `config/scenarios/scale_40.json`.
Si se omite `--output-dir`, la ruta es `data/runs/<escenario>-<semilla>`.

## Despliegue con Compose

`docker compose up --build` prepara y ejecuta el escenario base sin pasos previos.
El [Dockerfile](../../../Dockerfile) usa Python 3.11 y dos etapas finales: `prepare`
incluye el escenario y `node` sirve para las diez estaciones y los dos nodos completos.
En [docker-compose.yml](../../../docker-compose.yml), N1 declara la construcción de
la imagen de nodo y los demás servicios usan esa misma imagen.

1. `prepare` genera o comprueba la ejecución en `/data/run` y publica una copia del
   génesis en `/data/public`. El servicio tiene la red desactivada.
2. Cuando los archivos están listos, la comprobación de salud permite arrancar los
   nodos. N1 y N2 son los contactos iniciales. Los nodos anuncian su IP interna y
   escuchan en el puerto TCP `9000` de la red de Compose.
3. Cada nodo se sincroniza con al menos dos pares y deja un aviso `ready` en su
   almacenamiento. Con los doce avisos, `prepare` publica `start_at` y termina.
   Las lecturas, los votos y los bloques se intercambian por TCP.

### Aislamiento

El volumen `episode` pertenece al proyecto de Compose. Solo `prepare` lo monta
completo. Cada proceso de nodo se ejecuta sin permisos de administrador y recibe
tres subcarpetas:

| Ruta del nodo | Acceso | Contenido |
|---|---|---|
| `/public` | Lectura | `genesis.json` y `start_at` |
| `/node/input` | Lectura | Identidad, clave privada y, en estaciones, su propia serie |
| `/node/storage` | Lectura y escritura | Cadena de ese nodo y aviso de arranque |

Tras el mensaje `Nodos conectados: 12`, ejecuta `make check-mounts` desde el host.
Comprueba el origen de los montajes, los permisos y la identidad de las lecturas
dentro de los doce contenedores. La verdad terreno permanece en `/data/run/truth/`
del preparador. Quien administra Docker puede acceder al volumen completo.

### Reinicios y episodios nuevos

Con la red en marcha, usa `docker compose ps` o `docker compose logs` para
consultarla. Antes de repetir `up` para el proyecto completo, ejecuta `down`:
el preparador necesita recibir un aviso nuevo de cada nodo al arrancar.

- `docker compose restart s5` reincorpora solo S5 a la hora original del episodio
- `docker compose down` detiene el grupo y conserva el volumen. Para retomarlo,
  usa `docker compose up --build` con los mismos parámetros. La red reanuda la
  emisión desde la última ventana confirmada
- `docker compose down -v` elimina el volumen del proyecto, incluidas sus claves,
  bloques y datos de evaluación. Guarda antes las pruebas y el génesis que necesites

Para probar otra semilla sin alterar la ejecución anterior, elige un proyecto nuevo.
Este ejemplo ejecuta dos horas simuladas a 3000× y usa otros puertos HTTP:

```bash
SEED=43 DURATION_HOURS=2 TIME_SCALE=3000 N1_PORT=8101 N2_PORT=8102 \
  docker compose -p rio-prueba up --build -d
docker compose -p rio-prueba logs -f prepare
```

Cuando `prepare` termine, comprueba la red y ciérrala:

```bash
curl -fsS http://127.0.0.1:8101/status
COMPOSE_PROJECT_NAME=rio-prueba make check-mounts
docker compose -p rio-prueba down
```

Si cambias la semilla, la duración o la escala y conservas el volumen, el preparador
rechaza la mezcla. La misma semilla reproduce las series en proyectos distintos.
Las claves se generan por separado y la cantidad de lecturas que llegan antes del
cierre de cada ventana depende de la red y de la carga del equipo.

## Ejecutar la red local

`make run` prepara y ejecuta el escenario base. Para ejecutar el episodio corto de arriba:

```bash
PYTHONPATH=src python -m rioabierto.node.local --run-dir data/runs/prueba-01
```

El lanzador local abre un proceso por identidad. N1 y N2 escuchan primero en puertos TCP
asignados por el sistema. Las estaciones los usan como contactos iniciales. Cada proceso
comprueba su clave, carga su propia cadena y consulta copias de al menos dos pares.
Cuando todos están listos, el lanzador les envía la misma hora Unix por la entrada estándar.
Las lecturas, propuestas, votos, confirmaciones y copias de la cadena viajan por TCP.

Cada estación firma sus mediciones al emitirlas. S2, S5, S8, N1 y N2 también validan.
Cada nodo mantiene hasta ocho contactos, intercambia vistas y comprueba la disponibilidad
cada 0,25 s. La difusión usa TTL 8 y hasta cuatro destinatarios por salto. En una lectura,
si el propositor de esa ventana figura entre los posibles destinatarios, ocupa uno de los
cuatro cupos. Esto mejora la probabilidad de que reciba la lectura antes del cierre.
La difusión no garantiza que todas las muestras lleguen a tiempo.

Al confirmar la última ventana, los nodos siguen atendiendo a los pares más lentos.
El lanzador muestra los PID, alturas y totales confirmados, compara los hashes finales
y cierra los procesos. `--timeout` limita la ejecución completa a 600 segundos reales
por defecto. Si el episodio ya terminó, repetir el comando conserva la cadena.

Con `--keep-alive` los procesos siguen atendiendo consultas al terminar el episodio.
`make api` activa esta opción para el escenario base. N1 y N2 sirven la [API HTTP](../api/README.md)
en los puertos `8001` y `8002`. El lanzador acepta `--api-port 9001` para usar `9001` y `9002`,
o `--api-port 0` para elegir dos puertos libres e imprimir las direcciones.

### Ejecutar un proceso por separado

Para una red que ya tiene pares escuchando, por ejemplo en los puertos `9101` y `9102`,
usa en todos los procesos la misma variable `START_AT` con la hora Unix de inicio:

```bash
PYTHONPATH=src python -m rioabierto.main \
  --node-dir data/runs/base-42/nodes/S5 --genesis data/runs/base-42/genesis.json \
  --port 9105 --peer 127.0.0.1:9101 --peer 127.0.0.1:9102 --start-at "$START_AT"
```

`--host` fija la dirección de escucha y `--advertised-host` el nombre que los demás
pares usarán para conectar. En este modo el nodo continúa disponible tras confirmar
el último bloque hasta que se detenga el proceso. Al reincorporarse usa la hora original
y omite las lecturas de ventanas ya confirmadas.

En un proceso individual de N1 o N2, `--api-host` y `--api-port` controlan su dirección
y puerto HTTP. Por defecto solo acepta consultas en `127.0.0.1`.

## Qué recibe cada nodo

| Archivo o carpeta | Uso |
|---|---|
| `genesis.json` | Cabecera pública común. Guarda una copia para usarla con `verifier/verify.py --genesis` |
| `nodes/S5/input/node.json` | Identidad, clave privada Ed25519 y escala de tiempo de S5 |
| `nodes/S5/input/readings.jsonl` | Mediciones sin firmar de S5, listas para reproducir |
| `nodes/S5/storage/chain.jsonl` | Cadena local de S5, inicialmente solo con el génesis |
| `run.json` | Semilla y hashes de la configuración y de los archivos fijos para comprobar reinicios |
| `truth/` | `truth.jsonl` y `parameters.json` reservados al evaluador |

Cada proceso necesita el génesis y su propio `input/` en solo lectura, y su `storage/` con
permiso de escritura. N1 y N2 carecen de sensor, por lo que sus entradas solo contienen
`node.json`. S2, S5 y S8 usan una misma identidad para firmar lecturas y votar.

Mantén las ejecuciones dentro de `data/`, excluido de Git y de la imagen Docker.
Las carpetas separadas permiten seleccionar los montajes. Por sí solas no aíslan procesos
que se ejecuten con el mismo usuario del sistema.

## Reiniciar o crear otro episodio

Al repetir el comando, la preparación revisa los archivos de entrada y el génesis de cada
cadena. Conserva las claves y los bloques ya confirmados. Si faltan archivos, se mezclaron
ejecuciones o cambió la configuración, interrumpe el arranque sin reemplazar los datos.

Para empezar de cero elige una ruta nueva con `--output-dir`. La semilla reproduce las
mediciones del río. Cada ejecución nueva genera claves aleatorias independientes de esa
semilla, por lo que también cambia el génesis de confianza.
