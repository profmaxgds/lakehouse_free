"""Busca e descoberta no catálogo: encontra tabelas, colunas e volumes por nome, descrição, tag ou coluna,
ordenando por relevância e popularidade (quantas consultas citaram a tabela nos últimos 30 dias).
Só aparece o que o usuário pode ver."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import QueryHistory, Table, Volume
from .permissions import Principal, can_on_table, can_on_volume

SEALS = {"certificada": "Certificada (fonte oficial)", "obsoleta": "Obsoleta (não use em coisas novas)"}


def popularity(db: Session, days: int = 30) -> Counter:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    cnt: Counter = Counter()
    for tables, in db.execute(select(QueryHistory.tables).where(QueryHistory.created_at >= since,
                                                                QueryHistory.status == "success")):
        for t in set(tables or []):
            cnt[str(t).lower()] += 1
    return cnt


def _score(q: str, t: Table) -> tuple[int, list[str]]:
    ql = q.lower()
    hits: list[str] = []
    s = 0
    if t.name == ql or t.full_name == ql:
        s += 100
        hits.append("nome")
    elif ql in t.full_name:
        s += 40
        hits.append("nome")
    if t.comment and ql in t.comment.lower():
        s += 20
        hits.append("descrição")
    tags = [str(x).lower() for x in (t.tags or [])]
    if any(ql in x for x in tags):
        s += 25
        hits.append("tag")
    cols = [c for c in (t.columns or []) if ql in c.get("name", "").lower() or ql in (c.get("comment") or "").lower()]
    if cols:
        s += 10 + min(len(cols), 5)
        hits.append("coluna: " + ", ".join(c["name"] for c in cols[:5]))
    ctags = t.column_tags or {}
    if any(ql in str(v).lower() for v in ctags.values()):
        s += 8
        hits.append("tag de coluna")
    return s, hits


def search(db: Session, p: Principal, q: str = "", *, seal: str | None = None, tag: str | None = None,
           limit: int = 50) -> dict[str, Any]:
    q = (q or "").strip()
    pop = popularity(db)
    results = []
    for t in db.execute(select(Table).where(Table.dropped.is_(False))).scalars():
        props = t.properties or {}
        if seal and props.get("selo") != seal:
            continue
        if tag and tag.lower() not in [str(x).lower() for x in (t.tags or [])]:
            continue
        score, hits = _score(q, t) if q else (1, [])
        if q and score == 0:
            continue
        if not can_on_table(db, p, t, "SELECT"):
            continue
        uses = pop.get(t.full_name, 0)
        if props.get("selo") == "certificada":
            score += 15
        elif props.get("selo") == "obsoleta":
            score -= 15
        results.append({"type": "table", "id": t.id, "full_name": t.full_name, "kind": t.kind, "comment": t.comment,
                        "tags": t.tags or [], "selo": props.get("selo"), "uses_30d": uses, "matched": hits,
                        "columns": len(t.columns or []), "updated_at": t.updated_at,
                        "_rank": score + min(uses, 50) * 0.5})
    if q and not seal and not tag:
        for v in db.execute(select(Volume)).scalars():
            if q.lower() in v.full_name or q.lower() in (v.comment or "").lower():
                if can_on_volume(db, p, v, "READ_VOLUME"):
                    results.append({"type": "volume", "id": v.id, "full_name": v.full_name, "comment": v.comment,
                                    "path": f"/Volumes/{v.full_name.replace('.', '/')}", "matched": ["volume"],
                                    "_rank": 30})
    results.sort(key=lambda r: (-r["_rank"], r["full_name"]))
    for r in results:
        r.pop("_rank", None)
    tags = Counter(str(x).lower() for t in db.execute(select(Table.tags).where(Table.dropped.is_(False))).scalars()
                   for x in (t or []))
    return {"results": results[:limit], "total": len(results), "popular_tags": [t for t, _ in tags.most_common(12)],
            "seals": SEALS}
