"""Persistencia local atómica de la cadena confirmada por nodo."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from tempfile import NamedTemporaryFile

from rioabierto.p2p.chain_sync import ChainBlock


class ChainStorage:
    """Guarda y carga bloques confirmados en formato JSONL con escritura atómica."""

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        self.path = self.directory / "chain.jsonl"

    def save(self, blocks: Sequence[ChainBlock]) -> None:
        """Persiste todos los bloques de forma atómica en `chain.jsonl`."""
        self.directory.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=self.directory,
            prefix=".chain_",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            try:
                for entry in blocks:
                    line = json.dumps(
                        {"header": entry.header, "block": entry.block},
                        ensure_ascii=False,
                        allow_nan=False,
                    )
                    tmp.write(line + "\n")
                tmp.flush()
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise

        tmp_path.replace(self.path)

    def load(self) -> tuple[ChainBlock, ...] | None:
        """Carga los bloques desde `chain.jsonl`, o devuelve None si no existe."""
        if not self.path.exists():
            return None

        blocks: list[ChainBlock] = []
        with self.path.open("r", encoding="utf-8") as file:
            for line in file:
                stripped = line.strip()
                if not stripped:
                    continue
                record = json.loads(stripped)
                if not isinstance(record, dict) or set(record.keys()) != {"header", "block"}:
                    raise ValueError("Registro inválido en chain.jsonl")
                blocks.append(ChainBlock(header=record["header"], block=record["block"]))
        return tuple(blocks) if blocks else None
