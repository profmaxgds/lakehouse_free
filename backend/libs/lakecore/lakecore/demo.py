"""Gera (e remove) um ambiente de exemplo completo, a partir de Configurações > Dados de exemplo.

Fluxo, igual ao de um ambiente real:
1. cofre e credenciais de exemplo;
2. conectores criados a partir dos MODELOS reais (Tanium, Qualys, CrowdStrike, Defender, Trend Micro, ServiceNow),
   apontando para endereços simulados (*.local) — só o transporte HTTP é simulado;
3. cada conector roda pelo motor real e grava no bronze (catálogo `exemplo`);
4. silver e gold são criados por SQL pelo gateway (como um engenheiro faria);
5. grupos, usuários, permissões, filtro de linha, máscara, métricas, painéis, alerta e consultas salvas.
"""
from __future__ import annotations

import copy
import shutil
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, catalog as cat_mod
from .connectors import runner
from .connectors.templates import HTTP_TEMPLATES
from .demo_universe import Universe, set_universe
from .executor import run_sql
from .models import (Alert, BiDataset, Pipeline, Catalog, Connector, Credential, Dashboard, Grant, Group, Metric, RowFilter, SavedQuery,
                     Setting, Storage, User, Vault)
from .permissions import Principal
from .security import hash_password
from .storage import base_path, storage_for_catalog
from .vault import write_credential

CATALOG = "exemplo"
DEMO_PASSWORD = "Exemplo@2026"
STATE_KEY = "demo"

# ----------------------------------------------------------------------------- estado/progresso
def get_state(db: Session) -> dict[str, Any]:
    s = db.get(Setting, STATE_KEY)
    return dict(s.value) if s else {"status": "idle"}


def _save_state(db: Session, **kw) -> dict[str, Any]:
    s = db.get(Setting, STATE_KEY) or Setting(key=STATE_KEY, value={})
    v = dict(s.value or {})
    v.update(kw)
    s.value = v
    db.add(s)
    db.commit()
    return v


class _Progress:
    def __init__(self, db: Session):
        self.db = db
        self.lines: list[str] = []

    def __call__(self, pct: int, msg: str) -> None:
        self.lines.append(f"{datetime.now().strftime('%H:%M:%S')} {msg}")
        _save_state(self.db, progress=pct, step=msg, log=self.lines[-200:])


# ----------------------------------------------------------------------------- conectores de exemplo
DEMO_SOURCES = [
    # (modelo, nome, host simulado, schema bronze, tipo de credencial, valor, ajustes)
    ("servicenow_cmdb", "exemplo-servicenow-cmdb", "demo-servicenow.local", "bronze_cmdb", "basic",
     {"username": "svc_lakehouse", "password": "senha-de-exemplo"}, {}),
    ("tanium", "exemplo-tanium", "demo-tanium.local", "bronze_tanium", "api_key",
     {"api_key": "token-de-exemplo"}, {"flatten_level": 2}),
    ("qualys_vmdr", "exemplo-qualys", "demo-qualys.local", "bronze_qualys", "basic",
     {"username": "qualys_api", "password": "senha-de-exemplo"}, {}),
    ("crowdstrike_falcon", "exemplo-crowdstrike", "demo-crowdstrike.local", "bronze_crowdstrike", "oauth2_client",
     {"client_id": "exemplo", "client_secret": "segredo-de-exemplo"}, {}),
    ("microsoft_defender", "exemplo-defender", "demo-defender.local", "bronze_defender", "azure_ad",
     {"tenant_id": "00000000-0000-0000-0000-000000000000", "client_id": "exemplo", "client_secret": "segredo-de-exemplo"},
     {"auth_authority": "https://demo-login.local"}),
    ("trendmicro_visionone", "exemplo-trendmicro", "demo-trendmicro.local", "bronze_trendmicro", "bearer",
     {"token": "token-de-exemplo"}, {}),
]


def _demo_config(template: str, host: str, extra: dict[str, Any]) -> dict[str, Any]:
    cfg = copy.deepcopy(HTTP_TEMPLATES[template]["config"])
    cfg["base_url"] = f"https://{host}"
    cfg["demo"] = True
    cfg["rate_limit_per_min"] = 0
    auth = cfg.get("auth") or {}
    if auth.get("token_url"):
        auth["token_url"] = f"https://{host}/oauth2/token"
    if extra.get("auth_authority"):
        auth["authority"] = extra["auth_authority"]
    if extra.get("flatten_level"):
        cfg["flatten_level"] = extra["flatten_level"]
    cfg["auth"] = auth
    for ep in cfg.get("endpoints", []):  # exemplo: sempre substitui (gerar de novo não duplica)
        ep.pop("write_mode", None)
        ep.pop("merge_keys", None)
    return cfg


