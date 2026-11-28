"""A stand-in for `codex exec --json` / `codex exec resume`.

One process per run, prompt in argv, JSONL out — the shape steering by resume
works with. Each run does one silent command step and answers with its prompt,
so a test can see what a resumed run was asked.

Environment:
  FAKE_STEP   seconds the command step takes (default 1.0)
  FAKE_LOG    JSONL file recording each invocation's argv, and SIGINTs

On SIGINT it logs and exits 130 without a terminal event, the least a real
CLI might do — the runner has to cope with no `turn.failed` at all.
"""

import json
import os
import sys
import time
import uuid

STEP = float(os.environ.get("FAKE_STEP", "1.0"))
LOG = os.environ.get("FAKE_LOG")


def log(kind, **fields):
    if not LOG:
        return
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"t": time.time(), "kind": kind, **fields}) + "\n")


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main():
    argv = sys.argv[1:]
    log("argv", argv=argv)
    positional = argv[argv.index("--") + 1 :]
    resuming = len(argv) > 1 and argv[0] == "exec" and argv[1] == "resume"
    if resuming:
        session, prompt = positional[0], positional[1]
    else:
        session, prompt = str(uuid.uuid4()), positional[0]

    emit({"type": "thread.started", "thread_id": session})
    emit({"type": "turn.started"})
    emit(
        {
            "type": "item.started",
            "item": {"id": "item_0", "type": "command_execution", "command": "sleep", "status": "in_progress"},
        }
    )
    try:
        time.sleep(STEP)
    except KeyboardInterrupt:
        log("sigint", prompt=prompt)
        sys.exit(130)
    emit(
        {
            "type": "item.completed",
            "item": {
                "id": "item_0",
                "type": "command_execution",
                "command": "sleep",
                "aggregated_output": "",
                "exit_code": 0,
                "status": "completed",
            },
        }
    )
    emit(
        {
            "type": "item.completed",
            "item": {"id": "item_1", "type": "agent_message", "text": f"answer to: {prompt}"},
        }
    )
    emit({"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}})
    log("done", prompt=prompt)


if __name__ == "__main__":
    main()
