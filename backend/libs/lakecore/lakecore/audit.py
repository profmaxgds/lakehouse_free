"""Trilha de auditoria imutável com encadeamento por hash (detecta alteração retroativa)."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .models import AuditEvent, utcnow

_LOCK_ID = 7_310_001


def _digest(prev: str | None, ev: dict[str, Any]) -> str:
    body = json.dumps(ev, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(((prev or "") + body).encode()).hexdigest()


def _canonical(e: AuditEvent) -> dict[str, Any]:
    return {
        "ts": e.ts.isoformat() if e.ts else None,
        "username": e.username,
        "groups": e.groups,
        "ip": e.ip,
        "category": e.category,
        "action": e.action,
        "object_type": e.object_type,
        "object_name": e.object_name,
        "result": e.result,
        "detail": e.detail,
    }


# Rastreio da requisição atual (X-Opaque-Id e trace.id do traceparent), preenchido pelo middleware da API.
import contextvars  # noqa: E402

request_context: contextvars.ContextVar[dict] = contextvars.ContextVar("lake_request_context", default={})


def record(db: Session, *, category: str, action: str, username: str | None = None,
           groups: list[str] | None = None, ip: str | None = None, object_type: str | None = None,
           object_name: str | None = None, result: str = "success", detail: dict | None = None,
           commit: bool = True) -> AuditEvent:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_ID})
    prev = db.execute(select(AuditEvent.hash).order_by(AuditEvent.id.desc()).limit(1)).scalar()
    ev = AuditEvent(ts=utcnow(), username=username, groups=groups or [], ip=ip, category=category,
                    action=action, object_type=object_type, object_name=object_name, result=result,
                    detail=_scrub({**(detail or {}), **{k: v for k, v in request_context.get().items()
                                                         if v and k not in (detail or {})}}), prev_hash=prev)
    ev.hash = _digest(prev, _canonical(ev))
    db.add(ev)
    if commit:
        db.commit()
    else:
        db.flush()
    return ev


_SENSITIVE = {"password", "secret", "client_secret", "token", "api_key", "private_key", "value", "authorization"}


def _scrub(d: Any) -> Any:
    """Nunca grava segredos na auditoria."""
    if isinstance(d, dict):
        return {k: ("••••" if k.lower() in _SENSITIVE else _scrub(v)) for k, v in d.items()}
    if isinstance(d, list):
        return [_scrub(x) for x in d]
    return d


def verify_chain(db: Session, limit: int | None = None) -> dict[str, Any]:
    q = select(AuditEvent).order_by(AuditEvent.id.asc())
    prev = None
    checked = 0
    for ev in db.execute(q).scalars():
        if checked == 0:
            # depois da retenção, o primeiro evento restante aponta para um evento já apagado
            # (que foi copiado para system.audit.events): a corrente é conferida a partir dele
            prev = ev.prev_hash
        if ev.prev_hash != prev or _digest(prev, _canonical(ev)) != ev.hash:
            return {"ok": False, "broken_at": ev.id, "checked": checked}
        prev = ev.hash
        checked += 1
        if limit and checked >= limit:
            break
    return {"ok": True, "checked": checked}
