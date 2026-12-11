"""Modelos prontos de conectores.

Cada endpoint já vem com o modo de gravação recomendado:
- inventários (hosts, máquinas, CIs do CMDB): "merge" pela chave da ferramenta — atualiza o que já existe;
- listas que mudam por inteiro (vulnerabilidades por máquina do Defender, BigFix): "snapshot" — uma foto por dia;
- catálogos de referência (knowledge base, software): "overwrite". Na tela, escolher um modelo preenche o formulário;
tudo continua editável (URL do tenant, endpoints, filtros, paginação).

Os endpoints seguem a documentação pública de cada fornecedor; confira a versão da API
do seu tenant antes de ativar em produção.
"""
from __future__ import annotations

from typing import Any

HTTP_TEMPLATES: dict[str, dict[str, Any]] = {
    "generic_rest": {
        "label": "API REST genérica",
        "credential_kind": "api_key",
        "target_schema": "bronze_api",
        "config": {
            "base_url": "https://api.exemplo.com",
            "auth": {"type": "api_key", "header_name": "Authorization", "prefix": "Bearer "},
            "rate_limit_per_min": 60,
            "endpoints": [{
                "name": "itens", "path": "/v1/items", "method": "GET", "records_path": "data",
                "target_table": "itens",
                "pagination": {"type": "page", "page_param": "page", "size_param": "per_page", "size": 100, "start": 1},
            }],
        },
    },
    "tanium": {
        "label": "Tanium (API Gateway GraphQL)",
        "credential_kind": "api_key",
        "target_schema": "bronze_tanium",
        "config": {
            "base_url": "https://SEU-TENANT-api.cloud.tanium.com",
            "auth": {"type": "api_key", "header_name": "session", "prefix": ""},
            "rate_limit_per_min": 120,
            "endpoints": [{
                "name": "endpoints", "write_mode": "merge", "merge_keys": ["node_id"], "target_table": "endpoints", "method": "POST",
                "path": "/plugin/products/gateway/graphql",
                "body": {
                    "query": ("query endpoints($first: Int, $after: Cursor) { endpoints(first: $first, after: $after) "
                              "{ edges { node { id name computerID ipAddress macAddresses serialNumber manufacturer model "
                              "domainName lastLocalUser eidFirstSeen eidLastSeen os { name platform generation } "
                              "installedApplications { name version } } } pageInfo { hasNextPage endCursor } } }"),
                    "variables": {"first": 500},
                },
                "records_path": "data.endpoints.edges",
                "pagination": {"type": "cursor", "in_body": True, "cursor_param": "variables.after",
                               "cursor_path": "data.endpoints.pageInfo.endCursor"},
            }],
        },
    },
    "qualys_vmdr": {
        "label": "Qualys VMDR (hosts e detecções)",
        "credential_kind": "basic",
        "target_schema": "bronze_qualys",
        "config": {
            "base_url": "https://qualysapi.qualys.com",
            "headers": {"X-Requested-With": "lakehouse"},
            "auth": {"type": "basic"},
            "rate_limit_per_min": 30,
            "endpoints": [
                {"name": "hosts", "write_mode": "merge", "merge_keys": ["id"], "target_table": "hosts", "path": "/api/2.0/fo/asset/host/", "format": "xml",
                 "params": {"action": "list", "details": "All", "truncation_limit": 1000, "show_tags": 1},
                 "records_path": "HOST_LIST_OUTPUT.RESPONSE.HOST_LIST.HOST",
                 "pagination": {"type": "next_url", "next_url_path": "HOST_LIST_OUTPUT.RESPONSE.WARNING.URL"}},
                {"name": "detections", "write_mode": "merge", "merge_keys": ["id"], "target_table": "detections", "path": "/api/2.0/fo/asset/host/vm/detection/",
                 "format": "xml", "flatten_level": 0,
                 "params": {"action": "list", "show_results": 0, "truncation_limit": 500, "status": "New,Active,Re-Opened,Fixed"},
                 "records_path": "HOST_LIST_VM_DETECTION_OUTPUT.RESPONSE.HOST_LIST.HOST",
                 "incremental": {"field": "LAST_VM_SCANNED_DATE", "param": "vm_scan_since"},
                 "pagination": {"type": "next_url", "next_url_path": "HOST_LIST_VM_DETECTION_OUTPUT.RESPONSE.WARNING.URL"}},
                {"name": "knowledge_base", "target_table": "knowledge_base", "path": "/api/2.0/fo/knowledge_base/vuln/",
                 "format": "xml", "params": {"action": "list", "details": "Basic"}, "write_mode": "overwrite",
                 "records_path": "KNOWLEDGE_BASE_VULN_LIST_OUTPUT.RESPONSE.VULN_LIST.VULN"},
            ],
        },
    },
    "crowdstrike_falcon": {
        "label": "CrowdStrike Falcon (hosts e Spotlight)",
        "credential_kind": "oauth2_client",
        "target_schema": "bronze_crowdstrike",
        "config": {
            "base_url": "https://api.crowdstrike.com",
            "auth": {"type": "oauth2_client_credentials", "token_url": "https://api.crowdstrike.com/oauth2/token"},
            "rate_limit_per_min": 300,
            "endpoints": [
                {"name": "hosts", "write_mode": "merge", "merge_keys": ["device_id"], "target_table": "hosts", "path": "/devices/queries/devices-scroll/v1",
                 "params": {"limit": 5000, "sort": "modified_timestamp.asc"}, "records_path": "resources",
                 "incremental": {"field": "modified_timestamp", "param": "filter",
                                 "template": "modified_timestamp:>'{watermark}'"},
                 "pagination": {"type": "cursor", "cursor_param": "offset", "cursor_path": "meta.pagination.offset"},
                 "detail": {"path": "/devices/entities/devices/v2", "method": "POST", "body_mode": "json",
                            "id_param": "ids", "batch_size": 100, "records_path": "resources"}},
                {"name": "vulnerabilities", "write_mode": "snapshot", "target_table": "vulnerabilities", "path": "/spotlight/combined/vulnerabilities/v1",
                 "params": {"filter": "status:['open','reopen']", "limit": 400, "facet": "cve"}, "records_path": "resources",
                 "pagination": {"type": "cursor", "cursor_param": "after", "cursor_path": "meta.pagination.after"}},
            ],
        },
    },
    "microsoft_defender": {
        "label": "Microsoft Defender for Endpoint",
        "credential_kind": "azure_ad",
        "target_schema": "bronze_defender",
        "config": {
            "base_url": "https://api.securitycenter.microsoft.com",
            "auth": {"type": "azure_ad", "scope": "https://api.securitycenter.microsoft.com/.default"},
            "rate_limit_per_min": 100,
            "endpoints": [
                {"name": "machines", "write_mode": "merge", "merge_keys": ["id"], "target_table": "machines", "path": "/api/machines", "records_path": "value",
                 "pagination": {"type": "next_url", "next_url_path": "@odata.nextLink"}},
                {"name": "machine_vulnerabilities", "write_mode": "snapshot", "target_table": "machine_vulnerabilities",
                 "path": "/api/vulnerabilities/machinesVulnerabilities", "params": {"pageSize": 10000},
                 "records_path": "value", "pagination": {"type": "next_url", "next_url_path": "@odata.nextLink"}},
                {"name": "software", "target_table": "software", "path": "/api/Software", "records_path": "value",
                 "write_mode": "overwrite", "pagination": {"type": "next_url", "next_url_path": "@odata.nextLink"}},
            ],
        },
    },
    "trendmicro_visionone": {
        "label": "Trend Micro Vision One",
        "credential_kind": "bearer",
        "target_schema": "bronze_trendmicro",
        "config": {
            "base_url": "https://api.xdr.trendmicro.com",
            "auth": {"type": "bearer"},
            "rate_limit_per_min": 60,
            "endpoints": [
                {"name": "endpoints", "write_mode": "merge", "merge_keys": ["agentguid"], "target_table": "endpoints", "path": "/v3.0/endpointSecurity/endpoints",
                 "params": {"top": 1000}, "records_path": "items",
                 "pagination": {"type": "next_url", "next_url_path": "nextLink"}},
            ],
        },
    },
    "servicenow_cmdb": {
        "label": "ServiceNow CMDB",
        "credential_kind": "basic",
        "target_schema": "bronze_cmdb",
        "config": {
            "base_url": "https://SUA-INSTANCIA.service-now.com",
            "auth": {"type": "basic"},
            "rate_limit_per_min": 120,
            "endpoints": [
                {"name": "computers", "write_mode": "merge", "merge_keys": ["sys_id"], "target_table": "cmdb_ci_computer", "path": "/api/now/table/cmdb_ci_computer",
                 "params": {"sysparm_display_value": "false", "sysparm_exclude_reference_link": "true"},
                 "records_path": "result",
                 "incremental": {"field": "sys_updated_on", "param": "sysparm_query",
                                 "template": "sys_updated_on>{watermark}^ORDERBYsys_updated_on"},
                 "pagination": {"type": "offset", "offset_param": "sysparm_offset", "limit_param": "sysparm_limit", "limit": 1000}},
                {"name": "servers", "write_mode": "merge", "merge_keys": ["sys_id"], "target_table": "cmdb_ci_server", "path": "/api/now/table/cmdb_ci_server",
                 "params": {"sysparm_display_value": "false", "sysparm_exclude_reference_link": "true"},
                 "records_path": "result",
                 "pagination": {"type": "offset", "offset_param": "sysparm_offset", "limit_param": "sysparm_limit", "limit": 1000}},
            ],
        },
    },
    "redhat_insights": {
        "label": "Red Hat Insights (inventário)",
        "credential_kind": "oauth2_client",
        "target_schema": "bronze_insights",
        "config": {
            "base_url": "https://console.redhat.com",
            "auth": {"type": "oauth2_client_credentials", "scope": "api.console",
                     "token_url": "https://sso.redhat.com/auth/realms/redhat-external/protocol/openid-connect/token"},
            "endpoints": [
                {"name": "hosts", "write_mode": "merge", "merge_keys": ["id"], "target_table": "hosts", "path": "/api/inventory/v1/hosts", "records_path": "results",
                 "pagination": {"type": "page", "page_param": "page", "size_param": "per_page", "size": 100, "start": 1,
                                "total_path": "total"}},
            ],
        },
    },
    "bigfix": {
        "label": "HCL BigFix (relevance)",
        "credential_kind": "basic",
        "target_schema": "bronze_bigfix",
        "config": {
            "base_url": "https://SEU-SERVIDOR:52311",
            "auth": {"type": "basic"}, "verify_ssl": False,
            "endpoints": [
                {"name": "computers", "write_mode": "snapshot", "target_table": "computers", "path": "/api/query", "format": "xml",
                 "params": {"relevance": "(id of it, name of it, last report time of it as string) of bes computers"},
                 "records_path": "BESAPI.Query.Result.Tuple"},
            ],
        },
    },
}

