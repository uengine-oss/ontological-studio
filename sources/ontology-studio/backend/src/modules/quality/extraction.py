"""온톨로지 제약 기반 LLM 추출 — 후보를 만들 뿐 그래프에 쓰지 않는다.

지시문은 `skills/triple-extract/SKILL.md` 하나가 원천이다. 여기서 넘기는 것은 **값**
(허용 클래스·관계, 검수 예시, 청크)뿐이다(constitution — 지시문과 값을 섞지 않는다).

자기일관성: 같은 청크를 M 번 추출해 같은 사실이 나온 비율을 S_freq 로 쓴다.
로그확률: `QUALITY_EXTRACT_LOGPROBS=1` 이고 모델이 지원할 때만 항목별 토큰 로그확률의
기하평균을 S_logprob 로 쓴다. reasoning 계열 기본 모델은 지원하지 않으므로 기본은 꺼져 있다.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ...shared.kernel.settings import get_settings
from . import confidence, pipeline, store
from .policy import QualityPolicy

logger = logging.getLogger(__name__)

SKILL_NAME = "triple-extract"
MAX_CHUNK_CHARS = int(os.environ.get("QUALITY_CHUNK_CHARS", "1800"))
SECTIONS = ("entities", "relations", "properties", "tbox_proposals")
HEADER_CHARS = int(os.environ.get("QUALITY_HEADER_CHARS", "400"))


@dataclass
class Chunk:
    chunk_id: str
    start: int
    end: int
    text: str
    page: int | None = None


@dataclass
class Completion:
    content: str
    tokens: list[tuple[str, float]] | None = None  # (token, logprob)


LLM = Callable[[str, str, bool], Completion]


# ── 청킹 (문자 오프셋 보존) ─────────────────────────────────────────────────

def chunk_text(text: str, doc: str, max_chars: int = MAX_CHUNK_CHARS) -> list[Chunk]:
    """빈 줄 단위 블록을 max_chars 까지 묶는다. 근거 하이라이트를 위해 원문 오프셋을 지킨다."""

    blocks = [(m.start(), m.end()) for m in re.finditer(r"\S(?:.*?\S)?(?=\n\s*\n|\Z)", text,
                                                         re.DOTALL)]
    chunks: list[Chunk] = []
    cur_start: int | None = None
    cur_end = 0
    for start, end in blocks:
        while end - start > max_chars:  # 블록 하나가 너무 크면 문자 기준으로 자른다
            if cur_start is not None:
                chunks.append(Chunk("", cur_start, cur_end, text[cur_start:cur_end]))
                cur_start = None
            cut = text.rfind(" ", start, start + max_chars)
            cut = cut if cut > start else start + max_chars
            chunks.append(Chunk("", start, cut, text[start:cut]))
            start = cut
            while start < end and text[start].isspace():
                start += 1
        if start >= end:
            continue
        if cur_start is None:
            cur_start, cur_end = start, end
        elif end - cur_start <= max_chars:
            cur_end = end
        else:
            chunks.append(Chunk("", cur_start, cur_end, text[cur_start:cur_end]))
            cur_start, cur_end = start, end
    if cur_start is not None:
        chunks.append(Chunk("", cur_start, cur_end, text[cur_start:cur_end]))
    safe_doc = re.sub(r"[^\w.\-가-힣]", "_", doc or "doc")[:60]
    for i, chunk in enumerate(chunks):
        chunk.chunk_id = f"{safe_doc}#c{i:04d}"
    return chunks


# ── 값 블록 ─────────────────────────────────────────────────────────────────

def _fmt_props(props: list) -> str:
    out = []
    for item in props or []:
        if isinstance(item, dict) and item.get("name"):
            out.append(f"{item['name']}:{item.get('type') or 'string'}")
        elif isinstance(item, str):
            out.append(item)
    return ", ".join(out)


def build_values(schema: dict, feedback: list[dict], chunk: Chunk, header: str = "") -> str:
    classes = schema.get("classes") or []
    rels = schema.get("relationships") or []
    lines = []
    if header:
        lines += ["[문서 머리말]", header, ""]
    lines.append("[허용 클래스]")
    if classes:
        for c in classes:
            props = _fmt_props(c.get("properties"))
            desc = (c.get("description") or "").strip()
            lines.append(f"- {c['class_name']}" + (f" — {desc}" if desc else "")
                         + (f" (속성: {props})" if props else ""))
    else:
        lines.append("(없음 — 부트스트랩)")
    lines.append("")
    lines.append("[허용 관계]")
    if rels:
        for r in rels:
            desc = (r.get("description") or "").strip()
            lines.append(f"- {r['name']}: {r['from_class']} -> {r['to_class']}"
                         + (f" — {desc}" if desc else ""))
    else:
        lines.append("(없음 — 부트스트랩)")
    lines.append("")
    lines.append("[검수 예시]")
    if feedback:
        for fb in feedback:
            shown = fb["after"] if fb["decision"] in ("approve", "edit") and fb.get("after") \
                else fb["before"]
            shown = {k: v for k, v in (shown or {}).items() if k != "evidence"}
            verdict = {"approve": "승인", "edit": "수정 후 승인", "reject": "기각"}[fb["decision"]]
            lines.append(f"- {verdict}: {json.dumps(shown, ensure_ascii=False)}")
    else:
        lines.append("(없음)")
    lines.append("")
    lines.append("[청크]")
    lines.append(chunk.text)
    return "\n".join(lines)


# ── 모델 호출 ───────────────────────────────────────────────────────────────

def _model_name() -> str:
    configured = os.environ.get("QUALITY_EXTRACT_MODEL", "").strip()
    return (configured or get_settings().minor_model or "gpt-4.1-mini").split(":")[-1]


def logprobs_enabled() -> bool:
    return os.environ.get("QUALITY_EXTRACT_LOGPROBS", "").strip().lower() in ("1", "true", "yes")


def openai_llm(system: str, user: str, want_logprobs: bool) -> Completion:
    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY 가 없어 LLM 추출을 할 수 없습니다.")
    from openai import OpenAI

    kwargs: dict[str, Any] = {"api_key": settings.openai_api_key}
    if settings.openai_base_url:
        kwargs["base_url"] = settings.openai_base_url
    client = OpenAI(**kwargs)
    request: dict[str, Any] = {
        "model": _model_name(),
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
    }
    if want_logprobs:
        request["logprobs"] = True
    try:
        completion = client.chat.completions.create(**request)
    except Exception as exc:
        if not want_logprobs:
            raise
        # reasoning 모델은 logprobs 를 거부한다 — 끄고 다시 부른다(S_freq 만 쓰게 된다).
        logger.info("logprobs unsupported by %s, retrying without: %s", request["model"], exc)
        request.pop("logprobs", None)
        completion = client.chat.completions.create(**request)
    choice = completion.choices[0]
    tokens = None
    content_lp = getattr(getattr(choice, "logprobs", None), "content", None)
    if content_lp:
        tokens = [(t.token, float(t.logprob)) for t in content_lp]
    return Completion(choice.message.content or "", tokens)


# ── 파싱 ────────────────────────────────────────────────────────────────────

def _item_spans(content: str) -> dict[str, list[tuple[int, int]]]:
    """각 섹션 배열의 항목이 content 안에서 차지하는 (시작, 끝) 문자 위치."""

    decoder = json.JSONDecoder()
    spans: dict[str, list[tuple[int, int]]] = {}
    for section in SECTIONS:
        match = re.search(rf'"{section}"\s*:\s*\[', content)
        if not match:
            continue
        pos = match.end()
        items = []
        while pos < len(content):
            while pos < len(content) and content[pos] in " \t\r\n,":
                pos += 1
            if pos >= len(content) or content[pos] == "]":
                break
            try:
                _, end = decoder.raw_decode(content, pos)
            except ValueError:
                break
            items.append((pos, end))
            pos = end
        spans[section] = items
    return spans


def _span_logprob(tokens: list[tuple[str, float]], span: tuple[int, int]) -> float | None:
    offset = 0
    picked = []
    for token, lp in tokens:
        start, end = offset, offset + len(token)
        if end > span[0] and start < span[1]:
            picked.append(lp)
        offset = end
    return confidence.s_logprob(picked)


def parse_completion(completion: Completion) -> dict[str, list[tuple[dict, float | None]]]:
    """{섹션: [(항목, 항목 로그확률 또는 None)]}. 해석 실패면 ValueError·TypeError."""

    text = completion.content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```\w*\n?|```$", "", text).strip()
    data = json.loads(text)
    if not isinstance(data, dict):
        raise TypeError("JSON 객체가 아닙니다")
    spans = _item_spans(text) if completion.tokens else {}
    out: dict[str, list[tuple[dict, float | None]]] = {}
    for section in SECTIONS:
        items = data.get(section) or []
        section_spans = spans.get(section) or []
        parsed = []
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            lp = None
            if completion.tokens and i < len(section_spans) and len(section_spans) == len(items):
                lp = _span_logprob(completion.tokens, section_spans[i])
            parsed.append((item, lp))
        out[section] = parsed
    return out


# ── 후보 만들기 ─────────────────────────────────────────────────────────────

def _ent(raw: Any) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    return {"name": str(raw.get("name") or "").strip(), "class": str(raw.get("class") or "").strip()}


def _to_candidate(section: str, item: dict) -> dict | None:
    if section == "entities":
        cand = {"kind": "entity", "subject": _ent(item), "predicate": ""}
        if item.get("aliases"):
            cand["subject"]["aliases"] = [str(a) for a in item["aliases"] if a][:5]
        return cand
    if section == "relations":
        return {"kind": "relation", "subject": _ent(item.get("subject")),
                "predicate": str(item.get("predicate") or "").strip(),
                "object": _ent(item.get("object"))}
    if section == "properties":
        value = item.get("value")
        unit = str(item.get("unit") or "").strip()
        return {"kind": "property", "subject": _ent(item.get("subject")),
                "predicate": str(item.get("property") or "").strip(),
                "value": value, "unit": unit}
    if section == "tbox_proposals":
        tbox = {k: item.get(k) for k in ("kind", "name", "description", "from_class",
                                         "to_class", "reason") if item.get(k)}
        if tbox.get("kind") not in ("class", "relationship") or not tbox.get("name"):
            return None
        return {"kind": "tbox", "tbox": tbox, "subject": {}, "predicate": ""}
    return None


def _sentence(candidate: dict) -> str:
    s = candidate.get("subject") or {}
    if candidate["kind"] == "relation":
        o = candidate.get("object") or {}
        return f"{s.get('name')} {candidate['predicate']} {o.get('name')}"
    if candidate["kind"] == "property":
        return f"{s.get('name')}의 {candidate['predicate']}은(는) {candidate.get('value')}" \
               f"{candidate.get('unit') or ''}"
    if candidate["kind"] == "tbox":
        t = candidate.get("tbox") or {}
        return f"{t.get('name')}: {t.get('description') or ''}"
    return f"{s.get('name')} ({s.get('class')})"


def extract_chunk(chunk: Chunk, *, schema: dict, feedback: list[dict], skill_body: str,
                  samples: int, llm: LLM, doc: str, header: str = "") -> tuple[list[dict], list[str]]:
    """청크 하나를 M 번 추출해 합친다. (후보 목록, 파싱 오류 목록)."""

    user = build_values(schema, feedback, chunk, header)
    want_lp = logprobs_enabled()
    agg: dict[str, dict] = {}
    errors: list[str] = []
    for _ in range(max(1, samples)):
        try:
            parsed = parse_completion(llm(skill_body, user, want_lp))
        except Exception as exc:  # noqa: BLE001 — 한 샘플 실패는 빈도를 낮출 뿐이다
            errors.append(str(exc)[:200])
            continue
        seen_this_sample: set[str] = set()
        for section, items in parsed.items():
            for item, lp in items:
                cand = _to_candidate(section, item)
                if not cand:
                    continue
                key = store.fingerprint("", cand)
                if key in seen_this_sample:
                    continue
                seen_this_sample.add(key)
                slot = agg.setdefault(key, {"cand": cand, "count": 0, "lps": [], "quotes": []})
                slot["count"] += 1
                if lp is not None:
                    slot["lps"].append(lp)
                quote = str(item.get("quote") or "").strip()
                if quote:
                    slot["quotes"].append(quote)

    out = []
    for slot in agg.values():
        cand = slot["cand"]
        quote = slot["quotes"][0] if slot["quotes"] else ""
        pos = confidence.find_mention(chunk.text, quote) if quote else -1
        evidence = {"doc": doc, "chunk_id": chunk.chunk_id, "page": chunk.page,
                    "quote": quote, "text": chunk.text, "chunk_start": chunk.start}
        if header:
            evidence["header"] = header
        if pos >= 0:
            evidence["start"] = chunk.start + pos
            evidence["end"] = chunk.start + pos + len(quote)
            evidence["sentence"] = sentence_around(chunk.text, pos, pos + len(quote))
        cand["evidence"] = [evidence]
        cand["signals"] = {
            "freq": slot["count"] / max(1, samples),
            "logprob": (sum(slot["lps"]) / len(slot["lps"])) if slot["lps"] else None,
            "quote_found": pos >= 0,
        }
        out.append(cand)
    return out, errors


_SENTENCE_END = re.compile(r"(?<=[.!?。])\s+|(?<=다\.)|\n+")


def sentence_around(text: str, start: int, end: int) -> str:
    """인용 구간을 포함하는 문장(들). 문장 경계를 못 찾으면 인용 앞뒤 120자."""

    bounds = [0] + [m.end() for m in _SENTENCE_END.finditer(text)] + [len(text)]
    lo = max(b for b in bounds if b <= start)
    hi = min(b for b in bounds if b >= end)
    sentence = text[lo:hi].strip()
    if not sentence or len(sentence) > 600:
        sentence = text[max(0, start - 120):end + 120].strip()
    return sentence


def attach_embeddings(chunk: Chunk, candidates: list[dict],
                      embed: Callable[[list[str]], list[list[float]]]) -> None:
    """삼중주 문장 ↔ **근거 문장** 코사인. 임베딩이 0 벡터(실패)면 신호를 넣지 않는다.

    처음에는 청크 전체와 비교했다. 실제 모델 추출에서 원문에 그대로 있고 세 번 모두 나온
    사실도 cos 0.3~0.5 에 머물러(사실 하나 대 1,800자) 자동 적재가 0건이었다. 사실은 문장
    단위로 근거하므로, 인용이 든 문장과 비교한다. 인용을 원문에서 못 찾으면 청크와 비교한다.
    """

    if not candidates:
        return
    bases = []
    for cand in candidates:
        ev = (cand.get("evidence") or [{}])[0]
        bases.append(ev.get("sentence") or chunk.text)
    unique = list(dict.fromkeys(bases))
    try:
        vectors = embed(unique + [_sentence(c) for c in candidates])
    except Exception:  # noqa: BLE001
        return
    if len(vectors) != len(unique) + len(candidates):
        return
    base_vec = dict(zip(unique, vectors[:len(unique)]))
    for cand, base, vec in zip(candidates, bases, vectors[len(unique):]):
        ref = base_vec.get(base)
        if ref and any(ref[:16]) and vec and any(vec[:16]):
            cand["signals"]["cos"] = confidence.cosine(vec, ref)


def _skill_body() -> str:
    from ..agent_session.skill_registry import load_skill

    return load_skill(SKILL_NAME).body


def run_extraction(schema_id: str, text: str, *, doc: str = "document", actor: str = "",
                   samples: int | None = None, llm: LLM | None = None,
                   embed: Callable[[list[str]], list[list[float]]] | None = None,
                   deps: pipeline.Deps | None = None, max_chunks: int = 200,
                   on_progress: Callable[[int, int], None] | None = None) -> dict:
    """문서 텍스트 → 청크 → 후보 → 게이트·점수 → 분기. 실행 통계를 돌려준다."""

    from ..agent_session import session_store
    from ..ontology.embedding import embed_texts

    schema = session_store.get_schema(schema_id)
    if not schema:
        raise ValueError(f"스키마를 찾을 수 없습니다: {schema_id}")
    policy: QualityPolicy = store.get_policy(schema_id)
    m = samples or policy.samples
    llm = llm or openai_llm
    embed = embed or embed_texts
    feedback = store.recent_feedback(schema_id, limit=8)
    skill_body = _skill_body()

    chunks = chunk_text(text, doc)[:max_chunks]
    # 문서 머리말(제목·상품명) — "본 증권" 같은 지시어를 정식 이름으로 풀 단서다. 값이지 지시문이 아니다.
    header = f"문서: {doc}\n" + re.sub(r"[ \t]{2,}", " ", text[:HEADER_CHARS]).strip()
    run_id = store.start_run(schema_id, "llm_extract", doc, policy, actor or pipeline.AUTO_ACTOR)
    totals = {"chunks": len(chunks), "samples": m, "total": 0, "auto_ingested": 0, "pending": 0,
              "dlq": 0, "preserved": 0, "write_failed": 0, "parse_errors": 0, "by_reason": {}}
    for index, chunk in enumerate(chunks):
        candidates, errors = extract_chunk(chunk, schema=schema, feedback=feedback,
                                           skill_body=skill_body, samples=m, llm=llm, doc=doc,
                                           header=header)
        if errors and not candidates and len(errors) >= m:
            store.add_dlq(schema_id, stage="extract", reason_code="PARSE_JSON",
                          payload={"chunk_id": chunk.chunk_id, "doc": doc, "text": chunk.text},
                          detail=" | ".join(errors[:3]), source_ref=f"{doc}#{chunk.chunk_id}")
            totals["parse_errors"] += 1
            totals["dlq"] += 1
        attach_embeddings(chunk, candidates, embed)
        stats = pipeline.process(schema_id, candidates, run_id=run_id,
                                 actor=pipeline.AUTO_ACTOR, policy=policy, deps=deps,
                                 source_ref=f"{doc}#{chunk.chunk_id}")
        for key in ("total", "auto_ingested", "pending", "dlq", "preserved", "write_failed"):
            totals[key] += stats[key]
        for code, n in stats["by_reason"].items():
            totals["by_reason"][code] = totals["by_reason"].get(code, 0) + n
        if on_progress:
            on_progress(index + 1, len(chunks))
    store.finish_run(run_id, totals)
    return {"run_id": run_id, **totals}
