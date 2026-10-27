"""코드 앱 한 턴 — CLI 코딩 에이전트(cliagents: Claude Code · Codex)가 앱 폴더에서 코드를 쓴다.

입력: stdin JSON {"prompt": "...", "cwd": "<앱 폴더>", "session_id": "<uuid>", "resume": bool}
출력: stdout 에 JSON 한 줄씩 — {"kind": "token"|"tool_start"|"tool_result"|"error"|"final", ...}
      (Studio 대시보드의 `ask.stream_cli` 와 같은 어휘, 화면이 같은 모양으로 그린다)

Claude Code 는 파일 도구(Read·Write·Edit·Glob·Grep)와 `curl` 만 쓴다 — 질의를 앱의 조회 주소로 시험하라고
규칙(AGENTS.md → CLAUDE.md)에 적어 두었다. 세션 id 를 앱이 정해 두고 다음 턴은 `--resume` 으로 잇는다.
사용자 설정의 훅·MCP 는 물려받지 않는다(`--setting-sources project`, `--strict-mcp-config`).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading

from cliagents import Surface, registry

TIMEOUT_SECONDS = 20 * 60
# 질의 시험용 JSON 은 `./.tmp/` 에 Write 로 쓰고 `curl -d @./.tmp/q.json` 으로 보낸다(AGENTS.md).
# 목록에 없는 명령은 비대화형이라 승인을 받을 수 없어 "needs approval" 로 막힌다.
CLAUDE_TOOLS = ("Read,Write,Edit,MultiEdit,Glob,Grep,Bash(curl:*),Bash(node --check:*),"
                "Bash(ls:*),Bash(cat:*),Bash(mkdir -p ./.tmp:*)")
TMP_DIR = ".tmp"


def agent_env(cwd: str) -> dict[str, str]:
    """앱 폴더 안의 임시 폴더를 TMPDIR 로 — 에이전트가 폴더 밖에 파일을 남기지 않게 한다.

    Studio 를 Claude Code 안에서 띄웠을 때 물려받는 세션 변수는 지운다(중첩 세션으로 오인한다)."""

    env = {k: v for k, v in os.environ.items()
           if k != "CLAUDECODE" and not k.startswith("CLAUDE_CODE_")}
    tmp = os.path.join(cwd, TMP_DIR)
    os.makedirs(tmp, exist_ok=True)
    env.update(TMPDIR=tmp, TMP=tmp, TEMP=tmp)
    return env


def emit(kind: str, **payload) -> None:
    sys.stdout.write(json.dumps({"kind": kind, **payload}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    req = json.load(sys.stdin)
    agent_id = (os.environ.get("EXTERNAL_AGENT_ID") or "claude-code").strip()
    try:
        provider = registry.resolve(agent_id, surface=Surface.TERMINAL)
        executable = provider.resolve_executable()
    except Exception as exc:  # noqa: BLE001
        emit("error", message=f"CLI 에이전트 '{agent_id}' 를 찾지 못했습니다: {exc}")
        return 3

    cwd, prompt = req["cwd"], req["prompt"]
    if agent_id == "codex":
        # codex 는 세션을 잇지 않는다 — 앱 폴더의 파일이 곧 이전 상태다
        argv = [executable, "exec", "--skip-git-repo-check", "--full-auto", "-C", cwd, prompt]
        structured = False
    else:
        argv = [executable, "-p", prompt, "--output-format", "stream-json", "--verbose",
                "--allowed-tools", CLAUDE_TOOLS, "--permission-mode", "acceptEdits",
                "--setting-sources", "project", "--strict-mcp-config"]
        argv += ["--resume", req["session_id"]] if req.get("resume") else ["--session-id", req["session_id"]]
        structured = True

    emit("token", text="", agent=agent_id)
    proc = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, text=True, bufsize=1, env=agent_env(cwd))
    timer = threading.Timer(TIMEOUT_SECONDS, proc.kill)
    timer.start()
    final, tools = "", {}
    try:
        for line in proc.stdout:
            line = line.rstrip("\n")
            if not line:
                continue
            if not structured:
                final += line + "\n"
                emit("token", text=line)
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("type")
            if kind == "assistant":
                for block in (event.get("message") or {}).get("content") or []:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text" and block.get("text"):
                        emit("token", text=block["text"])
                    elif block.get("type") == "tool_use":
                        tools[block.get("id", "")] = block.get("name", "")
                        emit("tool_start", tool_call_id=block.get("id", ""), name=block.get("name", ""),
                             args=block.get("input") or {})
            elif kind == "user":
                for block in (event.get("message") or {}).get("content") or []:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        content = block.get("content")
                        if isinstance(content, list):
                            content = " ".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
                        emit("tool_result", tool_call_id=block.get("tool_use_id", ""),
                             name=tools.get(block.get("tool_use_id", ""), ""),
                             content=str(content)[:600], is_error=bool(block.get("is_error")))
            elif kind == "result":
                final = str(event.get("result") or "")
                if event.get("is_error"):
                    emit("error", message=final[:600] or "에이전트가 실패했습니다.")
                emit("usage", duration_ms=event.get("duration_ms"), turns=event.get("num_turns"),
                     cost_usd=event.get("total_cost_usd"))
    finally:
        proc.stdout.close()
        code = proc.wait()
        timer.cancel()
        err = (proc.stderr.read() or "").strip()
        proc.stderr.close()
        shutil.rmtree(os.path.join(cwd, TMP_DIR), ignore_errors=True)
    if code != 0:
        emit("error", message=f"CLI 에이전트가 끝나지 못했습니다 (exit {code}): {err[-400:]}")
    emit("final", text=final.strip(), exit_code=code)
    return 0 if code == 0 else 5


if __name__ == "__main__":
    sys.exit(main())
