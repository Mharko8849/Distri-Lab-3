# Consultas públicas sobre la cadena que mantiene este nodo

import csv
import json
from io import StringIO
from pathlib import Path as FilePath
from typing import Literal

from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from rioabierto.node.runtime import Node


def _readings_csv(records: list[dict]) -> Response:

    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "reading_id", "station_id", "seq", "timestamp", "mn", "cu", "ph", "signature",
        "block_height", "status", "rules", "retroactive", "flag_block_height",
    ])

    # Cada fila conserva la lectura firmada y el estado que tiene al consultarla
    i = 0
    while i < len(records):
        record = records[i]
        reading = record["reading"]
        writer.writerow([
            record["reading_id"], reading["station_id"], reading["seq"], reading["timestamp"],
            reading["mn"], reading["cu"], reading["ph"], reading["signature"],
            record["block_height"], record["status"], json.dumps(record["rules"]),
            json.dumps(record["retroactive"]), record["flag_block_height"],
        ])
        i += 1

    return Response(
        output.getvalue(), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="readings.csv"'},
    )


def create_app(node: Node) -> FastAPI:

    app = FastAPI(title="RíoAbierto", openapi_url=None)
    ledger = node.ledger

    # Cada panel consulta la API del mismo nodo que le entregó la página
    dashboard = FilePath(__file__).resolve().parents[3] / "dashboard"
    app.mount("/panel", StaticFiles(directory=dashboard, html=True), name="panel")

    @app.get("/")
    async def home():
        return RedirectResponse("/panel/")

    @app.exception_handler(RequestValidationError)
    async def invalid_parameter(request: Request, error: RequestValidationError):
        name = error.errors()[0]["loc"][-1]
        return JSONResponse({"detail": f"Parámetro inválido o ausente: {name}"}, status_code=422)

    @app.get("/stations")
    async def stations():
        return ledger.get_stations()

    @app.get("/readings")
    async def readings(
        station: str = Query(min_length=1),
        start: float = Query(0, alias="from", ge=0, allow_inf_nan=False),
        end: float | None = Query(None, alias="to", ge=0, allow_inf_nan=False),
        output: Literal["json", "csv"] = Query("json", alias="format"),
    ):
        if end is not None and start > end:
            raise HTTPException(422, "El inicio del intervalo supera al final")
        if not ledger.is_station(station):
            raise HTTPException(404, "Estación desconocida")

        # Los dos extremos cuentan, incluso si se pide un único instante
        records = ledger.query_readings(station_id=station, from_ts=start, to_ts=end)
        if output == "csv":
            return _readings_csv(records)
        return JSONResponse(records)

    @app.get("/proof/{reading_id}")
    async def proof(reading_id: str = Path(pattern=r"^[A-Za-z0-9_-]+:(0|[1-9][0-9]*)$")):
        package = ledger.get_reading_proof(reading_id)
        if package is None:
            raise HTTPException(404, "Lectura sin confirmar o inexistente")
        return JSONResponse(package)

    @app.get("/chain/headers")
    async def headers(height: int = Query(0, alias="from", ge=0)):
        return JSONResponse(ledger.get_headers(height))

    @app.get("/status")
    async def status():
        result = node.engine.get_status()
        peers = node.member.peers
        result["peers"] = []
        i = 0
        while i < len(peers):
            result["peers"].append(peers[i].node_id)
            i += 1
        return result

    return app