# ----------------------------------------------------------------------------- pipeline silver e gold
C = CATALOG
PIPELINE_NAME = "exemplo_vulnerabilidades"
# Regras de qualidade do pipeline de exemplo. As de aviso medem o ruído proposital (shadow IT, série ausente)
# sem mudar os números dos painéis; as de FAIL UPDATE protegem os indicadores.
EXPECTATIONS: dict[str, list[str]] = {
    "silver.cves": ["CONSTRAINT cve_preenchido EXPECT (cve IS NOT NULL)",
                    "CONSTRAINT cvss_entre_0_e_10 EXPECT (cvss BETWEEN 0 AND 10)"],
    "silver.ativos": ["CONSTRAINT hostname_preenchido EXPECT (hostname IS NOT NULL) ON VIOLATION DROP ROW",
                      "CONSTRAINT unidade_identificada EXPECT (unidade <> 'Não identificada')",
                      "CONSTRAINT tem_numero_de_serie EXPECT (serial IS NOT NULL)",
                      "CONSTRAINT visto_por_alguma_ferramenta EXPECT (ferramentas > 0)"],
    "silver.vulnerabilidades": ["CONSTRAINT cve_preenchido EXPECT (cve IS NOT NULL) ON VIOLATION DROP ROW",
                                "CONSTRAINT cvss_conhecido EXPECT (cvss IS NOT NULL)"],
    "gold.ativo_360": ["CONSTRAINT risco_na_escala EXPECT (risco BETWEEN 0 AND 100) ON VIOLATION FAIL UPDATE"],
    "gold.vulnerabilidades_abertas": ["CONSTRAINT prioridade_valida EXPECT (prioridade IN ('P1','P2','P3','P4')) "
                                      "ON VIOLATION FAIL UPDATE"],
}


def pipeline_definition() -> str:
    """O mesmo SQL do silver/gold, declarado como pipeline (MATERIALIZED VIEW + expectativas)."""
    import re
    parts = []
    for label, sql in SILVER_GOLD_SQL:
        body = re.sub(r"^\s*CREATE\s+OR\s+REPLACE\s+TABLE\s+\S+\s+AS\s*", "", sql, flags=re.I).strip()
        cons = EXPECTATIONS.get(label, [])
        head = f"CREATE MATERIALIZED VIEW {label}" + (" (\n  " + ",\n  ".join(cons) + "\n)" if cons else "")
        parts.append(f"{head}\nAS {body}")
    return "-- Pipeline dos dados de exemplo: bronze das 6 ferramentas → silver reconciliado → gold com risco e prioridade\n\n" \
        + ";\n\n".join(parts) + ";\n"


