# Integrações de segurança e padrões de cada ferramenta

Além dos modelos de inventário (Tanium, Qualys, CrowdStrike, Defender, Trend Micro, ServiceNow, Red Hat, BigFix), a plataforma traz modelos prontos para as ferramentas de segurança mais comuns. Cada uma tem suas regras de autenticação, paginação e limite de chamadas: o modelo já vem com elas, e a caixa **Padrão da API** no editor do conector resume o essencial.

| Categoria | Ferramenta | Autenticação | Endpoints (tabelas) | Paginação |
| --- | --- | --- | --- | --- |
| SIEM e logs | Elastic Security / Elasticsearch | API key (`Authorization: ApiKey …`) | alertas, eventos_processo | search_after + PIT |
| SIEM e logs | Microsoft Sentinel (Log Analytics, KQL) | Entra ID | incidentes, alertas | janela de tempo |
| EDR e XDR | SentinelOne Singularity | API token (`ApiToken …`) | agentes, ameacas | cursor |
| EDR e XDR | Palo Alto Cortex XDR | cabeçalhos (padrão) ou avançada (hash com nonce) | endpoints, incidentes | offset com início e fim |
| EDR e XDR | Sophos Central | OAuth2 + descoberta da região (`whoami`) | endpoints, alertas | cursor |
| Gestão de vulnerabilidades | Tenable VM (Tenable.io) | cabeçalho `X-ApiKeys` | ativos, vulnerabilidades | exportação assíncrona |
| Gestão de vulnerabilidades | Rapid7 InsightVM | básica | ativos, vulnerabilidades_catalogo | página |
| Nuvem | Wiz | OAuth2 (GraphQL) | issues, vulnerabilidades | cursor no corpo |
| Nuvem | AWS Security Hub | AWS Signature V4 | findings | cursor (`NextToken`) |
| Nuvem | Azure Resource Graph | Entra ID | recursos, recomendacoes_defender | cursor (`$skipToken`) |
| Identidade | Microsoft Entra ID e Intune (Graph) | Entra ID | dispositivos_intune, usuarios, alertas_seguranca | próxima URL (`@odata.nextLink`) |
| Identidade | Okta | API token (`SSWS …`) | usuarios, log_sistema | header Link |
| Identidade | Cisco Duo (Admin API) | assinatura HMAC | usuarios, log_autenticacao | cursor e offset |
| E-mail | Proofpoint TAP | básica | mensagens e cliques bloqueados e permitidos | janela de tempo (máx. 1 h) |
| Segurança de código | GitHub Advanced Security | bearer | code_scanning, dependabot, segredos | header Link |
| Segurança de código | Snyk | API token | issues | próxima URL |
| CMDB e inventário | Jamf Pro | OAuth2 | computadores | página |
| Inteligência de ameaças | MISP | chave no header `Authorization` | indicadores | página |
| Inteligência de ameaças | CISA KEV | nenhuma (público) | kev | — |
| Inteligência de ameaças | NVD (NIST) | chave opcional (`apiKey`) | cves | janela de tempo (máx. 120 dias) |
| Inteligência de ameaças | FIRST EPSS | nenhuma (público) | epss | offset |

## Regras que valem a pena saber

- **Elastic**: a busca profunda usa `search_after` com um **PIT** (ponto no tempo), que garante uma leitura consistente mesmo com índices recebendo dados. A plataforma abre o PIT, pagina e o fecha no fim. Os índices aceitam a **sintaxe multi-alvo** (`logs-*,-logs-teste*`).
- **Sentinel e Resource Graph**: a resposta vem em colunas e linhas separadas; a plataforma junta em registros normais.
- **Tenable**: o volume é alto, então a API trabalha com **exportação assíncrona** (pede, espera ficar pronta, baixa os pedaços). Pedir exportação não é repetido em caso de queda de rede, para não abrir exportações duplicadas.
- **Cortex XDR**: o padrão é a chave **standard** em cabeçalhos; a **avançada** assina cada chamada com nonce e horário. Os campos `x-xdr-auth-id` e a chave ficam no cofre.
- **Duo e AWS**: as requisições são **assinadas** (HMAC-SHA512 e Signature V4). O relógio do servidor precisa estar certo: diferença maior que 5 minutos faz a ferramenta recusar.
- **Proofpoint TAP e NVD**: as APIs limitam o tamanho do período por chamada (1 hora e 120 dias); a paginação por **janela de tempo** divide o período sozinha.
- **Okta, GitHub e Duo**: respeitam os cabeçalhos de limite (`X-Rate-Limit-Reset`, `X-RateLimit-Remaining`). O conector espera o reset antes de estourar o limite.
- **Wiz e Sophos**: o endereço da API depende da região do cliente. O Sophos descobre sozinho (`whoami`); no Wiz, informe o endpoint do seu tenant.
- **CISA KEV, NVD e EPSS** são públicos. Cruzados com Qualys, Tenable ou Defender, viram o indicador "vulnerabilidades exploradas e com alta probabilidade de exploração".

## Credenciais por ferramenta

| Tipo de credencial | Campos | Usado por |
| --- | --- | --- |
| `api_key` | `api_key` | Elastic, SentinelOne, Okta, Snyk, MISP, NVD |
| `api_key_pair` | `access_key`, `secret_key` | Tenable |
| `cortex` | `key_id`, `api_key` | Cortex XDR |
| `duo` | `integration_key`, `secret_key` | Cisco Duo |
| `aws` | `access_key_id`, `secret_access_key`, `session_token` (opcional) | AWS Security Hub |
| `oauth2_client` | `client_id`, `client_secret` | Sophos, Wiz, Jamf |
| `azure_ad` | `tenant_id`, `client_id`, `client_secret` | Sentinel, Graph, Resource Graph |
| `basic` | `username`, `password` | Rapid7, Proofpoint |
| `bearer` | `token` | GitHub |
| `eventhub` | `connection_string` | Azure Event Hubs (fluxos de eventos) |

Todas ficam no cofre (Azure Key Vault): o conector guarda só o nome da credencial.

> Versões de API mudam e cada tenant pode ter um endereço próprio. **Teste** o conector antes de ativar a agenda e ajuste caminhos e campos quando precisar.
