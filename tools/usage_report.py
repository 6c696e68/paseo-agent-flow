#!/usr/bin/env python3
"""Token usage report from the local paseo-stats log.

Reads <home>/plugin-data/paseo-stats/events.jsonl and <home>/agents/*/*.json.
Prints aggregates only: never a title, an agent id or a path from the log.
"""

import argparse
import collections
import glob
import json
import os
import re
import statistics
import sys

WEIGHTS = {"i": 1.0, "r": 0.1, "w": 1.25, "o": 5.0}
KNOWN_ROLES = (
    "scout-analyze",
    "scout",
    "reviewer-strict",
    "reviewer-ui",
    "reviewer",
    "peer-strong",
    "peer",
    "researcher",
    "secretary",
)
ROLES_LONGEST_FIRST = tuple(sorted(KNOWN_ROLES, key=len, reverse=True))
CAPS = (100_000, 120_000, 150_000, 200_000)
HANDOFFS = (15_000, 30_000)
TOP_SHARES = (0.01, 0.05, 0.10, 0.20)


def _num(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def ctx(e):
    return _num(e.get("i")) + _num(e.get("r")) + _num(e.get("w"))


def input_cost(e):
    return (
        _num(e.get("i")) * WEIGHTS["i"]
        + _num(e.get("r")) * WEIGHTS["r"]
        + _num(e.get("w")) * WEIGHTS["w"]
    )


def cost(e):
    return input_cost(e) + _num(e.get("o")) * WEIGHTS["o"]


def p90(values):
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * 0.9))]


def load_records(home):
    records = {}
    for path in glob.glob(os.path.join(home, "agents", "*", "*.json")):
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        aid = d.get("id")
        if not aid:
            continue
        records[aid] = {
            "title": d.get("title") or "",
            "provider": d.get("provider"),
            "parent": (d.get("labels") or {}).get("paseo.parent-agent-id"),
        }
    return records


def load_events(home):
    path = os.path.join(home, "plugin-data", "paseo-stats", "events.jsonl")
    if not os.path.isfile(path):
        return None
    events = collections.defaultdict(list)
    order = 0
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except Exception:
                    continue
                if not isinstance(e, dict) or "t" not in e:
                    continue
                try:
                    e["t"] = float(e["t"])
                except (TypeError, ValueError):
                    continue
                if not e.get("a"):
                    continue
                order += 1
                events[e["a"]].append((e["t"], order, e))
    except OSError:
        return None
    return events


def role_of(record):
    """Return (role label, guessed flag). Sessions without a parent are lead."""
    if not record.get("parent"):
        return "lead", False
    low = (record.get("title") or "").strip().lower()
    for role in ROLES_LONGEST_FIRST:
        if low.startswith(role):
            rest = low[len(role) :]
            if not rest or not rest[0].isalnum():
                return role, False
    if re.search(r"review|judge|audit|verify", low):
        return "reviewer", True
    if re.search(r"scout|map|find|analy|trace|inventory|research", low):
        return "scout", True
    return "builder", True


def is_side_request(events, index, prev_main):
    """Under half the previous main context, with a return above 80% within 5 events."""
    if prev_main <= 0:
        return False
    if ctx(events[index]) >= 0.5 * prev_main:
        return False
    for nxt in events[index + 1 : index + 6]:
        if ctx(nxt) > 0.8 * prev_main:
            return True
    return False


def replay_session(events, cap, handoff):
    """Return [actual, simulated, cuts] for one session under a context cap."""
    actual = 0.0
    simulated = 0.0
    cuts = 0
    base = ctx(events[0])
    prev = base
    sim = base
    for n, e in enumerate(events):
        c = ctx(e)
        act = cost(e)
        actual += act
        if n > 0 and is_side_request(events, n, prev):
            # Side request: costs its actual price and does not move the simulated context.
            simulated += act
            continue
        if n > 0:
            if c >= prev:
                sim = max(base * 0.5, sim + (c - prev))
            else:
                sim = min(sim, c)
        prev = c
        sim = min(sim, c)  # never above the real context
        extra = 0.0
        if cap and sim > cap:
            extra = 0.1 * sim + 5 * 2000 + 1.25 * handoff + 0.1 * base
            sim = min(base + handoff, c)
            cuts += 1
        s = max(1.0, sim)
        simulated += input_cost(e) * (s / c) + _num(e.get("o")) * WEIGHTS["o"] + extra
    return actual, simulated, cuts


