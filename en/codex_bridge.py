#!/usr/bin/env python3
import argparse
import collections
import contextlib
import datetime
import json
import os
import pathlib
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid

if os.name == "nt":
    import msvcrt
else:
    import fcntl

DEFAULT_INTERVAL = 10.0
DEFAULT_FAST_INTERVAL = 2.0
DEFAULT_FAST_WINDOW = 15.0
DEFAULT_MAX_WAIT = 1800.0
DEFAULT_STALL_WAIT = 300.0
DEFAULT_START_WAIT = 120.0
DEFAULT_APPROVAL_WAIT = 15.0
DEFAULT_PROGRESS_INTERVAL = 0.0
DEFAULT_QUEUE_TIMEOUT = 30.0
DEFAULT_MAX_TURN_PAGES = 20
DEFAULT_MAX_ITEM_PAGES = 200

TASK_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
CYCLIC_TASK_RE = re.compile(r"^T(\d{2})$")
ANY_TNUM_RE = re.compile(r"^T(\d+)(?:#|$)")
REQ_RE = re.compile(r"^\[COOP:REQ\s*\|\s*task=([A-Za-z0-9_-]+)\s*\|\s*seq=(\d+)\s*\|\s*kind=(TASK|REPLY|REWORK|SYNC)\]$")
EVT_RE = re.compile(r"^\[COOP:EVT\s*\|\s*task=([A-Za-z0-9_-]+)\s*\|\s*seq=(\d+)\s*\|\s*event=([A-Z_]+)\]$")
RES_RE = re.compile(r"^\[COOP:RES\s*\|\s*task=([A-Za-z0-9_-]+)\s*\|\s*seq=(\d+)\s*\|\s*state=(DONE|NEED_INPUT|PROPOSAL|BLOCKED)\]$")

ERROR_HINTS = {
    "usageLimitExceeded": "Codex usage limit reached. Check your quota in the Codex GUI before continuing.",
    "rateLimitExceeded": "Codex rate limit reached. Try again later.",
    "unauthorized": "Codex authentication expired. Sign in again in the Codex GUI.",
    "httpConnectionFailed": "Codex could not connect. Check the network before deciding whether to retry.",
    "responseStreamDisconnected": "The Codex response stream disconnected. Check the workspace before deciding whether to retry.",
    "responseTooManyFailedAttempts": "Repeated attempts to connect to Codex failed. Check service status.",
    "serverOverloaded": "Codex is overloaded. Try again later.",
    "contextWindowExceeded": "This Codex thread exceeded its context window. Start a new thread and bind it again.",
    "sandboxError": "Codex sandbox error. Review the error details and adjust the plan.",
}


def normalize_dir(path_str):
    return os.path.normcase(os.path.realpath(path_str))


def is_within_dir(target_path, base_dir):
    try:
        return os.path.commonpath([normalize_dir(str(target_path)), normalize_dir(str(base_dir))]) == normalize_dir(str(base_dir))
    except ValueError:
        return False


def iter_trusted_path_dirs(cwd_now):
    raw_path = os.environ.get("PATH") or ""
    for entry in raw_path.split(os.pathsep):
        cleaned = entry.strip().strip('"')
        if not cleaned or cleaned in (".", "./", ".\\"):
            continue
        if not os.path.isabs(cleaned):
            continue
        if is_within_dir(cleaned, cwd_now):
            continue
        yield pathlib.Path(cleaned)


# Find a trusted Codex executable outside the workspace, preferring native Windows binaries.
def discover_codex():
    cwd_now = os.getcwd()
    env_bin = (os.environ.get("COOP_CODEX_BIN") or "").strip()
    if env_bin:
        if not os.path.isabs(env_bin):
            raise RuntimeError(f"COOP_CODEX_BIN must be an absolute path: {env_bin}")
        if is_windows_cmd_wrapper(env_bin):
            raise RuntimeError(f"Windows requires native codex.exe and cannot use a batch wrapper: {env_bin}")
        p_env = pathlib.Path(env_bin)
        if not p_env.is_file() or (os.name != "nt" and not os.access(env_bin, os.X_OK)):
            raise RuntimeError(f"COOP_CODEX_BIN points to a missing or non-executable file: {env_bin}")
        return env_bin, str(p_env.resolve())

    home = pathlib.Path.home()
    codex_home = pathlib.Path(os.environ.get("CODEX_HOME") or (home / ".codex"))
    candidates = []
    fallback_wrappers = []

    if os.name == "nt":
        for path_dir in iter_trusted_path_dirs(cwd_now):
            candidates.append(str(path_dir / "codex.exe"))
            fallback_wrappers.append(str(path_dir / "codex.cmd"))
            fallback_wrappers.append(str(path_dir / "codex.bat"))

        candidates.append(str(home / ".local" / "bin" / "codex.exe"))
        candidates.append(str(codex_home / "packages" / "standalone" / "current" / "bin" / "codex.exe"))
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            local_app_path = pathlib.Path(local_app)
            desktop_bin_root = local_app_path / "OpenAI" / "Codex" / "bin"
            if desktop_bin_root.is_dir():
                desktop_bins = []
                try:
                    for entry in desktop_bin_root.iterdir():
                        cand = entry / "codex.exe" if entry.is_dir() else (entry if entry.name.lower() == "codex.exe" else None)
                        if cand and cand.is_file():
                            try:
                                mtime = cand.stat().st_mtime
                            except OSError:
                                mtime = 0.0
                            desktop_bins.append((mtime, str(cand)))
                except OSError:
                    pass
                desktop_bins.sort(key=lambda item: item[0], reverse=True)
                candidates.extend(path for _, path in desktop_bins)
            candidates.append(str(local_app_path / "Programs" / "codex" / "codex.exe"))
            candidates.append(str(local_app_path / "Microsoft" / "WindowsApps" / "codex.exe"))
        app_data = os.environ.get("APPDATA")
        if app_data:
            candidates.append(str(pathlib.Path(app_data) / "npm" / "codex.exe"))
        candidates.append(str(codex_home / ".sandbox-bin" / "codex.exe"))

        for ext in ("codex.cmd", "codex.bat"):
            fallback_wrappers.append(str(home / ".local" / "bin" / ext))
            fallback_wrappers.append(str(codex_home / "packages" / "standalone" / "current" / "bin" / ext))
            if app_data:
                fallback_wrappers.append(str(pathlib.Path(app_data) / "npm" / ext))
        candidates.extend(fallback_wrappers)
    else:
        for path_dir in iter_trusted_path_dirs(cwd_now):
            candidates.append(str(path_dir / "codex"))
        candidates.append(str(home / ".local" / "bin" / "codex"))
        candidates.append(str(codex_home / "packages" / "standalone" / "current" / "bin" / "codex"))
        if sys.platform == "darwin":
            candidates.append("/Applications/Codex.app/Contents/Resources/codex")
            candidates.append(str(home / "Applications" / "Codex.app" / "Contents/Resources/codex"))
            candidates.append("/opt/homebrew/bin/codex")
        candidates.append("/usr/local/bin/codex")
        candidates.append("/usr/bin/codex")
        candidates.append(str(codex_home / ".sandbox-bin" / "codex"))

    seen = set()
    found_wrapper = None
    for cand in candidates:
        if not cand or cand in seen:
            continue
        seen.add(cand)
        p = pathlib.Path(cand)
        if not p.is_file():
            continue
        if os.name != "nt" and not os.access(cand, os.X_OK):
            continue
        resolved = p.resolve()
        if is_within_dir(resolved, cwd_now):
            continue
        if is_windows_cmd_wrapper(cand):
            if found_wrapper is None:
                found_wrapper = str(resolved)
            continue
        return cand, str(resolved)
    if found_wrapper:
        raise RuntimeError(f"Windows requires native codex.exe. Rejected the batch wrapper {found_wrapper}. Install codex.exe or set COOP_CODEX_BIN to its absolute path.")
    raise RuntimeError("No trusted Codex executable found outside the workspace. Check the installation or set COOP_CODEX_BIN to an absolute path.")


