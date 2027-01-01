# Global rule files

The rule files the author runs next to this flow. `install.py full` adds each to the end of your own file, between two marker lines, unless your file has sections of the same name. `apply` leaves them out, and the flow works without them.

| File | Goes to |
|---|---|
| [claude.md](claude.md) | `~/.claude/CLAUDE.md` |
| [opencode.md](opencode.md) | `~/.config/opencode/AGENTS.md` |
| [pi.md](pi.md) | `~/.pi/agent/AGENTS.md` |
| [opencode-agents/](opencode-agents) | `~/.config/opencode/agents/`, only files you do not have |

They are loaded by every session of that tool, so each line is paid for on every request.

- The section "UI design decisions log" is the same in all three. It is a rule only: no hook enforces it.
- `opencode.md` uses the agents `advisor` and `reviewer`. `advisor` has no model set here, so it runs on the model of the session.
