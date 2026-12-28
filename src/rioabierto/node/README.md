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
