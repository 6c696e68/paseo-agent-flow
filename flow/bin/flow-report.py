#!/usr/bin/env python3
"""Token report of one Paseo Lead and its children. Read-only.

  flow-report.py <lead-id or prefix> [--until 2026-12-31T18:14:05Z] [--json]
  flow-report.py --all [--since 2026-12-28]      one line per Claude Lead

Claude agents are counted from their transcripts. opencode and pi agents only have the totals Paseo shows,
so they are listed apart, and --until does not cut them. A pi child also shows its requests, those that failed, and the
pictures it opened with their size: each picture stays in its session and goes out again with every later request. Reviews are counted per reviewer: its first verdict, then
every defect verdict. `?` means its last message had no status, so Lead did not get the packet.
Rounds are counted per ticket: the reviewers whose titles name the same goal, code and screen apart, with the
blockers of each verdict in order. "not falling" marks a round that had as many blockers as the one before, or more.
"no room" counts the times `heavy` sent a command of a child away (exit 75).
"""

import argparse
import collections
import glob
import json
import os
import re
import sqlite3
import sys

HOME = os.path.expanduser("~")
PASEO = os.environ.get("PASEO_HOME") or os.path.join(HOME, ".paseo")


def agents():
    """Paseo keeps agents in paseo.db since 2027-01-01, before that one JSON file each."""
    out = {}
    db = os.path.join(PASEO, "paseo.db")
    if os.path.exists(db):
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        try:
            for (record,) in con.execute("SELECT record_json FROM agents"):
                d = json.loads(record)
                out[d["id"]] = d
        except sqlite3.OperationalError as error:
            if "no such" not in str(error):
                raise
        finally:
            con.close()
    if out:
        return out
    for f in glob.glob(os.path.join(PASEO, "agents", "*", "*.json")):
        try:
            with open(f) as h:
                d = json.load(h)
            out[d["id"]] = d
        except (ValueError, KeyError, OSError):
            continue
    return out


def parent(a):
    return (a.get("labels") or {}).get("paseo.parent-agent-id")


def role(a):
    m = re.match(r"\s*(peer-strong|peer|reviewer-strict|reviewer-ui|reviewer|scout-analyze|scout|researcher|secretary)\b",
                 a.get("title") or "", re.I)
    if m and not (m.group(1).lower() == "reviewer" and re.match(r"\s*reviewer[ -]ui\b", a.get("title") or "", re.I)):
        return m.group(1).lower()
    p = transcript(a)  # a title such as "Fix 1: ..." names no role, the packet does
    named = None
    if p:
        with open(p) as h:
            named = re.search(r"role: *([a-z-]+)", h.read(200000))
    if named:
        return named.group(1)
    return "reviewer-ui" if m else "other"  # "Reviewer UI: ..." and no packet to read (a pi child): the title decides


def transcript(a):
    # runtimeInfo loses the id while a turn starts; persistence keeps it
    sid = (a.get("runtimeInfo") or {}).get("sessionId") or (a.get("persistence") or {}).get("sessionId")
    if not sid or not str(a.get("provider", "")).startswith("claude"):
        return None
    hits = glob.glob(os.path.join(HOME, ".claude", "projects", "*", glob.escape(sid) + ".jsonl"))
    return hits[0] if hits else None


