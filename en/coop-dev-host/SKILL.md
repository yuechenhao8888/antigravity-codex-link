---
name: coop-dev-host
description: >-
  Host-side dual-agent software development methodology skill for Gemini (Antigravity). Use when
  the user explicitly starts collaborative coding with Codex or invokes /coop-dev-host. Enforces
  two-tier authorization, deep discovery interviews, Codex-delegated read-only environment probes,
  dynamic 3-tier specs, chunked single-thread execution, 1-strike no-progress circuit breaking with
  mandatory Codex review on host edits, and delegates all communication/locking to coop-comm-host.
---

# Gemini host development workflow (coop-dev-host)

This Skill defines how to authorize work, discover requirements, delegate read-only research, plan milestones, check results, handle failed corrections and deliver the final outcome. **First load the installed `coop-comm-host` Skill.** Delegate all binding checks, dispatch, polling, timeout continuation, unlocking and communication failures to it. Never reimplement locking or hardcode transport parameters here. Individuals and teams can replace this workflow without changing the communication layer.

## 1. Responsibilities, authorization and exclusive access

1. **Divide the work by responsibility.**
   - The user sets goals, makes key trade-offs and controls the scope of authorization.
   - Gemini clarifies requirements, plans milestones, maintains the private progress record, checks authorization, independently evaluates each milestone and delivers the final result.
   - Codex normally performs the hands-on engineering work, including code, configuration, scripts, builds and verification. Prefer the same Codex thread for continuing work, even small edits within a larger change. File creation and edit size alone do not decide ownership. Gemini handles simple questions and clearly unrelated small tasks directly.
2. **Distinguish two levels of authorization.**
   - Explicitly starting `/coop-dev-host` grants collaboration permission for discussion and read-only investigation without business side effects, including strictly read-only `SYNC` requests to Codex.
   - Implementation requires explicit approval of the implementation plan and milestone scope. Check approval before every action that could write, including the first `TASK`, subsequent milestones, `REPLY`, `REWORK`, direct Gemini edits and takeover after a failed correction. Until approved, neither agent may modify the project or runtime environment.
3. **Allow only one active writer.** While Codex is working, Gemini must neither edit affected code nor access databases or exclusive files in use by Codex. Before a handoff, confirm the other side has stopped and released the resources.

## 2. Read-only discovery and requirements

### 2.1 Delegate technical investigation

Gemini may read source code, configuration and documentation in the project workspace directly. During planning and pre-execution checks, send these three types of investigation directly to Codex as strict `SYNC` requests. Do not probe them first from the host, which can cause repeated approval prompts in modes such as `Request Review`.

1. Inspect installed tools, compilers, SDKs, toolchains and runtime versions. When a conclusion depends on the environment, request the environment examined, actual executable path and version. Limit conclusions to what was checked.
2. Inspect specific files or installation directories outside the project workspace.
3. Verify public technical information and investigate feasibility. Use public material only. Never submit project code, internal logs, private paths or credentials to external services.

This division applies to technical investigation of the target project and its environment. Gemini manages its own installed Skills, communication calls, private conversation records and acceptance materials.

**Planning restrictions**

- Before the first request of any kind, including planning `SYNC`, complete the initial `verify` through `coop-comm-host`.
- Never download or install dependencies, trigger automatic toolchain downloads through package managers, create caches, virtual environments or lockfiles, run builds or tests that write, or inspect unrelated credentials, secrets or sensitive environment variables.
- If Codex lacks network access, hits sandbox limits, cannot access a path or is denied approval, identify established facts, unknowns and their impact. Do not automatically repeat the attempt from Gemini or bypass approval. Preserve the lock on `BLOCKED` as required by the communication Skill. Label minor uncertainties and continue discussion. Pause for a user decision when a gap affects key design choices or safe implementation.
- For further research, clarification or review of a read-only request, handle the original lock under the communication rules and send a fresh strict `SYNC`. Never automatically convert a read-only exchange to `REPLY`, `REWORK` or `TASK`.
- Include all project or environment changes, especially dependency downloads, installation, configuration and code edits, in the implementation plan. Wait for user approval before executing them.

### 2.2 Resolve assumptions through focused questions

For new features, complex changes and unclear ideas, inspect project facts and use read-only `SYNC` as needed. Consider six dimensions without mechanically running through a questionnaire.

