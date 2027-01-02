#!/usr/bin/env python3
"""Install the paseo-agent-flow prompt flow into a Paseo host config.

Commands: plan (default), apply, verify, uninstall. Stdlib only, Python 3.9+.
All writes are computed and validated first, backed up, then applied.
"""

import argparse
import copy
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
FLOW_SRC = REPO_ROOT / "flow"
FLOW_TOOLS = ("heavy", "ui-check.py", "flow-report.py", "claude-codemode", "claude-lean", "packet-lint.py", "safe-backup")
PROFILES_SRC = REPO_ROOT / "profiles" / "profiles.json"
HOOKS_SRC = REPO_ROOT / "hooks"

BEGIN_MARKER = "[paseo-agent-flow begin]"
END_MARKER = "[paseo-agent-flow end]"
MANIFEST_NAME = "install.json"
LEGACY_MANIFEST_VERSION = 1
MANIFEST_VERSION = 2
DEFAULT_CONTEXT_CAP = 120000
DEFAULT_BACKUP_DIR = "~/.local/share/agent-safety-backups"
BACKUP_MARKER = ".safe-backup"
INSTALL_PREFIX = "install-"  # safe-backup removes only folders that start with a date
DATED_NAME = r"(\d{8}-\d{6})(-\d+)?"  # a backup folder: stamp, then the number within that second
FSTAB = "/etc/fstab"
MOUNTS = "/proc/self/mounts"  # Linux only
MODEL_FIELDS = ("provider", "model", "modeId", "thinkingOptionId", "options")
CLAUDE_MATCHER = (
    r"^(Read|AskUserQuestion|ExitPlanMode|EnterPlanMode|Bash|Grep|Agent|Task|"
    r"WebFetch|NotebookRead|ReadMcpResourceTool|CronCreate|ScheduleWakeup|"
    r"mcp__paseo__.*|mcp__claude-in-chrome__.*|mcp__computer-use__.*)$"
)
# Files the chosen hooks import. They are installed, checked and removed with them.
HELPER_SPECS = {
    "claude-agent": (
        "hooks/claude/paseo_agent.py",
        ".claude/hooks/paseo_agent.py",
        0o644,
    ),
    "js-agent": (
        "hooks/shared/paseo-agent.mjs",
        ".config/agent-hooks/paseo-agent.mjs",
        0o644,
    ),
}
HOOK_HELPERS = {"claude": "claude-agent", "opencode": "js-agent", "pi": "js-agent"}
CLAUDE_HOOK_BASENAME = "paseo-lead-read-budget.py"
HOOK_SPECS = {
    "opencode": (
        "hooks/opencode/paseo-questions-up.js",
        ".config/opencode/plugins/paseo-questions-up.js",
        0o644,
    ),
    "pi": (
        "hooks/pi/paseo-questions-up.ts",
        ".pi/agent/extensions/paseo-questions-up.ts",
        0o644,
    ),
    "claude": (
        "hooks/claude/paseo-lead-read-budget.py",
        ".claude/hooks/paseo-lead-read-budget.py",
        0o755,
    ),
}

FILE_SPECS = {**HOOK_SPECS, **HELPER_SPECS}


def with_helpers(hooks):
    """The chosen hooks, each helper once and before the hook that needs it."""
    names = []
    for hook in hooks:
        for name in (HOOK_HELPERS[hook], hook):
            if name not in names:
                names.append(name)
    return names


class InstallError(Exception):
    pass


def fail(message):
    raise InstallError(message)


# ---------------------------------------------------------------------------
# Filesystem helpers


def read_text(path, label):
    path = Path(path)
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        fail("%s not found: %s" % (label, path))
    except UnicodeDecodeError:
        fail("%s is not valid UTF-8: %s" % (label, path))
    except OSError as exc:
        fail("cannot read %s %s: %s" % (label, path, exc.strerror or exc))


def read_bytes(path, label):
    path = Path(path)
    try:
        return path.read_bytes()
    except FileNotFoundError:
        fail("%s not found: %s" % (label, path))
    except OSError as exc:
        fail("cannot read %s %s: %s" % (label, path, exc.strerror or exc))


def load_json_file(path, label, default=None):
    path = Path(path)
    if not path.exists():
        if default is not None:
            return copy.deepcopy(default)
        fail("%s not found: %s" % (label, path))
    if path.is_dir():
        fail("%s is a directory: %s" % (label, path))
    text = read_text(path, label)
    try:
        return json.loads(text)
    except ValueError as exc:
        line = getattr(exc, "lineno", "?")
        col = getattr(exc, "colno", "?")
        fail("%s is not valid JSON: %s (line %s, column %s)" % (label, path, line, col))


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def backup_sources(backup_root, sources):
    """Copy each source under <backup_root>/install-<timestamp>/<absolute path> and verify hashes."""
    unique = []
    seen = set()
    for source in sources:
        source = Path(source)
        key = str(source)
        if key not in seen:
            seen.add(key)
            unique.append(source)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    destination = Path(backup_root) / (INSTALL_PREFIX + stamp)
    suffix = 1
    while destination.exists():
        destination = Path(backup_root) / ("%s%s-%d" % (INSTALL_PREFIX, stamp, suffix))
        suffix += 1
    created = False
    try:
        destination.mkdir(parents=True, exist_ok=False)
        created = True
        for source in unique:
            relative = Path(str(source).lstrip("/"))
            target = destination / relative
            if source.is_dir():
                target.parent.mkdir(parents=True, exist_ok=True)
                # locks of running commands come and go while this copies
                shutil.copytree(source, target, ignore=shutil.ignore_patterns("*.lock"))
                for root, _dirs, files in os.walk(source):
                    for name in files:
                        if name.endswith(".lock"):
                            continue
                        original = Path(root) / name
                        copy_path = target / original.relative_to(source)
                        if not copy_path.is_file():
                            raise OSError("backup copy missing for %s" % original)
                        if original.stat().st_size != copy_path.stat().st_size:
                            raise OSError("backup size mismatch for %s" % original)
                        if sha256_file(original) != sha256_file(copy_path):
                            raise OSError("backup hash mismatch for %s" % original)
            elif source.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                if source.stat().st_size != target.stat().st_size:
                    raise OSError("backup size mismatch for %s" % source)
                if sha256_file(source) != sha256_file(target):
                    raise OSError("backup hash mismatch for %s" % source)
        return destination
    except OSError as exc:
        if created:
            shutil.rmtree(destination, ignore_errors=True)
        fail("backup failed: %s" % exc)


def mount_points(table):
    """The mount points a table in fstab format names; none when it cannot be read."""
    try:
        data = Path(table).read_bytes()
    except OSError:
        return []
    points = []
    for line in data.splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[0].startswith(b"#"):
            continue
        # blanks in a path are written as octal, for example \040
        point = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m.group(1), 8) & 0xFF]), fields[1])
        if point.startswith(b"/"):  # not "none" or "swap"
            points.append(os.fsdecode(point))
    return points


def is_mounted(path):
    # ismount alone misses a folder bound onto the same disk
    return os.path.ismount(path) or str(path) in mount_points(MOUNTS)


def lies_in_folder(root, folder):
    """Whether root is folder or lies inside it, also through links or another spelling of its name."""
    folder_exists = folder.exists()
    # the installer needs config.json beside the folder, so this tells a disk that ignores case
    ignores_case = (folder.parent / "CONFIG.JSON").exists()
    for path in (root, *root.parents):
        if path == folder:
            return True
        if folder_exists:
            if path.exists() and os.path.samefile(path, folder):
                return True
        elif (
            ignores_case
            and path.name.casefold() == folder.name.casefold()
            and path.parent.exists()
            and os.path.samefile(path.parent, folder.parent)
        ):
            return True
    return False


def mount_of(root, ismount):
    """The nearest mount point at or above root, None when that is the top of the tree."""
    for folder in (root, *root.parents):
        if folder != folder.parent and ismount(str(folder)):
            return str(folder)
    return None


def stop_if_not_mounted(root, ismount, fstab, recorded):
    """recorded: the mount points the manifest remembers a backup root was on."""
    parts = root.parts
    disk = None
    if len(parts) > 2 and parts[1] == "Volumes":
        disk = Path(*parts[:3])
    else:
        depth = 2 if parts[1:2] == ("media",) else 3 if parts[1:3] == ("run", "media") else 0
        # <media>/<user>/<name>; a disk mounted right below <media> is no user folder
        if depth and len(parts) > depth + 1 and not ismount(str(Path(*parts[: depth + 1]))):
            disk = Path(*parts[: depth + 2])
    if disk and not ismount(str(disk)):
        fail("the backup root %s is not there: %s is not mounted" % (root, disk))
    resolved = Path(os.path.realpath(root))
    for point in mount_points(fstab):
        target = Path(os.path.realpath(point))
        if target == Path(os.sep) or (target != resolved and target not in resolved.parents):
            continue
        if not ismount(str(target)):
            fail("the backup root %s is not there: %s is not mounted" % (root, point))
    for point in recorded:
        target = Path(os.path.realpath(point))
        if (target == resolved or target in resolved.parents) and not ismount(str(target)):
            fail(
                "the backup root %s is not there: %s is not mounted; mount it or "
                "choose another root with --backup-dir" % (root, point)
            )


