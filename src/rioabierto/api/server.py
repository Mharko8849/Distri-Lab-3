# Uvicorn comparte el proceso y el bucle de asyncio con el nodo completo

import asyncio
import socket

import uvicorn

from rioabierto.node.runtime import Node
from .routes import create_app


class ApiServer:

    def __init__(self, node: Node, host: str, port: int):

        self.host = host
        self.port = port
        config = uvicorn.Config(create_app(node), access_log=False, log_level="warning", lifespan="off")
        self.server = uvicorn.Server(config)

    async def __aenter__(self):

        # Con puerto 0 el sistema elige uno libre para las pruebas
        listener = socket.create_server((self.host, self.port))
        self.port = listener.getsockname()[1]
        self.task = asyncio.create_task(self.server.serve(sockets=[listener]))
        return self.port

    async def __aexit__(self, exc_type, exc_value, traceback):

        self.server.should_exit = True
        await self.task
