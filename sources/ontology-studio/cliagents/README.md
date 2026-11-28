# cliagents

One interface for CLI coding agents — **Claude Code**, **Codex**, and whatever
you register yourself.

Applications that integrate a coding agent end up branching on "which agent?"
in three separate places: launching the interactive session, writing the
project files the agent reads, and wiring up commands + MCP servers. Each
agent has its own conventions (`CLAUDE.md` vs `AGENTS.md`, `.claude/skills/x.md`
vs `.agents/skills/x/SKILL.md`, a project `.mcp.json` vs a user-global
`config.toml`), so those branches multiply with every agent added.

This package collapses them into one strategy object per agent and one
registry that every surface reads from. Adding an agent is a subclass and a
`register()` call — no surface needs to know it exists.

Zero dependencies, stdlib only.

## Install

```bash
pip install git+https://github.com/uengine-oss/cliagents
```

As a git submodule:

```bash
git submodule add https://github.com/uengine-oss/cliagents
pip install -e ./cliagents
```

## The three surfaces

```python
from cliagents import Surface, registry
```

### 1. Detection + interactive launch

```python
from cliagents import PtySession, Surface, registry

# What can actually run here? Uninstalled agents come back with a hint
# rather than being hidden.
for a in registry.availability(Surface.TERMINAL, refresh=True):
    print(a.agent_id, a.installed, a.install_hint)

agent = registry.resolve("codex", surface=Surface.TERMINAL)
session = PtySession.spawn(agent.launch_argv(workdir), cwd=workdir)

session.write("summarise this repo\n")
print(session.read_text())      # UTF-8 safe across chunk boundaries
session.resize(rows=40, cols=120)
session.close()                 # SIGTERM, wait, SIGKILL, reap
```

`resolve()` auto-selects when exactly one agent is installed, honours a
remembered `fallback=`, and raises `AmbiguousAgentError` rather than guessing.
A missing CLI raises `AgentNotInstalledError` carrying `install_hint` — it
never silently substitutes a shell or a different agent.

For a headless turn — one prompt in, a stream of events out — use
`ManagedProcess` instead of `subprocess.Popen`:

```python
from cliagents import ManagedProcess

with ManagedProcess.spawn(argv, cwd=workdir, env=env) as proc:
    proc.write(prompt)
    for line in proc.lines():
        ...
    proc.close_stdin()
    if proc.wait(timeout=1800) not in (0, None):
        print(proc.stderr_text())
```

### Nothing outlives the turn

An agent CLI left running is the failure mode that hurts most, because nothing
reports it — the host just accumulates processes until it restarts. Three
things cause it, and both `PtySession` and `ManagedProcess` handle all three:

- **Nobody closed it.** A host streaming a turn as a generator abandons that
  generator the moment its client disconnects, and an agent reading
  `stream-json` off an open stdin never exits on its own. Both classes register
  a finalizer, so a dropped object still takes its process down — at garbage
  collection, and again at interpreter exit.
- **Its children outlive it.** Agents start MCP servers and shells. Every child
  gets its own process group and cleanup signals the group, not the pid.
- **stderr filled up.** An unread stderr pipe blocks the child at ~64 KB and
  wedges the turn. `ManagedProcess` drains it continuously; read it any time
  with `stderr_text()`.

Cleanup escalates: close stdin → SIGTERM the group → wait → SIGKILL → reap, so
no zombie is left behind either. `close()` is idempotent.

A host with its own shutdown hook should sweep whatever is still open:

```python
from cliagents import active_processes, shutdown_all

shutdown_all()          # closes every open PtySession and ManagedProcess
active_processes()      # what is still running right now
```

### 2. Project artifacts

You render content and name it by role; the provider decides where it lands.

```python
from cliagents import ArtifactBundle, DirectorySink, ZipSink

bundle = (
    ArtifactBundle()
    .add_constitution(project_instructions)
    .add_skill("ddd-principles", guide, description="Apply DDD tactics")
    .add_command("implement-bc", command_text)
    .add_role_agent("ddd-specialist", role_text)
    .add_doc("PRD.md", prd)                 # agent-neutral, literal path
)

registry.get("claude-code").emit(bundle, DirectorySink(project))
registry.get("codex").emit(bundle, ZipSink(zip_file))
```

