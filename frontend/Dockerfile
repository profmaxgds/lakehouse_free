# Serviço "frontend": telas React compiladas + gateway Nginx (um endereço só para o navegador e o Power BI).
#   /            → páginas (SPA), com os cabeçalhos de segurança calculados pela API
#   /assets/     → arquivos estáticos com cache longo
#   /api/        → serviço "api"
FROM node:20-alpine AS build
WORKDIR /web
COPY package.json package-lock.json* ./
RUN npm ci || npm install
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
# endereço interno da API (no AKS: o nome do Service)
ENV LAKE_API_UPSTREAM=api:8080
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD wget -qO- http://127.0.0.1:8080/healthz >/dev/null || exit 1