# ----------------------------------------------------------------------------- SQL silver e gold
SILVER_GOLD_SQL: list[tuple[str, str]] = [
    ("silver.cves", f"""
CREATE OR REPLACE TABLE {C}.silver.cves AS
SELECT get_json_object(cve_list_cve, '$.ID') AS cve, qid, title AS titulo,
       CAST(cvss_v3_base AS DOUBLE) AS cvss,
       CASE WHEN CAST(cvss_v3_base AS DOUBLE) >= 9 THEN 'crítica' WHEN CAST(cvss_v3_base AS DOUBLE) >= 7 THEN 'alta'
            WHEN CAST(cvss_v3_base AS DOUBLE) >= 4 THEN 'média' ELSE 'baixa' END AS severidade,
       coalesce(threat_intelligence_threat_intel = 'Active_Attacks', false) AS explorada
FROM {C}.bronze_qualys.knowledge_base"""),
    ("silver.ativos", f"""
CREATE OR REPLACE TABLE {C}.silver.ativos AS
WITH src AS (
  SELECT upper(split(name, '[.]')[0]) AS hostname, 'cmdb' AS fonte, location AS unidade, u_criticidade AS criticidade,
         os AS sistema, assigned_to AS responsavel_email, nullif(serial_number, '') AS serial, ip_address AS ip,
         CAST(NULL AS TIMESTAMP) AS visto_em
  FROM {C}.bronze_cmdb.cmdb_ci_computer WHERE install_status = '1'
  UNION ALL SELECT upper(split(node_name, '[.]')[0]), 'tanium', NULL, NULL, node_os_name, NULL, node_serialnumber, node_ipaddress,
         CAST(node_eidlastseen AS TIMESTAMP) FROM {C}.bronze_tanium.endpoints
  UNION ALL SELECT upper(split(hostname, '[.]')[0]), 'crowdstrike', NULL, NULL, os_version, NULL, serial_number, local_ip,
         CAST(last_seen AS TIMESTAMP) FROM {C}.bronze_crowdstrike.hosts
  UNION ALL SELECT upper(netbios), 'qualys', NULL, NULL, os, NULL, NULL, ip,
         CAST(last_vuln_scan_datetime AS TIMESTAMP) FROM {C}.bronze_qualys.hosts
  UNION ALL SELECT upper(split(computerdnsname, '[.]')[0]), 'defender', NULL, NULL, osplatform, NULL, NULL, lastipaddress,
         CAST(lastseen AS TIMESTAMP) FROM {C}.bronze_defender.machines
  UNION ALL SELECT upper(split(endpointname, '[.]')[0]), 'trendmicro', NULL, NULL, osname, NULL, NULL, NULL,
         CAST(lastconnecteddatetime AS TIMESTAMP) FROM {C}.bronze_trendmicro.endpoints
)
SELECT hostname,
       coalesce(max(unidade), 'Não identificada') AS unidade,
       coalesce(max(criticidade), 'não classificada') AS criticidade,
       coalesce(max(CASE WHEN fonte = 'cmdb' THEN sistema END), max(sistema)) AS sistema,
       CASE WHEN hostname LIKE 'SRV-%' THEN 'servidor' ELSE 'estação' END AS tipo,
       max(responsavel_email) AS responsavel_email,
       max(serial) AS serial,
       max(CASE WHEN fonte = 'cmdb' THEN ip END) AS ip_cmdb,
       max(CASE WHEN fonte <> 'cmdb' THEN ip END) AS ip_ferramentas,
       max(CASE WHEN fonte = 'cmdb' THEN 1 ELSE 0 END) = 1 AS no_cmdb,
       max(CASE WHEN fonte = 'tanium' THEN 1 ELSE 0 END) = 1 AS tem_tanium,
       max(CASE WHEN fonte = 'crowdstrike' THEN 1 ELSE 0 END) = 1 AS tem_crowdstrike,
       max(CASE WHEN fonte = 'qualys' THEN 1 ELSE 0 END) = 1 AS tem_qualys,
       max(CASE WHEN fonte = 'defender' THEN 1 ELSE 0 END) = 1 AS tem_defender,
       max(CASE WHEN fonte = 'trendmicro' THEN 1 ELSE 0 END) = 1 AS tem_trendmicro,
       count(DISTINCT CASE WHEN fonte <> 'cmdb' THEN fonte END) AS ferramentas,
       max(visto_em) AS ultimo_contato,
       datediff(current_date(), max(visto_em)) AS dias_sem_contato,
       datediff(current_date(), min(visto_em)) AS dias_agente_mais_antigo,
       count(CASE WHEN fonte = 'cmdb' THEN 1 END) AS registros_cmdb
FROM src GROUP BY hostname"""),
    ("silver.vulnerabilidades", f"""
CREATE OR REPLACE TABLE {C}.silver.vulnerabilidades AS
WITH qd AS (
  SELECT upper(netbios) AS hostname, d.QID AS qid, d.STATUS AS status, d.FIRST_FOUND_DATETIME AS primeira
  FROM {C}.bronze_qualys.detections
  LATERAL VIEW explode(from_json(get_json_object(detection_list, '$.DETECTION'),
               'array<struct<QID:string,STATUS:string,FIRST_FOUND_DATETIME:string>>')) t AS d
),
u AS (
  SELECT qd.hostname, c.cve, 'qualys' AS fonte, CASE WHEN qd.status = 'Fixed' THEN 'corrigida' ELSE 'aberta' END AS status,
         CAST(qd.primeira AS TIMESTAMP) AS primeira_deteccao
  FROM qd JOIN {C}.silver.cves c ON c.qid = qd.qid
  UNION ALL
  SELECT upper(split(host_info_hostname, '[.]')[0]), cve_id, 'crowdstrike', 'aberta', CAST(created_timestamp AS TIMESTAMP)
  FROM {C}.bronze_crowdstrike.vulnerabilities
  UNION ALL
  SELECT upper(split(m.computerdnsname, '[.]')[0]), v.cveid, 'defender', 'aberta', CAST(NULL AS TIMESTAMP)
  FROM {C}.bronze_defender.machine_vulnerabilities v JOIN {C}.bronze_defender.machines m ON m.id = v.machineid
)
SELECT u.hostname, u.cve, max(c.titulo) AS titulo, max(c.cvss) AS cvss, max(c.severidade) AS severidade,
       max(c.explorada) AS explorada, concat_ws(', ', sort_array(collect_set(u.fonte))) AS fontes,
       CASE WHEN array_contains(collect_set(u.status), 'aberta') THEN 'aberta' ELSE 'corrigida' END AS status,
       min(u.primeira_deteccao) AS primeira_deteccao
FROM u LEFT JOIN {C}.silver.cves c ON c.cve = u.cve
GROUP BY u.hostname, u.cve"""),
    ("gold.ativo_360", f"""
CREATE OR REPLACE TABLE {C}.gold.ativo_360 AS
WITH v AS (
  SELECT hostname, count_if(status = 'aberta') AS abertas,
         count_if(status = 'aberta' AND severidade = 'crítica') AS criticas,
         count_if(status = 'aberta' AND severidade = 'alta') AS altas,
         count_if(status = 'aberta' AND explorada) AS exploradas,
         sum(CASE WHEN status = 'aberta' THEN cvss ELSE 0 END) AS soma_cvss
  FROM {C}.silver.vulnerabilidades GROUP BY hostname
)
SELECT a.hostname, a.unidade, a.tipo, a.criticidade, a.sistema, a.responsavel_email, a.serial, a.ip_cmdb, a.ip_ferramentas,
       a.no_cmdb, a.tem_tanium, a.tem_crowdstrike, a.tem_qualys, a.tem_defender, a.tem_trendmicro,
       (a.tem_crowdstrike OR a.tem_defender OR a.tem_trendmicro) AS tem_edr,
       a.ferramentas, a.ultimo_contato, a.dias_sem_contato, a.dias_agente_mais_antigo,
       coalesce(v.abertas, 0) AS vulns_abertas, coalesce(v.criticas, 0) AS vulns_criticas,
       coalesce(v.altas, 0) AS vulns_altas, coalesce(v.exploradas, 0) AS vulns_exploradas,
       round(100 * (1 - exp(-0.025 * coalesce(v.soma_cvss, 0)
             * CASE a.criticidade WHEN 'alta' THEN 1.5 WHEN 'média' THEN 1.0 ELSE 0.7 END
             * CASE WHEN coalesce(v.exploradas, 0) > 0 THEN 1.5 ELSE 1.0 END)), 1) AS risco
FROM {C}.silver.ativos a LEFT JOIN v ON v.hostname = a.hostname"""),
    ("gold.vulnerabilidades_abertas", f"""
CREATE OR REPLACE TABLE {C}.gold.vulnerabilidades_abertas AS
SELECT v.hostname, a.unidade, a.tipo, a.criticidade AS criticidade_ativo, v.cve, v.titulo, v.cvss, v.severidade, v.explorada,
       v.fontes, v.primeira_deteccao, datediff(current_date(), v.primeira_deteccao) AS dias_aberta,
       CASE WHEN v.explorada AND a.criticidade = 'alta' THEN 'P1'
            WHEN v.severidade = 'crítica' OR v.explorada THEN 'P2'
            WHEN v.severidade = 'alta' THEN 'P3' ELSE 'P4' END AS prioridade
FROM {C}.silver.vulnerabilidades v JOIN {C}.silver.ativos a ON a.hostname = v.hostname
WHERE v.status = 'aberta'"""),
    ("gold.cobertura_unidade", f"""
CREATE OR REPLACE TABLE {C}.gold.cobertura_unidade AS
SELECT unidade, count(*) AS ativos,
       round(avg(CASE WHEN tem_tanium THEN 100 ELSE 0 END), 1) AS tanium_pct,
       round(avg(CASE WHEN tem_crowdstrike THEN 100 ELSE 0 END), 1) AS crowdstrike_pct,
       round(avg(CASE WHEN tem_qualys THEN 100 ELSE 0 END), 1) AS qualys_pct,
       round(avg(CASE WHEN tem_defender THEN 100 ELSE 0 END), 1) AS defender_pct,
       round(avg(CASE WHEN tem_edr THEN 100 ELSE 0 END), 1) AS edr_pct
FROM {C}.gold.ativo_360 WHERE no_cmdb GROUP BY unidade"""),
    ("gold.qualidade_inventario", f"""
CREATE OR REPLACE TABLE {C}.gold.qualidade_inventario AS
SELECT 'Fora do CMDB (shadow IT)' AS problema, hostname, unidade, concat('visto por ', ferramentas, ' ferramenta(s)') AS detalhe
  FROM {C}.gold.ativo_360 WHERE NOT no_cmdb
UNION ALL SELECT 'Sem nenhum agente', hostname, unidade, 'só existe no CMDB' FROM {C}.gold.ativo_360 WHERE no_cmdb AND ferramentas = 0
UNION ALL SELECT 'Agente sem contato há mais de 15 dias', hostname, unidade, concat('agente mais antigo: ', dias_agente_mais_antigo, ' dias')
  FROM {C}.gold.ativo_360 WHERE dias_agente_mais_antigo > 15
UNION ALL SELECT 'IP divergente CMDB × ferramentas', hostname, unidade, concat(ip_cmdb, ' ≠ ', ip_ferramentas)
  FROM {C}.gold.ativo_360 WHERE no_cmdb AND ip_ferramentas IS NOT NULL AND ip_cmdb <> ip_ferramentas
UNION ALL SELECT 'Sem número de série', hostname, unidade, sistema FROM {C}.gold.ativo_360 WHERE no_cmdb AND serial IS NULL
UNION ALL SELECT 'Duplicado no CMDB', hostname, unidade, concat(registros_cmdb, ' registros') FROM {C}.silver.ativos WHERE registros_cmdb > 1"""),
]

