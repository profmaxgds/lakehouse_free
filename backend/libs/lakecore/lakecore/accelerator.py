"""Acelerador nativo (experimental): DataFusion Comet ou Gluten/Velox no lugar do Photon.

A imagem do Spark pode ser construída com um dos dois (ACCELERATOR=comet|gluten). Esta tela mede o ganho
real nas consultas da casa: roda a mesma consulta com o acelerador desligado e ligado (na mesma sessão,
mudando só a chave de ativação), descarta o resultado (formato `noop`, sem trazer linhas) e conta quantos
operadores do plano viraram nativos. Operações não suportadas caem sozinhas no Spark normal (fallback).
"""
from __future__ import annotations

import re
import statistics
import time
from typing import Any

from sqlalchemy.orm import Session

from .permissions import Principal
from .sqlgateway import Gateway, GatewayError

TOGGLES = {"comet": ["spark.comet.enabled", "spark.comet.exec.enabled"], "gluten": ["spark.gluten.enabled"]}
NATIVE_PATTERNS = {
    "comet": re.compile(r"\b(Comet\w+)"),
    "gluten": re.compile(r"\b(\w+Transformer|Velox\w+|\w*ColumnarToRow\w*|RowToVeloxColumnar|\w+ExecTransformer)\b"),
}
OPERATOR = re.compile(r"^[\s+:\-*^|]*([A-Z][A-Za-z0-9]*)\b", re.M)
IGNORE = {"AdaptiveSparkPlan", "ReusedExchange", "Subquery", "SubqueryBroadcast", "WholeStageCodegen", "InputAdapter"}


def detect(spark) -> dict[str, Any]:
    def conf(k: str, default: str = "") -> str:
        try:
            return spark.conf.get(k, default) or default
        except Exception:  # noqa: BLE001
            return default
    plugins = conf("spark.plugins")
    kind = "comet" if "Comet" in plugins else "gluten" if "Gluten" in plugins else "none"
    enabled = kind != "none" and all(conf(k, "true").lower() == "true" for k in TOGGLES.get(kind, []))
    return {"kind": kind, "enabled": enabled, "plugins": plugins or None,
            "offheap": conf("spark.memory.offHeap.size") or None}


def plan_text(spark, statement: str) -> str:
    rows = spark.sql(f"EXPLAIN FORMATTED {statement}").collect()
    return "\n".join(str(r[0]) for r in rows)


def count_operators(text: str, kind: str) -> dict[str, Any]:
    head = text.split("\n\n(1)")[0]  # parte em árvore do EXPLAIN FORMATTED
    ops = [m.group(1) for m in OPERATOR.finditer(head) if not head[m.start():m.end()].lstrip().startswith("==")]
    ops = [o for o in ops if o not in IGNORE]
    pat = NATIVE_PATTERNS.get(kind)
    native = [o for o in ops if pat.search(o)] if pat else []
    return {"total": len(ops), "native": len(native), "native_ops": sorted(set(native)),
            "fallback_ops": sorted(set(o for o in ops if o not in native))}


def _set(spark, kind: str, on: bool) -> None:
    for k in TOGGLES.get(kind, []):
        spark.conf.set(k, "true" if on else "false")


def _time(spark, statement: str) -> float:
    t0 = time.perf_counter()
    spark.sql(statement).write.format("noop").mode("overwrite").save()
    return (time.perf_counter() - t0) * 1000


def benchmark(db: Session, p: Principal, sql: str, *, spark=None, repeats: int = 3,
              default_catalog: str | None = None, default_schema: str | None = None) -> dict[str, Any]:
    from .spark import get_spark
    plan = Gateway(db, p, default_catalog=default_catalog, default_schema=default_schema).plan(sql)
    if plan.kind != "spark" or plan.action != "read":
        raise GatewayError("o comparativo aceita só consultas de leitura (SELECT)")
    spark = spark or get_spark(db, key=f"bench:{p.user_id}")
    info = detect(spark)
    kind = info["kind"]
    repeats = max(1, min(int(repeats), 10))
    result: dict[str, Any] = {"accelerator": info, "tables": plan.tables, "runs": {}}
    modes = [("spark", False), ("acelerado", True)] if kind != "none" else [("spark", False)]
    try:
        for label, on in modes:
            if kind != "none":
                _set(spark, kind, on)
            text = plan_text(spark, plan.statement)
            _time(spark, plan.statement)  # aquecimento (cache de metadados e compilação)
            times = [_time(spark, plan.statement) for _ in range(repeats)]
            result["runs"][label] = {"ms": [round(t, 1) for t in times], "median_ms": round(statistics.median(times), 1),
                                     "operators": count_operators(text, kind), "plan": text[:20000]}
    finally:
        if kind != "none":
            _set(spark, kind, True)
    r = result["runs"]
    if "acelerado" in r and r["acelerado"]["median_ms"] > 0:
        result["speedup"] = round(r["spark"]["median_ms"] / r["acelerado"]["median_ms"], 2)
    else:
        result["speedup"] = None
        result["note"] = ("Nenhum acelerador ativo neste cluster: construa a imagem do Spark com "
                          "LAKE_ACCELERATOR_BUILD=comet (ou gluten) e rode ./iniciar.sh atualizar.")
    return result
