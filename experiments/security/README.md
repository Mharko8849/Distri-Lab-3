# Validación y seguridad · Rol 4

## Cómo repetir los resultados

Desde la raíz, en el entorno virtual de Python 3.11+ del proyecto, ejecutar:

```bash
python -m pip install -r requirements-dev.txt -r requirements-experiments.txt
make test
make experiments
```

Sin Make, fijar `PYTHONPATH=src` (en PowerShell, `$env:PYTHONPATH="src"`) y ejecutar
`python -m pytest -q tests` y `python -m experiments.security --seed 42`.
El comando reemplaza los [CSV y figuras de seguridad](../../results/security).
Para probar solo las reglas y el evaluador, usar `python -m pytest -q tests/unit/validation`.
La prueba de red usa puertos TCP efímeros en 127.0.0.1, con varias instancias en un proceso.
El despliegue completo de 12 procesos corresponde a la integración con la plataforma.

## Qué decide un validador

[Ledger](../../src/rioabierto/chain/ledger.py) usa [RiverValidator](../../src/rioabierto/validation.py)
al proponer y al verificar. Solo intervienen génesis, bloques anteriores y lecturas candidatas.
El orden canónico es tiempo, estación y secuencia. Para una misma estación e instante se consulta
la última muestra indexada en ese recorrido. El resultado conserva el orden de la propuesta.
Por ejemplo, S0 con secuencia 0, Mn de 11 mg/L, Cu de 0,005 mg/L y pH 7,8 devuelve
`{"station_id":"S0","seq":0,"status":"FLAGGED","rules":["R1"],"retroactive":false}`.
Una lectura sin sospechas devuelve `ACCEPTED` y una lista vacía. Se conservan todas las reglas
en orden alfabético. Una discrepancia en las marcas firmadas implica voto negativo.
Todos los nodos deben usar los mismos umbrales desde el génesis. Una cadena previa creada con
aceptación automática puede fallar al revalidarse. Conservarla aparte y usar datos nuevos para la prueba.

* **R1.** Mn entre 0 y 10 mg/L, Cu entre 0 y 2 mg/L y pH entre 0 y 14.
  Los máximos de metales dejan margen sobre los picos nominales de 7,02 y 1,205.
  Para dos muestras separadas por exactamente 300 s se permiten saltos de 1,5 mg/L,
  0,35 mg/L y 1,2 unidades de pH, respectivamente. Superan el cambio de la subida nominal
  en cinco minutos más tres desviaciones del ruido diferencial ciudadano. Un hueco omite el salto.
  Son parámetros del simulador, sin interpretación sanitaria.
* **R2.** Para distancia d en km y velocidad v en km/h se buscan muestras de la vecina anterior
  a t − 3600d/v ± 600 s. Dos intervalos por lado absorben desfase de muestreo y variación del tránsito.
  Con a = exp(−λd) se proyecta cada valor y como fondo + (y − fondo)·a. El mínimo y el máximo
  se amplían en κ·√((aσ_anterior)² + σ_local²), suponiendo errores independientes.
  R2 compara la lectura directamente con los límites ampliados en las unidades de cada variable.
  Ambos extremos se aceptan. Así se evita que dividir por el ruido combinado convierta un valor
  justo en el límite en una falsa alarma por redondeo. Sin evidencia o en S0 se omite R2.
* **R3.** Seis muestras consecutivas cubren 25 minutos entre extremos. Una varianza poblacional
  inferior a 10⁻¹⁰ en cualquiera de las tres variables indica congelamiento. El umbral está por
  debajo del ruido nominal, aunque el recorte a cero también puede producir repeticiones.
  Se señala deriva si las seis desviaciones exceden la envolvente sin margen por más de 2σ
  del mismo lado. La persistencia permite usar un umbral menor que en R2. Un hueco reinicia la ventana.
* **Evidencia posterior.** Si en S1 persiste un exceso de Mn o Cu o un déficit de pH, se contrasta
  S0 con el retardo nominal. Se elige la muestra más cercana dentro de 150 s y se desempata por secuencia.
  La marca R3 se agrega a la propuesta actual o como entrada posterior ordenada por estación y secuencia.
  La altura del bloque que contiene la alerta identifica la detección. Se evitan duplicados retroactivos.
  Una diferencia también puede provenir de S1 o del modelo físico. No prueba intención.

