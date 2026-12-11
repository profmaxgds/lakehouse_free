# Serviço "api": API FastAPI + biblioteca lakecore (cliente Spark Connect). As telas ficam no serviço "frontend".
# Contexto de build: backend/  (docker compose: build.context=./backend, dockerfile=api/Dockerfile)
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY libs/lakecore /opt/lakecore
RUN pip install --no-cache-dir /opt/lakecore
COPY api/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY api/app ./app
RUN useradd -m lake && chown -R lake /app
USER lake
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8080/api/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "2"]