def is_windows_cmd_wrapper(codex_bin):
    return os.name == "nt" and codex_bin.lower().endswith((".cmd", ".bat"))


def build_codex_cmd(codex_bin, extra_args):
    if is_windows_cmd_wrapper(codex_bin):
        raise RuntimeError(f"Windows requires native codex.exe. Cannot start the batch wrapper: {codex_bin}")
    return [codex_bin] + list(extra_args)


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


# Lock the session with fcntl on POSIX or msvcrt on Windows.
@contextlib.contextmanager
def session_file_lock(session_path, timeout_sec=15.0):
    p = pathlib.Path(session_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lock_path = p.parent / ".session.lock"
    with open(lock_path, "a+b") as lf:
        if os.name == "nt":
            lf.seek(0, os.SEEK_END)
            if lf.tell() == 0:
                lf.write(b"\0")
                lf.flush()
            deadline = time.monotonic() + timeout_sec
            locked = False
            while time.monotonic() < deadline:
                try:
                    lf.seek(0)
                    msvcrt.locking(lf.fileno(), msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    time.sleep(0.05)
            if not locked:
                raise RuntimeError("Timed out acquiring the session file lock")
            try:
                yield
            finally:
                try:
                    lf.seek(0)
                    msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        else:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def load_session(path):
    p = pathlib.Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Session binding file not found: {p}")
    return json.loads(p.read_text(encoding="utf-8-sig"))


def save_session(path, data):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".session-", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp_name, p)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def resolve_next_task_num(session):
    n = session.get("next_task_num")
    if isinstance(n, int) and 0 <= n <= 99:
        return n
    max_num = -1
    for item in session.get("completed_dispatches") or []:
        m = ANY_TNUM_RE.match(str(item))
        if m:
            max_num = max(max_num, int(m.group(1)))
    last_c = session.get("last_completed")
    if isinstance(last_c, dict) and last_c.get("task"):
        m = ANY_TNUM_RE.match(str(last_c["task"]))
        if m:
            max_num = max(max_num, int(m.group(1)))
    return (max_num + 1) % 100 if max_num >= 0 else 0


# Use a short-lived app-server client with separate stdout and stderr readers to avoid pipe deadlocks and leaked processes.
class AppServerClient:
    def __init__(self, codex_bin, timeout_sec=8.0):
        self.codex_bin = codex_bin
        self.timeout_sec = timeout_sec
        self.proc = None
        self.line_queue = None
        self.stderr_tail = collections.deque(maxlen=40)
        self.reader_thread = None
        self.stderr_thread = None
        self.next_id = 1

    def _read_stdout(self):
        try:
            for line in self.proc.stdout:
                self.line_queue.put(line)
        finally:
            self.line_queue.put(None)

    def _read_stderr(self):
        try:
            for line in self.proc.stderr:
                txt = line.rstrip("\r\n")
                if txt:
                    self.stderr_tail.append(txt[:500])
        except Exception:
            pass

    def _cleanup(self):
        if self.proc is not None:
            proc = self.proc
            self.proc = None
            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass

    def __enter__(self):
        self.proc = subprocess.Popen(
            build_codex_cmd(self.codex_bin, ["app-server", "--stdio"]),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.line_queue = queue.Queue()
        self.stderr_tail.clear()
        self.reader_thread = threading.Thread(target=self._read_stdout, daemon=True)
        self.stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self.reader_thread.start()
        self.stderr_thread.start()
        try:
            init_res = self.call("initialize", {"clientInfo": {"name": "antigravity-coop-bridge", "version": "1.3.1"}})
            if not init_res or "error" in init_res:
                err_txt = "\n".join(self.stderr_tail)
                raise RuntimeError(f"app-server initialization failed: {init_res or err_txt}")
            self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "initialized", "params": {}}) + "\n")
            self.proc.stdin.flush()
            return self
        except Exception:
            self._cleanup()
            raise

    def call(self, method, params):
        req_id = self.next_id
        self.next_id += 1
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        deadline = time.monotonic() + self.timeout_sec
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            try:
                line = self.line_queue.get(timeout=remaining)
            except queue.Empty:
                break
            if line is None:
                break
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if obj.get("id") == req_id:
                return obj
        err_tail = " | ".join(list(self.stderr_tail)[-5:])
        suffix = f" (stderr: {err_tail})" if err_tail else ""
        raise RuntimeError(f"JSON-RPC timed out or the connection closed early: {method}{suffix}")

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._cleanup()


def rpc_batch(codex_bin, calls, timeout_sec=8.0):
    with AppServerClient(codex_bin, timeout_sec=timeout_sec) as client:
        return [client.call(method, params) for method, params in calls]


# Page through turns until reaching the baseline, covering the locked turn, or exhausting the available pages.
def fetch_turns_since(client, thread_id, baseline_turn_id=None, locked_turn_id=None, max_pages=DEFAULT_MAX_TURN_PAGES):
    collected = []
    seen_ids = set()
    cursor = None
    found_baseline = baseline_turn_id is None
    found_locked = locked_turn_id is None

    for _ in range(max_pages):
        params = {"threadId": thread_id}
        if cursor:
            params["cursor"] = cursor
        res = client.call("thread/turns/list", params)
        if "error" in res:
            raise RuntimeError(f"thread/turns/list failed: {res['error']}")
        result = res.get("result", {})
        data = result.get("data", [])
        if not data:
            break
        for t in data:
            tid_cur = t.get("id")
            if baseline_turn_id and tid_cur == baseline_turn_id:
                found_baseline = True
                break
            if tid_cur in seen_ids:
                continue
            seen_ids.add(tid_cur)
            collected.append(t)
            if locked_turn_id and tid_cur == locked_turn_id:
                found_locked = True
        if baseline_turn_id is not None and found_baseline and found_locked:
            break
        if baseline_turn_id is None and locked_turn_id is not None and found_locked:
            break
        cursor = result.get("nextCursor")
        if not cursor:
            return collected, found_baseline
    if baseline_turn_id is None and cursor:
        raise RuntimeError(f"thread/turns/list exceeded the page limit ({max_pages}) without a baseline")
    return collected, found_baseline


