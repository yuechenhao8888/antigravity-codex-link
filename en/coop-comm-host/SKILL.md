---
name: coop-comm-host
description: >-
  Pure host-side communication layer for coordinating with a bound Codex GUI session in the same
  workspace via the global read-only bridge script (codex_bridge.py). Use ONLY when explicitly
  invoked by the user for dual-agent collaboration or called by an authorized upper-level
  development skill.
---

# Gemini host communication Skill (coop-comm-host)

Handle binding, dispatch, polling, result routing and error recovery. Use this Skill on its own or from a development workflow such as `coop-dev-host` or a custom Skill.

## 1. Activation and direct handling

- Dispatch only when the user explicitly starts collaboration or an authorized higher-level development Skill explicitly invokes this Skill. Leave ordinary independent conversations alone.
- Even during collaboration, handle simple questions and tasks that clearly need no handoff directly, without invoking `codex_bridge.py`. Leave detailed coding assignments to the development Skill.

## 2. Paths, execution environment and safeguards

- At installation, replace `<BRIDGE_CMD>` with the literal absolute invocation prefix and make the script read-only to reduce accidental edits.
  - Linux, WSL and macOS use `<HOME>/.local/share/ai-coop/codex_bridge.py`. Prefer `chmod 555` and direct execution without a `python3` prefix.
  - Native Windows uses `<USERPROFILE>\.local\share\ai-coop\codex_bridge.py` with the read-only attribute. Invoke it with `python <absolute path>`. Prefer a literal unquoted path when it contains no spaces. Quote paths containing spaces consistently with the approved prefix.
- Use one standalone command with a literal absolute path to match the approved prefix reliably. Never concatenate commands with `&&`, `;` or `$(...)` or expand `$VAR` or `%VAR%`. The examples below use `<BRIDGE_CMD>` for the installed prefix.
- If sandbox isolation blocks access to the global bridge, CLI, session store or communication interface and the client supports authorized execution outside the sandbox, explicitly request it through the client's approval mechanism. Avoid repeated attempts in a known inaccessible sandbox. Run normally when access is already available. Describe any missing permission and never bypass approval.
- Both clients must use the same Codex session store. Avoid mixing separate native Windows and WSL installations or different `CODEX_HOME` values.
- The workspace binding is `.coop/session.json`. Never include `.coop/` in a public release or repository.
- Overwrite the same private Antigravity conversation file `<Artifact Directory Path>/scratch/dispatch.txt` for every request (`Overwrite: true`). Never interpret this as workspace-relative `./scratch/` or create separate task-numbered files.
- Allow only one outstanding locked request per thread. The bridge's `send` uses a cross-platform file lock, verifies the working directory and persistent thread, rejects duplicates and assigns a unique `dispatch_id`. Never automatically resend after a timeout or exception.

## 3. Response discipline

- Once this `SKILL.md` has been loaded in the conversation, do not call `read_file` on it again unless the user explicitly reports updated rules. For successive new tasks, use `send --task auto` directly. It validates the directory, thread and lock. Do not reread `.coop/session.json` or rerun `verify` every round.
- **L0, immediate response.** For `SEND_FAILED`, `INTERRUPTED`, `FAILED`, `MAYBE_WAIT_APPROVAL`, `WAIT_TIMEOUT` from a stall or startup timeout, `QUERY_ERROR`, `STALE_POLL` or `PROGRESS`, avoid lengthy analysis and unrelated code inspection. Report exceptions in exactly three lines covering what happened, the current state and one recommended user action. For `PROGRESS`, check for conflicts as described below, summarize in one sentence and resume polling.
- **L1, light handling.** For simple questions, forwarding `NEED_INPUT` and minor direct tasks, read only the necessary information and answer concisely.
- **L2, deeper analysis.** Use for requirements, trade-offs, evaluation of a `PROPOSAL` or independent code verification.

## 4. Communication procedure

### 4.1 Verify the binding and switch conversations

At first collaboration or after a switch, run this standalone command.

`<BRIDGE_CMD> verify --session .coop/session.json`

