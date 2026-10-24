"""Client for domain-layer's stateless causal analysis endpoint.

The statistics engine (hybrid VAR/Granger plus contribution decomposition) lives
in domain-layer along with statsmodels, scipy and pandas. Copying it here would
mean maintaining two copies of a subtle routing rule -- the same divergence
problem the platform constitution warns about for property names -- and pulling a
scientific stack into this service. So the rows are sent there instead.

The endpoint deliberately takes no schema id: it reads no ontology store and
writes nothing to the graph, so this service keeps sole ownership of the
ontology.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from ...shared.kernel.settings import get_settings

logger = logging.getLogger(__name__)

_ROUTER_PREFIX = "whatif"
_ANALYZE_PATH = "analyze-matrix"


def analyze_url() -> str:
    """Full URL for the analysis endpoint.

    Built in exactly one place. The settings loader already normalizes the
    configured value to an origin whether or not it carries the `/whatif`
    prefix, so appending here is safe -- and the unit tests assert the resulting
    string directly, because a mock transport happily accepts a wrong URL and
    would let a double-prefix bug through.
    """

    base = get_settings().domain_layer_base_url.rstrip("/")
    return f"{base}/{_ROUTER_PREFIX}/{_ANALYZE_PATH}"


def _unavailable(detail: str) -> dict:
    """Degrade instead of raising.

    A stopped statistics service must not take down strategy 1 or 3, and the
    reason has to stay distinguishable from "the data is unsuitable" -- the user
    starts a process in one case and finds more data in the other.
    """

    return {
        "ok": False,
        "reason": "stats_service_unavailable",
        "detail": detail,
        "edges": [],
        "tests_performed": 0,
    }


def analyze_matrix(
    columns: list[dict],
    rows: list[dict],
    max_lag: int = 2,
    significance_level: float = 0.05,
    fdr_q: float = 0.05,
    min_correlation: float = 0.3,
    target: str = "",
    relation_hints: dict | None = None,
    truncated: bool = False,
) -> dict[str, Any]:
    """Run causal analysis on a matrix. Returns the response payload as-is.

    A precondition shortfall comes back as HTTP 200 with `ok: false`; that is a
    verdict, not a failure, and is passed through unchanged so the caller can
    show the reason.
    """

    settings = get_settings()
    payload: dict[str, Any] = {
        "columns": columns,
        "rows": rows,
        "max_lag": int(max_lag),
        "significance_level": float(significance_level),
        "fdr_q": float(fdr_q),
        "min_correlation": float(min_correlation),
        "truncated": bool(truncated),
    }
    if target:
        payload["target"] = target
    if relation_hints:
        payload["relation_hints"] = relation_hints

    url = analyze_url()
    try:
        response = httpx.post(
            url, json=payload, timeout=settings.domain_layer_timeout_seconds,
        )
    except Exception as exc:
        logger.info("causal analysis service unreachable at %s: %s", url, exc)
        return _unavailable(
            f"통계 서비스에 연결할 수 없습니다 ({url}). domain-layer 가 기동 중인지 "
            f"확인하세요. 원인: {exc}"
        )

    if response.status_code >= 400:
        logger.warning(
            "causal analysis returned %s: %s", response.status_code, response.text[:400],
        )
        return _unavailable(
            f"통계 서비스가 {response.status_code} 를 반환했습니다: "
            f"{response.text[:200]}"
        )

    try:
        return response.json()
    except Exception as exc:
        return _unavailable(f"통계 서비스 응답을 해석할 수 없습니다: {exc}")


def health() -> dict:
    """Whether causal discovery is available at all, for strategy selection."""

    settings = get_settings()
    base = settings.domain_layer_base_url.rstrip("/")
    try:
        response = httpx.get(f"{base}/health", timeout=5)
        available = response.status_code < 400
    except Exception as exc:
        return {"available": False, "base_url": base, "error": str(exc)}
    return {
        "available": available,
        "base_url": base,
        "error": "" if available else f"HTTP {response.status_code}",
    }