def plan_backup_root(root, ismount=is_mounted, take_content=False, fstab=None, flow_dir=None, recorded=()):
    """What makes root a backup root: "create", "mark" or None. Stops on what it may not take.

    take_content: a folder with content and no marker is used unmarked instead of stopping.
    """
    stop_if_not_mounted(root, ismount, FSTAB if fstab is None else fstab, recorded)
    marker = root / BACKUP_MARKER
    try:
        if flow_dir is not None and lies_in_folder(Path(os.path.realpath(root)), Path(flow_dir)):
            fail(
                "the backup root %s is the flow folder %s or lies inside it; "
                "choose another with --backup-dir" % (root, flow_dir)
            )
        if not root.exists():
            return "create"
        if not root.is_dir():
            fail("the backup root %s is not a folder" % root)
        if marker.is_file():
            return None
        if any(root.iterdir()):
            if take_content:
                return None
            fail(
                "the backup root %s holds files and has no %s marker; an existing folder "
                "is taken only after `touch %s`, and folders in it whose name starts with "
                "a date more than 7 days back will then be removed"
                % (root, BACKUP_MARKER, shlex.quote(str(marker)))
            )
    except OSError as exc:
        fail("cannot read the backup root %s: %s" % (root, exc.strerror or exc))
    return "mark"


def describe_backup_root(root, action, earlier_backup):
    """The line that tells what happens to the root; earlier_backup as the old manifest has it."""
    line = "backup root %s: %s %s" % (root, "create with" if action == "create" else "add", BACKUP_MARKER)
    if action == "create" and isinstance(earlier_backup, str) and Path(earlier_backup).parent == root:
        line += " (this folder was used before and is gone, perhaps a disk that is not mounted)"
    return line


def make_backup_root(root, action):
    try:
        if action == "create":
            missing = [path for path in (root, *root.parents) if not path.exists()]
            for folder in reversed(missing):
                folder.mkdir(mode=0o700)
                folder.chmod(0o700)
        (root / BACKUP_MARKER).touch(mode=0o600)
    except OSError as exc:
        fail("cannot create the backup root %s: %s" % (root, exc.strerror or exc))


def holds_file(folder, path):
    """Whether the backup folder holds a copy of the file at this absolute path."""
    try:
        return (folder / str(path).lstrip("/")).is_file()
    except OSError as exc:
        sys.stderr.write("warning: cannot read %s, it keeps its name: %s\n" % (folder, exc.strerror or exc))
        return False


def stamp_time(stamp):
    try:
        return datetime.datetime.strptime(stamp, "%Y%m%d-%H%M%S")
    except ValueError:  # digits that are no date
        return None


def plan_backup_renames(root, value, config_path):
    """What safe-backup would remove: (old, new) paths of the backups of earlier installs to rename,
    and the names of the dated folders with the config file that are not renamed, oldest first.

    value is the backup the old manifest names. It may name only one of the folders an
    install made, so the others are told by their name and the config file they hold.
    """
    try:
        entries = list(root.iterdir()) if root.is_dir() else []
        folders = {p.name: p for p in entries if p.is_dir() and not p.is_symlink()}
    except OSError as exc:
        fail("cannot read the backup root %s: %s" % (root, exc.strerror or exc))
    dated = {}
    for name, folder in folders.items():
        match = re.fullmatch(DATED_NAME, name)
        if match and holds_file(folder, config_path):
            dated[name] = match
    chosen = set()
    if isinstance(value, str):
        named = Path(value)
        if named.parent == root and named.name in folders and re.fullmatch(DATED_NAME, named.name):
            chosen.add(named.name)
    for name, match in dated.items():
        if match.group(2) == "-1":  # only the installer numbers from 1
            chosen.add(name)
            if match.group(1) in dated:
                chosen.add(match.group(1))
    anchors = [re.fullmatch(DATED_NAME, name).group(1) for name in chosen]
    for name in folders:
        match = re.fullmatch(INSTALL_PREFIX + DATED_NAME, name)
        if match:
            anchors.append(match.group(1))
    times = [t for t in map(stamp_time, anchors) if t]
    for name, match in dated.items():
        own = stamp_time(match.group(1))
        # one install run writes all its backups within a few seconds
        if own and any(0 <= (own - t).total_seconds() <= 10 for t in times):
            chosen.add(name)
    pairs = [(folders[name], root / (INSTALL_PREFIX + name)) for name in sorted(chosen)]
    renames = [(old, new) for old, new in pairs if not os.path.lexists(new)]
    renamed = {old.name for old, _ in renames}
    left = sorted(
        (name for name in dated if name not in renamed),
        key=lambda name: (dated[name].group(1), int((dated[name].group(2) or "-0")[1:])),
    )
    return renames, left


def describe_left_backups(root, names):
    shown = ", ".join(names[:5])
    if len(names) > 5:
        shown += " and %d more" % (len(names) - 5)
    quoted = shlex.quote(str(root))
    return (
        "dated folders with the config file that are not renamed: %d (%s); safe-backup removes each "
        "7 days after its date; to keep one: mv %s/<name> %s/install-<name>" % (len(names), shown, quoted, quoted)
    )


def rename_backup(rename):
    old, new = rename
    try:
        old.rename(new)
    except OSError as exc:
        fail("cannot rename the earlier backup %s: %s" % (old, exc.strerror or exc))
    print("renamed earlier backup: %s to %s" % (old, new))


def prepare_uninstall_backup(paths):
    """Make the backup root and keep the earlier backup, before uninstall writes its own."""
    load_config(paths["config_path"])  # what stops uninstall anyway stops it before these writes
    manifest = load_manifest(paths["flow_dir"], required=True)
    root = paths["backup_dir"]
    action = plan_backup_root(
        root, take_content=True, flow_dir=paths["flow_dir"], recorded=manifest.get("backup_mounts", ())
    )
    renames, _ = plan_backup_renames(root, manifest.get("backup"), paths["config_path"])
    if action:
        make_backup_root(root, action)
        print(describe_backup_root(root, action, manifest.get("backup")))
    for rename in renames:
        rename_backup(rename)


def atomic_write_bytes(path, data, mode=None):
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent)
        )
    except OSError as exc:
        fail("cannot write %s: %s" % (path, exc.strerror or exc))
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(temp_path, mode)
        os.replace(temp_path, path)
    except OSError as exc:
        try:
            temp_path.unlink()
        except OSError:
            pass
        fail("cannot write %s: %s" % (path, exc.strerror or exc))


def atomic_write_json(path, data, mode=None):
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    atomic_write_bytes(path, text.encode("utf-8"), mode=mode)


def path_mode(path, default_mode):
    path = Path(path)
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except OSError:
        return default_mode


# ---------------------------------------------------------------------------
# Parsing and rendering


def load_roles():
    data = load_json_file(PROFILES_SRC, "profiles file")
    if not isinstance(data, list):
        fail("profiles file must be a JSON list: %s" % PROFILES_SRC)
    roles = []
    seen = set()
    for index, role in enumerate(data):
        if not isinstance(role, dict):
            fail("profiles file entry %d is not an object" % index)
        for key in ("id", "name", "icon", "color", "tier", "notes"):
            if key not in role:
                fail("profiles file entry %d lacks '%s'" % (index, key))
        if not isinstance(role["id"], str) or not role["id"]:
            fail("profiles file entry %d has an invalid id" % index)
        if role["id"] in seen:
            fail("profiles file has duplicate id '%s'" % role["id"])
        seen.add(role["id"])
        if not isinstance(role["name"], str) or not role["name"]:
            fail("profiles file entry %d has an invalid name" % index)
        if role["tier"] not in ("cheap", "strong"):
            fail("profiles file entry '%s' has an invalid tier" % role["id"])
        if not isinstance(role["notes"], str):
            fail("profiles file entry '%s' has invalid notes" % role["id"])
        roles.append(
            {key: role[key] for key in ("id", "name", "icon", "color", "tier", "notes")}
        )
    return roles


