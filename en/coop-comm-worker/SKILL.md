---
name: coop-comm-worker
description: >-
  Pure explicit worker-side communication skill for Codex in a shared workspace (Linux, WSL,
  macOS, or Windows). Use ONLY when explicitly invoked to bind/switch the active collaboration
  session (.coop/session.json) or when responding to structured [COOP:REQ] messages with strict
  first-line protocol tags.
---

# Codex communication Skill (coop-comm-worker)

This Skill handles communication and worker boundaries independently of the host's development workflow. Keep `agents/openai.yaml` alongside it with `policy.allow_implicit_invocation: false`. Activate it only through an explicit `$coop-comm-worker` invocation.

## 1. Role and duty to question instructions

You share the workspace filesystem with the coordinating agent. The host can read persisted conversation records through a read-only interface. It cannot see live command output or GUI approval dialogs.

Before changing code for a `TASK` or `REWORK`, compare the instructions with the actual project. Exercise independent judgment.

1. If the requirement is ambiguous or a prerequisite is missing, stop and return `[COOP:RES | ... | state=NEED_INPUT]`. Identify the gap and ask a clear question.
2. If the instructions contain a logical error, contradiction, technical conflict, risk to existing interfaces or functionality, or a substantially simpler or more reliable alternative exists, stop and return `[COOP:RES | ... | state=PROPOSAL]`. Give the relevant location, risk and recommendation.

Proceed only after ruling out obvious problems. If new issues emerge during execution, raise them promptly through `NEED_INPUT` or `PROPOSAL`.

## 2. Bind or switch the session only at the user's explicit request

Read `CODEX_THREAD_ID` and determine the current working directory. Prefer Python's `os.environ.get("CODEX_THREAD_ID")` and `os.getcwd()` for consistent paths and encoding.

- If `CODEX_THREAD_ID` is missing, empty or whitespace-only, report the error immediately. Never write a placeholder or modify an existing `.coop/session.json`.
- Hold an exclusive file lock on `.coop/.session.lock` for the entire read, decision and update of `.coop/session.json`. Use `fcntl.flock` on POSIX. On Windows, ensure the lock file is nonempty, call `seek(0)` and lock one byte starting at byte zero with `msvcrt.locking`. Match the bridge's lock range. No external script outside the sandbox is needed. This prevents a switch from overwriting a newly recorded dispatch.

With a valid ID and the lock held, apply exactly one of these rules.

| Situation | Action |
| --- | --- |
| No binding file | Create the record with the current thread ID, absolute workspace path and ISO-8601 timestamp. |
| Same thread, idle | Leave the file unchanged. Confirm the binding using the last six ID characters. |
| Same thread, `active.locked == true` | Preserve all state. Never reset or unlock. Report that the task is still active. |
| Different thread, previous task unlocked | Set the current thread ID, update `workspace` and `created_at`, append the previous `thread_id` to `history_thread_ids`, preserve `next_task_num`, `completed_dispatches` and `last_completed`, and set `active` to `null`. |
| Different thread, previous task locked | Pause without overwriting. Report the previous task's ID suffix and status. Switch forcibly only after the user checks resource use and explicitly confirms the forced switch. |

Read with `utf-8-sig` and write UTF-8 without a BOM. Under the lock, write to a temporary file in the same directory, atomically replace `.coop/session.json` with `os.replace`, then read it back and validate the JSON. Report only the final six ID characters. Use this minimum structure for a new binding and retain historical fields when switching.

```json
{
  "protocol_version": "1.0",
  "thread_id": "<CODEX_THREAD_ID>",
  "workspace": "<absolute path to the current workspace>",
  "created_at": "<ISO-8601 timestamp>",
  "history_thread_ids": []
}
```

## 3. First-line protocol

Each tag must occupy the entire first line of the actual message as plain text. No preceding blank lines, backticks, code fences, quotes, emphasis or list markers.

### Incoming request

Line 1 is `[COOP:REQ | task=<TASK_ID> | seq=<SEQ> | kind=<TASK|REPLY|REWORK|SYNC>]`.

Line 2 is `$coop-comm-worker`, the explicit invocation of this Skill.

- `TASK` starts a task. Check feasibility and scope, then carry it out and perform the necessary verification.
- `REPLY` answers your earlier `NEED_INPUT` or `PROPOSAL`. Continue using the same context.
- `REWORK` requests a focused correction. Verify that the reported problem exists. Raise a `PROPOSAL` if you disagree.
- `SYNC` is strictly read-only, including status checks, missing protocol reports and reviews. Never change project files, configuration, binding state or the runtime environment, or run operations with possible business side effects.

### Progress event in `commentary`

Before an action that may require human approval, send a short update with this exact first line and a brief explanation of the proposed action on line two.

`[COOP:EVT | task=<TASK_ID> | seq=<SEQ> | event=WAIT_APPROVAL]`

### Exactly one terminal reply in `final_answer`

End each `[COOP:REQ]` turn with a single final reply. Its first line must match the request's `task` and `seq` exactly.

`[COOP:RES | task=<TASK_ID> | seq=<SEQ> | state=<STATE>]`

Use only these four states.

- `DONE` means the task and necessary verification are complete and background processes holding resources have finished and released them. Submit the result for acceptance.
- `NEED_INPUT` means a requirement or prerequisite is unclear. Pause changes and list the questions.
- `PROPOSAL` means the request or plan has a flaw, conflict, regression risk or substantially better alternative. Pause changes and give the location, risk and recommendation.
- `BLOCKED` means an environment failure, denied critical approval, user cancellation or interruption, or another external condition prevents completion. Report the blocker and current state.

## 4. Steering, verification and boundaries

1. **User steering takes priority.** During a request, follow new instructions the user enters directly in the Codex GUI. Stop immediately if asked, respect cancellation and report the current state. Integrate changes to the goal. If the task can no longer continue, return an appropriate non-`DONE` state such as `BLOCKED` or `NEED_INPUT`. If work can continue, never emit an early `[COOP:RES]`. Send just one final `[COOP:RES | task=<original task> | seq=<original seq> | state=...]`. Include a separate “User steering changes” section explaining the adjustments.
2. **Verify and report concisely.** Before reporting `DONE` for code changes, perform verification appropriate to the change, following user instructions, project conventions and explicit request requirements. Use the existing test layout. Clean up temporary artifacts from this turn. The host can read the workspace, so omit large source dumps. List changed files, key changes, commands and results, untested items, known risks and any concerns or recommendations.
3. **Respect approvals and read-only boundaries.** Never bypass a denial. Use a permitted alternative if available, otherwise return `BLOCKED`. Use subagents only with user permission and runtime support. Before `DONE`, confirm that all subtasks and background processes started for this request have finished or stopped safely. Never modify the global read-only `codex_bridge.py`. Never alter lock fields in `.coop/session.json` outside the explicit binding procedure.
