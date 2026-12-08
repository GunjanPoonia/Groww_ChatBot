"""Offline ingestion commands. Later stages are wired in their own phases."""

from __future__ import annotations

import sys

from src.ingest.chunk import chunk_documents
from src.ingest.load import load_documents
from src.ingest.scrape import scrape

COMMANDS = ("scrape", "load", "chunk", "embed", "index", "all")


def _embed() -> int:
    from src.ingest.embed import embed_chunks

    return embed_chunks()


def _index() -> int:
    from src.ingest.embed import index_chunks

    return index_chunks()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or args[0] not in COMMANDS:
        names = "|".join(COMMANDS)
        print(f"Usage: python -m src.ingest <{names}>", file=sys.stderr)
        return 2

    command = args[0]
    if command == "scrape":
        return scrape()
    if command == "load":
        return load_documents()
    if command == "chunk":
        return chunk_documents()
    if command == "embed":
        return _embed()
    if command == "index":
        return _index()
    if command == "all":
        for name, fn in (
            ("scrape", scrape),
            ("load", load_documents),
            ("chunk", chunk_documents),
            ("embed", _embed),
            ("index", _index),
        ):
            code = fn()
            if code != 0:
                print(f"{name} failed", file=sys.stderr)
                return code
        return 0

    print(f"{command}: not implemented")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
