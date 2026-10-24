"""엔티티 해소(ER) — 후보 생성 → 크로스 인코더 재순위 → 판정.

에이전트는 "ELS-2417 (한빛 ELS 제2417회)", "운용지침 12조 2항", "코스피200" 처럼 **말**로 가리킨다.
그래프 탐색과 SQL 은 **키**(`product_code='ELS-2417'`, `clause_id=...`)에서 시작한다. 그 사이를 잇는 것이
이 모듈이다.

## 이전 방식에서 무엇이 틀렸나 (`graph_schema.resolve_entities` — 기준선으로 남겨 둔다)

1. **문장 전체를 부분 문자열로 찾았다.** `"ELS-2417 (한빛 ELS 제2417회)"` 를 통째로 CONTAINS 하면
   어떤 속성에도 들어 있지 않다 — 1편 실행에서 실제로 0건이 나왔다.
2. **가상 클래스는 아예 찾지 못했다.** 상품·고객처럼 데이터소스에 바인딩된 클래스는 그래프에 노드가
   없다(`:_Entity` 가 없다). 어휘·벡터 검색 둘 다 그래프만 봤다.
3. **순위를 매기지 않았다.** 찾은 순서가 곧 답이었고, "확신이 없다"고 말할 방법이 없었다.

## 단계

1. **클래스 라우팅** — 클래스가 주어지지 않으면 크로스 인코더로 *클래스 설명*과 (언급 + 맥락)을 맞춰
   가능성 높은 가상 클래스 몇 개만 고른다. 바인딩 테이블마다 SQL 을 날리지 않기 위해서다.
2. **후보 생성 (재현율)** — 서로 다른 신호를 합친다.
   - 어휘: 문장 전체 + **토큰** 단위(`ELS-2417`, `2417`, `한빛`, `12조` …) — 그래프 노드
   - 벡터: 언급을 임베딩해 `entity_embedding_vector` 에서 근접 노드 (문서 유래 엔티티)
   - SQL: 가상 클래스의 바인딩 테이블에서 레이블·키 컬럼 LIKE — 원천 DB 를 그 자리에서 읽는다
3. **재순위 (정밀도)** — 크로스 인코더(`services/reranker`, 기본 bge-reranker-v2-m3)가 (언급 + 맥락,
   후보 설명)을 **한 번에 함께** 읽어 0~1 관련도를 낸다. 벡터 검색은 둘을 따로 임베딩해 거리만 보므로
   "제2417회"와 "제2388회", "2026-07 제12조 ②"와 "2025-01 제12조 ②" 를 가르지 못한다.
4. **판정** — 1위 점수가 임계 이상이고 2위와의 차이가 충분하면 `resolved`, 차이가 작으면 `ambiguous`
   (후보를 돌려주고 되묻게 한다), 1위가 하한 미만이면 `no_match` — **모르면 모른다고** 말한다.

재순위 서비스가 내려가 있으면 후보 생성만으로 동작하고 `resolution.reranker = "unavailable"` 을 남긴다.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import httpx

RERANK_URL = os.environ.get("ER_RERANK_URL", "http://127.0.0.1:8095")
THRESHOLD = float(os.environ.get("ER_RESOLVE_THRESHOLD", "0.5"))
LOW = float(os.environ.get("ER_ABSTAIN_BELOW", "0.2"))
MARGIN = float(os.environ.get("ER_AMBIGUITY_MARGIN", "0.15"))
ROUTE_TOP = int(os.environ.get("ER_ROUTE_TOP_CLASSES", "5"))
PER_SOURCE = 15
EMBED_TIMEOUT = float(os.environ.get("ER_EMBED_TIMEOUT_SEC", "6"))
SQL_TIMEOUT = int(os.environ.get("ER_SQL_TIMEOUT_SEC", "5"))
ROUTE_BUDGET = float(os.environ.get("ER_ROUTE_BUDGET_SEC", "6"))
RERANK_POOL = int(os.environ.get("ER_RERANK_POOL", "40"))

_TOKEN = re.compile(r"[A-Za-z]+-?\d+|[A-Za-z0-9가-힣&]+")
_STOP = {"의", "및", "그", "이", "저", "건", "것", "제", "회", "호", "번", "고객", "상품", "계좌", "문서"}


def _tokens(text: str) -> list[str]:
    """검색용 토큰. 코드(`ELS-2417`)·숫자(`2417`)·한글 단어를 뽑고, 조사 수준의 잡음은 버린다.

    `제2417회` 처럼 숫자를 감싼 표기는 숫자만 따로 하나 더 넣는다 — 원장에는 `ELS-2417`,
    문서에는 `제2417회`, 사람은 `2417회차` 라고 쓴다. 공통분모는 숫자다.
    """

    out: list[str] = []
    for raw in _TOKEN.findall(text or ""):
        tok = raw.strip()
        if len(tok) < 2 or tok in _STOP:
            continue
        out.append(tok)
        digits = re.findall(r"\d{2,}", tok)
        for d in digits:
            if d != tok:
                out.append(d)
        # 한글 접두 '제'·접미 '회/조/항/호' 를 떼어 낸 형태도 (예: 제12조 → 12조)
        m = re.match(r"^제?(\d+)(조|항|회|호)$", tok)
        if m:
            out.append(m.group(1) + m.group(2))
    seen, uniq = set(), []
    for t in out:
        k = t.lower()
        if k not in seen:
            seen.add(k)
            uniq.append(t)
    return uniq[:8]


def _sql_quote(text: str) -> str:
    return text.replace("'", "''").replace("\\", "")


# ── 원천 SQL (시간 상한) ──────────────────────────────────────────────────────
from concurrent.futures import ThreadPoolExecutor, TimeoutError as _FutTimeout

_POOL = ThreadPoolExecutor(max_workers=10, thread_name_prefix="er-sql")


def _run_sql(prepared: str, ds: str) -> dict:
    """`run_direct_sql` 에 **실제** 시간 상한을 건다. 그 함수의 max_seconds 는 서버에 주는 힌트이고
    클라이언트 타임아웃은 전역 설정을 따른다 — 느린 원천 하나가 해소 전체를 붙잡지 않게 한다."""

    from ..ontology import datasource_exec

    fut = _POOL.submit(datasource_exec.run_direct_sql, prepared, ds, SQL_TIMEOUT)
    try:
        return fut.result(timeout=SQL_TIMEOUT + 1)
    except _FutTimeout:
        return {"status": "error", "error": f"{SQL_TIMEOUT}초 안에 끝나지 않아 건너뜀"}


# ── 재순위 서비스 ────────────────────────────────────────────────────────────

def rerank(query: str, documents: list[str]) -> list[float] | None:
    if not documents:
        return []
    try:
        r = httpx.post(f"{RERANK_URL}/rerank", json={"query": query, "documents": documents}, timeout=30)
        r.raise_for_status()
        return [float(s) for s in r.json()["scores"]]
    except Exception:  # noqa: BLE001 - 서비스 부재는 정상 상태 (재순위 없이 동작)
        return None


# ── 후보 표현 ────────────────────────────────────────────────────────────────

def _describe(cls: str, props: dict, class_gloss: str, label: str | None = None) -> str:
    """크로스 인코더가 읽을 후보 문장 — 클래스의 뜻 + 사람이 읽는 이름 + **본문** + 나머지 속성 일부.

    본문(text·content·description)을 앞에 둔다. 처음엔 속성 순서대로 붙이고 길이로 잘랐더니
    조항의 원문이 잘려 나가 조항 해소 적중이 7/8 → 2/8 로 떨어졌다(실측). 판정의 근거는 본문이다.
    """

    name = props.get("name") or props.get("title") or label or ""
    parts = [f"[{cls}] {class_gloss[:90]}".strip(), str(name)]
    body_keys = ("text", "content", "description", "title", "article", "status")
    for k in body_keys:
        v = props.get(k)
        if v not in (None, "") and str(v) != str(name):
            parts.append(f"{k}={str(v)[:200]}")
    skip = set(body_keys) | {"name", "embedding", "created_at", "updated_at"}
    for k, v in props.items():
        if k in skip or v in (None, ""):
            continue
        parts.append(f"{k}={str(v)[:60]}")
        if sum(len(p) for p in parts) > 420:
            break
    return " | ".join(p for p in parts if p)


def _candidate_key(c: dict) -> str:
    return f"{c['class_name']}::{json.dumps(c.get('key') or c.get('properties'), sort_keys=True, default=str)}"


# ── 메인 ────────────────────────────────────────────────────────────────────

def resolve(text: str, class_name: str | None = None, limit: int = 5, context: str = "") -> dict:
    from . import graph_schema as gs

    t0 = time.time()
    query = (text or "").strip()
    if not query:
        return {"error": "찾을 이름(text)이 필요합니다.", "matches": []}
    # 발행 레지스트리 기준 — 가상 클래스는 그래프에 노드(라벨)가 없어 `schema_api_classes()`
    # (라벨 ∩ 레지스트리)에서 빠진다. 1편에서 "Product" 해소가 실패한 원인 중 하나다.
    published = dict(gs.schema_api_classes())
    for r in gs._read("MATCH (:_OntologyModel)-[:HAS_CLASS]->(c:_OntologyClass) "
                      "OPTIONAL MATCH (c)-[:HAS_BINDING]->(b:_OntologyBinding) "
                      "RETURN DISTINCT c.class_name AS n, b.key_columns AS k"):
        if r.get("n") and r["n"] not in published:
            published[r["n"]] = gs._loads(r.get("k"), []) or []
    if class_name and class_name not in published:
        return {"error": f"'{class_name}' 은 발행된 클래스가 아닙니다.",
                "known_classes": sorted(published), "matches": []}
    cap = max(1, min(int(limit or 5), 20))
    ce_query = query if not context else f"{query} — 맥락: {context}"
    tokens = _tokens(query)
    trace: dict[str, Any] = {"tokens": tokens, "stages": []}

    glosses = _class_glosses(gs)
    targets = [class_name] if class_name else sorted(published)
    bindings = _bindings_for(gs, targets)

    # 1) 클래스 라우팅 — 가상 클래스 SQL 대상을 좁힌다
    virtual_targets = list(bindings)
    route_scores = {}
    if not class_name and len(virtual_targets) > ROUTE_TOP:
        # 값 견본은 캐시가 비어 있으면 원천을 읽는다 — 전체 예산을 넘으면 나머지는 설명만으로.
        t_route = time.time()
        docs = []
        for c in virtual_targets:
            prof = _value_profile(bindings[c]) if time.time() - t_route < ROUTE_BUDGET else \
                _PROFILE_CACHE.get(_profile_key(bindings[c]), (0, ""))[1]
            docs.append(f"[{c.split('#')[0]}] {bindings[c].get('description') or glosses.get(c.split('#')[0], '')}"
                        f" 예: {prof}")
        s = rerank(ce_query, docs)
        if s is not None:
            ranked = sorted(zip(virtual_targets, s), key=lambda x: -x[1])
            route_scores = {c: round(v, 4) for c, v in ranked[:ROUTE_TOP * 2]}
            virtual_targets = [c for c, _ in ranked[:ROUTE_TOP]]
        trace["stages"].append({"stage": "route", "at_ms": round((time.time() - t0) * 1000), "kept": virtual_targets, "scores": route_scores})

    cands: dict[str, dict] = {}

    def add(c: dict, source: str, score: float | None = None):
        k = _candidate_key(c)
        cur = cands.setdefault(k, {**c, "retrieved_by": [], "retrieval_scores": {}})
        if source not in cur["retrieved_by"]:
            cur["retrieved_by"].append(source)
        if score is not None:
            cur["retrieval_scores"][source] = round(float(score), 4)

    # 2-a) 어휘 — 그래프 노드 (문장 전체 + 토큰)
    searchable = gs._searchable_properties(targets)
    lex_n = 0
    for target in targets:
        names = searchable.get(target) or []
        if not names:
            continue
        terms = [query] + tokens
        clause = " OR ".join(
            f"toLower(toString(n.`{p}`)) CONTAINS toLower(t)" for p in names
        )
        rows = gs._read(
            f"UNWIND $terms AS t MATCH (n:_Entity:`{target}`) WHERE {clause} "
            "WITH n, count(DISTINCT t) AS hits RETURN n, elementId(n) AS _element_id, hits "
            "ORDER BY hits DESC LIMIT $limit",
            {"terms": terms, "limit": PER_SOURCE},
        )
        for row in rows:
            props = {k: v for k, v in dict(row.get("n") or {}).items() if k != "embedding"}
            add({"class_name": target, "_element_id": row.get("_element_id"), "properties": props,
                 "binding_kind": "materialized"}, "lexical", row.get("hits"))
            lex_n += 1
    trace["stages"].append({"stage": "lexical", "at_ms": round((time.time() - t0) * 1000), "candidates": lex_n})

    # 2-b) 벡터 — 문서 유래 노드
    vec_n = 0
    try:
        from ..ontology.embedding import embed_text

        fut = _POOL.submit(embed_text, query)
        try:
            vec = fut.result(timeout=EMBED_TIMEOUT)
        except _FutTimeout:
            vec = [0.0] * 10
            trace["vector_error"] = f"임베딩이 {EMBED_TIMEOUT:.0f}초 안에 끝나지 않아 벡터 경로를 건너뜀"
        if not all(v == 0.0 for v in vec[:10]):
            rows = gs._read(
                "CALL db.index.vector.queryNodes('entity_embedding_vector', $k, $vec) "
                "YIELD node, score WITH node, score "
                "WHERE any(l IN labels(node) WHERE l IN $classes) "
                "RETURN [l IN labels(node) WHERE l <> '_Entity' AND l IN $classes][0] AS class_name, "
                "       node, score, elementId(node) AS _element_id",
                {"k": PER_SOURCE, "vec": vec, "classes": targets},
            )
            for row in rows:
                props = {k: v for k, v in dict(row.get("node") or {}).items() if k != "embedding"}
                add({"class_name": row.get("class_name"), "_element_id": row.get("_element_id"),
                     "properties": props, "binding_kind": "materialized"}, "vector", row.get("score"))
                vec_n += 1
    except Exception as exc:  # noqa: BLE001
        trace["vector_error"] = str(exc)[:120]
    trace["stages"].append({"stage": "vector", "at_ms": round((time.time() - t0) * 1000), "candidates": vec_n})

    # 2-c) SQL — 가상 클래스의 원천 테이블
    sql_n, sql_log = 0, []
    if tokens or query:
        from ..ontology import datasource_exec
        all_b = gs.all_bindings()

        def _one(slot):
            b = bindings[slot]
            cls = b.get("_class", slot)
            cols = _text_columns(b)
            if not cols:
                return cls, b, None, None
            terms = [query] + tokens
            where = " OR ".join(
                f"LOWER({c}) LIKE LOWER('%{_sql_quote(t)}%')" for c in cols for t in terms
            )
            table = f"{b['source_schema']}.{b['table_name']}" if b.get("source_schema") else b["table_name"]
            try:
                prepared, ds = datasource_exec.prepare_scoped_adhoc_sql(
                    f"SELECT * FROM {table} WHERE {where}", all_b, PER_SOURCE)
            except Exception as exc:  # noqa: BLE001
                return cls, b, table, {"status": "error", "error": str(exc)}
            return cls, b, table, datasource_exec.run_direct_sql(prepared, ds, SQL_TIMEOUT)

        # 테이블마다 원천을 한 번씩 읽는다 — 서로 독립이므로 동시에, 전체에 시간 상한
        futs = [_POOL.submit(_one, slot) for slot in virtual_targets]
        deadline = time.time() + SQL_TIMEOUT + 1
        for fut in futs:
            try:
                cls, b, table, out = fut.result(timeout=max(0.1, deadline - time.time()))
            except _FutTimeout:
                sql_log.append({"class": "?", "error": f"{SQL_TIMEOUT}초 초과로 건너뜀"})
                continue
            if out is None:
                continue
            if out.get("status") != "ok":
                sql_log.append({"class": cls, "error": str(out.get("error"))[:120]})
                continue
            columns = out.get("columns") or []
            keys = b.get("key_columns") or []
            for r in out.get("rows") or []:
                row = dict(zip(columns, r)) if isinstance(r, (list, tuple)) else dict(r)
                key = {k: row.get(k) for k in keys} if keys else None
                lab = b.get("label_property")
                add({"class_name": cls, "properties": row, "key": key, "binding_kind": "virtual",
                     "label": str(row.get(lab)) if lab and row.get(lab) is not None else None,
                     "source": {"datasource": b.get("datasource"), "table": table}}, "sql")
                sql_n += 1
            sql_log.append({"class": cls, "rows": out.get("row_count")})
    trace["stages"].append({"stage": "sql", "at_ms": round((time.time() - t0) * 1000), "candidates": sql_n, "tables": sql_log})

    # 3) 재순위 — 후보가 많으면 검색 신호로 먼저 줄인다(크로스 인코더는 쌍마다 계산하므로).
    #    서로 다른 경로가 같이 찾은 후보, 어휘 적중이 많은 후보, SQL 로 원천에서 찾은 후보를 먼저 둔다.
    items = list(cands.values())
    def _prior(c):
        rs = c["retrieval_scores"]
        return (-len(c["retrieved_by"]), -(1 if "sql" in c["retrieved_by"] else 0),
                -(rs.get("lexical") or 0), -(rs.get("vector") or 0))
    items.sort(key=_prior)
    pooled_out = max(0, len(items) - RERANK_POOL)
    items = items[:RERANK_POOL]
    docs = [_describe(c["class_name"], c["properties"], glosses.get(c["class_name"], ""), c.get("label"))
            for c in items]
    scores = rerank(ce_query, docs)
    reranked = scores is not None
    if reranked:
        for c, s in zip(items, scores):
            c["score"] = round(s, 4)
        items.sort(key=lambda c: -c["score"])
    else:
        # 재순위 없이: 어휘 적중 수 → 벡터 점수 순
        items.sort(key=lambda c: (-(c["retrieval_scores"].get("lexical") or 0),
                                  -(c["retrieval_scores"].get("vector") or 0)))
    trace["stages"].append({"stage": "rerank", "at_ms": round((time.time() - t0) * 1000), "candidates": len(items), "pruned_before_rerank": pooled_out,
                           "reranker": reranked})

    # 4) 판정
    status, top, second = "no_match", None, None
    if items:
        top = items[0].get("score")
        second = items[1].get("score") if len(items) > 1 else 0.0
        if not reranked:
            status = "unranked"
        elif top < LOW:
            status = "no_match"
        elif top >= THRESHOLD and (top - (second or 0)) >= MARGIN:
            status = "resolved"
        else:
            status = "ambiguous"

    matches = items[:cap] if status != "no_match" else []
    for m in matches:
        m.pop("retrieval_scores", None) if not m.get("retrieval_scores") else None
    result = {
        "query": query,
        "context": context or None,
        "resolution": {
            "status": status,
            "top_score": top, "second_score": second,
            "threshold": THRESHOLD, "abstain_below": LOW, "margin": MARGIN,
            "reranker": "bge-reranker-v2-m3" if reranked else "unavailable",
            "elapsed_ms": round((time.time() - t0) * 1000),
        },
        "matches": matches,
        "count": len(matches),
        "considered": len(items),
        "trace": trace,
        "key_columns": {t: published.get(t, []) for t in ([class_name] if class_name else
                                                          sorted({m["class_name"] for m in matches}))},
    }
    if status == "no_match":
        result["note"] = ("확신할 수 있는 후보가 없습니다(1위 관련도 "
                          f"{top if top is not None else '-'} < {LOW}). 이름을 바꾸거나 class_name 을 지정하세요.")
        result["nearest"] = [{"class_name": c["class_name"], "score": c.get("score"),
                              "label": _label(c)} for c in items[:3]]
    elif status == "ambiguous":
        result["note"] = ("후보가 여럿입니다 — 1·2위 차이가 작거나 1위가 임계 미만입니다. "
                          "사용자에게 확인하거나 맥락(context)을 더 주세요.")
    return result


def _label(c: dict) -> str:
    if c.get("label"):
        return str(c["label"])
    p = c.get("properties") or {}
    for k in ("name", "title", "product_name", "underlying_name", "cust_name", "grade_name"):
        if p.get(k):
            return str(p[k])
    return json.dumps(c.get("key") or {}, ensure_ascii=False)


def _text_columns(b: dict) -> list[str]:
    """LIKE 를 걸 컬럼 — 레이블·키, 그리고 이름 같아 보이는 문자열 컬럼 몇 개."""

    cols: list[str] = []
    for c in [b.get("label_property")] + list(b.get("key_columns") or []):
        if c and c not in cols:
            cols.append(c)
    for m in b.get("column_map") or []:
        col = (m or {}).get("column") if isinstance(m, dict) else None
        if col and re.search(r"name|nm|title|code|cd$|_no$", col) and col not in cols:
            cols.append(col)
    return [c for c in cols if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", c)][:4]


_BINDING_CACHE: dict[str, Any] = {"at": 0.0, "data": {}}


def _bindings_for(gs, targets: list[str]) -> dict[str, dict]:
    """클래스 → 바인딩. 발행이 바뀌지 않는 한 같으므로 1분 캐시한다(매 호출 클래스마다 Cypher 2회였다)."""

    if time.time() - _BINDING_CACHE["at"] > 60:
        _BINDING_CACHE.update(at=time.time(), data={})
    cache = _BINDING_CACHE["data"]
    out: dict[str, dict] = {}
    for t in targets:
        if t not in cache:
            try:
                found = [gs.get_binding(t)]
            except gs.AmbiguousClass as amb:
                # 같은 클래스명이 여러 발행 모델에 있다(예: 공급망 Customer · 증권 Customer).
                # 하나를 임의로 고르지 않고 **모두** 후보 원천으로 쓴다 — 어느 쪽인지는 재순위가 가린다.
                found = [gs.get_binding(t, sn) for sn in amb.schema_names]
            except Exception:  # noqa: BLE001
                found = []
            cache[t] = [x for x in found if x and x.get("table_name")]
        for i, b in enumerate(cache[t]):
            out[t if i == 0 else f"{t}#{i}"] = {**b, "_class": t}
    return out


_PROFILE_CACHE: dict[str, tuple[float, str]] = {}
PROFILE_TTL = int(os.environ.get("ER_PROFILE_TTL_SEC", "900"))


def _profile_key(b: dict) -> str:
    return f"{b.get('datasource')}:{b.get('source_schema')}.{b.get('table_name')}.{b.get('label_property')}"


def _value_profile(b: dict) -> str:
    """가상 클래스의 **값 견본** — 레이블 컬럼 값 몇 개.

    클래스 설명만으로 라우팅하면 "DLS 2210" 처럼 맥락 없이 코드만 온 언급이 어느 클래스인지
    알 수 없다(실측: 상품 테이블이 후보에서 빠져 no_match). 설명 옆에 실제 값 몇 개를 붙이면
    크로스 인코더가 "이 표에는 '한빛 DLS 제2210회' 같은 것이 들어 있다"를 보고 고른다.
    원천 DB 를 클래스당 한 번 읽고 캐시한다.
    """

    lab = b.get("label_property")
    if not lab or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", lab):
        return ""
    hit = _PROFILE_CACHE.get(_profile_key(b))
    if hit and time.time() - hit[0] < PROFILE_TTL:
        return hit[1]
    table = f"{b['source_schema']}.{b['table_name']}" if b.get("source_schema") else b["table_name"]
    text = ""
    try:
        from ..ontology import datasource_exec
        from . import graph_schema as gs

        prepared, ds = datasource_exec.prepare_scoped_adhoc_sql(
            f"SELECT {lab} FROM {table}", gs.all_bindings(), 12)
        # DISTINCT 를 쓰지 않는다 — 큰 테이블에서 전체를 훑어 MindsDB 경유로 16분이 걸렸다(실측).
        out = _run_sql(prepared, ds)
        if out.get("status") == "ok":
            vals = [str(r[0] if isinstance(r, (list, tuple)) else next(iter(dict(r).values())))
                    for r in out.get("rows") or []]
            text = ", ".join(v for v in vals if v and v != "None")[:300]
    except Exception:  # noqa: BLE001
        text = ""
    _PROFILE_CACHE[_profile_key(b)] = (time.time(), text)
    return text


_GLOSS_CACHE: dict[str, Any] = {"at": 0.0, "data": {}}


def _class_glosses(gs) -> dict[str, str]:
    if time.time() - _GLOSS_CACHE["at"] < 60:
        return _GLOSS_CACHE["data"]
    rows = gs._read("MATCH (c:_OntologyClass) RETURN c.class_name AS n, c.description AS d")
    data: dict[str, str] = {}
    for r in rows:
        if r.get("n") and r.get("d") and r["n"] not in data:
            data[r["n"]] = str(r["d"])[:160]
    _GLOSS_CACHE.update(at=time.time(), data=data)
    return data