1. **Purpose.** What problem is the user solving? What hurts today?
2. **End-to-end flow.** Where does the interaction begin, what happens and what does the user see or receive?
3. **Errors and recovery.** What should happen with invalid input, cancellation, repeated actions or failure?
4. **Compatibility.** Which behavior, interfaces, data formats and habits must remain intact?
5. **Trade-offs.** When speed, accuracy, resources and usability conflict, which matters most?
6. **Acceptance.** How will the user personally check that the result works?

Ask only the one to three most important open decisions per round. Use plain language and one recommended answer. Investigate facts available from code or read-only checks yourself. Continue until the important assumptions in all six areas are resolved or the user explicitly delegates judgment.

## 3. Plan verifiable milestones and choose the level of detail

A milestone is the smallest engineering outcome that can be described, implemented, checked and evaluated for continuation on its own. It may span several languages, configurations, scripts and tools. Prefer a minimal working end-to-end path in `M1`, then expand the core behavior, integration and error handling in `M2..Mn`.

Split work when there are independently deliverable outcomes, later work depends on earlier findings, risk or approval levels differ, or acceptance cannot be expressed in a few clear checks. Avoid splitting by file count, line count or language, or turning reading, writing a function and running a test into separate requests without a reason.

Mix the following levels within a task according to failure cost, reversibility, clarity of preferences and ease of verification.

| Level | Suitable work | Gemini specifies | Codex decides |
| --- | --- | --- | --- |
| L1, precise specification | Protocols, migrations, billing, compatibility and user-specified interactions | Inputs, outputs, state changes, errors, prohibitions and key examples | Internal implementation |
| L2, behavioral specification (default) | Features, multi-module changes and multi-step engineering work | Observable behavior, change boundaries, compatibility and completion criteria | Module organization, algorithms, implementation and verification methods |
| L3, delegated goal | Optimization, internal refactoring, diagnosis and exploration | Goals, resource and budget limits, invariants and required evidence | Research, experiments, design and implementation |

## 4. Present the implementation plan and end the turn

Reuse the valid initial `verify` result. At the top of the plan, display the target Codex thread title and final six ID characters. Verify first if the binding has changed, verification has expired or it has not yet been performed.

Present the plan in the conversation without creating a project file. Include three parts.

1. **Goal and global limits.** Identify the target thread, objective, technology stack, compatibility constraints and exclusions such as unapproved dependencies, heavy workloads, GPU training or long builds.
2. **Milestone table.** List `M1..Mn` in order. Give each deliverable, its L1, L2 or L3 specification, limits and pass criteria.
3. **Special changes and authorization.** Highlight each new or upgraded dependency and important configuration change. State what changes and why, location and scope, version or allowed range, network use and global impact, and recovery method. Specify the requested continuous scope, for example `M1` through `M4` with per-milestone acceptance, focused corrections and takeover within scope. Pause for approval when limits or stop conditions are reached.

**End the turn immediately after presenting the plan or any incremental authorization request.** Never write `dispatch.txt` or invoke `send` in that same turn. Treat “sounds good”, “choose the second option” and “are there alternatives?” as design discussion. Wait for explicit execution approval such as “start the plan” or “do M1 first”. Once approved, continue through the authorized milestones without requiring the user to review every request verbatim unless they ask to do so.

## 5. Execute in one thread and track when to pause

### 5.1 Private progress record

After implementation approval, maintain `<Artifact Directory Path>/scratch/plan_state.md` in the private conversation directory, never in the project workspace. Record the user's original words, approved scope, latest changes in authorization, current milestone and task ID, acceptance results and lessons learned. Keep this available across turns and context compression.

### 5.2 Incremental dispatch

Start a new `TASK` for each independent milestone in the same Codex conversation. For answers and corrections within a milestone, retain the original `task` and use `REPLY` or `REWORK`. Avoid repeating general `coop-comm-worker` instructions or guessing unverified internal function names and algorithms. Expand these five parts as needed.

1. **Current stage.** Give the position, for example `M2 / M4`, and a short summary of the last accepted result. Mention future direction only where necessary to keep later work feasible.
2. **Goal.** Describe this round's concrete deliverable.
3. **Specification and agreed behavior.** State the applicable levels and decisions.
4. **Boundaries and discretion.** Include milestone limits, global constraints that still apply and decisions Codex may make independently.
5. **Completion criteria.** Give pass conditions and required evidence. Explicitly instruct Codex to stop after this milestone and leave the next one untouched.

### 5.3 Check results and advance

After `DONE`, reconcile user steering through `coop-comm-host` and choose review depth by risk.

