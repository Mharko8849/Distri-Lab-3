# Distri-Lab-3

## RíoAbierto

- [Simulador del río: ejecución, pruebas y formato de las lecturas](src/rioabierto/simulation/README.md)
- [Escenarios de 10, 20 y 40 estaciones, parámetros del río y fallas](config/scenarios/README.md)
- [Transporte P2P y formato de los mensajes](src/rioabierto/p2p/README.md)
- [Cadena permisionada, árbol de Merkle y consenso PoA](src/rioabierto/chain/README.md)
- [Verificador independiente de lecturas y ejemplo de A2](verifier/README.md)
- [Preparación y ejecución local de la red con 12 procesos](src/rioabierto/node/README.md)
- [API HTTP y cinco endpoints](src/rioabierto/api/README.md)
- [Panel de visualización](#panel-de-visualización)
- [Rendimiento, escalabilidad y particiones](experiments/performance/README.md)

## Dockerfile y Docker Compose

Desde la raíz del repositorio, con Docker Engine y el complemento Compose instalados:

```bash
docker compose up --build
```

Compose prepara las claves y las series, espera a que se conecten los doce nodos y
arranca el episodio de 24 horas simuladas con semilla 42 a 300× (unos 4,8 minutos).
El servicio temporal `prepare` termina con código 0 al publicar la hora común.
Los doce nodos siguen disponibles después de confirmar el último bloque.

En otra terminal, desde la misma carpeta:

```bash
docker compose ps -a
curl -fsS http://127.0.0.1:8001/status
curl -fsS http://127.0.0.1:8002/status
make check-mounts
```

N1 y N2 publican la [API](src/rioabierto/api/README.md) en `8001` y `8002`.
`make check-mounts` revisa los archivos y permisos desde cada contenedor.
Ejecuta `docker compose down` para cerrar la red y conservar los datos.
Consulta [volúmenes, reinicios y episodios nuevos](src/rioabierto/node/README.md#despliegue-con-compose)
para cambiar la semilla o la escala. Se necesita soporte de `volume.subpath`;
el despliegue se probó con Docker Engine 29.10.2 y Compose 5.8.1 en Linux.

## Red local

Con Python 3.11 o superior y las dependencias de `requirements.txt` instaladas, ejecuta
`make run` desde la raíz. Prepara el escenario base, inicia un proceso por nodo y muestra
la altura, las lecturas confirmadas y el hash final. El episodio dura unos 4,8 minutos
a escala 300×. Para una [prueba corta](src/rioabierto/node/README.md#ejecutar-la-red-local)
usa una carpeta de ejecución diferente.

Para consultar la red durante el episodio y después del último bloque, usa `make api`.
En otra terminal prueba `curl http://127.0.0.1:8001/status` para N1 o cambia el puerto
a `8002` para N2. Cierra la red con `Ctrl+C`.

## Panel de visualización

Con `docker compose up --build` o `make api` en marcha, abre el panel de
[N1](http://127.0.0.1:8001/panel/) o [N2](http://127.0.0.1:8002/panel/).
Cada uno consulta la API de su propio nodo cada dos segundos y actualiza las series
cuando cambia el último bloque. Antes de la primera confirmación verás **Sin datos**.
En el escenario base un bloque cubre una hora simulada, unos 12 segundos reales a 300×.

En **Mapa**, selecciona una estación sobre el río o desde el menú. La posición
horizontal corresponde a la distancia en kilómetros desde S0. En pantallas pequeñas
puedes desplazar el mapa. El relieve es una ilustración. Los puntos muestran el
estado de cada estación y el color del cauce entre ellos es una interpolación visual
de las alertas sin marca `FLAGGED`. Solo hay mediciones en las estaciones.

En **Propagación**, cada fila representa una estación y cada columna un instante de
muestreo, con cinco minutos entre muestras en el escenario base. Pulsa una celda
para seleccionar estación e instante. Puedes volver al mapa con la misma selección.
Las dos vistas usan las lecturas confirmadas que publica el nodo.

Al pasar el cursor sobre una curva puedes comparar pH, manganeso y cobre en el mismo
instante. Los huecos indican muestras ausentes y los puntos morados indican marcas
de validación.

Para seguir el pulso aguas abajo, pulsa **Reproducir** desde el final del episodio.
El reloj recorre una muestra cada 150 ms. Compara el aumento de Mn en S0, S5 y S8:
la subida aparece más tarde y con menor intensidad a medida que el pulso avanza.
También puedes mover el control de tiempo o pulsar una curva. **Último dato** vuelve
a seguir las confirmaciones del nodo.

### Umbrales del panel

| Indicador | Advertencia | Crítico |
|---|---:|---:|
| pH | < 6,5 | < 5,5 |
| Manganeso (Mn) | ≥ 0,5 mg/L | ≥ 2 mg/L |
| Cobre (Cu) | ≥ 0,1 mg/L | ≥ 0,35 mg/L |

Estos umbrales son ilustrativos del laboratorio y carecen de valor normativo.
Se aplican antes de redondear los valores para mostrarlos. Prevalece el nivel más
grave: **Crítico** (rojo), **Advertencia** (ámbar) o **Normal** (verde).
**FLAGGED** (morado) tiene prioridad en el mapa si la cadena registra una
inconsistencia. El detalle bajo los gráficos conserva el nivel medido e indica las
reglas activadas, incluidas las marcas retroactivas. Una lectura `ACCEPTED` puede
mostrar un nivel crítico. Si falta la muestra, el estado es **Sin datos** (gris).

**Descargar CSV** exporta la estación y el intervalo visibles (3, 6, 12 horas o todo
el historial). **Descargar prueba** guarda la prueba JSON de la lectura seleccionada.
Compruébala con [el verificador y el génesis de esa ejecución](src/rioabierto/api/README.md#verificar-una-lectura-del-despliegue-con-compose).

El panel utiliza HTML, CSS, JavaScript y recursos gráficos locales. Para ejecutar las pruebas
adicionales de umbrales y series con Node.js 22.7 o superior:

```bash
make test-panel
```

## Pruebas e integración continua

Desde la raíz del repositorio, con Python 3.11 o superior y `make`:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
make test
```

`make test` ejecuta todas las pruebas Python con `pytest`. Para repetir solo la
integración, usa `make test-integration`. Los nodos se lanzan como procesos locales
con puertos TCP asignados por el sistema y archivos temporales. Puedes ejecutar las
pruebas sin levantar Compose.

| Comprobación | Evidencia en `tests/` |
|---|---|
| Series reproducibles, llegada y atenuación del pulso nominal | `unit/simulation/test_generator.py` |
| Hash y firma con distinto orden de claves, inclusión y cambio de un bit | `unit/chain/test_canonical.py`, `unit/chain/test_merkle.py` |
| Rechazo de tres votos cuando se requieren cuatro y voto negativo por marcas incorrectas | `unit/chain/test_ledger_and_sync.py`, `unit/validation/test_rules.py` |
| Deduplicación y detección de un par que deja de responder | `unit/p2p/test_broadcast.py`, `unit/p2p/test_membership.py` |
| R2 acepta el pulso nominal y detecta un subreporte de Mn en S1 | `integration/test_river_validation.py` |
| Doce procesos distintos confirman el mismo bloque con quórum | `integration/test_node_processes.py` |
| Cinco procesos, consultas HTTP a N1 y N2 y verificación independiente | `integration/test_http.py` |

El control de R2 compara S0 a las 04:00 con S1 a las 04:40. Para esos 4 km, el
[margen con κ = 3](experiments/security/README.md#qué-decide-un-validador) es de
unos 0,457 mg/L de Mn. Al restar 0,65 mg/L únicamente en S1 se supera el margen.

La prueba HTTP sigue `S5:0` desde la entrada de la estación hasta la cadena confirmada.
Compara JSON y CSV, consulta las cabeceras y descarga una prueba de cada nodo completo.
Ejecuta `verify.py` con `python -I` y el génesis guardado antes del arranque. Cada prueba
debe aceptarse y su copia con un bit alterado en el camino de Merkle debe rechazarse.

[GitHub Actions](.github/workflows/ci.yml) ejecuta dos comprobaciones en paralelo al
abrir, reabrir o actualizar un PR y al subir cambios a `develop` o `main`:
**Pruebas con Python 3.11** (`make test`, incluida la integración) y **Pruebas del
panel** (`make test-panel`, Node.js 22). Node.js solo hace falta para probar el
JavaScript. Antes de fusionar, revisa ambos resultados en **Checks** del PR.

## Experimentos

Desde la raíz, en el entorno virtual:

```bash
python -m pip install -r requirements-experiments.txt
make experiments SEED=42
```

`make security` reproduce A1–A5 y la curva de R2. `make performance` mide las redes
de 12, 22 y 42 procesos, compara el tráfico con y sin deduplicación y repite A3 con
doce procesos y cambio automático de ronda. `make experiments` ejecuta ambos grupos
y reemplaza sus resultados de ejemplo. Usa una máquina sin otras pruebas de carga
durante las mediciones.

[Método y límites de las mediciones](experiments/performance/README.md) ·
[CSV y figuras de rendimiento](results/performance) ·
[CSV y figuras de seguridad](results/security)

## Validación y seguridad

[Reglas, parámetros, experimentos A1–A5 y aporte al informe](experiments/security/README.md) · [Resultados](results/security)

| Integrante | Rol | Responsabilidades |
| --- | --- | --- |
| Benjahern | 4 | Validación espacial y temporal, integración con PoA, experimentos de seguridad y métricas de detección |
