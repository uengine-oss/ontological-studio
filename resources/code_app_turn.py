"""코드 앱 한 턴 — CLI 코딩 에이전트(cliagents: Claude Code · Codex)가 앱 폴더에서 코드를 쓴다.

입력: stdin JSON {"prompt": "...", "cwd": "<앱 폴더>", "session_id": "<uuid>", "resume": bool}
출력: stdout 에 JSON 한 줄씩 — {"kind": "token"|"tool_start"|"tool_result"|"error"|"stopped"|"final", ...}
      (Studio 대시보드의 `ask.stream_cli` 와 같은 어휘, 화면이 같은 모양으로 그린다)
멈춤: SIGTERM(Studio 의 「멈춤」, src/main/codeapps.js stopTurn) → CLI 와 그것이 띄운 것(og-api·node 등)을 프로세스 그룹째
      끝내고 "stopped" 와 그때까지의 "final" 을 남긴다. 파일은 멈춘 때 그대로다. Windows 는 Studio 가 taskkill /T 로 트리째 끝낸다.

Claude Code 는 파일 도구(Read·Write·Edit·Glob·Grep)와 `og-api`(codeapp/og-api.py) 만 쓴다 — Studio 에는
그것으로만 닿는다(curl 은 없다: 아무 주소·헤더로 승인 경로를 부를 수 있어서). 규칙은 AGENTS.md → CLAUDE.md. 세션 id 를 앱이 정해 두고 다음 턴은 `--resume` 으로 잇는다.
사용자 설정의 훅·MCP 는 물려받지 않는다(`--setting-sources project`, `--strict-mcp-config`).

"mode": "ideas" — 앱 아이디어 추천(src/main/codeapps.js ideas). 같은 에이전트에게 **도구 없이** 묻는다: 프롬프트에
온톨로지 모델·골든 퀘스천·골든 커맨드·액션이 다 들어 있고, 답은 JSON 한 덩어리(final)다. 세션은 남기지 않는다.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading

from cliagents import Surface, registry

TIMEOUT_SECONDS = 20 * 60
# 아이디어 추천은 도구 없이 한 번 답하는 일 — 이보다 오래 걸리면 멈추고 화면이 「다시 추천」을 보인다
IDEAS_TIMEOUT_SECONDS = 5 * 60
# 멈춤: 그룹에 SIGTERM 을 보낸 뒤 이만큼 기다렸다 SIGKILL
GRACE_SECONDS = 5
# 질의 시험용 JSON 은 `./.tmp/` 에 Write 로 쓰고 `og-api query ./.tmp/q.json` 으로 보낸다(AGENTS.md).
# 목록에 없는 명령은 비대화형이라 승인을 받을 수 없어 "needs approval" 로 막힌다.
CLAUDE_TOOLS = ("Read,Write,Edit,MultiEdit,Glob,Grep,Bash(og-api:*),Bash(node --check:*),"
                "Bash(ls:*),Bash(cat:*),Bash(mkdir -p ./.tmp:*)")
TMP_DIR = ".tmp"
OG_API = os.path.join(os.path.dirname(os.path.abspath(__file__)), "codeapp", "og-api.py")


def og_api_bin() -> str:
    """`og-api` 명령을 둔 폴더 — 앱 폴더 밖이라 에이전트가 고칠 수 없다(편집은 앱 폴더 안만 허용)."""

    d = tempfile.mkdtemp(prefix="og-api-")
    if os.name == "nt":
        with open(os.path.join(d, "og-api.cmd"), "w", encoding="utf-8") as f:
            f.write(f'@"{sys.executable}" "{OG_API}" %*\r\n')
    else:
        p = os.path.join(d, "og-api")
        with open(p, "w", encoding="utf-8") as f:
            f.write(f"#!/bin/sh\nexec '{sys.executable}' '{OG_API}' \"$@\"\n")
        os.chmod(p, 0o755)
    return d


def agent_env(cwd: str, api_base: str, bin_dir: str) -> dict[str, str]:
    """앱 폴더 안의 임시 폴더를 TMPDIR 로 — 에이전트가 폴더 밖에 파일을 남기지 않게 한다.

    Studio 를 Claude Code 안에서 띄웠을 때 물려받는 세션 변수는 지운다(중첩 세션으로 오인한다).
    `og-api` 가 PATH 맨 앞에, 그것이 부를 Studio 주소가 OG_API_BASE 에."""

    env = {k: v for k, v in os.environ.items()
           if k != "CLAUDECODE" and not k.startswith("CLAUDE_CODE_")}
    tmp = os.path.join(cwd, TMP_DIR)
    os.makedirs(tmp, exist_ok=True)
    env.update(TMPDIR=tmp, TMP=tmp, TEMP=tmp, OG_API_BASE=api_base,
               PATH=bin_dir + os.pathsep + env.get("PATH", ""))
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
    ideas = req.get("mode") == "ideas"
    timeout = IDEAS_TIMEOUT_SECONDS if ideas else TIMEOUT_SECONDS
    if ideas and agent_id == "codex":
        # 읽기 전용 샌드박스 — 답은 마지막 메시지(final)
        argv = [executable, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "-C", cwd, prompt]
        structured = False
    elif ideas:
        # 도구 없음(`--tools ""`), 세션도 남기지 않는다 — 프롬프트만 보고 JSON 으로 답한다
        argv = [executable, "-p", prompt, "--output-format", "stream-json", "--verbose",
                "--tools", "", "--setting-sources", "project", "--strict-mcp-config",
                "--no-session-persistence"]
        structured = True
    elif agent_id == "codex":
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
    bin_dir = og_api_bin()
    # 자기 프로세스 그룹에서 — 멈출 때 CLI 가 띄운 것까지 한 번에 끝낸다
    group = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    proc = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, text=True, bufsize=1,
                            env=agent_env(cwd, req.get("api_base", ""), bin_dir), **group)
    stopped = threading.Event()

    def kill_tree(sig: int) -> None:
        try:
            if os.name != "nt":
                os.killpg(proc.pid, sig)
            else:
                proc.kill()
        except (ProcessLookupError, PermissionError, OSError):
            pass

    def end(reason: str) -> None:
        if stopped.is_set() or proc.poll() is not None:
            return
        stopped.reason = reason  # type: ignore[attr-defined]
        stopped.set()
        kill_tree(signal.SIGTERM)
        hard = threading.Timer(GRACE_SECONDS, lambda: kill_tree(getattr(signal, "SIGKILL", signal.SIGTERM)))
        hard.daemon = True
        hard.start()

    if os.name != "nt":
        signal.signal(signal.SIGTERM, lambda *_: end("stopped"))
        signal.signal(signal.SIGINT, lambda *_: end("stopped"))
    timer = threading.Timer(timeout, lambda: end("timeout"))
    timer.daemon = True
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
        shutil.rmtree(bin_dir, ignore_errors=True)
    reason = getattr(stopped, "reason", "") if stopped.is_set() else ""
    if reason == "stopped":
        emit("stopped")
        emit("final", text=final.strip(), exit_code=code, stopped=True)
        return 130
    if reason == "timeout":
        emit("error", message=f"{timeout // 60}분 안에 끝나지 않아 멈췄습니다.")
    elif code != 0:
        emit("error", message=f"CLI 에이전트가 끝나지 못했습니다 (exit {code}): {err[-400:]}")
    emit("final", text=final.strip(), exit_code=code)
    return 0 if code == 0 else 5


if __name__ == "__main__":
    sys.exit(main())
