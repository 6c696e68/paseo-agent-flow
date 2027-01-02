"""`install.py full`: what the author runs, on top of the flow that `apply` installs.

Models for the ten profiles, all hooks, the /goal notice, Claude Code Mode, auto-compact, the global rule files
and the OpenCode agents. What the user already has is kept. Everything written is listed in flow/full.json,
and `uninstall` takes back only what is still as it was written.
"""

import copy
import json
import shutil
import subprocess
from pathlib import Path

import install as core

MODELS = core.REPO_ROOT / "profiles" / "models.full.json"
MANIFEST = "full.json"
BEGIN = "<!-- paseo-agent-flow begin -->"
END = "<!-- paseo-agent-flow end -->"
WINDOW = ("CLAUDE_CODE_AUTO_COMPACT_WINDOW", "250000")
NOTICE = ".claude/hooks/paseo-goal-notice.py"
RULES = {
    "claude.md": ".claude/CLAUDE.md",
    "opencode.md": ".config/opencode/AGENTS.md",
    "pi.md": ".pi/agent/AGENTS.md",
}
NEEDS = (
    ("paseo", "https://paseo.sh"),
    ("claude", "Claude Code, signed in: Lead, Peer-strong, Reviewer, Reviewer-strict"),
    ("opencode", "signed in to OpenCode Go: Scout, Scout-analyze, Peer, Secretary"),
    ("pi", "signed in to OpenCode Go: Researcher, Reviewer-ui"),
    ("sqlite3", "the OpenCode and Pi hooks"),
    ("jq", "the providers claude-codemode and claude-lean"),
    ("git", "everything"),
)
MISSING = object()


def defaults(args):
    if args.models is None:
        args.models = str(MODELS)
    if args.hooks is None:
        args.hooks = "claude,opencode,pi"


def get(tree, path):
    for key in path:
        if not isinstance(tree, dict) or key not in tree:
            return MISSING
        tree = tree[key]
    return tree


def put(tree, path, value):
    for key in path[:-1]:
        tree = tree.setdefault(key, {})
    if value is MISSING:
        tree.pop(path[-1], None)
    else:
        tree[path[-1]] = copy.deepcopy(value)


def read(path):
    return path.read_text(encoding="utf-8") if path.exists() else ""


def block(name):
    return "%s\n%s%s\n" % (BEGIN, read(core.REPO_ROOT / "rules" / name), END)


def split(text):
    """(before, after) of our block, or None."""
    if BEGIN not in text or END not in text:
        return None
    before, rest = text.split(BEGIN, 1)
    return before, rest.split(END, 1)[1].lstrip("\n")


def headings(text):
    return {line for line in text.splitlines() if line.startswith("# ")}


