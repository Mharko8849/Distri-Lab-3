# Verificar una lectura fuera de la red

Se necesitan Python 3.11 o superior, `verify.py`, `requirements.txt` y dos archivos JSON:

- **Génesis de confianza:** la cabecera pública guardada al preparar la red, con el registro de estaciones y validadores. Consíguela por separado. Si se toma directamente de la prueba, el nodo que responde podría elegir las claves que se van a aceptar.
- **Prueba:** la respuesta completa de `GET /proof/{reading_id}`. Incluye la lectura firmada, el camino de Merkle, la cabecera, el hash del bloque, las firmas del quórum y una copia del génesis que debe coincidir con la de confianza.

## Probar el ejemplo A2

Desde la raíz del repositorio, en Linux:

```bash
python -m venv .venv/verifier
.venv/verifier/bin/python -m pip install -r verifier/requirements.txt
.venv/verifier/bin/python -I verifier/verify.py results/security/A2/control.json --genesis results/security/A2/genesis.json
.venv/verifier/bin/python -I verifier/verify.py results/security/A2/alterada.json --genesis results/security/A2/genesis.json
```

El primer comando de verificación muestra `Prueba válida: S0:0 en el bloque 1` y termina con código **0**.
En el segundo archivo, el Mn de esa misma lectura aumentó en 1 mg/L después de firmarla.
El programa indica `Firma de la estación inválida` y termina con código **1**. El código **2** indica que faltan argumentos o que algún archivo no se pudo abrir.

Para repetirlo en otro equipo basta con copiar `verifier/` y los tres JSON de [A2](../results/security/A2/), ajustando las rutas. La opción `-I` hace que Python ignore `PYTHONPATH`. El verificador no importa módulos de los nodos ni necesita conexión a la red.

## Qué comprueba

1. Busca la estación en el génesis de confianza y verifica su firma Ed25519 sobre la lectura sin el campo `signature`.
2. Calcula la hoja con la lectura firmada y el prefijo `0x00`. En cada paso coloca el hash hermano a la izquierda o a la derecha y usa el prefijo `0x01`. La raíz obtenida debe coincidir con `merkle_root`.
3. Calcula el SHA-256 de la cabecera en JSON canónico, incluidos los estados de validación. Las firmas están fuera de la cabecera.
4. Verifica las firmas sobre el hash hexadecimal del bloque y exige `floor(2V/3) + 1` validadores autorizados distintos. Con cinco validadores se necesitan cuatro.

Una prueba válida acredita quién firmó la lectura y que un quórum confirmó el bloque que la contiene. No certifica la exactitud del sensor ni que el bloque pertenezca a la cadena más reciente.