JDBC_TEMPLATES: dict[str, dict[str, Any]] = {
    "postgresql": {"label": "PostgreSQL", "config": {"engine": "postgresql", "host": "", "port": 5432, "database": "",
                                                      "tables": [{"name": "public.minha_tabela", "target_table": "minha_tabela"}]}},
    "sqlserver": {"label": "SQL Server (ex.: banco do SCCM)", "config": {
        "engine": "sqlserver", "host": "", "port": 1433, "database": "CM_XXX",
        "tables": [{"name": "dbo.v_R_System", "target_table": "sccm_systems"}]}},
    "mysql": {"label": "MySQL", "config": {"engine": "mysql", "host": "", "port": 3306, "database": "", "tables": []}},
    "oracle": {"label": "Oracle", "config": {"engine": "oracle", "host": "", "port": 1521, "database": "", "tables": []}},
}


from .templates_cyber import CATEGORY_OF, CYBER_TEMPLATES, PATTERN_OF  # noqa: E402

HTTP_TEMPLATES.update(CYBER_TEMPLATES)


FILE_TEMPLATES: dict[str, dict[str, Any]] = {
    "json_exportacoes": {
        "label": "Exportações JSON (uma linha por registro)", "category": "Arquivos", "target_schema": "bronze_arquivos",
        "pattern": "JSON Lines/NDJSON, como exportam Qualys, Tenable, Sentinel e Elastic. Valores entram como texto e "
                   "linhas com defeito vão para _rescued_data; converta os tipos no pipeline (silver).",
        "config": {"source": "/Volumes/<catalogo>/<schema>/<volume>/<pasta>", "format": "json", "pattern": "*.json",
                   "recursive": True, "target_table": "exportacoes", "max_files_per_batch": 500,
                   "max_bytes_per_batch": "1gb", "continuous": False}},
    "csv_planilhas": {
        "label": "CSV (planilhas e relatórios)", "category": "Arquivos", "target_schema": "bronze_arquivos",
        "pattern": "Cabeçalho na primeira linha. Use options.sep para ';' e options.encoding para ISO-8859-1.",
        "config": {"source": "/Volumes/<catalogo>/<schema>/<volume>/<pasta>", "format": "csv", "pattern": "*.csv",
                   "options": {"sep": ",", "encoding": "UTF-8"}, "target_table": "planilhas", "continuous": False}},
    "parquet_lake": {
        "label": "Parquet (outro data lake)", "category": "Arquivos", "target_schema": "bronze_arquivos",
        "pattern": "Esquema vem do próprio arquivo; colunas novas entram sozinhas.",
        "config": {"source": "abfss://<conteiner>@<conta>.dfs.core.windows.net/<pasta>", "format": "parquet",
                   "pattern": "*.parquet", "target_table": "dados", "infer_types": True, "continuous": False}},
    "xml_relatorios": {
        "label": "XML (relatórios, Nessus .nessus)", "category": "Arquivos", "target_schema": "bronze_arquivos",
        "pattern": "rowTag indica o elemento de cada registro (ex.: ReportHost no Nessus).",
        "config": {"source": "/Volumes/<catalogo>/<schema>/<volume>/<pasta>", "format": "xml", "row_tag": "ReportHost",
                   "pattern": "*.nessus", "target_table": "nessus_hosts", "continuous": False}},
}

