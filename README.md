# RíoAbierto · Laboratorio 3 de Sistemas Distribuidos

Diez estaciones miden pH, manganeso y cobre a lo largo de 75 km de río simulado.
Cada estación firma sus lecturas y las difunde por TCP. Cinco validadores revisan
los datos y confirman cada bloque con al menos cuatro firmas. Los nodos completos
N1 y N2 permiten consultar la cadena y descargar una prueba de cada lectura.

[Arranque](#dockerfile-y-docker-compose) · [API y verificación](#consultar-y-verificar-una-lectura) ·
[Parámetros](#escenario-base-y-parámetros) · [Panel](#panel-de-visualización) ·
[Pruebas](#pruebas-e-integración-continua) · [Experimentos](#experimentos) ·
[Equipo](#equipo-y-contribuciones)

## Dockerfile y Docker Compose

Desde la raíz del repositorio, con Docker Engine, Compose con soporte de
`volume.subpath` y los puertos 8001 y 8002 libres:

```bash
docker compose up --build
```

Compose prepara las claves y las series, espera a que se conecten los doce nodos y
arranca el episodio de 24 horas simuladas con semilla 42 a 300× (unos 4,8 minutos).
El servicio temporal `prepare` termina con código 0 al publicar la hora común.
Los doce nodos siguen disponibles después de confirmar el último bloque.

Abre el panel de [N1](http://127.0.0.1:8001/panel/) o
[N2](http://127.0.0.1:8002/panel/). Para revisar el despliegue, espera a que
aparezca `Nodos conectados: 12` y ejecuta en otra terminal desde la misma carpeta:

```bash
docker compose ps -a
curl -fsS http://127.0.0.1:8001/status
curl -fsS http://127.0.0.1:8002/status
make check-mounts
```

`make check-mounts` revisa los archivos y permisos desde cada contenedor de nodo.
Al terminar el episodio, los dos `/status` deben mostrar `height: 24`,
`state: "finished"` y el mismo `tip` (hash final). El despliegue se probó con
Docker Engine 29.10.2 y Compose 5.8.1 en Linux.

`docker compose down` cierra la red y conserva el volumen con las claves y la
cadena. Para probar otra semilla sin perder esos datos, usa un proyecto distinto
como en [volúmenes, reinicios y episodios nuevos](src/rioabierto/node/README.md#despliegue-con-compose).

## Consultar y verificar una lectura

Con Compose en marcha, espera a que `/status` indique una altura de al menos 1.
La [API de solo lectura](src/rioabierto/api/README.md) admite consultas sin
autenticación en ambos nodos. Este ejemplo toma los primeros diez minutos de S5
en segundos simulados, con ambos extremos incluidos, y descarga la prueba de su
primera lectura. Para comparar con N2 cambia el puerto a `8002`.

```bash
mkdir -p data
API=http://127.0.0.1:8001
curl -fsS "$API/stations"
curl -fsS "$API/readings?station=S5&from=0&to=600"
curl -fsS "$API/readings?station=S5&from=0&to=600&format=csv" -o data/S5.csv
curl -fsS "$API/chain/headers?from=1"
curl -fsS "$API/proof/S5:0" -o data/compose-proof.json
docker compose cp prepare:/data/run/genesis.json data/compose-genesis.json
```

El génesis de confianza procede del preparador del episodio. Usar como única
referencia el génesis incluido en la respuesta permitiría que el mismo servidor
eligiera las claves aceptadas. Con Python 3.11 o superior, comprueba los archivos
fuera de los nodos:

```bash
python -m venv .venv/verifier
.venv/verifier/bin/python -m pip install -r verifier/requirements.txt
.venv/verifier/bin/python -I verifier/verify.py data/compose-proof.json --genesis data/compose-genesis.json
```

Si la primera ventana incluye `S5:0`, el resultado es
`Prueba válida: S5:0 en el bloque 1`. Si la consulta devuelve `404`, comprueba la altura y elige un
`reading_id` presente en `/readings`. El [verificador independiente](verifier/README.md)
comprueba el registro y la firma de la estación, la inclusión de la lectura en
el árbol de Merkle, el hash de la cabecera y las firmas del quórum. Una prueba
válida acredita autoría e integridad. El sensor aún podría haber comunicado un
valor falso antes de firmarlo, como ocurre en [A1](results/security/A1.csv).

## Red local

Para ejecutar los procesos directamente en Linux, con Python 3.11 o superior y `make`:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
make run
```

`make run` prepara el escenario base, inicia un proceso por nodo y muestra
la altura, las lecturas confirmadas y el hash final. El episodio dura unos 4,8 minutos
a escala 300×. Para una [prueba corta](src/rioabierto/node/README.md#ejecutar-la-red-local)
usa una carpeta de ejecución diferente.

Para consultar la red durante el episodio y después del último bloque, usa `make api`.
En otra terminal prueba `curl http://127.0.0.1:8001/status` para N1 o cambia el puerto
a `8002` para N2. Cierra la red con `Ctrl+C`. Para verificar una prueba de esta
ejecución, usa `data/runs/base-42/genesis.json`. Si Compose ya ocupa los puertos,
ciérralo primero o [configura otros puertos](src/rioabierto/node/README.md#ejecutar-la-red-local).

## Escenario base y parámetros

| Componente | Configuración del despliegue |
|---|---|
| [Simulador](src/rioabierto/simulation/README.md) | Semilla 42, 24 h, una muestra cada 5 min, escala 300×. Un segundo real equivale a cinco minutos simulados |
| [Río y sensores](config/scenarios/README.md) | S0 minera, S2/S5/S8 institucionales y seis ciudadanas. Pulso desde las 02:00, velocidad nominal 6 km/h. Mn y Cu en mg/L, pH adimensional |
| [Red P2P](src/rioabierto/p2p/README.md) | N1 y N2 como contactos iniciales. Vista de hasta 8 pares, gossip a 2, pausas de 0,25 s entre rondas de gossip y de heartbeat, espera de respuesta de 3 s |
| Difusión | Hasta 4 destinatarios por salto, TTL 8, deduplicación por `message_id`. Si está disponible, el propositor ocupa uno de los cuatro cupos para lecturas |
| [Cadena y consenso](src/rioabierto/chain/README.md) | JSON canónico, SHA-256 y Ed25519. Ventanas de 12 intervalos, desde el inicio incluido hasta el fin excluido. PoA con S2, S5, S8, N1 y N2, quórum 4, cambio de ronda tras 2 s reales sin acuerdo |
| [Validación](experiments/security/README.md#qué-decide-un-validador) | R1: rangos y saltos. R2: envolvente de la estación anterior con δ = 10 min y κ = 3. R3: congelamiento y deriva en seis muestras consecutivas |

Con [el escenario base](config/scenarios/base.json) y semilla 42 se programan
2.880 muestras. Las pérdidas de los sensores dejan 2.846 lecturas para emitir.
Si una lectura llega tarde al propositor puede quedar fuera de su bloque.
Repetir el escenario y la semilla reproduce las series en el mismo entorno.
Cada despliegue nuevo genera claves aleatorias y puede producir otros hashes,
tiempos y totales confirmados.

**Ejemplo físico.** El pulso tarda `30 km / 6 km/h = 5 h` en alcanzar S5 en el
modelo nominal. Llega a las 07:00 y alcanza la meseta a las 08:00. La
[comprobación numérica de S5](src/rioabierto/simulation/README.md#comprobación-de-s5-a-las-0800)
compara el ejemplo del enunciado con la serie que incluye variabilidad y ruido.
Para seguir esa muestra hasta la cadena, busca `S5:96` una vez confirmado el
bloque 9. Las 08:00 equivalen a 28.800 segundos simulados y abren la ventana
de 08:00 a 09:00. Con semilla 42, la medición de Mn redondeada a seis decimales
es 2,970348 mg/L. Reutiliza el entorno y el génesis de la
[verificación con Compose](#consultar-y-verificar-una-lectura):

```bash
curl -fsS "http://127.0.0.1:8001/readings?station=S5&from=28800&to=28800"
curl -fsS http://127.0.0.1:8001/proof/S5:96 -o data/S5-96.json
.venv/verifier/bin/python -I verifier/verify.py data/S5-96.json --genesis data/compose-genesis.json
```

**Decisión de consenso.** El génesis fija quién puede votar. La prueba de
autoridad (PoA) permite que las instituciones registradas aprueben bloques
mediante firmas, sin la competencia de cómputo de la prueba de trabajo (PoW).
En cada altura `h` y ronda `r` propone el validador de índice `(h + r) mod 5`
en el orden del génesis, contando desde cero. Cada validador
recalcula las marcas antes de votar. Al sincronizar, el nodo contrasta copias de
al menos dos pares y elige la cadena válida de mayor altura. En caso de empate,
gana la de menor hash final.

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
| Verificador externo, ruta de Merkle alterada y firmas insuficientes | `unit/verifier/test_verify.py` |
| Cálculo de latencias, recepciones ausentes, partición y tráfico con y sin deduplicación | `unit/node/test_performance.py` |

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

### Evidencia e interpretación

| Experimento | Qué observar en los resultados de ejemplo con semilla 42 |
|---|---|
| [Escalabilidad](results/performance/scalability.png) | En dos horas simuladas por escenario, el P95 de propagación pasó de 69,9 ms con 10 estaciones a 1.572,8 ms con 40. El [resumen](results/performance/summary.csv) distingue primeras recepciones y lecturas confirmadas |
| [Deduplicación](results/performance/dedup.csv) | Con 40 estaciones, el tráfico bajó de 113 a 78 mensajes por lectura en una topología controlada con TTL 6 y fanout 2 |
| [A1: subreporte](results/security/A1.csv) | S0 firmó valores modificados entre las 03:00 y las 06:00. Se detectaron 36 de 36 intervenciones, con una falsa alarma y 60 min simulados hasta la primera alerta |
| [A2: alteración histórica](results/security/A2.csv) | El verificador rechazó la [prueba modificada](results/security/A2/alterada.json) y la sincronización descartó la copia alterada. La cadena válida conservó su hash |
| [A3: partición](results/performance/partition.csv) | Con 3 y 2 validadores, ningún grupo alcanzó 4 firmas. Los doce procesos conservaron el bloque 1 y confirmaron el mismo bloque 2 tras reconectarse. Quedaron fuera 21 de 236 lecturas |
| [A4: Sybil](results/security/A4.csv) y [A5: sincronización](results/security/A5.csv) | Se rechazaron tres identidades ajenas al registro. Frente a una copia inválida o más corta se conservó la cadena válida de mayor altura |
| [Sensibilidad de R2](results/security/deteccion.png) | En un ensayo separado en S1, reducir κ de 3 a 2,5 elevó las detecciones de 13 a 21 sobre 24 y las falsas alarmas de 1 a 4 sobre 253 |

Los [experimentos de seguridad](experiments/security/README.md) explican los
umbrales, las etiquetas y el cálculo de TPR, FPR y retardo. En A3, la ausencia
de quórum evitó confirmaciones incompatibles durante el corte (*safety*) y
detuvo el avance (*liveness*). El [ensayo con doce procesos](experiments/performance/README.md)
comprueba la recuperación automática al cambiar de ronda. Aunque las cadenas
volvieron a coincidir, el nuevo propositor no recibió a tiempo todas las lecturas.

## Equipo y contribuciones

| Nombre | Rol | Responsabilidades |
| --- | --- | --- |
| Marco Andrés Ortiz Santibáñez | 1 · Simulación y datos | Modelo del río, fallas, reloj, generador y CLI, verdad terreno y escenarios de 10, 20 y 40 estaciones |
| Nicolás Sarabia Aguilera | 2 · Red P2P | Transporte TCP, membresía, gossip, detección de caídas, difusión, deduplicación, sincronización y métricas de tráfico |
| Mateo Valle Lacourt | 3 · Cadena y consenso | Serialización canónica, firmas, Merkle, bloques, almacenamiento, consenso PoA, quórum y elección de cadena |
| Benjamin Hernandez Mendez | 4 · Validación y seguridad | Reglas R1–R3, marcas retroactivas, integración con el voto PoA, ataques A1–A5 y métricas de detección |
| Marco Andrés Ortiz Santibáñez | 5 · Plataforma, calidad y despliegue | Preparación y ejecución de nodos, API, verificador independiente, panel, Docker Compose, integración, CI y experimentos de rendimiento, escalabilidad y partición |

**Separación de los roles 1 y 5.** Marco cubre ambos roles. El simulador entrega
una serie sin firmar por estación y guarda `truth.jsonl` y `parameters.json`
aparte para el evaluador. La plataforma prepara las claves y el génesis, monta
en cada estación su propia entrada y arranca los procesos. Cada estación firma
al emitir. Los validadores usan el génesis, la cadena previa y la propuesta;
la API y el panel muestran los datos confirmados. Ningún nodo recibe la verdad
terreno en sus montajes de Compose.
