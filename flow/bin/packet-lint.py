#!/usr/bin/env python3
"""Lint a packet before a child is launched: the rules of lead.md section 2 that a machine can check.

    packet-lint.py FILE | -        lint one packet; exit 1 when it has an error, 2 when there is nothing to read
    packet-lint.py --corpus FILE   count the findings over a corpus.jsonl of real packets

A ticket that cannot be finished in one review costs a whole fix round; these checks cost nothing.
A packet may carry one line `lint: skip <reason>`; then nothing here blocks it.
Not wired into a hook: lab Leads write packets without errors from the rules of lead.md alone.
Used by flow/lab/packets.py to measure the packets a Lead sent.
"""
import collections
import json
import re
import sys

BUILDERS = ("peer", "peer-strong")
REVIEWERS = ("reviewer", "reviewer-strict", "reviewer-ui")
MAX_RULES = 12
MAX_FILES = 10
MAX_CASES = 4
KEY = re.compile(r"^([a-z]+):", re.M)
# Words that promise something for all inputs. Without a named case each review finds one more input.
ABSOLUTE = re.compile(
    r"\b(never|always|every|in all cases|all states|no state|any state|everywhere|exactly as before|"
    r"byte for byte|pixel for pixel)\b", re.I)
# Softer words of the same kind: worth a case, but they do not block.
SAME = re.compile(r"\b(as before|identical|unchanged|the same as)\b", re.I)
# A line that points at rules kept in a file (a shared rule file, the packet of the builder).
POINTER = re.compile(r"(^|\s)(~|\.{0,2}/)?[\w.-]+/[\w./-]+\.(md|txt|json)\b")
# One line that pulls in a whole list of rules.
BUNDLE = re.compile(
    r"(rules? of this ticket|all (its|their|the) rules|rules? \(?\d+ (to|through|-|–) \d+\)?|"
    r"every rule (of|in)|all rules (of|in))", re.I)
RULE_LIST = re.compile(r"\brules? ((?:\d+(?:, ?| and )?)+) of\b", re.I)
COMMAND = re.compile(r"`[^`]+`")
SKIP = re.compile(r"^lint: *skip\b(.*)$", re.M)


def block(text, key):
    """Lines under one packet key, up to the next key."""
    m = re.search(rf"^{key}:(.*?)(?=^[a-z]+:|\Z)", text, re.S | re.M)
    return [line.strip() for line in (m.group(1) if m else "").splitlines() if line.strip()]


def rules_of(lines):
    """Numbered rules of out: [(number, text)]. Lines that continue a rule are joined to it."""
    rules = []
    for line in lines:
        m = re.match(r"^\(?(\d+)[.):]? +(.*)$", line)
        if m:
            rules.append([m.group(1), m.group(2)])
        elif rules:
            rules[-1][1] += " " + line
        else:
            rules.append(["?", line])
    return rules


