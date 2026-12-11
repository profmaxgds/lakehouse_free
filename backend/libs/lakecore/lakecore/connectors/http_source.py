"""Leitura genérica de APIs REST: paginação, incremental, detalhe em duas etapas, JSON ou XML."""
from __future__ import annotations

import json
import random
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator
from datetime import timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

import httpx

from ..conventions import (date_math, format_datetime, new_traceparent, parse_datetime, parse_duration, render)
from .auth import Authenticator

PAGINATION_TYPES = {
    "none": "Sem paginação",
    "offset": "Offset + limit",
    "page": "Número da página",
    "cursor": "Cursor/token na resposta",
    "next_url": "URL da próxima página na resposta",
    "link_header": "Header Link rel=next",
    "search_after": "Elasticsearch search_after (com PIT opcional)",
    "time_window": "Janelas de tempo (ex.: 1h por chamada) com paginação interna",
    "async_export": "Exportação assíncrona (pede, acompanha e baixa os pedaços — Tenable)",
}

# Métodos que podem ser repetidos sem efeito colateral. POST de busca (GraphQL, _search) é marcado como
# idempotente no endpoint (padrão das leituras); um POST que cria algo deve usar "idempotent": false.
_IDEMPOTENT = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}


class SourceError(RuntimeError):
    pass


def get_path(obj: Any, path: str | None, default: Any = None) -> Any:
    """Busca por caminho com pontos ('meta.pagination.offset'). Aceita chaves com ponto ('@odata.nextLink')."""
    if path in (None, "", "$"):
        return obj
    if isinstance(obj, dict) and path in obj:
        return obj[path]
    cur = obj
    parts = path.split(".")
    i = 0
    while i < len(parts):
        if isinstance(cur, dict):
            # tenta juntar partes para chaves que contêm ponto
            for j in range(len(parts), i, -1):
                k = ".".join(parts[i:j])
                if k in cur:
                    cur, i = cur[k], j
                    break
            else:
                return default
        elif isinstance(cur, list) and parts[i].isdigit() and int(parts[i]) < len(cur):
            cur, i = cur[int(parts[i])], i + 1
        else:
            return default
    return cur


def xml_to_dict(text: str) -> dict[str, Any]:
    def conv(el: ET.Element) -> Any:
        children = list(el)
        d: dict[str, Any] = {f"@{k}": v for k, v in el.attrib.items()}
        if not children:
            txt = (el.text or "").strip()
            return txt if not d else {**d, "#text": txt} if txt else d
        for ch in children:
            v = conv(ch)
            if ch.tag in d:
                if not isinstance(d[ch.tag], list):
                    d[ch.tag] = [d[ch.tag]]
                d[ch.tag].append(v)
            else:
                d[ch.tag] = v
        return d
    root = ET.fromstring(text)
    return {root.tag: conv(root)}


def set_path(obj: dict[str, Any], key: str, value: Any) -> None:
    """Define valor em caminho com pontos (ex.: variables.after para GraphQL)."""
    parts = key.split(".")
    cur = obj
    for k in parts[:-1]:
        if not isinstance(cur.get(k), dict):
            cur[k] = {}
        cur = cur[k]
    cur[parts[-1]] = value


def _as_list(v: Any) -> list[Any]:
    if v is None or v == "":
        return []
    return v if isinstance(v, list) else [v]


@dataclass
class EndpointResult:
    records: list[dict[str, Any]] = field(default_factory=list)
    pages: int = 0
    records_count: int = 0
    watermark: str | None = None


_METADATA_HOSTS = {"metadata.google.internal", "metadata.azure.com", "metadata", "instance-data"}


