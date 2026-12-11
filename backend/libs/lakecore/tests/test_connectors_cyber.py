"""Motor de conectores com os padrões das integrações de segurança (respostas simuladas)."""
import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from lakecore.connectors.http_source import HttpSource, SourceError
from lakecore.connectors.templates import HTTP_TEMPLATES, list_templates
from lakecore.conventions import (date_math, format_datetime, multi_target, normalize_cron, parse_bytes,
                                  parse_duration, render, trace_id)


def src(config, handler, secret=None):
    return HttpSource({"max_retries": 1, **config}, secret or {}, transport=httpx.MockTransport(handler))


# ----------------------------------------------------------------------------- convenções
def test_conventions():
    now = datetime(2026, 12, 5, 14, 37, tzinfo=timezone.utc)
    assert date_math("now-1d/d", now) == datetime(2026, 12, 4, tzinfo=timezone.utc)
    assert date_math("now-1M/M", now) == datetime(2026, 11, 1, tzinfo=timezone.utc)
    assert date_math("2026-01-31||+1M/d") == datetime(2026, 2, 28, tzinfo=timezone.utc)
    assert format_datetime(now, "yyyy-MM-dd'T'HH:mm") == "2026-12-05T14:37"  # mm = minuto, MM = mês
    assert render({"a": "{{now-7d/d|yyyy-MM-dd}}", "b": "{{watermark|epoch_second}}"}, "2026-12-01T00:00:00Z", now) == \
        {"a": "2026-11-28", "b": 1796083200}
    names = ["gold.a", "gold.tmp1", "gold.tmp2", "gold._oculta"]
    assert multi_target(names, "gold.*,-gold.tmp*") == ["gold.a"]
    assert set(multi_target(names, "gold.tmp*,-gold.tmp1,gold.*")) == {"gold.a", "gold.tmp1", "gold.tmp2"}
    assert multi_target(names, "gold._*") == ["gold._oculta"]
    with pytest.raises(ValueError):
        multi_target(names, "-")
    assert normalize_cron("0 5 9 ? * MON-FRI") == "5 9 * * 1-5"
    assert normalize_cron("0 5 9 ? * 6#1") == "5 9 * * 5#1"
    with pytest.raises(ValueError):
        normalize_cron("0 0 9 15W * ?")
    assert parse_duration("500ms") == 0.5 and parse_duration("2h") == 7200 and parse_bytes("512mb") == 512 * 1024 ** 2


def test_templates_all_have_category_and_pattern():
    t = list_templates()["http"]
    assert len(t) >= 30
    for k, v in t.items():
        assert v["category"] and v["pattern"], k
        for ep in v["config"]["endpoints"]:
            assert ep.get("target_table"), (k, ep.get("name"))


# ----------------------------------------------------------------------------- rastreio e limites
def test_trace_headers_and_rate_limit_headers():
    seen = []

    def handler(req: httpx.Request):
        seen.append(req.headers)
        return httpx.Response(200, json={"data": [{"id": 1}]}, headers={"X-Rate-Limit-Remaining": "5"})

    s = src({"base_url": "https://x", "opaque_id": "lakehouse:teste"}, handler)
    list(s.iter_pages({"path": "/a", "records_path": "data"}, None))
    assert seen[0]["x-opaque-id"] == "lakehouse:teste" and trace_id(seen[0]["traceparent"])


def test_retry_after_on_429(monkeypatch):
    calls = {"n": 0}
    slept = []
    monkeypatch.setattr("lakecore.connectors.http_source.time.sleep", lambda s: slept.append(s))

    def handler(req):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, json=[{"id": 1}])

    s = src({"base_url": "https://x"}, handler)
    assert list(s.iter_pages({"path": "/a"}, None)) == [[{"id": 1}]]
    assert 7 in slept


def test_non_idempotent_post_not_retried_on_read_timeout():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        raise httpx.ReadTimeout("lento", request=req)

    s = src({"base_url": "https://x", "max_retries": 3}, handler)
    with pytest.raises(SourceError):
        list(s.iter_pages({"path": "/criar", "method": "POST", "body": {}, "idempotent": False}, None))
    assert calls["n"] == 1


