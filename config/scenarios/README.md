# Escenarios de simulación de RíoAbierto

## ¿Cómo ejecuto el simulador desde la terminal?

Desde la raíz del repositorio, usa Python 3.11 o posterior. `PYTHONPATH=src` le indica a Python dónde encontrar `rioabierto`. Para generar un día completo con las diez estaciones:

```bash
PYTHONPATH=src python -m rioabierto.simulation.cli \
    --scenario config/scenarios/base.json --seed 42 --output-dir data/base-42
```

El comando guarda las 2.846 lecturas en `data/base-42/readings/` y los 2.880 registros de evaluación en `data/base-42/truth/truth.jsonl`. Las 34 pérdidas explican la diferencia. La generación termina en cuanto se guardan los archivos.

Para ver cómo salen las lecturas de S5 durante los primeros 15 minutos simulados, guarda un episodio corto en otra carpeta:

```bash
PYTHONPATH=src python -m rioabierto.simulation.cli \
    --duration-hours 0.25 --time-scale 3000 --play S5 --output-dir data/prueba-s5
```

Este ejemplo genera el episodio corto de todas las estaciones y reproduce solo S5. Verás tres lecturas con `timestamp` 0, 300 y 600, separadas por 0,1 segundos reales. Con `--play`, las lecturas salen en formato JSONL por la salida estándar y el resumen va por la salida de errores. Así puedes redirigir las lecturas a un archivo sin mezclar el resumen.

Si omites las opciones, se usa `config/scenarios/base.json`, semilla 42 y carpeta `data/`. La duración y la escala se toman del escenario. `--time-scale` controla la reproducción y se puede cambiar sin alterar las mediciones. **Reutilizar la carpeta de salida reemplaza las series anteriores.** Para consultar todas las opciones, ejecuta `PYTHONPATH=src python -m rioabierto.simulation.cli --help`.

## ¿Qué hay en el escenario base?

En [`base.json`](./base.json) definimos cómo se ve un día en el río: cuándo empieza la descarga, cómo viaja aguas abajo y qué puede medir cada estación.

- **`time` — ¿Cuánto dura ese día?** A escala 300×, cada segundo real equivale a 5 minutos en el río. Así que en 12 segundos cubrimos una hora simulada, justo la ventana de un bloque. El día completo dura 4 minutos y 48 segundos.
- **`river` — ¿Qué pasa con la descarga?** Empieza a las 02:00 y tarda una hora en alcanzar su máximo en el origen. `background` indica el nivel de fondo y `delta` cuánto cambia con la descarga. Ojo con el signo: el manganeso (`mn`) y el cobre (`cu`) suben, mientras que el pH baja. El efecto se atenúa con la distancia y puede variar de un tramo a otro.
- **`sensor_classes` — ¿Qué tan precisas son las mediciones?** Todas las clases tienen algo de ruido. Además, cada estación ciudadana tiene un 25 % de probabilidad de sufrir deriva, quedarse congelada en un valor o registrar picos durante el día. Incluso si le toca un día sin fallas, puede perder una muestra: ese 2 % se sortea por separado en cada medición.
- **`stations` — ¿Quién mide y dónde?** Las diez estaciones están ordenadas desde la descarga (S0, km 0) hasta S9 (km 75). `is_validator` indica cuáles también votan bloques: S2, S5 y S8.

Por ejemplo, S5 está a 30 km de la descarga. A 6 km/h, el pulso tarda 5 horas en llegar. Si dejamos de lado la variación entre tramos, en S5 el cambio empieza a las **07:00** y alcanza la meseta a las **08:00**.

## ¿Cómo comparo 10, 20 y 40 estaciones?

Para la sección 7.1, cada escenario conserva las estaciones del anterior y agrega estaciones ciudadanas sin voto. Se mantienen los 75 km de río, los parámetros nominales, las clases de sensor y los 288 instantes diarios por estación. S2, S5 y S8 siguen siendo las estaciones validadoras. N1 y N2 no tienen sensores y quedan fuera del conteo.

