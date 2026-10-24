"""한 번 묻고 한 번 답 받기 — 이 앱이 쓰는 CLI 에이전트(cliagents: Claude Code · Codex)로.

입력: stdin JSON {"system": "...", "user": "..."}   출력: 에이전트의 답(텍스트)을 stdout 으로.
Studio 의 대시보드가 쓰는 한 턴 호출(backend/src/modules/board/ask.py `_call_cli`)과 같은 방식이다 —
도구 없이, MCP 없이, 질문 하나에 답 하나. 에이전트와 실행 파일은 cliagents 가 고른다
(EXTERNAL_AGENT_ID, PATH 는 앱이 Studio 와 같은 값으로 넘긴다).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

from cliagents import Surface, registry

TIMEOUT_SECONDS = 180


def main() -> int:
    req = json.load(sys.stdin)
    agent_id = (os.environ.get("EXTERNAL_AGENT_ID") or "claude-code").strip()
    try:
        provider = registry.resolve(agent_id, surface=Surface.TERMINAL)
        executable = provider.resolve_executable()
    except Exception as exc:  # noqa: BLE001
        print(f"CLI 에이전트 '{agent_id}' 를 찾지 못했습니다: {exc}", file=sys.stderr)
        return 3
    prompt = f"{req['system']}\n\n---\n\n{req['user']}"
    if agent_id == "codex":
        argv = [executable, "exec", "--skip-git-repo-check", prompt]
    else:
        argv = [executable, "-p", prompt, "--output-format", "text", "--allowed-tools", ""]
    # an empty working directory: no project files for the agent to pick up
    with tempfile.TemporaryDirectory(prefix="ontological-turn-") as cwd:
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, cwd=cwd)
        except subprocess.TimeoutExpired:
            print(f"CLI 에이전트가 {TIMEOUT_SECONDS}초 안에 답하지 않았습니다.", file=sys.stderr)
            return 4
    if done.returncode != 0:
        print(f"CLI 에이전트가 실패했습니다 (exit {done.returncode}): {(done.stderr or done.stdout or '').strip()[:300]}", file=sys.stderr)
        return 5
    sys.stdout.write(done.stdout or "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
