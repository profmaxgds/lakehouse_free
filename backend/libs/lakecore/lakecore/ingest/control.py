"""Ações da tela sobre as execuções: pausar, continuar, cancelar, retomar e reprocessar."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Connector, ConnectorRun, IngestPage, IngestStream


class ControlError(ValueError):
    pass


def _latest(db: Session, connector_id: int) -> ConnectorRun | None:
    return db.execute(select(ConnectorRun).where(ConnectorRun.connector_id == connector_id)
                      .order_by(ConnectorRun.id.desc()).limit(1)).scalar()


def has_checkpoint(db: Session, run: ConnectorRun) -> bool:
    return db.execute(select(IngestStream.id).where(IngestStream.run_id == run.id).limit(1)).scalar() is not None


def has_pages(db: Session, run: ConnectorRun) -> bool:
    """Páginas brutas ainda guardadas (para reprocessar sem chamar a API)."""
    pages = db.execute(select(IngestPage.status).where(IngestPage.run_id == run.id)).scalars().all()
    return bool(pages) and "expired" not in pages


def actions(db: Session, run: ConnectorRun) -> list[str]:
    """Botões que fazem sentido para a execução, na ordem em que aparecem."""
    out: list[str] = []
    if run.status == "running":
        out += ["pause", "cancel"] if run.control is None else []
    elif run.status == "queued":
        out += ["cancel"]
    elif run.status == "paused":
        out += ["continue", "cancel"]
    elif run.status == "failed" and has_checkpoint(db, run) and not (run.stats or {}).get("rolled_back"):
        latest = _latest(db, run.connector_id)
        if latest is not None and latest.id == run.id:
            out += ["resume"]
    if run.status in ("success", "failed", "cancelled") and has_pages(db, run):
        out += ["reprocess"]
    return out


def pause(db: Session, run: ConnectorRun) -> ConnectorRun:
    if run.status != "running":
        raise ControlError("só dá para pausar uma execução em andamento")
    run.control = "pause"
    db.commit()
    return run


def continue_(db: Session, run: ConnectorRun) -> ConnectorRun:
    if run.status != "paused":
        raise ControlError("só dá para continuar uma execução pausada")
    run.status, run.control, run.not_before = "queued", None, None
    db.commit()
    return run


def cancel(db: Session, run: ConnectorRun) -> ConnectorRun:
    if run.status == "running":
        run.control = "cancel"  # o extrator para depois da página atual e desfaz o que carregou
    elif run.status in ("queued", "paused"):
        run.status, run.control = "cancelled", None
        run.finished_at = datetime.now(timezone.utc)
        run.log = (run.log or "") + "\ncancelado pela tela (o que já foi carregado é desfeito antes da próxima execução)"
    else:
        raise ControlError("esta execução já terminou")
    db.commit()
    return run


def resume(db: Session, run: ConnectorRun) -> ConnectorRun:
    if "resume" not in actions(db, run):
        raise ControlError("esta execução não pode ser retomada (sem checkpoint, já desfeita ou não é a mais recente)")
    run.status, run.control, run.not_before, run.error = "queued", None, None, None
    run.attempt, run.finished_at, run.trigger = 0, None, "retry"
    db.commit()
    return run


def reprocess(db: Session, run: ConnectorRun, requested_by: str | None) -> ConnectorRun:
    if not has_pages(db, run):
        raise ControlError("as páginas brutas desta execução não estão mais guardadas (retenção)")
    busy = db.execute(select(ConnectorRun.id).where(ConnectorRun.connector_id == run.connector_id,
                                                    ConnectorRun.status.in_(["queued", "running", "paused"]))).first()
    if busy:
        raise ControlError("o conector já tem uma execução na fila ou em andamento")
    new = ConnectorRun(connector_id=run.connector_id, trigger="reprocess", requested_by=requested_by,
                       status="queued", stats={"reprocess_of": run.id, "full_refresh": True})
    db.add(new)
    db.commit()
    return new


def overview(db: Session, *, limit: int = 100) -> dict:
    """Execuções em andamento, pausadas e na fila, com consumo, para o painel de ingestões."""
    from .config import execution, tool_key
    rows = db.execute(select(ConnectorRun, Connector).join(Connector, Connector.id == ConnectorRun.connector_id)
                      .where(ConnectorRun.status.in_(["running", "queued", "paused"]))
                      .order_by(ConnectorRun.created_at).limit(limit)).all()
    items, tools = [], {}
    for run, conn in rows:
        exe = execution(conn)
        key = tool_key(conn)
        t = tools.setdefault(key, {"tool": key, "running": 0, "queued": 0, "limit": int(exe["max_concurrent"])})
        if run.status == "running":
            t["running"] += 1
        elif run.status == "queued":
            t["queued"] += 1
        items.append({"run": run, "connector": conn, "memory_mb": exe["memory_mb"], "cpus": exe["cpus"], "tool": key})
    return {"items": items, "tools": sorted(tools.values(), key=lambda t: t["tool"])}