def load_models(path):
    if path is None:
        return {}
    data = load_json_file(path, "models file")
    if not isinstance(data, dict):
        fail("models file must be a JSON object: %s" % path)
    models = {}
    for key, entry in data.items():
        if not isinstance(key, str) or not key:
            fail("models file keys must be non-empty strings")
        if not isinstance(entry, dict):
            fail("models file entry '%s' must be an object" % key)
        clean = {}
        for required in ("provider", "model"):
            value = entry.get(required)
            if not isinstance(value, str) or not value.strip():
                fail("models file entry '%s' needs a non-empty '%s'" % (key, required))
            clean[required] = value
        for optional in ("modeId", "thinkingOptionId"):
            if optional in entry:
                if not isinstance(entry[optional], str):
                    fail("models file entry '%s' has an invalid '%s'" % (key, optional))
                clean[optional] = entry[optional]
        if "options" in entry:
            if not isinstance(entry["options"], dict):
                fail("models file entry '%s' has an invalid 'options'" % key)
            clean["options"] = copy.deepcopy(entry["options"])
        models[key] = clean
    return models


def render_template(text, flow_dir, backup_dir, context_cap, label):
    rendered = text.replace("{{FLOW_DIR}}", str(flow_dir))
    rendered = rendered.replace("{{BACKUP_DIR}}", str(backup_dir))
    rendered = rendered.replace("{{CONTEXT_CAP}}", str(context_cap))
    if "{{" in rendered:
        fail("unresolved placeholder remains after rendering %s" % label)
    return rendered


def build_block(body):
    text = body if body.endswith("\n") else body + "\n"
    return BEGIN_MARKER + "\n" + text + END_MARKER, text


def split_prompt(prompt):
    lines = prompt.splitlines(keepends=True)
    begins = []
    ends = []
    for index, line in enumerate(lines):
        stripped = line.rstrip("\r\n").strip()
        if stripped == BEGIN_MARKER:
            begins.append(index)
        elif stripped == END_MARKER:
            ends.append(index)
    if len(begins) > 1:
        fail("config prompt contains more than one begin marker")
    if len(ends) > 1:
        fail("config prompt contains more than one end marker")
    if begins and not ends:
        fail("config prompt has a begin marker without an end marker")
    if ends and not begins:
        fail("config prompt has an end marker without a begin marker")
    if begins and ends:
        if ends[0] < begins[0]:
            fail("config prompt end marker appears before its begin marker")
        begin = begins[0]
        end = ends[0]
        return {
            "has_block": True,
            "before": "".join(lines[:begin]),
            "block": "".join(lines[begin : end + 1]),
            "inner": "".join(lines[begin + 1 : end]),
            "after": "".join(lines[end + 1 :]),
        }
    return {
        "has_block": False,
        "before": prompt,
        "block": "",
        "inner": None,
        "after": "",
    }


def load_config(path):
    if not Path(path).exists():
        fail("config not found: %s (start Paseo once, it creates this file; or pass --home)" % path)
    data = load_json_file(path, "config")
    if not isinstance(data, dict):
        fail("config must be a JSON object: %s" % path)
    if "daemon" in data and not isinstance(data["daemon"], dict):
        fail("config key daemon must be an object: %s" % path)
    daemon = data.get("daemon", {})
    if "appendSystemPrompt" in daemon and not isinstance(
        daemon["appendSystemPrompt"], str
    ):
        fail("config key daemon.appendSystemPrompt must be a string")
    if "agentProfiles" in daemon:
        profiles = daemon["agentProfiles"]
        if not isinstance(profiles, list):
            fail("config key daemon.agentProfiles must be a list")
        for index, profile in enumerate(profiles):
            if not isinstance(profile, dict):
                fail("config entry daemon.agentProfiles[%d] is not an object" % index)
    return data


def load_manifest(flow_dir, required=False):
    path = flow_dir / MANIFEST_NAME
    if not path.exists():
        if required:
            fail("no install manifest found: %s" % path)
        return None
    data = load_json_file(path, "install manifest")
    if not isinstance(data, dict):
        fail("install manifest must be a JSON object: %s" % path)
    version = data.get("version")
    if (
        not isinstance(version, int)
        or isinstance(version, bool)
        or version not in (LEGACY_MANIFEST_VERSION, MANIFEST_VERSION)
    ):
        fail("install manifest has an unsupported version: %s" % path)

    def require(key, valid, expected):
        if key not in data:
            fail("install manifest is missing key '%s': %s" % (key, path))
        if not valid(data[key]):
            fail("install manifest key '%s' must be %s: %s" % (key, expected, path))

    def is_int(value):
        return isinstance(value, int) and not isinstance(value, bool)

    def is_bool(value):
        return isinstance(value, bool)

    def is_str(value):
        return isinstance(value, str)

    def is_list(value):
        return isinstance(value, list)

    def is_str_list(value):
        return isinstance(value, list) and all(isinstance(item, str) for item in value)

    def is_outside_prompt(value):
        return value is None or (
            isinstance(value, dict)
            and isinstance(value.get("before"), str)
            and isinstance(value.get("after"), str)
        )

    def is_record_map(value):
        return isinstance(value, dict) and all(
            isinstance(record, dict) for record in value.values()
        )

    def is_hooks(value):
        if not isinstance(value, dict):
            return False
        files = value.get("files")
        if not isinstance(files, list):
            return False
        for item in files:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                return False
        settings = value.get("claude_settings")
        if settings is None:
            return True
        return (
            isinstance(settings, dict)
            and isinstance(settings.get("path"), str)
            and isinstance(settings.get("entry_added"), bool)
        )

    def is_nonempty_str(value):
        return is_str(value) and value != ""

    def is_selected_hooks(value):
        return isinstance(value, list) and all(
            isinstance(item, str) and item in HOOK_SPECS for item in value
        )

    def is_path_list(value):
        return is_str_list(value) and all(os.path.isabs(item) for item in value)

    require("context_cap", lambda v: is_int(v) and v > 0, "a positive integer")
    require("backup", is_str, "a string")
    require("flow_dir", is_str, "a string")
    require("prompt_key_existed", is_bool, "a boolean")
    require("profiles_key_existed", is_bool, "a boolean")
    require("daemon_key_existed", is_bool, "a boolean")
    require("installed_separator", is_bool, "a boolean")
    require("previous_prompt_outside", is_outside_prompt, "null or an object")
    require("profile_notes", is_record_map, "an object of records")
    require("profile_system_prompts", is_record_map, "an object of records")
    require("created_profiles", is_str_list, "a list of strings")
    require("flow_files", is_str_list, "a list of strings")
    require("hooks", is_hooks, "a hooks object")
    new_fields = (
        ("backup_dir", is_nonempty_str, "a non-empty string"),
        ("user_home", is_nonempty_str, "a non-empty string"),
        ("selected_hooks", is_selected_hooks, "a list of known hook names"),
        ("installed_outside", is_outside_prompt, "null or an object"),
    )
    if version == MANIFEST_VERSION:
        for key, valid, expected in new_fields:
            require(key, valid, expected)
    else:
        for key, valid, expected in new_fields:
            if key in data:
                require(key, valid, expected)
    if "backup_mounts" in data:  # an earlier install has none
        require("backup_mounts", is_path_list, "a list of absolute paths")
    return data


# ---------------------------------------------------------------------------
# Profiles


def match_roles(profiles, roles):
    role_ids = {role["id"] for role in roles}
    matched = {}
    taken = set()
    for role in roles:
        for index, profile in enumerate(profiles):
            if isinstance(profile, dict) and profile.get("id") == role["id"]:
                matched[role["id"]] = index
                taken.add(index)
                break
    for role in roles:
        if role["id"] in matched:
            continue
        wanted = role["name"].casefold()
        for index, profile in enumerate(profiles):
            if index in taken or not isinstance(profile, dict):
                continue
            profile_id = profile.get("id")
            if isinstance(profile_id, str) and profile_id in role_ids:
                continue
            name = profile.get("name")
            if isinstance(name, str) and name.casefold() == wanted:
                matched[role["id"]] = index
                taken.add(index)
                break
    return matched


def pick_model(models, role):
    for key in (role["id"], role["tier"], "default"):
        if key in models:
            return models[key]
    return None