| | Claude Code | Codex |
|---|---|---|
| constitution | `CLAUDE.md` | `AGENTS.md` |
| skill | `.claude/skills/{n}.md` | `.agents/skills/{n}/SKILL.md` |
| command | `.claude/commands/{n}.md` | `.agents/skills/{n}/SKILL.md` |
| role agent | `.claude/agents/{n}.md` | `.agents/skills/{n}/SKILL.md` |
| doc | literal path | literal path |

Codex requires `name`/`description` frontmatter in `SKILL.md`, so its provider
adds it; content that already has frontmatter is left alone. Because Codex
folds three kinds into one namespace, a name collision raises instead of
silently overwriting.

`plan(bundle)` returns the same paths `emit()` would write, so a
"files to be generated" preview can't drift from reality. Kinds an agent has
no place for are reported in `EmitResult.skipped`, never dropped silently.

Two agents can target the same folder — their files coexist.

### 3. Command + MCP bridge

```python
from cliagents import Artifact, ArtifactKind, McpServer

result = registry.get("codex").install_bridge(
    project_home,
    Artifact(ArtifactKind.COMMAND, "robo-implement", command_body),
    [McpServer("robo-architect", sys.executable, [server_py], {"API": base})],
)
print(result.command_path, result.scope)   # → ConfigScope.USER_GLOBAL
```

Both writes are idempotent and non-destructive: re-running never duplicates
entries, and MCP servers the user added themselves are preserved. Claude Code
merges into the project's `.mcp.json` (`ConfigScope.PROJECT`); Codex shells out
to `codex mcp add`, which writes the user-global `$CODEX_HOME/config.toml`
(`ConfigScope.USER_GLOBAL`) — report `result.scope` so users know how far the
wiring reaches.

## Delegating work: the exec surface

The terminal surface hands a human a PTY. The exec surface hands a *program* a
task — a prompt in, a normalised event stream and a final answer out — which is
what a job runner, a queue worker or a chat backend actually needs.

```python
from cliagents import ExecRequest, Permission, registry, run_exec, stream_exec

agent = registry.resolve("claude-code", surface=Surface.EXEC)
request = ExecRequest(
    prompt="Summarise the open issues in REPORT.md",
    workdir="/work/run-42",
    permission=Permission.WORKSPACE_WRITE,   # read_only / workspace_write / command_exec
)

for event in stream_exec(agent, request):     # live progress
    print(event.kind, event.text or event.tool or "")

result = run_exec(agent, request)             # or just the outcome
print(result.text, result.session_id, result.usage)
```

Every agent's dialect (`claude --print --output-format stream-json`,
`codex exec --json`) is translated into the same `ExecEvent` vocabulary:
`run_start`, `assistant_text`, `thinking`, `tool_start`, `tool_end`, `plan`,
`permission_request`, `file_change`, `usage`, `result`, `error`.

Two rules the translation keeps:

* **Never drop.** An event a provider does not recognise arrives as `unknown`
  with its payload intact, so a CLI upgrade degrades to "uncategorised", never
  to "invisible".
* **Never invent.** A field the CLI did not report stays `None`, so "no cost
  reported" is distinguishable from "cost was zero".

`result.session_id` is what `ExecRequest(resume_session=...)` takes to continue
the same conversation later — the basis for pausing a run for a human and
picking it up where it stopped.

An async host runs `stream_exec` on a thread and terminates the child through
the `on_start` handle; closing the generator only stops a run *between* events,
and the case that matters is an agent that has gone silent.

### Steering a running turn

`stream_exec` takes nothing after launch. `open_turn` runs the same request as
a turn that also takes **steers**: further user messages delivered into the
work in progress, so the user can say "not that table, the archived one"
without throwing the run away.

```python
from cliagents import ExecRequest, open_turn, registry

agent = registry.get("claude-code")
with open_turn(agent, ExecRequest(prompt="Clean up REPORT.md", workdir=ws)) as turn:
    # from a request handler, any thread, while the turn runs:
    r = turn.steer("keep the appendix", client_id=msg_id)   # -> SteerResult
    r.accepted, r.directive_id, r.duplicate, r.reason

    for event in turn.events():          # one stream, as before, plus steer events
        ...
    result = turn.result()               # ExecResult, like run_exec
```

