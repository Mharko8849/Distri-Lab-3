# Simulador del río · Rol 1

El simulador calcula las series de Mn, Cu y pH antes de levantar la red. Cada estación recibe su propia serie y usa el reloj para emitir las lecturas. El evaluador conserva por separado la información que necesita para medir las fallas.

## Generar un día

Desde la raíz del repositorio, con Python 3.11 o superior:

```bash
PYTHONPATH=src python -m rioabierto.simulation.cli \
    --scenario config/scenarios/base.json --seed 42 --output-dir data/base-42
```

El simulador usa la biblioteca estándar de Python. Este comando genera 2.846 lecturas para diez estaciones. De las 2.880 muestras previstas, 34 se pierden antes de llegar a la red. Usa una carpeta distinta para conservar otra ejecución.

Para usarlo desde Python, [consulta los ejemplos del módulo, el reloj y los escenarios](../../../config/scenarios/README.md). El recorrido es `generate_episode(scenario, seed)` → `save_episode(episode, output_dir)` → reproducción de cada serie con `SimulationClock.play()`.

## Caso corto para probar una estación

```bash
PYTHONPATH=src python -m rioabierto.simulation.cli \
    --seed 42 --duration-hours 0.5 --time-scale 3000 \
    --output-dir data/media-hora --play S9
```

Se guardan las diez series, con 58 lecturas y dos pérdidas. En pantalla se reproduce S9 durante 0,6 segundos. Para probar el transporte se pueden usar directamente estos dos archivos públicos:

| Archivo de referencia | Secuencias | Qué comprobar |
|---|---|---|
| [S5.jsonl](../../../tests/fixtures/simulation/S5.jsonl) | 0, 1, 2, 3, 4, 5 | Hay una emisión cada 300 segundos simulados |
| [S9.jsonl](../../../tests/fixtures/simulation/S9.jsonl) | 0, 1, 3, 5 | El sensor se congela en la secuencia 1 y pierde la 2 y la 4 |

En S9 los cuatro registros tienen los mismos valores químicos y corresponden a cuatro lecturas distintas. A escala 3000× salen a los 0, 0,1, 0,3 y 0,5 segundos. Si se reenvía una copia de la secuencia 3, la estación receptora debe reconocer ese duplicado.

La duración influye en el sorteo del inicio de las fallas. Para reproducir este ejemplo usa media hora desde el principio. Recortar el archivo de un día puede dar otros valores.

## Qué recibe cada componente

En `readings/<station_id>.jsonl` hay una lectura sin firmar por línea. Esta es la primera de S9 en el caso corto:

```json
{"station_id": "S9", "seq": 0, "timestamp": 0, "mn": 0.0, "cu": 0.01494675666276419, "ph": 7.973322239853614}
```

| Campo | Tipo JSON | Significado |
|---|---|---|
| `station_id` | Cadena | Identificador registrado en el escenario |
| `seq` | Entero | Secuencia desde cero por estación; se reserva aunque se pierda la muestra |
| `timestamp` | Número | Segundos simulados desde el inicio del episodio |
| `mn`, `cu` | Número | Concentraciones en mg/L, mayores o iguales a cero |
| `ph` | Número | pH entre 0 y 14, sin unidad |

- **Red:** la clave de una lectura dentro del episodio es `(station_id, seq)`. Programa los envíos con `timestamp`. A 300×, cinco minutos simulados equivalen a un segundo real.
- **Cadena:** la estación firma la lectura definitiva antes de transmitirla. Conserva la precisión de los valores para la serialización canónica. El génesis utiliza los parámetros nominales del escenario.
- **Validación:** para R2, ordena las estaciones por `position_km`. Los archivos de `truth/` quedan fuera de las entradas de R1, R2 y R3.
- **Despliegue:** genera las series antes de iniciar los nodos. Monta en cada estación solo su archivo de lecturas, en modo de solo lectura. N1 y N2 carecen de sensor.

## Datos para el informe

En el escenario base, los instantes van de 00:00 a 23:55 cada cinco minutos. Cada ventana agrupa 12 intervalos, incluso si una estación pierde muestras. Son 24 ventanas por día y 288 segundos reales a 300×. A 3000× el mismo día dura 28,8 segundos.

La carpeta `truth/` contiene dos archivos privados:

- `truth.jsonl`: por cada `(station_id, seq)` guarda `timestamp`, `true_values`, `reported` y `label`. Una muestra sin falla lleva `label: null`. Las etiquetas del simulador son `drift`, `stuck_at`, `spikes` y `dropout`. En una pérdida, `reported` vale `null`.
- `parameters.json`: conserva `seed`, el escenario completo en `scenario`, los tramos efectivos en `segments` y el plan de cada estación en `faults`. El plan indica la falla asignada; `label` indica qué ocurrió en una muestra concreta. La CLI registra la duración y la escala elegidas sin modificar el JSON original.

Para reproducir el episodio desde el evaluador, carga `parameters.json` y pasa `parameters["scenario"]` y `parameters["seed"]` a `generate_episode()`. Cambiar únicamente la escala de reproducción conserva todos los JSONL. Para comparar archivos byte por byte, usa la misma versión de Python y el mismo entorno.

### Comprobación de S5 a las 08:00

S5 está a 30 km. Con velocidad nominal de 6 km/h, el retardo es de 5 horas. La descarga comienza a las 02:00 y la subida tarda una hora. Por eso a las 07:00 llega el inicio del pulso y a las 08:00 comienza la meseta. La ecuación de la sección 4.2 da los siguientes resultados para la secuencia 96:

| Caso | Mn (mg/L) | Cu (mg/L) | pH |
|---|---:|---:|---:|
| Ejemplo del enunciado, sin variabilidad, ruido ni ciclo diurno | 2,87 | 0,203 | 6,90 |
| Modelo nominal calculado con esas condiciones | 2,865988 | 0,203359 | 6,896417 |
| Río con variabilidad y ciclo diurno, semilla 42 | 2,963244 | 0,181773 | 6,647365 |
| Lectura de S5 con ruido, semilla 42 | 2,970348 | 0,178392 | 6,666643 |

La tabla redondea solo para mostrar los resultados. En el episodio completo, las dos últimas filas se obtienen de `true_values` y `reported` en el registro de S5 con `seq` 96.

## Pruebas

Desde la raíz del repositorio, en Linux con `make`:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
make test
```

Para ejecutar solo las pruebas del simulador, usa `PYTHONPATH=src python -m pytest -q tests/unit/simulation`. Para revisar la propagación del pulso y el ejemplo numérico, usa:

```bash
PYTHONPATH=src python -m pytest -q \
    tests/unit/simulation/test_generator.py::test_nominal_pulse_at_every_station \
    tests/unit/simulation/test_river.py::test_true_concentration_s5_example
```
