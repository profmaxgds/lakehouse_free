from __future__ import annotations

import logging
from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from lakecore import runtime
from lakecore.bootstrap import init_db
from lakecore.config import get_settings

from .routers import (admin, auth, bi, catalog, connectors, dashboards, demo, ingestions, pipelines, sql, system,
                      vaults, volumes)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

def _check_production() -> None:
    """Em produção a API não sobe com segredos padrão: falha cedo, com a explicação no log."""
    s = get_settings()
    if s.environment.lower() not in {"prod", "production", "producao", "produção"}:
        return
    problems = []
    if s.jwt_secret == "troque-este-segredo-em-producao-0123456789" or len(s.jwt_secret) < 32:
        problems.append("LAKE_JWT_SECRET está com o valor padrão ou tem menos de 32 caracteres")
    if not s.master_key:
        problems.append("LAKE_MASTER_KEY não foi definida")
    if s.admin_password == "Admin@12345":
        problems.append("LAKE_ADMIN_PASSWORD está com o valor padrão")
    if problems:
        raise RuntimeError("configuração insegura para produção (LAKE_ENV=prod): " + "; ".join(problems))


@asynccontextmanager
async def lifespan(_: FastAPI):
    _check_production()
    init_db()
    yield


_prod = get_settings().environment.lower() in {"prod", "production", "producao", "produção"}
# documentação interativa da API só fora de produção (ou com LAKE_API_DOCS=true)
_docs = (not _prod) or os.getenv("LAKE_API_DOCS", "").lower() in {"1", "true", "sim"}
app = FastAPI(title="Lakehouse Platform API", version="1.0.0", docs_url="/api/docs" if _docs else None,
              openapi_url="/api/openapi.json" if _docs else None, redoc_url=None, lifespan=lifespan)

# A interface é servida pelo mesmo endereço da API: CORS só é necessário no desenvolvimento do frontend (Vite)
_default_cors = "http://localhost:5173" if get_settings().environment == "dev" else ""
origins = [o.strip() for o in os.getenv("LAKE_CORS_ORIGINS", _default_cors).split(",") if o.strip() and o.strip() != "*"]
if origins:
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Authorization", "Content-Type"])


def _hub_origins(request: Request) -> str:
    """Origens do JupyterHub que a tela Notebooks pode embutir. Com o hub na mesma máquina (padrão do
    docker compose), a tela usa o nome da barra do navegador; a regra acompanha esse nome."""
    from urllib.parse import urlsplit
    hub = runtime.jupyterhub_url()
    origins = {runtime.origin(hub)}
    p = urlsplit(hub)
    configured = (runtime.setting("network").get("jupyterhub_url") or "").strip()
    if not configured and p.hostname in {"localhost", "127.0.0.1", "::1"}:
        host = (request.headers.get("host") or "").split(":")[0].strip("[]")
        if host and all(c.isalnum() or c in ".-" for c in host):
            origins.add(f"{p.scheme}://{host}" + (f":{p.port}" if p.port else ""))
    return " ".join(sorted(o for o in origins if o))


def _csp(request: Request) -> str:
    hub = _hub_origins(request)
    return "; ".join([
        "default-src 'self'",
        "script-src 'self'",
        "worker-src 'self' blob:",
        "style-src 'self' 'unsafe-inline'",  # estilos inline do React, do Monaco e dos gráficos
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        f"connect-src 'self' {hub}".strip(),   # a tela Notebooks testa se o navegador alcança o hub
        f"frame-src 'self' {hub}".strip(),
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "object-src 'none'",
    ])


