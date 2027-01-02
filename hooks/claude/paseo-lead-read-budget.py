#!/usr/bin/env python3
"""PreToolUse hook: hard-enforce the Paseo chain rules on agents spawned by the Paseo daemon.

Runs only when PASEO_AGENT_ID is set. Terminal sessions are untouched.

Every Paseo agent (root or child):
  - Agent/Task subagents refused (Paseo agents are the only delegation)
  - create_heartbeat, CronCreate, ScheduleWakeup refused (NO WATCHDOG)

Child agent (has `paseo.parent-agent-id`):
  - AskUserQuestion, ExitPlanMode, EnterPlanMode refused (QUESTIONS UP: send a question packet to Lead)

Root agent = Lead (no `paseo.parent-agent-id` label on its record in ~/.paseo/paseo.db):
  - SCOUT FIRST: on a user turn that asks to analyze/why/check/audit (and names no file),
    every read is refused until a Scout (create_agent in plan mode) has been launched for that message
  - LEAD READ BUDGET per user turn: 8 reads, 10 files, Read with limit <= 80, no re-read; an image is one read;
    a whole Read of a file of at most 80 lines is one read (an edit inside a script reads its file that way)
  - free: skill docs, ~/.paseo/flow/*.md and the Lead's own smart-session state file
  - no reads after a send/launch in the same turn (after a send, end the turn)
  - browser tools refused (UI checks are Peer work)
  - get_agent_activity, WebFetch, NotebookRead count as reads (never poll children)
Turn = count of user text messages in the transcript. State: ~/.claude/hooks/state/lead-read-budget/<agent>.json
"""

import glob
import json
import os
import re
import sys

import paseo_agent

BUDGET = 8
MAX_FILES = 10
MAX_RANGE = 80
ANALYSIS_BUDGET = 12
ANALYSIS_MAX_FILES = 30
ANALYSIS_MAX_RANGE = 150
TOTAL_CAP = 12
ANALYSIS_TOTAL_CAP = 24
DIRECT_MAX_FILES = 30
DIRECT_MAX_DIRS = 999
DIRECT_MAX_BYTES = 120000
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic", ".tiff", ".pdf")

HOME = os.path.expanduser("~")
PASEO_HOME = os.environ.get("PASEO_HOME") or os.path.join(HOME, ".paseo")
STATE_DIR = os.path.join(HOME, ".claude", "hooks", "state", "lead-read-budget")

TRIGGER_WORDS = [
    "phân tích",
    "phan tich",
    "tại sao",
    "tai sao",
    "vì sao",
    "vi sao",
    "check xem",
    "xem giúp",
    "xem giup",
    "kiểm tra",
    "kiem tra",
    "audit",
    "analyze",
    "analyse",
    "analysis",
    "explain",
    "why",
    "debug",
    "toàn bộ",
    "toan bo",
    "entire",
    "whole",
]


def _word_re(words):
    return re.compile("|".join(r"(?<!\w)" + re.escape(w) + r"(?!\w)" for w in words))


TRIGGER_RE = _word_re(TRIGGER_WORDS)
BYPASS_WORDS = [
    "đọc trực tiếp",
    "doc truc tiep",
    "no scout",
    "skip scout",
    "không scout",
    "khong scout",
    "bỏ scout",
    "bo scout",
    "vps",
    "ssh",
    "remote",
    "server",
    "máy chủ",
    "may chu",
    "deploy",
]
IP_RE = re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b")
PATH_RE = re.compile(
    r"[\w~./-]*/[\w.-]+\.\w{1,6}\b|\b[\w-]+\.(go|ts|tsx|js|jsx|mjs|py|swift|kt|java|rs|rb|php|md|json|yaml|yml|toml|sh|sql|css|html|vue|m|h|c|cpp)\b"
)


# ---------- scout hint built from the live profiles ----------
ROLE_NAMES = (
    "scout-analyze",
    "scout",
    "peer-strong",
    "peer",
    "reviewer-strict",
    "reviewer-ui",
    "reviewer",
    "researcher",
    "secretary",
)
ROLES_LONGEST_FIRST = tuple(sorted(ROLE_NAMES, key=len, reverse=True))


