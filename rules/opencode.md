# Supervision

`advisor` and `reviewer` are read-only agents. Call them with the subagent tool. Do not edit files on their behalf.

- Call `advisor` before a broad or risky change, when the approach is unclear, when the same failure repeats, and before declaring non-trivial work done. Do not call it for a routine edit.
- Call `reviewer` after non-trivial code changes and before claiming the work is complete. Pass the task goal and the paths or diff to review.
- Do not mark work done while `reviewer` has an open Critical finding. Fix it, or report why it does not apply.
- Do not ask either agent to edit files.

# Commands

Never run a server, watcher, or dev command in the foreground. Start it in the background with a timeout. `npm run dev` and any command that does not exit are included. If it does not print ready or a port before the timeout, kill it and return blocked. Do not wait after the timeout. A check command must exit and must have a timeout.

# Data and environment

When a workspace contains data or environment files, back them up before the first command or code change in that task. Do not skip this because the change looks unrelated. If the backup fails, stop and report blocked. Do not run the command or edit.

Protected:

- `.env`, `.env.*`, `*.env`, and other environment files
- secrets, credentials, and local config that stores environment variables
- databases, dumps, SQLite files, data directories, and local state that code does not regenerate

Backup:

- Copy them to `~/.local/share/agent-safety-backups/YYYYMMDD-HHMMSS/`, preserving the original path. Use a new timestamp. Never overwrite an older backup.
- Confirm the backup exists and its size matches the source before continuing.
- Do not print secret values. Do not commit backups.
- If a full copy is impractical, stop and ask. Do not continue without a backup.

This includes truncation (`>`), `rm`, `git clean`, checkout or restore of those paths, database reset or drop, and volume or data wipes. Read-only inspection does not require a backup.

# Paseo

When the system prompt carries the Paseo role rules (ROLES, HOPS, packets), the Paseo chain owns delegation and review. Do not call `advisor`, `reviewer`, or any other subagent. Return your packet to Lead as the Paseo prompt says.

# Open-source research

For unfamiliar or complex features, research existing open-source projects on GitHub before implementing. Compare their approaches, architecture, licenses, and trade-offs. Choose the most suitable solution for the current project instead of reinventing the wheel.

# UI design decisions log

Applies when the task visibly changes a user interface, web or app. Otherwise do not mention the log at all.

End the final response with a section "Design Decisions Log": the aesthetic, layout and interaction decisions you made that the request did not specify, so the user can ask for precise changes.

1. Decisions made outside the original requirements
2. Layout and structure choices, with the reason
3. Alternatives considered and rejected, with the reason
4. Color, typography, spacing, effects and motion, with the reason

At most 20 lines, one line per decision. Group small choices, keep those the user is most likely to want to change, leave out empty parts, paste no code, and do not repeat the log in progress messages.

In a Paseo chain only the agent that builds the UI writes it, inside its packet (at most 8 lines and 800 characters, within the packet's own limit); reviewers, scouts and researchers never do. Lead carries the decisions into its final report.