def merge_profiles(
    existing, roles, models, drop_prompts, old_notes, old_sys, old_created
):
    profiles = copy.deepcopy(existing)
    matched = match_roles(profiles, roles)
    notes_records = {}
    sys_records = {}
    created = []
    needs_model = []
    statuses = []
    old_created_set = set(old_created)
    for role in roles:
        index = matched.get(role["id"])
        if index is not None:
            profile = profiles[index]
            before = copy.deepcopy(profile)
            key = profile.get("id")
            if not isinstance(key, str) or not key:
                key = role["id"]
            if (
                key not in old_notes
                and key not in old_created_set
                and key not in notes_records
            ):
                notes_records[key] = {
                    "had": "notes" in profile,
                    "value": copy.deepcopy(profile.get("notes"))
                    if "notes" in profile
                    else None,
                }
            profile["notes"] = role["notes"]
            if drop_prompts and "systemPrompt" in profile:
                if (
                    key not in old_sys
                    and key not in old_created_set
                    and key not in sys_records
                ):
                    sys_records[key] = {
                        "had": True,
                        "value": copy.deepcopy(profile["systemPrompt"]),
                    }
                del profile["systemPrompt"]
            if profile != before:
                statuses.append((role["id"], "updated"))
            else:
                statuses.append((role["id"], "kept"))
        else:
            entry = pick_model(models, role)
            if entry is None:
                needs_model.append(role["id"])
                statuses.append((role["id"], "needs a model"))
                continue
            profile = {
                "id": role["id"],
                "name": role["name"],
                "icon": role["icon"],
                "color": role["color"],
                "notes": role["notes"],
            }
            for field in MODEL_FIELDS:
                if field in entry:
                    profile[field] = copy.deepcopy(entry[field])
            profiles.append(profile)
            created.append(role["id"])
            statuses.append((role["id"], "created"))
    return {
        "profiles": profiles,
        "notes_records": notes_records,
        "sys_records": sys_records,
        "created": created,
        "needs_model": needs_model,
        "statuses": statuses,
    }


# ---------------------------------------------------------------------------
# Flow files and hooks


def plan_flow_files(flow_dir, backup_dir, context_cap):
    md_sources = [FLOW_SRC / "lead.md"]
    playbooks_dir = FLOW_SRC / "playbooks"
    if playbooks_dir.is_dir():
        md_sources.extend(sorted(playbooks_dir.glob("*.md")))
    ops = []
    for source in md_sources:
        if not source.is_file():
            fail("flow template not found: %s" % source)
        text = read_text(source, "flow template")
        rendered = render_template(
            text, flow_dir, backup_dir, context_cap, source.relative_to(FLOW_SRC)
        )
        target = flow_dir / source.relative_to(FLOW_SRC)
        ops.append(
            {
                "path": target,
                "data": rendered.encode("utf-8"),
                "new_mode": 0o644,
                "label": str(source.relative_to(FLOW_SRC)),
            }
        )
    for name in FLOW_TOOLS:
        data = read_bytes(FLOW_SRC / "bin" / name, "flow tool")
        if name == "safe-backup":
            # the inside of a Python string: a quote or backslash in the path stays text
            value = json.dumps(str(backup_dir), ensure_ascii=False)[1:-1]
            data = data.replace(b"{{BACKUP_DIR}}", value.encode("utf-8"))
        ops.append(
            {
                "path": flow_dir / "bin" / name,
                "data": data,
                "new_mode": 0o755,
                "label": "bin/" + name,
            }
        )
    for op in ops:
        target = op["path"]
        if target.exists() and target.is_dir():
            fail("flow file target is a directory: %s" % target)
        if target.exists():
            op["exists"] = True
            op["current"] = read_bytes(target, "installed flow file")
            op["changed"] = op["current"] != op["data"]
        else:
            op["exists"] = False
            op["current"] = None
            op["changed"] = True
    return ops


def shell_single_quote(value):
    return "'" + str(value).replace("'", "'\\''") + "'"


def command_hook_paths(command, basename):
    escaped = re.escape(basename)
    pattern = re.compile(
        r"'([^']*" + escaped + r"[^']*)'"
        r'|"([^"]*' + escaped + r'[^"]*)"'
        r"|([^\s'\";|&()]*" + escaped + r"[^\s'\";|&()]*)"
    )
    paths = []
    for match in pattern.finditer(command):
        value = match.group(1) or match.group(2) or match.group(3)
        if value:
            paths.append(value)
    return paths


def entry_hook_paths(entry, basename):
    if not isinstance(entry, dict):
        return []
    commands = []
    command = entry.get("command")
    if isinstance(command, str):
        commands.append(command)
    hooks = entry.get("hooks")
    if isinstance(hooks, list):
        for item in hooks:
            if isinstance(item, dict):
                command = item.get("command")
                if isinstance(command, str):
                    commands.append(command)
    paths = []
    for command in commands:
        paths.extend(command_hook_paths(command, basename))
    return paths


def entry_has_command(entry, command):
    if not isinstance(entry, dict):
        return False
    if entry.get("command") == command:
        return True
    hooks = entry.get("hooks")
    if isinstance(hooks, list):
        for item in hooks:
            if isinstance(item, dict) and item.get("command") == command:
                return True
    return False


def plan_hooks(selected, user_home, old_hooks):
    old_hooks = old_hooks if isinstance(old_hooks, dict) else {}
    old_files = old_hooks.get("files")
    old_entries = []
    if isinstance(old_files, list):
        for item in old_files:
            if isinstance(item, dict) and isinstance(item.get("path"), str):
                old_entries.append(item)
    manifest_files = []
    seen_paths = set()
    for item in old_entries:
        if item["path"] not in seen_paths:
            seen_paths.add(item["path"])
            manifest_files.append({"path": item["path"], "hook": item.get("hook")})

    file_ops = []
    for hook in with_helpers(selected):
        rel_source, rel_target, new_mode = FILE_SPECS[hook]
        source = REPO_ROOT / rel_source
        data = read_bytes(source, "hook source")
        target = user_home / rel_target
        if target.exists() and target.is_dir():
            fail("hook target is a directory: %s" % target)
        exists = target.exists()
        current = read_bytes(target, "installed hook file") if exists else None
        current_mode = stat.S_IMODE(target.stat().st_mode) if exists else None
        content_changed = (not exists) or current != data
        mode_changed = hook == "claude" and exists and current_mode != new_mode
        changed = content_changed or mode_changed
        if hook == "claude":
            desired_mode = new_mode
        else:
            desired_mode = current_mode if exists else new_mode
        file_ops.append(
            {
                "hook": hook,
                "path": target,
                "data": data,
                "mode": desired_mode,
                "exists": exists,
                "content_changed": content_changed,
                "changed": changed,
            }
        )
        if str(target) not in seen_paths:
            seen_paths.add(str(target))
            manifest_files.append({"path": str(target), "hook": hook})

    settings_info = None
    claude_record = (
        old_hooks.get("claude_settings")
        if isinstance(old_hooks.get("claude_settings"), dict)
        else None
    )
    if "claude" in selected:
        settings_path = user_home / ".claude" / "settings.json"
        if settings_path.exists() and settings_path.is_dir():
            fail("claude settings path is a directory: %s" % settings_path)
        existed = settings_path.exists()
        settings_obj = load_json_file(settings_path, "claude settings", default={})
        if not isinstance(settings_obj, dict):
            fail("claude settings must be a JSON object: %s" % settings_path)
        new_settings = copy.deepcopy(settings_obj)
        hooks_obj = new_settings.get("hooks")
        if hooks_obj is None:
            hooks_obj = {}
            new_settings["hooks"] = hooks_obj
        elif not isinstance(hooks_obj, dict):
            fail("claude settings key hooks must be an object: %s" % settings_path)
        pre_list = hooks_obj.get("PreToolUse")
        if pre_list is None:
            pre_list = []
            hooks_obj["PreToolUse"] = pre_list
        elif not isinstance(pre_list, list):
            fail(
                "claude settings key hooks.PreToolUse must be a list: %s"
                % settings_path
            )
        target_hook = user_home / HOOK_SPECS["claude"][1]
        target_resolved = target_hook.resolve()
        own_command = (
            'if [ -n "$PASEO_AGENT_ID" ]; then python3 '
            + shell_single_quote(target_hook)
            + "; fi"
        )
        # an exact match first: a quoted apostrophe cannot be read back as a path
        found = any(entry_has_command(entry, own_command) for entry in pre_list)
        other_path_found = False
        for entry in pre_list:
            for raw_path in entry_hook_paths(entry, CLAUDE_HOOK_BASENAME):
                try:
                    same_path = Path(raw_path).expanduser().resolve() == target_resolved
                except (OSError, RuntimeError):
                    same_path = False
                if same_path:
                    found = True
                else:
                    other_path_found = True
        added_entry = False
        other_path_note = False
        command = None
        if not found:
            command = own_command
            pre_list.append(
                {
                    "matcher": CLAUDE_MATCHER,
                    "hooks": [{"type": "command", "command": command}],
                }
            )
            added_entry = True
            other_path_note = other_path_found
        changed = (not existed) or new_settings != settings_obj
        settings_info = {
            "path": settings_path,
            "data": new_settings,
            "existed": existed,
            "changed": changed,
            "added_entry": added_entry,
            "other_path_note": other_path_note,
            "command": command,
        }
        if added_entry:
            claude_record = {
                "path": str(settings_path),
                "entry_added": True,
                "command": command,
            }
        elif claude_record and claude_record.get("entry_added"):
            claude_record = dict(claude_record)
        else:
            claude_record = {
                "path": str(settings_path),
                "entry_added": False,
                "command": None,
            }

    return {
        "file_ops": file_ops,
        "settings": settings_info,
        "manifest": {"files": manifest_files, "claude_settings": claude_record},
    }