def text_of(c):
    if isinstance(c, str):
        return c
    return " ".join(b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")


NOTICE = re.compile(r"Agent ([0-9a-f-]{36}) \(.*?<agent-response>(.*?)</agent-response>", re.S)


KEYS = ("role|accept|goal|in|out|files|design|refs|constraints|run|review|status|changed|check|"
        "blockers|evidence|remaining|unknowns")
# A heading may carry words of its own: "evidence (by reading the diff):", "blockers still open:", "**blockers**"
KEY = re.compile(r"^\W{0,3}(?:(%s)\W{0,3}(?:\(.*?\)\W{0,3})?:|(blockers)[ ,][^:|]{1,60}:|(%s)\W*(?:\([^|]*\)\W*)?$)(.*)$" % (KEYS, KEYS), re.I)
NONE = re.compile(r"\W*(none|không|no blockers?)\b(?! of)", re.I)


def mark(line):
    """The kind of list item a line opens: numbered, bullet or none."""
    m = re.match(r"\s*(?:(\d+[.)])|[-*•])\s", line)
    return None if not m else "number" if m.group(1) else "bullet"


def blockers(body):
    """Blockers in the blockers block of a packet; `none`, also with a remark or a list of closed ones under it, is no blocker.

    The first blocker sets the shape of the list: a line of another kind is its proof, and so is a line set deeper without
    ` | ` fields. Any heading after the first blocker ends the block, also one the packet format does not know.
    """
    n, inside, base, kind, loose = 0, False, None, None, False
    for line in body.splitlines():
        m = KEY.match(line)
        if m:
            inside = (m.group(1) or m.group(2) or m.group(3)).lower() == "blockers"
            line = m.group(4).strip()
            base = None
        if inside and base is None and NONE.match(line):
            inside = False
        if not inside or not re.search(r"\w", line) or re.fullmatch(r"\W*(none|no|nothing|n/a|0)\W*", line, re.I):
            continue
        indent = len(line) - len(line.lstrip())
        if base is None:
            if m and line.endswith(":"):
                continue  # "blockers: two, both in CSS:" introduces the list
            base, kind, loose = indent, mark(line), bool(m) and not mark(line)
        elif loose and mark(line):
            base, kind, loose = indent, mark(line), False  # the first stood on the key line, the list goes on below it
        elif not mark(line) and indent <= base and re.search(r":\s*$|^\s*\*\*[^*]+\*\*\W*$", line):
            inside = False
            continue
        elif (indent > base and " | " not in line) or (indent <= base and mark(line) != kind):
            continue
        n += 1
    return n


def ticket(a):
    """The goal a reviewer's title names, so that a recheck by a new reviewer joins its ticket."""
    t = re.sub(r"^\s*[\w-]+\s*:", "", a.get("title") or "")
    t = re.sub(r"\(.*?\)|\b(?:fix(?:es)?|fix round|round|re-?check|re-?review)\b\s*\d*", " ", t, flags=re.I)
    return " ".join(t.lower().split()) or "?"


STOP = {"and", "the", "of", "a", "an", "on", "in", "for", "vs", "with", "to"}


def words(name):
    return {w for w in re.findall(r"[a-z0-9]+", name.lower()) if w not in STOP}


def keys_for(tickets, kind, name, again):
    """Where a verdict goes. A recheck whose title words its ticket differently ("login, today" after "login and today"),
    or that covers several tickets at once, joins every open ticket of its kind that shares at least half of the shorter title's words."""
    key = "%s | %s" % (kind, name)
    if key in tickets or not again:
        return [key]
    mine = words(name)
    hits = []
    for k, seq in tickets.items():
        theirs = words(k.split(" | ", 1)[1])
        if k.startswith(kind + " | ") and seq[-1][0] == "defect" and 2 * len(mine & theirs) >= min(len(mine), len(theirs)) > 0:
            hits.append(k)
    return hits or [key]


def add_notices(t, notices, seen):
    """One message can carry several notices, and one notice can be stored twice."""
    for aid, body in NOTICE.findall(t):
        if (aid, body) in seen:
            continue
        seen.add((aid, body))
        s = re.search(r"^\W*status\W*:\W*(\w+)", body, re.M | re.I)
        notices.append((aid, s.group(1).lower() if s else "?", blockers(body)))


def read(path, until=None):
    """Requests are deduplicated by message id: one reply spans several transcript lines."""
    trig, reqs, compactions, notices, goal, seen = "", {}, 0, [], False, set()
    with open(path) as h:
        for line in h:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("isVirtual"):
                continue
            ts = d.get("timestamp") or ""
            if until and ts and ts > until:
                continue
            m = d.get("message") or {}
            c = m.get("content")
            if d.get("type") == "user":
                t = text_of(c)
                if d.get("isCompactSummary"):
                    compactions += 1
                if t:
                    trig = "stop" if "hook feedback" in t[:200].lower() else "other"
                    goal = goal or bool(re.search(r"<command-name>/goal</command-name>", t))
                    add_notices(t, notices, seen)
            elif d.get("type") == "attachment":  # a notice that arrived in the middle of a turn
                a = d.get("attachment") or {}
                if a.get("type") == "queued_command":
                    add_notices(text_of(a.get("prompt")), notices, seen)
            elif d.get("type") == "assistant" and m.get("usage") and m.get("id"):
                e = reqs.setdefault(m["id"], {"trig": trig, "tool": False})
                e["u"] = m["usage"]
                e["tool"] = e["tool"] or any(isinstance(b, dict) and b.get("type") == "tool_use" for b in c or [])
    r = collections.Counter(requests=0, cache_read=0, cache_write=0, output=0, max_context=0, idle_turns=0, idle_cache_read=0,
                            advisor_calls=0, advisor_in=0, advisor_out=0)
    for e in reqs.values():
        u = e["u"]
        cr, cw = u.get("cache_read_input_tokens") or 0, u.get("cache_creation_input_tokens") or 0
        ctx = cr + cw + (u.get("input_tokens") or 0)
        if not ctx:
            continue
        r["requests"] += 1
        r["cache_read"] += cr
        r["cache_write"] += cw
        r["output"] += u.get("output_tokens") or 0
        r["max_context"] = max(r["max_context"], ctx)
        for it in u.get("iterations") or []:  # an advisor call is billed apart: the usage of its request leaves it out
            if isinstance(it, dict) and it.get("type") == "advisor_message":
                r["advisor_calls"] += 1
                r["advisor_in"] += sum(it.get(f) or 0 for f in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                r["advisor_out"] += it.get("output_tokens") or 0
        if e["trig"] == "stop" and not e["tool"]:
            r["idle_turns"] += 1
            r["idle_cache_read"] += cr
    r = dict(r)
    r.update(compactions=compactions, goal=goal)
    return r, notices


RUN = re.compile(r"(\d+) pass, (\d+) fail, (\d+) script, (\d+) not run, (\d+) s \|")
SILENT = re.compile(r"\| fail \| (?:False|None|0)?(?::| *$)", re.M)


def browser(path, until=None):
    """ui-check runs in a transcript, each tool result once: runs, runs with a fail or script row, seconds,
    and failing rows of an eval that give no reason (each of them costs the author another run)."""
    r, seen = collections.Counter(runs=0, failed=0, seconds=0, silent=0), set()
    with open(path) as h:
        for line in h:
            if '"tool_result"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if until and (d.get("timestamp") or "") > until:
                continue
            for b in (d.get("message") or {}).get("content") or []:
                if not isinstance(b, dict) or b.get("type") != "tool_result" or b.get("tool_use_id") in seen:
                    continue
                seen.add(b.get("tool_use_id"))
                text = text_of(b.get("content"))
                for run in RUN.finditer(text):
                    r["runs"] += 1
                    r["failed"] += bool(int(run[2]) or int(run[3]))
                    r["seconds"] += int(run[5])
                r["silent"] += len(SILENT.findall(text))
    return r


def pi_transcript(a):
    sid = (a.get("persistence") or {}).get("sessionId") or (a.get("runtimeInfo") or {}).get("sessionId")
    if not sid or a.get("provider") != "pi":
        return None
    hits = glob.glob(os.path.join(HOME, ".pi", "agent", "sessions", "*", "*_" + glob.escape(sid) + ".jsonl"))
    return hits[0] if hits else None


def pi_session(path, until=None):
    """A pi session: its requests, those that failed, the pictures it opened and their size as sent."""
    r = collections.Counter(requests=0, failed=0, pictures=0, bytes=0)
    with open(path) as h:
        for line in h:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            m = d.get("message") if isinstance(d, dict) else None
            if not isinstance(m, dict) or (until and (d.get("timestamp") or "") > until):
                continue
            if m.get("role") == "assistant":
                r["requests"] += 1
                r["failed"] += m.get("stopReason") == "error"
            for b in m.get("content") if isinstance(m.get("content"), list) else []:
                if isinstance(b, dict) and b.get("type") == "image":
                    r["pictures"] += 1
                    r["bytes"] += len(b.get("data") or "")
    return r


def pi_words(r):
    if not r:
        return ""
    words = "%d requests" % r["requests"] + (", %d failed" % r["failed"] if r["failed"] else "")
    return words + ("; %d pictures, %.1f MB" % (r["pictures"], r["bytes"] / 1e6) if r["pictures"] else "")


def metric(a, label):
    return next((x.get("value") for x in a.get("sessionMetrics") or [] if x.get("label") == label), None)


def minutes(a):
    from datetime import datetime
    f = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))
    try:
        return round((f(a["updatedAt"]) - f(a["createdAt"])).total_seconds() / 60, 1)
    except (KeyError, ValueError):
        return None