On success show `thread_name`, falling back to `thread_preview` when empty, and `thread_id_tail` (last six characters). Let the user match these against the Codex GUI. Verification also checks `thread/turns/list` and returns `next_suggested_task` (cycling through `T00` to `T99`) and `recent_dispatches`.

Never guess another conversation or blindly rebind after failure.

- Missing file → ask the user to initialize the binding in the intended Codex conversation.
- Directory mismatch → check both workspace paths and the shared session store.
- `not_ephemeral: false` → ask the user to switch to a persistent conversation and rebind.
- `no_active_lock: false` → inspect `status` or continue `poll` and check the situation. Never overwrite the lock. For a lingering `active.outcome == "SENDING"`, delivery is uncertain. Check the Codex GUI first. Poll if received and unlock only after confirming non-delivery.
- `dispatch_bin_ok: false` → a Windows `.cmd` or `.bat` wrapper cannot safely pass multiline messages. Request native `codex.exe` or an absolute `COOP_CODEX_BIN` path.
- Query API error → report the failure at L0 for investigation.

For a fresh conversation, confirm the prior task was unlocked, have the user create and bind a new Codex conversation in the same workspace, then rerun `verify` once the user confirms the switch. Report the new title and suffix.

### 4.2 Send and poll

Overwrite `<Artifact Directory Path>/scratch/dispatch.txt` with the request body first. Use one standalone command for each operation.

**Send and wait.** Defaults are `max_wait=1800s`, `stall_wait=300s`, `start_wait=120s` and `approval_wait=15s`. Prefer `WaitMsBeforeAsync=10000` and `NotificationTimeoutSeconds=1860` where client limits allow.

`<BRIDGE_CMD> send --session .coop/session.json --task auto --seq 1 --kind TASK --message-file "<Artifact Directory Path>/scratch/dispatch.txt" --wait`

**Read-only check.** Automatic unlocking requires a completed `SYNC` with `protocol_valid == true` and `res.state == "DONE"`.

`<BRIDGE_CMD> send --session .coop/session.json --task auto --seq 1 --kind SYNC --message-file "<Artifact Directory Path>/scratch/dispatch.txt" --wait --auto-unlock`

**Send separately.** Return after queuing, prepare independent work, then call `poll`.

`<BRIDGE_CMD> send --session .coop/session.json --task auto --seq 1 --kind TASK --message-file "<Artifact Directory Path>/scratch/dispatch.txt"`

**Follow-up.** For `REPLY` or `REWORK`, reuse the original `task` and increment `seq` by one.

`<BRIDGE_CMD> send --session .coop/session.json --task T12 --seq 2 --kind REPLY --message-file "<Artifact Directory Path>/scratch/dispatch.txt" --wait`

- Only if the user requests periodic updates in Antigravity, add `--progress-interval <seconds>`, for example `180`. Each report wakes the host and uses some context tokens. Leave it at `0` by default so the host can sleep without spending tokens while waiting.
- The bridge locks the file, checks the workspace and persistent thread, assigns `dispatch_id`, records `SENDING` and `baseline_turn_id` before delivery and prepends the `[COOP:REQ ...]` header and `$coop-comm-worker`.
- Poll every two seconds for the first 15 seconds and every ten seconds thereafter. Tasks finishing within ten seconds return synchronously. When a longer wait moves to the background, briefly tell the user the task was dispatched and is being monitored, then end the turn so the host can sleep.
- If the client's `NotificationTimeoutSeconds` cap triggers an early “still running” notification, confirm that the background task is alive and keep waiting. Never resend.
- Standalone `poll` never unlocks automatically. Explicitly unlock after handling the result. Automatic continuation must pass `--dispatch-id <DISPATCH_ID>` and preserve accumulated idle time. Add `--reset-idle` only when the user has checked the GUI and asks to keep waiting with a fresh observation period.

`<BRIDGE_CMD> poll --session .coop/session.json --dispatch-id <DISPATCH_ID>`

### 4.3 Route results on wake-up

#### A. `outcome == "COMPLETED"`