def lint(text):
    """Return (errors, warnings); each is a list of `code | what | how to fix`."""
    errors, warnings = [], []
    if SKIP.search(text):
        return errors, warnings
    role = (block(text, "role") or [""])[0].split()[0:1]
    role = role[0].lower() if role else ""
    if role not in BUILDERS + REVIEWERS:
        return errors, warnings
    keys = set(KEY.findall(text))

    accept = " ".join(block(text, "accept"))
    if not accept:
        errors.append("accept | no accept | one checkable sentence and its command in backticks")
    elif not COMMAND.search(accept) and role != "reviewer-ui":
        errors.append("accept | accept holds no command | add the command in backticks that shows it")

    rules = rules_of(block(text, "out"))
    if not rules and "blockers" in keys:
        rules = rules_of(block(text, "blockers"))  # a fix round: the blockers are its out
    if not rules:
        errors.append("out | no out | a numbered list, one rule a line that a check can settle")
    weight = 0
    for number, rule in rules:
        listed = RULE_LIST.search(rule)
        weight += len(re.findall(r"\d+", listed.group(1))) if listed else 1
        if POINTER.search(rule) and role in REVIEWERS:
            continue  # the rules are in a file the reviewer reads; nothing to judge here
        if number == "?":
            warnings.append(f"out | a line of out has no number: `{rule[:60]}` | number every rule")
            continue
        if BUNDLE.search(rule):
            errors.append(f"out {number} | one line pulls in a list of rules | name the numbers this ticket can break: `rules 3, 6, 13 of <file>`")
            continue
        if listed:
            continue
        cases = [c for c in rule.split(" | ")[1:] if c.strip()]
        word = ABSOLUTE.search(rule.split(" | ")[0])
        if not cases and word:
            errors.append(f"out {number} | `{word.group(0)}` without a case | add 1 to {MAX_CASES} cases, each an input and what must be seen, after ` | `")
        elif not cases and SAME.search(rule):
            warnings.append(f"out {number} | `{SAME.search(rule).group(0)}` without a case | name what is compared and with what")
        elif not cases:
            warnings.append(f"out {number} | no case | add an input and what must be seen after ` | `")
        elif len(cases) > MAX_CASES:
            warnings.append(f"out {number} | {len(cases)} cases | at most {MAX_CASES}; more is a second rule")
    if weight > MAX_RULES:
        errors.append(f"out | {weight} rules | at most {MAX_RULES}; more means two tickets")

    files = block(text, "files")
    if len(files) > MAX_FILES:
        errors.append(f"files | {len(files)} files | at most {MAX_FILES}; split the ticket")
    if role in BUILDERS:
        if not files:
            errors.append("files | a builder without files | name the paths it may edit, `path | why`")
        review = " ".join(block(text, "review"))
        if not re.search(r"\b(skip|full|strict)\b", review):
            errors.append("review | no review level | skip, full or strict, plus ui for a screen")
        elif "ui" in review.split() and "run" not in keys:
            errors.append("run | a ui ticket without run | the start command and the URL of the screen")
    if role in REVIEWERS and role != "reviewer-ui" and "changed" not in keys:
        warnings.append("changed | a reviewer without changed | the files of the diff, with its commit or range")
    if role == "reviewer-ui" and "run" not in keys:
        errors.append("run | reviewer-ui without run | the start command and the URL of the screen")
    return errors, warnings


def message(errors, warnings):
    lines = ["PACKET LINT: this packet cannot be finished in one review. Nothing was launched. Fix and launch again:"]
    lines += ["- " + e for e in errors]
    if warnings:
        lines.append("also worth fixing:")
        lines += ["- " + w for w in warnings[:6]]
    lines.append("If a finding is wrong for this ticket, add the line `lint: skip <reason>` to the packet.")
    return "\n".join(lines)


def corpus(path):
    total = collections.Counter()
    hit = collections.Counter()
    by_code = collections.Counter()
    samples = {}
    for line in open(path):
        r = json.loads(line)
        role = r.get("role")
        if role not in BUILDERS + REVIEWERS:
            continue
        total[role] += 1
        errors, warnings = lint("role: %s\n%s" % (role, r.get("packet") or "") if not (r.get("packet") or "").startswith("role:") else r["packet"])
        if errors:
            hit[role] += 1
        for e in errors:
            code = re.sub(r"\d+", "n", e.split(" | ")[1])[:50]
            by_code[code] += 1
            samples.setdefault(code, (r.get("title"), e[:160]))
    for role in total:
        print(f"{role:<16} packets {total[role]:>4} | with an error {hit[role]:>4} ({100 * hit[role] // total[role]}%)")
    for code, n in by_code.most_common(14):
        print(f"{n:>5} | {code} | e.g. {samples[code][0][:40]}: {samples[code][1]}")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--corpus":
        corpus(sys.argv[2])
        return 0
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    try:
        text = sys.stdin.read() if sys.argv[1] == "-" else open(sys.argv[1]).read()
    except (OSError, UnicodeDecodeError) as error:
        print(f"packet-lint: {sys.argv[1]} cannot be read: {error}", file=sys.stderr)
        return 2
    if not text.strip():
        print("packet-lint: the packet is empty", file=sys.stderr)
        return 2
    errors, warnings = lint(text)
    if errors or warnings:
        print(message(errors, warnings) if errors else "\n".join("- " + w for w in warnings))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