# Read persisted turn items with a page limit and preserve outer timestamps.
def fetch_turn_items(client, thread_id, turn_id, max_pages=DEFAULT_MAX_ITEM_PAGES):
    items = []
    cursor = None
    for _ in range(max_pages):
        params = {"threadId": thread_id, "turnId": turn_id}
        if cursor:
            params["cursor"] = cursor
        res = client.call("thread/items/list", params)
        if "error" in res:
            raise RuntimeError(f"thread/items/list failed: {res['error']}")
        result = res.get("result", {})
        for entry in result.get("data", []):
            if isinstance(entry, dict) and isinstance(entry.get("item"), dict):
                item = dict(entry["item"])
                for meta_key in ("startedAtMs", "completedAtMs", "id"):
                    if item.get(meta_key) is None and entry.get(meta_key) is not None:
                        item[meta_key] = entry[meta_key]
                items.append(item)
            else:
                items.append(entry)
        cursor = result.get("nextCursor")
        if not cursor:
            return items
    raise RuntimeError(f"thread/items/list exceeded the page limit ({max_pages})")


def first_line(text):
    if not text:
        return ""
    lines = text.splitlines()
    return lines[0].strip() if lines else ""


def extract_error_info(err_obj):
    if not err_obj:
        return None, None
    blob = json.dumps(err_obj, ensure_ascii=False) if not isinstance(err_obj, str) else err_obj
    for code, hint in ERROR_HINTS.items():
        if code in blob:
            return code, hint
    return "unknownError", blob[:400]


# Build the request header followed by the optional explicit Skill invocation.
def build_dispatch_message(task, seq, kind, body, worker_skill):
    header = f"[COOP:REQ | task={task} | seq={seq} | kind={kind}]"
    skill_line = f"${worker_skill.lstrip('$')}" if worker_skill else None
    lines = body.splitlines()
    idx = 0

    if lines and REQ_RE.match(lines[0].strip()):
        if lines[0].strip() != header:
            raise ValueError(f"The first-line protocol header does not match the arguments: {lines[0].strip()} != {header}")
        idx = 1
    rest = lines[idx:]
    while rest and not rest[0].strip():
        rest.pop(0)
    if skill_line and rest and rest[0].strip() == skill_line:
        rest.pop(0)
        while rest and not rest[0].strip():
            rest.pop(0)

    prefix = [header]
    if skill_line:
        prefix.append(skill_line)
    body_clean = "\n".join(rest)
    return "\n".join(prefix) + ("\n\n" + body_clean if body_clean else "\n"), header


# Extract protocol tags, command summaries, declined approvals and user steering messages from a turn.
def parse_turn_items(items, expected_task=None, expected_seq=None, expected_kind=None):
    user_messages = []
    req = None
    events = []
    commentaries = []
    final_answers = []
    commands = []
    declined_commands = []

    for idx, it in enumerate(items):
        itype = it.get("type")
        if itype == "userMessage":
            parts = [c.get("text", "") for c in it.get("content", []) if c.get("type") == "text"]
            full_text = "\n".join(parts)
            user_messages.append({
                "id": it.get("id"),
                "startedAtMs": it.get("startedAtMs"),
                "text": full_text,
            })
            if len(user_messages) == 1:
                m = REQ_RE.match(first_line(full_text))
                if m:
                    req = {"task": m.group(1), "seq": int(m.group(2)), "kind": m.group(3)}
        elif itype == "agentMessage":
            phase = it.get("phase")
            txt = it.get("text", "")
            fl = first_line(txt)
            if phase == "commentary":
                commentaries.append({
                    "id": it.get("id"),
                    "item_index": idx,
                    "completedAtMs": it.get("completedAtMs"),
                    "text": txt,
                })
                m = EVT_RE.match(fl)
                if m:
                    ev_task, ev_seq, ev_name = m.group(1), int(m.group(2)), m.group(3)
                    if (expected_task is None or ev_task == expected_task) and (expected_seq is None or ev_seq == expected_seq):
                        events.append({
                            "id": it.get("id"),
                            "item_index": idx,
                            "task": ev_task,
                            "seq": ev_seq,
                            "event": ev_name,
                            "completedAtMs": it.get("completedAtMs"),
                            "text": txt,
                        })
            elif phase == "final_answer":
                m = RES_RE.match(fl)
                tag = {"task": m.group(1), "seq": int(m.group(2)), "state": m.group(3)} if m else None
                final_answers.append({"id": it.get("id"), "text": txt, "tag": tag})
        elif itype == "commandExecution":
            out = it.get("aggregatedOutput")
            if isinstance(out, str) and len(out) > 1500:
                out = out[:1500] + "\n...[truncated]"
            cmd_info = {
                "command": it.get("command"),
                "status": it.get("status"),
                "exitCode": it.get("exitCode"),
                "durationMs": it.get("durationMs"),
                "output": out,
            }
            commands.append(cmd_info)
            if it.get("status") == "declined":
                declined_commands.append(cmd_info)

    req_match = False
    if req:
        req_match = (
            (expected_task is None or req["task"] == expected_task)
            and (expected_seq is None or req["seq"] == expected_seq)
            and (expected_kind is None or req["kind"] == expected_kind)
        )

    final_answer = final_answers[-1]["text"] if final_answers else ""
    res_tag = final_answers[-1]["tag"] if final_answers else None
    protocol_issue = None
    protocol_valid = False

    if not final_answers:
        protocol_issue = "missing_final_answer"
    elif res_tag is None:
        protocol_issue = "missing_or_invalid_res_tag_on_last_final_answer"
    elif len(final_answers) > 1:
        distinct_tags = {
            (fa["tag"]["task"], fa["tag"]["seq"], fa["tag"]["state"])
            for fa in final_answers
            if fa["tag"] is not None
        }
        if any(fa["tag"] is None for fa in final_answers):
            protocol_issue = "untagged_final_answer_among_multiple"
        elif len(distinct_tags) > 1:
            protocol_issue = "conflicting_res_tags_across_final_answers"
        else:
            protocol_issue = "multiple_final_answers"
    elif expected_task is not None and res_tag["task"] != expected_task:
        protocol_issue = "res_task_mismatch"
    elif expected_seq is not None and res_tag["seq"] != expected_seq:
        protocol_issue = "res_seq_mismatch"
    else:
        protocol_valid = True

    steered_messages = user_messages[1:] if len(user_messages) > 1 else []
    return {
        "req": req,
        "req_match": req_match,
        "res": res_tag,
        "protocol_valid": protocol_valid,
        "protocol_issue": protocol_issue,
        "final_answer_count": len(final_answers),
        "events": events,
        "commentaries": commentaries,
        "final_answer": final_answer,
        "commands": commands,
        "declined_commands": declined_commands,
        "user_message_count": len(user_messages),
        "user_steered": len(steered_messages) > 0,
        "steered_messages": steered_messages,
    }


