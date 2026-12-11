# Serviço "ingestor": pool de extratores retomáveis. Contexto de build: backend/
# Na empresa, troque a imagem base pela homologada (ver inventário de homologação).
ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE}
ENV PYTHONUNBUFFERED=1
WORKDIR /opt/ingestor
COPY libs/lakecore /opt/lakecore
# psutil: vigia de memória dos extratores · kubernetes: modo um Job por execução (AKS)
RUN pip install --no-cache-dir /opt/lakecore "psutil>=5.9" "kubernetes>=29" \
 && useradd --uid 1000 --create-home lake
USER 1000
# Sem porta: só sai para as APIs, o PostgreSQL, o storage e o Spark Connect.
CMD ["python", "-m", "lakecore.ingest.worker"]
