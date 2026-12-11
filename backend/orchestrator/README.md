# Serviço orchestrator

Dagster: sensores e agendas que rodam conectores (inclusive o modo contínuo), pipelines, notebooks
agendados, alertas, manutenção das tabelas (OPTIMIZE/ZORDER/VACUUM), tabelas de sistema e retenção.

- Código: `lake_orchestrator/definitions.py` · configuração: `workspace.yaml`, `dagster.yaml`
- Imagem: `docker build -f orchestrator/Dockerfile -t lakehouse/orchestrator:1.0.0 ..` (contexto `backend/`)
- Contêineres: `dagster-webserver` (interface, porta 3000) e `dagster-daemon` (executa)
