"""Mais modelos de conectores de segurança, cada um seguindo o padrão da API do fornecedor.

O campo ``pattern`` resume, em linguagem simples, como a API funciona (autenticação, paginação, limites e
incremental). Ele aparece na tela ao escolher o modelo. Endereços com SEU-… precisam ser ajustados ao seu
tenant; confira a versão da API do seu ambiente antes de ativar em produção.

Marcadores aceitos nos parâmetros e no corpo (convenções do Elastic):
- ``{watermark}`` / ``{{watermark|epoch_second}}``: última marca d'água (incremental);
- ``{{now-7d/d|yyyy-MM-dd}}``: date math;
- ``{window_start}`` / ``{window_end}``: início e fim de cada janela (paginação por janelas de tempo).
"""
from __future__ import annotations

from typing import Any

_ES_SORT = [{"@timestamp": "asc"}, {"_shard_doc": "asc"}]

CYBER_TEMPLATES: dict[str, dict[str, Any]] = {
    # ------------------------------------------------------------------ SIEM / logs
    "elastic_security": {
        "label": "Elastic Security / Elasticsearch",
        "category": "SIEM e logs",
        "credential_kind": "api_key",
        "target_schema": "bronze_elastic",
        "pattern": ("API key no header Authorization: ApiKey <valor codificado>. Leitura com _search usando "
                    "search_after + PIT (point in time), ordenando por @timestamp e _shard_doc. Incremental por "
                    "@timestamp com date math (now-7d). Envia X-Opaque-Id e traceparent em cada chamada."),
        "config": {
            "base_url": "https://SEU-DEPLOYMENT.es.REGIAO.azure.elastic-cloud.com",
            "auth": {"type": "api_key", "header_name": "Authorization", "prefix": "ApiKey "},
            "rate_limit_per_min": 120, "timeout": "120s",
            "endpoints": [
                {"name": "alertas", "target_table": "alertas", "write_mode": "merge", "merge_keys": ["_id"],
                 "method": "POST", "path": "/.alerts-security.alerts-default/_search",
                 "body": {"query": {"range": {"@timestamp": {"gt": "{watermark}"}}}, "sort": _ES_SORT,
                          "track_total_hits": False},
                 "records_path": "hits.hits", "unwrap": "_source",
                 "incremental": {"field": "@timestamp", "initial": "now-7d"},
                 "pagination": {"type": "search_after", "size": 1000, "pit": True,
                                "index": ".alerts-security.alerts-default", "keep_alive": "2m"}},
                {"name": "eventos_processo", "target_table": "eventos_processo", "write_mode": "append",
                 "method": "POST", "path": "/logs-endpoint.events.process-*/_search",
                 "body": {"query": {"range": {"@timestamp": {"gt": "{watermark}"}}}, "sort": _ES_SORT},
                 "records_path": "hits.hits", "unwrap": "_source",
                 "incremental": {"field": "@timestamp", "initial": "now-1h"},
                 "pagination": {"type": "search_after", "size": 2000, "pit": True,
                                "index": "logs-endpoint.events.process-*", "keep_alive": "2m"}},
            ],
        },
    },
    "microsoft_sentinel": {
        "label": "Microsoft Sentinel (Log Analytics / KQL)",
        "category": "SIEM e logs",
        "credential_kind": "azure_ad",
        "target_schema": "bronze_sentinel",
        "pattern": ("Entra ID (client credentials) com escopo https://api.loganalytics.io/.default. Consulta KQL por "
                    "POST /v1/workspaces/{id}/query; a resposta vem em colunas e linhas (tables[0]). Para não "
                    "estourar o limite de linhas por consulta, o período é dividido em janelas de 1 dia."),
        "config": {
            "base_url": "https://api.loganalytics.io",
            "auth": {"type": "azure_ad", "scope": "https://api.loganalytics.io/.default"},
            "rate_limit_per_min": 60, "timeout": "180s",
            "endpoints": [
                {"name": "incidentes", "target_table": "incidentes", "write_mode": "merge", "merge_keys": ["IncidentNumber"],
                 "method": "POST", "path": "/v1/workspaces/SEU-WORKSPACE-ID/query",
                 "body": {"query": ("SecurityIncident | where TimeGenerated between (datetime({window_start}) .. "
                                    "datetime({window_end})) | summarize arg_max(TimeGenerated, *) by IncidentNumber")},
                 "columns_path": "tables.0.columns", "rows_path": "tables.0.rows",
                 "pagination": {"type": "time_window", "window": "1d", "start": "now-7d", "lag": "5m"}},
                {"name": "alertas", "target_table": "alertas", "write_mode": "merge", "merge_keys": ["SystemAlertId"],
                 "method": "POST", "path": "/v1/workspaces/SEU-WORKSPACE-ID/query",
                 "body": {"query": ("SecurityAlert | where TimeGenerated between (datetime({window_start}) .. "
                                    "datetime({window_end}))")},
                 "columns_path": "tables.0.columns", "rows_path": "tables.0.rows",
                 "pagination": {"type": "time_window", "window": "6h", "start": "now-2d", "lag": "5m"}},
            ],
        },
    },
    # ------------------------------------------------------------------ EDR / XDR
    "sentinelone": {
        "label": "SentinelOne Singularity",
        "category": "EDR e XDR",
        "credential_kind": "api_key",
        "target_schema": "bronze_sentinelone",
        "pattern": ("Token no header Authorization: ApiToken <token>. Paginação por cursor (pagination.nextCursor "
                    "→ parâmetro cursor), até 1000 itens por página. Ameaças incrementais por updatedAt__gte."),
        "config": {
            "base_url": "https://SEU-CONSOLE.sentinelone.net",
            "auth": {"type": "api_key", "header_name": "Authorization", "prefix": "ApiToken "},
            "rate_limit_per_min": 120,
            "endpoints": [
                {"name": "agentes", "target_table": "agentes", "write_mode": "merge", "merge_keys": ["id"],
                 "path": "/web/api/v2.1/agents", "records_path": "data",
                 "pagination": {"type": "cursor", "cursor_param": "cursor", "cursor_path": "pagination.nextCursor",
                                "limit_param": "limit", "limit": 1000}},
                {"name": "ameacas", "target_table": "ameacas", "write_mode": "merge", "merge_keys": ["id"],
                 "path": "/web/api/v2.1/threats", "records_path": "data",
                 "params": {"updatedAt__gte": "{watermark}"},
                 "incremental": {"field": "threatInfo.updatedAt", "initial": "now-30d"},
                 "pagination": {"type": "cursor", "cursor_param": "cursor", "cursor_path": "pagination.nextCursor",
                                "limit_param": "limit", "limit": 1000}},
            ],
        },
    },
    "cortex_xdr": {
        "label": "Palo Alto Cortex XDR",
        "category": "EDR e XDR",
        "credential_kind": "cortex",
        "target_schema": "bronze_cortex",
        "pattern": ("Chave padrão: headers x-xdr-auth-id (ID da chave) e Authorization (chave). Chave avançada: use a "
                    "autenticação 'Cortex XDR avançada' (hash SHA-256 com nonce e timestamp). Tudo é POST com "
                    "request_data; a paginação usa search_from/search_to (no máximo 100 por chamada)."),
        "config": {
            "base_url": "https://api-SEU-TENANT.xdr.us.paloaltonetworks.com",
            "auth": {"type": "headers", "headers": {"x-xdr-auth-id": "{key_id}", "Authorization": "{api_key}"}},
            "rate_limit_per_min": 60,
            "endpoints": [
                {"name": "endpoints", "target_table": "endpoints", "write_mode": "merge", "merge_keys": ["endpoint_id"],
                 "method": "POST", "path": "/public_api/v1/endpoints/get_endpoint/",
                 "body": {"request_data": {"filters": []}}, "records_path": "reply.endpoints",
                 "pagination": {"type": "offset", "in_body": True, "offset_param": "request_data.search_from",
                                "end_param": "request_data.search_to", "limit": 100, "total_path": "reply.total_count"}},
                {"name": "incidentes", "target_table": "incidentes", "write_mode": "merge", "merge_keys": ["incident_id"],
                 "method": "POST", "path": "/public_api/v1/incidents/get_incidents/",
                 "body": {"request_data": {
                     "filters": [{"field": "modification_time", "operator": "gte", "value": "{{watermark|epoch_millis}}"}],
                     "sort": {"field": "modification_time", "keyword": "asc"}}},
                 "records_path": "reply.incidents",
                 "incremental": {"field": "modification_time", "initial": "now-7d"},
                 "pagination": {"type": "offset", "in_body": True, "offset_param": "request_data.search_from",
                                "end_param": "request_data.search_to", "limit": 100, "total_path": "reply.total_count"}},
            ],
        },
    },
    "sophos_central": {
        "label": "Sophos Central",
        "category": "EDR e XDR",
        "credential_kind": "oauth2_client",
        "target_schema": "bronze_sophos",
        "pattern": ("OAuth2 client credentials em id.sophos.com (escopo token). Uma chamada inicial a /whoami descobre "
                    "o endereço da região (apiHosts.dataRegion) e o ID do tenant (vai no header X-Tenant-ID). "
                    "Paginação por chave: pages.nextKey → pageFromKey."),
        "config": {
            "base_url": "https://api.central.sophos.com",
            "auth": {"type": "oauth2_client_credentials", "token_url": "https://id.sophos.com/api/v2/oauth2/token",
                     "scope": "token"},
            "discovery": {"url": "https://api.central.sophos.com/whoami/v1", "base_url_path": "apiHosts.dataRegion",
                          "headers": {"X-Tenant-ID": "id"}},
            "rate_limit_per_min": 60,
            "endpoints": [
                {"name": "endpoints", "target_table": "endpoints", "write_mode": "merge", "merge_keys": ["id"],
                 "path": "/endpoint/v1/endpoints", "records_path": "items", "params": {"pageTotal": "false"},
                 "pagination": {"type": "cursor", "cursor_param": "pageFromKey", "cursor_path": "pages.nextKey",
                                "limit_param": "pageSize", "limit": 500}},
                {"name": "alertas", "target_table": "alertas", "write_mode": "merge", "merge_keys": ["id"],
                 "path": "/common/v1/alerts", "records_path": "items", "params": {"from": "{watermark}"},
                 "incremental": {"field": "raisedAt", "initial": "now-7d"},
                 "pagination": {"type": "cursor", "cursor_param": "pageFromKey", "cursor_path": "pages.nextKey",
                                "limit_param": "pageSize", "limit": 100}},
            ],
        },
    },
    # ------------------------------------------------------------------ vulnerabilidades
    "tenable_vm": {
        "label": "Tenable Vulnerability Management (Tenable.io)",
        "category": "Gestão de vulnerabilidades",
        "credential_kind": "api_key_pair",
        "target_schema": "bronze_tenable",
        "pattern": ("Header X-ApiKeys: accessKey=…; secretKey=… (dois campos na credencial: access_key e secret_key). "
                    "Volume grande sai por exportação assíncrona: pede a exportação, acompanha o status e baixa cada "
                    "pedaço (chunk). Incremental pelo filtro since/updated_at em segundos (epoch)."),
        "config": {
            "base_url": "https://cloud.tenable.com",
            "auth": {"type": "headers", "headers": {"X-ApiKeys": "accessKey={access_key}; secretKey={secret_key}"}},
            "rate_limit_per_min": 100, "timeout": "300s",
            "endpoints": [
                {"name": "ativos", "target_table": "ativos", "write_mode": "merge", "merge_keys": ["id"],
                 "records_path": "$", "incremental": {"field": "updated_at", "initial": "now-30d"},
                 "pagination": {"type": "async_export",
                                "start": {"method": "POST", "path": "/assets/export",
                                          "body": {"chunk_size": 1000, "filters": {"updated_at": "{{watermark|epoch_second}}"}}},
                                "id_path": "export_uuid", "status_path": "/assets/export/{id}/status",
                                "chunk_path": "/assets/export/{id}/chunks/{chunk}", "chunks_path": "chunks_available",
                                "poll_interval": "15s", "timeout": "3h"}},
                {"name": "vulnerabilidades", "target_table": "vulnerabilidades", "write_mode": "merge",
                 "merge_keys": ["finding_id"], "records_path": "$",
                 "incremental": {"field": "last_found", "initial": "now-30d"},
                 "pagination": {"type": "async_export",
                                "start": {"method": "POST", "path": "/vulns/export",
                                          "body": {"num_assets": 500, "filters": {"since": "{{watermark|epoch_second}}",
                                                                                  "state": ["OPEN", "REOPENED", "FIXED"]}}},
                                "id_path": "export_uuid", "status_path": "/vulns/export/{id}/status",
                                "chunk_path": "/vulns/export/{id}/chunks/{chunk}", "chunks_path": "chunks_available",
                                "poll_interval": "15s", "timeout": "3h"}},
            ],
        },
    },
    "rapid7_insightvm": {
        "label": "Rapid7 InsightVM (console API v3)",
        "category": "Gestão de vulnerabilidades",
        "credential_kind": "basic",
        "target_schema": "bronze_rapid7",
        "pattern": ("Basic (usuário e senha do console). Paginação por página começando em 0 (page/size), com "
                    "page.totalPages na resposta. Consoles costumam usar certificado próprio: instale a cadeia da "
                    "empresa em vez de desligar a verificação."),
        "config": {
            "base_url": "https://SEU-CONSOLE:3780",
            "auth": {"type": "basic"},
            "rate_limit_per_min": 120,
            "endpoints": [
                {"name": "ativos", "target_table": "ativos", "write_mode": "merge", "merge_keys": ["id"],
                 "path": "/api/3/assets", "records_path": "resources",
                 "pagination": {"type": "page", "page_param": "page", "size_param": "size", "size": 500, "start": 0,
                                "total_pages_path": "page.totalPages"}},
                {"name": "vulnerabilidades_catalogo", "target_table": "vulnerabilidades_catalogo", "write_mode": "overwrite",
                 "path": "/api/3/vulnerabilities", "records_path": "resources",
                 "pagination": {"type": "page", "page_param": "page", "size_param": "size", "size": 500, "start": 0,
                                "total_pages_path": "page.totalPages"}},
            ],
        },
    },
    "wiz": {
        "label": "Wiz (segurança de nuvem)",
        "category": "Nuvem",
        "credential_kind": "oauth2_client",
        "target_schema": "bronze_wiz",
        "pattern": ("OAuth2 client credentials em auth.app.wiz.io com audience wiz-api. API GraphQL: paginação por "
                    "cursor (pageInfo.endCursor → variável after), até 500 por página."),
        "config": {
            "base_url": "https://api.SUA-REGIAO.app.wiz.io",
            "auth": {"type": "oauth2_client_credentials", "token_url": "https://auth.app.wiz.io/oauth/token",
                     "audience": "wiz-api"},
            "rate_limit_per_min": 60,
            "endpoints": [
                {"name": "issues", "target_table": "issues", "write_mode": "merge", "merge_keys": ["id"],
                 "method": "POST", "path": "/graphql",
                 "body": {"query": ("query Issues($first: Int, $after: String) { issuesV2(first: $first, after: $after) "
                                    "{ nodes { id severity status createdAt updatedAt sourceRule { id name } "
                                    "entitySnapshot { id type name cloudPlatform subscriptionExternalId region } } "
                                    "pageInfo { hasNextPage endCursor } } }"),
                          "variables": {"first": 500}},
                 "records_path": "data.issuesV2.nodes",
                 "pagination": {"type": "cursor", "in_body": True, "cursor_param": "variables.after",
                                "cursor_path": "data.issuesV2.pageInfo.endCursor"}},
                {"name": "vulnerabilidades", "target_table": "vulnerabilidades", "write_mode": "merge", "merge_keys": ["id"],
                 "method": "POST", "path": "/graphql",
                 "body": {"query": ("query Vulns($first: Int, $after: String) { vulnerabilityFindings(first: $first, "
                                    "after: $after) { nodes { id name CVSSSeverity score status firstDetectedAt "
                                    "lastDetectedAt fixedVersion vulnerableAsset { ... on VulnerableAssetBase { id "
                                    "name type cloudPlatform } } } pageInfo { hasNextPage endCursor } } }"),
                          "variables": {"first": 500}},
                 "records_path": "data.vulnerabilityFindings.nodes",
                 "pagination": {"type": "cursor", "in_body": True, "cursor_param": "variables.after",
                                "cursor_path": "data.vulnerabilityFindings.pageInfo.endCursor"}},
            ],
        },
    },
    "aws_security_hub": {
        "label": "AWS Security Hub",
        "category": "Nuvem",
        "credential_kind": "aws",
        "target_schema": "bronze_aws",
        "pattern": ("Assinatura AWS SigV4 (access_key_id e secret_access_key; session_token opcional), serviço "
                    "securityhub. POST /findings com filtros no corpo; paginação por NextToken no corpo. "
                    "Incremental por UpdatedAt."),
        "config": {
            "base_url": "https://securityhub.us-east-1.amazonaws.com",
            "auth": {"type": "aws_sigv4", "region": "us-east-1", "service": "securityhub"},
            "rate_limit_per_min": 120,
            "endpoints": [
                {"name": "findings", "target_table": "findings", "write_mode": "merge", "merge_keys": ["Id"],
                 "method": "POST", "path": "/findings",
                 "body": {"MaxResults": 100, "Filters": {
                     "UpdatedAt": [{"Start": "{watermark}", "End": "{{now}}"}],
                     "RecordState": [{"Value": "ACTIVE", "Comparison": "EQUALS"}]}},
                 "records_path": "Findings", "incremental": {"field": "UpdatedAt", "initial": "now-7d"},
                 "pagination": {"type": "cursor", "in_body": True, "cursor_param": "NextToken", "cursor_path": "NextToken"}},
            ],
        },
    },
    "azure_resource_graph": {
        "label": "Azure Resource Graph (inventário e Defender for Cloud)",
        "category": "Nuvem",
        "credential_kind": "azure_ad",
        "target_schema": "bronze_azure",
        "pattern": ("Entra ID com escopo https://management.azure.com/.default. Consulta KQL por POST; a próxima página "
                    "vem em $skipToken, devolvido em options.$skipToken. Até 1000 linhas por página."),
        "config": {
            "base_url": "https://management.azure.com",
            "auth": {"type": "azure_ad", "scope": "https://management.azure.com/.default"},
            "rate_limit_per_min": 60,
            "endpoints": [
                {"name": "recursos", "target_table": "recursos", "write_mode": "overwrite", "method": "POST",
                 "path": "/providers/Microsoft.ResourceGraph/resources", "params": {"api-version": "2022-10-01"},
                 "body": {"query": "resources | project id, name, type, location, resourceGroup, subscriptionId, tags, properties",
                          "options": {"$top": 1000}},
                 "records_path": "data",
                 "pagination": {"type": "cursor", "in_body": True, "cursor_param": "options.$skipToken",
                                "cursor_path": "$skipToken"}},
                {"name": "recomendacoes_defender", "target_table": "recomendacoes_defender", "write_mode": "overwrite",
                 "method": "POST", "path": "/providers/Microsoft.ResourceGraph/resources",
                 "params": {"api-version": "2022-10-01"},
                 "body": {"query": ("securityresources | where type == 'microsoft.security/assessments' | project id, "
                                    "name, resourceId = tostring(properties.resourceDetails.Id), status = "
                                    "tostring(properties.status.code), severity = tostring(properties.metadata.severity), "
                                    "displayName = tostring(properties.displayName)"),
                          "options": {"$top": 1000}},
                 "records_path": "data",
                 "pagination": {"type": "cursor", "in_body": True, "cursor_param": "options.$skipToken",
                                "cursor_path": "$skipToken"}},
            ],
        },
    },
    # ------------------------------------------------------------------ identidade e e-mail
    "microsoft_graph": {
        "label": "Microsoft Entra ID e Intune (Graph)",
        "category": "Identidade",
        "credential_kind": "azure_ad",
        "target_schema": "bronze_graph",
        "pattern": ("Entra ID com escopo https://graph.microsoft.com/.default. A próxima página vem em @odata.nextLink "
                    "(URL completa). Respeita Retry-After nos 429. Alertas incrementais por $filter em "
                    "lastUpdateDateTime."),
        "config": {
            "base_url": "https://graph.microsoft.com",
            "auth": {"type": "azure_ad", "scope": "https://graph.microsoft.com/.default"},
            "rate_limit_per_min": 300,
            "endpoints": [
                {"name": "dispositivos_intune", "target_table": "dispositivos_intune", "write_mode": "merge",
                 "merge_keys": ["id"], "path": "/v1.0/deviceManagement/managedDevices", "records_path": "value",
                 "pagination": {"type": "next_url", "next_url_path": "@odata.nextLink"}},
                {"name": "usuarios", "target_table": "usuarios", "write_mode": "merge", "merge_keys": ["id"],
                 "path": "/v1.0/users", "records_path": "value",
                 "params": {"$select": "id,userPrincipalName,displayName,mail,department,jobTitle,accountEnabled,createdDateTime",
                            "$top": "999"},
                 "pagination": {"type": "next_url", "next_url_path": "@odata.nextLink"}},
                {"name": "alertas_seguranca", "target_table": "alertas_seguranca", "write_mode": "merge",
                 "merge_keys": ["id"], "path": "/v1.0/security/alerts_v2", "records_path": "value",
                 "params": {"$filter": "lastUpdateDateTime ge {watermark}"},
                 "incremental": {"field": "lastUpdateDateTime", "initial": "now-7d"},
                 "pagination": {"type": "next_url", "next_url_path": "@odata.nextLink"}},
            ],
        },
    },
    "okta": {
        "label": "Okta",
        "category": "Identidade",
        "credential_kind": "api_key",
        "target_schema": "bronze_okta",
        "pattern": ("Token no header Authorization: SSWS <token>. Paginação pelo header Link rel=next. Limites "
                    "informados em X-Rate-Limit-Remaining/Reset (época): o conector espera o reset antes de esgotar. "
                    "Log de sistema incremental por since."),
        "config": {
            "base_url": "https://SUA-ORG.okta.com",
            "auth": {"type": "api_key", "header_name": "Authorization", "prefix": "SSWS "},
            "rate_limit_per_min": 300,
            "endpoints": [
                {"name": "usuarios", "target_table": "usuarios", "write_mode": "merge", "merge_keys": ["id"],
                 "path": "/api/v1/users", "params": {"limit": 200}, "pagination": {"type": "link_header"}},
                {"name": "log_sistema", "target_table": "log_sistema", "write_mode": "append",
                 "path": "/api/v1/logs", "params": {"since": "{watermark}", "limit": 1000, "sortOrder": "ASCENDING"},
                 "incremental": {"field": "published", "initial": "now-1d"}, "pagination": {"type": "link_header"}},
            ],
        },
    },
    "duo_admin": {
        "label": "Cisco Duo (Admin API)",
        "category": "Identidade",
        "credential_kind": "duo",
        "target_schema": "bronze_duo",
        "pattern": ("Cada requisição é assinada com HMAC-SHA512 (integration_key e secret_key) sobre data, método, host, "
                    "caminho e parâmetros. Usuários por offset/limit; logs de autenticação v2 por mintime/maxtime em "
                    "milissegundos e cursor next_offset."),
        "config": {
            "base_url": "https://api-XXXXXXXX.duosecurity.com",
            "auth": {"type": "duo_hmac"},
            "rate_limit_per_min": 50,
            "endpoints": [
                {"name": "usuarios", "target_table": "usuarios", "write_mode": "merge", "merge_keys": ["user_id"],
                 "path": "/admin/v1/users", "records_path": "response",
                 "pagination": {"type": "offset", "offset_param": "offset", "limit_param": "limit", "limit": 300,
                                "total_path": "metadata.total_objects"}},
                {"name": "log_autenticacao", "target_table": "log_autenticacao", "write_mode": "append",
                 "path": "/admin/v2/logs/authentication", "records_path": "response.authlogs",
                 "params": {"mintime": "{{watermark|epoch_millis}}", "maxtime": "{{now-2m|epoch_millis}}"},
                 "incremental": {"field": "timestamp", "initial": "now-1d"},
                 "pagination": {"type": "cursor", "cursor_param": "next_offset",
                                "cursor_path": "response.metadata.next_offset", "limit_param": "limit", "limit": 1000}},
            ],
        },
    },
    "proofpoint_tap": {
        "label": "Proofpoint TAP (e-mail)",
        "category": "E-mail",
        "credential_kind": "basic",
        "target_schema": "bronze_proofpoint",
        "pattern": ("Basic com service principal e secret. A API SIEM aceita no máximo 1 hora por chamada (interval "
                    "início/fim em ISO 8601) e guarda 7 dias: o conector percorre janelas de 1 hora a partir da "
                    "última marca."),
        "config": {
            "base_url": "https://tap-api-v2.proofpoint.com",
            "auth": {"type": "basic"},
            "rate_limit_per_min": 30,
            "endpoints": [
                {"name": f, "target_table": f, "write_mode": "append",
                 "path": f"/v2/siem/{path}", "params": {"format": "json", "interval": "{window_start}/{window_end}"},
                 "records_path": rec,
                 "pagination": {"type": "time_window", "window": "1h", "start": "now-12h", "lag": "2m"}}
                for f, path, rec in [("mensagens_bloqueadas", "messages/blocked", "messagesBlocked"),
                                     ("mensagens_entregues", "messages/delivered", "messagesDelivered"),
                                     ("cliques_bloqueados", "clicks/blocked", "clicksBlocked"),
                                     ("cliques_permitidos", "clicks/permitted", "clicksPermitted")]
            ],
        },
    },
    # ------------------------------------------------------------------ código e endpoints de gestão
    "github_security": {
        "label": "GitHub Advanced Security (code scanning, Dependabot, segredos)",
        "category": "Segurança de código",
        "credential_kind": "bearer",
        "target_schema": "bronze_github",
        "pattern": ("Token no header Authorization: Bearer e versão da API em X-GitHub-Api-Version. Paginação pelo "
                    "header Link rel=next, até 100 por página. Limites em X-RateLimit-Remaining/Reset."),
        "config": {
            "base_url": "https://api.github.com",
            "auth": {"type": "bearer"},
            "rate_limit_per_min": 60,
            "endpoints": [
                {"name": nome, "target_table": nome, "write_mode": "merge", "merge_keys": ["url"],
                 "path": f"/orgs/SUA-ORG/{path}", "params": {"per_page": 100, "state": "open"},
                 "headers": {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
                 "pagination": {"type": "link_header"}}
                for nome, path in [("code_scanning", "code-scanning/alerts"), ("dependabot", "dependabot/alerts"),
                                   ("segredos", "secret-scanning/alerts")]
            ],
        },
    },
    "snyk": {
        "label": "Snyk",
        "category": "Segurança de código",
        "credential_kind": "api_key",
        "target_schema": "bronze_snyk",
        "pattern": ("Token no header Authorization: token <token>. API REST no formato JSON:API, com versão obrigatória "
                    "no parâmetro version; a próxima página vem em links.next."),
        "config": {
            "base_url": "https://api.snyk.io",
            "auth": {"type": "api_key", "header_name": "Authorization", "prefix": "token "},
            "rate_limit_per_min": 120,
            "endpoints": [
                {"name": "issues", "target_table": "issues", "write_mode": "merge", "merge_keys": ["id"],
                 "path": "/rest/orgs/SEU-ORG-ID/issues", "params": {"version": "2024-10-15", "limit": 100},
                 "records_path": "data", "pagination": {"type": "next_url", "next_url_path": "links.next"}},
            ],
        },
    },
    "jamf_pro": {
        "label": "Jamf Pro (inventário Mac)",
        "category": "CMDB e inventário",
        "credential_kind": "oauth2_client",
        "target_schema": "bronze_jamf",
        "pattern": ("Cliente de API do Jamf (client credentials em /api/oauth/token). Inventário por página começando "
                    "em 0 com page e page-size; escolha as seções em section para não trazer dados demais."),
        "config": {
            "base_url": "https://SUA-EMPRESA.jamfcloud.com",
            "auth": {"type": "oauth2_client_credentials", "token_url": "https://SUA-EMPRESA.jamfcloud.com/api/oauth/token"},
            "rate_limit_per_min": 120,
            "endpoints": [
                {"name": "computadores", "target_table": "computadores", "write_mode": "merge", "merge_keys": ["id"],
                 "path": "/api/v1/computers-inventory",
                 "params": {"section": ["GENERAL", "HARDWARE", "OPERATING_SYSTEM", "SECURITY"]},
                 "records_path": "results",
                 "pagination": {"type": "page", "page_param": "page", "size_param": "page-size", "size": 100, "start": 0}},
            ],
        },
    },
    # ------------------------------------------------------------------ inteligência de ameaças e referência
    "misp": {
        "label": "MISP (indicadores de ameaça)",
        "category": "Inteligência de ameaças",
        "credential_kind": "api_key",
        "target_schema": "bronze_misp",
        "pattern": ("Chave no header Authorization (sem prefixo). Busca por POST /attributes/restSearch com filtros no "
                    "corpo; paginação por page/limit no corpo. Incremental pelo timestamp (epoch) dos atributos."),
        "config": {
            "base_url": "https://SEU-MISP",
            "auth": {"type": "api_key", "header_name": "Authorization", "prefix": ""},
            "rate_limit_per_min": 60,
            "endpoints": [
                {"name": "indicadores", "target_table": "indicadores", "write_mode": "merge", "merge_keys": ["uuid"],
                 "method": "POST", "path": "/attributes/restSearch",
                 "headers": {"Accept": "application/json"},
                 "body": {"returnFormat": "json", "to_ids": 1, "timestamp": "{{watermark|epoch_second}}"},
                 "records_path": "response.Attribute", "incremental": {"field": "timestamp", "initial": "now-30d"},
                 "pagination": {"type": "page", "in_body": True, "page_param": "page", "size_param": "limit",
                                "size": 1000, "start": 1}},
            ],
        },
    },
    "cisa_kev": {
        "label": "CISA KEV (vulnerabilidades exploradas)",
        "category": "Inteligência de ameaças",
        "credential_kind": "none",
        "target_schema": "bronze_referencia",
        "pattern": ("Arquivo JSON público, sem autenticação, atualizado pela CISA. Substitui a tabela a cada carga. "
                    "Use para priorizar: CVE na KEV = exploração conhecida."),
        "config": {
            "base_url": "https://www.cisa.gov",
            "auth": {"type": "none"},
            "endpoints": [
                {"name": "kev", "target_table": "cisa_kev", "write_mode": "overwrite",
                 "path": "/sites/default/files/feeds/known_exploited_vulnerabilities.json",
                 "records_path": "vulnerabilities", "pagination": {"type": "none"}},
            ],
        },
    },
    "nvd_cve": {
        "label": "NVD (base de CVEs do NIST)",
        "category": "Inteligência de ameaças",
        "credential_kind": "api_key",
        "target_schema": "bronze_referencia",
        "pattern": ("Chave opcional no header apiKey (com chave: ~50 chamadas a cada 30 s). Filtro por data de "
                    "modificação limitado a 120 dias por chamada: o conector usa janelas de 120 dias e, dentro de "
                    "cada uma, startIndex/resultsPerPage (até 2000)."),
        "config": {
            "base_url": "https://services.nvd.nist.gov",
            "auth": {"type": "api_key", "header_name": "apiKey", "prefix": ""},
            "rate_limit_per_min": 90, "timeout": "120s",
            "endpoints": [
                {"name": "cves", "target_table": "nvd_cves", "write_mode": "merge", "merge_keys": ["id"],
                 "path": "/rest/json/cves/2.0",
                 "params": {"lastModStartDate": "{window_start}", "lastModEndDate": "{window_end}"},
                 "records_path": "vulnerabilities", "unwrap": "cve",
                 "pagination": {"type": "time_window", "window": "120d", "start": "now-120d",
                                "format": "yyyy-MM-dd'T'HH:mm:ss.SSSXXX",
                                "inner": {"type": "offset", "offset_param": "startIndex", "limit_param": "resultsPerPage",
                                          "limit": 2000, "total_path": "totalResults"}}},
            ],
        },
    },
    "first_epss": {
        "label": "FIRST EPSS (probabilidade de exploração)",
        "category": "Inteligência de ameaças",
        "credential_kind": "none",
        "target_schema": "bronze_referencia",
        "pattern": ("API pública sem autenticação. Paginação por offset/limit, com total na resposta. Combine com a "
                    "KEV e o CVSS para priorizar a correção."),
        "config": {
            "base_url": "https://api.first.org",
            "auth": {"type": "none"},
            "rate_limit_per_min": 60,
            "endpoints": [
                {"name": "epss", "target_table": "first_epss", "write_mode": "overwrite", "path": "/data/v1/epss",
                 "records_path": "data",
                 "pagination": {"type": "offset", "offset_param": "offset", "limit_param": "limit", "limit": 2000,
                                "total_path": "total"}},
            ],
        },
    },
}

# categorias dos modelos que já existiam
CATEGORY_OF = {
    "generic_rest": "Genérico", "tanium": "EDR e XDR", "qualys_vmdr": "Gestão de vulnerabilidades",
    "crowdstrike_falcon": "EDR e XDR", "microsoft_defender": "EDR e XDR", "trendmicro_visionone": "EDR e XDR",
    "servicenow_cmdb": "CMDB e inventário", "redhat_insights": "Gestão de vulnerabilidades", "bigfix": "CMDB e inventário",
}

PATTERN_OF = {
    "generic_rest": "Qualquer API REST: escolha a autenticação e a paginação que a documentação da API descreve.",
    "tanium": "Token de API no header session. GraphQL com cursor (pageInfo.endCursor → variables.after).",
    "qualys_vmdr": ("Basic, header X-Requested-With obrigatório e respostas em XML. A próxima página vem como URL "
                    "no próprio XML (WARNING/URL). Limites por hora informados em X-RateLimit-*."),
    "crowdstrike_falcon": ("OAuth2 client credentials. Primeiro lista IDs (scroll/offset), depois busca os detalhes "
                           "em lotes de até 100 IDs (duas etapas)."),
    "microsoft_defender": "Entra ID (client credentials). A próxima página vem em @odata.nextLink.",
    "trendmicro_visionone": "Token Bearer. A próxima página vem em nextLink.",
    "servicenow_cmdb": "Basic ou OAuth. Paginação por sysparm_offset/sysparm_limit; total em X-Total-Count.",
    "redhat_insights": "Conta de serviço (OAuth2 client credentials). Paginação por página (page/per_page).",
    "bigfix": "Basic. Consultas de relevância pela API /api/query; respostas em XML.",
}
