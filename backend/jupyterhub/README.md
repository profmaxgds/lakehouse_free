# Serviço jupyterhub

Notebooks embutidos na plataforma: login pela sessão da plataforma, um servidor JupyterLab por pessoa,
kernel PySpark ligado ao Spark Connect e a biblioteca `lakehouse_nb` (as permissões do catálogo valem).

- Configuração: `jupyterhub_config.py` · preferências do JupyterLab: `lab-settings/overrides.json`
- Imagem: `docker build -f jupyterhub/Dockerfile -t lakehouse/jupyterhub:1.0.0 ..` (contexto `backend/`)
- Porta 8000 (no AKS, mesmo domínio em `/hub`)