def config_profiles():
    try:
        with open(os.path.join(PASEO_HOME, "config.json")) as f:
            cfg = json.load(f)
        return cfg.get("daemon", {}).get("agentProfiles", [])
    except Exception:
        return []


def find_profile(name):
    for p in config_profiles():
        if p.get("id") == name or (p.get("name") or "").lower() == name:
            return p
    return None


def launch_settings(profile):
    """Profile -> create_agent `settings`. The daemon schema is strict: profile `options` go in `features`."""
    out = {
        k: profile[k]
        for k in ("modeId", "thinkingOptionId", "systemPrompt")
        if profile.get(k)
    }
    if profile.get("options"):
        out["features"] = profile["options"]
    return out


def profile_ref(name, label):
    p = find_profile(name)
    if not p:
        return "use the %s profile from list_profiles" % label
    provider = "%s/%s" % (p.get("provider"), p.get("model"))
    return "provider=%s, settings=%s" % (
        json.dumps(provider),
        json.dumps(launch_settings(p)),
    )


SCOUT_HINT = (
    "Do not retry or work around this call. Launch Scouts for the rest instead (1-3, one directory each, no overlap; "
    'create_agent, subscribe=true, title "Scout: <question>", initialPrompt = packet that starts with '
    "`role: scout-analyze` or `role: scout`, then goal (the question), "
    "files (one directory), out = `path:start-end | fact | confidence high|med|low | unverified: ...`, max 60 lines). "
    "Pick per question: why / cause / correctness / analysis -> Scout-analyze (%s); "
    "map / inventory / where-used over a large tree -> Scout (%s). "
    "A Scout that fails to launch or ends with an API, auth or quota error or an empty packet: relaunch the same packet once on the other profile. "
    "Then end the turn; the packets arrive in the finish notifications and Lead verifies the 2-3 key ranges."
    % (profile_ref("scout-analyze", "Scout-analyze"), profile_ref("scout", "Scout"))
)


# Tools that open a question or approval card for the user. A child must route these through Lead.
CHILD_ASK_TOOLS = ("AskUserQuestion", "ExitPlanMode", "EnterPlanMode")

# `paseo run` / `paseo send` (CLI) never register a finish subscription: a child launched or
# resumed that way finishes silently and Lead never hears back. Lead must use the paseo MCP tools.
# Command position only (start, after ; & | ( ` $( do then xargs exec env, optional VAR=x prefixes),
# so `rg "paseo run" notes.md` is not refused.
_CMD_POS = r"(?:^|[;&|(`\n]|\$\(|\b(?:do|then|else|xargs|exec|env|time|nohup)\s)\s*(?:\w+=\S*\s+)*(?:\S*/)?"
PASEO_CLI_DISPATCH = re.compile(
    _CMD_POS + r"paseo\s+(?:agent\s+)?(?:run|send)\b(?!\s+(?:--help|-h)(?:\s|$))"
)
# A heredoc with a quoted delimiter is text, not code: a note that mentions the CLI is no launch.
# Its body stays checked when the heredoc is fed to a shell.
_HEREDOC = re.compile(r"<<-?\s*(?:'(\w+)'|\"(\w+)\"|\\(\w+))")
_SHELL_BEFORE = re.compile(r"(?:^|[\s;&|(/])(?:ba|z|da|k)?sh(?:\s+-\S+)*\s*$")


def shell_code(cmd):
    """The command without the bodies of quoted heredocs that no shell reads."""
    out = []
    end = None
    for line in cmd.split("\n"):
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        out.append(line)
        m = _HEREDOC.search(line)
        if m and not _SHELL_BEFORE.search(line[: m.start()]):
            end = m.group(1) or m.group(2) or m.group(3)
    return "\n".join(out)


REPORT_RULE = (
    "End your turn with the packet as your final message (IO keys, max 3000 characters, no tool call after it); "
    "the finish notification delivers it to Lead. Children never send."
)


def deny(msg, hint=True):
    sys.stderr.write("PASEO CHAIN: " + msg + (" " + SCOUT_HINT if hint else "") + "\n")
    sys.exit(2)


