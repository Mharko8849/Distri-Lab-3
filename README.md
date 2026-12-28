# Distri-Lab-3

## RíoAbierto

- [Simulador del río: ejecución, pruebas y formato de las lecturas](src/rioabierto/simulation/README.md)
- [Escenarios de 10, 20 y 40 estaciones, parámetros del río y fallas](config/scenarios/README.md)
- [Transporte P2P y formato de los mensajes](src/rioabierto/p2p/README.md)
- [Cadena permisionada, árbol de Merkle y consenso PoA](src/rioabierto/chain/README.md)
- [Verificador independiente de lecturas y ejemplo de A2](verifier/README.md)
- [Preparación y ejecución local de la red con 12 procesos](src/rioabierto/node/README.md)
- [API HTTP y cinco endpoints](src/rioabierto/api/README.md)

## Red local

Con Python 3.11 o superior y las dependencias de `requirements.txt` instaladas, ejecuta
`make run` desde la raíz. Prepara el escenario base, inicia un proceso por nodo y muestra
la altura, las lecturas confirmadas y el hash final. El episodio dura unos 4,8 minutos
a escala 300×. Para una [prueba corta](src/rioabierto/node/README.md#ejecutar-la-red-local)
usa una carpeta de ejecución diferente.

Para consultar la red durante el episodio y después del último bloque, usa `make api`.
En otra terminal prueba `curl http://127.0.0.1:8001/status` para N1 o cambia el puerto
a `8002` para N2. Cierra la red con `Ctrl+C`.

## Pruebas e integración continua

Desde la raíz del repositorio, con Python 3.11 o superior y `make`:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
make test
```

[GitHub Actions](.github/workflows/ci.yml) ejecuta `make test` en Ubuntu con Python 3.11 al abrir, reabrir o actualizar un PR y al subir cambios a `develop` o `main`. Si llegan varios commits seguidos al mismo PR, se cancela la ejecución anterior para probar la última versión.

Antes de fusionar, revisa **Checks → Pruebas con Python 3.11** en el PR. Si falla, abre el paso que aparece en rojo para ver el error.

## Validación y seguridad

[Reglas, parámetros, experimentos A1–A5 y aporte al informe](experiments/security/README.md) · [Resultados](results/security)

| Integrante | Rol | Responsabilidades |
| --- | --- | --- |
| Benjahern | 4 | Validación espacial y temporal, integración con PoA, experimentos de seguridad y métricas de detección |