def recheck(a):
    """A new reviewer that judges a fix round is no first review. The title may not say so, its packet does."""
    if re.search(r"\bfix(?:es)? ?\d|\bfix round|\bre-?check|\bre-?review", a.get("title") or "", re.I):
        return True
    p = transcript(a)
    if not p:
        return False
    with open(p) as h:
        for line in h:
            d = json.loads(line)
            if d.get("type") == "user" and not d.get("isMeta"):
                text = json.dumps(d.get("message"), ensure_ascii=False)
                return bool(re.search(r"goal: (?:fix round|re-?check)|old blockers|judge only the(?:se)? (?:old )?blockers", text, re.I))
    return False


def report(lead, all_agents, until):
    path = transcript(lead)
    if not path:
        return None
    r, notices = read(path, until)
    kids = [a for a in all_agents.values() if parent(a) == lead["id"] and not (until and a["createdAt"] > until)]
    by, other, rounds, first, no_room = {}, [], collections.Counter(), {}, 0
    for a in kids:
        p = transcript(a)
        if p:
            k = read(p, until)[0]
            with open(p) as h:
                no_room += sum("heavy: no room after" in line and '"tool_result"' in line for line in h)
            b = by.setdefault(role(a), collections.Counter())
            b["agents"] += 1
            for f in ("requests", "cache_read", "cache_write", "output", "advisor_calls", "advisor_in", "advisor_out"):
                b[f] += k[f]
            b.update(browser(p, until))
            b["max_context"] = max(b["max_context"], k["max_context"])
        else:
            p = pi_transcript(a)
            other.append({"role": role(a), "title": a.get("title"), "tokens": metric(a, "Tokens"), "minutes": minutes(a),
                          "status": a.get("lastStatus"), "pi": dict(pi_session(p, until)) if p else None})
    known = {a["id"]: a for a in kids}
    tickets = {}
    for aid, status, found in notices:
        a = known.get(aid)
        if a and role(a) in ("reviewer", "reviewer-strict", "reviewer-ui"):
            first.setdefault(aid, (role(a), status, a.get("title") or "", recheck(a)))
            rounds[aid] += status == "defect"
            if status in ("done", "defect"):
                kind = "screen" if role(a) == "reviewer-ui" else "code"
                for key in keys_for(tickets, kind, ticket(a), first[aid][3]):
                    tickets.setdefault(key, []).append((status, found))
    return {"id": lead["id"], "title": lead.get("title"), "created": lead["createdAt"], "until": until, "lead": r,
            "claude_children": {k: dict(v) for k, v in by.items()}, "other_children": other,
            "defects": dict(rounds), "first_verdict": first, "no_room": no_room, "tickets": tickets}


