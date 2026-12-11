# Serviço "orchestrator" (Dagster). Contexto de build: backend/
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 DAGSTER_HOME=/opt/dagster/home
WORKDIR /opt/dagster/app
COPY libs/lakecore /opt/lakecore
RUN pip install --no-cache-dir /opt/lakecore dagster==1.9.* dagster-postgres==0.25.* dagster-webserver==1.9.* papermill ipykernel \
 && python -m ipykernel install --name python3
COPY libs/lakehouse_nb /opt/lakehouse_nb
RUN pip install --no-cache-dir /opt/lakehouse_nb
COPY orchestrator/lake_orchestrator ./lake_orchestrator
COPY orchestrator/workspace.yaml ./workspace.yaml
RUN mkdir -p $DAGSTER_HOME /srv/notebooks && chown 1000:1000 /srv/notebooks
COPY orchestrator/dagster.yaml $DAGSTER_HOME/dagster.yaml
EXPOSE 3000
CMD ["dagster-webserver", "-h", "0.0.0.0", "-p", "3000", "-w", "workspace.yaml"]
