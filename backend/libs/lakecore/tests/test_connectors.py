import json
import time

import httpx
import jwt
import pytest

from lakecore.connectors.http_source import HttpSource, get_path, xml_to_dict
from lakecore.connectors.writer import records_to_frame


def test_get_path_with_dotted_keys():
    d = {"@odata.nextLink": "u", "meta": {"pagination": {"offset": "abc"}}, "a": [{"b": 1}]}
    assert get_path(d, "@odata.nextLink") == "u"
    assert get_path(d, "meta.pagination.offset") == "abc"
    assert get_path(d, "a.0.b") == 1
    assert get_path(d, "x.y") is None


def test_offset_pagination_and_api_key():
    data = [{"id": i, "updated": f"2026-01-{i:02d}"} for i in range(1, 26)]
    seen_headers = []

    def handler(req: httpx.Request):
        seen_headers.append(req.headers.get("x-api-key"))
        off, lim = int(req.url.params["offset"]), int(req.url.params["limit"])
        return httpx.Response(200, json={"items": data[off:off + lim]})

    cfg = {"base_url": "https://api.test", "auth": {"type": "api_key", "header_name": "X-Api-Key"}}
    src = HttpSource(cfg, {"api_key": "k123"}, transport=httpx.MockTransport(handler))
    ep = {"name": "itens", "path": "/itens", "records_path": "items",
          "pagination": {"type": "offset", "limit": 10}, "incremental": {"field": "updated"}}
    batches = []
    res = src.read_endpoint(ep, None, batches.append, batch_size=7)
    assert res.records_count == 25 and res.pages == 3
    assert res.watermark == "2026-01-25"
    assert set(seen_headers) == {"k123"}


def test_cursor_with_detail_and_oauth2():
    calls = {"token": 0}

    def handler(req: httpx.Request):
        if req.url.path == "/oauth2/token":
            calls["token"] += 1
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 1800})
        assert req.headers["authorization"] == "Bearer tok"
        if req.url.path == "/devices/queries":
            cur = req.url.params.get("offset")
            if cur is None:
                return httpx.Response(200, json={"resources": ["a", "b"], "meta": {"pagination": {"offset": "c1"}}})
            return httpx.Response(200, json={"resources": ["c"], "meta": {"pagination": {"offset": ""}}})
        if req.url.path == "/devices/entities":
            ids = json.loads(req.content)["ids"]
            return httpx.Response(200, json={"resources": [{"device_id": i, "hostname": f"h-{i}"} for i in ids]})
        return httpx.Response(404)

    cfg = {"base_url": "https://api.cs", "auth": {"type": "oauth2_client_credentials", "token_url": "https://api.cs/oauth2/token"}}
    src = HttpSource(cfg, {"client_id": "x", "client_secret": "y"}, transport=httpx.MockTransport(handler))
    ep = {"name": "hosts", "path": "/devices/queries", "records_path": "resources",
          "pagination": {"type": "cursor", "cursor_param": "offset", "cursor_path": "meta.pagination.offset"},
          "detail": {"path": "/devices/entities", "method": "POST", "body_mode": "json", "records_path": "resources"}}
    out = []
    src.read_endpoint(ep, None, out.extend)
    assert [r["hostname"] for r in out] == ["h-a", "h-b", "h-c"]
    assert calls["token"] == 1


