"""Orquestração com Dagster.

- connector_sensor: agenda conectores pelo cron cadastrado na tela e executa os pedidos "Executar agora".
- alerts_sensor: avalia alertas e avisa no Teams / e-mail quando o estado muda.
- notebooks_sensor: roda notebooks agendados com papermill.
- saved_queries_sensor: materializa consultas salvas agendadas em tabelas (ex.: gold).
- maintenance (diário): OPTIMIZE + VACUUM nas tabelas Delta.
- audit_export (de hora em hora): copia a auditoria do Postgres para Delta (system.audit.events).
- retention (diário): aplica a política de retenção configurada na tela.
"""

import json
import os
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import httpx
from croniter import croniter
from dagster import (Config, DefaultScheduleStatus, DefaultSensorStatus, Definitions, Failure, RunRequest, SkipReason,
                     job, op, schedule, sensor)
from sqlalchemy import delete, select

from lakecore import audit
from lakecore.bootstrap import init_db
from lakecore.catalog import ensure_table
from lakecore.config import get_settings
from lakecore.connectors import runner
from lakecore.db import SessionLocal, session_scope
from lakecore.executor import run_sql
from lakecore.models import (Alert, AuditEvent, Connector, ConnectorRun, Credential, NotebookJob, QueryHistory,
                             SavedQuery, Setting, Table, User)
from lakecore.permissions import Principal
from lakecore.security import create_access_token
from lakecore.spark import get_spark
from lakecore.vault import read_credential

TZ = ZoneInfo(os.getenv("LAKE_TZ", "America/Sao_Paulo"))
NOTEBOOK_ROOT = os.getenv("LAKE_NOTEBOOK_ROOT", "/srv/notebooks")

init_db()


def _due(cron: str, last: datetime | None, created: datetime | None) -> bool:
    now = datetime.now(TZ)
    base = (last or created or now - timedelta(days=1)).astimezone(TZ)
    from lakecore.conventions import normalize_cron
    return croniter(normalize_cron(cron), base).get_next(datetime) <= now


def _principal(db, username: str) -> Principal:
    u = db.execute(select(User).where(User.username == username)).scalar()
    if u is None or not u.is_active:
        raise Failure(f"usuário {username} inativo ou inexistente")
    return Principal.from_user(u, ip="orchestrator")


# ----------------------------------------------------------------------------- conectores
class ConnectorRunConfig(Config):
    run_id: int


@op
def run_connector_op(context, config: ConnectorRunConfig):
    db = SessionLocal()
    try:
        run = runner.run_connector(db, config.run_id)
        context.log.info(run.log or "")
        if run.status != "success":
            raise Failure(description=run.error or "falha no conector")
        return {"rows": run.rows, "pages": run.pages}
    finally:
        db.close()


@job(tags={"kind": "connector"})
def connector_job():
    run_connector_op()


@sensor(job=connector_job, minimum_interval_seconds=30, default_status=DefaultSensorStatus.RUNNING)
def connector_sensor(context):
    with session_scope() as db:
        for c in db.execute(select(Connector).where(Connector.enabled.is_(True), Connector.schedule_cron.isnot(None))).scalars():
            if c.schedule_cron and _due(c.schedule_cron, c.last_scheduled_at, c.created_at):
                runner.queue_run(db, c, trigger="schedule", requested_by="scheduler")
                c.last_scheduled_at = datetime.now(timezone.utc)
        # modo contínuo (arquivos e eventos): enfileira de novo assim que a execução anterior termina
        for c in db.execute(select(Connector).where(Connector.enabled.is_(True), Connector.kind.in_(("files", "events")))).scalars():
            if not (c.config or {}).get("continuous"):
                continue
            busy = db.execute(select(ConnectorRun.id).where(ConnectorRun.connector_id == c.id,
                                                            ConnectorRun.status.in_(("queued", "running", "paused")))).first()
            if not busy:
                runner.queue_run(db, c, trigger="continuous", requested_by="scheduler")
        if get_settings().ingest_executor == "pool":
            # o serviço ingestor executa a fila (extrator retomável, limites por ferramenta); aqui só se agenda
            return SkipReason("agendamento feito; execução pelo serviço ingestor")
        queued = list(db.execute(select(ConnectorRun.id, ConnectorRun.attempt).where(
            ConnectorRun.status == "queued",
            (ConnectorRun.not_before.is_(None)) | (ConnectorRun.not_before <= datetime.now(timezone.utc)))).all())
    if not queued:
        return SkipReason("nenhuma execução na fila")
    for rid, attempt in queued:
        # a chave inclui a tentativa: cada retomada do checkpoint vira um disparo novo, sem duplicar
        yield RunRequest(run_key=f"connector-run-{rid}-{attempt or 0}",
                         run_config={"ops": {"run_connector_op": {"config": {"run_id": rid}}}})


