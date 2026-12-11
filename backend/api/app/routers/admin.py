"""Usuários, grupos e perfis."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from lakecore import audit
from lakecore.models import PROFILES, Group, User
from lakecore.permissions import PROFILE_CAPS, Principal
from lakecore import runtime
from lakecore.security import hash_password, password_policy_errors

from ..deps import current_principal, get_db, require

router = APIRouter(prefix="/api/admin", tags=["admin"])


def user_out(u: User) -> dict:
    return {"id": u.id, "username": u.username, "email": u.email, "full_name": u.full_name, "profile": u.profile,
            "is_active": u.is_active, "auth_source": u.auth_source, "attributes": u.attributes or {},
            "groups": [{"id": g.id, "name": g.name} for g in u.groups], "mfa_enabled": u.mfa_enabled,
            "locked": bool(u.locked_until), "last_login": u.last_login, "created_at": u.created_at}


@router.get("/profiles")
def profiles(_: Principal = Depends(current_principal)):
    return [{"key": k, "label": v, "capabilities": sorted(PROFILE_CAPS[k])} for k, v in PROFILES.items()]


@router.get("/users")
def list_users(db: Session = Depends(get_db), _: Principal = Depends(require("manage_users"))):
    return [user_out(u) for u in db.execute(select(User).order_by(User.username)).scalars()]


class UserIn(BaseModel):
    username: str
    email: str | None = None
    full_name: str | None = None
    profile: str = "analyst"
    password: str | None = None
    group_ids: list[int] = []
    attributes: dict = {}
    is_active: bool = True


@router.post("/users")
def create_user(body: UserIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_users"))):
    if body.profile not in PROFILES:
        raise HTTPException(400, "perfil inválido")
    uname = body.username.strip().lower()
    if db.execute(select(User).where(User.username == uname)).scalar():
        raise HTTPException(409, "usuário já existe")
    u = User(username=uname, email=body.email, full_name=body.full_name, profile=body.profile,
             attributes=body.attributes, is_active=body.is_active, auth_source="local" if body.password else "oidc")
    if body.password:
        errs = password_policy_errors(body.password, username=uname)
        if errs:
            raise HTTPException(400, "senha fraca: " + ", ".join(errs))
        u.password_hash = hash_password(body.password)
        if runtime.setting("security").get("force_change_on_reset", True):
            u.prefs = {"must_change_password": True}
    u.groups = list(db.execute(select(Group).where(Group.id.in_(body.group_ids))).scalars()) if body.group_ids else []
    db.add(u)
    db.commit()
    audit.record(db, category="governance", action="user_created", username=p.username, ip=p.ip,
                 object_type="user", object_name=uname, detail={"profile": body.profile, "groups": body.group_ids})
    return user_out(u)


@router.put("/users/{user_id}")
def update_user(user_id: int, body: UserIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_users"))):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "usuário não encontrado")
    if body.profile not in PROFILES:
        raise HTTPException(400, "perfil inválido")
    if u.id == p.user_id and (not body.is_active or body.profile != u.profile):
        raise HTTPException(400, "você não pode desativar nem trocar o próprio perfil")
    before = user_out(u)
    # mudar perfil, desativar ou redefinir a senha encerra as sessões abertas do usuário
    end_sessions = (body.profile != u.profile) or (u.is_active and not body.is_active) or bool(body.password)
    u.email, u.full_name, u.profile, u.attributes, u.is_active = (body.email, body.full_name, body.profile,
                                                                   body.attributes, body.is_active)
    if body.password:
        errs = password_policy_errors(body.password, username=u.username)
        if errs:
            raise HTTPException(400, "senha fraca: " + ", ".join(errs))
        u.password_hash, u.auth_source = hash_password(body.password), "local"
        if runtime.setting("security").get("force_change_on_reset", True):
            u.prefs = {**(u.prefs or {}), "must_change_password": True}
    if end_sessions:
        u.session_version = int(u.session_version or 0) + 1
    u.groups = list(db.execute(select(Group).where(Group.id.in_(body.group_ids))).scalars()) if body.group_ids else []
    db.commit()
    audit.record(db, category="governance", action="user_updated", username=p.username, ip=p.ip, object_type="user",
                 object_name=u.username, detail={"before": {k: before[k] for k in ("profile", "is_active", "attributes")},
                                                 "after": {"profile": u.profile, "is_active": u.is_active,
                                                           "attributes": u.attributes, "groups": body.group_ids}})
    return user_out(u)


@router.post("/users/{user_id}/unlock")
def unlock(user_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_users"))):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404)
    u.locked_until, u.failed_logins = None, 0
    db.commit()
    audit.record(db, category="access", action="user_unlocked", username=p.username, object_name=u.username)
    return {"ok": True}


@router.post("/users/{user_id}/reset-mfa")
def reset_mfa(user_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_users"))):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404)
    u.mfa_enabled, u.mfa_secret_enc = False, None
    u.session_version = int(u.session_version or 0) + 1
    db.commit()
    audit.record(db, category="access", action="mfa_reset", username=p.username, object_name=u.username)
    return {"ok": True}


@router.get("/groups")
def list_groups(db: Session = Depends(get_db), _: Principal = Depends(current_principal)):
    return [{"id": g.id, "name": g.name, "description": g.description, "external_id": g.external_id,
             "members": [m.username for m in g.members]} for g in db.execute(select(Group).order_by(Group.name)).scalars()]


class GroupIn(BaseModel):
    name: str
    description: str | None = None
    external_id: str | None = None
    member_ids: list[int] | None = None


@router.post("/groups")
def create_group(body: GroupIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_users"))):
    name = body.name.strip().lower().replace(" ", "_")
    if db.execute(select(Group).where(Group.name == name)).scalar():
        raise HTTPException(409, "grupo já existe")
    g = Group(name=name, description=body.description, external_id=body.external_id)
    if body.member_ids:
        g.members = list(db.execute(select(User).where(User.id.in_(body.member_ids))).scalars())
    db.add(g)
    db.commit()
    audit.record(db, category="governance", action="group_created", username=p.username, object_type="group", object_name=name)
    return {"id": g.id, "name": g.name}


@router.put("/groups/{group_id}")
def update_group(group_id: int, body: GroupIn, db: Session = Depends(get_db), p: Principal = Depends(require("manage_users"))):
    g = db.get(Group, group_id)
    if g is None:
        raise HTTPException(404)
    g.description, g.external_id = body.description, body.external_id
    if body.member_ids is not None:
        g.members = list(db.execute(select(User).where(User.id.in_(body.member_ids))).scalars())
    db.commit()
    audit.record(db, category="governance", action="group_updated", username=p.username, object_type="group",
                 object_name=g.name, detail={"members": body.member_ids})
    return {"ok": True}


@router.delete("/groups/{group_id}")
def delete_group(group_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("manage_users"))):
    g = db.get(Group, group_id)
    if g is None:
        raise HTTPException(404)
    if g.name == "admins":
        raise HTTPException(400, "o grupo admins não pode ser removido")
    db.delete(g)
    db.commit()
    audit.record(db, category="governance", action="group_deleted", username=p.username, object_type="group", object_name=g.name)
    return {"ok": True}
