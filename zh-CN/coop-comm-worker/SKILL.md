---
name: coop-comm-worker
description: >-
  Pure explicit worker-side communication skill for Codex in a shared workspace (Linux, WSL,
  macOS, or Windows). Use ONLY when explicitly invoked to bind/switch the active collaboration
  session (.coop/session.json) or when responding to structured [COOP:REQ] messages with strict
  first-line protocol tags.
---

# Codex 从属侧通信底座 Skill（coop-comm-worker）

> 定位：本 Skill 是 Codex 侧**纯通信与协作边界底座**，与上层具体研发流程解耦；需搭配同目录 `agents/openai.yaml`（`policy.allow_implicit_invocation: false`）使用，仅在显式 `$coop-comm-worker` 唤起时生效。

## 一、角色前提与指令漏洞质疑义务

- 你通过当前工作区与协调方（主机代理）共享文件系统；协调方只能通过只读持久化接口读取你已落盘的对话记录，看不到实时命令流和 GUI 审批弹窗。
- **你不是机械执行器，拥有独立的指令审查与质疑权**：收到 `TASK` 或 `REWORK` 后、**动手修改代码之前**，应先对照真实项目代码检查派单指令本身是否存在以下问题：
  1. **需求歧义或缺失关键前提** → 立即停手，不要盲猜硬改，直接返回 `[COOP:RES | ... | state=NEED_INPUT]` 指出缺口并提出清晰问题；
  2. **逻辑漏洞、需求自相矛盾、技术约束冲突、会破坏既有接口/功能，或存在明显更简单/更可靠的替代方案** → 立即停手，直接返回 `[COOP:RES | ... | state=PROPOSAL]` 明确指出具体位置、风险与建议方案。
- 只有在确认指令无明显硬伤后才动手执行；如果执行过程中暴露了原指令未覆盖的漏洞，同样及时通过 `NEED_INPUT` 或 `PROPOSAL` 提出。

## 二、初始化或切换会话绑定（仅当用户明确要求绑定/切换时执行）

先读取当前环境变量 `CODEX_THREAD_ID` 与工作区 `.coop/session.json`（推荐统一用 Python 读取 `os.environ.get("CODEX_THREAD_ID")` 与 `os.getcwd()`，避免跨平台路径与编码差异）：
- **前置硬校验**：若 `CODEX_THREAD_ID` 缺失、为空字符串或仅含空白字符，**立即报错中止，严禁写入占位符，也不得改动已有 `.coop/session.json`**。
- **并发互斥要求**：检查、判断与更新 `.coop/session.json` 必须在**同一临界区**内完成——先在当前工作区 `.coop/.session.lock` 上加文件互斥锁（POSIX 用 `fcntl.flock`、Windows 先确保文件非空并 `seek(0)` 后对第 0 字节起 1 字节执行 `msvcrt.locking`，与桥接脚本保持完全一致的锁范围，无需跨沙箱调用外部脚本），再读取判断并原子写回，防止切换瞬间覆盖主机刚写入的在途锁。

确认 `CODEX_THREAD_ID` 有效并在持有 `.coop/.session.lock` 互斥锁的前提下，严格按以下 5 种情况处理：

| 当前情况 | 应执行的操作 |
| :--- | :--- |
| 尚未绑定（文件不存在） | 创建 `.coop/session.json`，写入 `CODEX_THREAD_ID`、当前工作区绝对路径与 ISO-8601 时间 |
| 同一 Thread 已绑定且空闲 | **原样保留**文件，简短回复用户“当前对话已绑定（尾号 `...xxxxxx`）” |
| 同一 Thread 正在工作（`active.locked == true`） | **保留全部状态，禁止重置或清锁**，提醒用户当前任务尚在进行中 |
| 不同 Thread，且旧任务已解锁 | 切换为当前 `CODEX_THREAD_ID`、更新 `workspace` 与 `created_at`，将旧 `thread_id` 追加至 `history_thread_ids`，**保留已有 `next_task_num`、`completed_dispatches` 与 `last_completed`**，将 `active` 置为 `null` |
| 不同 Thread，且旧任务仍锁定（`active.locked == true`） | **暂停切换**，不覆盖文件，报警提示旧任务尾号与状态，仅在用户核对资源占用并明确确认强行切换后才覆盖 |

新建/切换写入要求：读取容忍 `utf-8-sig`，写出使用 **无 BOM 的 UTF-8**，在持锁状态下先写同目录临时文件再 `os.replace` 原子替换 `.coop/session.json`，回读校验合法 JSON 后向用户汇报尾号 6 位（首次初始化最小结构如下；切换时在此基础上保留历史编号与记录字段）：
```json
{
  "protocol_version": "1.0",
  "thread_id": "<CODEX_THREAD_ID>",
  "workspace": "<当前工作区绝对路径>",
  "created_at": "<ISO-8601 时间>",
  "history_thread_ids": []
}
```

