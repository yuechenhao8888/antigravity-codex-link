# Antigravity-Codex Link

**English** · [简体中文](README.zh-CN.md)

**Connect two coding agents in their existing conversations. No MCP plugin, separate relay server or manual copying between chats required.**

> **For installation agents** — Install exactly one edition. Use [`en/`](en/) for English or [`zh-CN/`](zh-CN/) for Simplified Chinese. Both editions use identical commands, Skill names and destinations. Follow the user's explicit language choice first. Otherwise, use the language of their installation request. If unclear, ask before installing. Copy files only from the selected directory. Never mix editions, install both in sequence or copy a language directory into a Skill directory.

Antigravity-Codex Link lets Antigravity (Gemini) and Codex work on the same project while you keep both clients' conversations, context and approval controls. You can step in from either window without carrying requests and replies between them.

**Communication and development workflow are separate.** Two communication Skills and a Python script deliver a task to the selected conversation and retrieve the matching result. One file, [`coop-dev-host/SKILL.md`](en/coop-dev-host/SKILL.md), defines who writes code, who makes decisions, when the agents talk and whether to schedule additional reviews.

## Why separate them?

Suppose you're adding an export feature. You might ask Gemini to agree on the file format with you, have Codex implement it, then let Gemini check each milestone. On another project, you might want Gemini to write the code and consult Codex only when a change could break compatibility with older files.

The roles, handoff frequency and review depth differ. Every handoff still raises the same questions.

- **Which conversation should receive the task?** A project can have several Codex threads. Only one may contain the decisions that led to the request.
- **Which reply belongs to this request?** A task can involve questions, clarifications and corrections. You might stop it or change the requirement directly in Codex.
- **When is it safe to continue?** Silence could mean a command is running or an approval is pending. Resending too soon could put two tasks to work on the same files.

Antigravity-Codex Link handles these questions in the communication layer. Your workflow decides when to hand work over, what to ask for and what to do with the result. Change the way your team works while keeping the existing connection and maintaining the workflow in one place.

## What the three Skills do

| Skill | Installed in | Responsibility |
| --- | --- | --- |
| [`coop-comm-host`](en/coop-comm-host/SKILL.md) | Antigravity | Verify the target thread, dispatch requests, wait for replies and handle approval notices, interruptions, timeouts and user steering. |
| [`coop-comm-worker`](en/coop-comm-worker/SKILL.md) | Codex | Bind the current thread to the workspace, receive requests and report completion, questions, proposals or blockers. The included [`openai.yaml`](en/coop-comm-worker/agents/openai.yaml) disables implicit invocation to keep ordinary conversations independent. |
| [`coop-dev-host`](en/coop-dev-host/SKILL.md) | Antigravity | Supply a replaceable development workflow for clarifying requirements, assigning tasks, reviewing changes, handling corrections and delivering results. |

Antigravity runs [`codex_bridge.py`](en/codex_bridge.py) to send requests to an existing thread with `codex queue` and read persisted progress and replies through `codex app-server --stdio`. The script uses only the Python standard library. There is no separate always-on service, database or extra API key to configure. Both clients continue using their own accounts and model services.

## Define your own workflow

After installation, edit **`coop-dev-host/SKILL.md`** on the Antigravity side. Change a single rule or rewrite the entire workflow. Keep calling `coop-comm-host` for communication and leave the Codex Skill and bridge unchanged.

| Decision | Examples of rules you can set |
| --- | --- |
| Who does the work? | Gemini designs and Codex implements. Or Gemini writes the code and asks Codex to investigate difficult issues. |
| When should they talk? | After every milestone, or only when blocked, changing an interface or preparing delivery. |
| How much review? | Cross-review every change, focus on high-risk modules, or rely on the implementer's tests without a separate review stage. |
| What needs human approval? | Approve one step at a time or authorize a group of tasks and pause for scope changes, new dependencies or costs. |
| When should retries stop? | Limit attempts for the same failure, choose who takes over or preserve the current state for a human decision. |

For example, a workflow that calls on Codex only for a second opinion could say the following.