# ---------------------------------------------------------------------------
# Command line paths


def parse_hooks_option(value):
    if not value:
        return []
    names = []
    for part in value.split(","):
        name = part.strip()
        if not name:
            continue
        if name not in HOOK_SPECS:
            fail("unknown hook '%s' (expected claude, opencode or pi)" % name)
        if name not in names:
            names.append(name)
    return names


def read_keep_text(path):
    text = read_text(path, "keep-text file").rstrip("\r\n")
    for line in text.splitlines():
        if line.strip() in (BEGIN_MARKER, END_MARKER):
            fail("keep-text file contains a marker line: %s" % path)
    return text


def resolve_paths(args):
    if args.home:
        home = Path(args.home).expanduser().resolve()
    else:
        env_home = os.environ.get("PASEO_HOME")
        if env_home:
            home = Path(env_home).expanduser().resolve()
        else:
            home = (Path.home() / ".paseo").resolve()
    flow_dir = home / "flow"
    manifest = load_manifest(flow_dir)

    context_cap = args.context_cap
    if context_cap is None:
        if manifest is not None:
            context_cap = manifest["context_cap"]
        else:
            context_cap = DEFAULT_CONTEXT_CAP

    user_home_value = args.user_home
    if user_home_value is None and manifest is not None:
        user_home_value = manifest.get("user_home")
    if user_home_value:
        user_home = Path(user_home_value).expanduser()
    else:
        user_home = Path.home()
    if not user_home.is_absolute():
        fail("user home must be an absolute path: %s" % user_home)
    user_home = user_home.resolve()
    # uninstall must still work after that folder was removed
    if args.command != "uninstall" and not user_home.is_dir():
        fail("user home is not a directory: %s" % user_home)

    backup_value = args.backup_dir
    if backup_value is None and manifest is not None:
        backup_value = manifest.get("backup_dir")
    if not backup_value:
        backup_value = DEFAULT_BACKUP_DIR
    backup_dir = Path(backup_value).expanduser().resolve()

    if args.hooks is not None:
        selected_hooks = parse_hooks_option(args.hooks)
    elif manifest is not None and "selected_hooks" in manifest:
        selected_hooks = list(manifest["selected_hooks"])
    else:
        selected_hooks = []

    keep_text = None
    if args.keep_text is not None:
        if args.replace_prompt:
            fail("--keep-text cannot be combined with --replace-prompt")
        if args.command in ("plan", "apply"):
            keep_text = read_keep_text(args.keep_text)

    models_path = Path(args.models).expanduser().resolve() if args.models else None
    return {
        "home": home,
        "user_home": user_home,
        "backup_dir": backup_dir,
        "context_cap": context_cap,
        "selected_hooks": selected_hooks,
        "keep_text": keep_text,
        "models_path": models_path,
        "config_path": home / "config.json",
        "flow_dir": flow_dir,
        "manifest": manifest,
    }


# ---------------------------------------------------------------------------
# Apply / plan computation


def manifest_flow_paths(manifest, flow_dir):
    paths = []
    flow_list = manifest.get("flow_files")
    flow_root = flow_dir.resolve()
    if isinstance(flow_list, list):
        for raw in flow_list:
            if not isinstance(raw, str):
                continue
            candidate = Path(raw)
            try:
                candidate.resolve().relative_to(flow_root)
            except ValueError:
                fail(
                    "install manifest lists a flow file outside the flow directory: %s"
                    % raw
                )
            paths.append(candidate)
    return paths


def compute_apply(args, paths):
    context_cap = paths["context_cap"]
    if context_cap <= 0:
        fail("context cap must be a positive integer")
    home = paths["home"]
    user_home = paths["user_home"]
    backup_dir = paths["backup_dir"]
    flow_dir = paths["flow_dir"]
    config_path = paths["config_path"]
    selected_hooks = paths["selected_hooks"]
    keep_text = paths["keep_text"]

    config = load_config(config_path)
    roles = load_roles()
    models = load_models(paths["models_path"])
    old_manifest = load_manifest(flow_dir)
    if old_manifest is None:
        old_manifest = {}
    if flow_dir.exists() and not flow_dir.is_dir():
        fail("flow path is not a directory: %s" % flow_dir)
    backup_mounts = list(old_manifest.get("backup_mounts", []))
    backup_root_action = plan_backup_root(backup_dir, flow_dir=flow_dir, recorded=backup_mounts)
    mount = mount_of(backup_dir, is_mounted)
    if mount and mount not in backup_mounts:
        backup_mounts.append(mount)
    backup_renames, left_backups = plan_backup_renames(backup_dir, old_manifest.get("backup"), config_path)
    if "backup_mounts" in old_manifest:  # told on the first run with this key only
        left_backups = []

    daemon_old = config.get("daemon", {})
    old_prompt = daemon_old.get("appendSystemPrompt", "")
    old_profiles = daemon_old.get("agentProfiles", [])

    core_text = read_text(FLOW_SRC / "core.md", "flow template")
    rendered_core = render_template(
        core_text, flow_dir, backup_dir, context_cap, "core.md"
    )
    block, block_body = build_block(rendered_core)
    parsed = split_prompt(old_prompt)

    old_notes = old_manifest.get("profile_notes")
    if not isinstance(old_notes, dict):
        old_notes = {}
    old_sys = old_manifest.get("profile_system_prompts")
    if not isinstance(old_sys, dict):
        old_sys = {}
    old_created = old_manifest.get("created_profiles")
    if not isinstance(old_created, list):
        old_created = []

    previous_outside = old_manifest.get("previous_prompt_outside")
    installed_outside = old_manifest.get("installed_outside")
    if not isinstance(installed_outside, dict):
        installed_outside = None
    installed_separator = bool(old_manifest.get("installed_separator", False))
    replace_prompt_backup_note = False
    if args.replace_prompt or keep_text is not None:
        if parsed["has_block"]:
            dropped_before = parsed["before"]
            dropped_after = parsed["after"]
        else:
            dropped_before = old_prompt
            dropped_after = ""
        if installed_separator and dropped_before.endswith("\n"):
            dropped_before = dropped_before[:-1]
        dropped = {"before": dropped_before, "after": dropped_after}
        has_dropped = dropped_before != "" or dropped_after != ""
        if previous_outside is None:
            if has_dropped and dropped != installed_outside:
                previous_outside = dropped
        elif (
            has_dropped and previous_outside != dropped and dropped != installed_outside
        ):
            replace_prompt_backup_note = True
        if args.replace_prompt:
            new_prompt = block
            new_separator = False
            installed_outside = None
        else:
            separator = "\n" if keep_text and not keep_text.endswith("\n") else ""
            new_prompt = keep_text + separator + block
            new_separator = bool(separator)
            installed_outside = {"before": keep_text, "after": ""}
    else:
        if parsed["has_block"]:
            new_prompt = parsed["before"] + block + parsed["after"]
            new_separator = installed_separator
        else:
            separator = "\n" if (old_prompt and not old_prompt.endswith("\n")) else ""
            new_prompt = old_prompt + separator + block
            new_separator = installed_separator or bool(separator)

    merged = merge_profiles(
        old_profiles,
        roles,
        models,
        args.drop_profile_prompts,
        old_notes,
        old_sys,
        old_created,
    )

    new_config = copy.deepcopy(config)
    if "daemon" not in new_config:
        new_config["daemon"] = {}
    daemon_new = new_config["daemon"]
    daemon_new["appendSystemPrompt"] = new_prompt
    if merged["profiles"] != old_profiles or (
        "agentProfiles" not in daemon_new and merged["profiles"]
    ):
        daemon_new["agentProfiles"] = merged["profiles"]

    prompt_key_existed = old_manifest.get("prompt_key_existed")
    if not isinstance(prompt_key_existed, bool):
        prompt_key_existed = "appendSystemPrompt" in daemon_old
    profiles_key_existed = old_manifest.get("profiles_key_existed")
    if not isinstance(profiles_key_existed, bool):
        profiles_key_existed = "agentProfiles" in daemon_old
    daemon_key_existed = old_manifest.get("daemon_key_existed")
    if not isinstance(daemon_key_existed, bool):
        daemon_key_existed = "daemon" in config

    profile_notes = copy.deepcopy(old_notes)
    profile_notes.update(merged["notes_records"])
    profile_sys = copy.deepcopy(old_sys)
    profile_sys.update(merged["sys_records"])
    created_profiles = list(old_created)
    for profile_id in merged["created"]:
        if profile_id not in created_profiles:
            created_profiles.append(profile_id)

    flow_ops = plan_flow_files(flow_dir, backup_dir, context_cap)
    new_flow_targets = {op["path"].resolve() for op in flow_ops}
    flow_removals = []
    seen_removals = set()
    for candidate in manifest_flow_paths(old_manifest, flow_dir):
        resolved = candidate.resolve()
        if resolved in new_flow_targets or resolved in seen_removals:
            continue
        seen_removals.add(resolved)
        if candidate.is_dir():
            fail("flow file path is a directory: %s" % candidate)
        flow_removals.append(candidate)
    hooks_plan = plan_hooks(selected_hooks, user_home, old_manifest.get("hooks"))

    new_manifest = {
        "version": MANIFEST_VERSION,
        "context_cap": context_cap,
        "backup_dir": str(backup_dir),
        "backup": old_manifest.get("backup"),
        "backup_mounts": backup_mounts,
        "user_home": str(user_home),
        "flow_dir": str(flow_dir),
        "prompt_key_existed": prompt_key_existed,
        "profiles_key_existed": profiles_key_existed,
        "daemon_key_existed": daemon_key_existed,
        "installed_separator": new_separator,
        "previous_prompt_outside": previous_outside,
        "installed_outside": installed_outside,
        "profile_notes": profile_notes,
        "profile_system_prompts": profile_sys,
        "created_profiles": created_profiles,
        "flow_files": [str(op["path"]) for op in flow_ops],
        "selected_hooks": list(selected_hooks),
        "hooks": hooks_plan["manifest"],
    }

    manifest_path = flow_dir / MANIFEST_NAME
    manifest_changed = (not manifest_path.exists()) or old_manifest != new_manifest
    config_changed = new_config != config
    flow_changed = any(op["changed"] for op in flow_ops)
    flow_removed = bool(flow_removals)
    hook_file_ops = [op for op in hooks_plan["file_ops"] if op["changed"]]
    settings_info = hooks_plan["settings"]
    settings_changed = bool(settings_info and settings_info["changed"])
    hooks_changed = bool(hook_file_ops) or settings_changed
    changed = (
        config_changed
        or flow_changed
        or flow_removed
        or hooks_changed
        or manifest_changed
        or backup_root_action is not None
        or bool(backup_renames)
    )

    return {
        "home": home,
        "user_home": user_home,
        "backup_dir": backup_dir,
        "backup_root_action": backup_root_action,
        "backup_renames": backup_renames,
        "left_backups": left_backups,
        "config_path": config_path,
        "flow_dir": flow_dir,
        "manifest_path": manifest_path,
        "old_config": config,
        "new_config": new_config,
        "config_changed": config_changed,
        "prompt_changed": new_prompt != old_prompt,
        "block_body": block_body,
        "profile_statuses": merged["statuses"],
        "flow_ops": flow_ops,
        "flow_changed": flow_changed,
        "flow_removals": flow_removals,
        "hook_file_ops": hook_file_ops,
        "settings_info": settings_info,
        "settings_changed": settings_changed,
        "old_manifest": old_manifest,
        "new_manifest": new_manifest,
        "manifest_changed": manifest_changed,
        "replace_prompt_backup_note": replace_prompt_backup_note,
        "changed": changed,
        "args": args,
    }


