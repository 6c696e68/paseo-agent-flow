# Hooks

These three guards are optional. They refuse a few actions the flow prompt already forbids; the prompt works without them. Sessions not started by Paseo are untouched.

| Hook | For | Refuses |
| --- | --- | --- |
| Claude Code `hooks/claude/paseo-lead-read-budget.py` | Lead | Agent/Task subagents; `mcp__paseo__create_heartbeat`, `CronCreate`, `ScheduleWakeup`; browser, screenshot and computer-use tools; Read without a positive `limit` at or below the cap (80, or 150 on an analysis turn), images and PDFs, a repeated range, any read after a send or launch, and reads past the budget (8 reads, 10 files; analysis 12 reads, 30 files; 12 or 24 reads per user message; before a Scout on an analysis turn: 30 files or 120000 bytes); `paseo run` / `paseo send` in Bash at command position. It also drops `notifyOnFinish`, keeps `subscribe: true` and adds a `role:` first line to `create_agent` prompts from the title. |
| Claude Code `hooks/claude/paseo-lead-read-budget.py` | Child | The same Agent/Task, heartbeat and Bash `paseo run` / `paseo send` rules; `send_agent_prompt`; `AskUserQuestion`, `ExitPlanMode`, `EnterPlanMode`. |
| OpenCode `hooks/opencode/paseo-questions-up.js` | Child and Lead | Child: question and plan tools, `send_agent_prompt` (direct or from execute code), `paseo run` / `paseo send` in shell or code. Lead: `paseo run` / `paseo send` in shell or code. Both: drops `notifyOnFinish`, keeps `subscribe: true` on `create_agent` and removes `subscribe` from `send_agent_prompt`. |
| Pi `hooks/pi/paseo-questions-up.ts` | Child and Lead | Same as OpenCode, with Pi's wider ask-user and plan-approval tool names; also reads the `mcp__paseo` proxy tool. |

## Install

`python3 install.py apply --hooks claude,opencode,pi` copies the files, registers the Claude hook and keeps a manifest for removal. By hand:

| Hook | File goes to | Registration |
| --- | --- | --- |
| Claude Code | `~/.claude/hooks/paseo-lead-read-budget.py` | Add an entry to `hooks.PreToolUse` in `~/.claude/settings.json` with a command such as `if [ -n "$PASEO_AGENT_ID" ]; then python3 ~/.claude/hooks/paseo-lead-read-budget.py; fi` and the tool matcher from `install.py`. |
| OpenCode | `~/.config/opencode/plugins/paseo-questions-up.js` | Loaded automatically as a plugin. |
| Pi | `~/.pi/agent/extensions/paseo-questions-up.ts` | Loaded automatically as an extension. |

The Claude read budget keeps per-agent state in `~/.claude/hooks/state/lead-read-budget/` under your home directory.

## Remove

Run `python3 install.py uninstall` to remove the installed hook files and the settings entry it added. By hand: delete the file, remove its `PreToolUse` entry from `~/.claude/settings.json`, and delete the state directory for the Claude hook. The other hooks need no settings change.
