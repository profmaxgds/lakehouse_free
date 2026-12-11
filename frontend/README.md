# Frontend

Telas da plataforma (React + TypeScript, Vite, Monaco, ECharts) e o gateway Nginx que as serve.
É o único endereço que o navegador e o Power BI usam (porta 8080):

| Caminho | Vai para |
| --- | --- |
| `/` | páginas (SPA), com os cabeçalhos de segurança calculados pela API (CSP, HSTS) |
| `/assets/` | arquivos estáticos com cache longo |
| `/api/` | serviço `api` (variável `LAKE_API_UPSTREAM`, padrão `api:8080`) |

- Código das telas: `src/` · manual (tela Ajuda): `src/manual/*.md` · gateway: `nginx/default.conf.template`
- Desenvolvimento: `npm install && npm run dev` (porta 5173; `/api` vai para `http://localhost:8080`)
- Imagem: `docker build -t lakehouse/frontend:1.0.0 .`