def test_next_url_xml_qualys_style():
    page2 = "https://q.test/api/2.0/fo/asset/host/?action=list&id_min=3"

    def handler(req: httpx.Request):
        assert req.headers["authorization"].startswith("Basic ")
        if "id_min" in str(req.url):
            body = "<HOST_LIST_OUTPUT><RESPONSE><HOST_LIST><HOST><ID>3</ID></HOST></HOST_LIST></RESPONSE></HOST_LIST_OUTPUT>"
        else:
            body = (f"<HOST_LIST_OUTPUT><RESPONSE><HOST_LIST><HOST><ID>1</ID><IP>10.0.0.1</IP></HOST><HOST><ID>2</ID></HOST>"
                    f"</HOST_LIST><WARNING><URL>{page2.replace('&', '&amp;')}</URL></WARNING></RESPONSE></HOST_LIST_OUTPUT>")
        return httpx.Response(200, text=body, headers={"content-type": "text/xml"})

    src = HttpSource({"base_url": "https://q.test", "auth": {"type": "basic"}}, {"username": "u", "password": "p"},
                     transport=httpx.MockTransport(handler))
    ep = {"name": "hosts", "path": "/api/2.0/fo/asset/host/", "format": "xml",
          "records_path": "HOST_LIST_OUTPUT.RESPONSE.HOST_LIST.HOST",
          "pagination": {"type": "next_url", "next_url_path": "HOST_LIST_OUTPUT.RESPONSE.WARNING.URL"}}
    out = []
    src.read_endpoint(ep, None, out.extend)
    assert [r["ID"] for r in out] == ["1", "2", "3"]


def test_graphql_cursor_in_body():
    def handler(req: httpx.Request):
        body = json.loads(req.content)
        after = body["variables"].get("after")
        if after is None:
            return httpx.Response(200, json={"data": {"endpoints": {"edges": [{"node": {"id": 1}}],
                                                                      "pageInfo": {"endCursor": "X"}}}})
        return httpx.Response(200, json={"data": {"endpoints": {"edges": [{"node": {"id": 2}}], "pageInfo": {"endCursor": None}}}})

    src = HttpSource({"base_url": "https://t", "auth": {"type": "api_key", "header_name": "session"}}, {"api_key": "s"},
                     transport=httpx.MockTransport(handler))
    ep = {"name": "e", "path": "/graphql", "method": "POST", "body": {"query": "q", "variables": {"first": 1}},
          "records_path": "data.endpoints.edges",
          "pagination": {"type": "cursor", "in_body": True, "cursor_param": "variables.after",
                         "cursor_path": "data.endpoints.pageInfo.endCursor"}}
    out = []
    src.read_endpoint(ep, None, out.extend)
    assert [r["node"]["id"] for r in out] == [1, 2]


def test_jwt_signed_auth_hs256():
    def handler(req: httpx.Request):
        tok = req.headers["authorization"].split(" ", 1)[1]
        claims = jwt.decode(tok, "segredo-jwt-com-32-bytes-minimo!!", algorithms=["HS256"], audience="api")
        assert claims["iss"] == "lake"
        return httpx.Response(200, json=[{"ok": True}])

    cfg = {"base_url": "https://j", "auth": {"type": "jwt", "algorithm": "HS256", "iss": "lake", "aud": "api"}}
    src = HttpSource(cfg, {"secret": "segredo-jwt-com-32-bytes-minimo!!"}, transport=httpx.MockTransport(handler))
    assert src.sample({"name": "x", "path": "/x"}) == [{"ok": True}]


def test_retry_on_429(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    n = {"c": 0}

    def handler(req):
        n["c"] += 1
        return httpx.Response(429, headers={"Retry-After": "1"}) if n["c"] < 3 else httpx.Response(200, json={"v": [1]})

    src = HttpSource({"base_url": "https://r"}, {}, transport=httpx.MockTransport(handler))
    assert src.sample({"name": "x", "path": "/", "records_path": "v"}) == [{"value": 1}]


def test_records_to_frame_types():
    pdf = records_to_frame([{"id": 1, "os": {"name": "Win"}, "tags": ["a"], "score": 1.5, "Last Seen": "x"},
                            {"id": 2, "os": {"name": "Linux"}, "tags": [], "score": None, "Last Seen": None}],
                           source="s", stream="e", batch_id="b")
    assert str(pdf["id"].dtype) == "Int64"
    assert "os_name" in pdf.columns and "last_seen" in pdf.columns
    assert pdf.loc[0, "tags"] == '["a"]'
    assert {"_raw", "_ingested_at", "_batch_id"} <= set(pdf.columns)


def test_xml_to_dict_attributes():
    d = xml_to_dict('<A x="1"><B>t</B><B>u</B></A>')
    assert d == {"A": {"@x": "1", "B": ["t", "u"]}}
