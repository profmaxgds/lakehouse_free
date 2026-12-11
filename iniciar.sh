#!/usr/bin/env bash
# Lakehouse — iniciar no Mac (OrbStack ou Docker Desktop) e no Linux.
# Uso: ./iniciar.sh [iniciar|parar|reiniciar|status|logs [serviço]|atualizar|resetar|endereco <nome>|endereco remover]
set -euo pipefail
cd "$(dirname "$0")"

URL="http://localhost:8080"
CMD="${1:-iniciar}"
VERDE=$'\e[32m'; AMARELO=$'\e[33m'; VERMELHO=$'\e[31m'; NEGRITO=$'\e[1m'; FIM=$'\e[0m'
info()  { echo "${VERDE}▸${FIM} $*"; }
aviso() { echo "${AMARELO}!${FIM} $*"; }
erro()  { echo "${VERMELHO}✗ $*${FIM}" >&2; exit 1; }

# ---------------------------------------------------------------- pré-requisitos
command -v docker >/dev/null 2>&1 || erro "Docker não encontrado. Instale o OrbStack (https://orbstack.dev) ou o Docker Desktop."
docker info >/dev/null 2>&1 || erro "O Docker não está rodando. Abra o OrbStack/Docker Desktop e rode de novo."
if docker compose version >/dev/null 2>&1; then DC=(docker compose); elif command -v docker-compose >/dev/null 2>&1; then DC=(docker-compose); else
  erro "docker compose não encontrado. Atualize o Docker."; fi

rand_hex() { if command -v openssl >/dev/null 2>&1; then openssl rand -hex 32; else python3 -c "import secrets;print(secrets.token_hex(32))"; fi; }
rand_fernet() { if command -v openssl >/dev/null 2>&1; then openssl rand -base64 32 | tr '+/' '-_' | tr -d '\n'; else
  python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"; fi; }
set_env() { # set_env CHAVE VALOR  (portável entre o sed do Mac e do Linux)
  local tmp; tmp="$(mktemp)"
  awk -v k="$1" -v v="$2" 'BEGIN{FS=OFS="="} $1==k{print k"="v; f=1; next} {print} END{if(!f) print k"="v}' .env > "$tmp" && mv "$tmp" .env
}

preparar_env() {
  if [ ! -f .env ]; then
    cp .env.example .env
    set_env LAKE_JWT_SECRET "$(rand_hex)"
    set_env LAKE_MASTER_KEY "$(rand_fernet)"
    info "Arquivo .env criado com segredos novos (guarde uma cópia: sem a LAKE_MASTER_KEY o cofre local não abre)."
  fi
  grep -q '^LAKE_JWT_SECRET=..' .env || set_env LAKE_JWT_SECRET "$(rand_hex)"
  grep -q '^LAKE_MASTER_KEY=..' .env || set_env LAKE_MASTER_KEY "$(rand_fernet)"
  grep -q '^LAKE_HUB_API_TOKEN=..' .env || set_env LAKE_HUB_API_TOKEN "$(rand_hex)"
}

checar_recursos() {
  local mem; mem=$(docker info --format '{{.MemTotal}}' 2>/dev/null || echo 0)
  if [ "${mem:-0}" -gt 0 ] && [ "$mem" -lt 8000000000 ]; then
    aviso "O Docker tem $((mem/1024/1024/1024)) GB de memória. Recomendado: 12 GB (ajuste no OrbStack/Docker Desktop) ou reduza SPARK_WORKERS no .env."
  fi
}

esperar() {
  info "Aguardando a plataforma responder em $URL (o primeiro build pode levar de 10 a 20 minutos)…"
  local t=0
  until curl -fsS "$URL/api/health" >/dev/null 2>&1; do
    sleep 5; t=$((t+5)); printf "."
    if [ $t -ge 1500 ]; then echo; erro "A plataforma não respondeu. Veja: ./iniciar.sh logs api frontend"; fi
  done
  echo
  # o JupyterHub sobe depois da plataforma; sem ele a tela Notebooks mostra "conexão recusada"
  local hub; hub=$(grep '^LAKE_JUPYTERHUB_URL=' .env 2>/dev/null | cut -d= -f2-); hub="${hub:-http://localhost:8000}"
  case "$hub" in http://localhost*|http://127.0.0.1*) ;; *) hub="http://localhost:8000" ;; esac
  info "Aguardando os notebooks (JupyterHub) em $hub…"
  t=0
  until curl -fsS "$hub/hub/health" >/dev/null 2>&1; do
    sleep 3; t=$((t+3)); printf "."
    if [ $t -ge 180 ]; then
      echo; aviso "O JupyterHub não respondeu em $hub. A plataforma funciona, mas os notebooks não."
      aviso "Veja: ./iniciar.sh logs jupyterhub   e   docker compose ps jupyterhub (deve mostrar 0.0.0.0:8000->8000)"
      return 0
    fi
  done
  echo
}

# endereço público configurado (./iniciar.sh endereco) ou localhost
publico() { local p; p=$(grep '^LAKE_PUBLIC_URL=' .env 2>/dev/null | cut -d= -f2-); echo "${p:-$URL}"; }

abrir() {
  local alvo; alvo="$(publico)"
  case "$(uname -s)" in
    Darwin) open "$alvo" ;;
    *) command -v xdg-open >/dev/null 2>&1 && xdg-open "$alvo" >/dev/null 2>&1 || true ;;
  esac
}

