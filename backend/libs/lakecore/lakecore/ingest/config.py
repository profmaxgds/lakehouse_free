"""Configuração de execução por conector (tela do conector > Execução) com valores padrão."""
from __future__ import annotations

from typing import Any

DEFAULTS: dict[str, Any] = {
    "memory_mb": 1024,       # memória do extrator; passou disso, ele é parado e retomado do checkpoint
    "cpus": 1.0,             # CPU do extrator (vale como limite do Job no Kubernetes)
    "load_batch_mb": 1024,   # tamanho de cada carga na Delta (append/atualizar por chave)
    "max_concurrent": 2,     # execuções ao mesmo tempo da mesma ferramenta (ex.: todos os conectores Qualys)
    "retention_days": 7,     # dias que as páginas brutas ficam guardadas para reprocessar sem chamar a API
    "max_attempts": 3,       # tentativas automáticas a partir do checkpoint antes de marcar falha
}

LIMITS: dict[str, tuple[float, float]] = {
    "memory_mb": (256, 65536),
    "cpus": (0.25, 32),
    "load_batch_mb": (16, 16384),
    "max_concurrent": (1, 50),
    "retention_days": (0, 365),
    "max_attempts": (1, 20),
}

RETRY_BACKOFF_S = [60, 300, 900, 1800]


def execution(conn_or_cfg: Any) -> dict[str, Any]:
    cfg = conn_or_cfg if isinstance(conn_or_cfg, dict) else (getattr(conn_or_cfg, "config", None) or {})
    out = dict(DEFAULTS)
    for k, v in (cfg.get("execution") or {}).items():
        if k in DEFAULTS and v not in (None, ""):
            out[k] = v
    return out


def validate(values: dict[str, Any]) -> dict[str, Any]:
    """Normaliza o que veio da tela; levanta ValueError com mensagem legível."""
    out: dict[str, Any] = {}
    for k, v in (values or {}).items():
        if k not in DEFAULTS:
            raise ValueError(f"opção de execução desconhecida: {k}")
        if v in (None, ""):
            continue
        try:
            num = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{k}: informe um número") from None
        lo, hi = LIMITS[k]
        if not lo <= num <= hi:
            raise ValueError(f"{k}: use um valor entre {lo:g} e {hi:g}")
        out[k] = num if k == "cpus" else int(num)
    return out


def tool_key(conn: Any) -> str:
    """Chave da ferramenta para o limite de execuções simultâneas (o modelo usado, ou o próprio conector)."""
    return conn.template or f"conector:{conn.id}"