Desde la raíz del repositorio, guarda cada ejecución en su propia carpeta:

```bash
PYTHONPATH=src python -m rioabierto.simulation.cli --scenario config/scenarios/base.json --seed 42 --output-dir data/base-42
PYTHONPATH=src python -m rioabierto.simulation.cli --scenario config/scenarios/scale_20.json --seed 42 --output-dir data/scale-20-42
PYTHONPATH=src python -m rioabierto.simulation.cli --scenario config/scenarios/scale_40.json --seed 42 --output-dir data/scale-40-42
```

Resultados para 24 horas con semilla 42:

| Escenario | Estaciones | Ciudadanas | Muestras previstas | Lecturas generadas | Pérdidas |
|---|---:|---:|---:|---:|---:|
| [base.json](./base.json) | 10 | 6 | 2.880 | 2.846 | 34 |
| [scale_20.json](./scale_20.json) | 20 | 16 | 5.760 | 5.666 | 94 |
| [scale_40.json](./scale_40.json) | 40 | 36 | 11.520 | 11.311 | 209 |

Para ubicar cada estación nueva elegimos el tramo más largo. Si hay empate, usamos el más cercano a la descarga. Colocamos la estación en el punto medio, redondeado hacia abajo al múltiplo de 0,5 km más cercano. A la velocidad nominal de 6 km/h, cada medio kilómetro equivale a un intervalo de muestreo de cinco minutos.

**Para R2, busca la vecina aguas arriba por `position_km`.** Por ejemplo, antes de S5 (km 30) está S4 (km 22) en el escenario base, S14 (km 26) con 20 estaciones y S28 (km 28) con 40. Los identificadores se conservan aunque cambien las vecinas.

Al dividir un tramo se sortean parámetros efectivos para los nuevos pares de estaciones. Por eso una misma estación puede medir concentraciones distintas al cambiar de escenario, incluso con la misma semilla. Al repetir el mismo escenario y semilla se reproducen los archivos. La latencia y la sobrecarga se medirán cuando estas series circulen por la red.

## ¿Qué cambia de un tramo a otro?

Entre S0 y S1 hay 4 km y entre S1 y S2 hay otros 5 km. Para llegar a S2 sumamos el tiempo que toma recorrer cada tramo a su propia velocidad. Si en el primer tramo queda el 90 % del efecto de la descarga y en el segundo queda el 80 % de lo que entró, a S2 llega el 72 % del efecto original.

`river.segment_variability` controla cuánto varían las condiciones. Multiplicamos cada valor nominal por `exp(η)`, donde `η` se toma de una distribución normal de media cero. La desviación estándar es `log_velocity_stddev` (0,10) para la velocidad y `log_attenuation_stddev` (0,15) para cada coeficiente de atenuación de Mn, Cu y pH.

Generamos los tramos una vez al inicio del episodio y los reutilizamos para todas las estaciones y horas. La semilla, los identificadores de las dos estaciones y el parámetro determinan cada sorteo. Los valores nominales de `base.json` se conservan para la validación.

Para comparar el modelo nominal con dos recorridos de S0 a S5, ejecutar desde la raíz del repositorio:

```bash
PYTHONPATH=src python - <<'PY'
import json
from pathlib import Path
from rioabierto.simulation.river import generate_segments, segment_transport, true_concentration

scenario = json.loads(Path("config/scenarios/base.json").read_text(encoding="utf-8"))
river = scenario["river"]

print("S5 a las 08:00 sin variabilidad:", true_concentration(8, 30, river))

seed = 42
while seed <= 43:
    segments = generate_segments(scenario, seed)
    delay, mn_factor, cu_factor, ph_factor = segment_transport(30, segments)
    print(f"Semilla {seed}, retardo hasta S5: {delay:.3f} h")
    print("S5 a las 08:00 con variabilidad:", true_concentration(8, 30, river, segments=segments))
    seed += 1
PY
```

