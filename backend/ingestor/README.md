# Serviço ingestor

Executa a fila de conectores. Cada execução roda isolada (um processo filho por execução nas VMs ou
um Job do Kubernetes por execução no AKS) e segue o fluxo da zona de pouso:

1. **Extrator**: chama a API e salva cada página no storage como NDJSON comprimido
   (`_landing/connector_<id>/run_<execução>/<endpoint>/page-000001.json.gz`); depois de cada página,
   grava no PostgreSQL o ponto de continuação (`ingest_streams`) e o manifesto (`ingest_pages`).
2. **Carregador Spark**: lê as páginas em paralelo e grava na Delta em lotes grandes
   (`load_batch_mb`, padrão 1 GB). Em substituir/foto do dia, grava tudo no fim, num commit só.
3. **Falhas**: novas tentativas automáticas (1, 5, 15 min) continuam da última página salva,
   sem chamar a API de novo e sem duplicar linhas.

| Variável | Padrão | Para quê |
|---|---|---|
| `LAKE_INGEST_SLOTS` | 4 | execuções ao mesmo tempo neste contêiner |
| `LAKE_INGEST_MEMORY_MB` | 6144 | memória total que os extratores deste contêiner podem reservar |
| `LAKE_INGEST_LAUNCHER` | `process` | `process` (VMs) ou `k8s` (um Job por execução) |
| `LAKE_INGEST_IMAGE` | `lakehouse/ingestor:latest` | imagem dos Jobs (modo `k8s`) |
| `LAKE_INGEST_NAMESPACE` | `lakehouse` | namespace dos Jobs (modo `k8s`) |
| `LAKE_INGEST_SERVICE_ACCOUNT` | `lakehouse` | conta de serviço dos Jobs (identidade de carga de trabalho) |
| `LAKE_INGEST_ENV_SECRET` | `lakehouse-env` | Secret com as variáveis (banco, Spark) para os Jobs |

O que é por conector (memória, CPU, tamanho do lote, execuções simultâneas da ferramenta, dias de
retenção, tentativas) fica na tela do conector, aba **Execução**.

- Imagem: `docker build -f ingestor/Dockerfile -t lakehouse/ingestor:1.0.0 .` (contexto `backend/`)
- Mais de um contêiner ingestor pode rodar ao mesmo tempo: a fila usa `FOR UPDATE SKIP LOCKED`.
- Ao parar (SIGTERM), não pega execuções novas e espera as em andamento terminarem.
- Com `LAKE_INGEST_EXECUTOR=pool` (padrão) o Dagster só agenda; com `dagster`, volta ao modo antigo
  (e este serviço não deve rodar).
