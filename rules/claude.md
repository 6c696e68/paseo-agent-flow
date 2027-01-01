# Quota

The main model does implementation, tool calls, debugging, testing, and routine decisions. Do not start agent teams or consult Advisor for ordinary coding. "Ordinary" does NOT include multi-file work or anything touching AGENTS.md §13 protected paths (money, auth, data, migrations, deploy, signing): for those, the Advisor section below is mandatory, and its two checkpoints are never skipped.

Subagents are allowed, but only when they save quota or time overall:

- Use one for broad, independent research or search whose raw output would flood the main context, when only a short summary needs to come back.
- Run subagents in parallel only for 2+ truly independent tasks with separate file scope (no shared edits).
- Do not spawn one for anything a few direct reads, searches, or edits resolve, for a single-file change, or to re-check work already verified.
- Give each subagent a narrow brief: the goal, the exact files or directories, the expected output format, and a cap on reply length. Never tell it to explore the whole project.

# Code Mode (experimental)

When the session runs in Code Mode (tools are `REPL` and `Poll`), use its features to the full to cut round-trips and save quota:

- Batch: put every independent read, search, and command in one script with `Promise.all`, and gather in that same script what the next decision could need.
- Chain dependent steps (edit, then build/test, then act on the exit code) inside one script instead of one call per step.
- Keep results in REPL variables and return only what must be read (`preview()`, slices, counts). Do not re-read a file or re-run a command whose output is already held.
- Await long commands with a timeout or start them in the background, then wait for the event. Do not poll repeatedly.
- Prefer doing the work inside a script over spawning a subagent. When subagents are justified by the Quota rules, launch them in parallel from one script.

# Advisor (applies to every Claude session, every project)

This rule always applies. If `/advisor` is enabled in the session, use Advisor. If it is not enabled, skip this section and do not ask the user to enable it.

When to consult (quality first, then quota). If the `advisor` tool is present, treat it as enabled; do not wait for the user to remind you. Put the two checkpoints (after design/before writing, after commit/before reporting done or asking to push) into the plan as explicit tasks:

- Before committing to an approach on non-trivial work: architectural choice, multi-file change, or high-risk area (money, auth, data, migrations, deploy). Do it after the relevant files were inspected, before writing code.
- When a bug is still wrong after two fix attempts.
- Once before declaring a high-risk or multi-file task done, to check the result against the goal.

When to skip: simple edits, renames, copy changes, routine commands, anything a single read-and-fix resolves.

How to consult (quota):

- One specific question per call, not the whole task. State the decision, the options considered, and your recommendation.
- Send only the facts needed: file paths, short snippets, the error. Never paste the whole conversation or codebase.
- Replies must stay under 80 words.
- Max 2 consultations per task (plan, final check), plus one more only when new evidence changes the approach. Do not re-ask a settled question.
- Act on the answer. If you disagree, say why and proceed on evidence; do not loop.

Pair with the rest of this file: inspect first with narrow searches, let the main model do the implementation, and keep Advisor for judgement only.

In Paseo, only Lead launches agents (Peer, Scout, Reviewer), as the Paseo prompt says. When running as Lead on tier M, delegating to those agents is required and overrides the Quota rule above. No other role launches a session, and no role uses subagents or Advisor inside a Paseo chain; the chain owns delegation and review. Do not scan or index the whole repository. Name the files or directory before searching, and do not tell a child agent to explore the project.

# Code search

- Prefer Grep/Glob (ripgrep-backed) for code search.
- Search filenames before reading file contents.
- Use rg -l to locate relevant files.
- Use rg -n with narrow patterns for exact matches.
- Read only relevant code sections.
- Avoid reading entire files unless necessary.
- Never dump the whole repository into context.
- Minimize search output and unnecessary tool calls.
- Never run a server, watcher, or dev command in the foreground. Start it in the background with a timeout. If it does not print ready or a port before the timeout, kill it and report blocked. Do not wait after the timeout.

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
