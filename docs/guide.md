# Guide

English | [Tiếng Việt](guide.vi.md)

The prompts in [`flow/`](../flow) are the rules themselves. This page explains them and shows how to tune them.

## What each agent loads

| Agent | Loads | About |
|---|---|---|
| Any child | `core.md` | 3,000 tokens |
| Lead on a small job | `core.md` | 3,000 tokens |
| Lead with a team | `core.md` and `lead.md` | 7,800 tokens |
| Lead in a rare case | plus one playbook | 170 to 430 tokens each |

An agent knows what it is from its first message. If that starts with `role:` or `accept:`, it is a child. Otherwise it is the Lead. This works for every way of starting a session, also when no profile was used.

## Packets

The Lead sends a packet and gets one back. Same keys both ways, empty ones left out. Packets are in English: a ticket asks for work, a report answers, and a report starts with `status:`.

```text
role: peer
accept: an expired coupon is refused with a clear message. `npm test -- coupon`
goal: refuse expired coupons at checkout
out: expired and expiring-today cases are tested
files: src/coupon/validate.ts | the check; test/coupon.test.ts | the tests
design: compare in the shop's time zone; reuse isPast() from src/time.ts
refs: src/time.ts:12-30 | isPast()
constraints: do not change the price calculation
review: full
```

```text
status: done
changed: src/coupon/validate.ts; test/coupon.test.ts
check: `npm test -- coupon` -> 14 passed
unknowns: the API returns the end date without a time zone; read as shop time
```

| Status | Meaning |
|---|---|
| done | accept passed, own diff read |
| defect | from a reviewer: a written rule is broken, or there is a real bug |
| question | something only the Lead or the user can settle, with options and a default |
| handoff | the context is full; a new agent continues |
| blocked | cannot go on, with the error |

## Review levels

| Level | Used for | Checked by |
|---|---|---|
| skip | docs, copy, mechanical changes, or when accept alone proves the change | the Lead's own accept run |
| full | logic | Reviewer |
| strict | money, login, data, migrations, deploy, signing, protected paths | Peer-strong builds, Reviewer-strict judges |
| +ui | anything visible on a screen | Reviewer-ui opens the running app |

A reviewer may only block on a rule that was written down, or on a real bug. That keeps fix rounds short. After three rounds the Lead asks you.

A ticket on a risky area gets one more look before its first builder starts. A Reviewer-strict reads only the rules and the requirement, once per task, and looks for a sequence of events that follows every rule and still ends with money, access or data wrong. It costs about 60K tokens. Each blocker rewrites the rule it names, with a case; the check adds no ticket and no rule of its own.

What a reviewer sees beyond the ticket waits for a later ticket, it does not go back to the builder: a case the rules never named is a `new case`, a small visual difference is `polish`. Both are collected for one ticket over all screens of the pattern once the tickets of that pattern are closed.

## The context rule

Each request sends the whole conversation again. Cached text is cheap, but it is paid for on every request. That makes old context the largest cost.

When should a fresh agent replace a long one? It pays once for reading the relevant files again. After that, every request is cheaper. The table shows after how many further requests the fresh agent has paid off:

| Old context | 10k tokens to re-read | 20k | 30k |
|---|---|---|---|
| 80k | 5 | 10 | 20 |
| 120k | 3 | 5 | 7 |
| 150k | 2 | 3 | 5 |
| 200k | 1 | 2 | 3 |

So the flow does this:

- A new ticket gets a new builder. A builder is resumed only to fix defects or to get an answer.
- Before a resume the Lead asks Paseo for the size of that agent's context (`get_agent_status`). Above the limit, or when the agent has been idle for more than 50 minutes and its cache is gone, it starts a fresh agent with a handoff.
- The Lead writes down its state and compacts between tickets.

**Why not compact the builder instead?** Its ticket, the code and the diff are on disk, so a fresh agent reads the originals and not a summary. Compacting is also the more expensive way: in 58 compactions on OpenCode and 9 on pi, the whole context was read again without any cache. At 120,000 tokens that costs about as much as 12 requests of a fresh agent (an estimate from our log).

There is one exception. A builder in the middle of a ticket may know things that are written nowhere, for example which causes of a bug it has ruled out. The Lead may then compact it, once. It sends `/compact` and the next step as two messages, one right after the other. The agent compacts first and then goes on.

Both messages must use the default way of sending. With `activeTurnBehavior: "queue"` Paseo joins messages from an agent into one, and the next step disappears into the `/compact` command. Do not send `/compact` alone and wait either: pi gives no finish notice for it, so the Lead would wait forever. We tested this with Paseo 0.22.4 on Claude Code, Codex, OpenCode and pi. Claude Code reports twice: first with the old packet, then with the real answer.

## Proof before review

Builders show each numbered rule of their ticket with a test or a check, and break the riskiest rule once to see its test fail, on a copy that is restored afterwards. Every rule names its cases, one to four inputs with what must be seen; a `never` or `always` without cases is not a rule yet. Screens are driven in a real browser before a reviewer sees them. If several tickets follow one pattern, the first one is built and reviewed alone, and its defects become rules for the rest.

## Tools