El ciclo diurno del pH está activo en los tres casos. Para reproducir el ejemplo simplificado de la sección 4.2, usar el modelo nominal y poner la amplitud del ciclo en cero en una copia de la configuración.

## ¿Cómo se sortean las fallas?

La sección 4.3 distingue tres sorteos. Solo se aplican a las estaciones ciudadanas.

| Cuándo se sortea | Probabilidad base | Qué ocurre |
|---|---:|---|
| Una vez por estación y episodio | 25 % | Se asigna una de estas fallas: deriva, congelamiento o picos |
| En cada muestra de una estación a la que le tocaron picos | 1 % | Un factor uniforme entre 8 y 12 multiplica el error de los tres sensores |
| En cada muestra de cualquier estación ciudadana | 2 % | La estación omite la emisión, tenga o no otra falla |

El 2 % es la probabilidad de perder cada muestra. Por ejemplo, las seis estaciones ciudadanas tienen 1.728 oportunidades de emitir en un día. Con la semilla 42 se pierden 34 (1,97 %) y con la 43 se pierden 36 (2,08 %). En ambos casos usamos el mismo `dropout_probability_per_sample` de `base.json`.

### Decisiones del simulador

`select_fault()` elige entre las tres fallas con la misma probabilidad una vez que a la estación le toca fallar. La semilla y el identificador de la estación permiten repetir ese sorteo. Para cada muestra, `measure_sample()` devuelve la medición y, por separado, la etiqueta para el evaluador.

- **Deriva:** solo afecta al pH, a razón de 0,03 unidades por hora. Sorteamos el inicio entre los instantes de muestreo, dejando al menos un intervalo para que el sesgo crezca cuando la duración lo permite. Marcamos `drift` cuando el sesgo del pH deja de ser cero.
- **Congelamiento:** sorteamos el inicio después de la primera emisión, dejando espacio para las tres horas completas siempre que sea posible. Si el episodio termina antes, solo observamos la parte que alcanza a ocurrir. Sin una emisión previa y otro instante disponible, omitimos el congelamiento.
- **Picos:** el sorteo del 1 % se hace desde la primera muestra. Solo marcamos `spikes` en las mediciones cuyo error se amplificó.
- **Pérdida:** usamos un sorteo independiente por semilla, estación y secuencia. Si sale `dropout`, la medición queda en `None`, avanza la secuencia y conservamos la última lectura que sí se emitió. La pérdida tampoco alarga una falla en curso.

## ¿Cómo genero un día completo?

Desde la raíz del repositorio, este ejemplo genera las diez series en memoria y muestra la lectura de S5 a las 08:00:

```bash
PYTHONPATH=src python - <<'PY'
import json
from pathlib import Path
from rioabierto.simulation.generator import generate_episode

scenario = json.loads(Path("config/scenarios/base.json").read_text(encoding="utf-8"))
episode = generate_episode(scenario, seed=42)

print("Instantes previstos:", len(episode.truth))
print("Lecturas de S1:", len(episode.readings["S1"]))
print("S5 a las 08:00:", episode.readings["S5"][96])
PY
```

`episode.readings` agrupa las mediciones por estación. Cada lectura lleva `station_id`, `seq`, `timestamp` en segundos simulados desde el inicio del día, `mn` y `cu` en mg/L y `ph`. La secuencia empieza en cero y avanza cada cinco minutos aunque la muestra se pierda. Por eso en S1 con semilla 42 se pasa de la lectura 97 a la 99. En S5 coinciden la posición en la lista y la secuencia porque las estaciones institucionales emiten todas sus muestras.

`episode.truth` conserva los 2.880 instantes previstos para el evaluador, incluidos los 34 que se perdieron. Para reproducir el episodio también quedan disponibles la semilla (`seed`), los tramos del río (`segments`) y las fallas asignadas (`faults`). A cada estación se le entrega únicamente su lista de `readings`.

## ¿Cómo guardo las lecturas y el registro de verdad?

Desde la raíz del repositorio, este ejemplo guarda el episodio de la semilla 42 en `data/`:

```bash
PYTHONPATH=src python - <<'PY'
import json
from pathlib import Path
from rioabierto.simulation.generator import generate_episode
from rioabierto.simulation.truth import save_episode

scenario = json.loads(Path("config/scenarios/base.json").read_text(encoding="utf-8"))
episode = generate_episode(scenario, seed=42)
save_episode(episode)
PY
```

Cada archivo JSONL contiene un objeto JSON por línea. Al repetir la exportación se reemplazan los archivos del episodio anterior. Para conservar varias ejecuciones o cambiar de conjunto de estaciones, usa una carpeta distinta, por ejemplo `save_episode(episode, "data/base-42")`.

| Archivo | Quién lo usa | Contenido |
|---|---|---|
| `data/readings/S0.jsonl` a `data/readings/S9.jsonl` | Cada estación recibe solo su archivo | Las lecturas que debe emitir, con su secuencia y hora originales |
| `data/truth/truth.jsonl` | Solo el evaluador experimental | Un registro por instante previsto con `station_id`, `seq`, `timestamp`, `true_values`, `reported` y `label` |
| `data/truth/parameters.json` | Solo el evaluador experimental | Semilla, escenario usado, parámetros efectivos por tramo y fallas asignadas por estación |

Por ejemplo, a las 08:10 se pierde la muestra 98 de S1. En `S1.jsonl` se pasa de la 97 a la 99. En `truth.jsonl` la muestra 98 conserva los valores reales del río, con `reported: null` y `label: "dropout"`. Para cruzar los archivos se usa el par `station_id` y `seq`, ya que los números de línea pueden diferir.

Git y Docker ignoran `data/`. Al desplegar la red, cada estación debe montar únicamente su archivo de lecturas. Ningún nodo debe tener acceso al directorio `truth/`. Consulta el [formato de las lecturas y el caso de prueba](../../src/rioabierto/simulation/README.md) para integrar los demás componentes.

## ¿Cómo se controla la velocidad de emisión?

`generate_episode()` calcula las series de una sola vez. Después, `SimulationClock` usa el `timestamp` de cada lectura para decidir cuándo le toca salir. A 300×, si se pierde la muestra 98 de S1, pasan dos segundos reales entre las lecturas 97 y 99.

| Tiempo simulado | 300× (escala base) | 3000× (modo rápido) |
|---|---:|---:|
| 5 minutos entre muestras | 1 s | 0,1 s |
| 1 hora por ventana de 12 muestras | 12 s | 1,2 s |
| 24 horas de episodio | 288 s | 28,8 s |

Este ejemplo reproduce 15 minutos de S5 desde la raíz del repositorio. La función `emit` imprime la lectura en pantalla y permite probar el reloj sin levantar la red.

```bash
PYTHONPATH=src python - <<'PY'
import asyncio
import json
from pathlib import Path
from rioabierto.simulation.clock import SimulationClock
from rioabierto.simulation.generator import generate_episode

scenario = json.loads(Path("config/scenarios/base.json").read_text(encoding="utf-8"))
scenario["time"]["duration_hours"] = 0.25
episode = generate_episode(scenario, seed=42)
clock = SimulationClock(scenario["time"], time_scale=3000)

async def emit(reading):
    print(reading["seq"], reading["timestamp"], reading["ph"])

asyncio.run(clock.play(episode.readings["S5"], emit))
PY
```

Si omites `time_scale`, el reloj toma la escala del escenario. Cambiarla conserva los valores y las marcas de tiempo de las mediciones. La primera lectura sale al inicio si su `timestamp` es cero. El episodio termina al completar su duración, incluso si la última muestra se perdió.

Para coordinar varias estaciones, `play()` admite `start_at` con la misma hora de inicio en segundos Unix. Cada proceso calcula cuánto falta para empezar y usa un reloj monotónico para las esperas. Si un envío tarda más de lo previsto, la siguiente lectura pendiente sale en cuanto sea posible y las demás mantienen su horario original.