G = f"{C}.gold"
METRICS = [
    ("exemplo_ativos_total", "Ativos no inventário", f"SELECT count(*) AS value FROM {G}.ativo_360", "number", "Ativos únicos após reconciliar CMDB e ferramentas"),
    ("exemplo_cobertura_edr", "Cobertura de EDR", f"SELECT avg(CASE WHEN tem_edr THEN 1 ELSE 0 END) AS value FROM {G}.ativo_360 WHERE no_cmdb", "percent", "Ativos do CMDB com CrowdStrike, Defender ou Trend Micro"),
    ("exemplo_criticas_abertas", "Vulnerabilidades críticas abertas", f"SELECT count(*) AS value FROM {G}.vulnerabilidades_abertas WHERE severidade = 'crítica'", "number", "Pares ativo × CVE com CVSS ≥ 9 ainda abertos"),
    ("exemplo_exploradas", "Exploradas ativamente (abertas)", f"SELECT count(*) AS value FROM {G}.vulnerabilidades_abertas WHERE explorada", "number", "CVEs com exploração conhecida ainda abertos"),
    ("exemplo_risco_medio", "Risco médio", f"SELECT round(avg(risco), 1) AS value FROM {G}.ativo_360", "number", "R = 100·(1 − e^(−λ·ΣCVSS·criticidade·exploração))"),
    ("exemplo_shadow_it", "Ativos fora do CMDB", f"SELECT count(*) AS value FROM {G}.ativo_360 WHERE NOT no_cmdb", "number", "Vistos por alguma ferramenta e ausentes do CMDB"),
]


