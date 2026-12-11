# Serviço api

API FastAPI da plataforma: login, permissões, catálogo, editor SQL (pelo gateway SQL do `lakecore`),
conectores, pipelines, volumes, painéis, Power BI, cofres e configurações. Porta interna 8080, sem porta
publicada: chega a ela só o gateway (`frontend`) e os serviços internos.

- Código: `app/` (`main.py` e `routers/`) · dependências: `requirements.txt` + `../libs/lakecore`
- Imagem: `docker build -f api/Dockerfile -t lakehouse/api:1.0.0 ..` (contexto `backend/`)
- Rodar sozinho: `PYTHONPATH=../libs/lakecore uvicorn app.main:app --port 8080`
- Testes: `PYTHONPATH=../libs/lakecore pytest`
