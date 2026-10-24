"""스키마별 품질 정책 — 가중치·결합 방식·임계값.

값은 조사 보고서의 실무 기본값이다(일반 기업 문서: w_llm 0.3, w_ground 0.5, w_graph 0.2,
자동 적재 0.85, 폐기 0.60). 미션 크리티컬 도메인은 `combine="harmonic"` 으로 바꾼다.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any


@dataclass
class QualityPolicy:
    w_llm: float = 0.3
    w_ground: float = 0.5
    w_graph: float = 0.2
    combine: str = "linear"          # linear | harmonic
    auto_threshold: float = 0.85
    review_threshold: float = 0.60
    alpha: float = 0.5               # S_llm 안에서 logprob 의 몫 (logprob 없으면 0 으로 본다)
    decay_lambda: float = 0.02       # 주어-목적어 단어 거리 감쇠 e^{-λd}
    samples: int = 3                 # 자기일관성 샘플 수 M
    # 임베딩 코사인은 짧은 문장 대 청크에서 0.2~0.7 사이에 몰린다. 그대로 쓰면 거의 모든
    # 삼중주가 하한에 걸리므로 [cos_floor, cos_ceil] 을 0~1 로 늘려 쓴다.
    cos_floor: float = 0.15
    cos_ceil: float = 0.60
    graph_prior: float = 0.5         # 그래프에 양 끝이 아직 없을 때의 S_graph
    # 스키마에 관계가 하나도 선언돼 있지 않으면(부트스트랩) 술어 어휘를 열어 둔다.
    open_vocabulary_when_empty: bool = True
    synonym_min_ratio: float = 0.82  # 술어 유사어 매핑 하한 (difflib ratio)
    # 3단계 식별자 해소: 이름 정규화·유사도 점수가 auto 이상이면 SAME_AS 자동, review 이상이면 검수
    identity_auto: float = 0.95
    identity_review: float = 0.80
    # 4단계 KGE: 학습된 모델이 있으면 S_graph = (1-w)·경로 + w·KGE
    kge_weight: float = 0.5
    # 결측 보정: 이웃 패턴 최빈값의 최소 지지 비율·건수
    impute_min_share: float = 0.6
    impute_min_support: int = 2

    def weights_sum(self) -> float:
        return self.w_llm + self.w_ground + self.w_graph

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> QualityPolicy:
        if not data:
            return cls()
        known = {f.name: f.type for f in fields(cls)}
        kwargs: dict[str, Any] = {}
        for key, value in data.items():
            if key not in known or value is None:
                continue
            default = getattr(cls(), key)
            try:
                if isinstance(default, bool):
                    kwargs[key] = bool(value)
                elif isinstance(default, int):
                    kwargs[key] = int(value)
                elif isinstance(default, float):
                    kwargs[key] = float(value)
                else:
                    kwargs[key] = str(value)
            except (TypeError, ValueError):
                continue
        return cls(**kwargs)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if abs(self.weights_sum() - 1.0) > 1e-6:
            errors.append(f"가중치 합이 1 이어야 합니다 (현재 {self.weights_sum():.3f})")
        if self.combine not in ("linear", "harmonic"):
            errors.append("combine 은 linear 또는 harmonic 입니다")
        if not 0.0 <= self.review_threshold <= self.auto_threshold <= 1.0:
            errors.append("0 ≤ review_threshold ≤ auto_threshold ≤ 1 이어야 합니다")
        if not 0.0 <= self.alpha <= 1.0:
            errors.append("alpha 는 0~1 입니다")
        if self.samples < 1 or self.samples > 10:
            errors.append("samples 는 1~10 입니다")
        if self.cos_ceil <= self.cos_floor:
            errors.append("cos_ceil 은 cos_floor 보다 커야 합니다")
        return errors
