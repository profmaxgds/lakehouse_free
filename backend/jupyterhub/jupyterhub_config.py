"""JupyterHub embutido na plataforma.

O login acontece na plataforma: a tela Notebooks pede /api/notebooks/session, que devolve um
token curto. O hub valida esse token (mesmo LAKE_JWT_SECRET) em /hub/lake-login, cria a sessão
e abre o JupyterLab do usuário dentro da tela (iframe).

Desenvolvimento (docker compose): SimpleLocalProcessSpawner, uma pasta por usuário em /srv/notebooks.
Produção (AKS): o chart Zero-to-JupyterHub usa este mesmo autenticador com KubeSpawner
(um pod por usuário, volume Azure Files). Veja deploy/aks/jupyterhub-values.yaml.
"""
import os
import time

import jwt
from jupyterhub.auth import Authenticator
from jupyterhub.handlers import BaseHandler
from tornado import web

SECRET = os.environ.get("LAKE_JWT_SECRET", "troque-este-segredo-em-producao-0123456789")
PLATFORM_URL = os.environ.get("LAKE_PUBLIC_URL", "http://localhost:8080")
# Quem pode embutir o JupyterLab (iframe da tela Notebooks). Além do endereço público, valem localhost,
# 127.0.0.1 e qualquer nome na porta 8080 (acesso pelo IP da máquina na rede). Em produção, defina
# LAKE_FRAME_ANCESTORS só com o endereço público.
FRAME_ANCESTORS = os.environ.get(
    "LAKE_FRAME_ANCESTORS",
    f"'self' {PLATFORM_URL} http://localhost:8080 http://127.0.0.1:8080 http://*:8080 https://*:443")
NOTEBOOK_ROOT = os.environ.get("LAKE_NOTEBOOK_ROOT", "/srv/notebooks")


class LakeLoginHandler(BaseHandler):
    async def get(self):
        token = self.get_argument("token", "")
        try:
            claims = jwt.decode(token, SECRET, algorithms=["HS256"])
        except jwt.PyJWTError:
            raise web.HTTPError(403, "token da plataforma inválido ou expirado; abra os notebooks pela plataforma")
        if not claims.get("aud_hub") or claims.get("typ") != "hub":
            raise web.HTTPError(403, "token não emitido para o JupyterHub")
        user = await self.auth_to_user({"name": claims["sub"], "auth_state": {"profile": claims.get("profile")}})
        self.set_login_cookie(user)
        self.redirect(self.get_next_url(user, default=self.hub.base_url + "spawn"))


class LakeAuthenticator(Authenticator):
    auto_login = True
    enable_auth_state = False

    def get_handlers(self, app):
        return [(r"/lake-login", LakeLoginHandler)]

    def login_url(self, base_url):
        return f"{PLATFORM_URL}/#/notebooks"

    async def authenticate(self, handler, data):
        return None  # só entra pelo /hub/lake-login

    def check_allowed(self, username, authentication=None):
        return True


def pre_spawn_hook(spawner):
    user = spawner.user.name
    home = os.path.join(NOTEBOOK_ROOT, user)
    os.makedirs(home, exist_ok=True)
    welcome = os.path.join(home, "Bem-vindo.ipynb")
    if not os.path.exists(welcome):
        import json
        nb = {"cells": [
            {"cell_type": "markdown", "metadata": {}, "source": ["# Notebook da plataforma Lakehouse\n",
             "Leituras e escritas passam pelo catálogo: valem suas permissões, filtros de linha e máscaras."]},
            {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
             "source": ["from lakehouse_nb import spark, sql, table, write, display, use\n", "sql('SHOW CATALOGS')"]},
            {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
             "source": ["%%lakesql\n", "SELECT 1 AS exemplo"]}],
            "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3 (PySpark)", "language": "python"}},
            "nbformat": 4, "nbformat_minor": 5}
        with open(welcome, "w") as f:
            json.dump(nb, f, indent=1)
    now = int(time.time())
    token = jwt.encode({"sub": user, "profile": "analyst", "iat": now, "exp": now + 12 * 3600, "typ": "access",
                        "src": "notebook"},
                       SECRET, algorithm="HS256")
    spawner.environment.update({
        "LAKE_TOKEN": token,
        "LAKE_API_URL": os.environ.get("LAKE_API_URL", "http://api:8080"),
        "SPARK_REMOTE": os.environ.get("SPARK_REMOTE", "sc://spark-connect:15002"),
    })
    spawner.notebook_dir = home


c = get_config()  # noqa: F821
c.JupyterHub.authenticator_class = LakeAuthenticator
c.JupyterHub.bind_url = "http://0.0.0.0:8000"
c.JupyterHub.db_url = os.environ.get("JUPYTERHUB_DB_URL", "sqlite:////srv/jupyterhub/data/jupyterhub.sqlite")
c.JupyterHub.cookie_secret_file = "/srv/jupyterhub/data/cookie_secret"
c.JupyterHub.tornado_settings = {"headers": {"Content-Security-Policy": f"frame-ancestors {FRAME_ANCESTORS}"}}
c.JupyterHub.spawner_class = os.environ.get("HUB_SPAWNER", "jupyterhub.spawner.SimpleLocalProcessSpawner")
c.Spawner.pre_spawn_hook = pre_spawn_hook
c.Spawner.default_url = "/lab"
c.Spawner.args = [
    f'--ServerApp.tornado_settings={{"headers": {{"Content-Security-Policy": "frame-ancestors {FRAME_ANCESTORS}"}}}}',
]
c.Spawner.http_timeout = 90
# servidores ociosos são encerrados (configurável na tela em Cluster > desligamento por ociosidade)
c.JupyterHub.services = [{
    "name": "idle-culler",
    "command": ["python3", "-m", "jupyterhub_idle_culler", f"--timeout={int(os.environ.get('HUB_IDLE_TIMEOUT', '1800'))}"],
}]
c.JupyterHub.load_roles = [{"name": "idle-culler", "scopes": ["list:users", "read:users:activity", "read:servers", "delete:servers"],
                            "services": ["idle-culler"]}]
# A plataforma consulta o estado e reinicia o servidor de notebook de cada pessoa (botão "Reiniciar meu servidor")
_PLATFORM_TOKEN = os.environ.get("LAKE_HUB_API_TOKEN", "")
if _PLATFORM_TOKEN:
    c.JupyterHub.services.append({"name": "lakehouse-platform", "api_token": _PLATFORM_TOKEN})
    c.JupyterHub.load_roles.append({"name": "lakehouse-platform", "services": ["lakehouse-platform"],
                                    "scopes": ["read:users", "read:servers", "admin:servers"]})
# servidor que falhou ao subir não fica preso: o próximo acesso tenta de novo
c.Spawner.start_timeout = 120
c.JupyterHub.redirect_to_server = True
