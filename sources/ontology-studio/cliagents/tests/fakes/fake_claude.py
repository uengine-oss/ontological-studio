"""A stand-in for `claude --print --input-format stream-json`.

Speaks enough of the stream-json protocol to exercise steering without a
model: it reads user messages and interrupt control requests from stdin on a
thread (as the real CLI does, so input is never blocked by work), runs each
turn as one silent "tool" step, and answers with every message the turn took
in, so a test can see exactly what reached the agent and in what order.

Environment:
  FAKE_MODE   "modern" (default): reports command_lifecycle frames, folds
              messages that arrive mid-turn in at the tool boundary, puts
              user_message_uuids / queued_turn_count / terminal_reason on
              results — the shape of Claude Code 2.1.
              "legacy": none of that; each message is its own turn, as older
              builds behave.
  FAKE_STEP   seconds the silent tool step takes (default 1.0)
  FAKE_ANSWER_DELAY  seconds between deciding the answer and printing the
              result (default 0), logged as "answering" — a window for a
              steer that races the final answer
  FAKE_LOG    JSONL file recording what arrived on stdin and when

Stdin is processed strictly in order, the way the CLI drains its queue: an
interrupt only stops the turn that is running when it reaches the head.
On stdin EOF the queue is still worked off before exiting.
"""

import json
import os
import sys
import threading
import time
import uuid

MODE = os.environ.get("FAKE_MODE", "modern")
STEP = float(os.environ.get("FAKE_STEP", "1.0"))
ANSWER_DELAY = float(os.environ.get("FAKE_ANSWER_DELAY", "0"))
LOG = os.environ.get("FAKE_LOG")
MODERN = MODE == "modern"

SESSION = str(uuid.uuid4())
if "--resume" in sys.argv:
    SESSION = sys.argv[sys.argv.index("--resume") + 1]

_out = threading.Lock()
_log = threading.Lock()
_cond = threading.Condition()
_queue = []
_eof = False


def log(kind, **fields):
    if not LOG:
        return
    with _log, open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"t": time.time(), "kind": kind, **fields}) + "\n")


def emit(obj):
    obj.setdefault("session_id", SESSION)
    with _out:
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()


def text_of(msg):
    content = (msg.get("message") or {}).get("content")
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict))
    return str(content or "")


def is_user(item):
    return item.get("type") == "user"


def is_interrupt(item):
    return item.get("type") == "control_request" and (item.get("request") or {}).get(
        "subtype"
    ) == "interrupt"


def read_stdin():
    global _eof
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        log(
            "stdin",
            type=msg.get("type"),
            uuid=msg.get("uuid"),
            subtype=(msg.get("request") or {}).get("subtype"),
            text=text_of(msg) if is_user(msg) else None,
        )
        if msg.get("type") == "control_request":
            emit(
                {
                    "type": "control_response",
                    "response": {"subtype": "success", "request_id": msg.get("request_id")},
                }
            )
        elif MODERN and is_user(msg) and msg.get("uuid"):
            emit({"type": "command_lifecycle", "command_uuid": msg["uuid"], "state": "queued"})
        with _cond:
            _queue.append(msg)
            _cond.notify_all()
    log("stdin_eof")
    with _cond:
        _eof = True
        _cond.notify_all()


def queued_users():
    with _cond:
        return sum(1 for item in _queue if is_user(item))


def take_leading_users():
    """Consecutive user messages at the head of the queue (a merged batch)."""
    taken = []
    with _cond:
        while _queue and is_user(_queue[0]):
            taken.append(_queue.pop(0))
    return taken


_turns = 0


def run_turn(batch):
    global _turns
    _turns += 1
    texts = [text_of(m) for m in batch]
    ids = [m["uuid"] for m in batch if m.get("uuid")]
    if MODERN:
        for message_id in ids:
            emit({"type": "command_lifecycle", "command_uuid": message_id, "state": "started"})
    if _turns == 1 or not MODERN:
        emit({"type": "system", "subtype": "init", "model": "fake-model"})
    tool_id = f"toolu_{_turns}"
    emit(
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "tool_use", "id": tool_id, "name": "Bash", "input": {"command": "sleep"}}
                ],
            },
        }
    )
    log("tool_start", turn=_turns)

    # The silent step: no stdout at all, the case a stdout-driven writer misses.
    deadline = time.time() + STEP
    aborted = False
    while time.time() < deadline:
        with _cond:
            if _queue and is_interrupt(_queue[0]):
                _queue.pop(0)
                aborted = True
                break
        time.sleep(0.01)
    if aborted:
        log("aborted", turn=_turns)
        result = {"type": "result", "subtype": "error_during_execution", "is_error": True, "result": ""}
        if MODERN:
            result.update(
                terminal_reason="aborted_tools",
                user_message_uuids=ids,
                queued_turn_count=queued_users(),
            )
        emit(result)
        return

    emit(
        {
            "type": "user",
            "message": {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": tool_id, "content": "ok"}],
            },
        }
    )
    log("tool_end", turn=_turns)

    if MODERN:
        # Messages sent mid-turn are taken in at the tool boundary.
        for msg in take_leading_users():
            emit({"type": "command_lifecycle", "command_uuid": msg["uuid"], "state": "started"})
            texts.append(text_of(msg))
            ids.append(msg["uuid"])
            log("folded", text=text_of(msg))

    answer = "answer to: " + " | ".join(texts)
    log("answering", turn=_turns)
    time.sleep(ANSWER_DELAY)
    emit(
        {
            "type": "stream_event",
            "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": answer}},
        }
    )
    result = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": answer,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    if MODERN:
        result.update(user_message_uuids=ids, queued_turn_count=queued_users())
    emit(result)
    log("result", turn=_turns, text=answer)
    if MODERN:
        for message_id in ids:
            emit({"type": "command_lifecycle", "command_uuid": message_id, "state": "completed"})


def main():
    threading.Thread(target=read_stdin, daemon=True).start()
    while True:
        with _cond:
            while not _queue and not _eof:
                _cond.wait()
            if not _queue:
                break
            item = _queue.pop(0)
        if is_interrupt(item):
            log("interrupt_idle")
            continue
        if not is_user(item):
            continue
        batch = [item]
        if MODERN:
            batch += take_leading_users()
        run_turn(batch)
    log("exit")


if __name__ == "__main__":
    main()