def with_role_line(title, text):
    if not isinstance(text, str):
        return text
    for line in text.splitlines():
        if line.lstrip().startswith("role:"):
            return text
    low = title.strip().lower() if isinstance(title, str) else ""
    for role in ROLES_LONGEST_FIRST:
        # "<Role>: goal" only: "Peer review of X" names no role
        rest = low[len(role):].lstrip()
        if low.startswith(role) and (not rest or rest.startswith(":")):
            prefix = "role: " + role
            return prefix + ("\n" + text if text else "")
    return text


def update_launch_input(tin, key, title=None):
    """Lead dispatch: keep the finish subscription (the only wake), drop notifyOnFinish, add the role line.

    Paseo 0.22 renamed create_agent's notifyOnFinish to subscribe and rejects the old key;
    send_agent_prompt has neither and never changes subscriptions."""
    updated = dict(tin)
    changed = False
    if "notifyOnFinish" in updated:
        del updated["notifyOnFinish"]
        changed = True
    if key == "prompt":
        if "subscribe" in updated:
            del updated["subscribe"]
            changed = True
    elif updated.get("subscribe") is False:
        updated["subscribe"] = True
        changed = True
    text = updated.get(key)
    if key == "initialPrompt" and isinstance(text, str):
        new_text = with_role_line(title, text)
        if new_text != text:
            updated[key] = new_text
            changed = True
    if not changed:
        return 0
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "updatedInput": updated,
            }
        },
        sys.stdout,
    )
    return 0


agent_record = paseo_agent.record


# ---------- transcript ----------
def strip_reminders(s):
    return re.sub(r"<system-reminder>.*?</system-reminder>", "", s, flags=re.S).strip()


SKILL_DIRS = tuple(
    os.path.realpath(os.path.join(HOME, ".claude", d)) + os.sep
    for d in ("plugins", "skills")
)


def is_skill_doc(path):
    if not path:
        return False
    p = os.path.realpath(os.path.expanduser(path))
    return p.startswith(SKILL_DIRS) and not p.lower().endswith(IMAGE_EXT)


def is_own_flow_file(path, agent_id):
    """Lead's own state file (its ledger) and the flow playbooks: never counted, never refused."""
    if not path or not agent_id:
        return False
    p = os.path.realpath(os.path.expanduser(path))
    state = os.path.join(PASEO_HOME, "plugin-data", "smart-session", "state", agent_id + ".md")
    flow = os.path.realpath(os.path.join(PASEO_HOME, "flow")) + os.sep
    return p == os.path.realpath(state) or (p.startswith(flow) and p.endswith(".md"))


COMMAND_NAME_RE = re.compile(r"<command-name>\s*/?([^<\s]*)\s*</command-name>")
COMMAND_ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.S)
# built-in commands that run locally and never start a model turn
LOCAL_COMMANDS = {
    "model",
    "clear",
    "compact",
    "login",
    "logout",
    "plugin",
    "plugins",
    "config",
    "cost",
    "status",
    "help",
    "resume",
    "fast",
    "memory",
    "mcp",
    "permissions",
    "hooks",
    "context",
    "usage",
    "export",
    "doctor",
    "agents",
    "ide",
    "theme",
    "vim",
    "terminal-setup",
    "add-dir",
    "exit",
    "rewind",
    "statusline",
    "effort",
}
SKIP_PREFIXES = ("<local-command-", "<bash-input>", "<bash-stdout>", "<bash-stderr>")
WAKE_PREFIXES = ("<paseo-system", "<task-notification>", "[Request interrupted")


def classify_user_text(d, t):
    """('skip', '') = not a turn; ('wake', '') = new turn that is not a user request;
    ('real', text) = the user's request (for a slash command, its arguments)."""
    if (
        d.get("isMeta")
        or d.get("isCompactSummary")
        or d.get("isVisibleInTranscriptOnly")
    ):
        return "skip", ""
    if t.startswith("This session is being continued from a previous conversation"):
        return "skip", ""
    if t.startswith(SKIP_PREFIXES):
        return "skip", ""
    if t.startswith(WAKE_PREFIXES):
        return "wake", ""
    m = COMMAND_NAME_RE.search(t)
    if m:
        a = COMMAND_ARGS_RE.search(t)
        args = (a.group(1) if a else "").strip()
        name = m.group(1)
        if args:
            return "real", args
        if name.split(":")[-1] in LOCAL_COMMANDS:
            return "skip", ""
        return "real", "/" + name
    return "real", t


