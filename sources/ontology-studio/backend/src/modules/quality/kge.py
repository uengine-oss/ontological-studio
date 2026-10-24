"""4단계 — 지식 그래프 임베딩(TransE) 링크 예측.

h + r ≈ t 가 되도록 엔터티·관계 벡터를 학습한다. 쓰임새 둘:

1. **S_graph 보강** — 후보 (h, r, t) 의 거리 d = ‖h + r − t‖ 를 확률로 바꿔 경로 지지도와 섞는다.
2. **링크 예측** — (h, r, ?) 의 상위 꼬리를 `LINK_PREDICTED` 후보로 낸다. 근거가 원문이 아니라
   추론이므로 항상 사람이 본다.

외부 의존성 없이 순수 파이썬으로 둔다. 스키마 하나의 그래프(수백~수천 삼중주)에서 수 초 안에
끝나고, numpy·torch 를 새 런타임 의존성으로 들이지 않는다. 그래프가 수십만 삼중주를 넘으면
PyKEEN 등으로 바꿀 자리다 — 저장 형식(엔터티·관계 → 벡터)은 그대로 쓸 수 있다.

확률 보정: 학습 삼중주의 양성 거리 평균 μ⁺ 와 무작위 음성 거리 평균 μ⁻ 의 중점을 0.5 로 두는
시그모이드 σ(k·(m − d)), m = (μ⁺+μ⁻)/2, k = 4/(μ⁻−μ⁺).
"""

from __future__ import annotations

import math
import random
import time
from collections.abc import Callable
from typing import Any

from . import ingest_gate, store

DIM = 32
EPOCHS = 300
LR = 0.02
MARGIN = 1.0
MIN_TRIPLES = 4
SKIP_RELATIONS = {"SAME_AS"}  # 동일 개체 링크는 의미 관계가 아니다


# ── 벡터 연산 ───────────────────────────────────────────────────────────────

def _rand_vec(rng: random.Random, dim: int) -> list[float]:
    bound = 6 / math.sqrt(dim)
    return [rng.uniform(-bound, bound) for _ in range(dim)]


def _normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def distance(h: list[float], r: list[float], t: list[float]) -> float:
    return math.sqrt(sum((a + b - c) ** 2 for a, b, c in zip(h, r, t)))


# ── 학습 ────────────────────────────────────────────────────────────────────

def train(triples: list[tuple[str, str, str]], *, dim: int = DIM, epochs: int = EPOCHS,
          lr: float = LR, margin: float = MARGIN, seed: int = 7) -> tuple[dict, dict]:
    """TransE (L2, 마진 순위 손실, 꼬리·머리 교체 음성 표본). (모델, 통계)."""

    triples = sorted(set(triples))
    if len(triples) < MIN_TRIPLES:
        raise ValueError(f"학습할 삼중주가 너무 적습니다 ({len(triples)} < {MIN_TRIPLES})")
    rng = random.Random(seed)
    entities = sorted({h for h, _, _ in triples} | {t for _, _, t in triples})
    relations = sorted({r for _, r, _ in triples})
    E = {e: _normalize(_rand_vec(rng, dim)) for e in entities}
    R = {r: _normalize(_rand_vec(rng, dim)) for r in relations}
    known = set(triples)
    losses = []
    started = time.time()
    for _ in range(epochs):
        for e, vec in list(E.items()):
            E[e] = _normalize(vec)
        total = 0.0
        order = list(triples)
        rng.shuffle(order)
        for h, r, t in order:
            for _attempt in range(10):
                if rng.random() < 0.5:
                    nh, nt = rng.choice(entities), t
                else:
                    nh, nt = h, rng.choice(entities)
                if (nh, r, nt) not in known:
                    break
            hv, rv, tv = E[h], R[r], E[t]
            nhv, ntv = E[nh], E[nt]
            dp = distance(hv, rv, tv)
            dn = distance(nhv, rv, ntv)
            loss = margin + dp - dn
            if loss <= 0:
                continue
            total += loss
            # ∂‖x‖/∂x = x/‖x‖
            gp = [(a + b - c) / (dp or 1.0) for a, b, c in zip(hv, rv, tv)]
            gn = [(a + b - c) / (dn or 1.0) for a, b, c in zip(nhv, rv, ntv)]
            E[h] = [x - lr * g for x, g in zip(E[h], gp)]
            E[t] = [x + lr * g for x, g in zip(E[t], gp)]
            R[r] = [x - lr * (g1 - g2) for x, g1, g2 in zip(R[r], gp, gn)]
            E[nh] = [x + lr * g for x, g in zip(E[nh], gn)]
            E[nt] = [x - lr * g for x, g in zip(E[nt], gn)]
        losses.append(total / len(triples))
    for e, vec in list(E.items()):
        E[e] = _normalize(vec)

    pos = [distance(E[h], R[r], E[t]) for h, r, t in triples]
    neg = []
    for h, r, t in triples:
        for _ in range(5):
            nt = rng.choice(entities)
            if (h, r, nt) not in known:
                neg.append(distance(E[h], R[r], E[nt]))
    mu_p = sum(pos) / len(pos)
    mu_n = sum(neg) / len(neg) if neg else mu_p + 1.0
    model = {"dim": dim, "entities": E, "relations": R,
             "calibration": {"mu_pos": mu_p, "mu_neg": mu_n}}
    stats = {
        "triples": len(triples), "entities": len(entities), "relations": len(relations),
        "epochs": epochs, "final_loss": round(losses[-1], 4), "first_loss": round(losses[0], 4),
        "mu_pos": round(mu_p, 4), "mu_neg": round(mu_n, 4),
        "seconds": round(time.time() - started, 2),
    }
    stats.update(rank_metrics(model, triples))
    return model, stats