## Resultados para el informe · escenario base, semilla 42

![Serie de manganeso y curva de detección](../../results/security/deteccion.png)

**A1.** Durante [3 h, 6 h) se limita Mn a 2 mg/L y Cu a 0,4 mg/L y se eleva el pH a un mínimo de 7
antes de firmar. El intervalo cubre la meseta del evento y los límites ocultan parte del pico sin salir
del rango físico. Se comparan dos episodios de 24 h con cuatro firmas por bloque horario.
El evaluador lee `truth.jsonl` en un directorio temporal separado. Cada par estación y secuencia
emitido se cuenta una vez, en la primera alerta. Los datos perdidos se excluyen.

En S0 hubo 36 verdaderos positivos, 251 verdaderos negativos, un falso positivo y ningún falso negativo.
TPR = TP/(TP+FN) = 100 % y FPR = FP/(FP+TN) = 0,397 %. La primera marca R1 se confirma a las 4 h,
60 minutos simulados después del inicio. R3 identifica muestras anteriores al recibir evidencia de S1.
La única falsa alarma corresponde al salto de vuelta al valor original a las 6 h.
Sin intervención, cero alertas sobre 288 muestras de S0. Sin positivos la TPR es indefinida.
[Conteos](../../results/security/A1.csv) · [Serie y primer aviso](../../results/security/S0.csv)

**Sensibilidad de R2.** Ensayo separado en S1, con la serie completa como propuesta de evaluación.
Se resta 0,65 mg/L de Mn entre las 4 y las 6 h, con piso cero. Se consideran positivas las muestras
intervenidas o con falla etiquetada y negativas las demás desde el primer retardo nominal (40 min).
En esta semilla, κ = 3 detectó 13 de 24 y marcó 1 de 253 negativas. κ = 2,5 detectó 21 y marcó 4.
Se mantiene κ = 3 para priorizar menos falsas alarmas. [Nueve puntos de la curva](../../results/security/R2.csv).
Una semilla no basta para generalizar estos porcentajes.

![Verificación, partición, autorización y selección de cadena](../../results/security/red.png)

* [A2](../../results/security/A2.csv). El experimento guarda la cabecera del génesis y las dos
  [pruebas de S0:0](../../results/security/A2/) y ejecuta [verify.py](../../verifier/README.md)
  en un proceso separado. El control del bloque 1 verifica. Al aumentar Mn en 1 mg/L después de
  firmar, falla la firma de la estación. El nodo nuevo descarta la copia alterada y alcanza la
  altura 2 con el mismo hash final que la fuente válida. `initial_height` y `original` describen
  la fuente al inicio, y `final_height` y `final_tip` corresponden al nodo tras la sincronización.
* [A3](../../results/security/A3.csv). Se reagrupan los transportes conservando motores y registros.
  Con tres validadores frente a dos y quórum cuatro, el grupo del propositor emitió tres votos y el otro cero.
  Se conservó la seguridad a costa del progreso. Al reconectar y avanzar una ronda, los cinco coincidieron
  en altura 1 y hash. La sincronización confirmó esa copia común.
* [A4](../../results/security/A4.csv). Una firma válida acredita el control de una clave. El registro del
  génesis admitió S1 y excluyó tres identidades nuevas de la propuesta. Un registro abierto sin autorización
  permitiría multiplicar identidades sin demostrar que representan estaciones físicas distintas.
* [A5](../../results/security/A5.csv). Un nodo nuevo recibió por TCP una copia completa junto a una alterada
  o una válida más corta. En ambos órdenes del selector ganó la cadena válida de altura 2. Con una sola
  fuente se detiene la sincronización. Sin una referencia honesta no se puede garantizar la actualidad.

**Problema del oráculo.** En A1 la propia estación firmó datos modificados y estos quedaron incluidos.
En A2 la modificación posterior se detectó. Un ciudadano puede verificar autoría e integridad,
pero la veracidad de una medición depende también del sensor y de la evidencia física disponible.