def config_key_changes(state):
    keys = []
    old = state["old_config"].get("daemon", {})
    new = state["new_config"].get("daemon", {})
    if old.get("appendSystemPrompt") != new.get("appendSystemPrompt"):
        keys.append("daemon.appendSystemPrompt")
    if old.get("agentProfiles") != new.get("agentProfiles"):
        keys.append("daemon.agentProfiles")
    return keys


def root_line(state):
    return describe_backup_root(
        state["backup_dir"], state["backup_root_action"], state["old_manifest"].get("backup")
    )


def describe_state(state):
    lines = []
    lines.append("home: %s" % state["home"])
    lines.append("config: %s" % state["config_path"])
    if state["backup_root_action"]:
        lines.append(root_line(state))
    for rename in state["backup_renames"]:
        lines.append("earlier backup %s: rename to %s" % rename)
    if state["left_backups"]:
        lines.append(describe_left_backups(state["backup_dir"], state["left_backups"]))
    key_changes = config_key_changes(state)
    if key_changes:
        lines.append("config keys: %s" % ", ".join(key_changes))
    else:
        lines.append("config keys: unchanged")
    if state["prompt_changed"]:
        lines.append(
            "prompt daemon.appendSystemPrompt: update (%d byte block)"
            % len(state["block_body"].encode("utf-8"))
        )
    else:
        lines.append("prompt daemon.appendSystemPrompt: unchanged")
    lines.append("profiles daemon.agentProfiles:")
    for profile_id, status in state["profile_statuses"]:
        lines.append("  %s: %s" % (profile_id, status))
    for op in state["flow_ops"]:
        action = "update" if op["changed"] else "kept"
        lines.append(
            "flow file %s: %s (%d bytes)" % (op["path"], action, len(op["data"]))
        )
    for path in state["flow_removals"]:
        lines.append("flow file %s: remove" % path)
    for op in state["hook_file_ops"]:
        lines.append(
            "hook %s: update %s (mode %o)" % (op["hook"], op["path"], op["mode"])
        )
    settings_info = state["settings_info"]
    if settings_info and settings_info["changed"]:
        action = "add PreToolUse entry" if settings_info["added_entry"] else "update"
        if settings_info.get("other_path_note"):
            action += (
                " (an existing entry for %s points to another path)"
                % CLAUDE_HOOK_BASENAME
            )
        lines.append("claude settings %s: %s" % (settings_info["path"], action))
    if state.get("replace_prompt_backup_note"):
        lines.append(
            "note: --replace-prompt dropped text newer than the text saved for "
            "uninstall; the newer text is only in the backup"
        )
    if not state["hook_file_ops"] and not state["settings_changed"]:
        lines.append("hooks: unchanged")
    if state["manifest_changed"]:
        lines.append("manifest %s: update" % state["manifest_path"])
    else:
        lines.append("manifest %s: unchanged" % state["manifest_path"])
    return lines


def run_plan(args, paths):
    state = compute_apply(args, paths)
    for line in describe_state(state):
        print(line)
    print("status: no changes" if not state["changed"] else "status: changes pending")
    return 0


def state_backup_sources(state):
    sources = [state["config_path"]]
    if state["flow_dir"].exists():
        sources.append(state["flow_dir"])
    for op in state["hook_file_ops"]:
        if op["exists"]:
            sources.append(op["path"])
    settings_info = state["settings_info"]
    if state["settings_changed"] and settings_info and settings_info["existed"]:
        sources.append(settings_info["path"])
    return sources


def run_apply(args, paths):
    state = compute_apply(args, paths)
    if not state["changed"]:
        print("no changes: config, flow files, hooks and manifest are up to date")
        return 0

    if state["backup_root_action"]:  # before the first backup puts a folder in it
        make_backup_root(state["backup_dir"], state["backup_root_action"])
    for rename in state["backup_renames"]:
        rename_backup(rename)
    backup_path = backup_sources(state["backup_dir"], state_backup_sources(state))
    state["new_manifest"]["backup"] = str(backup_path)
    print("backup: %s" % backup_path)

    config_path = state["config_path"]
    if state["config_changed"]:
        mode = path_mode(config_path, 0o644)
        atomic_write_json(config_path, state["new_config"], mode=mode)
        print("wrote config: %s" % config_path)

    for op in state["flow_ops"]:
        if not op["changed"]:
            continue
        mode = path_mode(op["path"], op["new_mode"]) if op["exists"] else op["new_mode"]
        atomic_write_bytes(op["path"], op["data"], mode=mode)
        print("wrote flow file: %s (%d bytes)" % (op["path"], len(op["data"])))

    for path in state["flow_removals"]:
        if path.is_dir():
            fail("flow file path is a directory: %s" % path)
        if path.exists():
            try:
                path.unlink()
            except OSError as exc:
                fail("cannot remove flow file %s: %s" % (path, exc.strerror or exc))
            print("removed flow file: %s" % path)

    for op in state["hook_file_ops"]:
        atomic_write_bytes(op["path"], op["data"], mode=op["mode"])
        print("wrote hook file: %s (mode %o)" % (op["path"], op["mode"]))

    settings_info = state["settings_info"]
    if state["settings_changed"] and settings_info:
        mode = (
            path_mode(settings_info["path"], 0o644)
            if settings_info["existed"]
            else 0o644
        )
        atomic_write_json(settings_info["path"], settings_info["data"], mode=mode)
        print("wrote claude settings: %s" % settings_info["path"])

    manifest_path = state["manifest_path"]
    manifest_mode = path_mode(manifest_path, 0o644) if manifest_path.exists() else 0o644
    atomic_write_json(manifest_path, state["new_manifest"], mode=manifest_mode)
    print("wrote manifest: %s" % manifest_path)

    for line in describe_state(state):
        print(line)
    print("status: applied")
    reload_paseo(state["home"], args.no_reload)
    return 0