def same_active_owner(cur_sess, tid, task, seq, kind, locked_turn_id=None, dispatch_id=None):
    if cur_sess.get("thread_id") != tid:
        return False
    cur_act = cur_sess.get("active")
    if not cur_act:
        return False
    if cur_act.get("task") != task or cur_act.get("seq") != seq or cur_act.get("kind") != kind:
        return False
    if dispatch_id is not None and cur_act.get("dispatch_id") != dispatch_id:
        return False
    cur_tid = cur_act.get("turn_id")
    if locked_turn_id is not None and cur_tid not in (None, locked_turn_id):
        return False
    return True


def build_turn_progress_signature(matched_items, turn_status, completed_at):
    last_item = matched_items[-1] if matched_items else {}
    return (
        len(matched_items),
        last_item.get("id"),
        last_item.get("type"),
        last_item.get("status"),
        last_item.get("completedAtMs"),
        turn_status,
        completed_at,
    )


def release_active_in_session(session):
    prev = session.get("active")
    if prev:
        prev["locked"] = False
        prev["unlocked_at"] = now_iso()
        key = f"{prev.get('task')}#{prev.get('seq')}"
        done_list = session.get("completed_dispatches") or []
        if prev.get("outcome") not in ("SEND_FAILED",) and key not in done_list:
            done_list.append(key)
            session["completed_dispatches"] = done_list[-90:]
        session["last_completed"] = prev
        session["active"] = None
    return prev


def cmd_verify(args):
    codex_bin, codex_resolved = discover_codex()
    session = load_session(args.session)
    tid = session.get("thread_id")
    ws = session.get("workspace")
    cwd_now = os.getcwd()
    if not tid or not ws:
        return {"ok": False, "error": "The session binding is missing the thread_id or workspace field"}

    (tread_res, turns_res) = rpc_batch(codex_bin, [
        ("thread/read", {"threadId": tid, "includeTurns": False}),
        ("thread/turns/list", {"threadId": tid}),
    ])
    if "error" in tread_res:
        return {"ok": False, "error": f"thread/read failed: {tread_res['error']}"}

    th = tread_res.get("result", {}).get("thread", {})
    active = session.get("active")
    in_flight = bool(active and active.get("locked"))
    next_num = resolve_next_task_num(session)
    dispatch_bin_ok = not is_windows_cmd_wrapper(codex_bin)

    checks = {
        "thread_id_match": th.get("id") == tid,
        "workspace_matches_cwd": normalize_dir(ws) == normalize_dir(cwd_now),
        "thread_cwd_matches_cwd": bool(th.get("cwd")) and normalize_dir(th.get("cwd")) == normalize_dir(cwd_now),
        "not_ephemeral": th.get("ephemeral") is False,
        "turns_list_ok": "error" not in turns_res,
        "dispatch_bin_ok": dispatch_bin_ok,
        "no_active_lock": not in_flight,
    }
    res = {
        "ok": all(checks.values()),
        "codex_bin": codex_bin,
        "codex_resolved": codex_resolved,
        "thread_id": tid,
        "thread_id_tail": tid[-6:],
        "thread_name": th.get("name"),
        "thread_preview": (th.get("preview") or "")[:80],
        "thread_cwd": th.get("cwd"),
        "workspace": ws,
        "current_cwd": cwd_now,
        "next_suggested_task": f"T{next_num:02d}",
        "recent_dispatches": (session.get("completed_dispatches") or [])[-10:],
        "checks": checks,
        "active": active,
    }
    if "error" in turns_res:
        res["turns_list_error"] = turns_res["error"]
    if not dispatch_bin_ok:
        res["dispatch_bin_error"] = "Windows dispatch requires native codex.exe. Batch wrappers (.cmd/.bat) cannot safely pass multiline protocol messages."
    return res


def cmd_status(args):
    session = load_session(args.session)
    next_num = resolve_next_task_num(session)
    return {
        "ok": True,
        "thread_id": session.get("thread_id"),
        "workspace": session.get("workspace"),
        "next_suggested_task": f"T{next_num:02d}",
        "recent_dispatches": (session.get("completed_dispatches") or [])[-10:],
        "active": session.get("active"),
        "last_completed": session.get("last_completed"),
    }


def cmd_unlock(args):
    with session_file_lock(args.session):
        session = load_session(args.session)
        cur_act = session.get("active")
        if cur_act:
            if args.dispatch_id:
                if cur_act.get("dispatch_id") != args.dispatch_id:
                    return {
                        "ok": False,
                        "error": f"dispatch_id mismatch (expected {args.dispatch_id}, active {cur_act.get('dispatch_id')}). Refusing to release another task's lock.",
                        "active": cur_act,
                    }
            elif cur_act.get("dispatch_id") and not args.force:
                return {
                    "ok": False,
                    "error": f"Active lock belongs to dispatch_id {cur_act.get('dispatch_id')}. Supply --dispatch-id to verify ownership or use --force only after manually confirming it is safe to unlock.",
                    "active": cur_act,
                }
        prev = release_active_in_session(session)
        if prev is not None:
            save_session(args.session, session)
        return {"ok": True, "unlocked": prev is not None, "previous_active": prev}