def advisor_line(r):
    return "Advisor: %d calls, %dK tokens in at the full price, %dK out; not in the numbers above" % (
        r["advisor_calls"], r["advisor_in"] // 1000, r["advisor_out"] // 1000)


def pct(a, b):
    return "%.0f%%" % (100 * a / b) if b else "-"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("lead", nargs="?")
    ap.add_argument("--until", help="UTC time, 2026-12-31T18:14:05Z")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--since", default="2026-12-28")
    ap.add_argument("--json", action="store_true")
    o = ap.parse_args()
    if o.until and not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", o.until):
        ap.error("--until must look like 2026-12-31T18:14:05Z")
    ags = agents()
    if o.all:
        ids = {parent(a) for a in ags.values()} - {None}
        leads = sorted((ags[i] for i in ids if i in ags and ags[i]["createdAt"] >= o.since), key=lambda a: a["createdAt"])
    elif o.lead:
        leads = [a for i, a in ags.items() if i.startswith(o.lead)]
        if len(leads) != 1:
            sys.exit("%d agents match %r" % (len(leads), o.lead))
    else:
        ap.error("give a lead id or --all")
    reps = [x for x in (report(a, ags, o.until) for a in leads) if x]
    if not reps:
        sys.exit("no Claude transcript found")
    if o.json:
        print(json.dumps(reps, ensure_ascii=False, indent=1))
        return
    if o.all:
        print("created     lead     goal  req  max ctx  cache read  idle turns  idle   compact  defects  title")
        for x in reps:
            r = x["lead"]
            print("%s  %s  %-4s %4d  %6dK  %9.1fM  %10d  %-5s  %7d  %7d  %s" % (
                x["created"][:10], x["id"][:7], "yes" if r["goal"] else "no", r["requests"], r["max_context"] // 1000,
                r["cache_read"] / 1e6, r["idle_turns"], pct(r["idle_cache_read"], r["cache_read"]), r["compactions"],
                sum(x["defects"].values()), (x["title"] or "")[:40].replace("\n", " ")))
        return
    x = reps[0]
    r = x["lead"]
    print("%s  %s%s" % (x["id"][:7], (x["title"] or "")[:70], "  (until %s)" % o.until if o.until else ""))
    print("Lead: %d requests, max context %d, cache read %.1fM, cache write %.2fM, output %dK, compactions %d" % (
        r["requests"], r["max_context"], r["cache_read"] / 1e6, r["cache_write"] / 1e6, r["output"] // 1000, r["compactions"]))
    print("Idle: %d turns, %s of cache read, /goal %s" % (r["idle_turns"], pct(r["idle_cache_read"], r["cache_read"]), "used" if r["goal"] else "not used"))
    if r["advisor_calls"]:
        print(advisor_line(r))
    print("\nClaude children")
    for k, b in sorted(x["claude_children"].items()):
        print("  %-16s %3d agents  %4d req  cache read %6.1fM  write %5.2fM  output %4dK  max context %d%s" % (
            k, b["agents"], b["requests"], b["cache_read"] / 1e6, b["cache_write"] / 1e6, b["output"] // 1000, b["max_context"],
            "  browser runs %d, failed %d" % (b["runs"], b["failed"]) if b["runs"] else ""))
        if b["advisor_calls"]:
            print("    " + advisor_line(b))
    runs = collections.Counter()
    for b in x["claude_children"].values():
        runs.update({f: b[f] for f in ("runs", "failed", "seconds", "silent")})
    print("Browser runs: %d, failed %d, %d minutes; failing rows without a reason: %d" % (runs["runs"], runs["failed"], runs["seconds"] // 60, runs["silent"]))
    print("\nOther children (Paseo totals, not cut by --until)")
    for c in x["other_children"]:
        print("  %-12s %6s min  %-22s %s%s%s" % (c["role"], c["minutes"], c["tokens"] or "-", (c["title"] or "")[:60],
                                               " | " + pi_words(c["pi"]) if c["pi"] else "", " | still running" if c["status"] == "running" else ""))
    held = [c["pi"] for c in x["other_children"] if c["pi"] and c["pi"]["pictures"]]
    if held:
        print("Pictures held by pi children: %d in %d agents, most %.1f MB in one; failed requests of those agents: %d" % (
            sum(h["pictures"] for h in held), len(held), max(h["bytes"] for h in held) / 1e6, sum(h["failed"] for h in held)))
    print("\nReview: role | first verdict | defect verdicts | title")
    for aid, (kind, status, title, again) in x["first_verdict"].items():
        print("  %-16s %-8s %d  %s%s" % (kind, status, x["defects"][aid], "(recheck) " if again else "", title[:60]))
    for ui in (False, True):
        seen = [s for k, s, _, again in x["first_verdict"].values() if (k == "reviewer-ui") == ui and not again]
        print("%s reviews passed at once: %d of %d" % ("Screen" if ui else "Code", seen.count("done"), len(seen)))
    print("\nRounds per ticket: kind | goal | verdicts with their blockers, in order")
    stuck = 0
    for name, seq in x["tickets"].items():
        defects = [n for s, n in seq if s == "defect"]
        flat = any(b >= a > 0 for a, b in zip(defects, defects[1:]))
        stuck += flat
        print("  %-50s %s%s" % (name[:50], ", ".join("%s %d" % v for v in seq), "  <- not falling" if flat else ""))
    closed = [seq for seq in x["tickets"].values() if seq[-1][0] == "done"]
    print("Tickets closed: %d of %d; in one round: %d; most rounds: %d; blockers not falling: %d" % (
        len(closed), len(x["tickets"]), sum(len(q) == 1 for q in closed), max([len(q) for q in x["tickets"].values()] or [0]), stuck))
    print("Packets without a status: %d; no room: %d" % (sum(s == "?" for _, s, _, _ in x["first_verdict"].values()), x["no_room"]))


if __name__ == "__main__":
    main()
