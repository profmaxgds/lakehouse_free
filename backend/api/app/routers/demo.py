"""Configurações > Dados de exemplo."""
from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from lakecore import demo
from lakecore.db import SessionLocal
from lakecore.permissions import Principal

from ..deps import get_db, require

router = APIRouter(prefix="/api/demo", tags=["demo"])
_lock = threading.Lock()


@router.get("")
def state(db: Session = Depends(get_db), _: Principal = Depends(require("manage_settings"))):
    return demo.get_state(db)


class GenerateIn(BaseModel):
    machines: int = Field(1000, ge=100, le=20000)


def _run(fn, p: Principal, *args) -> None:
    if not _lock.acquire(blocking=False):
        return
    db = SessionLocal()
    try:
        fn(db, p, *args)
    finally:
        db.close()
        _lock.release()


@router.post("/generate")
def generate(body: GenerateIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_settings"))):
    if not p.is_admin:
        raise HTTPException(403, "só administradores geram dados de exemplo")
    st = demo.get_state(db)
    if st.get("status") in {"running", "removing"} or _lock.locked():
        raise HTTPException(409, "já há uma operação em andamento")
    if st.get("status") == "done":
        raise HTTPException(409, "os dados de exemplo já existem; remova-os antes de gerar de novo")
    threading.Thread(target=_run, args=(demo.generate, p, body.machines), daemon=True).start()
    return {"ok": True}


@router.delete("")
def remove(db: Session = Depends(get_db), p: Principal = Depends(require("manage_settings"))):
    if not p.is_admin:
        raise HTTPException(403, "só administradores removem dados de exemplo")
    if _lock.locked():
        raise HTTPException(409, "aguarde a operação em andamento terminar")
    with _lock:
        return demo.remove(db, p)