# ----------------------------------------------------------------------------- paginações
def test_elastic_search_after_with_pit():
    log = []
    docs = [{"_id": str(i), "_index": "alerts", "_source": {"@timestamp": f"2026-12-0{1 + i // 3}T00:00:0{i % 3}Z", "v": i},
             "sort": [i, i]} for i in range(5)]

    def handler(req: httpx.Request):
        log.append((req.method, req.url.path))
        if req.url.path.endswith("/_pit") and req.method == "POST":
            return httpx.Response(200, json={"id": "pit-1"})
        if req.url.path == "/_pit" and req.method == "DELETE":
            return httpx.Response(200, json={"succeeded": True})
        body = json.loads(req.content)
        assert body["pit"]["id"] in ("pit-1", "pit-2") and body["sort"]
        start = (body.get("search_after") or [-1])[0] + 1
        page = docs[start:start + body["size"]]
        return httpx.Response(200, json={"pit_id": "pit-2", "hits": {"hits": page}})

    ep = HTTP_TEMPLATES["elastic_security"]["config"]["endpoints"][0] | {"pagination": {
        "type": "search_after", "size": 2, "pit": True, "index": ".alerts-security.alerts-default"}}
    s = src({"base_url": "https://es"}, handler, {"api_key": "x"})
    out = []
    res = s.read_endpoint(ep, None, out.extend)
    assert [r["v"] for r in out] == [0, 1, 2, 3, 4] and out[0]["_id"] == "0" and "_source" not in out[0]
    assert ("DELETE", "/_pit") in log
    assert res.watermark == "2026-12-02T00:00:01Z"  # maior @timestamp


def test_time_window_with_inner_offset():
    windows = []

    def handler(req: httpx.Request):
        q = parse_qs(urlsplit(str(req.url)).query)
        windows.append((q["lastModStartDate"][0], q["startIndex"][0]))
        idx = int(q["startIndex"][0])
        return httpx.Response(200, json={"totalResults": 3, "vulnerabilities": [{"cve": {"id": f"CVE-{idx + i}"}}
                                                                              for i in range(min(2, 3 - idx))]})

    ep = {"path": "/cves", "records_path": "vulnerabilities", "unwrap": "cve",
          "params": {"lastModStartDate": "{window_start}", "lastModEndDate": "{window_end}"},
          "pagination": {"type": "time_window", "window": "10d", "start": "2026-11-01T00:00:00Z||+0d",
                         "end": "2026-11-21T00:00:00Z||+0d", "format": "yyyy-MM-dd",
                         "inner": {"type": "offset", "offset_param": "startIndex", "limit_param": "resultsPerPage",
                                   "limit": 2, "total_path": "totalResults"}}}
    out = []
    res = src({"base_url": "https://nvd"}, handler).read_endpoint(ep, None, out.extend)
    assert [w[0] for w in windows] == ["2026-11-01", "2026-11-01", "2026-11-11", "2026-11-11"]
    assert len(out) == 6 and out[0] == {"id": "CVE-0"}
    assert res.watermark == "2026-11-21T00:00:00Z"  # próxima execução começa no fim da última janela


def test_tenable_async_export_and_headers_auth():
    state = {"polls": 0}

    def handler(req: httpx.Request):
        assert req.headers["x-apikeys"] == "accessKey=AK; secretKey=SK"
        if req.method == "POST":
            body = json.loads(req.content)
            assert isinstance(body["filters"]["updated_at"], int)  # epoch como número
            return httpx.Response(200, json={"export_uuid": "abc"})
        if req.url.path.endswith("/status"):
            state["polls"] += 1
            return httpx.Response(200, json={"status": "FINISHED" if state["polls"] > 1 else "PROCESSING",
                                             "chunks_available": [1] if state["polls"] == 1 else [1, 2]})
        n = int(req.url.path.rsplit("/", 1)[1])
        return httpx.Response(200, json=[{"id": f"a{n}", "updated_at": f"2026-12-0{n}T00:00:00Z"}])

    ep = HTTP_TEMPLATES["tenable_vm"]["config"]["endpoints"][0] | {}
    ep["pagination"] = {**ep["pagination"], "poll_interval": "0s"}
    s = src({"base_url": "https://cloud.tenable.com", **{"auth": HTTP_TEMPLATES["tenable_vm"]["config"]["auth"]}},
            handler, {"access_key": "AK", "secret_key": "SK"})
    out = []
    res = s.read_endpoint(ep, None, out.extend)
    assert [r["id"] for r in out] == ["a1", "a2"] and res.watermark == "2026-12-02T00:00:00Z"


