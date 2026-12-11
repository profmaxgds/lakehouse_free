# Lakehouse — data ingestion and analytics platform

[Português](README.md) · **English**

A Databricks-style platform that pulls data from APIs, databases, files and event streams, stores it as
**Delta Lake tables on Azure Data Lake (ADLS Gen2)**, analyzes it with **Spark SQL and PySpark** and publishes
**dashboards and metrics**. Catalog, group permissions, row filters, column masks and auditing live in one place,
and everything is configured from the UI.

> The user interface is in Brazilian Portuguese. Screen and menu names below are given in English with the
> Portuguese label in parentheses where it helps.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Spark](https://img.shields.io/badge/Apache%20Spark-4.0.1-E25A1C?logo=apachespark&logoColor=white)
![Delta Lake](https://img.shields.io/badge/Delta%20Lake-4.0.0-00ADD4)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![Docker](https://img.shields.io/badge/Docker-Compose%20%7C%20AKS-2496ED?logo=docker&logoColor=white)

![Dashboard](docs/img/painel.png)

## Why it exists

- **One connector engine, not one service per tool.** 30 ready-made templates (Qualys, Tanium, CrowdStrike,
  Defender, ServiceNow, Elastic, Sentinel, Tenable and more). A new API is a form in the UI, not new code.
- **Resumable ingestion.** Every API page is saved before it reaches the table. A failure halfway through a 20 GB
  load resumes from the last saved page, without calling the API again and without duplicate rows.
- **Open data formats.** Delta Lake and Parquet on ADLS, read by Spark, notebooks and Power BI, with a version per
  load and time travel.
- **One access rule for everything.** SQL, notebooks, dashboards and Power BI go through the same gateway, which
  applies permissions, row filters and masks.

## Screens

| | |
| --- | --- |
| **Catalog with column-level lineage**<br>![Catalog](docs/img/catalogo-linhagem.png) | **SQL editor with tabs and autocomplete**<br>![SQL editor](docs/img/sql-abas.png) |
| **API connectors (30 templates)**<br>![Connector](docs/img/conector-cyber.png) | **Live ingestion runs**<br>![Runs](docs/img/ingestao-execucoes.png) |
| **Declarative pipelines with data quality**<br>![Pipeline](docs/img/pipeline-grafo.png) | **PySpark notebooks (JupyterHub)**<br>![Notebooks](docs/img/notebooks.png) |
| **Security check**<br>![Security](docs/img/seguranca.png) | **Power BI with the same permissions**<br>![Power BI](docs/img/powerbi.png) |

## Architecture

```mermaid
flowchart TB
  U["Users<br/>browser · Power BI"]
  APIS["Tool APIs<br/>Qualys · Tanium · CrowdStrike · ServiceNow · +26"]
  subgraph SVC["Services · Docker Compose or AKS"]
    direction TB
    FE["frontend · Nginx<br/>UI + single gateway"]
    API["api · FastAPI<br/>catalog · permissions · SQL gateway"]
    JH["jupyterhub<br/>PySpark notebooks"]
    ORQ["orchestrator · Dagster<br/>schedules · pipelines · alerts"]
    ING["ingestor<br/>resumable extractors"]
  end
  SPK["Spark 4 + Delta 4<br/>Spark Connect"]
  subgraph AZ["Azure · managed services"]
    PG[("PostgreSQL<br/>users · catalog · queue · checkpoints")]
    ADLS[("ADLS Gen2<br/>Delta tables · _landing/")]
    KV["Key Vault<br/>API secrets"]
  end
  U --> FE --> API
  APIS -- "API pages" --> ING
  API -- "governed SQL" --> SPK
  JH --> SPK
  ORQ -- "pipelines" --> SPK
  ING -- "batch loads" --> SPK
  SPK --> ADLS
  ING -- "NDJSON.gz" --> ADLS
  API --> PG
  ING -- "checkpoint" --> PG
  ING -. "secrets" .-> KV
```

- **PostgreSQL** holds application data only (users, catalog, permissions, queue and checkpoints). Analytical
  data lives in Delta on ADLS.
- **Nobody reads storage directly.** The SQL gateway (`backend/libs/lakecore/lakecore/sqlgateway.py`) rewrites
  `catalog.schema.table` to the Delta path and applies the policies before sending the query to Spark.
- **Secrets live only in Azure Key Vault.** The platform stores the credential name and reads the value at call time.

## Resumable ingestion (landing zone)

```mermaid
flowchart LR
  A["Dagster<br/>schedule due"] --> B["Queue<br/>connector_runs"]
  B --> C["Extractor<br/>own process or Job"]
  C -- "page 1, 2, 3…" --> D[("Landing zone<br/>_landing/*.json.gz")]
  C -- "checkpoint per page" --> E[("PostgreSQL")]
  D --> F["Spark loader<br/>batches up to 1 GB"]
  F --> G[("Delta table")]
  G --> H["Watermark moves<br/>only at the end"]
```

| Situation | What happens |
| --- | --- |
| The API fails on page 1,840 of 4,000 | retries after 1, 5 and 15 min, resuming from page 1,841 |
| The extractor exceeds its memory limit | it is stopped and resumed from the checkpoint |
| The ingestor server goes down | after 2 min without a heartbeat, another ingestor picks up the run |
| Overwrite or daily snapshot mode | the table changes only at the end, in one Delta commit; readers see the full previous version until then |
| Cancelling an append run | rows written by endpoints that did not finish are removed |
| Table dropped or flattening rule changed | reprocess from the saved pages (7 days by default), without calling the API |

The extractor keeps only the current page in memory: a 20 GB connector uses the same memory as a 20 MB one.
**Ingestion → Runs** (*Ingestão → Execuções*) shows live progress and the pause, continue, cancel, resume and
reprocess buttons. Each connector's **Execution** tab (*Execução*) sets memory, CPU, batch size, concurrent runs
per tool and retention days.

| Run details (checkpoint per endpoint) | Connector Execution tab |
| --- | --- |
| ![Run details](docs/img/ingestao-detalhe.png) | ![Execution tab](docs/img/conector-execucao.png) |

## Features

| Module | What it does |
| --- | --- |
| Catalog (Unity-style) | `catalog.schema.table`, tree explorer, sample data, Delta history, column tags, search and discovery, certified/deprecated badges, column lineage, impact analysis, volumes, external locations and system tables (`system.*`) |
| SQL editor | Monaco with tabs, catalog autocomplete, history, saved and shared queries, quick charts, CSV export |
| Notebooks | built-in JupyterHub, PySpark over Spark Connect, `lakehouse_nb` library and `%%lakesql` magic |
| API connectors | 30 templates in 10 categories: inventory, SIEM, EDR/XDR, vulnerabilities, cloud, identity, e-mail, code and threat intelligence |
| Authentication | API key, Basic, Bearer, OAuth2 client credentials, Entra ID, signed JWT, session login, Cortex XDR advanced, Duo HMAC, AWS Signature V4 |
| Pagination | offset, page, cursor, next URL, Link header, `search_after` + PIT (Elastic), time windows, async export; JSON, NDJSON and XML |
| Resumable ingestion | landing zone, per-page checkpoint, automatic retries, batch loads, atomic overwrite, reprocessing without API calls, per-tool limits |
| Files and events | ADLS folders with a manifest (each file once, `_rescued_data`, schema evolution) and Event Hubs/Kafka with checkpoints |
| Databases | PostgreSQL, SQL Server, MySQL and Oracle over JDBC, parallel and incremental reads |
| Declarative pipelines (DLT-style) | `MATERIALIZED VIEW`, `STREAMING TABLE`, `EXPECT … ON VIOLATION` expectations, quarantine, `KEYS` (MERGE), `CLUSTER BY`, graph and per-run quality |
| Access control | roles, groups, `GRANT`/`REVOKE`, access requests with approval, row filters, tag-based masks |
| Login | local users (bcrypt, lockout, TOTP MFA) and SSO with Microsoft Entra ID |
| Dashboards and alerts | semantic layer, dashboard builder, global filters, alerts to Teams or e-mail |
| Power BI and Excel | OData v4 and CSV feeds with personal tokens; permissions, filters and masks apply there too |
| Auditing | append-only, hash-chained trail with integrity check and export to `system.audit.events` |
| Orchestration | Dagster: schedules, pipelines, notebooks (papermill), alerts, `OPTIMIZE`/`ZORDER`/`VACUUM`, retention |
| Performance | experimental native accelerator (DataFusion Comet or Gluten/Velox) with a comparison screen |
| Manual | full in-app manual with search and printing; copy in [docs/MANUAL.md](docs/MANUAL.md) (Portuguese) |

## Stack

| Layer | Technologies |
| --- | --- |
| Frontend | React 18, TypeScript 5, Vite 5, React Router 6, Monaco Editor, ECharts 5, marked; served by Nginx 1.27 |
| API | Python 3.12, FastAPI, Uvicorn, SQLAlchemy 2, psycopg 3, sqlglot, PyJWT, bcrypt, pyotp |
| Ingestion | httpx, azure-storage-file-datalake, azure-keyvault-secrets, azure-identity, psutil, kubernetes client |
| Processing | Apache Spark 4.0.1 (Spark Connect), Delta Lake 4.0.0, hadoop-azure 3.4.1, JDBC (PostgreSQL, SQL Server, MySQL, Oracle), Kafka |
| Orchestration | Dagster, papermill |
| Notebooks | JupyterHub 5, JupyterLab |
| Data | PostgreSQL 16 (application), ADLS Gen2 (Delta), Azure Key Vault |

Exact library and JAR versions are in each service's `Dockerfile` and `pyproject.toml`.

## Getting started

Requirement: **Docker**. On macOS, OrbStack (recommended) or Docker Desktop. On Windows, Docker Desktop with WSL 2.
Give Docker 6 CPUs and 12 GB of RAM.

| System | Command |
| --- | --- |
| macOS / Linux | `./iniciar.sh` |
| Windows | double-click `iniciar.bat` (or run it from the Command Prompt) |

The script checks Docker, creates `.env` with fresh secrets on the first run, builds and starts everything, waits
for the platform to answer and opens the browser. The first build takes 10 to 20 minutes; later ones take seconds.

| Command | What it does |
| --- | --- |
| `iniciar` (default) | build and start everything |
| `parar` | stop the services (data is kept) |
| `reiniciar` | restart the services |
| `status` | list the containers |
| `logs [service]` | follow logs (e.g. `logs api`, `logs ingestor`) |
| `atualizar` | rebuild after code changes |
| `resetar` | delete the local database, tables and notebooks (asks for confirmation) |

If macOS says "permission denied", run `chmod +x iniciar.sh` once (or use `bash iniciar.sh`).

| Service | Address |
| --- | --- |
| Platform | http://localhost:8080 (admin / Admin@12345, change it on first login) |
| Dagster | http://localhost:3000 |
| Spark UI | http://localhost:8081 (master) and http://localhost:4040 (Spark Connect) |
| JupyterHub | http://localhost:8000 (opened from the Notebooks screen) |

Keep a copy of `.env`: without `LAKE_MASTER_KEY` the local development vault cannot be opened. In `dev` mode the
platform creates local storage (`/data/lake`) and an encrypted local vault, so you can try it without Azure.

## Sample data

In **Settings → Sample data** (*Configurações → Dados de exemplo*), choose the number of machines (100 to 20,000)
and click **Generate**. With 1,000 machines it takes under a minute and creates:

- a fictional company with 5 business units and fictional CVEs (`CVE-2099-xxxx`);
- 6 connectors built from the real templates (ServiceNow CMDB, Tanium, Qualys, CrowdStrike, Defender, Trend Micro):
  data goes through the real connector engine; only the API responses are simulated;
- bronze, silver and gold layers in the `exemplo` catalog (`ativo_360`, `vulnerabilidades_abertas`,
  `cobertura_unidade`, `qualidade_inventario`), with deliberate noise for data-quality checks;
- 3 groups, 3 users (password `Exemplo@2026`), a row filter per business unit, an e-mail mask, metrics, dashboards and alerts.

| User | What it shows |
| --- | --- |
| `exemplo.ana` | SOC analyst for one unit: only that unit's rows, owner e-mail masked |
| `exemplo.gestor` | report reader: dashboards for all units, no SQL editor |
| `exemplo.carlos` | data engineer: all privileges on the `exemplo` catalog |

**Remove sample data** deletes everything that was created.

## First steps

1. **Storage**: register ADLS Gen2 (account, container, identity) and click *Test write*.
2. **Vaults and credentials**: connect Azure Key Vault and create a credential for each tool.
3. **API connectors**: pick a template, set your tenant URL, choose the credential, *Test connection*
   (shows 10 records without writing), then set the target and schedule.
4. **Access**: create groups and users and grant privileges (or in SQL: `GRANT SELECT ON SCHEMA seguranca.gold TO soc_sp`).
5. **SQL editor / Notebooks**: build the silver and gold tables.
6. **Dashboards**: create metrics and dashboards on the gold layer and share them with groups.

### How API data is written

Each endpoint becomes a Delta table (e.g. `seguranca.bronze_crowdstrike.hosts`). Nested fields become columns
(`os.name` → `os_name`), lists and deep objects are kept as JSON, and every row carries `_source`, `_stream`,
`_batch_id`, `_ingested_at` and the original JSON in `_raw`. New columns sent by the API are added automatically.

| Mode | What it does | Good for |
| --- | --- | --- |
| Append | adds new rows on every run | events, logs, detections |
| Upsert by key | `MERGE` on a key (e.g. `device_id`), no duplicates | asset inventories, CMDB CIs |
| Daily snapshot | one full snapshot per day in `_snapshot_date` | open vulnerabilities, trends, MTTR |
| Overwrite | the table becomes the last run's snapshot | reference catalogs |

In append and upsert modes the connector keeps a watermark and asks only for what changed on the next run.
Because tables are Delta, every run is a version: `DESCRIBE HISTORY` shows what changed and
`RESTORE TABLE c.s.t TO VERSION AS OF n` rolls back.

### Notebooks

```python
from lakehouse_nb import spark, sql, table, write, display, use

df = sql("SELECT * FROM seguranca.gold.ativo_360 WHERE criticidade = 'alta'")   # Spark DataFrame
display(df.groupBy("unidade").count())
write(df_summary, "seguranca.gold.resumo_unidade", mode="overwrite")            # writes Delta and registers it in the catalog
```

### Declarative pipelines

```sql
CREATE MATERIALIZED VIEW ativos (
  CONSTRAINT hostname_valido EXPECT (hostname IS NOT NULL) ON VIOLATION DROP ROW
) KEYS (hostname) CLUSTER BY (unidade)
AS SELECT lower(name) AS hostname, u_unidade AS unidade FROM seguranca.bronze_cmdb.cmdb_ci_computer;

CREATE STREAMING TABLE deteccoes AS SELECT * FROM STREAM(seguranca.bronze_qualys.detections);
```

### Platform SQL commands

`SHOW CATALOGS` · `SHOW TABLES IN c.s` · `CREATE CATALOG c` · `CREATE SCHEMA c.s` · `USE c.s` ·
`GRANT|REVOKE <priv> ON CATALOG|SCHEMA|TABLE <name> TO|FROM <group>` · `SHOW GRANTS ON TABLE c.s.t` ·
`DESCRIBE HISTORY c.s.t` · `OPTIMIZE c.s.t [ZORDER BY (...)]` · `VACUUM c.s.t` · `RESTORE TABLE c.s.t TO VERSION AS OF n` ·
`CREATE [OR REPLACE] TABLE … AS SELECT` · `MERGE` · `UPDATE` · `DELETE` · `CREATE VOLUME c.s.v` · `CREATE EXTERNAL LOCATION`.

## Power BI

In **Settings → Power BI**, publish a dataset (a named `SELECT`) and connect through the **OData feed**
`http://<platform>/api/bi/odata` with Basic authentication: your user name and a personal token (`lkp_…`).
Each person sees only what their permissions allow, and every read is audited.
Excel: **Data → From Web** → `/api/bi/csv/<name>`.

## Production

| Environment | How it runs |
| --- | --- |
| VMs | Docker Compose: 1 application VM (D8s_v5) + 1 Spark VM (E16ds_v5); managed PostgreSQL Flexible Server, ADLS Gen2 and Key Vault |
| AKS | manifests in `deploy/aks/`: Workload Identity, Spark Connect with on-demand executors, API and frontend behind an Ingress, and one Kubernetes Job per connector run (`35-ingestor.yaml`) |

For HTTPS with a host name on a single machine: `./iniciar.sh endereco lakehouse.test` (Caddy proxy). With
`LAKE_ENV=prod` the API refuses to start if `LAKE_JWT_SECRET`, `LAKE_MASTER_KEY` or `LAKE_ADMIN_PASSWORD` are left at their defaults.

## Repository layout

```
frontend/                   React + TypeScript UI (Vite, Monaco, ECharts) + Nginx gateway (port 8080)
backend/
  api/                      api service: FastAPI (+ end-to-end tests)
  ingestor/                 ingestor service: resumable extractors (process per run; Job per run on AKS)
  orchestrator/             Dagster service (sensors, jobs, schedules)
  jupyterhub/               notebook service (JupyterHub)
  spark/                    Spark 4 + Delta + ABFS + JDBC + Kafka image and SAS provider (lake-sas/)
  libs/lakecore/            shared library: models, SQL gateway, permissions, vault, storage, connectors, landing zone
  libs/lakehouse_nb/        notebook library (sql, table, write)
deploy/                     Postgres init, HTTPS proxy and AKS manifests
docs/                       full manual and images
```

Each service has its own Dockerfile, container and README. The browser talks only to `frontend`, which serves
the UI and forwards `/api` to the `api` service.

## Tests

```bash
cd backend/libs/lakecore && pip install -e . && pytest   # gateway, connectors, landing zone, pipelines, files, auditing
cd backend/api && PYTHONPATH=../libs/lakecore pytest      # end-to-end API, Power BI, ingestion runs and security requirements
```

The tests use a local PostgreSQL (`lake/lake`) and local Spark.

## Security

- API secrets only in Key Vault; the API never returns their values and the audit trail masks sensitive fields.
- bcrypt passwords, password policy, lockout after failed attempts, TOTP MFA, Entra ID SSO and expiring personal tokens.
- Roles limit the kind of operation, `GRANT`s limit the objects, filters and masks limit rows and columns.
- Sessions with idle timeout, maximum lifetime and revocation; password changes and deactivation end all sessions.
- Browser: CSP, X-Frame-Options, COOP/CORP, Referrer-Policy, `no-store` on the API; optional forced HTTPS and HSTS.
- Connectors never call cloud metadata, link-local or localhost addresses (SSRF protection).

## Documentation

- [Full manual](docs/MANUAL.md) (Portuguese): every screen, write modes, permissions, operations and troubleshooting
  (the same content as **Help → Manual** in the platform).
- Each service's README in `backend/*/README.md` and `frontend/README.md`.