EVENT_TEMPLATES: dict[str, dict[str, Any]] = {
    "azure_event_hubs": {
        "label": "Azure Event Hubs (endpoint Kafka)", "category": "Eventos", "credential_kind": "eventhub",
        "target_schema": "bronze_eventos",
        "pattern": "Usa o endpoint Kafka do namespace (porta 9093, SASL_SSL). A credencial guarda a connection string "
                   "no cofre. Defender, Sentinel e Diagnostic Settings exportam para Event Hubs.",
        "config": {"source_type": "eventhubs", "bootstrap_servers": "<namespace>.servicebus.windows.net:9093",
                   "topic": "<event-hub>", "starting_offsets": "earliest", "target_table": "eventos",
                   "max_offsets_per_trigger": 100000, "continuous": True}},
    "kafka": {
        "label": "Apache Kafka / Confluent", "category": "Eventos", "credential_kind": "basic", "target_schema": "bronze_eventos",
        "pattern": "SASL SCRAM-SHA-512 quando há credencial; sem credencial conecta em texto puro (só rede interna).",
        "config": {"source_type": "kafka", "bootstrap_servers": "kafka:9092", "topic": "<topico>",
                   "starting_offsets": "earliest", "security_protocol": "SASL_SSL", "sasl_mechanism": "SCRAM-SHA-512",
                   "target_table": "eventos", "continuous": True}},
}


def list_templates() -> dict[str, Any]:
    return {
        "http": {k: {"label": v["label"], "credential_kind": v["credential_kind"], "target_schema": v["target_schema"],
                     "category": v.get("category") or CATEGORY_OF.get(k, "Outros"),
                     "pattern": v.get("pattern") or PATTERN_OF.get(k, ""),
                     "config": v["config"]} for k, v in HTTP_TEMPLATES.items()},
        "jdbc": {k: {"label": v["label"], "credential_kind": "password", "config": v["config"]} for k, v in JDBC_TEMPLATES.items()},
        "files": {k: {"label": v["label"], "credential_kind": None, "target_schema": v["target_schema"], "category": v["category"],
                      "pattern": v["pattern"], "config": v["config"]} for k, v in FILE_TEMPLATES.items()},
        "events": {k: {"label": v["label"], "credential_kind": v["credential_kind"], "target_schema": v["target_schema"],
                       "category": v["category"], "pattern": v["pattern"], "config": v["config"]} for k, v in EVENT_TEMPLATES.items()},
    }
