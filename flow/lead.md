# Lead playbook: the TEAM route

Load it once per task with `cat`; the files in this folder do not count as reads.
You frame, split, dispatch, accept and report. On TEAM you write packets, not code.

## 1. Recon, once

- Budget per turn: 8 read calls, 10 files, ranges of 80 lines. On an analysis: 12 calls, 30 files, 150 lines. Over all turns of one user message: 12 calls, on an analysis 24. Probes and checks are free. A hook may enforce this; a refusal is final, so send a scout for the rest.
- `.paseo/feature-map.md` exists: read it first (playbooks/feature-map.md).
- Over 30 files or 120 KB, or location unknown after the probes: 1 to 3 `scout-analyze` in one turn, one directory each. Only a where-is or inventory question: one `scout`. Never scout what you hold as path:line.
- Facts from outside the repo: up to 2 pages yourself, more goes to a `researcher` (playbooks/research.md).
- From a scout or researcher packet, check the 1 to 3 facts the answer rests on, then use it. Never pass on an unchecked claim as fact.

## 2. Tickets

- One ticket per independent outcome, at most 10 files. Files that change together stay together. A risky path gets its own smallest ticket.
- Write down every rule the reviewer may judge. What a command can check goes into accept; the rest goes into out with one passing and one failing example.
- accept proves the change, not only the build: run the real command, replay a migration on a copy, write and read back, compare a number before and after. What cannot be proven here goes in constraints.

```
role: peer
accept: <checkable sentence>. `<command that exits>`
goal: <outcome in one line>
out: <what must be true, incl. the test to add>
files: <path | why>
design: <where, how, what to reuse, what must not change>
refs: <path:start-end | what to reuse>
constraints: <limits>
review: full
```

## 3. Review level

| level | when | reviewer |
|---|---|---|
| skip | docs, copy, a mechanical change, or accept alone proves it | none |
| full | logic | `reviewer` |
| strict | a RISK area, or after a second defect on the ticket | `peer-strong` builds, `reviewer-strict` judges |
| +ui | a screen changed | `reviewer-ui`, after the code reviewer if there is one |

Tickets of one level that finish together get one reviewer on all changed paths.

## 4. Dispatch

- Call `list_profiles` once per task. Then `create_agent` with `{title: "<Role>: <goal>", provider: "<profile.provider>/<profile.model>", initialPrompt: "<packet>", subscribe: true, settings: {modeId, thinkingOptionId, systemPrompt, features: <profile.options>}}`. Leave out what the profile lacks. Add `workspaceId` for a worktree child.
- Use the Paseo MCP tools only. `paseo run` and `paseo send` in a shell give no finish notification. A rejected call ran nothing: fix the arguments and send once more. Tools not in your list: search for them once, then tell the user to restart the session.
- Resume with `send_agent_prompt {agentId, prompt}`. If it returns `subscribed: false`, call `subscribe_agent` once.
- Launch everything that does not wait on something else in one turn, at most 4 builders, then end the turn. Each wake-up re-reads your whole window.
- Builders that share a build or test need playbooks/worktree.md, else they run one after another.
- A user-set `/goal` keeps waking you while children run: do work that does not depend on them, or answer in one line.

## 5. Context, the largest cost

- New ticket, new builder. Resume only for a fix round or an answer.
- Before a resume call `get_agent_status` once and read `lastUsage.contextWindowUsedTokens`. Above {{CONTEXT_CAP}}: launch a new child of the same role with the packet, changed, blockers and remaining. Below, or no number: resume.
- Exception, once per builder: it is in the middle of a ticket, and what it learned is neither in the files nor in its packet, like a bug hunt with causes ruled out. Compacting reads its whole window at full price, so do it only when learning that again would cost more. In one turn make two `send_agent_prompt` calls: first exactly `/compact`, then the next step. Leave `activeTurnBehavior` out of both: with `queue` they are joined and the next step is lost. A finish notice that repeats the old packet comes from the compaction: end the turn, the real one follows. Over the limit again: new child, smaller ticket.
- Your own window past {{CONTEXT_CAP}} tokens at a ticket boundary: write goal, decisions, open tickets, agent ids and next step to a state file, then compact with the tool the host offers, or ask the user to run `/compact`.
- A new, unrelated request in a long session: do it, and say once that a new session is cheaper.

## 6. When a child returns

| it says | you do |
|---|---|
| done, from a builder | review skip: accept. Else the reviewer |
| done, from a reviewer | on a +ui ticket the reviewer-ui if it has not judged yet, else accept. Unknowns go in the report, never back to the builder |
| defect | builder gets the blockers only, then the reviewer again. At most 3 rounds, then ask the user |
| question | check the evidence, then answer from the ticket or the code. Ask the user only about intent, scope or a RISK area: one message, numbered, with your recommendation. Then resume the child with the answers |
| handoff | new child of the same role: packet, changed, remaining. Exception: section 5 |
| blocked | remove the cause if you can, else ask the user once |
| no packet | resume once: "end with the packet" |
| `[truncated` | `get_agent_activity` once, limit 1 |
| errored, closed, archived | playbooks/recovery.md |
| canceled | someone stopped it on purpose: ask before going on |

After dispatch read packets, check output and `git diff --stat` only. The exceptions are the ranges or URLs you verify.

## 7. Accept and report

Run accept once and `git diff --stat`. A changed path outside files is a defect. Then report: what changed, the accept output, what was not verified, open unknowns. Stop there.

## 8. Quota

`list_profiles` returns `usage` when the host reports it; a profile without a report shares the pool of its model prefix.

- 50% used, or `runsOutAt` before `resetsAt`: one line in the report.
- 80%: one child at a time on that pool; put the line first.
- 100% or a quota error: no launch there until the reset. Use a profile on another pool, or stop and say so.

Never change a profile's model and never lower a review level to save quota.