# ----------------------------------------------------------------------------- pipelines declarativos
class PipelineRunConfig(Config):
    run_id: int


@op
def run_pipeline_op(context, config: PipelineRunConfig):
    from lakecore import pipelines
    db = SessionLocal()
    try:
        run = pipelines.run_pipeline(db, config.run_id)
        context.log.info(run.log or "")
        if run.status == "failed":
            raise Failure(description=run.error or "falha no pipeline")
        return {"status": run.status}
    finally:
        db.close()


@job(tags={"kind": "pipeline"})
def pipeline_job():
    run_pipeline_op()


@sensor(job=pipeline_job, minimum_interval_seconds=30, default_status=DefaultSensorStatus.RUNNING)
def pipelines_sensor(context):
    """Agenda (cron), gatilho por conector (roda quando a fonte termina) e fila do botão Executar."""
    from lakecore import pipelines
    from lakecore.models import Pipeline, PipelineRun
    with session_scope() as db:
        for pl in db.execute(select(Pipeline).where(Pipeline.enabled.is_(True), Pipeline.schedule_cron.isnot(None))).scalars():
            if _due(pl.schedule_cron, pl.last_scheduled_at, pl.created_at):
                pipelines.queue(db, pl, trigger="schedule", requested_by="scheduler")
                pl.last_scheduled_at = datetime.now(timezone.utc)
        for pl in pipelines.due_by_connectors(db):
            pipelines.queue(db, pl, trigger="connector", requested_by="scheduler")
        queued = list(db.execute(select(PipelineRun.id).where(PipelineRun.status == "queued")).scalars())
    if not queued:
        return SkipReason("nenhum pipeline na fila")
    for rid in queued:
        yield RunRequest(run_key=f"pipeline-run-{rid}", run_config={"ops": {"run_pipeline_op": {"config": {"run_id": rid}}}})


# ----------------------------------------------------------------------------- alertas
def _notify(db, alert: Alert, value: float) -> None:
    notif = (db.get(Setting, "notifications").value if db.get(Setting, "notifications") else {})
    text = f"🔔 Alerta '{alert.name}': valor {value} {alert.operator} {alert.threshold}"
    if alert.channel == "teams":
        url = alert.target
        if not url and notif.get("teams_webhook_credential_id"):
            cred = db.get(Credential, notif["teams_webhook_credential_id"])
            url = read_credential(db, cred).get("value")
        if url:
            httpx.post(url, json={"text": text}, timeout=15)
    elif alert.channel == "email" and alert.target and notif.get("smtp_host"):
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = f"[Lakehouse] {alert.name}", notif.get("smtp_from"), alert.target
        msg.set_content(text)
        with smtplib.SMTP(notif["smtp_host"], int(notif.get("smtp_port", 587)), timeout=20) as s:
            s.starttls()
            if notif.get("smtp_user") and notif.get("smtp_password_credential_id"):
                pw = read_credential(db, db.get(Credential, notif["smtp_password_credential_id"])).get("password", "")
                s.login(notif["smtp_user"], pw)
            s.send_message(msg)


_OPS = {">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
        "==": lambda a, b: a == b, "!=": lambda a, b: a != b}