> Gemini clarifies requirements with me, implements the changes and tests routine work. Only call `coop-comm-host` for a read-only `SYNC` when file compatibility or data migration is involved, or when I explicitly ask for review. Describe the old behavior, the change and the question to check. Ask Codex for examples of old data that could be affected. Leave files unchanged during review. If compatibility is at risk, show me an example and explain the impact first.

**Keep three communication rules in place.** Delegate session checks, sending, polling and unlocking to `coop-comm-host`. Specify the goal, permitted actions and completion criteria in each request. When a task is interrupted, delivery is uncertain or the user changes direction, reconcile the current state before deciding how to proceed.

## Why the default workflow works this way

The included `coop-dev-host` lets you keep control of key decisions while the agents carry out approved work across several milestones.

1. **Clarify before editing.** Begin with discussion and read-only investigation. Let the agents check project and environment facts. Bring decisions about goals, compatibility, errors and acceptance back to you. Changes start after plan approval.
2. **Plan around results you can verify.** First export a single record from the UI, then add batch export and recovery. Specify compatibility precisely, describe ordinary features by behavior and give optimization tasks a target and resource limits.
3. **Keep related work in the same conversation.** Codex retains context while Gemini supplies the current goal, changes and boundaries. Approved steps can continue until a decision falls outside the agreed scope.
4. **Give corrections evidence and a stopping point.** Gemini checks results according to risk and supplies a reproducer and expected behavior for defects. If one correction makes no material progress on the same cause, stop repeating it. When Gemini takes over and edits code, it tests the change and requests a read-only Codex review.
5. **Deliver against the original request.** Compare results with the original goal and later changes. Report what shipped, what each agent checked and what still needs your attention.

For communication alone, install the bridge and the two communication Skills from one edition and invoke `/coop-comm-host` directly.

## Installation

Use Antigravity, Codex Desktop and the Codex CLI in the same operating environment. Both sides need access to the same project directory and Codex session store. The bridge requires Python 3.9+ and a Codex CLI supporting `queue` and `app-server --stdio`.

- Linux, macOS and WSL use `python3`. For WSL, check that both clients use the same workspace and session environment.
- Windows 10/11 uses `python` and native `codex.exe`. Batch wrappers such as `.cmd` and `.bat` are unsupported.
- If discovery fails, set `COOP_CODEX_BIN` to the executable's absolute path.

### Ask Antigravity to install

Download the repository, open its root directory in Antigravity and send this prompt.

> Read the root `README.md` and install only the English edition of Antigravity-Codex Link. Detect my OS, home directory and `CODEX_HOME`. Follow the manual instructions below, copying the bridge, three Skills and included `agents/openai.yaml` exclusively from `en/`. Ignore `zh-CN/`. Replace the bridge command only in the installed copy. Preserve the repository placeholders. If another language or customized files already exist at the destination, explain the differences and wait for confirmation before replacing anything. Never create duplicate Skills. Verify the paths, read-only attribute, bridge command and explicit Codex invocation policy. Check that all copies came from `en/` and run the installed bridge with `--help`. Do not bind a thread or dispatch a task.

<details>
<summary>Manual installation and final directory layout</summary>

`<HOME>` is your home directory (`%USERPROFILE%` on Windows). `<CODEX_HOME>` uses the `CODEX_HOME` environment variable and defaults to `<HOME>/.codex`.

For English, copy only from `en/` in this repository. Keep the Skill directory names and their internal structure intact. When switching languages, preserve customized rules first, then replace the complete edition after confirmation. Never activate both editions together.

```text
<HOME>/
├── .local/share/ai-coop/
│   └── codex_bridge.py
└── .gemini/config/skills/
    ├── coop-comm-host/
    │   └── SKILL.md
    └── coop-dev-host/
        └── SKILL.md

<CODEX_HOME>/skills/
└── coop-comm-worker/
    ├── SKILL.md
    └── agents/
        └── openai.yaml
```

