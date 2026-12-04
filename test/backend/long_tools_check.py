"""오래 걸리는 도구 — agent-bridge 가 이벤트 루프를 막지 않고 진행 알림을 보내는지, 추출이 동시에 도는지.

`runtime/studio` 의 파이썬으로 돈다(데이터베이스 불필요): test/backend-long-tools.test.js 가 부른다.
    PYTHONPATH=runtime/studio/app runtime/studio/python/bin/python3 test/backend/long_tools_check.py
"""

import asyncio
import json
import os
import sys
import threading
import time

os.environ["AGENT_BRIDGE_HEARTBEAT_SECONDS"] = "0.3"

from mcp import types  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402
from mcp.shared.memory import create_connected_server_and_client_session as connect  # noqa: E402

from backend.src.modules.agent_bridge_mcp import server as bridge  # noqa: E402
from backend.src.modules.quality import extraction, pipeline  # noqa: E402
from backend.src.shared import progress  # noqa: E402

results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(("ok   " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)


# ── 1. 브리지 ────────────────────────────────────────────────────────────────

def slow(seconds: float, label: str = "x", steps: int = 0) -> str:
    """Blocks like a long extraction."""
    for i in range(steps):
        time.sleep(seconds / steps)
        progress.report(i + 1, steps, f"단계 {i + 1}/{steps}")
    if not steps:
        time.sleep(seconds)
    return json.dumps({"label": label, "thread": threading.current_thread().name})


def until_cancelled(limit: float) -> str:
    """Runs until the caller goes away."""
    t0 = time.time()
    while time.time() - t0 < limit:
        if progress.cancelled():
            until_cancelled.saw = True
            return "cancelled"
        time.sleep(0.05)
    return "ran out"


until_cancelled.saw = False


async def quick(n: int) -> str:
    """Already async — left alone."""
    return str(n * 2)


def make(wrap: bool) -> FastMCP:
    mcp = FastMCP("check")
    for fn in (slow, until_cancelled, quick):
        mcp.add_tool(fn)
    if wrap:
        make.changed = bridge.run_off_the_loop(mcp)
    return mcp


async def bridge_checks():
    plain, wrapped = make(False), make(True)
    check("동기 도구만 바꾼다", make.changed == 2, f"changed={make.changed}")
    async with connect(plain._mcp_server) as a, connect(wrapped._mcp_server) as b:
        ta, tb = (await a.list_tools()).tools, (await b.list_tools()).tools
        same = [(t.name, t.description, t.inputSchema) for t in ta] == \
               [(t.name, t.description, t.inputSchema) for t in tb]
        check("도구 정의(이름·설명·인자 스키마)가 그대로다", same)

        async def lag(stop):
            worst = 0.0
            while not stop.is_set():
                t = time.monotonic()
                await asyncio.sleep(0.02)
                worst = max(worst, time.monotonic() - t - 0.02)
            return worst

        # 감싸지 않은 서버: 도구가 도는 동안 루프가 멈춘다 (고치기 전의 모습)
        stop = asyncio.Event()
        ticker = asyncio.ensure_future(lag(stop))
        await a.call_tool("slow", {"seconds": 1.0})
        stop.set()
        before = await ticker
        # 감싼 서버: 루프가 계속 돈다, 진행 알림이 온다
        notes = []

        async def on_progress(done, total, message):
            notes.append((done, total, message))

        stop = asyncio.Event()
        ticker = asyncio.ensure_future(lag(stop))
        out = await b.call_tool("slow", {"seconds": 1.5, "label": "가"}, progress_callback=on_progress)
        stop.set()
        after = await ticker
        body = json.loads(out.content[0].text)
        check("고치기 전에는 루프가 멈춘다(대조)", before > 0.8, f"lag {before:.2f}s")
        check("고친 뒤에는 루프가 멈추지 않는다", after < 0.3, f"lag {after:.2f}s")
        check("결과가 그대로 돌아온다", body["label"] == "가" and not out.isError, str(body))
        check("작업 스레드에서 돈다", body["thread"] != threading.current_thread().name, body["thread"])
        check("조용한 도구에도 진행 알림이 간다", len(notes) >= 3 and "실행 중" in (notes[0][2] or ""),
              f"{len(notes)}개, 첫 알림 {notes[:1]}")
        check("progress 값이 늘어난다", all(x[0] < y[0] for x, y in zip(notes, notes[1:])))

        notes.clear()
        await b.call_tool("slow", {"seconds": 1.2, "steps": 3}, progress_callback=on_progress)
        check("도구가 알린 말이 전해진다", any("단계" in (n[2] or "") for n in notes), str(notes[-2:]))

        # 두 호출이 겹쳐 돈다 (전에는 하나가 끝나야 다음이 시작됐다)
        t0 = time.monotonic()
        await asyncio.gather(b.call_tool("slow", {"seconds": 1.0}), b.call_tool("slow", {"seconds": 1.0}),
                             b.call_tool("quick", {"n": 4}))
        both = time.monotonic() - t0
        check("도구 호출이 겹쳐 돈다", both < 1.7, f"{both:.2f}s")

        bad = await b.call_tool("slow", {"seconds": "오래"})
        check("인자 검증은 그대로다", bad.isError)

        # 부른 쪽이 떠나면 도구가 알아챈다
        request_id = b._request_id  # 다음 요청의 번호
        task = asyncio.ensure_future(b.call_tool("until_cancelled", {"limit": 5}))
        await asyncio.sleep(0.5)
        await b.send_notification(types.ClientNotification(types.CancelledNotification(
            params=types.CancelledNotificationParams(requestId=request_id, reason="idle"))))
        task.cancel()
        try:
            await task
        except BaseException:  # noqa: BLE001
            pass
        for _ in range(40):
            if until_cancelled.saw:
                break
            await asyncio.sleep(0.05)
        check("부른 쪽이 떠나면 도구가 안다", until_cancelled.saw)


asyncio.run(bridge_checks())

# 실제 구축 모드 서버: 등록된 도구가 전부 비동기 실행이 됐는지
real = bridge.build_server("build")
tools = real._tool_manager.list_tools()
check("구축 모드 도구가 전부 루프 밖에서 돈다", tools and all(t.is_async for t in tools),
      f"{len(tools)}개: extract_triples={'extract_triples' in [t.name for t in tools]}")

# ── 2. 추출 ──────────────────────────────────────────────────────────────────

SCHEMA = {"id": "s1", "name": "법", "classes": [{"class_name": "Article", "properties": []}], "relationships": []}
TEXT = "\n\n".join(f"제{i}조(시험) 사업자는 {i}번 의무를 지켜야 한다. " + "가" * 900 for i in range(1, 13))
log = {"calls": 0, "peak": 0, "now": 0, "processed": [], "finished": None}
lock = threading.Lock()


def fake_llm(system, user, want_lp):
    with lock:
        log["calls"] += 1
        log["now"] += 1
        log["peak"] = max(log["peak"], log["now"])
    time.sleep(0.25)
    with lock:
        log["now"] -= 1
    found = extraction.re.findall(r"제(\d+)조\(시험\)", user)  # 머리말에도 제1조가 있다 — 조각은 맨 끝이다
    name = f"제{found[-1]}조" if found else "?"
    return extraction.Completion(json.dumps(
        {"entities": [{"name": name, "class": "Article", "quote": f"{name}(시험)"}],
         "relations": [], "properties": [], "tbox_proposals": []}, ensure_ascii=False))


class FakeStore:
    fingerprint = staticmethod(extraction.store.fingerprint)

    def get_policy(self, schema_id):
        from backend.src.modules.quality.policy import QualityPolicy
        return QualityPolicy()

    def recent_feedback(self, schema_id, limit=8):
        return []

    def start_run(self, *a, **k):
        return "run_x"

    def finish_run(self, run_id, totals):
        log["finished"] = dict(totals)

    def add_dlq(self, *a, **k):
        pass


def fake_process(schema_id, candidates, **k):
    log["processed"].append([c.get("name") or (c.get("entity") or {}).get("name") or str(c)[:40] for c in candidates])
    return {"total": len(candidates), "auto_ingested": len(candidates), "pending": 0, "dlq": 0,
            "preserved": 0, "write_failed": 0, "by_reason": {}}


from backend.src.modules.agent_session import session_store  # noqa: E402

extraction.store = FakeStore()
extraction._skill_body = lambda: "지시문"
session_store.get_schema = lambda schema_id: SCHEMA
pipeline_process, pipeline.process = pipeline.process, fake_process


def run(workers, **kw):
    log.update(calls=0, peak=0, now=0, processed=[], finished=None)
    t0 = time.monotonic()
    stats = extraction.run_extraction("s1", TEXT, doc="법.txt", llm=fake_llm, embed=lambda xs: [[0.0] for _ in xs],
                                      workers=workers, **kw)
    return stats, time.monotonic() - t0, [list(x) for x in log["processed"]]


chunks = len(extraction.chunk_text(TEXT, "법.txt"))
s1, t1, order1 = run(1)
s4, t4, order4 = run(4)
check("차례로 돌린 것과 결과가 같다", order1 == order4 and {k: s1[k] for k in ("chunks", "total")} ==
      {k: s4[k] for k in ("chunks", "total")}, f"청크 {chunks}, 후보 {s4['total']}")
check("호출 수는 청크 × 표본", log["calls"] == chunks * s4["samples"], f"{log['calls']} = {chunks}×{s4['samples']}")
check("동시에 4개까지만 돈다", log["peak"] == 4, f"peak {log['peak']}")
check("4배 가까이 빨라진다", t4 < t1 / 3, f"{t1:.1f}s → {t4:.1f}s")

s, _, _ = run(4, max_chunks=2)
check("잘린 문서를 알린다", s.get("truncated") and s["chunks_total"] == chunks and s["chunks"] == 2
      and s["chars_total"] == len(TEXT), json.dumps({k: s[k] for k in s if k.startswith("ch") or k == "truncated"}))
s, _, _ = run(4)
check("안 잘리면 말하지 않는다", "truncated" not in s and "cancelled" not in s)

# 부른 쪽이 떠나면 남은 호출을 걸지 않는다
handle = progress.bind(lambda *a: None)
threading.Timer(0.6, handle.cancel).start()
s, t, _ = run(2)
progress.release(handle)
check("취소되면 일찍 끝낸다", s.get("cancelled") and s["chunks_done"] < chunks and log["calls"] < chunks * s["samples"],
      f"{s.get('chunks_done')}/{chunks} 청크, 호출 {log['calls']}, {t:.1f}s")
check("취소돼도 실행 기록을 닫는다", log["finished"] is not None and log["finished"].get("cancelled"))

pipeline.process = pipeline_process
failed = [k for k, v in results.items() if not v]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