@app.middleware("http")
async def request_tracing(request: Request, call_next):
    """Convenções do Elastic: X-Opaque-Id identifica o cliente (ex.: "powerbi", "script-relatorio") e
    traceparent (W3C) liga a chamada aos logs. Os dois voltam na resposta e entram na auditoria."""
    import re as _re
    from lakecore.audit import request_context
    from lakecore.conventions import new_traceparent, trace_id
    opaque = (request.headers.get("x-opaque-id") or "")[:200]
    opaque = _re.sub(r"[^\w.\-:/@ ]", "", opaque) or None
    tp = request.headers.get("traceparent")
    if not trace_id(tp):
        tp = new_traceparent()
    token = request_context.set({"opaque_id": opaque, "trace_id": trace_id(tp)})
    try:
        resp = await call_next(request)
    finally:
        request_context.reset(token)
    resp.headers["traceparent"] = tp
    if opaque:
        resp.headers["X-Opaque-Id"] = opaque
    return resp


# nomes dos serviços na rede interna do Docker / do AKS (chamadas entre serviços não passam pelo HTTPS)
INTERNAL_HOSTS = {"api", "frontend", "platform", "localhost", "127.0.0.1"}


@app.middleware("http")
async def network_guard(request: Request, call_next):
    """Endereço de acesso: restringe os hosts aceitos e redireciona para HTTPS quando configurado."""
    net = runtime.setting("network")
    path = request.url.path
    # o gateway (serviço frontend) pergunta por esta rota antes de entregar cada página: a resposta
    # 403 + X-Lake-Redirect vira um redirecionamento para HTTPS; 403 sem ele, endereço recusado
    page_check = path == "/api/public/page-headers"
    if path != "/api/health":
        host = (request.headers.get("host") or "").lower()
        hostname = host[1:].split("]")[0] if host.startswith("[") else host.split(":")[0]
        if net.get("enforce_hosts") and hostname not in runtime.allowed_hosts():
            if page_check:
                return Response(status_code=403)
            return PlainTextResponse("endereço não autorizado para esta plataforma", status_code=421)
        if net.get("force_https"):
            proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip().lower()
            internal = hostname in INTERNAL_HOSTS  # chamadas entre serviços
            if proto != "https" and not internal:
                if page_check:
                    original = request.headers.get("x-original-uri") or "/"
                    if not original.startswith("/") or original.startswith("//"):
                        original = "/"
                    return Response(status_code=403, headers={"X-Lake-Redirect": runtime.public_url() + original})
                target = runtime.public_url() + path + (f"?{request.url.query}" if request.url.query else "")
                if request.method in ("GET", "HEAD"):
                    return RedirectResponse(target, status_code=308)
                return PlainTextResponse("use HTTPS: " + runtime.public_url(), status_code=400)
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    h = resp.headers
    path = request.url.path
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    h.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    if not path.startswith("/api/docs"):
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Content-Security-Policy", _csp(request))
    if path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")
    net = runtime.setting("network")
    if net.get("hsts") and net.get("force_https"):
        h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return resp


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/public/page-headers", include_in_schema=False)
def page_headers():
    """Usada pelo gateway (serviço frontend) para aplicar às páginas os mesmos cabeçalhos de segurança
    das respostas da API (CSP com a URL dos notebooks, HSTS), calculados para o endereço usado."""
    return Response(status_code=204)


@app.get("/api/public/appearance")
def public_appearance():
    """Nome e tema padrão (a tela de login precisa antes de qualquer autenticação)."""
    a = runtime.setting("appearance")
    return {"platform_name": a.get("platform_name") or "Lakehouse", "default_theme": a.get("default_theme")}


for r in (auth, admin, catalog, sql, connectors, ingestions, vaults, dashboards, system, demo, bi, pipelines, volumes):
    app.include_router(r.router)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    logging.getLogger("api").exception("erro não tratado em %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "erro interno; veja os logs da API"})


# Frontend compilado servido pela própria API: só para rodar localmente sem o gateway (LAKE_STATIC_DIR).
# Nos contêineres, as telas ficam no serviço "frontend" (Nginx), que encaminha /api para cá.
STATIC = Path(os.getenv("LAKE_STATIC_DIR", Path(__file__).resolve().parent.parent / "static"))
if STATIC.exists():
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = STATIC / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(STATIC / "index.html")
