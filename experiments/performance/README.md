# Rendimiento, escalabilidad y particiones

## Repetir las mediciones

Desde la raíz del repositorio, con Python 3.11 o superior:

```bash
python -m pip install -r requirements-experiments.txt
make performance SEED=42
```

El comando escribe en [`results/performance`](../../results/performance). Para
conservar el ejemplo y escribir en otra carpeta:

```bash
PYTHONPATH=src python -m experiments.performance --seed 42 --output-dir data/medicion-42
```

Se necesita una máquina capaz de ejecutar hasta 42 procesos de nodo simultáneos
además del lanzador. Los nodos usan TCP en `127.0.0.1`, puertos efímeros, su
propio almacenamiento temporal y el mismo motor de consenso del despliegue.
N1 y N2 mantienen la API activa. El lanzador les da un inicio común y espera a
que todos terminen con el mismo hash. Las mediciones no requieren Compose.

`run.json` registra semilla, versión de Python, parámetros y una huella SHA-256
de los archivos Python de `src/`, de este experimento y de los escenarios JSON.
La semilla reproduce las series. Las claves aleatorias, el orden de los mensajes,
el reparto de CPU y los tiempos cambian entre ejecuciones.

## Cómo leer los resultados

Se usan los escenarios `base`, `scale_20` y `scale_40`. Solo se acorta el episodio
a sus dos primeras horas simuladas: dos ventanas de doce muestras por estación a
300×, es decir, doce segundos reales por ventana. Los cinco validadores y el quórum
de cuatro se mantienen. Esta prueba mide el tráfico de la red antes de la subida
del pulso. La evaluación física y de detección usa el episodio completo en
[seguridad](../security/README.md).

![Latencia y sobrecarga por número de estaciones](../../results/performance/scalability.png)

### Ejemplo registrado con semilla 42

| Estaciones | Confirmadas / emitidas | Cobertura de difusión | Propagación mediana / P95 | Confirmación mediana / P95 | Finalización media | Mensajes por lectura |
|---:|---:|---:|---:|---:|---:|---:|
| 10 | 236 / 236 | 99,42 % | 27,9 / 69,9 ms | 6,70 / 12,19 s | 140 ms | 47,27 |
| 20 | 474 / 474 | 99,28 % | 85,4 / 162,2 ms | 6,46 / 12,39 s | 361 ms | 82,47 |
| 40 | 943 / 943 | 98,33 % | 229,0 / 1.572,8 ms | 7,47 / 13,24 s | 1.148 ms | 140,86 |

Al pasar de 10 a 40 estaciones, el bloque medio creció de 39.797 a 156.227 bytes.
El P95 de propagación aumentó más que la mediana: con 40 estaciones, una parte
de las recepciones tardó más de un segundo. Los procesos comparten la CPU del
equipo, por lo que la prueba no permite atribuir ese aumento exclusivamente a la red.
La mediana de confirmación se mantuvo cerca de la mitad de la ventana de 12 segundos.

Los datos anteriores corresponden a la ejecución entregada. Al repetirla,
consulta las cifras actualizadas en los CSV y las figuras.

| Archivo | Medida |
|---|---|
| `summary.csv` | Estaciones, procesos, lecturas generadas, emitidas y confirmadas, primeras recepciones y latencias |
| `readings_N.csv` | Una fila por emisión, secuencia, instante de emisión, envíos, bloque, confirmación y demora hasta cada par |
| `blocks.csv` | Propositor, ronda, hash, marcas de propuesta y confirmación, tamaño, firmas y lecturas de cada bloque |
| `dedup.csv` | Comparación por tamaño con topología fija, mismos mensajes, fanout y TTL |
| `partition.csv` | Grupo, PID, altura, ronda, hash, votos y envíos bloqueados por nodo y por fase de A3 |
| `partition_blocks.csv`, `partition_summary.csv`, `partition_readings.csv` | Las mismas mediciones de la red durante la ejecución separada de A3 |

**Reloj.** Los tiempos `*_ns` proceden de `monotonic_ns()` en la misma máquina.
Solo se interpretan diferencias dentro de la misma ejecución. Para obtener
milisegundos reales se divide la diferencia por un millón. Los `timestamp` de
los sensores pertenecen al reloj simulado.

**Propagación.** Se registra la emisión de cada `READING` firmado y la primera
recepción de su identificador en cada otro nodo, antes de validar el contenido.
Cada combinación lectura–destinatario aporta una observación. La celda del propio
emisor y las recepciones ausentes quedan vacías. El máximo de recepciones es
`emitidas × (procesos − 1)`. La cobertura es `received / expected`. Una lectura
puede llegar dentro de un bloque aunque el par no recibiera el mensaje original.