`steer(text, *, client_id=None, interrupt=False)` returns at once. By default
the step in flight finishes first and the steer lands at the next safe point;
`interrupt=True` stops the step instead. `turn.interrupt()` stops without a
new instruction (the turn then ends as interrupted, its session resumable) and
`turn.close()` ends it outright.

What a host can rely on, whichever agent runs:

* **Received is not applied.** `steer_accepted` means queued; `steer_applied`
  follows only when the instruction reaches the agent's next decision.
* **Late is refused, never dropped.** Once a turn starts wrapping up its inbox
  closes *before* its input does, so a steer either gets `no_active_turn` or is
  delivered and answered. A steer accepted and then undeliverable (the agent
  exited, refused it) arrives as `steer_rejected` — never as silence.
* **Order is kept**, and a repeated `client_id` returns the original
  `directive_id` with `duplicate=True` instead of queueing twice.
* **One terminal outcome.** A turn ends with `result`, or with `interrupted`
  when a stop ended it. An answer that a steer then carried on from arrives as
  `partial_result`, so "result means done" stays true.

Each provider declares how it can be steered (`provider.steering`):

| | `steering` | how a steer gets in | default | `interrupt=True` |
|---|---|---|---|---|
| Claude Code | `live` | written to the running CLI's stdin (`--input-format stream-json`) the moment it is accepted | folded into the running turn at the next tool boundary | `control_request` interrupt, then the message |
| Codex | `resume` | `codex exec resume <session> <steer>` — `codex exec` has no streaming input | waits for the current run to finish | SIGINT, then resume |
| anything else | `none` | — | refused: `unsupported` | — |

Codex has no way to hear from a run once it started (`codex exec --help`: the
prompt is an argument or stdin, read once), but `codex exec resume
[SESSION_ID] [PROMPT]` continues a session with a new prompt — so a steer
waits for the run to end, or stops it on request, and the same session goes on
with it. Steers queued during one run go in together, in order.

Recent Claude Code builds report what they did with each input message
(`command_lifecycle` frames, `user_message_uuids` and `queued_turn_count` on
results), and `steer_applied` is then exact. Builds that report nothing are
handled conservatively: a steer counts as applied once written, and input
closes after the first answer so the CLI drains what it holds — late steers
are refused rather than risking a hang.

Event kinds added for steerable turns:

| kind | meaning |
|---|---|
| `steer_accepted` | queued; carries `directive_id` and the text |
| `steer_applied` | reached the agent's next decision |
| `steer_rejected` | was accepted, will not be applied; `raw["reason"]`, `raw["detail"]` |
| `partial_result` | answer to the work before a steer; the turn goes on |
| `interrupted` | the step in flight was stopped on request |

Refusal reasons (`SteerReason`): `empty_message`, `unsupported`,
`no_active_turn`, `steer_failed`, and `awaiting_human_input` for hosts that
park a run on a question (the CLI adapters never produce it).

A host that keeps one inbox per conversation passes it in —
`open_turn(agent, request, inbox=inboxes[conversation_id])`. Each turn opens
it with its own token, so a late close from a finished turn cannot close the
next one, and leftovers from a previous turn are discarded rather than applied
to work they were not about.

## Adding an agent

One class, one registration. Every surface that filters the registry picks it
up automatically.

```python
from cliagents import ArtifactLayout, ConventionProvider, Surface, register

class GeminiProvider(ConventionProvider):
    id = "gemini"
    display_name = "Gemini CLI"
    executable = "gemini"
    surfaces = frozenset({Surface.TERMINAL, Surface.ARTIFACTS})
    install_hint = "Install with: npm install -g @google/gemini-cli"
    layout = ArtifactLayout(
        constitution_filename="GEMINI.md",
        skill_path=".gemini/skills/{name}.md",
    )

    def install_bridge(self, project_home, command, mcp_servers=None):
        raise NotImplementedError   # BRIDGE not declared, so never called

register(GeminiProvider())
```

Declare only the surfaces you support: an editor-only target that has no
runnable CLI simply omits `Surface.TERMINAL` and stops appearing in terminal
pickers, while remaining an artifact target.

## Tests

```bash
python -m pytest
```

`tests/test_live_cli.py` additionally spawns the real `claude` / `codex`
binaries when they are installed, and skips otherwise.

## License

MIT
