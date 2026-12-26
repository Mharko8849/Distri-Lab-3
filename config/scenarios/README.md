# Escenarios de simulación de RíoAbierto

## ¿Qué hay en el escenario base?

En [`base.json`](./base.json) definimos cómo se ve un día en el río: cuándo empieza la descarga, cómo viaja aguas abajo y qué puede medir cada estación.

- **`time` — ¿Cuánto dura ese día?** A escala 300×, cada segundo real equivale a 5 minutos en el río. Así que en 12 segundos cubrimos una hora simulada, justo la ventana de un bloque. El día completo dura 4 minutos y 48 segundos.
- **`river` — ¿Qué pasa con la descarga?** Empieza a las 02:00 y tarda una hora en alcanzar su máximo en el origen. `background` indica el nivel de fondo y `delta` cuánto cambia con la descarga. Ojo con el signo: el manganeso (`mn`) y el cobre (`cu`) suben, mientras que el pH baja. El efecto se atenúa con la distancia y puede variar de un tramo a otro.
- **`sensor_classes` — ¿Qué tan precisas son las mediciones?** Todas las clases tienen algo de ruido. Además, cada estación ciudadana tiene un 25 % de probabilidad de sufrir deriva, quedarse congelada en un valor o registrar picos durante el día. Incluso si le toca un día sin fallas, puede perder una muestra: ese 2 % se sortea por separado en cada medición.
- **`stations` — ¿Quién mide y dónde?** Las diez estaciones están ordenadas desde la descarga (S0, km 0) hasta S9 (km 75). `is_validator` indica cuáles también votan bloques: S2, S5 y S8.

Por ejemplo, S5 está a 30 km de la descarga. A 6 km/h, el pulso tarda 5 horas en llegar. Si dejamos de lado la variación entre tramos, en S5 el cambio empieza a las **07:00** y alcanza la meseta a las **08:00**.
