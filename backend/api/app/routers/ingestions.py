"""Painel de ingestões: o que está rodando, pausado e na fila, com consumo e limites por ferramenta."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lakecore.config import get_settings
from lakecore.ingest import control
from lakecore.models import Connector, ConnectorRun, IngestStream
from lakecore.permissions import Principal

from ..deps import get_db, require
from .connectors import run_out

router = APIRouter(prefix="/api/ingestions", tags=["ingestions"])


@router.get("")
def overview(db: Session = Depends(get_db), _: Principal = Depends(require("run_connectors"))):
    s = get_settings()
    ov = control.overview(db)
    items = []
    for it in ov["items"]:
        run, conn = it["run"], it["connector"]
        d = run_out(run, db=db)
        d.update({"connector_name": conn.name, "connector_kind": conn.kind, "template": conn.template,
                  "tool": it["tool"], "memory_mb": it["memory_mb"], "cpus": it["cpus"]})
        items.append(d)
    running = [i for i in items if i["status"] == "running"]
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    day = db.execute(select(func.count(), func.coalesce(func.sum(ConnectorRun.rows), 0))
                     .where(ConnectorRun.finished_at >= since, ConnectorRun.status == "success")).one()
    failed = db.execute(select(func.count()).select_from(ConnectorRun)
                        .where(ConnectorRun.finished_at >= since, ConnectorRun.status == "failed")).scalar()
    landed = db.execute(select(func.coalesce(func.sum(IngestStream.raw_bytes), 0),
                               func.coalesce(func.sum(IngestStream.stored_bytes), 0))
                        .where(IngestStream.started_at >= since)).one()
    return {
        "items": items,
        "tools": ov["tools"],
        "usage": {
            "running": len(running),
            "queued": sum(1 for i in items if i["status"] == "queued"),
            "paused": sum(1 for i in items if i["status"] == "paused"),
            "memory_mb": sum(int(i["memory_mb"]) for i in running),
            "cpus": round(sum(float(i["cpus"]) for i in running), 2),
            "bytes_per_s": sum(int((i["progress"] or {}).get("bytes_per_s") or 0) for i in running),
            "records_per_s": round(sum(float((i["progress"] or {}).get("records_per_s") or 0) for i in running), 1),
        },
        "capacity": {"executor": s.ingest_executor, "launcher": s.ingest_launcher, "slots": s.ingest_slots,
                     "memory_mb": s.ingest_memory_mb},
        "last_24h": {"success": day[0], "rows": int(day[1]), "failed": failed,
                     "raw_bytes": int(landed[0]), "stored_bytes": int(landed[1])},
    }


@router.get("/connectors")
def by_connector(db: Session = Depends(get_db), _: Principal = Depends(require("run_connectors"))):
    """Lista curta para filtros do painel."""
    return [{"id": c.id, "name": c.name, "kind": c.kind}
            for c in db.execute(select(Connector).order_by(Connector.name)).scalars()]