# Poll the active turn with 2s to 10s backoff, cumulative idle tracking and ownership checks.
def poll_active(
    session_path,
    interval=DEFAULT_INTERVAL,
    fast_interval=DEFAULT_FAST_INTERVAL,
    fast_window=DEFAULT_FAST_WINDOW,
    max_wait=DEFAULT_MAX_WAIT,
    stall_wait=DEFAULT_STALL_WAIT,
    start_wait=DEFAULT_START_WAIT,
    approval_wait=DEFAULT_APPROVAL_WAIT,
    progress_interval=DEFAULT_PROGRESS_INTERVAL,
    expected_dispatch_id=None,
    reset_idle=False,
    auto_unlock_sync=False,
):
    try:
        codex_bin, _ = discover_codex()
        session = load_session(session_path)
    except Exception as e:
        return {"ok": False, "outcome": "QUERY_ERROR", "error": str(e)}

    tid = session.get("thread_id")
    active = session.get("active")
    if not tid or not active:
        return {"ok": False, "outcome": "QUERY_ERROR", "error": "Missing thread_id or active dispatch record"}

    dispatch_id = active.get("dispatch_id")
    if expected_dispatch_id is not None and dispatch_id != expected_dispatch_id:
        return {
            "ok": False,
            "outcome": "STALE_POLL",
            "error": f"The active dispatch_id changed (expected {expected_dispatch_id}, active {dispatch_id}). Stopping the old poller.",
            "expected_dispatch_id": expected_dispatch_id,
            "dispatch_id": dispatch_id,
        }

    target_task = active.get("task")
    target_seq = int(active.get("seq"))
    target_kind = active.get("kind")
    baseline_turn_id = active.get("baseline_turn_id")
    locked_turn_id = active.get("turn_id")
    saved_sig = active.get("last_progress_sig")
    last_signature = tuple(saved_sig) if isinstance(saved_sig, list) else None
    last_notified_approval_key = active.get("last_notified_approval_key")
    base_idle_sec = 0.0 if reset_idle else float(active.get("accumulated_idle_sec") or 0.0)

    start = time.monotonic()
    last_progress_at = start
    last_progress_report_at = start
    progressed_in_window = False
    has_progress_since_report = False
    approval_seen_at = None
    approval_key = None
    latest_summary = None

    def persist_poll_checkpoint(new_sig=None, new_approval_key=None, acc_idle=None):
        with session_file_lock(session_path):
            cur_sess = load_session(session_path)
            if not same_active_owner(cur_sess, tid, target_task, target_seq, target_kind, locked_turn_id, dispatch_id):
                return False
            if new_sig is not None:
                cur_sess["active"]["last_progress_sig"] = list(new_sig)
            if new_approval_key is not None:
                cur_sess["active"]["last_notified_approval_key"] = new_approval_key
            if acc_idle is not None:
                cur_sess["active"]["accumulated_idle_sec"] = round(float(acc_idle), 1)
            save_session(session_path, cur_sess)
            return True

    while True:
        matched_turn = None
        matched_items = []
        duplicate_matches = []
        duplicate_check_errors = []
        extra_turns = []

        try:
            with AppServerClient(codex_bin) as client:
                tread_res = client.call("thread/read", {"threadId": tid, "includeTurns": False})
                if "error" in tread_res:
                    return {
                        "ok": False,
                        "outcome": "QUERY_ERROR",
                        "error": str(tread_res["error"]),
                        "dispatch_id": dispatch_id,
                        "turn_id": locked_turn_id,
                    }
                new_turns, found_baseline = fetch_turns_since(
                    client,
                    tid,
                    baseline_turn_id=baseline_turn_id,
                    locked_turn_id=locked_turn_id,
                )

                if locked_turn_id:
                    for t in new_turns:
                        if t.get("id") == locked_turn_id:
                            matched_turn = t
                            matched_items = fetch_turn_items(client, tid, locked_turn_id)
                            break
                    if matched_turn is None:
                        return {
                            "ok": False,
                            "outcome": "QUERY_ERROR",
                            "reason": "locked_turn_not_found",
                            "error": f"Locked turn {locked_turn_id} was not found in the pages examined. Stopping to avoid a false match.",
                            "task": target_task,
                            "seq": target_seq,
                            "dispatch_id": dispatch_id,
                            "turn_id": locked_turn_id,
                            "last_summary": latest_summary,
                        }
                else:
                    if baseline_turn_id and not found_baseline:
                        return {
                            "ok": False,
                            "outcome": "QUERY_ERROR",
                            "reason": "baseline_not_found",
                            "error": "The original baseline turn (baseline_turn_id) was not found in the pages examined. Initial matching paused to avoid selecting an old task.",
                            "task": target_task,
                            "seq": target_seq,
                            "dispatch_id": dispatch_id,
                            "baseline_turn_id": baseline_turn_id,
                        }
                    for t in reversed(new_turns):
                        cur_id = t.get("id")
                        items = fetch_turn_items(client, tid, cur_id)
                        parsed_probe = parse_turn_items(items, target_task, target_seq, target_kind)
                        if parsed_probe["req_match"]:
                            if matched_turn is None:
                                locked_turn_id = cur_id
                                matched_turn = t
                                matched_items = items
                            else:
                                duplicate_matches.append(cur_id)
                    if matched_turn is not None:
                        with session_file_lock(session_path):
                            cur_sess = load_session(session_path)
                            if same_active_owner(cur_sess, tid, target_task, target_seq, target_kind, locked_turn_id, dispatch_id):
                                cur_sess["active"]["turn_id"] = locked_turn_id
                                cur_sess["active"]["outcome"] = "RUNNING"
                                save_session(session_path, cur_sess)
                            else:
                                return {
                                    "ok": False,
                                    "outcome": "STALE_POLL",
                                    "error": "The active dispatch changed. The old poller stopped writing to the session.",
                                    "task": target_task,
                                    "seq": target_seq,
                                    "dispatch_id": dispatch_id,
                                    "turn_id": locked_turn_id,
                                }

                if matched_turn and matched_turn.get("status") in ("completed", "interrupted", "failed") and matched_turn.get("completedAt") is not None:
                    for ot in new_turns:
                        oid = ot.get("id")
                        if oid == locked_turn_id or oid in duplicate_matches:
                            continue
                        try:
                            oitems = fetch_turn_items(client, tid, oid)
                            if parse_turn_items(oitems, target_task, target_seq, target_kind)["req_match"]:
                                duplicate_matches.append(oid)
                        except Exception as e:
                            duplicate_check_errors.append(f"{oid}: {e}")
        except Exception as e:
            return {
                "ok": False,
                "outcome": "QUERY_ERROR",
                "error": str(e),
                "dispatch_id": dispatch_id,
                "turn_id": locked_turn_id,
                "last_summary": latest_summary,
            }

        now_mono = time.monotonic()
        elapsed = now_mono - start

        for t in new_turns:
            if locked_turn_id and t.get("id") == locked_turn_id:
                continue
            previews = []
            for sit in t.get("items", []):
                if sit.get("type") == "userMessage":
                    utxt = "".join(c.get("text", "") for c in sit.get("content", []) if c.get("type") == "text")
                    previews.append({"type": "userMessage", "text": utxt[:200]})
                elif sit.get("type") == "agentMessage":
                    previews.append({"type": "agentMessage", "phase": sit.get("phase"), "text": (sit.get("text") or "")[:200]})
            extra_turns.append({
                "id": t.get("id"),
                "status": t.get("status"),
                "startedAt": t.get("startedAt"),
                "completedAt": t.get("completedAt"),
                "summary_items": previews,
            })

        if matched_turn:
            parsed = parse_turn_items(matched_items, target_task, target_seq, target_kind)
            st = matched_turn.get("status")
            comp_at = matched_turn.get("completedAt")
            dur_ms = matched_turn.get("durationMs")
            err_code, err_hint = extract_error_info(matched_turn.get("error"))

            cur_sig = build_turn_progress_signature(matched_items, st, comp_at)
            if cur_sig != last_signature:
                last_signature = cur_sig
                base_idle_sec = 0.0
                last_progress_at = now_mono
                progressed_in_window = True
                has_progress_since_report = True

            idle_sec = base_idle_sec + (now_mono - last_progress_at)
            last_comm = parsed["commentaries"][-1]["text"] if parsed["commentaries"] else None
            latest_summary = {
                "task": target_task,
                "seq": target_seq,
                "kind": target_kind,
                "dispatch_id": dispatch_id,
                "turn_id": locked_turn_id,
                "turn_status": st,
                "completedAt": comp_at,
                "durationMs": dur_ms,
                "item_count": len(matched_items),
                "last_commentary": last_comm,
                "commands_count": len(parsed["commands"]),
                "declined_count": len(parsed["declined_commands"]),
                "user_steered": parsed["user_steered"],
                "extra_turns_detected": len(extra_turns) > 0,
            }

            if st in ("completed", "interrupted", "failed") and comp_at is not None:
                outcome_map = {"completed": "COMPLETED", "interrupted": "INTERRUPTED", "failed": "FAILED"}
                outcome = outcome_map[st]
                duplicate_check_incomplete = len(duplicate_check_errors) > 0
                proto_ok = (
                    parsed["req_match"]
                    and parsed["protocol_valid"]
                    and not duplicate_matches
                    and not duplicate_check_incomplete
                    if outcome == "COMPLETED"
                    else False
                )
                res_state = parsed["res"]["state"] if parsed["res"] else None
                should_auto_unlock = (
                    auto_unlock_sync
                    and target_kind == "SYNC"
                    and outcome == "COMPLETED"
                    and proto_ok
                    and res_state == "DONE"
                )
                stale_poll = False
                auto_unlocked = False

                with session_file_lock(session_path):
                    cur_sess = load_session(session_path)
                    if same_active_owner(cur_sess, tid, target_task, target_seq, target_kind, locked_turn_id, dispatch_id):
                        cur_sess["active"]["outcome"] = outcome
                        cur_sess["active"]["turn_status"] = st
                        cur_sess["active"]["completed_at"] = comp_at
                        cur_sess["active"]["last_progress_sig"] = list(cur_sig)
                        cur_sess["active"]["accumulated_idle_sec"] = 0.0
                        if should_auto_unlock:
                            release_active_in_session(cur_sess)
                            auto_unlocked = True
                        save_session(session_path, cur_sess)
                    else:
                        stale_poll = True

                if stale_poll:
                    return {
                        "ok": False,
                        "outcome": "STALE_POLL",
                        "error": "The active dispatch changed. The old poller stopped writing to the session.",
                        "task": target_task,
                        "seq": target_seq,
                        "dispatch_id": dispatch_id,
                        "turn_id": locked_turn_id,
                    }

                base = {
                    "ok": True,
                    "outcome": outcome,
                    "task": target_task,
                    "seq": target_seq,
                    "kind": target_kind,
                    "dispatch_id": dispatch_id,
                    "turn_id": locked_turn_id,
                    "turn_status": st,
                    "completedAt": comp_at,
                    "durationMs": dur_ms,
                    "auto_unlocked": auto_unlocked,
                    "commands": parsed["commands"],
                    "declined_commands": parsed["declined_commands"],
                    "user_steered": parsed["user_steered"],
                    "steered_messages": parsed["steered_messages"],
                    "extra_turns_detected": len(extra_turns) > 0,
                    "extra_turns": extra_turns,
                    "duplicate_matches": duplicate_matches,
                    "duplicate_check_incomplete": duplicate_check_incomplete,
                    "duplicate_check_errors": duplicate_check_errors,
                }
                if outcome == "COMPLETED":
                    if not parsed["req_match"]:
                        issue = "req_tag_mismatch_on_locked_turn"
                    elif duplicate_matches:
                        issue = "duplicate_matching_turns"
                    elif duplicate_check_incomplete:
                        issue = "duplicate_check_incomplete"
                    else:
                        issue = parsed["protocol_issue"]
                    base.update({
                        "protocol_valid": proto_ok,
                        "protocol_issue": issue,
                        "final_answer_count": parsed["final_answer_count"],
                        "res": parsed["res"],
                        "events": parsed["events"],
                        "final_answer": parsed["final_answer"],
                    })
                elif outcome == "INTERRUPTED":
                    base["last_commentary"] = last_comm
                elif outcome == "FAILED":
                    base.update({
                        "error_code": err_code,
                        "error_hint": err_hint,
                        "raw_error": matched_turn.get("error"),
                        "last_commentary": last_comm,
                    })
                return base

            wait_evts = [e for e in parsed["events"] if e["event"] == "WAIT_APPROVAL"]
            if wait_evts:
                latest_evt = wait_evts[-1]
                latest_evt_key = latest_evt.get("id") or f"idx:{latest_evt['item_index']}"
                if latest_evt_key != last_notified_approval_key:
                    has_subsequent_progress = any(
                        it.get("type") in ("commandExecution", "userMessage")
                        or (it.get("type") == "agentMessage" and it.get("phase") == "final_answer")
                        for it in matched_items[latest_evt["item_index"] + 1:]
                    )
                    if has_subsequent_progress:
                        last_notified_approval_key = latest_evt_key
                        approval_seen_at = None
                        approval_key = None
                    else:
                        if approval_key != latest_evt_key or approval_seen_at is None:
                            approval_key = latest_evt_key
                            approval_seen_at = now_mono
                        elif (now_mono - approval_seen_at) >= approval_wait:
                            if not persist_poll_checkpoint(new_sig=cur_sig, new_approval_key=latest_evt_key, acc_idle=idle_sec):
                                return {
                                    "ok": False,
                                    "outcome": "STALE_POLL",
                                    "error": "The active dispatch changed. The old poller stopped writing to the session.",
                                    "task": target_task,
                                    "seq": target_seq,
                                    "dispatch_id": dispatch_id,
                                    "turn_id": locked_turn_id,
                                }
                            return {
                                "ok": True,
                                "outcome": "MAYBE_WAIT_APPROVAL",
                                "task": target_task,
                                "seq": target_seq,
                                "dispatch_id": dispatch_id,
                                "turn_id": locked_turn_id,
                                "elapsed_sec": round(elapsed, 1),
                                "idle_sec": round(idle_sec, 1),
                                "last_approval_event": latest_evt,
                                "last_summary": latest_summary,
                                "extra_turns_detected": len(extra_turns) > 0,
                                "extra_turns": extra_turns,
                            }

            if idle_sec >= stall_wait or (max_wait > 0 and elapsed >= max_wait):
                reason = "stall_timeout" if idle_sec >= stall_wait else "max_wait_reached"
                if not persist_poll_checkpoint(new_sig=cur_sig, acc_idle=idle_sec):
                    return {
                        "ok": False,
                        "outcome": "STALE_POLL",
                        "error": "The active dispatch changed. The old poller stopped writing to the session.",
                        "task": target_task,
                        "seq": target_seq,
                        "dispatch_id": dispatch_id,
                        "turn_id": locked_turn_id,
                    }
                return {
                    "ok": True,
                    "outcome": "WAIT_TIMEOUT",
                    "reason": reason,
                    "elapsed_sec": round(elapsed, 1),
                    "idle_sec": round(idle_sec, 1),
                    "progressed_in_window": progressed_in_window,
                    "recent_progress": idle_sec < stall_wait and progressed_in_window,
                    "task": target_task,
                    "seq": target_seq,
                    "dispatch_id": dispatch_id,
                    "turn_id": locked_turn_id,
                    "last_summary": latest_summary,
                    "extra_turns_detected": len(extra_turns) > 0,
                    "extra_turns": extra_turns,
                }

            if (
                progress_interval > 0
                and has_progress_since_report
                and (now_mono - last_progress_report_at) >= progress_interval
            ):
                if not persist_poll_checkpoint(new_sig=cur_sig, acc_idle=idle_sec):
                    return {
                        "ok": False,
                        "outcome": "STALE_POLL",
                        "error": "The active dispatch changed. The old poller stopped writing to the session.",
                        "task": target_task,
                        "seq": target_seq,
                        "dispatch_id": dispatch_id,
                        "turn_id": locked_turn_id,
                    }
                return {
                    "ok": True,
                    "outcome": "PROGRESS",
                    "elapsed_sec": round(elapsed, 1),
                    "idle_sec": round(idle_sec, 1),
                    "progressed_in_window": progressed_in_window,
                    "task": target_task,
                    "seq": target_seq,
                    "dispatch_id": dispatch_id,
                    "turn_id": locked_turn_id,
                    "last_summary": latest_summary,
                    "extra_turns_detected": len(extra_turns) > 0,
                    "extra_turns": extra_turns,
                }
        else:
            if elapsed >= start_wait or (max_wait > 0 and elapsed >= max_wait):
                reason = "start_timeout" if elapsed >= start_wait else "max_wait_reached"
                return {
                    "ok": True,
                    "outcome": "WAIT_TIMEOUT",
                    "reason": reason,
                    "elapsed_sec": round(elapsed, 1),
                    "idle_sec": round(elapsed, 1),
                    "progressed_in_window": False,
                    "recent_progress": False,
                    "task": target_task,
                    "seq": target_seq,
                    "dispatch_id": dispatch_id,
                    "turn_id": locked_turn_id,
                    "last_summary": latest_summary,
                    "extra_turns_detected": len(extra_turns) > 0,
                    "extra_turns": extra_turns,
                }

        time.sleep(fast_interval if (time.monotonic() - start) < fast_window else interval)