def reload_paseo(home, no_reload):
    if no_reload:
        return
    command = ["paseo", "reload", "--home", str(home)]
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
        )
    except FileNotFoundError:
        sys.stderr.write(
            "warning: 'paseo' not found; run manually: paseo reload --home %s\n" % home
        )
        return
    except (OSError, subprocess.TimeoutExpired) as exc:
        sys.stderr.write(
            "warning: reload failed (%s); run manually: paseo reload --home %s\n"
            % (exc.__class__.__name__, home)
        )
        return
    if result.returncode != 0:
        sys.stderr.write(
            "warning: reload exited %d; run manually: paseo reload --home %s\n"
            % (result.returncode, home)
        )
    else:
        print("reloaded: paseo reload --home %s" % home)


# ---------------------------------------------------------------------------
# Verify


def verify_hook_target(hook, target):
    rel_source, _rel_target, new_mode = FILE_SPECS[hook]
    expected = read_bytes(REPO_ROOT / rel_source, "hook source")
    target = Path(target)
    if not target.exists() or target.is_dir():
        print("hook file %s: missing" % target)
        return False
    current = read_bytes(target, "installed hook file")
    mode = stat.S_IMODE(target.stat().st_mode)
    if current == expected and (hook != "claude" or mode == new_mode):
        print("hook file %s: ok (%d bytes)" % (target, len(expected)))
        return True
    print("hook file %s: mismatch (expected %d bytes)" % (target, len(expected)))
    return False


def verify_manifest_hooks(manifest, user_home):
    hooks_manifest = manifest.get("hooks") if isinstance(manifest, dict) else None
    files_list = (
        hooks_manifest.get("files") if isinstance(hooks_manifest, dict) else None
    )
    if not isinstance(files_list, list):
        return True
    ok = True
    targets = {
        (user_home / spec[1]).resolve(): hook for hook, spec in FILE_SPECS.items()
    }
    for item in files_list:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            continue
        target = Path(item["path"])
        hook = item.get("hook")
        if hook not in FILE_SPECS:
            hook = targets.get(target.resolve())
        if hook is None:
            print("hook file %s: mismatch (unknown hook)" % target)
            ok = False
            continue
        if not verify_hook_target(hook, target):
            ok = False
    return ok


def run_verify(args, paths):
    context_cap = paths["context_cap"]
    if context_cap <= 0:
        fail("context cap must be a positive integer")
    backup_dir = paths["backup_dir"]
    flow_dir = paths["flow_dir"]
    config_path = paths["config_path"]
    user_home = paths["user_home"]
    models = load_models(paths["models_path"])
    config = load_config(config_path)
    manifest = load_manifest(flow_dir)
    roles = load_roles()
    daemon = config.get("daemon", {})
    profiles = daemon.get("agentProfiles", [])
    prompt = daemon.get("appendSystemPrompt", "")

    ok = True
    core_text = read_text(FLOW_SRC / "core.md", "flow template")
    rendered_core = render_template(
        core_text, flow_dir, backup_dir, context_cap, "core.md"
    )
    _block, block_body = build_block(rendered_core)

    parsed = None
    try:
        parsed = split_prompt(prompt)
    except InstallError as exc:
        print("prompt block: mismatch (%s)" % exc)
        ok = False
    if parsed is not None:
        if parsed["has_block"] and parsed["inner"] == block_body:
            print("prompt block: ok (%d bytes)" % len(parsed["inner"].encode("utf-8")))
        else:
            found = len(parsed["inner"].encode("utf-8")) if parsed["has_block"] else 0
            print(
                "prompt block: mismatch (expected %d bytes, found %d bytes)"
                % (len(block_body.encode("utf-8")), found)
            )
            ok = False

    flow_ops = plan_flow_files(flow_dir, backup_dir, context_cap)
    for op in flow_ops:
        target = op["path"]
        if op["exists"] and not op["changed"]:
            print("flow file %s: ok (%d bytes)" % (target, len(op["data"])))
        elif not op["exists"]:
            print("flow file %s: missing" % target)
            ok = False
        else:
            print(
                "flow file %s: mismatch (expected %d bytes)" % (target, len(op["data"]))
            )
            ok = False

    if args.hooks is None:
        if manifest is not None and not verify_manifest_hooks(manifest, user_home):
            ok = False
    else:
        for hook in with_helpers(paths["selected_hooks"]):
            target = user_home / FILE_SPECS[hook][1]
            if not verify_hook_target(hook, target):
                ok = False

    created = []
    if manifest is not None and isinstance(manifest.get("created_profiles"), list):
        created = manifest["created_profiles"]
    matched_roles = match_roles(profiles, roles)
    for role in roles:
        index = matched_roles.get(role["id"])
        if index is not None:
            profile = profiles[index]
            if profile.get("notes") == role["notes"]:
                print("profile %s notes: ok" % role["id"])
            else:
                print("profile %s notes: mismatch" % role["id"])
                ok = False
        else:
            expected = role["id"] in created or pick_model(models, role) is not None
            if expected:
                print("profile %s notes: missing" % role["id"])
                ok = False
            else:
                print("profile %s notes: not installed (needs a model)" % role["id"])

    tokens = 0
    if parsed is not None and parsed["has_block"] and parsed["inner"] is not None:
        tokens = len(parsed["inner"]) // 4
    print("token estimate: %d (block characters / 4)" % tokens)
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# Uninstall