@sensor(minimum_interval_seconds=60, default_status=DefaultSensorStatus.RUNNING)
def alerts_sensor(context):
    db = SessionLocal()
    try:
        for a in db.execute(select(Alert).where(Alert.enabled.is_(True))).scalars().all():
            if not _due(a.schedule_cron, a.last_checked, None):
                continue
            try:
                r = run_sql(db, _principal(db, a.owner), a.sql, source="alert", max_rows=1)
                idx = next((i for i, c in enumerate(r.columns) if c["name"].lower() == "value"), 0)
                value = float(r.rows[0][idx]) if r.rows else 0.0
                state = "triggered" if _OPS[a.operator](value, a.threshold) else "ok"
                if state == "triggered" and a.last_state != "triggered":
                    _notify(db, a, value)
                    audit.record(db, category="data", action="alert_triggered", username="scheduler", object_name=a.name,
                                 detail={"value": value})
                a.last_state, a.last_value = state, value
            except Exception as e:  # noqa: BLE001
                context.log.warning(f"alerta {a.name}: {e}")
                a.last_state = "error"
            a.last_checked = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()
    return SkipReason("alertas avaliados")


# ----------------------------------------------------------------------------- notebooks agendados
class NotebookConfig(Config):
    job_id: int


@op
def run_notebook_op(context, config: NotebookConfig):
    import papermill as pm

    with session_scope() as db:
        j = db.get(NotebookJob, config.job_id)
        owner, path, params, name = j.owner, j.path, j.parameters or {}, j.name
        token = create_access_token(owner, "analyst", minutes=240)
    src = os.path.join(NOTEBOOK_ROOT, owner, path)
    out_dir = os.path.join(NOTEBOOK_ROOT, owner, "_execucoes")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"{name}-{datetime.now(TZ):%Y%m%d-%H%M%S}.ipynb")
    os.environ["LAKE_TOKEN"] = token
    status = "success"
    try:
        pm.execute_notebook(src, out, parameters=params, kernel_name="python3", cwd=os.path.dirname(src))
    except Exception as e:
        status = "failed"
        raise Failure(description=str(e)[:2000])
    finally:
        with session_scope() as db:
            j = db.get(NotebookJob, config.job_id)
            j.last_run_at, j.last_status = datetime.now(timezone.utc), status
            audit.record(db, category="data", action="notebook_job_run", username=owner, object_name=path,
                         result="success" if status == "success" else "error", detail={"output": out}, commit=False)


@job(tags={"kind": "notebook"})
def notebook_job():
    run_notebook_op()


@sensor(job=notebook_job, minimum_interval_seconds=60, default_status=DefaultSensorStatus.RUNNING)
def notebooks_sensor(context):
    now = datetime.now(TZ)
    with session_scope() as db:
        due = [j.id for j in db.execute(select(NotebookJob).where(NotebookJob.enabled.is_(True), NotebookJob.schedule_cron.isnot(None))).scalars()
               if _due(j.schedule_cron, j.last_run_at, None)]
    for jid in due:
        yield RunRequest(run_key=f"notebook-{jid}-{now:%Y%m%d%H%M}", run_config={"ops": {"run_notebook_op": {"config": {"job_id": jid}}}})


# ----------------------------------------------------------------------------- consultas salvas agendadas
@sensor(minimum_interval_seconds=60, default_status=DefaultSensorStatus.RUNNING)
def saved_queries_sensor(context):
    db = SessionLocal()
    try:
        for q in db.execute(select(SavedQuery).where(SavedQuery.schedule_cron.isnot(None), SavedQuery.target_table.isnot(None))).scalars().all():
            st = db.get(Setting, f"sq_last_{q.id}")
            last = datetime.fromisoformat(st.value["at"]) if st else None
            if not _due(q.schedule_cron, last, None):
                continue
            owner = db.get(User, q.owner_id)
            try:
                run_sql(db, _principal(db, owner.username), f"CREATE OR REPLACE TABLE {q.target_table} AS {q.sql}", source="scheduled_query")
            except Exception as e:  # noqa: BLE001
                context.log.warning(f"consulta {q.name}: {e}")
            st = db.get(Setting, f"sq_last_{q.id}") or Setting(key=f"sq_last_{q.id}")
            st.value = {"at": datetime.now(timezone.utc).isoformat()}
            db.add(st)
            db.commit()
    finally:
        db.close()
    return SkipReason("consultas agendadas verificadas")


