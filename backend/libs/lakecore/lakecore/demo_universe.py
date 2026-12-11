"""Universo simulado de uma empresa fictícia e as respostas das APIs no formato de cada ferramenta.

Os dados passam pelos conectores REAIS (mesma autenticação, paginação e gravação): só o transporte
HTTP é simulado. CVEs são fictícios (CVE-2099-xxxx) para nunca serem confundidos com dados reais.

Há ruído proposital para exercitar a reconciliação e a qualidade do inventário:
- nomes diferentes por ferramenta (FQDN minúsculo, nome curto maiúsculo);
- máquinas fora do CMDB (shadow IT) e itens aposentados que continuam no CMDB;
- duplicidades no CMDB, série ausente, IP divergente entre CMDB e ferramentas;
- agentes sem contato há semanas e máquinas sem nenhum agente.
"""
from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urlparse
from xml.sax.saxutils import escape

import httpx

UNITS = [("SP", 0.34), ("RJ", 0.2), ("MG", 0.18), ("PR", 0.15), ("BA", 0.13)]
OS_WKS = [("Windows 11 Enterprise", "windows", 0.55), ("Windows 10 Enterprise", "windows", 0.33), ("macOS 14 Sonoma", "mac", 0.12)]
OS_SRV = [("Windows Server 2022", "windows", 0.35), ("Windows Server 2019", "windows", 0.2),
          ("Red Hat Enterprise Linux 9", "linux", 0.3), ("Ubuntu 22.04 LTS", "linux", 0.15)]
PRODUCTS = {
    "windows": ["Windows SMB", "Windows Kernel", "Microsoft Office", "Microsoft Edge", "Windows Print Spooler", ".NET Runtime",
                "Microsoft Exchange", "Remote Desktop", "Windows LDAP"],
    "linux": ["OpenSSH", "glibc", "OpenSSL", "sudo", "Apache httpd", "nginx", "Linux kernel", "polkit"],
    "mac": ["Safari WebKit", "macOS Kernel", "Apple ImageIO"],
    "any": ["Google Chrome", "Mozilla Firefox", "Java Runtime", "Adobe Acrobat Reader", "7-Zip", "Zoom Client", "VPN Client"],
}
FLAWS = ["execução remota de código", "elevação de privilégio", "divulgação de informação", "negação de serviço",
         "desvio de autenticação", "estouro de memória"]


def _pick(rng: random.Random, items):
    r, acc = rng.random(), 0.0
    for *val, w in items:
        acc += w
        if r <= acc:
            return val if len(val) > 1 else val[0]
    return items[-1][:-1] if len(items[-1]) > 2 else items[-1][0]


def iso(d: datetime | None) -> str | None:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ") if d else None


@dataclass
class Vuln:
    n: int
    cve: str
    qid: int
    title: str
    family: str
    cvss: float
    exploited: bool

    @property
    def severity_en(self) -> str:
        return "Critical" if self.cvss >= 9 else "High" if self.cvss >= 7 else "Medium" if self.cvss >= 4 else "Low"

    @property
    def qualys_sev(self) -> int:
        return 5 if self.cvss >= 9 else 4 if self.cvss >= 7 else 3 if self.cvss >= 4 else 2


@dataclass
class Finding:
    vuln: Vuln
    first_seen: datetime
    fixed_at: datetime | None


@dataclass
class Machine:
    idx: int
    hostname: str
    kind: str  # estação | servidor
    unit: str
    crit: str
    os_name: str
    family: str
    ip: str
    mac: str
    serial: str | None
    owner: str
    tools: dict[str, datetime] = field(default_factory=dict)  # ferramenta -> último contato
    in_cmdb: bool = True
    cmdb_ip: str | None = None
    findings: list[Finding] = field(default_factory=list)

    def fqdn(self) -> str:
        return f"{self.hostname.lower()}.corp.exemplo.local"