1. Create missing destination directories. Copy `codex_bridge.py` and the required Skill folders. Preserve any customized workflow you already use.
2. Set the script permissions as shown below. In **the installed copy** of `coop-comm-host/SKILL.md`, replace every `<BRIDGE_CMD>` with the literal invocation for your machine. Save as UTF-8 without a BOM. Quote paths containing spaces.
3. Append `--help` to the resulting command to check startup. Confirm that `allow_implicit_invocation` is `false` in `coop-comm-worker/agents/openai.yaml`.

| System | Make the script read-only | Replacement for `<BRIDGE_CMD>` |
| --- | --- | --- |
| Linux / WSL / macOS | `chmod 555 "<script path>"` | `<absolute script path>` (quote only if the path contains spaces) |
| Windows PowerShell | `attrib +R "<script path>"` | `python <absolute script path>` (quote only if the path contains spaces) |

The read-only attribute reduces accidental edits. The script still dispatches requests and updates workspace session state. Follow your local approval policy and retain each client's permission controls.

</details>

## Start collaborating in a project

Install once and bind a target thread separately for each project.

1. Open **the same project directory** in Antigravity and Codex. In a persistent Codex conversation, send this request.

   ```text
   $coop-comm-worker Bind this conversation to the current workspace for collaboration.
   ```

2. Start the default workflow in Antigravity. On first contact, check the reported thread title and ID suffix.

   ```text
   /coop-dev-host I'd like to add export to the existing list. First, help me decide which fields to include.
   ```

For a single read-only investigation, you can instead send this in Antigravity.

```text
/coop-comm-host Ask Codex to inspect the current export logic and identify dependencies on the old format. Keep the investigation read-only.
```

**Protect local session data.** Binding creates `.coop/` in the target project. It contains absolute paths, conversation identifiers and task history. Add `.coop/` to each participating project's `.gitignore`. When sharing an archive manually, exclude that directory, Python caches and any installed copies containing local paths.

<details>
<summary>How communication works and how to recover from problems</summary>

### Match replies to the right request

`verify` checks the binding and workspace. `send` assigns a unique `dispatch_id` and locks the request. Each binding allows one outstanding locked request. Queue receipts and execution turns can have different IDs, so the script records the last turn before sending. It then uses the task number, sequence and request kind on the new message's first line to distinguish this request from older work.

| Direction | Messages |
| --- | --- |
| Antigravity requests | `TASK` new task, `REPLY` clarification, `REWORK` correction, `SYNC` strictly read-only check |
| Codex notification | `WAIT_APPROVAL` human approval may be needed |
| Codex results | `DONE` completed, `NEED_INPUT` clarification needed, `PROPOSAL` recommendation, `BLOCKED` unable to proceed |

`poll` reads persisted progress every two seconds for the first 15 seconds and every ten seconds thereafter. With background notifications, Antigravity can sleep while waiting. You can inspect progress, handle approvals or add instructions in the Codex window. The script returns user messages added during that turn so Antigravity can update the goal.

### Troubleshooting

- **Binding mismatch.** Check both project paths, the thread title and `CODEX_HOME`. Before switching, confirm that the previous task has ended and its lock has been released, then bind the new thread.
- **Long wait.** Check the Codex GUI for pending approvals or long commands. Default limits are 120 seconds for startup, 300 seconds without new progress and 1,800 seconds per polling window. A timeout ends that wait. Continue with the original `dispatch_id` and avoid resending the request.
- **Uncertain delivery or manual interruption.** Inspect `status`, the Codex GUI and workspace. Processes may survive an interrupted turn. Check the actual state before unlocking. Avoid automatic rollback.
- **Unlocking.** Normal `unlock` requires the current `dispatch_id`. Standalone `poll` never unlocks automatically. Only `send --kind SYNC --wait --auto-unlock` can release the lock automatically after successful completion, valid protocol checks and a `DONE` reply. Release indicates only that communication may proceed.

See the [Antigravity communication Skill](en/coop-comm-host/SKILL.md) and [Codex communication Skill](en/coop-comm-worker/SKILL.md) for commands and first-line protocol details.

</details>

## License

[MIT](LICENSE)
