# Escenarios de simulación de RíoAbierto

## ¿Qué hay en el escenario base?

En [`base.json`](./base.json) definimos cómo se ve un día en el río: cuándo empieza la descarga, cómo viaja aguas abajo y qué puede medir cada estación.

- **`time` — ¿Cuánto dura ese día?** A escala 300×, cada segundo real equivale a 5 minutos en el río. Así que en 12 segundos cubrimos una hora simulada, justo la ventana de un bloque. El día completo dura 4 minutos y 48 segundos.
- **`river` — ¿Qué pasa con la descarga?** Empieza a las 02:00 y tarda una hora en alcanzar su máximo en el origen. `background` indica el nivel de fondo y `delta` cuánto cambia con la descarga. Ojo con el signo: el manganeso (`mn`) y el cobre (`cu`) suben, mientras que el pH baja. El efecto se atenúa con la distancia y puede variar de un tramo a otro.
- **`sensor_classes` — ¿Qué tan precisas son las mediciones?** Todas las clases tienen algo de ruido. Además, cada estación ciudadana tiene un 25 % de probabilidad de sufrir deriva, quedarse congelada en un valor o registrar picos durante el día. Incluso si le toca un día sin fallas, puede perder una muestra: ese 2 % se sortea por separado en cada medición.
- **`stations` — ¿Quién mide y dónde?** Las diez estaciones están ordenadas desde la descarga (S0, km 0) hasta S9 (km 75). `is_validator` indica cuáles también votan bloques: S2, S5 y S8.

Por ejemplo, S5 está a 30 km de la descarga. A 6 km/h, el pulso tarda 5 horas en llegar. Si dejamos de lado la variación entre tramos, en S5 el cambio empieza a las **07:00** y alcanza la meseta a las **08:00**.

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

- **Deriva:** sorteamos el inicio entre los instantes de muestreo, dejando al menos un intervalo para que el sesgo crezca cuando la duración lo permite. Marcamos `drift` cuando el sesgo del pH deja de ser cero.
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