def changes(args, paths, old):
    """(config, settings or None, files {path: text}, manifest, lines). Writes nothing."""
    home, flow = paths["user_home"], paths["flow_dir"]
    config = core.load_config(paths["config_path"])
    record = {"config": old.get("config", []), "models": old.get("models", {}), "files": dict(old.get("files", {})),
              "rules": list(old.get("rules", [])), "notice": old.get("notice")}
    record = copy.deepcopy(record)
    lines, files = [], {}

    window = {WINDOW[0]: WINDOW[1]}
    wanted = [
        (["daemon", "mcp", "enabled"], True, True),
        (["daemon", "mcp", "injectIntoAgents"], True, True),
        (["agents", "providers", "claude", "env", WINDOW[0]], WINDOW[1], False),
        (["agents", "providers", "claude-codemode"], {
            "extends": "claude",
            "label": "Claude (Code Mode)",
            "description": "Claude Code with experimental Code Mode on",
            "command": [str(flow / "bin" / "claude-codemode")],
            "env": window,
            "paseoTools": {"enabled": True},
        }, False),
        (["agents", "providers", "claude-lean"], {
            "extends": "claude",
            "label": "Claude (lean)",
            "description": "Claude Code with a smaller context, for child agents",
            "command": [str(flow / "bin" / "claude-lean")],
            "env": window,
            "paseoTools": {"enabled": True},
        }, False),
    ]
    for path, value, force in wanted:
        now = get(config, path)
        name = ".".join(path)
        if now == value or (now is not MISSING and not force):
            lines.append("config %s: kept" % name)
            continue
        record["config"].append({"path": path, "had": now is not MISSING, "old": None if now is MISSING else now, "new": value})
        put(config, path, value)
        lines.append("config %s: set" % name)

    models = core.load_models(Path(args.models).expanduser().resolve())
    roles = core.load_roles()
    profiles = config.get("daemon", {}).get("agentProfiles", [])
    for role_id, index in core.match_roles(profiles, roles).items():
        if index is None:
            continue
        profile = profiles[index]
        entry = core.pick_model(models, next(r for r in roles if r["id"] == role_id))
        now = {k: profile[k] for k in core.MODEL_FIELDS if k in profile}
        new = {k: entry[k] for k in core.MODEL_FIELDS if k in entry} if entry else now
        if now == new:
            continue
        if not args.replace_models:
            lines.append("profile %s: keeps %s/%s (--replace-models sets %s/%s)" % (
                role_id, now.get("provider"), now.get("model"), new.get("provider"), new.get("model")))
            continue
        key = str(profile.get("id"))
        first = record["models"].get(key, {"old": now})["old"]
        record["models"][key] = {"old": first, "new": new}
        for k in core.MODEL_FIELDS:
            profile.pop(k, None)
        profile.update(copy.deepcopy(new))
        lines.append("profile %s: model set to %s/%s" % (role_id, new.get("provider"), new.get("model")))

    for name, target in RULES.items():
        path = home / target
        text = read(path)
        parts = split(text)
        if parts is None:
            if headings(read(core.REPO_ROOT / "rules" / name)) & headings(text):
                lines.append("rules %s: kept, it has sections of the same name" % path)
                continue
            new = text + ("" if not text or text.endswith("\n") else "\n") + ("\n" if text else "") + block(name)
        else:
            new = parts[0] + block(name) + parts[1]
        if str(path) not in record["rules"]:
            record["rules"].append(str(path))
        if new != text:
            files[path] = new
        lines.append("rules %s: %s" % (path, "write" if new != text else "ok"))

    copies = {home / NOTICE: core.REPO_ROOT / "hooks" / "claude" / "paseo-goal-notice.py"}
    for source in sorted((core.REPO_ROOT / "rules" / "opencode-agents").glob("*.md")):
        copies[home / ".config" / "opencode" / "agents" / source.name] = source
    for path, source in copies.items():
        text, now = read(source), read(path)
        if now and now != text and record["files"].get(str(path)) != now and path.name != Path(NOTICE).name:
            lines.append("file %s: kept, you have your own" % path)
            continue
        record["files"][str(path)] = text
        if now != text:
            files[path] = text
        lines.append("file %s: %s" % (path, "write" if now != text else "ok"))

    settings_path = home / ".claude" / "settings.json"
    settings = core.load_json_file(settings_path, "claude settings", default={})
    command = 'if [ -n "$PASEO_AGENT_ID" ]; then python3 %s; fi' % core.shell_single_quote(home / NOTICE)
    entries = settings.setdefault("hooks", {}).setdefault("UserPromptSubmit", [])
    if any(core.entry_has_command(entry, command) for entry in entries):
        settings = None
    else:
        entries.append({"hooks": [{"type": "command", "command": command, "timeout": 5}]})
        record["notice"] = command
    lines.append("claude settings, /goal notice: %s" % ("ok" if settings is None else "add"))
    return config, settings, files, record, lines


def missing():
    lines = ["missing: %s (%s)" % need for need in NEEDS if not shutil.which(need[0])]
    try:
        found = subprocess.run(["python3", str(core.FLOW_SRC / "bin" / "ui-check.py"), "--help"], capture_output=True, timeout=60)
        if found.returncode:
            lines.append("missing: Playwright for Python (pip install playwright && playwright install chromium): screen checks")
    except (OSError, subprocess.TimeoutExpired):
        pass
    return lines


def load(paths):
    return core.load_json_file(paths["flow_dir"] / MANIFEST, "full manifest", default={})


def save(path, text):
    mode = core.path_mode(path, 0o644) if path.exists() else 0o644
    core.atomic_write_bytes(path, text.encode("utf-8"), mode=mode)


