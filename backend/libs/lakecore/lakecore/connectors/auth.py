"""Autenticações suportadas pelos conectores de API.

O bloco `auth` da configuração guarda só campos não secretos (URLs, nomes de header, escopos).
Os valores secretos vêm da credencial do cofre (`secret`), lida na hora da execução.
"""
from __future__ import annotations

import base64
import email.utils
import hashlib
import hmac
import secrets as _secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlsplit, parse_qsl

import httpx
import jwt

AUTH_TYPES = {
    "none": "Sem autenticação",
    "api_key": "API key (header ou query)",
    "basic": "Basic (usuário e senha)",
    "bearer": "Bearer token fixo",
    "oauth2_client_credentials": "OAuth2 client credentials",
    "azure_ad": "Microsoft Entra ID (Defender, Graph)",
    "jwt": "JWT assinado (HS256/RS256)",
    "session_login": "Login de sessão (POST que devolve token)",
    "headers": "Headers montados com campos da credencial (Tenable, Cortex XDR, Netskope…)",
    "cortex_xdr_advanced": "Palo Alto Cortex XDR (chave avançada com hash)",
    "duo_hmac": "Cisco Duo Admin API (assinatura HMAC)",
    "aws_sigv4": "AWS Signature V4 (Security Hub, GuardDuty…)",
}

# tipos que assinam a requisição inteira (método, URL e corpo): o motor monta a URL final e o corpo em bytes
SIGNING_TYPES = {"duo_hmac", "aws_sigv4"}


class AuthError(RuntimeError):
    pass