def _guard_destination(request: httpx.Request, allow_loopback: bool = False) -> None:
    """Bloqueia destinos que um conector nunca deveria chamar: metadados da nuvem (que entregam as
    credenciais da identidade do pod), link-local e, salvo exceção, a própria máquina. Redes privadas
    (10.x, 172.16-31.x, 192.168.x) continuam liberadas: ferramentas internas ficam nelas."""
    import ipaddress
    import socket
    host = (request.url.host or "").strip("[]").lower()
    if not host:
        raise SourceError("endereço sem host")
    if host in _METADATA_HOSTS:
        raise SourceError(f"destino bloqueado por segurança: {host} (serviço de metadados da nuvem)")
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(host, request.url.port or 443, proto=socket.IPPROTO_TCP)}
    except socket.gaierror:
        return  # o próprio httpx vai relatar que o nome não existe
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or str(ip) in {"100.100.100.200", "fd00:ec2::254"}:
            raise SourceError(f"destino bloqueado por segurança: {host} → {ip} (link-local/metadados)")
        if ip.is_loopback and not allow_loopback:
            raise SourceError(f"destino bloqueado por segurança: {host} → {ip} (a própria máquina); "
                              "se for intencional, ligue 'permitir localhost' no conector")


class HttpSource:
    def __init__(self, config: dict[str, Any], secret: dict[str, Any], *, log: Callable[[str], None] | None = None,
                 transport: httpx.BaseTransport | None = None):
        self.cfg = config
        self.log = log or (lambda m: None)
        self.base_url = (config.get("base_url") or "").rstrip("/") + "/"
        # Convenção do Elastic: tempo de resposta longo (há chamadas que levam minutos) e conexão curta;
        # TCP keepalive detecta queda real da rede sem derrubar respostas demoradas.
        read_timeout = parse_duration(config.get("timeout", "60s"), 60.0)
        timeout = httpx.Timeout(read_timeout, connect=parse_duration(config.get("connect_timeout", "15s"), 15.0))
        guard = transport is None  # transporte simulado (dados de exemplo, testes) não passa pela proteção SSRF
        if transport is None:
            import socket
            try:
                transport = httpx.HTTPTransport(verify=config.get("verify_ssl", True), retries=0,
                                                socket_options=[(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)])
            except TypeError:  # httpx antigo sem socket_options
                transport = None
        self.opaque_id = str(config.get("opaque_id") or "lakehouse-connector")
        self.extra_headers: dict[str, str] = {}
        self._discovered = not config.get("discovery")
        self._sleep_until = 0.0
        self.last_window_end: str | None = None
        self.client = httpx.Client(timeout=timeout, verify=config.get("verify_ssl", True),
                                   headers={"Accept": "application/json", "User-Agent": "lakehouse-connector/1.0",
                                            **(config.get("headers") or {})},
                                   transport=transport, follow_redirects=True,
                                   event_hooks={} if not guard else {"request": [
                                       lambda req: _guard_destination(req, bool(config.get("allow_loopback")))]})
        self.auth = Authenticator(config.get("auth") or {"type": "none"}, secret, self.client)
        rpm = float(config.get("rate_limit_per_min") or 0)
        self.min_interval = 60.0 / rpm if rpm > 0 else 0.0
        self._last_call = 0.0
        self.max_retries = int(config.get("max_retries", 5))
        self.max_pages = int(config.get("max_pages", 100000))

    def close(self) -> None:
        self.client.close()

    # ------------------------------------------------------------------ HTTP
    def request(self, method: str, url: str, *, params: dict | None = None, body: Any = None,
                headers: dict | None = None, fmt: str = "json", idempotent: bool | None = None) -> tuple[Any, httpx.Response]:
        full = url if url.startswith("http") else urljoin(self.base_url, url.lstrip("/"))
        method = method.upper()
        can_retry_network = idempotent if idempotent is not None else method in _IDEMPOTENT
        attempt = 0
        while True:
            wait = max(self.min_interval - (time.time() - self._last_call), self._sleep_until - time.time())
            if wait > 0:
                time.sleep(min(wait, 120))
            # X-Opaque-Id fixo por cliente (convenção do Elastic) e traceparent novo por requisição (W3C)
            h = {"X-Opaque-Id": self.opaque_id, "traceparent": new_traceparent(), **self.extra_headers, **(headers or {})}
            p = dict(params or {})
            self.auth.apply(h, p)
            self._last_call = time.time()
            try:
                if self.auth.signs_request:
                    target = httpx.URL(full, params=p or None)
                    if isinstance(body, (dict, list)):
                        content = json.dumps(body, separators=(",", ":")).encode()
                        h.setdefault("Content-Type", "application/json")
                    else:
                        content = body.encode() if isinstance(body, str) else (body or b"")
                    self.auth.sign(h, method, str(target), content)
                    r = self.client.request(method, target, headers=h, content=content or None)
                else:
                    kwargs: dict[str, Any] = {"params": p or None, "headers": h}
                    if body is not None:
                        if isinstance(body, (dict, list)):
                            kwargs["json"] = body
                        else:
                            kwargs["content"] = body
                    r = self.client.request(method, full, **kwargs)
            except httpx.TransportError as e:
                # pedido que pode ter sido executado (timeout de leitura) só é repetido se for idempotente
                if attempt >= self.max_retries or (not can_retry_network and isinstance(e, httpx.ReadTimeout)):
                    raise SourceError(f"falha de rede em {full}: {type(e).__name__} {e}") from e
                attempt += 1
                self._backoff(attempt, None)
                continue
            self._note_rate_limit(r)
            if r.status_code == 401 and attempt == 0:
                self.auth.invalidate()
                attempt += 1
                continue
            if r.status_code == 429 or r.status_code >= 500:
                if attempt >= self.max_retries:
                    raise SourceError(f"HTTP {r.status_code} em {full}: {r.text[:300]}")
                attempt += 1
                self.log(f"HTTP {r.status_code}, nova tentativa {attempt}/{self.max_retries}")
                self._backoff(attempt, self._retry_after(r))
                continue
            if r.status_code >= 400:
                raise SourceError(f"HTTP {r.status_code} em {full}: {r.text[:500]}")
            if not r.content:
                return {}, r
            if fmt == "xml" or "xml" in r.headers.get("content-type", "") and fmt != "json":
                return xml_to_dict(r.text), r
            if fmt == "ndjson" or "ndjson" in r.headers.get("content-type", ""):
                return [json.loads(line) for line in r.text.splitlines() if line.strip()], r
            try:
                return r.json(), r
            except ValueError:
                if r.text.lstrip().startswith("<"):
                    return xml_to_dict(r.text), r
                raise SourceError(f"resposta não é JSON em {full}")

    @staticmethod
    def _retry_after(r: httpx.Response) -> str | None:
        """Segundos de espera informados pela API: Retry-After (segundos ou data HTTP) ou cabeçalhos de reset."""
        ra = r.headers.get("retry-after")
        if ra:
            if ra.strip().isdigit():
                return ra.strip()
            try:
                return str(max(0, int(parsedate_to_datetime(ra).timestamp() - time.time())))
            except (TypeError, ValueError):
                pass
        for name in ("x-ratelimit-reset", "x-rate-limit-reset", "ratelimit-reset"):
            v = r.headers.get(name)
            if v and v.strip().replace(".", "", 1).isdigit():
                n = float(v)
                return str(int(n - time.time()) if n > 1e9 else int(n))  # época (Okta) ou segundos (IETF)
        return None

    def _note_rate_limit(self, r: httpx.Response) -> None:
        """Cota esgotada (remaining = 0): espera o reset antes da próxima chamada, sem tomar um 429."""
        for name in ("x-ratelimit-remaining", "x-rate-limit-remaining", "ratelimit-remaining"):
            v = r.headers.get(name)
            if v is not None and v.strip() == "0":
                secs = self._retry_after(r)
                if secs and secs.isdigit():
                    self._sleep_until = time.time() + min(int(secs), 120)
                    self.log(f"cota da API esgotada; aguardando {min(int(secs), 120)} s")
                break

    def _discover(self) -> None:
        """Descobre o endereço da API e cabeçalhos extras numa chamada inicial (ex.: Sophos /whoami)."""
        if self._discovered:
            return
        self._discovered = True
        d = self.cfg["discovery"]
        data, _ = self.request(d.get("method", "GET"), d["url"])
        if d.get("base_url_path"):
            base = get_path(data, d["base_url_path"])
            if not base:
                raise SourceError(f"descoberta: {d['base_url_path']} não veio na resposta")
            self.base_url = str(base).rstrip("/") + "/"
        for header, path in (d.get("headers") or {}).items():
            v = get_path(data, path)
            if v is not None:
                self.extra_headers[header] = str(v)

    def _extract(self, data: Any, ep: dict[str, Any]) -> list[dict[str, Any]]:
        """Registros da resposta: lista em records_path, formato colunar (columns_path + rows_path, ex.:
        Log Analytics/Sentinel) e "unwrap" (ex.: _source do Elasticsearch, mantendo _id e _index)."""
        if ep.get("columns_path"):
            cols = [c.get("name") if isinstance(c, dict) else str(c) for c in _as_list(get_path(data, ep["columns_path"]))]
            recs = [dict(zip(cols, row)) for row in _as_list(get_path(data, ep.get("rows_path", "rows")))]
        else:
            recs = [r if isinstance(r, dict) else {"value": r} for r in _as_list(get_path(data, ep.get("records_path")))]
        f = ep.get("unwrap")
        if f:
            recs = [{**{k: v for k, v in r.items() if k.startswith("_") and k != f},
                     **(r.get(f) if isinstance(r.get(f), dict) else {})} for r in recs]
        return recs

    @staticmethod
    def _backoff(attempt: int, retry_after: str | None) -> None:
        """Espera informada pela API ou recuo exponencial com variação aleatória (429 repetidos)."""
        if retry_after and retry_after.isdigit():
            time.sleep(min(int(retry_after), 120))
        else:
            time.sleep(min(2 ** attempt + random.random(), 60))

    # ------------------------------------------------------------------ endpoints
    def iter_pages(self, ep: dict[str, Any], watermark: str | None,
                   extra: dict[str, Any] | None = None, resume: dict[str, Any] | None = None
                   ) -> Iterator[list[dict[str, Any]]]:
        """Percorre as páginas do endpoint. Antes de entregar cada página, deixa em `self.checkpoint`
        o estado para continuar DEPOIS dela ({"state": {...}, "done": bool}); passado em `resume`,
        a leitura recomeça na página seguinte, sem repetir as chamadas já feitas."""
        self._discover()
        pag = ep.get("pagination") or {"type": "none"}
        ptype = pag.get("type", "none")
        inc = ep.get("incremental") or {}
        wm = watermark or inc.get("initial")
        if isinstance(wm, str) and wm.startswith("now"):  # marca inicial em date math, ex.: now-30d
            wm = format_datetime(date_math(wm))
        if ptype == "time_window":
            yield from self._iter_windows(ep, wm, resume)
            return
        if ptype == "async_export":
            yield from self._iter_export(ep, wm, resume)
            return
        rs = dict(resume or {})
        method = ep.get("method", "GET")
        fmt = ep.get("format", "json")
        idem = ep.get("idempotent", True)
        # marcadores: {watermark}, {{now-1d/d|yyyy-MM-dd}} (date math do Elastic) e, nas janelas, {window_start}
        params = render(dict(ep.get("params") or {}), wm, extra=extra)
        body = render(json.loads(json.dumps(ep.get("body"))), wm, extra=extra) if ep.get("body") is not None else None
        if inc and wm:
            if inc.get("param"):
                tpl = inc.get("template", "{watermark}")
                params[inc["param"]] = tpl.replace("{watermark}", str(wm))
            if inc.get("body_field") and isinstance(body, dict):
                body[inc["body_field"]] = inc.get("template", "{watermark}").replace("{watermark}", str(wm))
        url = render(ep.get("path", ""), wm, extra=extra)
        page_size = int(pag.get("limit") or pag.get("size") or 100)
        search_after = rs.get("search_after")
        pit_id = None
        if ptype == "search_after" and pag.get("pit"):
            # ao retomar, abre um PIT novo (o anterior pode ter expirado) e segue do último search_after
            keep = pag.get("keep_alive", "2m")
            pdata, _ = self.request("POST", f"/{pag['index']}/_pit", params={"keep_alive": keep}, idempotent=True)
            pit_id = pdata.get("id")
            url = "/_search"  # com PIT o índice não vai no caminho
        offset = int(rs.get("offset", pag.get("start", 0))) if ptype == "offset" else 0
        page_no = int(rs.get("page", pag.get("start", 1))) if ptype == "page" else 0
        cursor = rs.get("cursor")
        if rs.get("url"):  # next_url / link_header
            url, params = rs["url"], dict(rs.get("params") or {})
        pages = 0

        while pages < self.max_pages:
            p = dict(params)
            b = json.loads(json.dumps(body)) if body is not None else None
            target = b if (pag.get("in_body") and isinstance(b, dict)) else p
            put = (lambda k, v: set_path(target, k, v)) if target is b else target.__setitem__
            if ptype == "offset":
                put(pag.get("offset_param", "offset"), offset)
                if pag.get("end_param"):  # APIs que pedem início e fim (Cortex XDR: search_from/search_to)
                    put(pag["end_param"], offset + page_size)
                else:
                    put(pag.get("limit_param", "limit"), page_size)
            elif ptype == "page":
                put(pag.get("page_param", "page"), page_no)
                put(pag.get("size_param", "size"), page_size)
            elif ptype == "cursor":
                if pag.get("limit_param"):
                    put(pag["limit_param"], page_size)
                if cursor:
                    put(pag.get("cursor_param", "cursor"), cursor)
            elif ptype == "search_after":
                b = b if isinstance(b, dict) else {}
                b["size"] = page_size
                if not b.get("sort"):
                    raise SourceError("search_after exige 'sort' no corpo (ex.: [{\"@timestamp\": \"asc\"}, {\"_shard_doc\": \"asc\"}])")
                if search_after is not None:
                    b["search_after"] = search_after
                if pit_id:
                    b["pit"] = {"id": pit_id, "keep_alive": pag.get("keep_alive", "2m")}
            try:
                data, resp = self.request(method, url, params=p, body=b, headers=ep.get("headers"), fmt=fmt, idempotent=idem)
            except Exception:
                self._close_pit(pit_id)
                raise
            records = self._extract(data, ep)
            pages += 1

            # próximo passo, calculado ANTES de entregar a página (é o ponto de retomada dela)
            done, nxt = False, {}
            if ptype == "none":
                done = True
            elif ptype == "search_after":
                hits = _as_list(get_path(data, ep.get("records_path") or "hits.hits"))
                pit_id = data.get("pit_id", pit_id) if isinstance(data, dict) else pit_id
                if not hits or len(hits) < page_size or not isinstance(hits[-1], dict) or not hits[-1].get("sort"):
                    done = True
                else:
                    nxt = {"search_after": hits[-1]["sort"]}
            elif ptype == "offset":
                total = get_path(data, pag.get("total_path")) if pag.get("total_path") else None
                n_off = offset + len(records)
                done = len(records) < page_size or not records or (total is not None and n_off >= int(total))
                nxt = {"offset": n_off}
            elif ptype == "page":
                total_pages = get_path(data, pag.get("total_pages_path")) if pag.get("total_pages_path") else None
                n_page = page_no + 1
                done = not records or (total_pages is None and len(records) < page_size) or (
                    total_pages is not None and n_page > int(total_pages) - (1 - int(pag.get("start", 1))))
                nxt = {"page": n_page}
            elif ptype == "cursor":
                n_cur = get_path(data, pag.get("cursor_path", "next_cursor"))
                if isinstance(n_cur, list):  # ex.: Duo next_offset = [timestamp, txid] → "timestamp,txid"
                    n_cur = pag.get("join", ",").join(str(c) for c in n_cur) if n_cur else None
                done = not n_cur or not records
                nxt = {"cursor": n_cur}
            elif ptype == "next_url":
                n_url = get_path(data, pag.get("next_url_path", "next"))
                done = not n_url
                nxt = {"url": str(n_url) if n_url else None, "params": {}}
            elif ptype == "link_header":
                m = re.search(r'<([^>]+)>\s*;\s*rel="?next"?', resp.headers.get("link", ""))
                done = not m
                nxt = {"url": m.group(1) if m else None, "params": {}}
            self.checkpoint = {"state": nxt, "done": bool(done)}
            yield records

            if done:
                if ptype == "search_after":
                    self._close_pit(pit_id)
                return
            if ptype == "search_after":
                search_after = nxt["search_after"]
            elif ptype == "offset":
                offset = nxt["offset"]
            elif ptype == "page":
                page_no = nxt["page"]
            elif ptype == "cursor":
                cursor = nxt["cursor"]
            elif ptype in ("next_url", "link_header"):
                url, params = nxt["url"], {}

    def _close_pit(self, pit_id: str | None) -> None:
        if pit_id:
            try:
                self.request("DELETE", "/_pit", body={"id": pit_id}, idempotent=True)
            except Exception:  # o PIT expira sozinho pelo keep_alive
                pass

    def _iter_windows(self, ep: dict[str, Any], wm: str | None,
                      resume: dict[str, Any] | None = None) -> Iterator[list[dict[str, Any]]]:
        """Divide o período em janelas (APIs que limitam o intervalo, ex.: Proofpoint 1h, NVD 120 dias).
        Nos parâmetros, {window_start} e {window_end} recebem o início e o fim de cada janela."""
        pag = ep["pagination"]
        rs = resume or {}
        start = parse_datetime(wm) if wm else date_math(pag.get("start", "now-1d"))
        end_all = date_math(pag.get("end", "now")) - timedelta(seconds=parse_duration(pag.get("lag", 0), 0))
        if rs.get("end"):  # retomada: mantém o mesmo fim da execução original
            end_all = parse_datetime(rs["end"])
        step = timedelta(seconds=parse_duration(pag.get("window", "1h")))
        fmt = pag.get("format")
        inner = pag.get("inner") or {"type": "none"}
        cur = parse_datetime(rs["window_start"]) if rs.get("window_start") else start
        inner_resume = rs.get("inner")
        while cur < end_all:
            nxt = min(cur + step, end_all)
            sub = {**ep, "pagination": inner}
            sub.pop("incremental", None)
            for page in self.iter_pages(sub, None, extra={"window_start": format_datetime(cur, fmt),
                                                         "window_end": format_datetime(nxt, fmt)}, resume=inner_resume):
                ck = self.checkpoint
                if ck["done"]:  # última página da janela: a retomada começa na próxima janela
                    self.checkpoint = {"state": {"window_start": format_datetime(nxt), "end": format_datetime(end_all)},
                                       "done": nxt >= end_all, "window_end": format_datetime(nxt)}
                else:
                    self.checkpoint = {"state": {"window_start": format_datetime(cur), "end": format_datetime(end_all),
                                                 "inner": ck["state"]}, "done": False}
                yield page
            inner_resume = None
            self.last_window_end = format_datetime(nxt)
            cur = nxt

    def _iter_export(self, ep: dict[str, Any], wm: str | None,
                     resume: dict[str, Any] | None = None) -> Iterator[list[dict[str, Any]]]:
        """Exportação assíncrona: pede a exportação, acompanha o status e baixa cada pedaço quando fica
        pronto (padrão do Tenable: /vulns/export → /status → /chunks/{n}). Ao retomar, continua a mesma
        exportação e não baixa de novo os pedaços já salvos."""
        pag = ep["pagination"]
        rs = resume or {}
        job = rs.get("job")
        if not job:
            st = pag["start"]
            data, _ = self.request(st.get("method", "POST"), render(st["path"], wm), body=render(st.get("body"), wm),
                                   params=render(st.get("params"), wm), idempotent=False)
            job = get_path(data, pag.get("id_path", "export_uuid"))
            if not job:
                raise SourceError(f"exportação: {pag.get('id_path', 'export_uuid')} não veio na resposta")
        deadline = time.time() + parse_duration(pag.get("timeout", "2h"))
        interval = parse_duration(pag.get("poll_interval", "10s"))
        done_values = {str(v).upper() for v in pag.get("done_values", ["FINISHED"])}
        failed_values = {str(v).upper() for v in pag.get("failed_values", ["ERROR", "CANCELLED"])}
        fetched: list[str] = [str(c) for c in rs.get("fetched") or []]
        while True:
            sdata, _ = self.request("GET", pag["status_path"].replace("{id}", str(job)))
            status = str(get_path(sdata, pag.get("status_field", "status")) or "").upper()
            pending = [c for c in _as_list(get_path(sdata, pag.get("chunks_path", "chunks_available"))) if str(c) not in fetched]
            for i, chunk in enumerate(pending):
                cdata, _ = self.request("GET", pag["chunk_path"].replace("{id}", str(job)).replace("{chunk}", str(chunk)))
                fetched.append(str(chunk))
                last = status in done_values and i == len(pending) - 1
                self.checkpoint = {"state": {"job": job, "fetched": list(fetched)}, "done": last}
                yield self._extract(cdata, ep)
            if status in done_values:
                return
            if status in failed_values:
                raise SourceError(f"a exportação {job} terminou com status {status}")
            if time.time() > deadline:
                raise SourceError(f"a exportação {job} não terminou no prazo ({pag.get('timeout', '2h')})")
            time.sleep(interval)

    def fetch_details(self, ep: dict[str, Any], ids: list[Any]) -> list[dict[str, Any]]:
        det = ep["detail"]
        out: list[dict[str, Any]] = []
        batch = int(det.get("batch_size", 100))
        for i in range(0, len(ids), batch):
            chunk = ids[i:i + batch]
            id_param = det.get("id_param", "ids")
            if det.get("body_mode", "query") == "json":
                data, _ = self.request(det.get("method", "POST"), det["path"], body={id_param: chunk})
            else:
                data, _ = self.request(det.get("method", "GET"), det["path"], params={id_param: chunk})
            out.extend(r for r in _as_list(get_path(data, det.get("records_path", "resources"))) if isinstance(r, dict))
        return out

    def read_endpoint(self, ep: dict[str, Any], watermark: str | None,
                      on_batch: Callable[[list[dict[str, Any]]], None], batch_size: int = 5000) -> EndpointResult:
        """Percorre o endpoint inteiro chamando on_batch a cada lote (evita carregar tudo em memória)."""
        res = EndpointResult(watermark=watermark)
        self.last_window_end = None
        buf: list[dict[str, Any]] = []
        inc_field = (ep.get("incremental") or {}).get("field")
        for page in self.iter_pages(ep, watermark):
            res.pages += 1
            if ep.get("detail"):
                id_field = ep["detail"].get("id_field")
                ids = [get_path(r, id_field) if id_field else r.get("value") for r in page]
                page = self.fetch_details(ep, [i for i in ids if i is not None])
            for r in page:
                if inc_field:
                    v = get_path(r, inc_field)
                    if v is not None and (res.watermark is None or str(v) > str(res.watermark)):
                        res.watermark = str(v)
            buf.extend(page)
            if len(buf) >= batch_size:
                on_batch(buf)
                res.records_count += len(buf)
                buf = []
            if res.pages % 20 == 0:
                self.log(f"{ep.get('name')}: {res.pages} páginas lidas")
        if buf:
            on_batch(buf)
            res.records_count += len(buf)
        if self.last_window_end and not inc_field:  # janelas: a próxima execução começa onde esta parou
            res.watermark = self.last_window_end
        return res

    def sample(self, ep: dict[str, Any], n: int = 10) -> list[dict[str, Any]]:
        for page in self.iter_pages(ep, None):
            if ep.get("detail"):
                id_field = ep["detail"].get("id_field")
                ids = [get_path(r, id_field) if id_field else r.get("value") for r in page[:n]]
                return self.fetch_details(ep, [i for i in ids if i is not None])[:n]
            return page[:n]
        return []