def _dash_exec(m: dict[str, int]) -> list[dict]:
    return [
        {"id": "k1", "type": "kpi", "title": "Ativos no inventário", "metric_id": m["exemplo_ativos_total"], "x": 0, "y": 0, "w": 3, "h": 2},
        {"id": "k2", "type": "kpi", "title": "Cobertura de EDR", "metric_id": m["exemplo_cobertura_edr"], "x": 3, "y": 0, "w": 3, "h": 2},
        {"id": "k3", "type": "kpi", "title": "Críticas abertas", "metric_id": m["exemplo_criticas_abertas"], "x": 6, "y": 0, "w": 3, "h": 2},
        {"id": "k4", "type": "gauge", "title": "Risco médio (0–100)", "metric_id": m["exemplo_risco_medio"], "x": 9, "y": 0, "w": 3, "h": 2, "options": {"min": 0, "max": 100}},
        {"id": "c1", "type": "bar", "title": "Vulnerabilidades abertas por prioridade e unidade",
         "sql": f"SELECT unidade, count_if(prioridade='P1') AS P1, count_if(prioridade='P2') AS P2, count_if(prioridade='P3') AS P3, count_if(prioridade='P4') AS P4 FROM {G}.vulnerabilidades_abertas GROUP BY unidade ORDER BY unidade",
         "x": 0, "y": 2, "w": 7, "h": 4},
        {"id": "c2", "type": "pie", "title": "Abertas por severidade",
         "sql": f"SELECT severidade, count(*) FROM {G}.vulnerabilidades_abertas GROUP BY severidade ORDER BY 2 DESC", "x": 7, "y": 2, "w": 5, "h": 4},
        {"id": "c3", "type": "area", "title": "Novas detecções por semana",
         "sql": f"SELECT date_format(date_trunc('week', primeira_deteccao), 'dd/MM') AS semana, count(*) AS deteccoes FROM {C}.silver.vulnerabilidades WHERE primeira_deteccao IS NOT NULL GROUP BY date_trunc('week', primeira_deteccao), date_format(date_trunc('week', primeira_deteccao), 'dd/MM') ORDER BY date_trunc('week', primeira_deteccao)",
         "x": 0, "y": 6, "w": 7, "h": 4},
        {"id": "c4", "type": "heatmap", "title": "Risco médio: unidade × criticidade do ativo",
         "sql": f"SELECT unidade, criticidade, round(avg(risco), 1) FROM {G}.ativo_360 WHERE no_cmdb GROUP BY unidade, criticidade", "x": 7, "y": 6, "w": 5, "h": 4},
        {"id": "t1", "type": "table", "title": "Fila de correção (filtro: prioridade)",
         "sql": f"SELECT prioridade, hostname, unidade, cve, titulo, cvss, dias_aberta FROM {G}.vulnerabilidades_abertas WHERE prioridade = {{{{prioridade}}}} ORDER BY cvss DESC, dias_aberta DESC LIMIT 50",
         "x": 0, "y": 10, "w": 12, "h": 4},
    ]


def _dash_inv(m: dict[str, int]) -> list[dict]:
    return [
        {"id": "k1", "type": "kpi", "title": "Fora do CMDB (shadow IT)", "metric_id": m["exemplo_shadow_it"], "x": 0, "y": 0, "w": 3, "h": 2},
        {"id": "k2", "type": "kpi", "title": "Sem nenhum agente", "sql": f"SELECT count(*) AS value FROM {G}.qualidade_inventario WHERE problema = 'Sem nenhum agente'", "x": 3, "y": 0, "w": 3, "h": 2},
        {"id": "k3", "type": "kpi", "title": "Agente sem contato > 15 dias", "sql": f"SELECT count(DISTINCT hostname) AS value FROM {G}.qualidade_inventario WHERE problema LIKE 'Agente sem contato%'", "x": 6, "y": 0, "w": 3, "h": 2},
        {"id": "k4", "type": "kpi", "title": "Exploradas abertas", "metric_id": m["exemplo_exploradas"], "x": 9, "y": 0, "w": 3, "h": 2},
        {"id": "c1", "type": "bar", "title": "Cobertura por ferramenta e unidade (%)",
         "sql": f"SELECT unidade, tanium_pct AS Tanium, crowdstrike_pct AS CrowdStrike, qualys_pct AS Qualys, defender_pct AS Defender FROM {G}.cobertura_unidade ORDER BY unidade",
         "x": 0, "y": 2, "w": 8, "h": 4},
        {"id": "c2", "type": "hbar", "title": "Problemas de inventário",
         "sql": f"SELECT problema, count(*) FROM {G}.qualidade_inventario GROUP BY problema ORDER BY 2 DESC", "x": 8, "y": 2, "w": 4, "h": 4},
        {"id": "t1", "type": "table", "title": "Detalhe dos problemas de inventário",
         "sql": f"SELECT problema, hostname, unidade, detalhe FROM {G}.qualidade_inventario ORDER BY problema, hostname LIMIT 200",
         "x": 0, "y": 6, "w": 12, "h": 4},
    ]


