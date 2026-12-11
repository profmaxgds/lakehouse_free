"""Serviço ingestor: pool de extratores que executa a fila de conectores.

- Pega execuções na fila com `SELECT … FOR UPDATE SKIP LOCKED` (vários ingestores sem pegar a mesma).
- Respeita o limite por ferramenta (max_concurrent, ex.: no máximo 2 Qualys ao mesmo tempo) e o
  orçamento de memória do contêiner (LAKE_INGEST_MEMORY_MB).
- Cada execução roda isolada: processo filho (VMs) ou Job do Kubernetes (AKS, LAKE_INGEST_LAUNCHER=k8s).
- Vigia de memória: o filho que passar do memory_mb do conector é parado e retomado do checkpoint.
- Execuções de um ingestor que caiu (sem batimento) voltam para a fila e continuam do checkpoint.
- Limpeza por retenção das páginas brutas a cada hora.
"""
from __future__ import annotations

import logging
import os
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal
from ..models import Connector, ConnectorRun
from .config import RETRY_BACKOFF_S, execution, tool_key

log = logging.getLogger("lakehouse.ingestor")
STALE_S = 120          # sem batimento por mais que isso = o ingestor dono caiu
HEARTBEAT_S = 15
CANCEL_GRACE_S = 120   # cancelamento pedido e o filho não parou: encerra à força
CLEANUP_EVERY_S = 3600
# variáveis (não secretas) que o despachante repassa aos Jobs; as secretas vêm do Secret lakehouse-env
PASS_ENV = ("LAKE_ENV", "LAKE_SPARK_MODE", "LAKE_SPARK_REMOTE", "LAKE_TABLE_FORMAT", "LAKE_TZ", "AZURE_CLIENT_ID",
            "AZURE_TENANT_ID")


