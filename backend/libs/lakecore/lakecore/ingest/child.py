"""Processo de uma execução: `python -m lakecore.ingest.child <id da execução>`.

É o que roda dentro do processo filho do ingestor (VMs) ou do Job do Kubernetes (AKS).
"""
from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1 or not args[0].isdigit():
        print("uso: python -m lakecore.ingest.child <id da execução>", file=sys.stderr)
        return 2
    from ..connectors.runner import run_connector
    from ..db import SessionLocal
    db = SessionLocal()
    try:
        run = run_connector(db, int(args[0]))
        # 0 = terminou (sucesso, pausa, cancelamento ou nova tentativa agendada); 1 = falhou de vez
        return 1 if run.status == "failed" else 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