def cmd_poll(args):
    return poll_active(
        args.session,
        interval=args.interval,
        fast_interval=args.fast_interval,
        fast_window=args.fast_window,
        max_wait=args.max_wait,
        stall_wait=args.stall_wait,
        start_wait=args.start_wait,
        approval_wait=args.approval_wait,
        progress_interval=args.progress_interval,
        expected_dispatch_id=args.dispatch_id,
        reset_idle=args.reset_idle,
        auto_unlock_sync=False,
    )


# Validate, allocate a cyclic task number, persist the pending state and run codex queue under the session lock.
def cmd_send(args):
    is_auto_task = args.task.lower() == "auto"
    if not is_auto_task and not TASK_RE.match(args.task):
        return {"ok": False, "error": f"Invalid task ID: {args.task}. Use auto or letters, digits, underscores and hyphens."}
    if args.seq < 1:
        return {"ok": False, "error": f"Invalid seq: {args.seq}. Must be >= 1."}
    if is_auto_task and args.seq != 1:
        return {"ok": False, "error": "--task auto is only valid for a new task (seq=1). Supply the original task ID for follow-ups."}
    if args.auto_unlock and (not args.wait or args.kind != "SYNC"):
        return {"ok": False, "error": "--auto-unlock requires both --kind SYNC and --wait"}

    if args.message_file:
        body = pathlib.Path(args.message_file).read_text(encoding="utf-8-sig")
    elif args.message is not None:
        body = args.message
    else:
        return {"ok": False, "error": "Provide --message or --message-file"}

    codex_bin, codex_resolved = discover_codex()

    with session_file_lock(args.session):
        session = load_session(args.session)
        tid = session.get("thread_id")
        ws = session.get("workspace")
        cwd_now = os.getcwd()
        if not tid or not ws:
            return {"ok": False, "error": "The session binding is missing thread_id or workspace"}
        if normalize_dir(ws) != normalize_dir(cwd_now):
            return {"ok": False, "error": f"Current directory differs from the bound workspace: {cwd_now} != {ws}"}

        active = session.get("active")
        if active and active.get("locked"):
            return {
                "ok": False,
                "error": "A dispatch is still locked. Finish polling and reviewing it, then unlock before sending another request.",
                "active": active,
            }

        done_list = list(session.get("completed_dispatches") or [])
        if is_auto_task:
            next_num = resolve_next_task_num(session)
            task_id = f"T{next_num:02d}"
            done_list = [d for d in done_list if not str(d).startswith(task_id + "#")]
            session["completed_dispatches"] = done_list
        else:
            task_id = args.task

        dispatch_key = f"{task_id}#{args.seq}"
        if dispatch_key in done_list:
            return {"ok": False, "error": f"Refusing to reuse a task and sequence number: {dispatch_key}"}

        try:
            full_msg, header = build_dispatch_message(task_id, args.seq, args.kind, body, args.worker_skill)
        except ValueError as e:
            return {"ok": False, "error": str(e)}

        if is_windows_cmd_wrapper(codex_bin):
            return {
                "ok": False,
                "error": f"Windows dispatch requires native codex.exe. The batch wrapper {codex_bin} cannot safely pass multiline protocol messages through cmd /c. Install codex.exe or set COOP_CODEX_BIN to its absolute path.",
            }

        (tread_res, turns_res) = rpc_batch(codex_bin, [
            ("thread/read", {"threadId": tid, "includeTurns": False}),
            ("thread/turns/list", {"threadId": tid}),
        ])
        if "error" in tread_res:
            return {"ok": False, "error": f"Failed to verify the bound thread: {tread_res['error']}"}
        th = tread_res.get("result", {}).get("thread", {})
        if th.get("id") != tid or not th.get("cwd") or normalize_dir(th.get("cwd")) != normalize_dir(cwd_now):
            return {"ok": False, "error": "The app-server thread ID or working directory does not match the current binding and workspace"}
        if th.get("ephemeral") is not False:
            return {"ok": False, "error": "The target Codex thread is ephemeral. Use a persistent thread so its results can be read reliably."}
        if "error" in turns_res:
            return {"ok": False, "error": f"Could not obtain the baseline turn: {turns_res['error']}"}
        turns = turns_res.get("result", {}).get("data", [])
        baseline_turn_id = turns[0].get("id") if turns else None

        dispatch_id = uuid.uuid4().hex[:16]
        active_record = {
            "locked": True,
            "dispatch_id": dispatch_id,
            "task": task_id,
            "seq": args.seq,
            "kind": args.kind,
            "baseline_turn_id": baseline_turn_id,
            "queue_msg_id": None,
            "turn_id": None,
            "sent_at": now_iso(),
            "outcome": "SENDING",
        }
        session["active"] = active_record
        if args.seq == 1:
            mc = CYCLIC_TASK_RE.match(task_id)
            if mc:
                session["next_task_num"] = (int(mc.group(1)) + 1) % 100
        save_session(args.session, session)

        try:
            proc = subprocess.run(
                build_codex_cmd(codex_bin, ["queue", "--thread", tid, "--message", full_msg]),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=args.queue_timeout,
            )
        except subprocess.TimeoutExpired:
            active_record["outcome"] = "SEND_FAILED"
            active_record["uncertain"] = True
            active_record["send_error"] = f"codex queue timed out (>{args.queue_timeout}s). Delivery is uncertain."
            session["active"] = active_record
            save_session(args.session, session)
            return {
                "ok": False,
                "outcome": "SEND_FAILED",
                "uncertain": True,
                "dispatch_id": dispatch_id,
                "error": active_record["send_error"],
                "active": active_record,
            }
        except Exception as e:
            active_record["outcome"] = "SEND_FAILED"
            active_record["send_error"] = str(e)
            session["active"] = active_record
            save_session(args.session, session)
            return {
                "ok": False,
                "outcome": "SEND_FAILED",
                "dispatch_id": dispatch_id,
                "error": f"Could not invoke codex queue: {e}",
                "active": active_record,
            }

        if proc.returncode != 0:
            active_record["outcome"] = "SEND_FAILED"
            active_record["send_error"] = proc.stderr.strip() or proc.stdout.strip()
            session["active"] = active_record
            save_session(args.session, session)
            return {
                "ok": False,
                "outcome": "SEND_FAILED",
                "dispatch_id": dispatch_id,
                "error": f"codex queue failed (exit={proc.returncode}): {active_record['send_error']}",
                "active": active_record,
            }

        q_out = proc.stdout.strip()
        m = re.search(r"Queued message ([0-9a-f-]+)", q_out)
        active_record["queue_msg_id"] = m.group(1) if m else None
        active_record["outcome"] = "QUEUED"
        session["active"] = active_record
        save_session(args.session, session)

    send_res = {
        "ok": True,
        "codex_bin": codex_bin,
        "codex_resolved": codex_resolved,
        "thread_id": tid,
        "dispatch_id": dispatch_id,
        "task": task_id,
        "seq": args.seq,
        "kind": args.kind,
        "header": header,
        "worker_skill": args.worker_skill or None,
        "queue_output": q_out,
        "active": active_record,
    }
    if not args.wait:
        return send_res

    poll_res = poll_active(
        args.session,
        interval=args.interval,
        fast_interval=args.fast_interval,
        fast_window=args.fast_window,
        max_wait=args.max_wait,
        stall_wait=args.stall_wait,
        start_wait=args.start_wait,
        approval_wait=args.approval_wait,
        progress_interval=args.progress_interval,
        expected_dispatch_id=dispatch_id,
        reset_idle=True,
        auto_unlock_sync=args.auto_unlock,
    )
    poll_res["header"] = header
    poll_res["queue_output"] = q_out
    return poll_res


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Lightweight cross-platform bridge between Antigravity (Gemini) and Codex")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_verify = sub.add_parser("verify")
    p_verify.add_argument("--session", default=".coop/session.json")

    p_status = sub.add_parser("status")
    p_status.add_argument("--session", default=".coop/session.json")

    p_unlock = sub.add_parser("unlock")
    p_unlock.add_argument("--session", default=".coop/session.json")
    p_unlock.add_argument("--dispatch-id")
    p_unlock.add_argument("--force", action="store_true")

    p_send = sub.add_parser("send")
    p_send.add_argument("--session", default=".coop/session.json")
    p_send.add_argument("--task", default="auto")
    p_send.add_argument("--seq", type=int, default=1)
    p_send.add_argument("--kind", choices=["TASK", "REPLY", "REWORK", "SYNC"], required=True)
    p_send.add_argument("--message")
    p_send.add_argument("--message-file")
    p_send.add_argument("--worker-skill", default="coop-comm-worker")
    p_send.add_argument("--wait", action="store_true")
    p_send.add_argument("--auto-unlock", action="store_true")
    p_send.add_argument("--interval", type=float, default=DEFAULT_INTERVAL)
    p_send.add_argument("--fast-interval", type=float, default=DEFAULT_FAST_INTERVAL)
    p_send.add_argument("--fast-window", type=float, default=DEFAULT_FAST_WINDOW)
    p_send.add_argument("--max-wait", type=float, default=DEFAULT_MAX_WAIT)
    p_send.add_argument("--stall-wait", type=float, default=DEFAULT_STALL_WAIT)
    p_send.add_argument("--start-wait", type=float, default=DEFAULT_START_WAIT)
    p_send.add_argument("--approval-wait", type=float, default=DEFAULT_APPROVAL_WAIT)
    p_send.add_argument("--progress-interval", type=float, default=DEFAULT_PROGRESS_INTERVAL)
    p_send.add_argument("--queue-timeout", type=float, default=DEFAULT_QUEUE_TIMEOUT)

    p_poll = sub.add_parser("poll")
    p_poll.add_argument("--session", default=".coop/session.json")
    p_poll.add_argument("--dispatch-id")
    p_poll.add_argument("--reset-idle", action="store_true")
    p_poll.add_argument("--interval", type=float, default=DEFAULT_INTERVAL)
    p_poll.add_argument("--fast-interval", type=float, default=DEFAULT_FAST_INTERVAL)
    p_poll.add_argument("--fast-window", type=float, default=DEFAULT_FAST_WINDOW)
    p_poll.add_argument("--max-wait", type=float, default=DEFAULT_MAX_WAIT)
    p_poll.add_argument("--stall-wait", type=float, default=DEFAULT_STALL_WAIT)
    p_poll.add_argument("--start-wait", type=float, default=DEFAULT_START_WAIT)
    p_poll.add_argument("--approval-wait", type=float, default=DEFAULT_APPROVAL_WAIT)
    p_poll.add_argument("--progress-interval", type=float, default=DEFAULT_PROGRESS_INTERVAL)

    args = parser.parse_args()
    handlers = {
        "verify": cmd_verify,
        "status": cmd_status,
        "unlock": cmd_unlock,
        "send": cmd_send,
        "poll": cmd_poll,
    }
    try:
        res = handlers[args.cmd](args)
    except Exception as e:
        res = {"ok": False, "error": str(e)}
    print(json.dumps(res, ensure_ascii=False, indent=2))
    sys.exit(0 if res.get("ok") else 1)


if __name__ == "__main__":
    main()