def run_uninstall(args, paths):
    config_path = paths["config_path"]
    flow_dir = paths["flow_dir"]
    backup_dir = paths["backup_dir"]
    config = load_config(config_path)
    manifest = load_manifest(flow_dir, required=True)

    daemon_old = config.get("daemon", {})
    new_config = copy.deepcopy(config)
    daemon_new = new_config.get("daemon")

    # Prompt
    prompt = daemon_old.get("appendSystemPrompt", "")
    parsed = split_prompt(prompt)
    if parsed["has_block"]:
        before = parsed["before"]
        after = parsed["after"]
        if manifest.get("installed_separator") and before.endswith("\n"):
            before = before[:-1]
        prompt_without = before + after
    else:
        prompt_without = prompt
    installed_outside = manifest.get("installed_outside")
    if isinstance(installed_outside, dict):
        installed_text = str(installed_outside.get("before") or "") + str(
            installed_outside.get("after") or ""
        )
        if prompt_without == installed_text:
            prompt_without = ""
    previous_outside = manifest.get("previous_prompt_outside")
    if isinstance(previous_outside, dict):
        restored_prompt = (
            str(previous_outside.get("before") or "")
            + prompt_without
            + str(previous_outside.get("after") or "")
        )
    else:
        restored_prompt = prompt_without
    prompt_key_existed = manifest.get("prompt_key_existed")
    if not isinstance(prompt_key_existed, bool):
        prompt_key_existed = True
    if restored_prompt == "" and not prompt_key_existed:
        if daemon_new is not None:
            daemon_new.pop("appendSystemPrompt", None)
    else:
        if daemon_new is None:
            daemon_new = {}
            new_config["daemon"] = daemon_new
        daemon_new["appendSystemPrompt"] = restored_prompt

    # Profiles
    old_profiles = daemon_old.get("agentProfiles", [])
    if "agentProfiles" in daemon_old or old_profiles:
        profiles = copy.deepcopy(old_profiles)
        created = manifest.get("created_profiles")
        created_set = set(created) if isinstance(created, list) else set()
        profiles = [
            p
            for p in profiles
            if not (isinstance(p, dict) and p.get("id") in created_set)
        ]
        notes_map = manifest.get("profile_notes")
        if isinstance(notes_map, dict):
            for key, record in notes_map.items():
                if not isinstance(record, dict):
                    continue
                for profile in profiles:
                    if isinstance(profile, dict) and profile.get("id") == key:
                        if record.get("had"):
                            profile["notes"] = copy.deepcopy(record.get("value"))
                        else:
                            profile.pop("notes", None)
                        break
        sys_map = manifest.get("profile_system_prompts")
        if isinstance(sys_map, dict):
            for key, record in sys_map.items():
                if not isinstance(record, dict):
                    continue
                for profile in profiles:
                    if isinstance(profile, dict) and profile.get("id") == key:
                        if record.get("had") and "systemPrompt" not in profile:
                            profile["systemPrompt"] = copy.deepcopy(record.get("value"))
                        break
        if profiles != old_profiles:
            if daemon_new is None:
                daemon_new = {}
                new_config["daemon"] = daemon_new
            if profiles == [] and not manifest.get("profiles_key_existed", True):
                daemon_new.pop("agentProfiles", None)
            else:
                daemon_new["agentProfiles"] = profiles

    if (
        daemon_new is not None
        and daemon_new == {}
        and not manifest.get("daemon_key_existed", True)
    ):
        new_config.pop("daemon", None)
        daemon_new = None

    config_changed = new_config != config

    # Hooks
    hooks_manifest = (
        manifest.get("hooks") if isinstance(manifest.get("hooks"), dict) else {}
    )
    hook_remove = []
    allowed_hook_paths = {
        (paths["user_home"] / spec[1]).resolve() for spec in FILE_SPECS.values()
    }
    files_list = hooks_manifest.get("files")
    if isinstance(files_list, list):
        for item in files_list:
            if isinstance(item, dict) and isinstance(item.get("path"), str):
                hook_path = Path(item["path"])
                if hook_path.resolve() not in allowed_hook_paths:
                    fail(
                        "install manifest lists a hook file outside the hook targets: %s"
                        % item["path"]
                    )
                hook_remove.append(hook_path)
    settings_remove = None
    cs = hooks_manifest.get("claude_settings")
    if (
        isinstance(cs, dict)
        and cs.get("entry_added")
        and isinstance(cs.get("command"), str)
    ):
        settings_path = Path(cs.get("path", ""))
        if settings_path.is_file():
            settings_obj = load_json_file(settings_path, "claude settings")
            if not isinstance(settings_obj, dict):
                fail("claude settings must be a JSON object: %s" % settings_path)
            new_settings = copy.deepcopy(settings_obj)
            hooks_obj = new_settings.get("hooks")
            pre_list = (
                hooks_obj.get("PreToolUse") if isinstance(hooks_obj, dict) else None
            )
            if isinstance(pre_list, list):
                filtered = [
                    entry
                    for entry in pre_list
                    if not entry_has_command(entry, cs["command"])
                ]
                if len(filtered) != len(pre_list):
                    hooks_obj["PreToolUse"] = filtered
                    settings_remove = {
                        "path": settings_path,
                        "data": new_settings,
                        "existed": True,
                        "changed": new_settings != settings_obj,
                    }

    # Flow files to remove
    flow_remove = manifest_flow_paths(manifest, flow_dir)
    manifest_path = flow_dir / MANIFEST_NAME

    for path in hook_remove:
        if path.is_dir():
            fail("hook path is a directory: %s" % path)
    for path in flow_remove:
        if path.is_dir():
            fail("flow file path is a directory: %s" % path)

    backup_sources_list = [config_path]
    if flow_dir.exists():
        backup_sources_list.append(flow_dir)
    for path in hook_remove:
        if path.is_file():
            backup_sources_list.append(path)
    if settings_remove and settings_remove["changed"]:
        backup_sources_list.append(settings_remove["path"])

    backup_path = backup_sources(backup_dir, backup_sources_list)
    print("backup: %s" % backup_path)

    if config_changed:
        mode = path_mode(config_path, 0o644)
        atomic_write_json(config_path, new_config, mode=mode)
        print("wrote config: %s" % config_path)

    if settings_remove and settings_remove["changed"]:
        mode = path_mode(settings_remove["path"], 0o644)
        atomic_write_json(settings_remove["path"], settings_remove["data"], mode=mode)
        print("updated claude settings: %s" % settings_remove["path"])

    for path in hook_remove:
        if path.is_dir():
            fail("hook path is a directory: %s" % path)
        if path.exists():
            try:
                path.unlink()
            except OSError as exc:
                fail("cannot remove hook file %s: %s" % (path, exc.strerror or exc))
            print("removed hook file: %s" % path)

    for path in flow_remove:
        if path.is_dir():
            fail("flow file path is a directory: %s" % path)
        if path.exists():
            try:
                path.unlink()
            except OSError as exc:
                fail("cannot remove flow file %s: %s" % (path, exc.strerror or exc))
            print("removed flow file: %s" % path)

    if manifest_path.exists():
        try:
            manifest_path.unlink()
        except OSError as exc:
            fail(
                "cannot remove install manifest %s: %s"
                % (manifest_path, exc.strerror or exc)
            )
        print("removed manifest: %s" % manifest_path)

    # Remove now-empty directories that the install created or filled.
    for directory in [flow_dir / "playbooks", flow_dir / "bin", flow_dir]:
        try:
            if directory.is_dir() and not any(directory.iterdir()):
                directory.rmdir()
        except OSError:
            pass

    print("status: uninstalled")
    reload_paseo(paths["home"], args.no_reload)
    return 0


# ---------------------------------------------------------------------------
# Entry point


def build_parser():
    parser = argparse.ArgumentParser(
        description=(
            "Install the paseo-agent-flow prompt flow into a Paseo host config. "
            "Options not given on the command line reuse the install manifest "
            "when one exists."
        )
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="plan",
        choices=("plan", "apply", "full", "verify", "uninstall"),
        help="action to run (default: plan); full installs everything the author runs",
    )
    parser.add_argument(
        "--home", default=None, help="Paseo home (default: $PASEO_HOME or ~/.paseo)"
    )
    parser.add_argument(
        "--user-home",
        default=None,
        help="user home used for hook paths (default: manifest value, else ~)",
    )
    parser.add_argument(
        "--models", default=None, help="JSON file with model entries for new profiles"
    )
    parser.add_argument(
        "--context-cap",
        type=int,
        default=None,
        help=(
            "context cap in tokens (default: manifest value, else %d)"
            % DEFAULT_CONTEXT_CAP
        ),
    )
    parser.add_argument(
        "--backup-dir",
        default=None,
        help=("backup root (default: manifest value, else %s)" % DEFAULT_BACKUP_DIR),
    )
    parser.add_argument(
        "--replace-prompt",
        action="store_true",
        help="drop prompt text outside the markers and save it for uninstall",
    )
    parser.add_argument(
        "--keep-text",
        metavar="FILE",
        default=None,
        help=(
            "replace prompt text outside the markers with the UTF-8 text in FILE, "
            "trailing newlines stripped, and save the original for uninstall; "
            "cannot be combined with --replace-prompt"
        ),
    )
    parser.add_argument(
        "--drop-profile-prompts",
        action="store_true",
        help="remove systemPrompt from matched profiles",
    )
    parser.add_argument(
        "--hooks",
        default=None,
        help=(
            "comma list of hooks to select: claude,opencode,pi "
            "(default: manifest selection, else none; verify checks the "
            "manifest hook files when omitted)"
        ),
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="full: show the changes, write nothing"
    )
    parser.add_argument(
        "--replace-models",
        action="store_true",
        help="full: also set the models of role profiles that already exist",
    )
    parser.add_argument(
        "--no-reload", action="store_true", help="skip paseo reload after apply"
    )
    return parser


def main(argv):
    import full  # it uses this module, so not at the top

    parser = build_parser()
    args = parser.parse_args(argv)
    if args.dry_run and args.command != "full":
        parser.error("--dry-run works with full only")  # ignoring it would do the real thing
    try:
        if args.command == "full":
            full.defaults(args)
        paths = resolve_paths(args)
        if args.command == "full":
            return full.run(args, paths)
        if args.command == "plan":
            return run_plan(args, paths)
        if args.command == "apply":
            return run_apply(args, paths)
        if args.command == "verify":
            return max(run_verify(args, paths), full.verify(paths))
        if args.command == "uninstall":
            prepare_uninstall_backup(paths)
            full.uninstall(paths)
            return run_uninstall(args, paths)
        fail("unknown command: %s" % args.command)
    except InstallError as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.modules["install"] = sys.modules["__main__"]
    sys.exit(main(sys.argv[1:]))