def scan_transcript(transcript_path):
    """Return (turns, real_idx, real_text): count of user text messages, count of real (non paseo-system)
    user messages, and the text of the last real one. (-1, -1, '') when unreadable."""
    turns = 0
    real_idx = 0
    real_text = ""
    try:
        with open(transcript_path, "rb") as f:
            for raw in f:
                if (
                    b'"type":"user"' not in raw
                    and b'"type": "user"' not in raw
                    and b'"queued_command"' not in raw
                ):
                    continue
                try:
                    d = json.loads(raw)
                except Exception:
                    continue
                if d.get("type") == "attachment":
                    # A message that arrived while Lead was still working (a child's finish
                    # notification, a user message) is stored as a queued command, not as a
                    # user record. It is a new turn all the same: reads resume after it.
                    a = d.get("attachment") or {}
                    if a.get("type") != "queued_command":
                        continue
                    c = a.get("prompt")
                elif d.get("type") != "user":
                    continue
                else:
                    c = (d.get("message") or {}).get("content")
                text = None
                if isinstance(c, str):
                    text = c
                elif (
                    isinstance(c, list)
                    and c
                    and isinstance(c[0], dict)
                    and c[0].get("type") == "text"
                ):
                    text = c[0].get("text") or ""
                if text is None:
                    continue
                kind, t = classify_user_text(d, strip_reminders(text))
                if kind == "skip":
                    continue  # not a new turn: skill body, image, hook feedback, local command
                turns += 1
                if kind == "wake":
                    continue  # new turn, but not a user request (child finish, task done)
                real_idx += 1
                real_text = t
    except Exception:
        return -1, -1, ""
    return turns, real_idx, real_text


def is_analysis(text):
    return bool(TRIGGER_RE.search(text.lower()))


def needs_scout(text):
    low = text.lower()
    if any(w in low for w in BYPASS_WORDS) or IP_RE.search(text):
        return False
    if not TRIGGER_RE.search(low):
        return False
    if PATH_RE.search(text):
        return False  # the user named files
    return True


# ---------- state ----------
def load_state(agent_id):
    p = os.path.join(STATE_DIR, agent_id + ".json")
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(agent_id, st):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(os.path.join(STATE_DIR, agent_id + ".json"), "w") as f:
            json.dump(st, f)
    except Exception:
        pass


def _fsize(x):
    try:
        return os.path.getsize(x)
    except OSError:
        return 0


WHOLE_FILE_BYTES_PER_LINE = 200


def whole_file_limit(path, max_range):
    """Lines of a file that fits in one range, else None.

    An edit inside a script reads its file whole, with no limit. A file of at most one range is one range,
    so that Lead can make the fix of a few lines that lead.md section 6 gives it."""
    try:
        if os.path.getsize(path) > max_range * WHOLE_FILE_BYTES_PER_LINE:
            return None
        with open(path, "rb") as f:
            lines = sum(1 for _ in f)
    except OSError:
        return None
    return lines if 0 < lines <= max_range else None