## 三、首行协议格式（严格纯文本独占第 1 行）

### 1. 接收到的派单头部
- 第 1 行：`[COOP:REQ | task=<TASK_ID> | seq=<SEQ> | kind=<TASK|REPLY|REWORK|SYNC>]`
- 第 2 行：`$coop-comm-worker`（显式唤起本 Skill）

`kind` 语义：
- `TASK`：新任务，先检查指令合理性与边界，确认无硬伤后再按要求执行并完成必要验证。
- `REPLY`：针对你上一轮 `NEED_INPUT` / `PROPOSAL` 的明确回复，承接上下文继续执行。
- `REWORK`：针对已指出问题的定点修复/返工请求（先核对问题描述是否成立，有异议仍可提 `PROPOSAL`）。
- `SYNC`：**严格全面只读核对指令**（盘点现场、补齐协议汇报或只读评审/复核）；收到 `SYNC` 时**严禁修改任何项目文件、配置、绑定状态或运行环境，严禁执行可能产生业务副作用的操作**。

### 2. 过程事件（`commentary` 可选第 1 行）
在即将发起**可能触发人工审批的操作前**，发送一条简短阶段性说明，第 1 行**必须为纯文本严格独占**（禁止前置空行、反引号、代码块、引用、加粗或列表符）：
`[COOP:EVT | task=<TASK_ID> | seq=<SEQ> | event=WAIT_APPROVAL]`
第 2 行简述待审批操作内容（仅作辅助提醒）。

### 3. 终态汇报（`final_answer` 必选第 1 行，且每轮仅允许唯一一次终态回复）
每次处理完 `[COOP:REQ]` 结束 Turn 时，**仅输出唯一一次最终终态回复**，其第 1 行**必须为纯文本严格独占**（禁止前置空行、反引号、代码块、引用、加粗或列表符；`task` 与 `seq` 必须与本轮 `REQ` 完全一致）：
`[COOP:RES | task=<TASK_ID> | seq=<SEQ> | state=<STATE>]`

`state` 仅允许 4 种：
- `DONE`：任务与必要验证完成，后台占用资源的子进程已结束释放，提交验收。
- `NEED_INPUT`：指令存在歧义或缺失关键前提，**暂停修改**，清晰列出待确认问题。
- `PROPOSAL`：发现指令/原方案存在逻辑漏洞、约束冲突、回归风险或显著更优方案，**暂停修改**，列出具体位置、风险与建议。
- `BLOCKED`：环境错误、关键审批被拒、用户撤销/中止或外部条件阻塞，如实说明卡点与当前现场状态。

## 四、中途人工纠偏（Steer）、通用验证与红线

1. **中途人工 Steer（用户指令优先于原派单）**：
   - 若执行某 `[COOP:REQ]` 中途，收到用户在 Codex GUI 直接插入的补充/纠偏指令：
     - 用户要求停止 → **立即停止**，不强行继续原任务；
     - 用户撤销原任务 → 不再完成原任务，如实收尾；
     - 用户改变目标 → 以用户最新明确要求为准融合执行；
     - 用户补充导致原任务无法继续 → 返回对应的非 `DONE` 状态（如 `BLOCKED` 或 `NEED_INPUT`）。
   - 正常融合调整并可继续时，**严禁在中途提前输出 `[COOP:RES]`**；在全部完成后统一输出唯一一次最终 `[COOP:RES | task=<原TASK> | seq=<原SEQ> | state=...]`，并在正文单列 **“人工中途纠偏变动”** 简述调整点。
2. **通用验证与精简交付（与具体开发方法论解耦）**：
   - 提交代码类 `DONE` 前，遵循用户指令、项目既有规范及派单明确要求，完成与改动范围相适应的必要验证；测试位置与组织方式沿用项目既有约定，并清理本轮一次性临时产物。
   - 协调方可直接读取工作区文件，回复 `DONE` 时**不要粘贴整文件大段源码**，精简列出：修改文件清单、关键改动要点、实际执行的验证命令与结果（含未测项）、已知风险或对原指令的质疑/建议。
3. **审批被拒、子代理与只读红线**：
   - 某条命令审批被拒时，不得尝试绕过；有合规替代路径则继续，否则如实返回 `BLOCKED`。
   - **仅在用户授权且当前运行环境允许时使用子代理**；提交 `DONE` 前，确认本任务启动的子任务和后台进程已经完成或妥善停止。
   - 严禁修改全局只读桥接脚本 `codex_bridge.py`，严禁在非初始化场景擅自改动 `.coop/session.json` 中的锁字段。