case "$CMD" in
  iniciar|start|up)
    preparar_env; checar_recursos
    info "Construindo e subindo os serviços…"
    "${DC[@]}" up -d --build --remove-orphans
    esperar
    echo
    echo "${NEGRITO}Lakehouse no ar${FIM}"
    echo "  Plataforma  $(publico)   (usuário: $(grep '^LAKE_ADMIN_USER=' .env | cut -d= -f2-)  senha: a do .env, padrão Admin@12345)"
    echo "  Dagster     http://localhost:3000"
    echo "  Spark UI    http://localhost:8081"
    echo "  Dica: Configurações > Dados de exemplo gera um ambiente simulado completo."
    abrir ;;
  parar|stop|down)
    "${DC[@]}" down; info "Serviços parados (os dados continuam nos volumes)." ;;
  reiniciar|restart)
    "${DC[@]}" restart; esperar; abrir ;;
  status|ps)
    "${DC[@]}" ps ;;
  logs)
    shift || true; "${DC[@]}" logs -f --tail=200 "$@" ;;
  atualizar|update)
    preparar_env; "${DC[@]}" up -d --build --remove-orphans; esperar; info "Atualizado." ;;
  endereco|endereço|address)
    preparar_env
    NOME="${2:-}"
    if [ -z "$NOME" ]; then
      echo "Uso: ./iniciar.sh endereco <nome>     ex.: ./iniciar.sh endereco lakehouse.test"
      echo "     ./iniciar.sh endereco remover    volta para http://localhost:8080"
      echo "Endereço atual: $(publico)"; exit 1
    fi
    if [ "$NOME" = "remover" ] || [ "$NOME" = "localhost" ]; then
      set_env LAKE_PUBLIC_URL "http://localhost:8080"; set_env LAKE_JUPYTERHUB_URL "http://localhost:8000"
      set_env COMPOSE_PROFILES ""; set_env LAKE_HTTP_BIND "0.0.0.0"; set_env LAKE_TRUSTED_PROXIES "0"
      "${DC[@]}" --profile https stop proxy >/dev/null 2>&1 || true
      "${DC[@]}" --profile https rm -f proxy >/dev/null 2>&1 || true
      "${DC[@]}" up -d --remove-orphans; esperar
      info "Endereço voltou para http://localhost:8080."
      aviso "Se você informou um endereço em Configurações > Endereço de acesso, apague-o lá também."
      exit 0
    fi
    NOME="$(echo "$NOME" | tr 'A-Z' 'a-z' | sed -E 's#^https?://##; s#/.*$##')"
    echo "$NOME" | grep -Eq '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$' \
      || erro "Nome inválido: use algo como lakehouse.test ou lakehouse.empresa.com.br"
    case "$NOME" in *.local) aviso "Nomes .local são resolvidos pelo Bonjour no Mac e podem ficar lentos; prefira .test ou o domínio da empresa." ;; esac
    if [ -f certs/certificado.pem ] && [ -f certs/chave.pem ]; then CONF="Caddyfile.certificado"; info "Usando o certificado da empresa (certs/)."; else CONF="Caddyfile"; fi
    set_env LAKE_HOSTNAME "$NOME"; set_env LAKE_PROXY_CONF "$CONF"
    set_env LAKE_PUBLIC_URL "https://$NOME"; set_env LAKE_JUPYTERHUB_URL "https://$NOME:8443"
    set_env COMPOSE_PROFILES "https"; set_env LAKE_HTTP_BIND "127.0.0.1"; set_env LAKE_TRUSTED_PROXIES "1"
    info "Subindo o proxy HTTPS para https://$NOME …"
    "${DC[@]}" up -d --remove-orphans
    esperar
    if ! grep -Eq "^[^#]*[[:space:]]$NOME([[:space:]]|\$)" /etc/hosts 2>/dev/null; then
      echo
      aviso "O nome ainda não aponta para esta máquina. É preciso a linha:  127.0.0.1 $NOME  no arquivo /etc/hosts"
      read -r -p "Adicionar agora? (pede a senha do computador) [s/N] " r
      if [ "$r" = "s" ] || [ "$r" = "S" ]; then echo "127.0.0.1 $NOME" | sudo tee -a /etc/hosts >/dev/null && info "Linha adicionada."; fi
    fi
    if [ "$CONF" = "Caddyfile" ]; then
      sleep 3
      if "${DC[@]}" cp proxy:/data/caddy/pki/authorities/local/root.crt ./lakehouse-ca.crt >/dev/null 2>&1; then
        echo
        info "Certificado da autoridade local salvo em lakehouse-ca.crt. Para o navegador confiar em https://$NOME:"
        case "$(uname -s)" in
          Darwin) echo "   sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain lakehouse-ca.crt" ;;
          *) echo "   sudo cp lakehouse-ca.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates" ;;
        esac
        echo "   (sem isso o navegador mostra um aviso de certificado; dá para continuar mesmo assim em testes)"
      fi
    fi
    echo
    echo "${NEGRITO}Pronto:${FIM} https://$NOME   (notebooks em https://$NOME:8443)"
    echo "  Outras máquinas da rede: apontem $NOME para o IP deste computador (DNS ou arquivo hosts)."
    echo "  Depois, em Configurações > Endereço de acesso, ligue as proteções (aceitar só endereços autorizados, HTTPS)."
    ;;
  resetar|reset)
    read -r -p "Isso APAGA banco, tabelas e notebooks locais. Digite APAGAR para confirmar: " ok
    [ "$ok" = "APAGAR" ] || erro "Cancelado."
    "${DC[@]}" down -v; info "Ambiente zerado. Rode ./iniciar.sh para começar de novo." ;;
  *)
    echo "Uso: ./iniciar.sh [iniciar|parar|reiniciar|status|logs [serviço]|atualizar|resetar|endereco <nome>]"; exit 1 ;;
esac