1. **Reconcile steering first.** For `user_steered == true`, read `steered_messages` and combine the original request with the user's latest instructions. Respect stops and cancellations. If `extra_turns_detected == true`, inspect `extra_turns` for additional GUI messages.
2. **Check the protocol.** `protocol_valid` confirms the header and unique final reply. `auto_unlocked` reports only lock release. Always inspect `res.state` and the body before judging task completion. If `protocol_valid == false` because of missing tags, multiple `final_answer` messages, duplicate turns or `duplicate_check_incomplete`, inspect `protocol_issue`, `final_answer` and workspace changes. Never assume success. If still unclear, unlock when appropriate and send one strictly read-only `SYNC` to recover the missing status.
3. **Route by `res.state`.**
   - `DONE` → independently verify actual workspace files and command results. Decide whether to unlock and deliver or request `REWORK`. Skip `unlock` only when `auto_unlocked == true`.
   - `NEED_INPUT` → if existing context answers the question, unlock and send `REPLY` with `seq+1`. If a user decision is needed, ask first.
   - `PROPOSAL` → evaluate the objection or alternative. When needed, present the best recommendation for the user's decision before unlocking and sending `REPLY`.
   - `BLOCKED` → inspect `declined_commands` and the current situation. Keep the lock, respect the denial and report at L0.

#### B. Progress and automatic continuation

- For `outcome == "PROGRESS"` (only with `--progress-interval` enabled), check for unexpected extra turns or conflicts. If clear, summarize `last_summary.last_commentary` and the command count in one plain-language sentence at L0. Immediately resume `poll --dispatch-id <DISPATCH_ID>` with the same progress interval and wait settings, without `--reset-idle`. Do not ask the user or resend. On conflict, pause automatic continuation and ask the user to check at L0.
- For `outcome == "WAIT_TIMEOUT"` with `reason == "max_wait_reached"`, automatically continue only with a matched nonempty `turn_id`, `recent_progress == true` and no conflicts or unexpected extra turns. Give a one-sentence progress update and resume `poll --dispatch-id <DISPATCH_ID>` without `--reset-idle`, preserving idle time. Allow at most two automatic extensions per task. Never repeat `send`. If the limit is reached, progress is stale or a conflict appears, follow the exception procedure.

#### C. Exceptions

Keep the dispatch lock frozen in all cases. Never resend automatically.

- `SEND_FAILED`, including `uncertain: true`, or `status` showing a lingering `active.outcome == "SENDING"` → inspect status and errors. Ask the user to confirm receipt in the Codex GUI. If queued, resume `poll --dispatch-id <DISPATCH_ID>`. Only after confirming non-delivery and no remaining execution may you explicitly unlock and decide whether to resend. Keep the lock if uncertain.
- `FAILED` → report `error_code` and `error_hint` at L0 for quota, authentication, context, network or sandbox errors. Never retry quota or authentication failures automatically.
- `INTERRUPTED` → in a Git repository inspect `git status` and `git diff`. Elsewhere inspect recently modified files and remaining processes. Preserve the current state without automatic rollback. Report at L0 and await instructions. Warn immediately if an extra turn without a `userMessage` continues changing files.
- `MAYBE_WAIT_APPROVAL`, `WAIT_TIMEOUT` (`start_timeout`, `stall_timeout` or exhausted extensions), `QUERY_ERROR` (including `baseline_not_found` or `locked_turn_not_found`), or `STALE_POLL` → do not declare Codex failed or resend. At L0 report the last `commentary`, command count and specific reason. Let the user check the GUI and decide whether to resume with `poll --dispatch-id <DISPATCH_ID> --reset-idle` or intervene. **For `STALE_POLL`, the active task changed.** Stop the old poller immediately and inspect `status` first. Never continue directly with a newly returned `dispatch_id`.

### 4.4 Explicit unlock

Unless `auto_unlocked` is true, unlock only after handling the turn. This includes successful acceptance, readiness for `REPLY`, `REWORK` or `SYNC`, or confirming it is safe to recover after interruption or delivery failure. Normal unlocks must verify ownership using the current dispatch's ID.

`<BRIDGE_CMD> unlock --session .coop/session.json --dispatch-id <DISPATCH_ID>`

Use `--force` only for emergency manual recovery when the ID cannot be obtained and a human has ruled out concurrent work.