**Confirmación y finalización.** Se toma el primer anuncio `COMMIT` del hash que
quedó en la cadena común, emitido tras comprobar el quórum y guardar el bloque.
Desde la emisión de la lectura hasta ese anuncio se mide su confirmación, incluida
la espera hasta el cierre de la ventana. Desde el `PROPOSE` del mismo hash se mide
la finalización de la propuesta ganadora. Esta segunda métrica excluye las rondas
fallidas. El tamaño se calcula en bytes UTF-8 del JSON canónico de la cabecera y
el cuerpo guardados por N1, incluidas las firmas y excluido el génesis.

La mediana y el P95 se calculan sobre los casos observados. Para P95 se ordenan
los datos y se toma el puesto `ceil(0,95 × cantidad)`, contando desde uno.
Una lectura sin confirmar no se contabiliza como latencia cero. Se informan los
conteos para evitar que las pérdidas pasen inadvertidas. Con dos bloques por
tamaño las medias de finalización describen esta ejecución concreta.

## Sobrecarga y deduplicación

La red multiproceso utiliza fanout 4, TTL 8 y deduplicación. Se cuentan las tramas
`READING` enviadas con éxito, incluidos los reenvíos, divididas por las emisiones.
Los votos, las propuestas y los mensajes de mantenimiento quedan fuera de esa razón.

Para aislar el efecto de la deduplicación se hace una prueba TCP aparte con
`N + 2` instancias de membresía en un proceso. Se reutilizan las lecturas firmadas
de S0 incluidas en la cadena de cada tamaño. S0 ocupa la posición 0. Cada posición
`i` conoce hasta dos destinos: `(2i + 1) mod (N + 2)` y `(2i + 2) mod (N + 2)`.
Se excluyen el propio nodo, el origen y el salto anterior. Los contactos se fijan
mediante anuncios TCP y se conservan en ambas pasadas.

Solo en la segunda pasada se permite reenviar copias repetidas. El fanout 2 y el
TTL 6 limitan el tráfico a `2 + 4 + 8 + 16 + 32 + 64 = 126` envíos por lectura.
Se espera el fin de los reenvíos de cada mensaje antes de emitir el siguiente.
La aplicación sigue recibiendo una sola entrega por identificador. La comparación
válida es entre las dos filas de `dedup.csv` de igual tamaño: la red principal
usa otra topología y otros límites.

En el ejemplo de 42 procesos se entregaron las 24 lecturas a los 41 destinatarios
en ambas pasadas. Deduplicar redujo los envíos por lectura de 113 a 78, un 31 %.

## A3 · Partición de doce procesos

![Altura observada antes, durante y después del corte](../../results/performance/partition.png)

- A: **N1, S2, S5** y las estaciones S0, S1, S3.
- B: **N2, S8** y las estaciones S4, S6, S7, S9.

Los validadores aparecen en negrita. A 1200× el primer cierre ocurre a los
3 segundos reales y el segundo a los 6. Entre los segundos 5 y 7,5, el transporte
experimental descarta los envíos hacia puertos del otro grupo, incluidos gossip,
votos y sincronización. Las comunicaciones internas se mantienen. Es un corte
controlado de la aplicación; no se modifica la red del sistema operativo.

Se observa la altura antes del corte, después del segundo cierre con la red
dividida y al finalizar. Ningún grupo reúne las cuatro firmas. Ambos conservan
el primer bloque. Al volver la comunicación, el temporizador de consenso cambia
de ronda y un nuevo propositor puede reunir quórum. Los nodos comprueban la
propuesta y adoptan el mismo bloque. No se fuerza la ronda ni se copia una cadena
desde el lanzador.

`round` es la ronda actual, que vuelve a cero al confirmar. `block_round` identifica
la ronda del último bloque confirmado. `votes_h2` cuenta votos favorables emitidos
por ese nodo para la altura 2, acumulados entre rondas. El quórum se comprueba
por propuesta, nunca sumando votos de rondas distintas. `blocked` es acumulativo.
El experimento falla si cambia el primer hash durante el corte, falta evidencia
de bloqueo en algún sentido o la red no termina en la misma segunda cabecera.

En la ejecución entregada, S8 y N2 votaron durante el corte. La ronda 0 del segundo
bloque quedó sin quórum. Tras la reconexión, N1 propuso en la ronda 1 y el bloque
se guardó con cuatro firmas. A los 8,394 segundos desde el inicio ya habían
terminado los doce procesos con el mismo hash. Del total de 236 lecturas, 215
quedaron confirmadas. Las otras 21 correspondían a secuencias entre 20 y 23.
En `partition_readings.csv` todas ellas tienen vacías las columnas `N1_ms` y
`height`: el nuevo propositor no registró su recepción por difusión.

La coincidencia final de las cadenas no garantiza recuperar todas las mediciones
que quedaron aisladas al cerrarse su ventana. Este corte breve comprueba la
recuperación con contactos aún disponibles; una desconexión prolongada puede
requerir redescubrir pares.
