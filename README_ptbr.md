# Lakehouse — plataforma de ingestão e análise de dados

**Português** · [English](README.en.md)

Plataforma no estilo Databricks para trazer dados de APIs, bancos, arquivos e eventos, guardar em tabelas
**Delta Lake no Azure Data Lake (ADLS Gen2)**, analisar com **Spark SQL e PySpark** e publicar **painéis e
indicadores**. Catálogo, permissões por grupo, filtro de linha, máscara de coluna e auditoria ficam num só lugar,
e tudo é configurado pela tela.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Spark](https://img.shields.io/badge/Apache%20Spark-4.0.1-E25A1C?logo=apachespark&logoColor=white)
![Delta Lake](https://img.shields.io/badge/Delta%20Lake-4.0.0-00ADD4)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![Docker](https://img.shields.io/badge/Docker-Compose%20%7C%20AKS-2496ED?logo=docker&logoColor=white)

![Painel](docs/img/painel.png)

## Por que existe

- **Um motor de conectores, não um serviço por ferramenta.** 30 modelos prontos (Qualys, Tanium, CrowdStrike,
  Defender, ServiceNow, Elastic, Sentinel, Tenable e outros). Uma API nova é cadastro na tela, não código novo.
- **Ingestão retomável.** Cada página da API é salva antes de ir para a tabela. Uma falha no meio de uma carga de
  20 GB continua da última página, sem chamar a API de novo e sem duplicar linhas.
- **Dados em formato aberto.** Delta Lake e Parquet no ADLS, lidos por Spark, notebooks e Power BI, com versão de
  cada carga e volta no tempo.
- **Uma regra de acesso para tudo.** SQL, notebooks, painéis e Power BI passam pelo mesmo gateway, que aplica
  permissões, filtros de linha e máscaras.

## Telas

| | |
| --- | --- |
| **Catálogo com linhagem por coluna**<br>![Catálogo](docs/img/catalogo-linhagem.png) | **Editor SQL com abas e autocompletar**<br>![Editor SQL](docs/img/sql-abas.png) |
| **Conectores de API (30 modelos)**<br>![Conector](docs/img/conector-cyber.png) | **Execuções de ingestão ao vivo**<br>![Execuções](docs/img/ingestao-execucoes.png) |
| **Pipelines declarativos com qualidade**<br>![Pipeline](docs/img/pipeline-grafo.png) | **Notebooks PySpark (JupyterHub)**<br>![Notebooks](docs/img/notebooks.png) |
| **Verificação de segurança**<br>![Segurança](docs/img/seguranca.png) | **Power BI com as mesmas permissões**<br>![Power BI](docs/img/powerbi.png) |

## Arquitetura

```mermaid
flowchart TB
  U["Usuários<br/>navegador · Power BI"]
  APIS["APIs das ferramentas<br/>Qualys · Tanium · CrowdStrike · ServiceNow · +26"]
  subgraph SVC["Serviços · Docker Compose ou AKS"]
    direction TB
    FE["frontend · Nginx<br/>telas + gateway único"]
    API["api · FastAPI<br/>catálogo · permissões · gateway SQL"]
    JH["jupyterhub<br/>notebooks PySpark"]
    ORQ["orchestrator · Dagster<br/>agendas · pipelines · alertas"]
    ING["ingestor<br/>extratores retomáveis"]
  end
  SPK["Spark 4 + Delta 4<br/>Spark Connect"]
  subgraph AZ["Azure · serviços gerenciados"]
    PG[("PostgreSQL<br/>usuários · catálogo · fila · checkpoints")]
    ADLS[("ADLS Gen2<br/>tabelas Delta · _landing/")]
    KV["Key Vault<br/>segredos das APIs"]
  end
  U --> FE --> API
  APIS -- "páginas da API" --> ING
  API -- "SQL governado" --> SPK
  JH --> SPK
  ORQ -- "pipelines" --> SPK
  ING -- "carga em lotes" --> SPK
  SPK --> ADLS
  ING -- "NDJSON.gz" --> ADLS
  API --> PG
  ING -- "checkpoint" --> PG
  ING -. "segredos" .-> KV
```

- **PostgreSQL** guarda só dados da aplicação (usuários, catálogo, permissões, fila e checkpoints). Os dados
  analíticos ficam em Delta no ADLS.
- **Ninguém lê o storage direto.** O gateway SQL (`backend/libs/lakecore/lakecore/sqlgateway.py`) troca
  `catalogo.schema.tabela` pelo caminho Delta e aplica as políticas antes de mandar ao Spark.
- **Segredos só no Azure Key Vault.** A plataforma guarda o nome da credencial e lê o valor na hora da chamada.

## Ingestão retomável (zona de pouso)

```mermaid
flowchart LR
  A["Dagster<br/>agenda vencida"] --> B["Fila<br/>connector_runs"]
  B --> C["Extrator<br/>processo ou Job próprio"]
  C -- "página 1, 2, 3…" --> D[("Zona de pouso<br/>_landing/*.json.gz")]
  C -- "checkpoint por página" --> E[("PostgreSQL")]
  D --> F["Carregador Spark<br/>lotes de até 1 GB"]
  F --> G[("Tabela Delta")]
  G --> H["Marca d'água avança<br/>só no fim"]
```

| Situação | O que acontece |
| --- | --- |
| A API cai na página 1.840 de 4.000 | nova tentativa em 1, 5 e 15 min, continuando da página 1.841 |
| O extrator passa da memória definida | é parado e retomado do checkpoint |
| O servidor do ingestor cai | depois de 2 min sem sinal, outro ingestor continua a execução |
| Modo substituir ou foto diária | a tabela só muda no fim, num commit Delta; até lá todos veem a versão anterior inteira |
| Cancelamento em modo acrescentar | as linhas gravadas nos endpoints não concluídos são removidas |
| Tabela apagada ou regra de achatamento mudou | reprocessa das páginas guardadas (padrão 7 dias), sem chamar a API |

O extrator guarda na memória só a página atual: um conector de 20 GB usa a mesma memória que um de 20 MB.
Em **Ingestão → Execuções** ficam o progresso ao vivo e os botões pausar, continuar, cancelar, retomar e reprocessar.
A aba **Execução** de cada conector define memória, CPU, tamanho do lote, execuções simultâneas por ferramenta e
dias de retenção.

| Detalhe da execução (checkpoint por endpoint) | Aba Execução do conector |
| --- | --- |
| ![Detalhe da execução](docs/img/ingestao-detalhe.png) | ![Aba Execução](docs/img/conector-execucao.png) |

## Funcionalidades

| Módulo | O que faz |
| --- | --- |
| Catálogo (estilo Unity) | `catalogo.schema.tabela`, explorador em árvore, amostra, histórico Delta, tags por coluna, busca e descoberta, selos certificada/obsoleta, linhagem por coluna, análise de impacto, volumes, locais externos e tabelas de sistema (`system.*`) |
| Editor SQL | Monaco com abas, autocompletar do catálogo, histórico, consultas salvas e compartilhadas, gráfico rápido, exportar CSV |
| Notebooks | JupyterHub embutido, PySpark via Spark Connect, biblioteca `lakehouse_nb` e mágica `%%lakesql` |
| Conectores de API | 30 modelos em 10 categorias: inventário, SIEM, EDR/XDR, vulnerabilidades, nuvem, identidade, e-mail, código e inteligência |
| Autenticações | API key, Basic, Bearer, OAuth2 client credentials, Entra ID, JWT assinado, login de sessão, Cortex XDR avançada, Duo HMAC, AWS Signature V4 |
| Paginação | offset, página, cursor, próxima URL, header Link, `search_after` + PIT (Elastic), janela de tempo, exportação assíncrona; JSON, NDJSON e XML |
| Ingestão retomável | zona de pouso, checkpoint por página, retomada automática, carga em lotes, substituição atômica, reprocesso sem chamar a API, limites por ferramenta |
| Arquivos e eventos | pastas no ADLS com manifesto (cada arquivo uma vez, `_rescued_data`, evolução de esquema) e Event Hubs/Kafka com checkpoint |
| Bancos de dados | PostgreSQL, SQL Server, MySQL e Oracle via JDBC, leitura paralela e incremental |
| Pipelines declarativos (estilo DLT) | `MATERIALIZED VIEW`, `STREAMING TABLE`, expectativas `EXPECT … ON VIOLATION`, quarentena, `KEYS` (MERGE), `CLUSTER BY`, grafo e qualidade por execução |
| Acessos | perfis, grupos, `GRANT`/`REVOKE`, pedidos de acesso com aprovação, filtro de linha, máscara por tag |
| Login | usuário local (bcrypt, bloqueio, MFA TOTP) e SSO com Microsoft Entra ID |
| Painéis e alertas | camada semântica, construtor de painéis, filtros globais, alertas no Teams ou por e-mail |
| Power BI e Excel | feed OData v4 e CSV com token pessoal; permissões, filtros e máscaras valem também ali |
| Auditoria | trilha só-append com encadeamento por hash, verificação de integridade e exportação para `system.audit.events` |
| Orquestração | Dagster: agendas, pipelines, notebooks (papermill), alertas, `OPTIMIZE`/`ZORDER`/`VACUUM`, retenção |
| Desempenho | acelerador nativo experimental (DataFusion Comet ou Gluten/Velox) com tela de comparação |
| Manual | manual completo dentro da plataforma, com busca e impressão; cópia em [docs/MANUAL.md](docs/MANUAL.md) |

## Stack

| Camada | Tecnologias |
| --- | --- |
| Frontend | React 18, TypeScript 5, Vite 5, React Router 6, Monaco Editor, ECharts 5, marked; servido por Nginx 1.27 |
| API | Python 3.12, FastAPI, Uvicorn, SQLAlchemy 2, psycopg 3, sqlglot, PyJWT, bcrypt, pyotp |
| Ingestão | httpx, azure-storage-file-datalake, azure-keyvault-secrets, azure-identity, psutil, cliente kubernetes |
| Processamento | Apache Spark 4.0.1 (Spark Connect), Delta Lake 4.0.0, hadoop-azure 3.4.1, JDBC (PostgreSQL, SQL Server, MySQL, Oracle), Kafka |
| Orquestração | Dagster, papermill |
| Notebooks | JupyterHub 5, JupyterLab |
| Dados | PostgreSQL 16 (aplicação), ADLS Gen2 (Delta), Azure Key Vault |

As versões exatas de cada biblioteca e JAR estão nos `Dockerfile` e no `pyproject.toml` de cada serviço.

## Como rodar

Pré-requisito: **Docker**. No Mac, OrbStack (recomendado) ou Docker Desktop. No Windows, Docker Desktop com WSL 2.
Reserve 6 CPUs e 12 GB de RAM para o Docker.

| Sistema | Comando |
| --- | --- |
| Mac / Linux | `./iniciar.sh` |
| Windows | dê dois cliques em `iniciar.bat` (ou rode no Prompt de Comando) |

O script confere o Docker, cria o `.env` com segredos novos na primeira vez, constrói e sobe tudo, espera a
plataforma responder e abre o navegador. O primeiro build leva de 10 a 20 minutos; os seguintes, segundos.

| Comando | O que faz |
| --- | --- |
| `iniciar` (padrão) | constrói e sobe tudo |
| `parar` | para os serviços (os dados ficam) |
| `reiniciar` | reinicia os serviços |
| `status` | mostra os contêineres |
| `logs [serviço]` | acompanha os logs (ex.: `logs api`, `logs ingestor`) |
| `atualizar` | reconstrói depois de mudar o código |
| `resetar` | apaga banco, tabelas e notebooks locais (pede confirmação) |

Se o Mac responder "permissão negada", rode `chmod +x iniciar.sh` uma vez (ou use `bash iniciar.sh`).

| Serviço | Endereço |
| --- | --- |
| Plataforma | http://localhost:8080 (admin / Admin@12345, troque no primeiro acesso) |
| Dagster | http://localhost:3000 |
| Spark UI | http://localhost:8081 (master) e http://localhost:4040 (Spark Connect) |
| JupyterHub | http://localhost:8000 (aberto de dentro da tela Notebooks) |

Guarde uma cópia do `.env`: sem a `LAKE_MASTER_KEY` o cofre local de desenvolvimento não abre. No modo `dev`, a
plataforma cria um storage local (`/data/lake`) e um cofre local cifrado, para testar sem Azure.

## Dados de exemplo

Em **Configurações → Dados de exemplo**, informe a quantidade de máquinas (100 a 20.000) e clique em **Gerar**.
Com 1.000 máquinas leva menos de um minuto e cria:

- uma empresa fictícia em 5 unidades, com CVEs fictícios (`CVE-2099-xxxx`);
- 6 conectores feitos a partir dos modelos reais (ServiceNow CMDB, Tanium, Qualys, CrowdStrike, Defender, Trend Micro):
  os dados passam pelo motor de conectores de verdade, só a resposta das APIs é simulada;
- camadas bronze, silver e gold no catálogo `exemplo` (`ativo_360`, `vulnerabilidades_abertas`, `cobertura_unidade`,
  `qualidade_inventario`), com ruído proposital para os testes de qualidade;
- 3 grupos, 3 usuários (senha `Exemplo@2026`), filtro de linha por unidade, máscara de e-mail, métricas, painéis e alertas.

| Usuário | O que mostra |
| --- | --- |
| `exemplo.ana` | analista do SOC SP: só a unidade SP e o e-mail do responsável mascarado |
| `exemplo.gestor` | leitor de relatórios: painéis de todas as unidades, sem editor SQL |
| `exemplo.carlos` | engenheiro de dados: todos os privilégios no catálogo `exemplo` |

O botão **Remover dados de exemplo** apaga tudo o que foi criado.

## Primeiros passos

1. **Storage**: cadastre o ADLS Gen2 (conta, contêiner, identidade) e clique em *Testar gravação*.
2. **Cofres e credenciais**: conecte o Azure Key Vault e crie as credenciais de cada ferramenta.
3. **Conectores de API**: escolha um modelo, ajuste a URL do seu tenant, escolha a credencial, *Testar conexão*
   (mostra 10 registros sem gravar), defina destino e agenda.
4. **Acessos**: crie grupos e usuários e conceda privilégios (ou pelo SQL: `GRANT SELECT ON SCHEMA seguranca.gold TO soc_sp`).
5. **Editor SQL / Notebooks**: monte as tabelas silver e gold.
6. **Painéis**: crie métricas e painéis sobre a camada gold e compartilhe com grupos.

### Como os dados das APIs são gravados

Cada endpoint vira uma tabela Delta (ex.: `seguranca.bronze_crowdstrike.hosts`). Campos aninhados viram colunas
(`os.name` → `os_name`), listas e objetos profundos ficam como JSON, e toda linha leva `_source`, `_stream`,
`_batch_id`, `_ingested_at` e o JSON original em `_raw`. Colunas novas que a API passar a enviar entram sozinhas.

| Modo | O que faz | Bom para |
| --- | --- | --- |
| Acrescentar | soma as linhas novas a cada execução | eventos, logs, detecções |
| Atualizar por chave | `MERGE` pela chave (ex.: `device_id`), sem duplicar | inventários de ativos, CIs do CMDB |
| Foto diária | uma foto completa por dia em `_snapshot_date` | vulnerabilidades abertas, tendência, MTTR |
| Substituir tudo | a tabela vira a foto da última execução | catálogos de referência |

Nos modos acrescentar e atualizar, o conector guarda a marca d'água e na próxima execução pede só o que mudou.
Como as tabelas são Delta, cada execução vira uma versão: `DESCRIBE HISTORY` mostra o que mudou e
`RESTORE TABLE c.s.t TO VERSION AS OF n` volta atrás.

### Notebooks

```python
from lakehouse_nb import spark, sql, table, write, display, use

df = sql("SELECT * FROM seguranca.gold.ativo_360 WHERE criticidade = 'alta'")   # DataFrame Spark
display(df.groupBy("unidade").count())
write(df_resumo, "seguranca.gold.resumo_unidade", mode="overwrite")             # grava em Delta e registra no catálogo
```

### Pipelines declarativos

```sql
CREATE MATERIALIZED VIEW ativos (
  CONSTRAINT hostname_valido EXPECT (hostname IS NOT NULL) ON VIOLATION DROP ROW
) KEYS (hostname) CLUSTER BY (unidade)
AS SELECT lower(name) AS hostname, u_unidade AS unidade FROM seguranca.bronze_cmdb.cmdb_ci_computer;

CREATE STREAMING TABLE deteccoes AS SELECT * FROM STREAM(seguranca.bronze_qualys.detections);
```

### Comandos SQL da plataforma

`SHOW CATALOGS` · `SHOW TABLES IN c.s` · `CREATE CATALOG c` · `CREATE SCHEMA c.s` · `USE c.s` ·
`GRANT|REVOKE <priv> ON CATALOG|SCHEMA|TABLE <nome> TO|FROM <grupo>` · `SHOW GRANTS ON TABLE c.s.t` ·
`DESCRIBE HISTORY c.s.t` · `OPTIMIZE c.s.t [ZORDER BY (...)]` · `VACUUM c.s.t` · `RESTORE TABLE c.s.t TO VERSION AS OF n` ·
`CREATE [OR REPLACE] TABLE … AS SELECT` · `MERGE` · `UPDATE` · `DELETE` · `CREATE VOLUME c.s.v` · `CREATE EXTERNAL LOCATION`.

## Power BI

Em **Configurações → Power BI**, publique um conjunto de dados (um `SELECT` com nome) e conecte pelo
**Feed OData** `http://<plataforma>/api/bi/odata`, com autenticação Básica: seu usuário e um token pessoal
(`lkp_…`). Cada pessoa vê só o que as permissões dela permitem, e toda leitura entra na auditoria.
Excel: **Dados → Da Web** → `/api/bi/csv/<nome>`.

## Produção

| Ambiente | Como roda |
| --- | --- |
| VMs | Docker Compose: 1 VM de aplicação (D8s_v5) + 1 VM de Spark (E16ds_v5); PostgreSQL Flexible Server, ADLS Gen2 e Key Vault gerenciados |
| AKS | manifestos em `deploy/aks/`: Workload Identity, Spark Connect com executores sob demanda, API e frontend com Ingress, e um Job do Kubernetes por execução de conector (`35-ingestor.yaml`) |

Para HTTPS com um nome na própria máquina: `./iniciar.sh endereco lakehouse.test` (proxy Caddy). Com
`LAKE_ENV=prod`, a API não sobe se `LAKE_JWT_SECRET`, `LAKE_MASTER_KEY` ou `LAKE_ADMIN_PASSWORD` estiverem no padrão.

## Estrutura

```
frontend/                   telas React + TypeScript (Vite, Monaco, ECharts) + gateway Nginx (porta 8080)
backend/
  api/                      serviço api: FastAPI (+ testes ponta a ponta)
  ingestor/                 serviço ingestor: extratores retomáveis (processo por execução; Job por execução no AKS)
  orchestrator/             serviço Dagster (sensores, jobs, agendas)
  jupyterhub/               serviço de notebooks (JupyterHub)
  spark/                    imagem Spark 4 + Delta + ABFS + JDBC + Kafka e provedor de SAS (lake-sas/)
  libs/lakecore/            biblioteca comum: modelos, gateway SQL, permissões, cofre, storage, conectores, zona de pouso
  libs/lakehouse_nb/        biblioteca dos notebooks (sql, table, write)
deploy/                     init do Postgres, proxy HTTPS e manifestos AKS
docs/                       manual completo e imagens
```

Cada serviço tem o próprio Dockerfile, contêiner e README. O navegador fala só com o `frontend`, que serve as
telas e encaminha `/api` para o serviço `api`.

## Testes

```bash
cd backend/libs/lakecore && pip install -e . && pytest   # gateway, conectores, zona de pouso, pipelines, arquivos, auditoria
cd backend/api && PYTHONPATH=../libs/lakecore pytest      # API ponta a ponta, Power BI, ingestões e requisitos de segurança
```

Os testes usam PostgreSQL local (`lake/lake`) e Spark local.

## Segurança

- Segredos de APIs só no Key Vault; a API nunca devolve valores e a auditoria mascara campos sensíveis.
- Senhas com bcrypt, política de senha, bloqueio após tentativas, MFA TOTP, SSO com Entra ID e tokens pessoais com validade.
- Perfis limitam o tipo de operação, `GRANT`s limitam os objetos, filtros e máscaras limitam linhas e colunas.
- Sessão com inatividade, duração máxima e revogação; troca de senha e desativação encerram as sessões.
- Navegador: CSP, X-Frame-Options, COOP/CORP, Referrer-Policy, `no-store` na API; HTTPS forçado e HSTS opcionais.
- Conectores não chamam metadados da nuvem, link-local nem localhost (bloqueio de SSRF).

## Documentação

- [Manual completo](docs/MANUAL.md): todas as telas, modos de gravação, permissões, operação e solução de problemas
  (o mesmo conteúdo de **Ajuda → Manual** dentro da plataforma).
- README de cada serviço em `backend/*/README.md` e `frontend/README.md`.
