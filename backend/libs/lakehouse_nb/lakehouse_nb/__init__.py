"""Biblioteca dos notebooks da plataforma.

    from lakehouse_nb import spark, sql, table, write, display

    df = sql("SELECT * FROM seguranca.gold.ativo_360 WHERE criticidade = 'alta'")
    df.groupBy("unidade").count().show()
    write(df_resumo, "seguranca.gold.resumo_unidade", mode="overwrite")

Toda leitura e escrita passa pelo gateway da plataforma: valem os GRANTs, os filtros de linha,
as máscaras de coluna e tudo fica registrado na auditoria.
Também há a mágica de célula %%lakesql para escrever SQL direto.
"""
from __future__ import annotations

import os
from typing import Any

import httpx

__all__ = ["spark", "sql", "table", "write", "display", "use"]

_API = os.getenv("LAKE_API_URL", "http://api:8080").rstrip("/")
_REMOTE = os.getenv("SPARK_REMOTE", "sc://spark-connect:15002")
_ctx: dict[str, str | None] = {"catalog": os.getenv("LAKE_DEFAULT_CATALOG"), "schema": os.getenv("LAKE_DEFAULT_SCHEMA")}
_spark = None


def _token() -> str:
    tok = os.getenv("LAKE_TOKEN")
    if not tok:
        raise RuntimeError("LAKE_TOKEN ausente: abra o notebook pela plataforma")
    return tok


def _api(method: str, path: str, body: dict | None = None) -> dict[str, Any]:
    r = httpx.request(method, f"{_API}/api{path}", json=body, timeout=120,
                      headers={"Authorization": f"Bearer {_token()}"})
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text
        raise PermissionError(detail) if r.status_code == 403 else RuntimeError(detail)
    return r.json()


def get_spark():
    global _spark
    if _spark is None:
        from pyspark.sql import SparkSession
        _spark = SparkSession.builder.remote(_REMOTE).getOrCreate()
    return _spark


class _LazySpark:
    def __getattr__(self, item):
        return getattr(get_spark(), item)

    def __repr__(self) -> str:
        return f"<SparkSession via Spark Connect {_REMOTE}>"


spark = _LazySpark()


def _apply_conf(conf: dict[str, str] | None) -> None:
    """Storage no modo governado: a plataforma manda SAS temporários só das pastas autorizadas nesta
    operação (credential vending). Ficam na sessão Spark do notebook e expiram em minutos."""
    if not conf:
        return
    sp = get_spark()
    for k, v in conf.items():
        sp.conf.set(k, v)


def use(name: str) -> None:
    """use('seguranca') ou use('seguranca.gold') define o contexto padrão."""
    parts = name.split(".")
    _ctx["catalog"] = parts[0]
    _ctx["schema"] = parts[1] if len(parts) > 1 else None


def sql(query: str):
    """Executa SQL pelo gateway. Leituras devolvem um DataFrame Spark (lazy)."""
    plan = _api("POST", "/sql/resolve", {"sql": query, "catalog": _ctx["catalog"], "schema_": _ctx["schema"]})
    if plan.get("session"):
        _ctx.update(plan["session"])
    if plan["kind"] == "platform":
        import pandas as pd
        if plan.get("columns"):
            return pd.DataFrame(plan["rows"], columns=plan["columns"])
        print(plan.get("message") or "ok")
        return None
    _apply_conf(plan.get("spark_conf"))
    df = get_spark().sql(plan["statement"])
    if plan["action"] != "read":
        df.collect()
        if plan.get("target_id"):
            _api("POST", f"/sql/tables/{plan['target_id']}/refresh")
        print(plan.get("message") or "comando executado")
        return None
    return df


def table(name: str):
    return sql(f"SELECT * FROM {name}")


def write(df, name: str, mode: str = "append", merge_keys: list[str] | None = None) -> None:
    """Grava um DataFrame Spark ou pandas em catalogo.schema.tabela (Delta)."""
    target = _api("POST", "/sql/write-target", {"table": name})
    _apply_conf(target.get("spark_conf"))
    sp = get_spark()
    if not hasattr(df, "write"):
        df = sp.createDataFrame(df)
    fmt, loc = target["format"], target["location"]
    if mode == "merge" and merge_keys:
        view = "_lake_nb_src"
        df.createOrReplaceTempView(view)
        on = " AND ".join(f"t.`{k}` = s.`{k}`" for k in merge_keys)
        try:
            sp.sql(f"MERGE INTO delta.`{loc}` t USING {view} s ON {on} WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *")
        except Exception:
            df.write.format(fmt).mode("append").save(loc)
    else:
        w = df.write.format(fmt).mode(mode)
        if fmt == "delta":
            w = w.option("mergeSchema", "true")
        w.save(loc)
    _api("POST", f"/sql/tables/{target['table_id']}/refresh")
    print(f"gravado em {name}")


def display(df, n: int = 100):
    """Mostra as primeiras linhas como tabela HTML."""
    from IPython.display import display as _d
    if hasattr(df, "limit"):
        df = df.limit(n).toPandas()
    _d(df)


def load_ipython_extension(ip) -> None:  # %load_ext lakehouse_nb
    from IPython.core.magic import register_cell_magic

    @register_cell_magic
    def lakesql(line, cell):
        res = sql(cell)
        if res is not None and hasattr(res, "limit"):
            display(res, int(line.strip() or 100))
        return None if hasattr(res, "limit") else res


try:  # registra a mágica automaticamente quando importado no Jupyter
    from IPython import get_ipython
    _ip = get_ipython()
    if _ip is not None:
        load_ipython_extension(_ip)
except Exception:  # pragma: no cover
    pass