def savings_pct(actual, simulated):
    return 0.0 if actual <= 0 else 100.0 * (1.0 - simulated / actual)


def build_report(home, days):
    records = load_records(home)
    raw_events = load_events(home)
    if raw_events is None:
        return None
    all_times = [t for items in raw_events.values() for t, _, _ in items]
    cut = (max(all_times) - days * 86400e3) if all_times else float("inf")

    sessions = []
    total_requests = 0
    total_cost = 0.0
    role_stats = {}
    cache = collections.defaultdict(
        lambda: [0, 0.0, 0.0, 0.0]
    )  # req, ctx, read, input cost

    for aid, items in raw_events.items():
        record = records.get(aid)
        if not record:
            continue
        window = [
            e for t, _, e in sorted(items, key=lambda x: (x[0], x[1])) if t >= cut
        ]
        if not window:
            continue
        role, guessed = role_of(record)
        label = role + ("*" if guessed else "")
        g = role_stats.setdefault(
            label,
            {
                "sessions": 0,
                "requests": 0,
                "contexts": [],
                "cost": 0.0,
                "over_100k": 0.0,
                "over_150k": 0.0,
            },
        )
        g["sessions"] += 1
        session_cost = 0.0
        for e in window:
            c = ctx(e)
            q = cost(e)
            g["requests"] += 1
            g["contexts"].append(c)
            g["cost"] += q
            session_cost += q
            total_requests += 1
            total_cost += q
            if c > 100_000:
                g["over_100k"] += q
            if c > 150_000:
                g["over_150k"] += q
            m = cache[(record.get("provider") or "unknown", e.get("m") or "unknown")]
            m[0] += 1
            m[1] += c
            m[2] += _num(e.get("r"))
            m[3] += input_cost(e)
        sessions.append(
            {
                "parent": bool(record.get("parent")),
                "role": label,
                "cost": session_cost,
                "events": window,
            }
        )

    roles = []
    for label, g in role_stats.items():
        q = g["cost"]
        roles.append(
            {
                "role": label,
                "sessions": g["sessions"],
                "requests": g["requests"],
                "cost": q,
                "cost_share_pct": 0.0 if total_cost <= 0 else 100.0 * q / total_cost,
                "median_context": statistics.median(g["contexts"])
                if g["contexts"]
                else 0,
                "p90_context": p90(g["contexts"]),
                "over_100k_cost_share_pct": 0.0
                if q <= 0
                else 100.0 * g["over_100k"] / q,
                "over_150k_cost_share_pct": 0.0
                if q <= 0
                else 100.0 * g["over_150k"] / q,
            }
        )
    roles.sort(key=lambda r: -r["cost"])

    by_session = sorted((s["cost"] for s in sessions), reverse=True)
    n_sessions = len(by_session)
    top_shares = {}
    for share in TOP_SHARES:
        m = max(1, int(n_sessions * share)) if n_sessions else 0
        top_shares["%d" % round(share * 100)] = (
            0.0 if total_cost <= 0 else 100.0 * sum(by_session[:m]) / total_cost
        )

    cache_rows = []
    for (provider, model), m in cache.items():
        if m[0] <= 200:
            continue
        cache_rows.append(
            {
                "provider": provider,
                "model": model,
                "requests": m[0],
                "cache_hit_pct": 0.0 if m[1] <= 0 else 100.0 * m[2] / m[1],
                "input_cost": m[3],
            }
        )
    cache_rows.sort(key=lambda r: -r["input_cost"])

    replay = []
    for handoff in HANDOFFS:
        for cap in CAPS:
            total = {"actual": 0.0, "simulated": 0.0, "cuts": 0}
            groups = {
                "lead": {"actual": 0.0, "simulated": 0.0, "cuts": 0},
                "children": {"actual": 0.0, "simulated": 0.0, "cuts": 0},
            }
            for s in sessions:
                events = [e for e in s["events"] if ctx(e) > 0]
                if not events:
                    continue
                actual, simulated, cuts = replay_session(events, cap, handoff)
                bucket = groups["lead" if not s["parent"] else "children"]
                for target in (total, bucket):
                    target["actual"] += actual
                    target["simulated"] += simulated
                    target["cuts"] += cuts
            replay.append(
                {
                    "handoff": handoff,
                    "cap": cap,
                    "actual_cost": total["actual"],
                    "simulated_cost": total["simulated"],
                    "savings_pct": savings_pct(total["actual"], total["simulated"]),
                    "cuts": total["cuts"],
                    "groups": {
                        k: {
                            "savings_pct": savings_pct(v["actual"], v["simulated"]),
                            "cuts": v["cuts"],
                        }
                        for k, v in groups.items()
                    },
                }
            )

    return {
        "window_days": days,
        "sessions": n_sessions,
        "requests": total_requests,
        "total_weighted_cost": total_cost,
        "roles": roles,
        "top_sessions_cost_share_pct": top_shares,
        "cache": cache_rows,
        "replay": replay,
    }