def now() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------------- lançadores
class ProcessLauncher:
    """Um processo filho por execução (VMs / docker compose)."""

    kind = "process"

    def start(self, run: ConnectorRun, conn: Connector, exe: dict[str, Any]) -> Any:
        env = dict(os.environ)
        return subprocess.Popen([sys.executable, "-m", "lakecore.ingest.child", str(run.id)], env=env,
                                start_new_session=True)

    def poll(self, h: Any) -> int | None:
        return h.poll()

    def rss_mb(self, h: Any) -> float:
        try:
            import psutil
            p = psutil.Process(h.pid)
            procs = [p] + p.children(recursive=True)
            return sum(x.memory_info().rss for x in procs if x.is_running()) / 1048576
        except Exception:  # noqa: BLE001 — processo acabou de sair
            return 0.0

    def kill(self, h: Any) -> None:
        try:
            os.killpg(h.pid, signal.SIGTERM)
            try:
                h.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(h.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def oom(self, h: Any) -> bool:
        return h.returncode in (-9, 137)


class K8sJobLauncher:
    """Um Job do Kubernetes por execução, com requests/limits de CPU e memória do conector (AKS)."""

    kind = "k8s"

    def __init__(self, api=None, core=None):
        if api is None:
            from kubernetes import client, config as kconfig
            try:
                kconfig.load_incluster_config()
            except Exception:  # noqa: BLE001 — fora do cluster (dev): usa o kubeconfig
                kconfig.load_kube_config()
            api, core = client.BatchV1Api(), client.CoreV1Api()
        self.api, self.core = api, core
        s = get_settings()
        self.ns, self.image = s.ingest_namespace, s.ingest_image

    def manifest(self, run: ConnectorRun, conn: Connector, exe: dict[str, Any]) -> dict[str, Any]:
        mem = f"{int(exe['memory_mb'])}Mi"
        cpu = str(exe["cpus"])
        name = f"lake-ingest-{run.id}-{run.attempt or 0}"
        env_from = [{"secretRef": {"name": os.getenv("LAKE_INGEST_ENV_SECRET", "lakehouse-env")}}]
        return {
            "apiVersion": "batch/v1", "kind": "Job",
            "metadata": {"name": name, "namespace": self.ns,
                         "labels": {"app": "lakehouse-ingest", "lake/run": str(run.id), "lake/connector": str(conn.id)}},
            "spec": {
                "backoffLimit": 0, "ttlSecondsAfterFinished": 3600,
                "template": {
                    "metadata": {"labels": {"app": "lakehouse-ingest", "lake/run": str(run.id),
                                            "azure.workload.identity/use": "true"}},
                    "spec": {
                        "restartPolicy": "Never",
                        "serviceAccountName": os.getenv("LAKE_INGEST_SERVICE_ACCOUNT", "lakehouse"),
                        "containers": [{
                            "name": "extrator", "image": self.image,
                            "command": ["python", "-m", "lakecore.ingest.child", str(run.id)],
                            "envFrom": env_from,
                            "env": [{"name": k, "value": os.environ[k]} for k in PASS_ENV if os.environ.get(k)],
                            "resources": {"requests": {"memory": mem, "cpu": cpu}, "limits": {"memory": mem, "cpu": cpu}},
                        }],
                    },
                },
            },
        }

    def start(self, run: ConnectorRun, conn: Connector, exe: dict[str, Any]) -> Any:
        body = self.manifest(run, conn, exe)
        self.api.create_namespaced_job(self.ns, body)
        return {"name": body["metadata"]["name"], "run": run.id, "reason": None}

    def poll(self, h: Any) -> int | None:
        job = self.api.read_namespaced_job_status(h["name"], self.ns)
        st = job.status
        if st.succeeded:
            return 0
        if st.failed:
            h["reason"] = self._reason(h)
            return 137 if h["reason"] == "OOMKilled" else 1
        return None

    def _reason(self, h: Any) -> str | None:
        try:
            pods = self.core.list_namespaced_pod(self.ns, label_selector=f"job-name={h['name']}").items
            for p in pods:
                for cs in p.status.container_statuses or []:
                    t = cs.state.terminated
                    if t is not None:
                        return t.reason
        except Exception:  # noqa: BLE001
            return None
        return None

    def rss_mb(self, h: Any) -> float:
        return 0.0  # o próprio Kubernetes aplica o limite de memória (OOMKilled)

    def kill(self, h: Any) -> None:
        try:
            self.api.delete_namespaced_job(h["name"], self.ns, propagation_policy="Background")
        except Exception:  # noqa: BLE001 — já não existe
            pass

    def oom(self, h: Any) -> bool:
        return h.get("reason") == "OOMKilled"


# ----------------------------------------------------------------------------- pool
@dataclass
class Slot:
    run_id: int
    connector_id: int
    handle: Any
    memory_mb: int
    started: float = field(default_factory=time.monotonic)
    cancel_seen: float | None = None


class Pool:
    def __init__(self, *, name: str | None = None, slots: int | None = None, memory_mb: int | None = None,
                 launcher=None, session_factory=SessionLocal):
        s = get_settings()
        self.name = name or f"{socket.gethostname()}:{os.getpid()}"
        self.slots = slots or s.ingest_slots
        self.memory_mb = memory_mb or s.ingest_memory_mb
        self.launcher = launcher or (K8sJobLauncher() if s.ingest_launcher == "k8s" else ProcessLauncher())
        self.Session = session_factory
        self.active: dict[int, Slot] = {}
        self.last_beat = 0.0
        self.last_cleanup = 0.0
        self.stopping = False

    # ------------------------------------------------------------------ fila
    def _budget_ok(self, exe: dict[str, Any]) -> bool:
        if self.launcher.kind == "k8s":
            return True  # quem reserva memória é o cluster
        used = sum(s.memory_mb for s in self.active.values())
        return not self.active or used + int(exe["memory_mb"]) <= self.memory_mb

    def claim(self) -> list[tuple[ConnectorRun, Connector]]:
        """Pega execuções na fila respeitando vagas, limite por ferramenta e memória. Uma transação por vez."""
        got: list[tuple[int, int]] = []
        with self.Session() as db:
            while len(self.active) + len(got) < self.slots:
                cand = db.execute(
                    select(ConnectorRun).where(ConnectorRun.status == "queued",
                                               (ConnectorRun.not_before.is_(None)) | (ConnectorRun.not_before <= now()))
                    .order_by(ConnectorRun.created_at).with_for_update(skip_locked=True).limit(20)
                ).scalars().all()
                picked = None
                for run in cand:
                    conn = db.get(Connector, run.connector_id)
                    if conn is None:
                        continue
                    exe = execution(conn)
                    if not self._budget_ok(exe):
                        continue
                    key = tool_key(conn)
                    # serializa a contagem por ferramenta entre ingestores
                    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": key})
                    running = db.execute(
                        select(func.count()).select_from(ConnectorRun).join(Connector, Connector.id == ConnectorRun.connector_id)
                        .where(ConnectorRun.status == "running",
                               (Connector.template == conn.template) if conn.template else (Connector.id == conn.id))
                    ).scalar() or 0
                    if running >= int(exe["max_concurrent"]):
                        continue
                    picked = (run, conn, exe)
                    break
                if picked is None:
                    db.rollback()
                    break
                run, conn, exe = picked
                run.status, run.worker, run.heartbeat_at = "running", self.name, now()
                db.commit()
                got.append((run.id, conn.id))
                self.active[run.id] = Slot(run.id, conn.id, None, int(exe["memory_mb"]))  # reserva a vaga
        out = []
        with self.Session() as db:
            for rid, cid in got:
                out.append((db.get(ConnectorRun, rid), db.get(Connector, cid)))
            db.expunge_all()
        return out

    def launch(self) -> int:
        n = 0
        for run, conn in self.claim():
            exe = execution(conn)
            try:
                h = self.launcher.start(run, conn, exe)
            except Exception as e:  # noqa: BLE001 — devolve para a fila
                log.exception("não foi possível iniciar a execução %s", run.id)
                self.active.pop(run.id, None)
                with self.Session() as db:
                    r = db.get(ConnectorRun, run.id)
                    r.status, r.worker = "queued", None
                    r.not_before = now() + timedelta(seconds=60)
                    r.log = (r.log or "") + f"\nnão foi possível iniciar o extrator: {e}; nova tentativa em 1 min"
                    db.commit()
                continue
            self.active[run.id].handle = h
            log.info("execução %s (%s) iniciada [%s, %s MB]", run.id, conn.name, self.launcher.kind, exe["memory_mb"])
            n += 1
        return n

    # ------------------------------------------------------------------ acompanhamento
    def _finish_abnormal(self, slot: Slot, reason: str) -> None:
        """O filho morreu sem fechar a execução (memória, queda): agenda nova tentativa do checkpoint."""
        with self.Session() as db:
            run = db.get(ConnectorRun, slot.run_id)
            if run is None or run.status != "running":
                return
            conn = db.get(Connector, run.connector_id)
            exe = execution(conn) if conn else {"max_attempts": 1}
            run.log = (run.log or "") + f"\n{now().strftime('%H:%M:%S')} {reason}"
            run.worker = None
            if run.control == "cancel":
                run.status, run.control, run.finished_at = "cancelled", None, now()
                run.log += "\ncancelado (o que foi carregado é desfeito antes da próxima execução)"
            elif (run.attempt or 0) + 1 < int(exe["max_attempts"]):
                wait = RETRY_BACKOFF_S[min(run.attempt or 0, len(RETRY_BACKOFF_S) - 1)]
                run.attempt = (run.attempt or 0) + 1
                run.status, run.trigger = "queued", "retry"
                run.not_before = now() + timedelta(seconds=wait)
                run.log += f"\nnova tentativa automática em {max(wait // 60, 1)} min, a partir do checkpoint"
            else:
                run.status, run.error, run.finished_at = "failed", reason, now()
            db.commit()

    def monitor(self) -> None:
        for rid, slot in list(self.active.items()):
            if slot.handle is None:
                continue
            code = self.launcher.poll(slot.handle)
            if code is not None:
                self.active.pop(rid)
                if self.launcher.oom(slot.handle):
                    self._finish_abnormal(slot, f"o extrator passou do limite de memória ({slot.memory_mb} MB) e foi parado")
                elif code != 0:
                    self._finish_abnormal(slot, f"o extrator terminou com erro (código {code})")
                continue
            rss = self.launcher.rss_mb(slot.handle)
            if rss and rss > slot.memory_mb:
                log.warning("execução %s usando %.0f MB (limite %s MB): parando", rid, rss, slot.memory_mb)
                self.launcher.kill(slot.handle)
                self.active.pop(rid)
                self._finish_abnormal(slot, f"o extrator passou do limite de memória ({rss:.0f} de {slot.memory_mb} MB) e foi parado")
                continue
            with self.Session() as db:
                ctl = db.execute(select(ConnectorRun.control).where(ConnectorRun.id == rid)).scalar()
            if ctl == "cancel":
                slot.cancel_seen = slot.cancel_seen or time.monotonic()
                if time.monotonic() - slot.cancel_seen > CANCEL_GRACE_S:
                    self.launcher.kill(slot.handle)
                    self.active.pop(rid)
                    self._finish_abnormal(slot, "o extrator não parou a tempo e foi encerrado à força")

    def heartbeat(self) -> None:
        if time.monotonic() - self.last_beat < HEARTBEAT_S:
            return
        self.last_beat = time.monotonic()
        with self.Session() as db:
            ids = [rid for rid, s in self.active.items() if s.handle is not None]
            if ids:
                db.query(ConnectorRun).filter(ConnectorRun.id.in_(ids), ConnectorRun.status == "running") \
                    .update({ConnectorRun.heartbeat_at: now()}, synchronize_session=False)
            # execuções de ingestores que caíram: voltam para a fila e continuam do checkpoint
            stale = db.execute(select(ConnectorRun).where(
                ConnectorRun.status == "running",
                (ConnectorRun.heartbeat_at.is_(None)) | (ConnectorRun.heartbeat_at < now() - timedelta(seconds=STALE_S)),
                ConnectorRun.id.not_in(ids or [0]))).scalars().all()
            for r in stale:
                r.status, r.worker, r.not_before = "queued", None, None
                r.log = (r.log or "") + "\no extrator que estava com esta execução parou de responder; volta para a fila e continua do checkpoint"
                log.warning("execução %s sem batimento: devolvida à fila", r.id)
            db.commit()

    def startup(self) -> None:
        """Ao subir: o que estava comigo (antes de reiniciar) volta para a fila."""
        with self.Session() as db:
            for r in db.execute(select(ConnectorRun).where(ConnectorRun.status == "running",
                                                           ConnectorRun.worker == self.name)).scalars():
                r.status, r.worker = "queued", None
            db.commit()

    def cleanup(self) -> None:
        if time.monotonic() - self.last_cleanup < CLEANUP_EVERY_S:
            return
        self.last_cleanup = time.monotonic()
        from .landing import cleanup
        try:
            with self.Session() as db:
                res = cleanup(db, log=log.info)
            if res["runs"]:
                log.info("retenção: %s execução(ões), %s página(s) apagadas", res["runs"], res["pages"])
        except Exception:  # noqa: BLE001
            log.exception("falha na limpeza por retenção")

    def tick(self) -> None:
        self.monitor()
        self.heartbeat()
        if not self.stopping:
            self.launch()
        self.cleanup()

    def run_forever(self, interval: float = 2.0) -> None:
        def stop(*_):
            self.stopping = True
            log.info("parando: não pega novas execuções; as em andamento continuam até terminar")
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        self.startup()
        log.info("ingestor %s: %s vaga(s), %s MB, lançador %s", self.name, self.slots, self.memory_mb, self.launcher.kind)
        while True:
            self.tick()
            if self.stopping and not self.active:
                return
            time.sleep(interval)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from ..bootstrap import init_db
    init_db()
    Pool().run_forever()


if __name__ == "__main__":
    main()