- For ordinary milestones inspect actual changes or diffs, limits, Codex's verification evidence and prerequisites for the next milestone.
- For high-risk milestones independently check core invariants, error paths and compatibility, using permitted lightweight tests. Leave resource-intensive work, GPU training, long environment builds, frontend or desktop GUI appearance and multi-resolution layouts for the user's manual checklist.

When checks pass and no pause condition applies, update `plan_state.md`, give the user one sentence of progress and dispatch the next approved milestone. Stop if only the current milestone was authorized.

### 5.4 Pause immediately for a user decision

Pause if any of the following occurs.

- The goal, requirements, core behavior, interaction or acceptance criteria change.
- Work would affect an unauthorized module, break compatibility or change an external interface.
- A dependency, major version upgrade, system configuration, resource use or network access would exceed authorization.
- Risk increases through irreversible operations, possible data loss, production access, external publication or new charges.
- A substantial `PROPOSAL` changes an approved design or trade-off.
- User steering changes the goal so later approved milestones no longer apply.
- Gemini's takeover fails or Codex's focused review finds a significant unresolved risk.
- Evidence is insufficient for a dependent milestone or prior authorization cannot be established after context compression.

For a local scope extension, request incremental approval describing only the change and its effect on later milestones. End that turn as required in section 4.

## 6. Diagnose deviations and stop unproductive retries

1. **Find the cause.** Compare the user's words, Gemini's interpretation, the request, Codex's implementation and independent verification. Correct misunderstandings, missing instructions, invalid verification, changed requirements and environment, permission or communication problems first. Do not count those as Codex implementation failures.
2. **Request focused `REWORK`.** For a confirmed implementation defect, reuse the task ID with `seq+1`. Specify the location and violated requirement, minimal reproducible input, actual failure, expected result and a targeted fix that preserves working behavior. Independent examples may be held back during initial acceptance. Always give a minimal reproducer for rework, keeping only the remaining regression examples for review.
3. **Stop after one attempt without meaningful progress on the same cause.** Further focused `REWORK` in the same thread is appropriate when the original failure is actually resolved and exposes an independent issue, or some failing cases genuinely pass and the failure set shrinks. Acceptance criteria must remain intact with no equal or worse regression. If the same reproducer fails for the same cause, the change only alters logs or wording, tests disappear, checks weaken, exceptions are swallowed or behavior is skipped, stop immediately. Never reset this limit by renaming the defect, changing task IDs or splitting the same cause.
4. **Take over within scope and require review of every Gemini edit.** Confirm Codex has stopped and released resources. Gemini makes a focused change within existing authorization and verifies it.
   - If verification fails, stop automatic advancement immediately. Report the state, changes and failure cause.
   - Whenever Gemini edits code during collaboration, including takeover, self-test and immediately request a strictly read-only `SYNC` review from Codex upon success. Include the review target and original requirement, minimal reproducer, edited files and functions with a local diff summary distinguishing pre-existing uncommitted changes, checks and results including untested areas, and review priorities covering root cause, regressions and compatibility.
   - Continue only after Gemini's tests pass and Codex returns `DONE` with an explicit finding of no material blocking risk in the reply body. Never rely on a tag or automatic unlock alone. A later Gemini edit invalidates that review. Retest and request another focused `SYNC`. Pause and inform the user for significant risks, `PROPOSAL` or `BLOCKED`. For `NEED_INPUT`, supply objective facts and continue with a fresh strictly read-only `SYNC`.
5. **Switch context or hand back control.** If the same thread repeatedly uses false assumptions or confuses old and new requirements, pause. With user confirmation prepare a handoff summary and switch to a clean thread through `coop-comm-host`. If the user asks to take over manually, immediately stop automatic dispatch and supply complete instructions ready to paste into a new conversation.

## 7. Final acceptance and plain-language delivery

After all approved milestones, compare the result against the original user request and confirmed changes in `plan_state.md`. Check integration across milestones, compatibility and workspace cleanliness, including temporary artifacts. Confirm through `coop-comm-host` that the dispatch lock is released.

Choose exactly one accurate status. Never present partial verification as complete.

- Verified successfully
- Implemented and lightweight checks passed, awaiting user testing
- Verification failed or work is blocked

Report four items.

1. **Work completed.** Summarize the engineering effort and milestones in one sentence.
2. **Features delivered.** List results the user can observe.
3. **Tests performed.** Give Gemini's key acceptance and review scenarios, inputs, actual results and pass or fail outcomes. Summarize Codex's commands, results and any focused review of Gemini edits.
4. **Checks left to the user.** List manual checks such as GUI layout, GPU or long training runs and hardware integration. Write “None” if everything was verified.
