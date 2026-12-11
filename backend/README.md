# Backend

Cada pasta é um serviço com o próprio Dockerfile e o próprio contêiner. As bibliotecas em `libs/` são
compartilhadas: entram na imagem dos serviços que as usam.

| Serviço | Pasta | Contêiner(es) | Usa |
| --- | --- | --- | --- |
| API (FastAPI) | `api/` | `api` | `libs/lakecore` |
| Orquestrador (Dagster) | `orchestrator/` | `dagster-webserver`, `dagster-daemon` | `libs/lakecore`, `libs/lakehouse_nb` |
| Ingestor (extratores retomáveis) | `ingestor/` | `ingestor` (VMs) ou um Job por execução (AKS) | `libs/lakecore` |
| Notebooks (JupyterHub) | `jupyterhub/` | `jupyterhub` | `libs/lakehouse_nb` |
| Spark (Delta, ADLS, JDBC, Kafka) | `spark/` | `spark-master`, `spark-worker`, `spark-connect` | — |

| Biblioteca | Pasta | Conteúdo |
| --- | --- | --- |
| lakecore | `libs/lakecore/` | modelos (PostgreSQL), gateway SQL, permissões, cofre, storage, conectores, zona de pouso (`lakecore/ingest`), pipelines, linhagem |
| lakehouse_nb | `libs/lakehouse_nb/` | funções `sql()`, `table()`, `write()` usadas nos notebooks e pelo orquestrador |

Os serviços conversam pela rede interna: a API e o orquestrador mandam consultas ao Spark Connect
(`sc://spark-connect:15002`); notebooks e orquestrador chamam a API em `http://api:8080`. O navegador
nunca fala direto com a API: passa pelo serviço `frontend` (pasta `../frontend`), que encaminha `/api`.

**Build**: o contexto é esta pasta (`docker compose` já faz isso). Exemplo manual:

```bash
docker build -f api/Dockerfile -t lakehouse/api:1.0.0 .
docker build -f orchestrator/Dockerfile -t lakehouse/orchestrator:1.0.0 .
docker build -f ingestor/Dockerfile -t lakehouse/ingestor:1.0.0 .
docker build -f jupyterhub/Dockerfile -t lakehouse/jupyterhub:1.0.0 .
docker build -t lakehouse/spark:4.0.1 spark
```

**Testes**:

```bash
cd libs/lakecore && pip install -e . && pytest     # núcleo: gateway, conectores, pipelines, arquivos, linhagem…
cd api && PYTHONPATH=../libs/lakecore pytest        # API ponta a ponta
```