# ---------- main ----------
def main():
    agent_id = os.environ.get("PASEO_AGENT_ID", "").strip()
    if not agent_id:
        return 0
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    tool = payload.get("tool_name") or ""
    tin = payload.get("tool_input") or {}

    # rules for every Paseo agent
    if tool in ("Agent", "Task"):
        deny(
            "subagents are not allowed inside a Paseo chain; use create_agent / send_agent_prompt only.",
            hint=False,
        )
    if tool in ("mcp__paseo__create_heartbeat", "CronCreate", "ScheduleWakeup"):
        deny(
            "NO WATCHDOG: no heartbeats, schedules or polling; the child's finish notification is the only wake.",
            hint=False,
        )

    rec = agent_record(agent_id)
    if rec is None:
        return 0  # unknown agent: fail open
    parent_id = (rec.get("labels") or {}).get("paseo.parent-agent-id")
    cmd = tin.get("command") if tool == "Bash" else None
    if isinstance(cmd, str) and PASEO_CLI_DISPATCH.search(shell_code(cmd)):
        if parent_id:
            deny(
                "REPORT: a child never runs `paseo run` or `paseo send`. "
                + REPORT_RULE,
                hint=False,
            )
        deny(
            "LAUNCH: nothing in this shell command ran, so re-run its other parts on their own. `paseo run` / `paseo send` (CLI) register no finish subscription, so that child finishes "
            "silently and you never get its packet. Use the MCP tools create_agent / send_agent_prompt "
            "with the full agent id (create_agent takes subscribe: true; send_agent_prompt takes no subscribe field, and if it returns subscribed: false call subscribe_agent once). If those tools are missing from your tool list, stop and "
            "tell the user to restart this Lead session.",
            hint=False,
        )
    if parent_id:
        if tool == "mcp__paseo__send_agent_prompt":
            deny(
                "REPORT: children never call send_agent_prompt. " + REPORT_RULE,
                hint=False,
            )
        # child agent (Peer / Reviewer / Scout): only Lead talks to the user (QUESTIONS UP)
        if tool in CHILD_ASK_TOOLS:
            deny(
                "QUESTIONS UP: you are a Paseo child; only Lead talks to the user, and a question shown "
                "here blocks the job because nobody watches this session. Do not call %s. "
                "Return a question packet to Lead instead, with the full context so Lead can verify and decide "
                "without asking back: status question; blockers = one line per question: question | why it blocks | "
                "options, each with its effect | recommended default and why; evidence = path:start-end | fact for "
                "every fact it rests on, plus the command and output that showed the problem; changed = every edited "
                "path with what changed; done = what is finished and verified; remaining = what is left and what "
                "depends on the answer; unknowns = what you did not check. "
                "End the turn with that packet as your final message; the finish notification brings it to Lead "
                "(never send_agent_prompt). Lead verifies it, answers or asks the user, and resumes you with the answer. "
                "If the doubt is minor, take the safer option, note it in unknowns and continue."
                % (tool,),
                hint=False,
            )
        return 0

    # ----- Lead only from here -----
    if (
        tool.startswith("mcp__paseo__browser_")
        or tool.startswith("mcp__claude-in-chrome__")
        or tool.startswith("mcp__computer-use__")
    ):
        deny(
            "Lead never drives a browser or takes screenshots; build, run and UI checks are Peer work (put them in the ticket's check).",
            hint=False,
        )

    turns, real_idx, real_text = scan_transcript(payload.get("transcript_path") or "")
    if turns == -1:
        return 0  # cannot tell turns apart: fail open
    st = load_state(agent_id)
    if st.get("turn") != turns:
        st = {
            "turn": turns,
            "reads": 0,
            "files": [],
            "ranges": [],
            "dispatched": False,
            "scout_real_idx": st.get("scout_real_idx"),
            "real_idx": real_idx,
            "total": st.get("total", 0) if st.get("real_idx") == real_idx else 0,
            "all_files": st.get("all_files", [])
            if st.get("real_idx") == real_idx
            else [],
            "bytes": st.get("bytes", 0) if st.get("real_idx") == real_idx else 0,
        }

    if tool == "mcp__paseo__create_agent":
        st["scout_real_idx"] = real_idx
        st["dispatched"] = True
        save_state(agent_id, st)
        return update_launch_input(tin, "initialPrompt", tin.get("title"))
    if tool == "mcp__paseo__send_agent_prompt":
        st["dispatched"] = True
        save_state(agent_id, st)
        return update_launch_input(tin, "prompt")

    # classify reads
    is_read = False
    fpath = None
    rng = None
    if tool == "Read":
        is_read = True
        fpath = tin.get("file_path") or ""
        if is_skill_doc(fpath):
            return 0  # skill instructions and references are not repo exploration
        if is_own_flow_file(fpath, agent_id):
            return 0  # Write needs a prior full Read of the state file
        limit = tin.get("limit")
        max_range = ANALYSIS_MAX_RANGE if is_analysis(real_text) else MAX_RANGE
        offset = tin.get("offset", 0)
        image = fpath.lower().endswith(IMAGE_EXT)  # a screenshot is one read; it has no lines
        whole = None
        if not image and limit is None and not offset:
            whole = whole_file_limit(fpath, max_range)
        if not image and whole is None and (not isinstance(limit, int) or limit <= 0 or limit > max_range):
            deny(
                "Read must set offset and limit with limit <= %d lines (got %r). "
                "To change a few named lines of a longer file yourself (lead.md section 6), "
                "patch them in one shell command; that is not a read."
                % (max_range, limit)
            )
        # a second edit of the same small file in one turn reads it again: counted, not refused
        rng = None if whole else "%s:%s:%s" % (fpath, offset, limit)
    elif tool == "Grep":
        if (tin.get("output_mode") or "files_with_matches") == "content":
            is_read = True
            fpath = tin.get("path") or ""
    elif tool == "Bash":
        # Shell is governed by the prompt (LEAD READ BUDGET), never refused here:
        # Lead needs git diff --stat, rg and build checks after a child returns.
        return 0
    elif tool in (
        "WebFetch",
        "NotebookRead",
        "mcp__paseo__get_agent_activity",
        "ReadMcpResourceTool",
    ):
        is_read = True
    if not is_read:
        return 0

    if st.get("dispatched"):
        deny(
            "a send or launch already happened in this turn; after a send, end the turn with no more reads. Reads resume on the child's finish notification.",
            hint=False,
        )
    if rng and rng in st["ranges"]:
        deny("that exact range was already read this turn (no re-reads).")
    budget = ANALYSIS_BUDGET if is_analysis(real_text) else BUDGET
    max_files = ANALYSIS_MAX_FILES if is_analysis(real_text) else MAX_FILES
    if st["reads"] >= budget:
        deny(
            "%d/%d read calls already used this turn; this call is refused."
            % (st["reads"], budget)
        )
    total_cap = ANALYSIS_TOTAL_CAP if is_analysis(real_text) else TOTAL_CAP
    if st.get("total", 0) >= total_cap:
        deny(
            "%d read calls already used for this user message (cap %d across Scout round trips); this call is refused."
            % (st.get("total", 0), total_cap)
        )
    paths = [fpath] if fpath else []
    all_files = list(st.get("all_files", []))
    new_paths = [x for x in paths if x not in all_files]
    if new_paths and needs_scout(real_text) and st.get("scout_real_idx") != real_idx:
        merged = all_files + new_paths
        dirs = {os.path.dirname(x) or "." for x in merged}
        size = st.get("bytes", 0) + sum(_fsize(x) for x in new_paths)
        if size > DIRECT_MAX_BYTES:
            deny(
                "scope looks large for a DIRECT read (about %d KB read so far, DIRECT is at most %d KB)."
                % (size // 1024, DIRECT_MAX_BYTES // 1024)
            )
        if len(merged) > DIRECT_MAX_FILES or len(dirs) > DIRECT_MAX_DIRS:
            deny(
                "scope looks large for a DIRECT read (%d files, %d directories so far, DIRECT is at most %d files in %d directories)."
                % (len(merged), len(dirs), DIRECT_MAX_FILES, DIRECT_MAX_DIRS)
            )
    all_files += new_paths
    st["bytes"] = st.get("bytes", 0) + sum(_fsize(x) for x in new_paths)
    st["all_files"] = all_files
    st["total"] = st.get("total", 0) + 1
    files = list(st["files"])
    new_files = [x for x in paths if x not in files]
    if new_files and len(files) + len(new_files) > max_files:
        deny(
            "this read touches %d new files; %d already read this turn (max %d)."
            % (len(new_files), len(files), max_files)
        )
    files += new_files
    st["reads"] += 1
    st["files"] = files
    if rng:
        st["ranges"].append(rng)
    save_state(agent_id, st)
    return 0


if __name__ == "__main__":
    sys.exit(main())