def run(args, paths):
    if args.dry_run:
        code = core.run_plan(args, paths)
        for line in changes(args, paths, load(paths))[4] + missing():
            print(line)
        return code
    reload_later, args.no_reload = args.no_reload, True
    core.run_apply(args, paths)
    old = load(paths)
    before = core.load_config(paths["config_path"])
    config, settings, files, record, lines = changes(args, paths, old)
    settings_path = paths["user_home"] / ".claude" / "settings.json"
    touched = [paths["config_path"], settings_path, *files]
    if config != before or settings is not None or files:
        print("backup: %s" % core.backup_sources(paths["backup_dir"], [p for p in touched if p.exists()]))
    # first, so that an interrupted install can still be taken back
    if record != old:
        core.atomic_write_json(paths["flow_dir"] / MANIFEST, record, mode=0o600)
    for path, text in files.items():
        save(path, text)
    if settings is not None:
        core.atomic_write_json(settings_path, settings, mode=core.path_mode(settings_path, 0o644))
    if config != before:
        core.atomic_write_json(paths["config_path"], config, mode=core.path_mode(paths["config_path"], 0o644))
    for line in lines + missing():
        print(line)
    print("status: full flow installed")
    core.reload_paseo(paths["home"], reload_later)
    return 0


def verify(paths):
    record = load(paths)
    if not record:
        return 0
    bad = []
    config = core.load_config(paths["config_path"])
    bad += [".".join(c["path"]) for c in record["config"] if get(config, c["path"]) != c["new"]]
    bad += [path for path, text in record["files"].items() if read(Path(path)) != text]
    names = {str(paths["user_home"] / target): name for name, target in RULES.items()}
    bad += [path for path in record["rules"] if block(names[path]) not in read(Path(path))]
    settings = core.load_json_file(paths["user_home"] / ".claude" / "settings.json", "claude settings", default={})
    if record["notice"] and not any(core.entry_has_command(e, record["notice"]) for e in get(settings, ["hooks", "UserPromptSubmit"]) or []):
        bad.append("the /goal notice in settings.json")
    for name in bad:
        print("full: changed or missing: %s" % name)
    if not bad:
        print("full: ok")
    return 1 if bad else 0


def uninstall(paths):
    record = load(paths)
    if not record:
        return
    settings_path = paths["user_home"] / ".claude" / "settings.json"
    touched = [paths["config_path"], settings_path, *map(Path, record["files"]), *map(Path, record["rules"])]
    print("backup: %s" % core.backup_sources(paths["backup_dir"], [p for p in touched if p.exists()]))

    config = core.load_config(paths["config_path"])
    for change in reversed(record["config"]):
        if get(config, change["path"]) == change["new"]:
            put(config, change["path"], change["old"] if change["had"] else MISSING)
            for end in range(len(change["path"]) - 1, 0, -1):  # empty objects this left behind
                if not change["had"] and get(config, change["path"][:end]) == {}:
                    put(config, change["path"][:end], MISSING)
    profiles = get(config, ["daemon", "agentProfiles"])
    for profile in profiles if isinstance(profiles, list) else []:  # the user may have removed them
        model = record["models"].get(str(profile.get("id")))
        if model and {k: profile[k] for k in core.MODEL_FIELDS if k in profile} == model["new"]:
            for k in core.MODEL_FIELDS:
                profile.pop(k, None)
            profile.update(model["old"])
    core.atomic_write_json(paths["config_path"], config, mode=core.path_mode(paths["config_path"], 0o644))

    for path, text in record["files"].items():
        if read(Path(path)) == text:
            Path(path).unlink()
    for path in map(Path, record["rules"]):
        parts = split(read(path))
        if parts:
            rest = (parts[0][:-1] if parts[0].endswith("\n\n") else parts[0]) + parts[1]
            save(path, rest) if rest else path.unlink()
    if record["notice"] and settings_path.exists():
        settings = core.load_json_file(settings_path, "claude settings")
        hooks = settings.get("hooks", {})
        hooks["UserPromptSubmit"] = [e for e in hooks.get("UserPromptSubmit", []) if not core.entry_has_command(e, record["notice"])]
        if not hooks["UserPromptSubmit"]:
            del hooks["UserPromptSubmit"]
        core.atomic_write_json(settings_path, settings, mode=core.path_mode(settings_path, 0o644))
    (paths["flow_dir"] / MANIFEST).unlink()
    print("full: removed")
