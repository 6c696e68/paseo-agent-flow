# Paseo Agent Flow

English | [Tiếng Việt](README.vi.md)

A ready-made way of working for AI coding agents in [Paseo](https://paseo.sh). You talk to one agent, the Lead. It does small jobs alone, sends large ones to specialised agents, has the result checked by an agent that did not build it, and reports back.

It is built to use little quota. The rules every agent carries are about 3,000 tokens. Everything else is a file that is read only when needed.

## Install: let your AI do it

Paste this into any agent running on the machine where Paseo runs:

```text
Read https://raw.githubusercontent.com/6c696e68/paseo-agent-flow/main/AGENTS.md
and install this flow on this machine. Show me the plan before you change anything.
```

The agent clones the repo, shows what will change, makes a backup, installs the whole flow exactly as the author runs it, and checks the result. Undo is one command.

To do it by hand:

```bash
git clone https://github.com/6c696e68/paseo-agent-flow && cd paseo-agent-flow
python3 install.py full --dry-run     # shows the changes, writes nothing
python3 install.py full               # backs up, then installs everything
python3 install.py verify
python3 install.py uninstall          # puts everything back
```

If you installed an earlier version, read [Upgrading](docs/guide.md#upgrading) in the guide before you run the installer.

`full` installs the prompt, the playbooks, the ten profiles with the author's models, all hooks, the tools, the global rule files, Claude Code Mode for the Lead and auto-compact at 250,000 tokens. Models and files you already have are kept; add `--replace-models` to take the author's models too. What it needs on the machine is listed in [AGENTS.md](AGENTS.md#1-look). To choose the parts and models yourself, use `apply` instead.

You need Paseo (tested on 0.23.2) and Python 3.9 or newer.

## How it works

The Lead sizes every request first and picks the cheapest route that is still safe.

| Route | When | What happens |
|---|---|---|
| Solo | A question, a normal analysis, a change of up to 3 files that one check proves | The Lead does it. No other agent, nothing extra to load |
| Team | Larger work, or several independent parts | Lead writes tickets, builders build, a reviewer checks, Lead runs the check again and reports |
| Risk | Money, login, data, migrations, deploy, signing | Team, with the stronger builder and the strict reviewer, whatever the size |
| Unattended | You are away | Team, plus a contract, a decision log and stop conditions. Questions only you can answer are parked, the rest goes on |

```mermaid
flowchart LR
  U[You] <--> L[Lead]
  L -- small job --> D[Done and checked]
  L -- too large to read --> S[Scout / Scout-analyze]
  L -- facts from the web --> W[Researcher]
  L -- ticket --> P[Peer / Peer-strong]
  P --> L
  L -- diff --> R[Reviewer / Reviewer-strict]
  L -- running screen --> V[Reviewer-ui]
  R -- defect --> L
  V -- defect --> L
  L -- docs --> Y[Secretary]
  L --> D
```

Agents never talk to each other. Everything goes through the Lead, as a short packet with fixed keys.

## Roles

| Role | Job | Not allowed to |
|---|---|---|
| Lead | Sizes, splits, dispatches, accepts, reports | Skip review on risky work, push or deploy without your word |
| Scout | Finds where things are in a large tree | Edit, guess causes |
| Scout-analyze | Explains how or why something works, with file and line | Edit, claim what it did not read |
| Researcher | Looks things up on the web, with sources and dates | Put project details into a search |
| Peer | Builds one ticket | Touch files outside the ticket |
| Peer-strong | Builds risky tickets, or takes over after two failures | Same as Peer |
| Reviewer | Judges the change against the written rules, reruns the check | Edit, block on taste |
| Reviewer-strict | Same, for risky work | Same as Reviewer |
| Reviewer-ui | Opens the running screen and tests it | Judge the code, pass a check without evidence |
| Secretary | Docs, rule files, notes | Touch code |

## Why it saves quota

These numbers come from one real Paseo host: 30 days, about 1,000 sessions, about 50,000 requests. The method and its limits are in the [report](docs/report.md).

- **Long sessions are the cost.** The largest 10% of sessions made 73% of the cost. Every request re-reads the whole conversation, so old context is paid for again and again.
- **So the flow cuts sessions early.** A new ticket gets a new builder, and a child over 120,000 tokens is replaced instead of resumed. Replaying the log with that limit costs 26 to 32% less. That is an estimate, not a measured result.
- **Small rules for everyone, details on demand.** The always-loaded prompt went from about 7,400 tokens to about 3,000. It was 1,700 at first; the rest are rules that make builders prove their work.
- **Fewer agents.** 58% of the sessions started by the user had at most 10 requests, so the default route launches no other agent.

Check your own numbers with `python3 tools/usage_report.py`, if you use the paseo-stats plugin.

## What is in the repo

| Path | Content |
|---|---|
| [AGENTS.md](AGENTS.md) | Install guide written for an AI agent, and rules for editing this repo |
| [flow/core.md](flow/core.md) | The prompt every agent gets: shared rules, one block per role, the Lead's routing |
| [flow/lead.md](flow/lead.md) | Lead playbook for the team route |
| [flow/playbooks/](flow/playbooks) | Rare cases: risk, quota, recovery, worktree, unattended, research, feature map |
| [flow/bin/](flow/bin) | `heavy` queues test suites, builds and browsers by measured memory; `ui-check.py` checks screens; `flow-report.py` shows what one team task cost; `packet-lint.py` lints a packet, run by hand; `safe-backup` copies data and env files away before the first write; `claude-codemode` starts Claude Code with Code Mode on; `claude-lean` starts Claude Code for children with a smaller context |
| [profiles/](profiles) | The ten agent profiles, and the models the author uses for them |
| [rules/](rules) | The global rule files and OpenCode agents that run next to the flow |
| [hooks/](hooks) | Optional guards that enforce some rules in Claude Code, OpenCode and Pi |
| [docs/guide.md](docs/guide.md) | Rules, packets, tuning, common questions |
| [docs/report.md](docs/report.md) | The analysis behind the design |
| [install.py](install.py), [full.py](full.py), [tools/](tools), [tests/](tests) | Installer, usage report, tests |

## Good to know

- With `full`, agents run without asking for permission (`bypassPermissions` in Claude Code, `auto_accept` in OpenCode), because nobody watches a child session. Install it only on a machine and in projects where you accept that.
- The prompts are in English, so that every model follows them well. Agents answer in your language.
- Running sessions keep the prompt they started with. Start a new session after installing.
- The installer never changes the model of a profile you already have.
- Weak models may ignore parts of a packet format. The Lead checks results, not formats.
- This is a community project, not part of Paseo.

MIT licence.
