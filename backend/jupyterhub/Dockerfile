# Serviço "jupyterhub" (notebooks). Contexto de build: backend/
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends nodejs npm git && rm -rf /var/lib/apt/lists/* \
 && npm install -g configurable-http-proxy
RUN pip install --no-cache-dir "jupyterhub==5.*" jupyterlab "pyjwt>=2.8" jupyterhub-idle-culler ipykernel matplotlib plotly
COPY libs/lakehouse_nb /opt/lakehouse_nb
RUN pip install --no-cache-dir /opt/lakehouse_nb
RUN useradd -m -u 1000 jovyan && mkdir -p /srv/jupyterhub/data /srv/notebooks && chown -R jovyan /srv
COPY jupyterhub/lab-settings/overrides.json /usr/local/share/jupyter/lab/settings/overrides.json
RUN python -m ipykernel install --name python3 --display-name "Python 3 (PySpark)"
COPY jupyterhub/jupyterhub_config.py /srv/jupyterhub/jupyterhub_config.py
USER jovyan
WORKDIR /srv/jupyterhub
EXPOSE 8000
CMD ["jupyterhub", "-f", "/srv/jupyterhub/jupyterhub_config.py"]