# ----------------------------------------------------------------------------- gerar
def generate(db: Session, admin: Principal, machines: int = 1000) -> dict[str, Any]:
    prog = _Progress(db)
    created: dict[str, Any] = {"connectors": [], "credentials": [], "groups": [], "users": [], "metrics": [],
                               "dashboards": [], "alerts": [], "saved_queries": [], "bi_datasets": [], "vault": None}
    _save_state(db, status="running", started_at=datetime.now(timezone.utc).isoformat(), machines=machines,
                progress=0, error=None, created=created, log=[])
    try:
        if cat_mod.get_catalog(db, CATALOG) is not None:
            raise ValueError("já existe um catálogo 'exemplo'; remova os dados de exemplo antes de gerar de novo")
        prog(2, f"Montando a empresa fictícia com {machines} máquinas e CVEs fictícios (CVE-2099-xxxx)")
        uni = Universe(machines=machines)
        set_universe(uni)

        # 1. cofre e credenciais
        vault = db.execute(select(Vault).where(Vault.provider == "local")).scalar()
        if vault is None:
            vault = Vault(name="cofre-exemplo", provider="local", config={})
            db.add(vault)
            db.flush()
            created["vault"] = vault.id
        prog(5, f"Credenciais de exemplo gravadas no cofre '{vault.name}'")
        creds: dict[str, int] = {}
        for tpl, name, host, schema, kind, value, extra in DEMO_SOURCES:
            cname = f"{name}-cred"
            cred = db.execute(select(Credential).where(Credential.name == cname)).scalar()
            if cred is None:
                cred = Credential(name=cname, vault_id=vault.id, secret_name=f"lake-{cname}", kind=kind,
                                  description="Credencial de exemplo (dados simulados)", created_by=admin.username)
                db.add(cred)
                db.flush()
                db.refresh(cred)
                created["credentials"].append(cred.id)
            write_credential(db, cred, value)
            creds[name] = cred.id
        db.commit()

        # 2. catálogo e conectores
        g_admin = db.execute(select(Group).where(Group.name == "admins")).scalar()
        cat_mod.create_catalog(db, CATALOG, comment="Dados de exemplo (empresa fictícia, gerados em Configurações)",
                               owner_group_id=g_admin.id if g_admin else None, created_by=admin.username)
        for sch in ("silver", "gold"):
            cat_mod.create_schema(db, CATALOG, sch, created_by=admin.username)
        db.commit()
        conns = []
        for tpl, name, host, schema, kind, value, extra in DEMO_SOURCES:
            c = db.execute(select(Connector).where(Connector.name == name)).scalar()
            if c is None:
                c = Connector(name=name, kind="http", template=tpl, description=f"Exemplo · {HTTP_TEMPLATES[tpl]['label']} (simulado)",
                              config=_demo_config(tpl, host, extra), credential_id=creds[name], target_catalog=CATALOG,
                              target_schema=schema, write_mode="overwrite", schedule_cron=None, enabled=True,
                              created_by=admin.username)
                db.add(c)
                db.flush()
                created["connectors"].append(c.id)
            conns.append(c)
        db.commit()
        _save_state(db, created=created)
        prog(10, f"{len(conns)} conectores criados a partir dos modelos reais")

        # 3. executa os conectores pelo motor real
        for i, c in enumerate(conns):
            prog(10 + int(50 * i / len(conns)), f"Executando {c.name} …")
            run = runner.queue_run(db, c, trigger="manual", requested_by=admin.username)
            run = runner.run_connector(db, run.id)
            if run.status != "success":
                raise RuntimeError(f"{c.name} falhou: {run.error}")
            prog(10 + int(50 * (i + 1) / len(conns)), f"{c.name}: {run.rows} registros em {run.pages} páginas")

        # 4. silver e gold por um pipeline declarativo (roda de novo sempre que os conectores terminam)
        from . import pipelines as pl_mod
        prog(62, "Criando o pipeline silver/gold com regras de qualidade")
        pl = Pipeline(name=PIPELINE_NAME, catalog=CATALOG, target_schema="silver", quarantine=True,
                      description="Exemplo · reconcilia ativos e vulnerabilidades e calcula risco e prioridade",
                      definition=pipeline_definition(), trigger_connector_ids=[c.id for c in conns],
                      owner_id=admin.user_id)
        db.add(pl)
        db.commit()
        created.setdefault("pipelines", []).append(pl.id)
        _save_state(db, created=created)
        prun = pl_mod.run_pipeline(db, pl_mod.queue(db, pl, trigger="manual", requested_by=admin.username).id)
        if prun.status != "success":
            raise RuntimeError(f"pipeline {PIPELINE_NAME} terminou com {prun.status}: {prun.error}\n{prun.log}")
        prog(84, f"Pipeline concluído: {len(prun.stats.get('datasets', {}))} datasets")
        n_assets = run_sql(db, admin, f"SELECT count(*) FROM {G}.ativo_360", source="demo").rows[0][0]
        n_vulns = run_sql(db, admin, f"SELECT count(*) FROM {G}.vulnerabilidades_abertas", source="demo").rows[0][0]
        prog(86, f"Gold pronto: {n_assets} ativos reconciliados, {n_vulns} vulnerabilidades abertas")

        # 5. acessos
        groups = {}
        for gname, desc in [("exemplo_soc_sp", "Exemplo · SOC de São Paulo (vê só a unidade SP)"),
                            ("exemplo_gestores", "Exemplo · Gestores (veem todas as unidades nos painéis)"),
                            ("exemplo_engenharia", "Exemplo · Engenharia de dados")]:
            g = db.execute(select(Group).where(Group.name == gname)).scalar()
            if g is None:
                g = Group(name=gname, description=desc)
                db.add(g)
                db.flush()
                created["groups"].append(g.id)
            groups[gname] = g
        for uname, full, profile, gnames, attrs in [
                ("exemplo.ana", "Ana (exemplo) · analista SOC SP", "analyst", ["exemplo_soc_sp"], {"unidade": "SP"}),
                ("exemplo.gestor", "Gestor (exemplo) · leitor de painéis", "report_viewer", ["exemplo_gestores"], {}),
                ("exemplo.carlos", "Carlos (exemplo) · engenheiro de dados", "data_engineer", ["exemplo_engenharia"], {})]:
            u = db.execute(select(User).where(User.username == uname)).scalar()
            if u is None:
                u = User(username=uname, full_name=full, profile=profile, email=f"{uname}@exemplo.com.br",
                         password_hash=hash_password(DEMO_PASSWORD), attributes=attrs)
                u.groups = [groups[g] for g in gnames]
                db.add(u)
                db.flush()
                created["users"].append(u.id)
        db.commit()
        for q in ["GRANT USE_CATALOG, USE_SCHEMA ON CATALOG exemplo TO exemplo_soc_sp",
                  "GRANT SELECT ON SCHEMA exemplo.gold TO exemplo_soc_sp",
                  "GRANT SELECT ON SCHEMA exemplo.silver TO exemplo_soc_sp",
                  "GRANT USE_CATALOG, USE_SCHEMA ON CATALOG exemplo TO exemplo_gestores",
                  "GRANT SELECT ON SCHEMA exemplo.gold TO exemplo_gestores",
                  "GRANT ALL_PRIVILEGES ON CATALOG exemplo TO exemplo_engenharia"]:
            run_sql(db, admin, q, source="demo")
        exempt = [groups["exemplo_gestores"].id, groups["exemplo_engenharia"].id] + ([g_admin.id] if g_admin else [])
        for tname in ("ativo_360", "vulnerabilidades_abertas"):
            t = cat_mod.get_table(db, CATALOG, "gold", tname)
            db.add(RowFilter(table_id=t.id, name="Somente a unidade do usuário", expression="unidade = {attr:unidade}",
                             exempt_group_ids=exempt))
        t360 = cat_mod.get_table(db, CATALOG, "gold", "ativo_360")
        t360.column_tags = {"responsavel_email": ["pii"]}
        t360.comment = "Visão consolidada de cada ativo: CMDB + Tanium + EDR + Qualys + vulnerabilidades e risco"
        db.commit()
        prog(90, "Grupos, usuários, permissões, filtro de linha e máscara de e-mail configurados")

        # 6. métricas, painéis, alerta, consultas salvas
        mids = {}
        for name, label, sql, fmt, desc in METRICS:
            m = db.execute(select(Metric).where(Metric.name == name)).scalar()
            if m is None:
                m = Metric(name=name, label=label, sql=sql, format=fmt, description=desc, owner=admin.username)
                db.add(m)
                db.flush()
                created["metrics"].append(m.id)
            mids[name] = m.id
        share = [groups["exemplo_soc_sp"].id, groups["exemplo_gestores"].id]
        for name, desc, widgets, filters in [
                ("Exemplo · Visão executiva de vulnerabilidades", "Risco, prioridades e tendência (dados simulados)", _dash_exec(mids),
                 [{"name": "prioridade", "label": "Prioridade (P1–P4)", "default": "P1"}]),
                ("Exemplo · Cobertura e qualidade do inventário", "Agentes por unidade e problemas do CMDB (dados simulados)", _dash_inv(mids), [])]:
            d = Dashboard(name=name, description=desc, owner_id=admin.user_id, widgets=widgets, filters=filters, shared_group_ids=share)
            db.add(d)
            db.flush()
            created["dashboards"].append(d.id)
        a = Alert(name="Exemplo · Vulnerabilidade explorada aberta em ativo crítico (P1)",
                  sql=f"SELECT count(*) AS value FROM {G}.vulnerabilidades_abertas WHERE prioridade = 'P1'",
                  operator=">", threshold=0, channel="teams", schedule_cron="*/30 * * * *", owner=admin.username, enabled=False)
        db.add(a)
        db.flush()
        created["alerts"].append(a.id)
        for name, sql in [
                ("Fila P1 por unidade", f"SELECT unidade, count(*) AS p1 FROM {G}.vulnerabilidades_abertas WHERE prioridade = 'P1' GROUP BY unidade ORDER BY p1 DESC"),
                ("Top 20 ativos por risco", f"SELECT hostname, unidade, criticidade, vulns_abertas, vulns_exploradas, risco FROM {G}.ativo_360 ORDER BY risco DESC LIMIT 20"),
                ("CVEs mais espalhados", f"SELECT cve, titulo, severidade, count(*) AS ativos FROM {G}.vulnerabilidades_abertas GROUP BY cve, titulo, severidade ORDER BY ativos DESC LIMIT 20"),
                ("Reconciliação: ativos por nº de ferramentas", f"SELECT ferramentas, count(*) AS ativos FROM {G}.ativo_360 GROUP BY ferramentas ORDER BY ferramentas")]:
            q = SavedQuery(owner_id=admin.user_id, name=name, folder="Exemplo", sql=sql, shared_group_ids=share)
            db.add(q)
            db.flush()
            created["saved_queries"].append(q.id)
        for name, label, sql in [
                ("exemplo_ativos", "Exemplo · Ativos (360°)", f"SELECT * FROM {G}.ativo_360"),
                ("exemplo_vulnerabilidades", "Exemplo · Vulnerabilidades abertas", f"SELECT * FROM {G}.vulnerabilidades_abertas"),
                ("exemplo_cobertura", "Exemplo · Cobertura por unidade", f"SELECT * FROM {G}.cobertura_unidade")]:
            if db.execute(select(BiDataset).where(BiDataset.name == name)).scalar() is None:
                b = BiDataset(name=name, label=label, sql=sql, owner_id=admin.user_id, shared_group_ids=share,
                              description="Dados simulados para testar a conexão do Power BI")
                db.add(b)
                db.flush()
                created["bi_datasets"].append(b.id)
        db.commit()
        _save_state(db, created=created)
        prog(100, "Pronto! Veja Painéis, Catálogo (exemplo) e Editor SQL")
        audit.record(db, category="config", action="demo_generated", username=admin.username, ip=admin.ip,
                     detail={"machines": machines, "assets": n_assets, "open_vulns": n_vulns})
        return _save_state(db, status="done", finished_at=datetime.now(timezone.utc).isoformat(),
                           summary={"assets": n_assets, "open_vulns": n_vulns, "connectors": len(conns),
                                    "users": ["exemplo.ana", "exemplo.gestor", "exemplo.carlos"], "password": DEMO_PASSWORD})
    except Exception as e:
        db.rollback()
        prog.lines.append(traceback.format_exc(limit=4))
        return _save_state(db, status="failed", error=str(e)[:2000], log=prog.lines[-200:], created=created)
    finally:
        set_universe(None)


