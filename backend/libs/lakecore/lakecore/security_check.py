"""Verificação de segurança da instalação (Configurações → Segurança → Verificar agora).

Cada item tem: id, área, título, situação (ok | aviso | falha | info), o que foi encontrado e como corrigir.
Em produção (LAKE_ENV=prod) alguns avisos viram falhas.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import runtime
from .audit import verify_chain
from .config import get_settings
from .models import ApiToken, AuditEvent, Connector, Credential, Setting, Storage, User, Vault
from .security import verify_password

DEFAULT_JWT = "troque-este-segredo-em-producao-0123456789"
KNOWN_PASSWORDS = ["Admin@12345", "Exemplo@2026"]


def run_checks(db: Session) -> dict[str, Any]:
    s = get_settings()
    prod = s.environment.lower() in {"prod", "production", "producao", "produção"}
    sec = runtime.setting("security")
    net = runtime.setting("network")
    now = datetime.now(timezone.utc)
    items: list[dict] = []

    def add(id_: str, area: str, title: str, status: str, found: str, fix: str = "", link: str = "") -> None:
        if prod and status == "aviso" and id_ in _STRICT_IN_PROD:
            status = "falha"
        items.append({"id": id_, "area": area, "title": title, "status": status, "found": found, "fix": fix,
                      "link": link})

    # ------------------------------------------------------------------ segredos do servidor
    if s.jwt_secret == DEFAULT_JWT or len(s.jwt_secret) < 32:
        add("jwt_secret", "Servidor", "Segredo das sessões (LAKE_JWT_SECRET)", "falha",
            "está com o valor padrão ou tem menos de 32 caracteres; qualquer pessoa poderia forjar sessões",
            "gere um valor aleatório (o iniciar.sh/.bat já faz isso no .env) ou use um segredo do Key Vault no AKS")
    else:
        add("jwt_secret", "Servidor", "Segredo das sessões (LAKE_JWT_SECRET)", "ok", "definido e longo")
    if not s.master_key:
        add("master_key", "Servidor", "Chave mestra (LAKE_MASTER_KEY)", "falha" if prod else "aviso",
            "não definida: o cofre local é cifrado com uma chave derivada do segredo das sessões",
            "defina LAKE_MASTER_KEY no .env e guarde uma cópia em local seguro")
    else:
        add("master_key", "Servidor", "Chave mestra (LAKE_MASTER_KEY)", "ok", "definida")
    add("environment", "Servidor", "Ambiente", "info",
        f"LAKE_ENV={s.environment}" + (" (regras de produção ativas)" if prod else " (desenvolvimento)"),
        "" if prod else "em produção use LAKE_ENV=prod: a plataforma passa a recusar configurações inseguras")

    # ------------------------------------------------------------------ endereço e transporte
    pub = runtime.public_url()
    if pub.startswith("https://"):
        add("https", "Endereço", "Acesso por HTTPS", "ok", pub, link="network")
    else:
        add("https", "Endereço", "Acesso por HTTPS", "falha" if prod else "aviso",
            f"endereço público é {pub}: senhas e tokens trafegam sem criptografia na rede",
            "publique a plataforma atrás de HTTPS (Ingress do AKS, proxy reverso ou ./iniciar.sh endereco) e "
            "informe o endereço https:// em Configurações → Endereço de acesso", "network")
    if pub.startswith("https://"):
        add("hsts", "Endereço", "Forçar HTTPS e HSTS", "ok" if net.get("force_https") and net.get("hsts") else "aviso",
            "ligados" if net.get("force_https") and net.get("hsts") else "desligados",
            "ligue 'Forçar HTTPS' e 'HSTS' depois de confirmar que o HTTPS funciona", "network")
    add("hosts", "Endereço", "Restrição de hosts", "ok" if net.get("enforce_hosts") else "aviso",
        "só os nomes autorizados são aceitos" if net.get("enforce_hosts")
        else "qualquer nome que aponte para o servidor é aceito",
        "ligue 'Aceitar só os endereços autorizados' para evitar ataques de cabeçalho Host", "network")

    # ------------------------------------------------------------------ login e sessão
    users = list(db.execute(select(User)).scalars())
    local_active = [u for u in users if u.is_active and u.auth_source == "local"]
    weak = []
    for u in local_active:
        for pw in KNOWN_PASSWORDS + ([s.admin_password] if u.username == s.admin_username else []):
            if u.password_hash and verify_password(pw, u.password_hash):
                weak.append(u.username)
                break
    if weak:
        add("known_passwords", "Login", "Senhas conhecidas", "falha",
            f"{len(weak)} conta(s) ainda usam senha inicial ou de exemplo: {', '.join(sorted(weak)[:8])}",
            "troque a senha do administrador e remova os dados de exemplo (Configurações → Dados de exemplo)",
            "account")
    else:
        add("known_passwords", "Login", "Senhas conhecidas", "ok", "nenhuma conta usa senha inicial ou de exemplo")
    admins = [u for u in users if u.is_active and u.profile == "admin"]
    admins_no_mfa = [u.username for u in admins if u.auth_source == "local" and not u.mfa_enabled]
    if admins_no_mfa and not (sec.get("require_mfa_admins") or sec.get("require_mfa_local")):
        add("mfa_admins", "Login", "MFA para administradores", "falha" if prod else "aviso",
            f"administradores sem MFA: {', '.join(admins_no_mfa[:8])}",
            "ligue 'Exigir MFA para administradores' (eles cadastram no próximo login)", "security")
    else:
        add("mfa_admins", "Login", "MFA para administradores", "ok",
            "exigido" if (sec.get("require_mfa_admins") or sec.get("require_mfa_local")) else "todos com MFA")
    oidc = db.get(Setting, "oidc")
    sso = bool(oidc and (oidc.value or {}).get("enabled"))
    add("mfa_users", "Login", "MFA para os demais usuários",
        "ok" if sec.get("require_mfa_local") or sso else "aviso",
        "login Microsoft ligado (o MFA fica no Entra ID)" if sso else
        ("exigido para contas locais" if sec.get("require_mfa_local") else "opcional para contas locais"),
        "use o login Microsoft (SSO) ou ligue 'Exigir MFA para usuários locais'", "security")
    if len(admins) > 3:
        add("admin_count", "Login", "Quantidade de administradores", "aviso",
            f"{len(admins)} administradores ativos", "mantenha poucos administradores; use perfis menores", "")
    else:
        add("admin_count", "Login", "Quantidade de administradores", "ok", f"{len(admins)} administrador(es)")
    min_len = int(sec.get("password_min_length") or 12)
    add("password_policy", "Login", "Política de senha", "ok" if min_len >= 12 and sec.get("password_require_symbol")
        else "aviso", f"mínimo de {min_len} caracteres" + (", com símbolo" if sec.get("password_require_symbol") else ""),
        "use no mínimo 12 caracteres com símbolo", "security")
    add("lockout", "Login", "Bloqueio por tentativas", "ok" if int(sec.get("max_failed_logins") or 99) <= 10
        and int(sec.get("login_attempts_per_ip") or 0) > 0 else "aviso",
        f"bloqueia a conta após {sec.get('max_failed_logins')} erros; limite por IP: "
        f"{sec.get('login_attempts_per_ip') or 'desligado'}",
        "mantenha até 10 tentativas por conta e o limite por IP ligado", "security")
    sess_ok = int(sec.get("session_minutes") or 60) <= 120 and int(sec.get("max_session_hours") or 12) <= 12 \
        and 0 < int(sec.get("idle_minutes") or 0) <= 60
    add("session", "Login", "Duração da sessão", "ok" if sess_ok else "aviso",
        f"token de {sec.get('session_minutes')} min, sessão de até {sec.get('max_session_hours')} h, "
        f"encerra após {sec.get('idle_minutes') or '∞'} min sem uso",
        "recomendado: até 120 min por token, 12 h no total e no máximo 60 min de inatividade", "security")
    stale = [u.username for u in users if u.is_active and u.last_login and u.last_login < now - timedelta(days=90)]
    never = [u.username for u in users if u.is_active and not u.last_login and u.created_at
             and u.created_at < now - timedelta(days=30)]
    if stale or never:
        add("inactive_users", "Login", "Contas sem uso", "aviso",
            f"{len(stale)} sem login há mais de 90 dias, {len(never)} nunca entraram (criadas há mais de 30 dias)",
            "desative as contas que não são mais usadas (Acessos → Usuários)", "")
    else:
        add("inactive_users", "Login", "Contas sem uso", "ok", "nenhuma conta parada")

    # ------------------------------------------------------------------ tokens pessoais
    tokens = list(db.execute(select(ApiToken)).scalars())
    no_exp = [t for t in tokens if t.expires_at is None]
    long_ = [t for t in tokens if t.expires_at and t.expires_at > now + timedelta(days=366)]
    unused = [t for t in tokens if (t.expires_at is None or t.expires_at > now)
              and (t.last_used or t.created_at) and (t.last_used or t.created_at) < now - timedelta(days=90)]
    if no_exp or long_:
        add("pat_expiry", "Tokens", "Validade dos tokens pessoais", "aviso",
            f"{len(no_exp)} sem validade e {len(long_)} com mais de 1 ano (criados por versões anteriores)",
            "revogue-os e gere novos (hoje todo token vence em no máximo 1 ano)", "account")
    else:
        add("pat_expiry", "Tokens", "Validade dos tokens pessoais", "ok", f"{len(tokens)} token(s), todos com validade")
    add("pat_unused", "Tokens", "Tokens sem uso", "aviso" if unused else "ok",
        f"{len(unused)} token(s) válidos sem uso há mais de 90 dias" if unused else "nenhum",
        "revogue os tokens que não são mais usados" if unused else "", "account")

    # ------------------------------------------------------------------ cofres, storage, conectores
    vaults = list(db.execute(select(Vault)).scalars())
    local_vaults = [v.name for v in vaults if v.provider == "local"]
    creds_local = db.execute(select(func.count()).select_from(Credential).join(Vault)
                             .where(Vault.provider == "local")).scalar() or 0
    if local_vaults:
        add("local_vault", "Segredos", "Cofre local de desenvolvimento", "falha" if prod else "aviso",
            f"cofre(s) local(is): {', '.join(local_vaults)} com {creds_local} credencial(is)",
            "em produção use o Azure Key Vault e mova as credenciais para ele", "")
    else:
        add("local_vault", "Segredos", "Cofre de segredos", "ok", "somente Azure Key Vault")
    expired = db.execute(select(func.count()).select_from(Credential)
                         .where(Credential.expires_at.is_not(None), Credential.expires_at < now + timedelta(days=15))
                         ).scalar() or 0
    add("cred_expiry", "Segredos", "Credenciais vencendo", "aviso" if expired else "ok",
        f"{expired} credencial(is) vencida(s) ou vencendo em até 15 dias" if expired else "nenhuma",
        "renove o segredo no Key Vault e atualize a data na credencial" if expired else "", "")
    local_storage = [st.name for st in db.execute(select(Storage)).scalars() if st.kind == "local"]
    add("storage", "Dados", "Armazenamento das tabelas", ("falha" if prod else "aviso") if local_storage else "ok",
        f"storage local: {', '.join(local_storage)}" if local_storage else "somente ADLS",
        "em produção grave as tabelas no ADLS Gen2 (com soft delete e versionamento)" if local_storage else "", "")
    no_tls = [c.name for c in db.execute(select(Connector)).scalars()
              if (c.config or {}).get("verify_ssl") is False and not (c.config or {}).get("demo")]
    add("tls_verify", "Dados", "Verificação de certificado nos conectores", "aviso" if no_tls else "ok",
        f"desligada em: {', '.join(no_tls[:8])}" if no_tls else "ligada em todos",
        "instale a cadeia de certificados da empresa e religue a verificação" if no_tls else "", "")

    # ------------------------------------------------------------------ auditoria
    chain = verify_chain(db)
    add("audit_chain", "Auditoria", "Integridade da trilha", "ok" if chain["ok"] else "falha",
        f"{chain['checked']} eventos conferidos" if chain["ok"] else f"corrente quebrada no evento {chain['broken_at']}",
        "" if chain["ok"] else "investigue o evento indicado e restaure o banco a partir do backup", "")
    oldest_pending = db.execute(select(func.min(AuditEvent.ts)).where(AuditEvent.exported.is_(False))).scalar()
    lag_ok = oldest_pending is None or oldest_pending > now - timedelta(hours=3)
    add("audit_export", "Auditoria", "Cópia da auditoria no Delta", "ok" if lag_ok else "aviso",
        "em dia" if lag_ok else f"eventos esperando cópia desde {oldest_pending:%d/%m %H:%M}",
        "" if lag_ok else "confira se o Dagster está rodando (rotina de exportação de auditoria)", "")
    ret = db.get(Setting, "retention")
    days = int(((ret.value if ret else {}) or {}).get("audit_days") or 0)
    add("audit_retention", "Auditoria", "Retenção da auditoria", "ok" if days == 0 or days >= 365 else "aviso",
        "sem apagar" if days == 0 else f"{days} dias no PostgreSQL (depois de copiada para o Delta)",
        "" if days == 0 or days >= 365 else "guarde ao menos 365 dias", "retention")

    # ------------------------------------------------------------------ dados de exemplo
    demo = db.get(Setting, "demo")
    if demo and (demo.value or {}).get("status") in ("done", "running"):
        add("demo", "Dados", "Dados de exemplo", "falha" if prod else "info",
            "o ambiente de exemplo está instalado (usuários com senha conhecida)",
            "remova em Configurações → Dados de exemplo antes de usar com dados reais", "demo")

    order = {"falha": 0, "aviso": 1, "info": 2, "ok": 3}
    items.sort(key=lambda i: order[i["status"]])
    summary = {k: sum(1 for i in items if i["status"] == k) for k in order}
    scored = [i for i in items if i["status"] != "info"]
    score = round(100 * sum(1 if i["status"] == "ok" else 0.5 if i["status"] == "aviso" else 0 for i in scored)
                  / max(1, len(scored)))
    return {"items": items, "summary": summary, "score": score, "environment": s.environment, "checked_at": now}


# avisos que viram falha em produção
_STRICT_IN_PROD = {"hosts", "session", "password_policy", "lockout"}