def print_text(report):
    print(
        "window: last %d days | sessions %d | requests %d | total weighted cost %.0f"
        % (
            report["window_days"],
            report["sessions"],
            report["requests"],
            report["total_weighted_cost"],
        )
    )
    print(
        "%-16s %8s %8s %9s %9s %10s %8s %8s"
        % (
            "role",
            "sessions",
            "requests",
            "med_ctx",
            "p90_ctx",
            "cost_share",
            ">100k",
            ">150k",
        )
    )
    for r in report["roles"]:
        print(
            "%-16s %8d %8d %9.0f %9.0f %9.1f%% %7.1f%% %7.1f%%"
            % (
                r["role"],
                r["sessions"],
                r["requests"],
                r["median_context"],
                r["p90_context"],
                r["cost_share_pct"],
                r["over_100k_cost_share_pct"],
                r["over_150k_cost_share_pct"],
            )
        )
    shares = report["top_sessions_cost_share_pct"]
    print(
        "top sessions by cost share: "
        + " | ".join(
            "top %s%% = %.1f%%" % (k, shares[k]) for k in ("1", "5", "10", "20")
        )
    )
    print("cache hit rate by provider/model (over 200 requests):")
    if report["cache"]:
        for c in report["cache"]:
            print(
                "  %s/%s  requests %d  cache_hit %.1f%%"
                % (c["provider"], c["model"], c["requests"], c["cache_hit_pct"])
            )
    else:
        print("  none")
    print("context-cap replay (savings vs actual weighted tokens):")
    for row in report["replay"]:
        g = row["groups"]
        print(
            "  handoff %dk cap %dk: total %.1f%% (%d cuts) | lead %.1f%% (%d cuts) | "
            "children %.1f%% (%d cuts)"
            % (
                row["handoff"] // 1000,
                row["cap"] // 1000,
                row["savings_pct"],
                row["cuts"],
                g["lead"]["savings_pct"],
                g["lead"]["cuts"],
                g["children"]["savings_pct"],
                g["children"]["cuts"],
            )
        )


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Summarize local Paseo usage events by role and context cap."
    )
    parser.add_argument(
        "--home",
        default=os.path.join(os.path.expanduser("~"), ".paseo"),
        help="Paseo home directory (default: ~/.paseo)",
    )
    parser.add_argument(
        "--days", type=int, default=30, help="window in days (default: 30)"
    )
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of text"
    )
    args = parser.parse_args(argv)

    report = build_report(args.home, args.days)
    if report is None:
        print(
            "usage log not found: expected plugin-data/paseo-stats/events.jsonl under --home",
            file=sys.stderr,
        )
        return 1
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_text(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