class Universe:
    def __init__(self, machines: int = 1000, seed: int = 2026):
        self.rng = rng = random.Random(seed)
        self.now = datetime.now(timezone.utc).replace(microsecond=0, second=0)
        self.vulns = self._vulns()
        self.machines: list[Machine] = []
        n_srv = int(machines * 0.28)
        counters: dict[str, int] = {}
        for i in range(machines):
            kind = "servidor" if i < n_srv else "estação"
            unit = _pick(rng, UNITS)
            os_name, fam = _pick(rng, OS_SRV if kind == "servidor" else OS_WKS)
            prefix = "SRV" if kind == "servidor" else "WKS"
            counters[prefix + unit] = counters.get(prefix + unit, 0) + 1
            host = f"{prefix}-{unit}-{counters[prefix + unit]:04d}"
            crit = rng.choices(["alta", "média", "baixa"], [0.45, 0.4, 0.15] if kind == "servidor" else [0.1, 0.45, 0.45])[0]
            ip = f"10.{UNITS.index(next(u for u in UNITS if u[0] == unit)) + 10}.{rng.randint(0, 254)}.{rng.randint(1, 254)}"
            m = Machine(idx=i, hostname=host, kind=kind, unit=unit, crit=crit, os_name=os_name, family=fam, ip=ip,
                        mac=":".join(f"{rng.randint(0, 255):02x}" for _ in range(6)),
                        serial=None if rng.random() < 0.03 else f"SN{rng.randint(10**7, 10**8 - 1)}",
                        owner=f"{rng.choice(['ana','bruno','carla','diego','elisa','fabio','gabi','heitor','iris','joao'])}.{rng.choice(['silva','souza','lima','costa','rocha','alves'])}{i % 97}@exemplo.com.br")
            m.cmdb_ip = m.ip if rng.random() > 0.05 else f"10.99.{rng.randint(0, 254)}.{rng.randint(1, 254)}"
            m.in_cmdb = rng.random() > 0.03
            self._tools(m)
            if rng.random() < 0.015:  # máquinas do CMDB sem nenhum agente instalado
                m.tools = {}
            self._findings(m)
            self.machines.append(m)
        # shadow IT: só aparecem nas ferramentas, nunca no CMDB
        for j in range(max(3, machines // 50)):
            m = Machine(idx=machines + j, hostname=f"DESKTOP-{rng.randint(10**5, 10**6 - 1):X}", kind="estação",
                        unit=_pick(rng, UNITS), crit="baixa", os_name="Windows 11 Pro", family="windows",
                        ip=f"192.168.{rng.randint(0, 20)}.{rng.randint(2, 250)}", mac="00:00:00:00:00:00", serial=None,
                        owner="desconhecido", in_cmdb=False)
            m.tools = {t: self.now - timedelta(hours=rng.randint(1, 72)) for t in ("qualys", "crowdstrike") if rng.random() < 0.7}
            if not m.tools:
                m.tools = {"qualys": self.now - timedelta(days=1)}
            self._findings(m)
            self.machines.append(m)
        # itens aposentados que continuam no CMDB e duplicidades
        self.retired = [f"WKS-{_pick(rng, UNITS)}-9{k:03d}" for k in range(max(5, machines // 25))]
        self.duplicates = [m for m in self.machines if m.in_cmdb and rng.random() < 0.015]

    # ------------------------------------------------------------------ geração
    def _vulns(self) -> list[Vuln]:
        rng, out = self.rng, []
        fams = ["windows"] * 30 + ["linux"] * 22 + ["mac"] * 6 + ["any"] * 22
        for n, fam in enumerate(fams, start=1):
            cvss = round(min(10.0, max(2.0, rng.gauss(7.2, 1.7))), 1)
            prod = rng.choice(PRODUCTS[fam])
            out.append(Vuln(n=n, cve=f"CVE-2099-{1000 + n}", qid=380000 + n * 7,
                            title=f"{prod}: {rng.choice(FLAWS)}", family=fam, cvss=cvss,
                            exploited=cvss >= 8 and rng.random() < 0.3))
        return out

    def _tools(self, m: Machine) -> None:
        rng = self.rng
        cover = {"tanium": 0.93, "qualys": 0.88, "crowdstrike": 0.95 if m.kind == "servidor" else 0.88,
                 "defender": 0.72 if m.family == "windows" else 0.0, "trendmicro": 0.4 if m.family == "windows" else 0.1}
        for tool, p in cover.items():
            if rng.random() < p:
                stale = rng.random() < 0.05
                m.tools[tool] = self.now - (timedelta(days=rng.randint(20, 90)) if stale else timedelta(hours=rng.randint(1, 60)))

    def _findings(self, m: Machine) -> None:
        rng = self.rng
        pool = [v for v in self.vulns if v.family in (m.family, "any")]
        lam = 6.0 if m.kind == "servidor" else 4.0
        k = min(len(pool), max(0, int(rng.expovariate(1 / lam))))
        for v in rng.sample(pool, k):
            first = self.now - timedelta(days=rng.randint(1, 150), hours=rng.randint(0, 23))
            fixed = None
            if rng.random() < 0.35:
                fixed = first + timedelta(days=rng.randint(2, 60))
                if fixed > self.now:
                    fixed = None
            m.findings.append(Finding(vuln=v, first_seen=first, fixed_at=fixed))

    def seen_by(self, tool: str) -> list[Machine]:
        return [m for m in self.machines if tool in m.tools]

    def detects(self, m: Machine, f: Finding, tool: str) -> bool:
        p = {"qualys": 0.95, "crowdstrike": 0.9, "defender": 0.92}[tool]
        if tool == "defender" and f.vuln.family not in ("windows", "any"):
            return False
        h = (m.idx * 7919 + f.vuln.n * 104729 + len(tool) * 31) % 1000
        return h / 1000 < p


# ============================================================================ transporte simulado
def _json(data, status: int = 200) -> httpx.Response:
    return httpx.Response(status, content=json.dumps(data).encode(), headers={"content-type": "application/json"})


def _xml(text: str) -> httpx.Response:
    return httpx.Response(200, content=text.encode(), headers={"content-type": "text/xml; charset=utf-8"})


def _q(req: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlparse(str(req.url)).query).items()}


class DemoTransport(httpx.BaseTransport):
    def __init__(self, uni: Universe):
        self.u = uni

    def handle_request(self, req: httpx.Request) -> httpx.Response:
        host, path = req.url.host, req.url.path
        try:
            if host == "demo-login.local" or path.endswith("/oauth2/token"):
                return _json({"access_token": "token-de-exemplo", "expires_in": 3600, "token_type": "Bearer"})
            if host == "demo-tanium.local":
                return self._tanium(req)
            if host == "demo-qualys.local":
                return self._qualys(req)
            if host == "demo-crowdstrike.local":
                return self._crowdstrike(req)
            if host == "demo-defender.local":
                return self._defender(req)
            if host == "demo-trendmicro.local":
                return self._trend(req)
            if host == "demo-servicenow.local":
                return self._servicenow(req)
        except Exception as e:  # erro do simulador vira 500 para o conector registrar
            return _json({"error": str(e)}, 500)
        return _json({"error": "endpoint não simulado"}, 404)

    # ------------------------------------------------------------------ Tanium (GraphQL)
    def _tanium(self, req):
        body = json.loads(req.content or b"{}")
        var = body.get("variables") or {}
        first, after = int(var.get("first", 500)), int(var.get("after") or 0)
        ms = self.u.seen_by("tanium")
        page = ms[after:after + first]
        edges = [{"node": {"id": str(10000 + m.idx), "name": m.fqdn(), "computerID": str(900000 + m.idx),
                           "ipAddress": m.ip, "macAddresses": [m.mac], "serialNumber": m.serial,
                           "manufacturer": "Dell Inc." if m.kind == "estação" else "HPE", "domainName": "corp.exemplo.local",
                           "eidLastSeen": iso(m.tools["tanium"]),
                           "os": {"name": m.os_name, "platform": m.family.capitalize()}}} for m in page]
        end = after + len(page)
        return _json({"data": {"endpoints": {"edges": edges, "pageInfo": {"hasNextPage": end < len(ms),
                                                                         "endCursor": str(end) if end < len(ms) else None}}}})

    # ------------------------------------------------------------------ Qualys VMDR (XML)
    def _qualys(self, req):
        q, path = _q(req), req.url.path
        start = int(q.get("id_min", 0))
        size = 250
        base = f"https://demo-qualys.local{path}"
        if path.endswith("/knowledge_base/vuln/"):
            vulns = "".join(
                f"<VULN><QID>{v.qid}</QID><VULN_TYPE>Vulnerability</VULN_TYPE><SEVERITY_LEVEL>{v.qualys_sev}</SEVERITY_LEVEL>"
                f"<TITLE>{escape(v.title)}</TITLE><PATCHABLE>1</PATCHABLE>"
                f"<CVE_LIST><CVE><ID>{v.cve}</ID><URL>https://exemplo.invalid/{v.cve}</URL></CVE></CVE_LIST>"
                f"<CVSS_V3><BASE>{v.cvss}</BASE></CVSS_V3>"
                + (f"<THREAT_INTELLIGENCE><THREAT_INTEL>Active_Attacks</THREAT_INTEL></THREAT_INTELLIGENCE>" if v.exploited else "")
                + "</VULN>" for v in self.u.vulns)
            return _xml(f"<KNOWLEDGE_BASE_VULN_LIST_OUTPUT><RESPONSE><VULN_LIST>{vulns}</VULN_LIST></RESPONSE></KNOWLEDGE_BASE_VULN_LIST_OUTPUT>")
        ms = self.u.seen_by("qualys")
        if path.endswith("/vm/detection/"):
            rows = []
            for m in ms:
                dets = [f for f in m.findings if self.u.detects(m, f, "qualys")]
                if len(dets) >= 2:  # hosts com 0 ou 1 detecção ficam fora da lista
                    rows.append((m, dets))
            page = rows[start:start + size]
            hosts = "".join(
                f"<HOST><ID>{20000 + m.idx}</ID><IP>{m.ip}</IP><DNS>{m.fqdn()}</DNS><NETBIOS>{m.hostname}</NETBIOS>"
                f"<LAST_VM_SCANNED_DATE>{iso(m.tools['qualys'])}</LAST_VM_SCANNED_DATE><DETECTION_LIST>"
                + "".join(f"<DETECTION><QID>{f.vuln.qid}</QID><TYPE>Confirmed</TYPE><SEVERITY>{f.vuln.qualys_sev}</SEVERITY>"
                          f"<STATUS>{'Fixed' if f.fixed_at else 'Active'}</STATUS><FIRST_FOUND_DATETIME>{iso(f.first_seen)}</FIRST_FOUND_DATETIME>"
                          f"<LAST_FOUND_DATETIME>{iso(f.fixed_at or m.tools['qualys'])}</LAST_FOUND_DATETIME></DETECTION>" for f in dets)
                + "</DETECTION_LIST></HOST>" for m, dets in page)
            warn = (f"<WARNING><CODE>1980</CODE><URL>{escape(base + '?' + urlencode({**q, 'id_min': start + size}))}</URL></WARNING>"
                    if start + size < len(rows) else "")
            return _xml(f"<HOST_LIST_VM_DETECTION_OUTPUT><RESPONSE><HOST_LIST>{hosts}</HOST_LIST>{warn}</RESPONSE></HOST_LIST_VM_DETECTION_OUTPUT>")
        page = ms[start:start + size]
        hosts = "".join(
            f"<HOST><ID>{20000 + m.idx}</ID><IP>{m.ip}</IP><TRACKING_METHOD>QAGENT</TRACKING_METHOD><DNS>{m.fqdn()}</DNS>"
            f"<NETBIOS>{m.hostname}</NETBIOS><OS>{escape(m.os_name)}</OS><LAST_VULN_SCAN_DATETIME>{iso(m.tools['qualys'])}</LAST_VULN_SCAN_DATETIME></HOST>"
            for m in page)
        warn = (f"<WARNING><CODE>1980</CODE><URL>{escape(base + '?' + urlencode({**q, 'id_min': start + size}))}</URL></WARNING>"
                if start + size < len(ms) else "")
        return _xml(f"<HOST_LIST_OUTPUT><RESPONSE><HOST_LIST>{hosts}</HOST_LIST>{warn}</RESPONSE></HOST_LIST_OUTPUT>")

    # ------------------------------------------------------------------ CrowdStrike Falcon
    def _crowdstrike(self, req):
        q, path = _q(req), req.url.path
        ms = self.u.seen_by("crowdstrike")
        by_id = {f"cs{m.idx:08x}": m for m in ms}
        if path == "/devices/queries/devices-scroll/v1":
            off, lim = int(q.get("offset") or 0), int(q.get("limit", 5000))
            ids = list(by_id)[off:off + lim]
            nxt = off + len(ids)
            return _json({"resources": ids, "meta": {"pagination": {"offset": str(nxt) if nxt < len(by_id) else "", "total": len(by_id)}}})
        if path == "/devices/entities/devices/v2":
            ids = json.loads(req.content or b"{}").get("ids", [])
            res = []
            for i in ids:
                m = by_id.get(i)
                if m:
                    res.append({"device_id": i, "hostname": m.hostname, "local_ip": m.ip, "mac_address": m.mac.replace(":", "-"),
                                "os_version": m.os_name, "platform_name": m.family.capitalize(), "serial_number": m.serial,
                                "agent_version": "7.18.18004.0", "status": "normal", "last_seen": iso(m.tools["crowdstrike"]),
                                "first_seen": iso(m.tools["crowdstrike"] - timedelta(days=200)),
                                "modified_timestamp": iso(m.tools["crowdstrike"])})
            return _json({"resources": res})
        if path == "/spotlight/combined/vulnerabilities/v1":
            after, lim = int(q.get("after") or 0), int(q.get("limit", 400))
            items = []
            for i, m in by_id.items():
                for f in m.findings:
                    if not f.fixed_at and self.u.detects(m, f, "crowdstrike"):
                        items.append({"id": f"{i}_{f.vuln.cve}", "aid": i, "status": "open",
                                      "created_timestamp": iso(f.first_seen + timedelta(hours=6)), "updated_timestamp": iso(self.u.now),
                                      "cve": {"id": f.vuln.cve, "base_score": f.vuln.cvss, "severity": f.vuln.severity_en.upper(),
                                              "exploit_status": 90 if f.vuln.exploited else 0},
                                      "host_info": {"hostname": m.hostname, "local_ip": m.ip, "platform": m.family.capitalize()}})
            page = items[after:after + lim]
            nxt = after + len(page)
            return _json({"resources": page, "meta": {"pagination": {"after": str(nxt) if nxt < len(items) else None, "total": len(items)}}})
        return _json({"errors": ["não simulado"]}, 404)

    # ------------------------------------------------------------------ Microsoft Defender
    def _defender(self, req):
        q, path = _q(req), req.url.path
        skip, top = int(q.get("$skip", 0)), 500
        ms = self.u.seen_by("defender")
        base = f"https://demo-defender.local{path}"
        if path == "/api/machines":
            items = [{"id": f"md{m.idx:010x}", "computerDnsName": m.fqdn(), "lastIpAddress": m.ip, "osPlatform": m.os_name.split(" Enterprise")[0],
                      "healthStatus": "Active" if (self.u.now - m.tools["defender"]).days < 7 else "Inactive",
                      "onboardingStatus": "Onboarded", "lastSeen": iso(m.tools["defender"]),
                      "riskScore": "High" if any(not f.fixed_at and f.vuln.cvss >= 9 for f in m.findings) else "Medium",
                      "exposureLevel": "Medium"} for m in ms]
        elif path == "/api/vulnerabilities/machinesVulnerabilities":
            items = [{"id": f"md{m.idx:010x}-{f.vuln.cve}", "cveId": f.vuln.cve, "machineId": f"md{m.idx:010x}",
                      "fixingKbId": f"KB{5000000 + f.vuln.n}", "productName": f.vuln.title.split(":")[0],
                      "productVendor": "microsoft" if f.vuln.family == "windows" else "vendor", "severity": f.vuln.severity_en}
                     for m in ms for f in m.findings if not f.fixed_at and self.u.detects(m, f, "defender")]
        elif path == "/api/Software":
            items = [{"id": f"sw-{i}", "name": p, "vendor": "microsoft" if fam == "windows" else "outros",
                      "weaknesses": self.u.rng.randint(0, 12), "publicExploit": self.u.rng.random() < 0.2,
                      "exposedMachines": self.u.rng.randint(5, 400)}
                     for i, (fam, p) in enumerate((f, p) for f in ("windows", "any") for p in PRODUCTS[f])]
        else:
            return _json({"error": "não simulado"}, 404)
        page = items[skip:skip + top]
        out = {"@odata.context": base, "value": page}
        if skip + top < len(items):
            out["@odata.nextLink"] = f"{base}?{urlencode({'$skip': skip + top})}"
        return _json(out)

    # ------------------------------------------------------------------ Trend Micro Vision One
    def _trend(self, req):
        q = _q(req)
        skip, top = int(q.get("skipToken", 0)), int(q.get("top", 1000))
        ms = self.u.seen_by("trendmicro")
        page = ms[skip:skip + top]
        items = [{"agentGuid": f"tm-{m.idx:08d}", "endpointName": m.hostname.title() if m.idx % 2 else m.hostname,
                  "osName": m.os_name, "ip": [m.ip], "lastConnectedDateTime": iso(m.tools["trendmicro"]),
                  "protectionManager": "Apex One as a Service"} for m in page]
        out = {"items": items, "totalCount": len(ms)}
        if skip + top < len(ms):
            out["nextLink"] = f"https://demo-trendmicro.local{req.url.path}?{urlencode({'top': top, 'skipToken': skip + top})}"
        return _json(out)

    # ------------------------------------------------------------------ ServiceNow CMDB
    def _servicenow(self, req):
        q, path = _q(req), req.url.path
        off, lim = int(q.get("sysparm_offset", 0)), int(q.get("sysparm_limit", 1000))
        rows = []
        for m in self.u.machines:
            if not m.in_cmdb:
                continue
            rows.append(self._ci(m, f"{m.idx:032x}"))
        for d in self.u.duplicates:
            dup = self._ci(d, f"d{d.idx:031x}")
            dup["name"] = d.hostname.lower()
            dup["serial_number"] = ""
            rows.append(dup)
        for k, name in enumerate(self.u.retired):
            rows.append({"sys_id": f"r{k:031x}", "name": name, "ip_address": "", "serial_number": "", "os": "Windows 7",
                         "install_status": "7", "location": name.split("-")[1], "u_criticidade": "baixa",
                         "assigned_to": "", "sys_class_name": "cmdb_ci_computer", "sys_updated_on": "2024-03-01 10:00:00"})
        if path.endswith("cmdb_ci_server"):
            rows = [r for r in rows if r["sys_class_name"] != "cmdb_ci_computer"]
        return _json({"result": rows[off:off + lim]})

    def _ci(self, m: Machine, sys_id: str) -> dict:
        cls = "cmdb_ci_computer" if m.kind == "estação" else ("cmdb_ci_win_server" if m.family == "windows" else "cmdb_ci_linux_server")
        return {"sys_id": sys_id, "name": m.hostname, "ip_address": m.cmdb_ip, "serial_number": m.serial or "",
                "os": m.os_name, "install_status": "1", "location": m.unit, "u_criticidade": m.crit, "assigned_to": m.owner,
                "sys_class_name": cls, "sys_updated_on": (self.u.now - timedelta(days=m.idx % 40)).strftime("%Y-%m-%d %H:%M:%S")}


_CURRENT: Universe | None = None


def set_universe(u: Universe | None) -> None:
    global _CURRENT
    _CURRENT = u


def transport() -> DemoTransport:
    global _CURRENT
    if _CURRENT is None:
        _CURRENT = Universe()
    return DemoTransport(_CURRENT)