def test_columnar_response_sentinel():
    def handler(req):
        body = json.loads(req.content)
        assert "datetime(" in body["query"] and "{window_start}" not in body["query"]
        return httpx.Response(200, json={"tables": [{"columns": [{"name": "IncidentNumber"}, {"name": "Title"}],
                                                     "rows": [[1, "a"], [2, "b"]]}]})

    ep = HTTP_TEMPLATES["microsoft_sentinel"]["config"]["endpoints"][0] | {}
    ep["pagination"] = {**ep["pagination"], "window": "1d", "start": "now-1d"}
    recs = next(src({"base_url": "https://la"}, handler).iter_pages(ep, None))
    assert recs == [{"IncidentNumber": 1, "Title": "a"}, {"IncidentNumber": 2, "Title": "b"}]


def test_discovery_sophos():
    def handler(req: httpx.Request):
        if req.url.path == "/whoami/v1":
            return httpx.Response(200, json={"id": "tenant-1", "apiHosts": {"dataRegion": "https://api-eu01.central.sophos.com"}})
        assert req.url.host == "api-eu01.central.sophos.com" and req.headers["x-tenant-id"] == "tenant-1"
        return httpx.Response(200, json={"items": [{"id": "e1"}], "pages": {}})

    cfg = {k: v for k, v in HTTP_TEMPLATES["sophos_central"]["config"].items() if k != "auth"}
    s = src(cfg, handler)
    assert next(s.iter_pages(cfg["endpoints"][0], None)) == [{"id": "e1"}]


def test_cortex_offset_with_end_param():
    seen = []

    def handler(req):
        body = json.loads(req.content)["request_data"]
        seen.append((body["search_from"], body["search_to"]))
        return httpx.Response(200, json={"reply": {"total_count": 150, "endpoints": [{"endpoint_id": i} for i in
                                                                                     range(body["search_from"], min(body["search_to"], 150))]}})

    ep = HTTP_TEMPLATES["cortex_xdr"]["config"]["endpoints"][0]
    pages = list(src({"base_url": "https://xdr"}, handler).iter_pages(ep, None))
    assert seen == [(0, 100), (100, 200)] and sum(len(p) for p in pages) == 150


def test_duo_signature_and_list_cursor():
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        q = parse_qs(urlsplit(str(req.url)).query)
        nxt = None if "next_offset" in q else [1700000000000, "tx1"]
        return httpx.Response(200, json={"response": {"authlogs": [{"timestamp": 1700000000}],
                                                      "metadata": {"next_offset": nxt}}})

    ep = HTTP_TEMPLATES["duo_admin"]["config"]["endpoints"][1]
    s = src({"base_url": "https://api-x.duosecurity.com", "auth": {"type": "duo_hmac"}}, handler,
            {"integration_key": "DIXXX", "secret_key": "segredo"})
    list(s.iter_pages(ep, None))
    assert parse_qs(urlsplit(str(seen[1].url)).query)["next_offset"] == ["1700000000000,tx1"]
    r = seen[0]
    ikey, sig = base64.b64decode(r.headers["authorization"].split()[1]).decode().split(":")
    u = urlsplit(str(r.url))
    from urllib.parse import quote, parse_qsl
    params = "&".join(f"{quote(k, safe='~')}={quote(v, safe='~')}" for k, v in sorted(parse_qsl(u.query)))
    canon = "\n".join([r.headers["date"], "GET", u.hostname, u.path, params])
    assert ikey == "DIXXX" and sig == hmac.new(b"segredo", canon.encode(), hashlib.sha512).hexdigest()


def test_sigv4_matches_aws_reference():
    """Mesmo resultado da implementação oficial (botocore) com data fixa."""
    from lakecore.connectors.auth import Authenticator
    a = Authenticator({"type": "aws_sigv4", "region": "us-east-1", "service": "securityhub"},
                      {"access_key_id": "AKIDEXAMPLE", "secret_access_key": "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"},
                      httpx.Client())
    h = {"Content-Type": "application/json"}
    body = json.dumps({"MaxResults": 100, "Filters": {}}, separators=(",", ":")).encode()
    a._sign_sigv4(h, "POST", "https://securityhub.us-east-1.amazonaws.com/findings?x=1&a=b%20c", body,
                  now=datetime(2026, 12, 5, 12, 0, 0, tzinfo=timezone.utc))
    assert h["Authorization"].endswith("Signature=29d130827d0c25b9dbee4a435208ef12f5d4847d37ae8bb705b611f4d868b506")
    assert "SignedHeaders=content-type;host;x-amz-date" in h["Authorization"]