Seven tools are in `flow/bin`; the Python ones explain themselves with `--help`. One is a safety net: before the first write in a workspace that holds data or env files the repo cannot regenerate, the Lead runs `safe-backup` once and names the backup folder in the constraints of every packet.

| Tool | What it does |
|---|---|
| `heavy '<command>'` | Lets a test suite, build or browser start when its measured memory fits, first come first served, over all agents. Nothing to configure. `heavy --report` shows the queue |
| `ui-check.py` | Opens routes at several widths and themes, drives controls from a small JSON file, reports pass or fail. A sweep of two or more pages saves their tops side by side as one picture. Needs Playwright |
| `flow-report.py <lead id>` | Requests, tokens, idle turns and review verdicts of one team task |
| `packet-lint.py` | Lints a ticket packet against the rules of `lead.md` a machine can check. A tool the Lead may run by hand; nothing calls it automatically |
| `safe-backup` | Copies data and env files the repo cannot regenerate to a timestamped folder, compares sizes and prunes backups older than 7 days. On macOS a copy on the same APFS volume takes no space until one side changes; on Linux the same holds on a file system with reflinks (Btrfs, XFS); anywhere else it is a full copy. It removes only folders named `YYYYMMDD-HHMMSS`, with or without a tag, that are more than 7 days old, and leaves everything else in the backup folder alone |
| `claude-codemode` | Starts Claude Code with Code Mode on, for hosts that talk to the Agent SDK |
| `claude-lean` | Starts Claude Code for child agents with a smaller fixed context, because every request re-reads it |

## Playbooks

| File | Read when |
|---|---|
| [recovery.md](../flow/playbooks/recovery.md) | an agent crashed or was closed |
| [worktree.md](../flow/playbooks/worktree.md) | builders work in parallel, or you want a branch |
| [unattended.md](../flow/playbooks/unattended.md) | you say that nobody will be watching |
| [research.md](../flow/playbooks/research.md) | facts from outside the repo are needed |
| [feature-map.md](../flow/playbooks/feature-map.md) | a repo has an index of its features |

To start an unattended run, say so: "Work on this overnight." The Lead first posts what it will do, what it will not do without you, and when it stops. In the morning you get one report with the open questions numbered.

## Tuning

| You want | Change |
|---|---|
| Longer or shorter sessions | `--context-cap` when installing. Below 100,000 handoffs can cost more than they save |
| The Lead to do more alone | The SOLO line in `core.md` |
| More areas treated as risky | The RISK line in `core.md`, or name protected paths in your project's rule file |
| Other models | Edit the profile in Paseo. The flow reads profiles each time |
| Rules for one project | That project's `AGENTS.md`. It overrides this flow |

Change the files in the repo, then run `python3 install.py apply` again.

## Upgrading

An install made before the marker file existed: `apply` and `full` stop when the backup folder holds files and has no `.safe-backup` file. Check that the folder is your backup folder, run `touch <backup folder>/.safe-backup`, run the command again.

From then on, `safe-backup` removes the folders in it named `YYYYMMDD-HHMMSS` (with or without a tag) after 7 days.

The installer's own backups are now named `install-<date>-<time>` and are never removed by `safe-backup`. On the first run the installer renames the backups of earlier installs that it can recognise: the one its last install recorded, every `<date>-<time>-1` folder with the folder of the same second, and a folder made up to 10 seconds after one of those, each only if it holds the config file. `full --dry-run` lists them. A lone folder with a bare date name that none of these reaches keeps its name.

On the first run (no earlier install, or one that has no `backup_mounts` in `install.json`), `plan`, `apply` and `full` print one line that counts and names the dated folders which hold the config file and keep their name. `safe-backup` removes each 7 days after its date; to keep one, run `mv <backup folder>/<name> <backup folder>/install-<name>`.

`uninstall` keeps the backup folder, its marker and the backups; when the folder is gone it makes it again with the marker, and says so when the folder was used before, because that can mean a disk that is not mounted.

The installer stops before it writes anything when the backup folder lies on a disk that is not mounted (a mount point of `/etc/fstab`, or a folder below `/Volumes`, `/media/<user>` or `/run/media/<user>`), and when the backup folder is the flow folder or lies inside it: choose another with `--backup-dir`.

`apply` and `full` also record in `install.json` (`backup_mounts`) each mount point the backup folder was on. When the backup folder of a run lies on a recorded one that is not mounted, `plan`, `apply`, `full` and `uninstall` stop before they write anything. Mount the disk, or choose another folder with `--backup-dir`. For a disk you have given up for good, take it out of `backup_mounts` in `install.json`.

`--dry-run` works with `full` only; with another command the installer stops and changes nothing.

## Questions

**Do I have to use all ten profiles?** No. Lead, Peer and Reviewer are enough to start. Without a role, the Lead does that part itself or says what is missing.

**Can I make the Lead work alone?** Yes. Say so in the request. Your word outranks every rule.

**Does it work without the hooks?** Yes. The hooks refuse a few forbidden actions for models that forget the rules.

**Why does the Lead not write code on a team job?** Its context is the longest and usually the most expensive. A builder with a small, fresh context does the same work for less.

**Can it push or deploy?** Only if you say so in that task.