# ----------------------------------------------------------------------------- manutenção
@op
def maintenance_op(context):
    if get_settings().table_format != "delta":
        return
    from lakecore.systables import maintenance_plan
    db = SessionLocal()
    try:
        spark = get_spark(db, key="maintenance")
        for item in maintenance_plan(db):  # alvos na sintaxe multi-alvo + ZORDER BY pelas colunas de clusterização
            try:
                spark.sql(item["optimize"])
                spark.sql(item["vacuum"])
                context.log.info(f"otimizada {item['table']}" + (f" (ZORDER BY {', '.join(item['clustering'])})" if item["clustering"] else ""))
            except Exception as e:  # noqa: BLE001
                context.log.warning(f"{item['table']}: {e}")
    finally:
        db.close()


@job
def maintenance_job():
    maintenance_op()


@op
def audit_export_op(context):
    db = SessionLocal()
    try:
        events = list(db.execute(select(AuditEvent).where(AuditEvent.exported.is_(False)).order_by(AuditEvent.id).limit(200000)).scalars())
        if not events:
            return 0
        import pandas as pd
        t = ensure_table(db, "system", "audit", "events", created_by="orchestrator", create_schema_if_missing=True)
        db.commit()
        pdf = pd.DataFrame([{"id": e.id, "ts": e.ts, "username": e.username, "groups": json.dumps(e.groups), "ip": e.ip,
                             "category": e.category, "action": e.action, "object_type": e.object_type,
                             "object_name": e.object_name, "result": e.result, "detail": json.dumps(e.detail, default=str),
                             "prev_hash": e.prev_hash, "hash": e.hash} for e in events])
        spark = get_spark(db, key="audit-export")
        spark.createDataFrame(pdf).write.format(get_settings().table_format).mode("append").save(t.location)
        for e in events:
            e.exported = True
        db.commit()
        context.log.info(f"{len(events)} eventos exportados para system.audit.events")
        return len(events)
    finally:
        db.close()


@job
def audit_export_job():
    audit_export_op()


@op
def system_tables_op(context):
    from lakecore.systables import export
    db = SessionLocal()
    try:
        return export(db, get_spark(db, key="system-tables"), log=context.log.info)
    finally:
        db.close()


@job
def system_tables_job():
    system_tables_op()


@schedule(job=system_tables_job, cron_schedule="15 * * * *", execution_timezone="America/Sao_Paulo",
          default_status=DefaultScheduleStatus.RUNNING)
def system_tables_schedule():
    return {}


@op
def retention_op(context):
    with session_scope() as db:
        ret = db.get(Setting, "retention").value if db.get(Setting, "retention") else {}
        now = datetime.now(timezone.utc)
        if ret.get("query_history_days"):
            db.execute(delete(QueryHistory).where(QueryHistory.created_at < now - timedelta(days=int(ret["query_history_days"]))))
        # a auditoria no Postgres só é apagada depois de exportada para Delta
        if ret.get("audit_days"):
            db.execute(delete(AuditEvent).where(AuditEvent.exported.is_(True),
                                                AuditEvent.ts < now - timedelta(days=int(ret["audit_days"]))))


@job
def retention_job():
    retention_op()


@schedule(job=maintenance_job, cron_schedule="0 2 * * *", execution_timezone="America/Sao_Paulo",
          default_status=DefaultScheduleStatus.RUNNING)
def maintenance_schedule():
    return {}


@schedule(job=audit_export_job, cron_schedule="5 * * * *", default_status=DefaultScheduleStatus.RUNNING)
def audit_export_schedule():
    return {}


@schedule(job=retention_job, cron_schedule="30 3 * * *", execution_timezone="America/Sao_Paulo",
          default_status=DefaultScheduleStatus.RUNNING)
def retention_schedule():
    return {}


defs = Definitions(
    jobs=[connector_job, pipeline_job, notebook_job, maintenance_job, audit_export_job, retention_job, system_tables_job],
    sensors=[connector_sensor, pipelines_sensor, alerts_sensor, notebooks_sensor, saved_queries_sensor],
    schedules=[maintenance_schedule, audit_export_schedule, retention_schedule, system_tables_schedule],
)
