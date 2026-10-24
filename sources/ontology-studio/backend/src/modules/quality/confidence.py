"""복합 신뢰도 S_c — 순수 함수만 둔다.

    S_c = G_onto × m_vocab × combine(S_llm, S_ground, S_graph)

- S_llm    = α·S_logprob + (1-α)·S_freq   (logprob 이 없으면 S_freq 만)
- S_ground = e^{-λd} × (½·어휘 근거 + ½·정규화 코사인)
- S_graph  = 기존 그래프의 2~3홉 지지 경로 점수 (없으면 정책의 prior)
- G_onto   ∈ {0,1}: 게이트의 hard 위반이 하나라도 있으면 0
- m_vocab  : 술어가 유사어로 매핑됐을 때의 매칭 점수 (정확 매칭이면 1)

그래프·모델·DB 를 부르지 않는다. 값은 호출자가 모아서 넘긴다.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from . import codes
from .policy import QualityPolicy

AUTO = "auto"
REVIEW = "review"
DLQ = "dlq"


def clamp01(value: float) -> float:
    if value is None or math.isnan(value):
        return 0.0
    return max(0.0, min(1.0, float(value)))


# ── (1) LLM 생성 신뢰도 ──────────────────────────────────────────────────────

def s_logprob(token_logprobs: Sequence[float]) -> float | None:
    """토큰 로그확률의 길이 정규화 기하평균 exp(mean(log p))."""

    values = [float(v) for v in token_logprobs if v is not None]
    if not values:
        return None
    return clamp01(math.exp(sum(values) / len(values)))


def s_freq(count: int, samples: int) -> float:
    if samples <= 0:
        return 0.0
    return clamp01(count / samples)


def s_llm(logprob: float | None, freq: float, alpha: float) -> float:
    if logprob is None:
        return clamp01(freq)
    return clamp01(alpha * logprob + (1.0 - alpha) * freq)


# ── (2) 원천 텍스트 근거도 ───────────────────────────────────────────────────

def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def normalize_cosine(cos: float, floor: float, ceil: float) -> float:
    if ceil <= floor:
        return clamp01(cos)
    return clamp01((cos - floor) / (ceil - floor))


def distance_decay(distance_words: int | None, lam: float) -> float:
    if distance_words is None or distance_words <= 0:
        return 1.0
    return clamp01(math.exp(-lam * distance_words))


_WORD = re.compile(r"\S+")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


def find_mention(text: str, mention: str) -> int:
    """대소문자·공백을 무시하고 언급 위치(문자 오프셋)를 찾는다. 없으면 -1."""

    if not text or not mention:
        return -1
    lowered = text.lower()
    needle = mention.strip().lower()
    if not needle:
        return -1
    pos = lowered.find(needle)
    if pos >= 0:
        return pos
    # 공백 차이 허용
    pattern = r"\s+".join(re.escape(part) for part in needle.split())
    match = re.search(pattern, lowered)
    return match.start() if match else -1


def _all_mentions(text: str, mention: str) -> list[int]:
    needle = (mention or "").strip().lower()
    if not text or not needle:
        return []
    pattern = r"\s+".join(re.escape(part) for part in needle.split())
    return [m.start() for m in re.finditer(pattern, text.lower())]


def word_distance(text: str, a: str, b: str) -> int | None:
    """두 언급 사이의 단어 수 — **가장 가까운** 출현 쌍 기준. 둘 중 하나라도 없으면 None.

    주어가 청크에 여러 번 나오면 첫 출현이 목적어와 가장 멀 수 있다(실 그래프 검증에서
    같은 문장 안의 관계가 거리 감쇠로 검수에 떨어진 원인).
    """

    pas, pbs = _all_mentions(text, a), _all_mentions(text, b)
    if not pas or not pbs:
        return None
    best = None
    for pa in pas:
        for pb in pbs:
            lo, hi = sorted((pa, pb))
            words = len(_WORD.findall(text[lo:hi]))
            if best is None or words < best:
                best = words
    return best


def lexical_support(text: str, mentions: Iterable[str]) -> float:
    """언급이 원문에 실제로 있는 비율."""

    items = [m for m in mentions if m and str(m).strip()]
    if not items:
        return 0.0
    found = sum(1 for m in items if find_mention(text, str(m)) >= 0)
    return found / len(items)


def s_ground(lexical: float, cos_norm: float, decay: float) -> float:
    return clamp01(decay * (0.5 * clamp01(lexical) + 0.5 * clamp01(cos_norm)))


# ── (4) 그래프 위상 지지도 ───────────────────────────────────────────────────

def s_graph_from_paths(path_confidences: Sequence[float], prior: float,
                       endpoints_known: bool, direct_exists: bool = False) -> float:
    """경로별 엣지 신뢰도 곱의 합을 1-e^{-x} 로 0~1 에 올린다.

    - 같은 관계가 이미 그래프에 있으면 1 — 이미 승인·적재된 사실의 재확인이다.
    - 우회 경로가 없으면 prior. 지지 근거가 없다는 것이지 반대 근거가 있다는 뜻은 아니다.
      (처음에는 "양 끝은 아는데 경로가 없음"을 prior 의 절반으로 깎았다. 실 그래프에서 이미
      적재된 사실을 재추출하면 검수로 떨어지는 것을 보고 되돌렸다.)
    """

    if direct_exists:
        return 1.0
    total = sum(clamp01(p) for p in path_confidences) if endpoints_known else 0.0
    if total <= 0:
        return clamp01(prior)
    return clamp01(max(prior, 1.0 - math.exp(-total)))


# ── 결합과 분기 ──────────────────────────────────────────────────────────────

def combine(llm: float, ground: float, graph: float, policy: QualityPolicy) -> float:
    weights = (policy.w_llm, policy.w_ground, policy.w_graph)
    values = (clamp01(llm), clamp01(ground), clamp01(graph))
    if policy.combine == "harmonic":
        denom = 0.0
        for w, v in zip(weights, values):
            if w <= 0:
                continue
            if v <= 0:
                return 0.0  # 한 지표라도 0 이면 조화평균은 0 — 미션 크리티컬 억제가 목적이다
            denom += w / v
        return clamp01(1.0 / denom) if denom > 0 else 0.0
    return clamp01(sum(w * v for w, v in zip(weights, values)))


@dataclass
class Score:
    s_llm: float
    s_ground: float
    s_graph: float
    g_onto: int
    m_vocab: float
    s_c: float
    route: str
    hard: list[str] = field(default_factory=list)
    soft: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "s_llm": round(self.s_llm, 4), "s_ground": round(self.s_ground, 4),
            "s_graph": round(self.s_graph, 4), "g_onto": self.g_onto,
            "m_vocab": round(self.m_vocab, 4), "s_c": round(self.s_c, 4),
            "route": self.route, "hard": list(self.hard), "soft": list(self.soft),
        }


def route(s_c: float, policy: QualityPolicy, hard: Sequence[str],
          soft: Sequence[str]) -> str:
    if hard:
        return DLQ
    if s_c < policy.review_threshold:
        return DLQ
    if s_c >= policy.auto_threshold and not soft:
        return AUTO
    return REVIEW


def score(*, llm: float, ground: float, graph: float, m_vocab: float,
          hard: Sequence[str], soft: Sequence[str], policy: QualityPolicy) -> Score:
    g = 0 if hard else 1
    base = combine(llm, ground, graph, policy)
    s_c = clamp01(g * clamp01(m_vocab) * base)
    hard_list = list(dict.fromkeys(hard))
    decided = route(s_c, policy, hard_list, soft)
    if decided == DLQ and not hard_list:
        hard_list = [codes.LOW_CONFIDENCE]
    return Score(llm, ground, graph, g, m_vocab, s_c, decided, hard_list,
                 list(dict.fromkeys(soft)))