class Authenticator:
    """Aplica autenticação a cada requisição e renova tokens quando expiram."""

    def __init__(self, cfg: dict[str, Any], secret: dict[str, Any], client: httpx.Client):
        self.cfg = cfg or {"type": "none"}
        self.type = self.cfg.get("type", "none")
        self.secret = secret or {}
        self.client = client
        self._token: str | None = None
        self._expires_at = 0.0
        if self.type not in AUTH_TYPES:
            raise AuthError(f"tipo de autenticação desconhecido: {self.type}")

    @property
    def signs_request(self) -> bool:
        return self.type in SIGNING_TYPES

    def _fill(self, template: str) -> str:
        """'accessKey={access_key}; secretKey={secret_key}' → valores da credencial."""
        out = template
        for k, v in self.secret.items():
            out = out.replace("{" + k + "}", str(v))
        if "{" in out and "}" in out:
            missing = out[out.index("{") + 1:out.index("}")]
            raise AuthError(f"a credencial não tem o campo {missing}")
        return out

    def _s(self, *names: str) -> str:
        for n in names:
            if self.secret.get(n):
                return str(self.secret[n])
        raise AuthError(f"a credencial não tem o campo {' ou '.join(names)}")

    # ------------------------------------------------------------------ aplicação
    def apply(self, headers: dict[str, str], params: dict[str, Any]) -> None:
        t, c = self.type, self.cfg
        if t == "none":
            return
        if t == "headers":
            for name, tpl in (c.get("headers") or {}).items():
                headers[name] = self._fill(str(tpl))
            for name, tpl in (c.get("query") or {}).items():
                params[name] = self._fill(str(tpl))
            return
        if t == "cortex_xdr_advanced":
            # https://docs-cortex.paloaltonetworks.com — Authorization = sha256(api_key + nonce + timestamp)
            nonce = _secrets.token_urlsafe(48)[:64]
            ts = str(int(time.time() * 1000))
            digest = hashlib.sha256(f"{self._s('api_key')}{nonce}{ts}".encode()).hexdigest()
            headers.update({"x-xdr-auth-id": self._s("key_id", "api_key_id"), "x-xdr-nonce": nonce,
                            "x-xdr-timestamp": ts, "Authorization": digest})
            return
        if t in SIGNING_TYPES:
            return  # assinatura feita em sign(), com a URL e o corpo finais
        if t == "api_key":
            key = self._s("api_key", "token", "value")
            value = self._fill(c["template"]) if c.get("template") else f"{c.get('prefix', '')}{key}"
            if c.get("location", "header") == "query":
                params[c.get("param_name", "api_key")] = value
            else:
                headers[c.get("header_name", "Authorization")] = value
        elif t == "basic":
            raw = f"{self._s('username')}:{self._s('password')}".encode()
            headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
        elif t == "bearer":
            headers["Authorization"] = f"Bearer {self._s('token', 'value')}"
        elif t in {"oauth2_client_credentials", "azure_ad", "session_login"} or (t == "jwt" and c.get("token_url")):
            tok = self._get_token()
            if t == "session_login":
                headers[c.get("header_name", "session")] = f"{c.get('prefix', '')}{tok}"
            else:
                headers["Authorization"] = f"Bearer {tok}"
        elif t == "jwt":
            headers[c.get("header_name", "Authorization")] = f"{c.get('prefix', 'Bearer ')}{self._sign_jwt()}"

    def sign(self, headers: dict[str, str], method: str, url: str, content: bytes) -> None:
        if self.type == "duo_hmac":
            self._sign_duo(headers, method, url)
        elif self.type == "aws_sigv4":
            self._sign_sigv4(headers, method, url, content)

    def _sign_duo(self, headers: dict[str, str], method: str, url: str) -> None:
        """Cisco Duo Admin API, assinatura v2: HMAC-SHA512 de data, método, host, caminho e parâmetros."""
        u = urlsplit(url)
        date = email.utils.formatdate()
        params = sorted(parse_qsl(u.query, keep_blank_values=True))
        canon_params = "&".join(f"{quote(k, safe='~')}={quote(v, safe='~')}" for k, v in params)
        canon = "\n".join([date, method.upper(), u.hostname.lower(), u.path, canon_params])
        sig = hmac.new(self._s("secret_key", "skey").encode(), canon.encode(), hashlib.sha512).hexdigest()
        auth = base64.b64encode(f"{self._s('integration_key', 'ikey')}:{sig}".encode()).decode()
        headers.update({"Date": date, "Authorization": f"Basic {auth}"})

    def _sign_sigv4(self, headers: dict[str, str], method: str, url: str, content: bytes,
                    now: datetime | None = None) -> None:
        """AWS Signature Version 4 (https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_sigv.html)."""
        c = self.cfg
        region, service = c.get("region") or self.secret.get("region"), c.get("service")
        if not region or not service:
            raise AuthError("AWS SigV4 exige region e service na configuração (ex.: us-east-1 e securityhub)")
        t = now or datetime.now(timezone.utc)
        amz_date, datestamp = t.strftime("%Y%m%dT%H%M%SZ"), t.strftime("%Y%m%d")
        u = urlsplit(url)
        headers["x-amz-date"] = amz_date
        if self.secret.get("session_token"):
            headers["x-amz-security-token"] = self.secret["session_token"]
        host = u.netloc
        signed = {"host": host, **{k.lower(): v for k, v in headers.items()
                                   if k.lower() in ("content-type", "x-amz-date", "x-amz-security-token", "x-amz-target")}}
        names = sorted(signed)
        canonical_headers = "".join(f"{k}:{' '.join(str(signed[k]).split())}\n" for k in names)
        signed_headers = ";".join(names)
        q = sorted(parse_qsl(u.query, keep_blank_values=True))
        canonical_query = "&".join(f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, v in q)
        canonical_uri = quote(u.path or "/", safe="/-_.~%")
        payload_hash = hashlib.sha256(content or b"").hexdigest()
        creq = "\n".join([method.upper(), canonical_uri, canonical_query, canonical_headers, signed_headers, payload_hash])
        scope = f"{datestamp}/{region}/{service}/aws4_request"
        sts = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(creq.encode()).hexdigest()])

        def _h(key: bytes, msg: str) -> bytes:
            return hmac.new(key, msg.encode(), hashlib.sha256).digest()
        k = _h(_h(_h(_h(("AWS4" + self._s("secret_access_key", "secret_key")).encode(), datestamp), region), service),
               "aws4_request")
        signature = hmac.new(k, sts.encode(), hashlib.sha256).hexdigest()
        headers["Authorization"] = (f"AWS4-HMAC-SHA256 Credential={self._s('access_key_id', 'access_key')}/{scope}, "
                                    f"SignedHeaders={signed_headers}, Signature={signature}")

    def invalidate(self) -> None:
        self._token, self._expires_at = None, 0.0

    # ------------------------------------------------------------------ tokens
    def _get_token(self) -> str:
        if self._token and time.time() < self._expires_at - 60:
            return self._token
        t, c = self.type, self.cfg
        if t == "oauth2_client_credentials":
            data = {"grant_type": "client_credentials"}
            if c.get("scope"):
                data["scope"] = c["scope"]
            if c.get("audience"):
                data["audience"] = c["audience"]
            data.update(c.get("extra_params") or {})
            auth = None
            if c.get("client_auth", "body") == "basic":
                auth = (self._s("client_id"), self._s("client_secret"))
            else:
                data["client_id"], data["client_secret"] = self._s("client_id"), self._s("client_secret")
            r = self.client.post(c["token_url"], data=data, auth=auth)
            body = self._check(r)
            tok, ttl = body.get(c.get("token_field", "access_token")), body.get("expires_in", 1800)
        elif t == "azure_ad":
            tenant = self.secret.get("tenant_id") or c.get("tenant_id")
            if not tenant:
                raise AuthError("Entra ID exige tenant_id (na credencial ou na configuração)")
            authority = c.get("authority", "https://login.microsoftonline.com")
            r = self.client.post(f"{authority}/{tenant}/oauth2/v2.0/token", data={
                "grant_type": "client_credentials", "client_id": self._s("client_id"),
                "client_secret": self._s("client_secret"),
                "scope": c.get("scope", "https://api.securitycenter.microsoft.com/.default")})
            body = self._check(r)
            tok, ttl = body.get("access_token"), body.get("expires_in", 3600)
        elif t == "jwt":  # JWT bearer grant: assina e troca por access token
            r = self.client.post(c["token_url"], data={
                "grant_type": c.get("grant_type", "urn:ietf:params:oauth:grant-type:jwt-bearer"),
                "assertion": self._sign_jwt()})
            body = self._check(r)
            tok, ttl = body.get(c.get("token_field", "access_token")), body.get("expires_in", 1800)
        elif t == "session_login":
            body_tpl = c.get("login_body") or {"username": "{username}", "password": "{password}"}
            payload = {k: (v.replace("{username}", self.secret.get("username", ""))
                           .replace("{password}", self.secret.get("password", ""))
                           .replace("{api_key}", self.secret.get("api_key", "")) if isinstance(v, str) else v)
                       for k, v in body_tpl.items()}
            r = self.client.post(c["login_url"], json=payload)
            body = self._check(r)
            from .http_source import get_path
            tok, ttl = get_path(body, c.get("token_path", "data.session")), c.get("ttl_seconds", 240)
        else:  # pragma: no cover
            raise AuthError(t)
        if not tok:
            raise AuthError("o endpoint de token não devolveu token")
        self._token, self._expires_at = str(tok), time.time() + float(ttl or 600)
        return self._token

    def _sign_jwt(self) -> str:
        c = self.cfg
        alg = c.get("algorithm", "RS256")
        now = int(time.time())
        claims = {"iat": now, "exp": now + int(c.get("ttl_seconds", 300)), "jti": str(uuid.uuid4())}
        for k in ("iss", "sub", "aud"):
            if c.get(k):
                claims[k] = c[k]
        claims.update(c.get("claims") or {})
        key = self._s("private_key", "secret", "value") if alg.startswith(("RS", "ES", "PS")) else self._s("secret", "private_key", "value")
        headers = {"kid": self.secret["key_id"]} if self.secret.get("key_id") else None
        return jwt.encode(claims, key, algorithm=alg, headers=headers)

    @staticmethod
    def _check(r: httpx.Response) -> dict[str, Any]:
        if r.status_code >= 400:
            raise AuthError(f"falha ao obter token: HTTP {r.status_code} {r.text[:300]}")
        try:
            return r.json()
        except ValueError as e:
            raise AuthError("resposta de token não é JSON") from e