def probability(model: dict, d: float) -> float:
    cal = model.get("calibration") or {}
    mu_p, mu_n = float(cal.get("mu_pos", 0.5)), float(cal.get("mu_neg", 1.5))
    if mu_n <= mu_p:
        return 0.5
    k = 4.0 / (mu_n - mu_p)
    mid = (mu_p + mu_n) / 2
    return 1.0 / (1.0 + math.exp(-k * (mid - d)))


def score(model: dict, h: str, r: str, t: str) -> float | None:
    E, R = model.get("entities") or {}, model.get("relations") or {}
    if h not in E or t not in E or r not in R:
        return None
    return probability(model, distance(E[h], R[r], E[t]))


def predict_tails(model: dict, h: str, r: str, *, k: int = 3,
                  exclude: set[str] | None = None) -> list[tuple[str, float]]:
    E, R = model.get("entities") or {}, model.get("relations") or {}
    if h not in E or r not in R:
        return []
    exclude = (exclude or set()) | {h}
    scored = [(t, probability(model, distance(E[h], R[r], E[t]))) for t in E if t not in exclude]
    scored.sort(key=lambda x: -x[1])
    return scored[:k]


def rank_metrics(model: dict, triples: list[tuple[str, str, str]]) -> dict[str, float]:
    """필터링된 꼬리 순위의 MRR · Hits@3 (학습 삼중주 기준 — 적합도 확인용)."""

    E, R = model["entities"], model["relations"]
    known = set(triples)
    rr, hits = [], 0
    for h, r, t in triples:
        target = distance(E[h], R[r], E[t])
        rank = 1 + sum(1 for e in E if e != t and (h, r, e) not in known
                       and distance(E[h], R[r], E[e]) < target)
        rr.append(1.0 / rank)
        hits += rank <= 3
    return {"mrr": round(sum(rr) / len(rr), 4), "hits_at_3": round(hits / len(triples), 4)}


# ── 그래프 · 저장 ───────────────────────────────────────────────────────────

def graph_triples(schema: dict) -> list[tuple[str, str, str]]:
    classes = [c["class_name"] for c in schema.get("classes") or []]
    if not classes:
        return []
    rows = ingest_gate._read(
        "MATCH (h:_Entity)-[r]->(t:_Entity) "
        "WHERE any(l IN labels(h) WHERE l IN $classes) AND any(l IN labels(t) WHERE l IN $classes) "
        "RETURN h._source_id AS h, type(r) AS r, t._source_id AS t", {"classes": classes})
    return [(row["h"], row["r"], row["t"]) for row in rows
            if row.get("h") and row.get("t") and row["r"] not in SKIP_RELATIONS]


def train_for_schema(schema_id: str, **kwargs: Any) -> dict:
    from ..agent_session import session_store

    schema = session_store.get_schema(schema_id)
    if not schema:
        raise ValueError(f"스키마를 찾을 수 없습니다: {schema_id}")
    triples = graph_triples(schema)
    model, stats = train(triples, **kwargs)
    store.save_kge(schema_id, model, stats)
    store.save_report(schema_id, "kge", "", stats)
    return stats


def scorer_for(schema_id: str) -> Callable[[dict, str, dict], float | None] | None:
    try:
        loaded = store.load_kge(schema_id)
    except Exception:  # noqa: BLE001
        return None
    if not loaded:
        return None
    model = loaded[0]

    def _score(subject: dict, predicate: str, obj: dict) -> float | None:
        return score(model, ingest_gate.entity_key(subject), predicate,
                     ingest_gate.entity_key(obj))

    return _score


def status(schema_id: str) -> dict:
    loaded = store.load_kge(schema_id)
    if not loaded:
        return {"trained": False}
    model, stats, trained_at = loaded
    return {"trained": True, "trained_at": trained_at, **stats,
            "entity_keys": sorted(model.get("entities") or {}),
            "relation_names": sorted(model.get("relations") or {})}


def score_keys(schema_id: str, h: str, r: str, t: str) -> dict:
    loaded = store.load_kge(schema_id)
    if not loaded:
        raise ValueError("학습된 KGE 모델이 없습니다")
    model = loaded[0]
    p = score(model, h, r, t)
    if p is None:
        raise ValueError("모델이 모르는 엔터티·관계입니다 (학습 이후에 생긴 것일 수 있습니다)")
    return {"h": h, "r": r, "t": t, "probability": round(p, 4),
            "distance": round(distance(model["entities"][h], model["relations"][r],
                                       model["entities"][t]), 4),
            "top_tails": [{"t": x, "probability": round(y, 4)}
                          for x, y in predict_tails(model, h, r, k=3)]}