# ----------------------------------------------------------------------------- remover
def remove(db: Session, admin: Principal) -> dict[str, Any]:
    st = get_state(db)
    created = st.get("created") or {}
    _save_state(db, status="removing", progress=0, step="Removendo dados de exemplo")
    for model, key in [(Pipeline, "pipelines"), (BiDataset, "bi_datasets"), (Dashboard, "dashboards"), (Metric, "metrics"), (Alert, "alerts"), (SavedQuery, "saved_queries"),
                       (Connector, "connectors"), (User, "users"), (Group, "groups")]:
        for oid in created.get(key, []):
            obj = db.get(model, oid)
            if obj is not None:
                db.delete(obj)
    db.flush()
    for oid in created.get("credentials", []):
        cred = db.get(Credential, oid)
        if cred is not None:
            if cred.vault.provider == "local":
                from .models import LocalSecret
                for s in db.execute(select(LocalSecret).where(LocalSecret.vault_id == cred.vault_id,
                                                              LocalSecret.name == cred.secret_name)).scalars():
                    db.delete(s)
            db.delete(cred)
    db.flush()
    note = None
    cat = cat_mod.get_catalog(db, CATALOG)
    if cat is not None:
        st_obj = storage_for_catalog(db, cat)
        ids = [t.id for s in cat.schemas for t in s.tables]
        if ids:
            for g in db.execute(select(Grant).where(Grant.securable_type == "table", Grant.securable_id.in_(ids))).scalars():
                db.delete(g)
        for g in db.execute(select(Grant).where(((Grant.securable_type == "catalog") & (Grant.securable_id == cat.id)) |
                                                ((Grant.securable_type == "schema") & Grant.securable_id.in_([s.id for s in cat.schemas] or [0])))).scalars():
            db.delete(g)
        db.delete(cat)
        if st_obj.kind == "local":
            path = Path(base_path(st_obj)) / CATALOG
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
                if path.exists():
                    note = f"alguns arquivos em {path} ficaram (permissão); uma nova geração os sobrescreve"
            else:
                note = f"apague a pasta {path} no storage, se ela existir fora deste contêiner"
        else:
            note = f"as pastas em {base_path(st_obj)}/{CATALOG}/ no ADLS podem ser apagadas pelo portal; uma nova geração as sobrescreve"
    if created.get("vault"):
        v = db.get(Vault, created["vault"])
        if v is not None and not db.execute(select(Credential).where(Credential.vault_id == v.id)).first():
            db.delete(v)
    db.commit()
    audit.record(db, category="config", action="demo_removed", username=admin.username, ip=admin.ip, detail={"note": note})
    s = db.get(Setting, STATE_KEY)
    s.value = {"status": "idle", "note": note}
    db.commit()
    return s.value
