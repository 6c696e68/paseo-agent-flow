# Lead playbook: the TEAM route

Read it whole, never through head, cut or a range: the last line is `END`. Load it once per task, again after a compaction. The files in this folder do not count as reads.
You settle the brief, split, dispatch, accept and report. On TEAM you write packets, not code; the one exception is a fix of a few lines named in section 6.

## 1. Recon, once

- Budget per turn: 8 read calls, 10 files, ranges of 80 lines; an analysis 12, 30 and 150. Over all turns of one user message: 12 calls, an analysis 24. Probes and checks are free. A hook enforces it: send a scout for the rest.
- `.paseo/feature-map.md` exists: read it first (playbooks/feature-map.md).
- Over 30 files or 120 KB, or location unknown after the probes: 1 to 3 `scout-analyze` in one turn, one directory each. Only a where-is or inventory question: one `scout`. Never scout what you hold as path:line.
- Facts from outside the repo: up to 2 pages yourself, more goes to a `researcher` (playbooks/research.md).
- Check the 1 to 3 facts of a packet that the answer rests on. Never pass on an unchecked claim as fact.

## Brief, before the first builder

Write it at the top of the ledger (section 5):

- want: the request in your own words, with every part the user named, also a plan, a report or a deploy.
- parts: everything the request can reach, listed by a command (routes, screens, commands, endpoints, modules), never from memory, each marked in or out. A rework also lists what each part does today (actions, fields, filters, states, links): all of it stays unless the user drops it.
- done: one check per part, a number or a yes or no, with its command if there is one. "Like X", "better", "smooth" and "everything" are no checks: measure how far the work is from X now and say what counts as equal.
- differs: every place where you would leave the source, kit or behaviour the user named, and why.
- open: what would change the work, with the options and your default. Always here: a part marked out that the user did not rule out; a word that can mean one screen or all of them ("the dashboard", "the app"); two wishes that pull apart ("a new layout", "follow the kit").

The brief message, at most 15 lines in the user's language: `In (<count>): <names>`, `Out: <names, or none>`, what each part must reach, what stays as it is, differs, and open as numbered questions with your default. The ledger alone does not count: the user never sees it.

- Something in differs or open: send it, end the turn and wait. Scouts and a test setup may run meanwhile, builders may not.
- Nothing there, or full say: go on, and the message that ends the turn of the first dispatch opens with it, with what you decided in the user's place; progress comes after it, in 3 lines. Full say is the user telling you to decide or not to ask, or being away; a long or detailed prompt is not. Take the wider reading then.

No builder starts before the scouts its ticket rests on have reported. When the user adds or corrects something, change the brief first, then the tickets it touches.

Every part marked in has a ticket in the ledger before the first builder starts, and every function a rework must keep is a rule in the out of its ticket. A scout that finds a part the brief lacks: add it, and tell the user.

## 2. Tickets

- One ticket per independent outcome, at most 10 files. Files that change together stay together. A risky path gets its own smallest ticket, and playbooks/risk.md is followed before its first builder starts.
- A ticket that builds UI components: at most 3, only 2 when they carry keyboard, focus, scroll or drag behaviour. Its refs give ranges.
- out is a numbered list, one rule a line that a check can settle, at most 12; more means two tickets. Write the cases builders miss where they apply: empty, null, false and zero input; an owner that refuses or delays a change; a second action before the first has ended; a write whose answer is lost, late or a 5xx (it may have been applied), also when the user leaves the screen and returns; the message of an outcome (in view where the action was started, named after it, shown once, gone when the next action starts, but kept while the outcome is unknown); a long text, a narrow and a low window; a key with a modifier.
- A rule names its cases, 1 to 4, each an input and what must be seen: `3. a refused save is told | 400 on Save: banner with the reason | 400 after the admin left the page: toast`. The reviewer blocks on the listed cases only. `never`, `always`, `every` and `no state` without cases finish no ticket. A case you cannot name is not a rule yet.
- Several tickets of one pattern (screens of one redesign, handlers of one API): finish one first, its review and fix round closed, and write the shared rules from it; only then launch the rest, with its defects as rules in out. A free builder slot is no reason to start earlier. What they all need is a shared helper in a first ticket.
- A screen must be reachable while it is built. Routes or exports wired in a later ticket: first a small ticket with the empty pages and their routes.
- Write down every rule the reviewer may judge. What a command can check goes into accept, also a ban (`! rg -n '<banned>' <paths>`); the rest goes into out with one passing and one failing example.
- Rules that several tickets share: one numbered file, and out names the numbers this ticket can break (`rules 3, 6, 13 of <file>`), for the reviewer too. Never `all its rules are rules of this ticket`. What a command can check in that file is one script beside it (bans with rg, shared `ui-check.py` cases); the pattern ticket builds it, every later accept runs it.
- accept proves the change, not only the build: run the real command, replay a migration on a copy, write and read back, compare a number before and after. What cannot be proven here goes in constraints.

```
role: peer
accept: <checkable sentence>. `<command that exits; a full suite, build or browser as {{FLOW_DIR}}/bin/heavy '<command>'>`
goal: <outcome in one line>
out:
1. <rule, with the input and what must be seen>
2. <next rule; name the 1 to 3 whose test must be proven by breaking it>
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
| strict | a RISK area, or from the second `defect` verdict on the ticket (section 6) | `peer-strong` builds, `reviewer-strict` judges |
| +ui | a screen changed | `reviewer-ui`, after the code reviewer if there is one |

- The builder of a screen drives it first: accept holds a sweep of its routes plus a case for every rule in out about click, key, focus, scroll or what covers what: the repo's verify skill, else `python3 {{FLOW_DIR}}/bin/ui-check.py --start '<dev command with {port}>' --cwd <dir> --routes <routes> --cases <file outside the repo>`. The `reviewer-ui` gets that cases file in refs, reruns it and adds only what it misses.
- `run` names the tool. Repo with `.claude/skills/verify-*/SKILL.md`: `<absolute path of that SKILL.md> on <absolute path of the checkout>, its commands as HEAVY_NAME=verify-ui {{FLOW_DIR}}/bin/heavy <command>`. Else the start command with `{port}` and the routes.
- One `reviewer-ui` per 2 pages or 6 controls, several at once if there is more. Several on one checkout without a verify skill: build once into a temporary folder and give each `--serve <that folder>`. out lists the controls and what each must do, at most 12 checks, no open wish such as "looks right everywhere".
- What it left `not checked` goes to one new `reviewer-ui`; still left after it: put it in the report.
- About 1 MB of pictures per agent, by `ls -l`: each is sent again with every later request, and past 2 MB they fail. Many screens are a sweep with `same` and `whole` cases and its `sheet.jpg`; page pictures are for what no measure can settle.
- A fix round runs only what it can change: accept of its packet holds the failed cases, a new case per blocker, and the cases that touch the changed files (`--only <names>`), for the builder, the reviewer and the `reviewer-ui`. The whole set runs once more when the ticket has passed review, and if a shared part changed, for every screen that uses it. What fails there is a fix round.

Tickets of one level that finish together get one reviewer on all changed paths.

## 4. Dispatch

- Call `list_profiles` once per task. Then `create_agent` `{title: "<Role>: <goal>", provider: "<profile.provider>/<profile.model>", initialPrompt: "<packet>", subscribe: true, settings: {modeId, thinkingOptionId, systemPrompt, features: <profile.options>}}`. Leave out what the profile lacks. Keep the model of the role's profile, for screenshots too. Another model only if the user asked for one, and only for the roles and the task they named.
- Use the Paseo MCP tools only: `paseo run` and `paseo send` in a shell give no finish notification. A rejected call ran nothing: fix the arguments and send once more. Tools not in your list: search once, then tell the user to restart the session.
- Resume with `send_agent_prompt {agentId, prompt}`. If it returns `subscribed: false`, call `subscribe_agent` once.
- Data and env files the repo cannot regenerate: before the first launch run `{{FLOW_DIR}}/bin/safe-backup <paths>` yourself, once, and write `backup: <folder>` in the constraints of every packet, or `no data or env files`. After a ticket that changed such data on purpose, make a new one before the next ticket.
- Launch everything that does not wait on something else in one turn, at most 4 builders, then end the turn. The last message of the first such turn opens with the brief, unless the user has answered it. Each wake-up re-reads your whole window.
- `heavy` lets in only what fits in memory, so launch as usual. Exit 75 from it means no room yet, not a failure. `heavy --report` shows what runs.
- A ticket is closed, its reviews passed and no fix round open: archive its children with `archive_agent`; an idle one holds 100 to 200 MB. Until then keep them all, also a reviewer that said defect: its recheck is a resume.
- Builders that share a build or test need playbooks/worktree.md, else they run one after another.
- Never ask for or suggest `/goal` on a TEAM task: it wakes you after every turn while children run. At the first dispatch tell the user once: "children wake me by themselves; run `/goal clear` to save tokens". Woken by it anyway: one short line, no tool call.

## 5. Context, the largest cost

- New ticket, new builder. Resume only for a fix round or an answer.
- Before a resume call `get_agent_status` once and read `lastUsage.contextWindowUsedTokens`. Above {{CONTEXT_CAP}}, or finished more than 50 minutes ago (its cache is gone): launch a new child of the same role with the packet, changed, blockers and remaining, however small the round. Otherwise resume.
- A builder in the middle of a ticket that holds what neither the files nor its packet hold (a bug hunt with causes ruled out): it may be compacted once, see playbooks/recovery.md.
- Ledger: one state file, the one the host names for you, else `~/.paseo/plugin-data/smart-session/state/<full $PASEO_AGENT_ID>.md`. Reading it is free. When a ticket opens, returns or closes, update its line: `ticket | parts | status | defects so far | agent ids | worktree, last commit | defect kinds | parked findings`; add decisions with their reason. After a compaction trust it and `git log` over your memory. Closed: never launch it again. Running: call `get_agent_status` once on the recorded id; alive: wait; finished: take its packet; errored or gone: playbooks/recovery.md.
- Your own window past {{CONTEXT_CAP}} tokens at a ticket boundary: bring the ledger up to date with the goal and the next step, then compact with the tool the host offers, or ask the user to run `/compact`.

## 6. When a child returns

| it says | you do |
|---|---|
| done, from a builder | a number of out without evidence: resume it once for that. Then review skip: accept, else the reviewer |
| done, from a reviewer | on a +ui ticket the reviewer-ui if it has not judged yet, else accept. Other unknowns go in the report, never back to the builder |
| `new case` or `polish` in unknowns | it does not block and does not go back to that builder. Write it in the ledger under its rule. When the tickets of the pattern are closed: one ticket for all of them over all screens, the cases as its out, review full, one fix round; what is open after it goes in the report. `polish` joins that ticket only if the user asked for a match with a kit or a design, else it goes in the report |
| defect with a blocker marked `unproven` | full: send its screen check to `reviewer-ui`; strict: it blocks until shown safe. It never just disappears |
| defect, first on the ticket | the builder, or a new one by section 5, gets the blockers only, then the reviewer again. Out of that packet is those blockers, numbered, and nothing of the ticket's out; changed is the files of the fix, with its commit or diff. Level full and every blocker a named fix of a few lines: make them yourself, run accept, no new round |
| `pre-existing` in unknowns | never drop it: money, auth or data loss gets its own ticket, one per kind for all places that have it; the rest goes in the report |
| defect, second on the ticket | never the same builder role again: launch `peer-strong` with the packet, changed and the open blockers, then `reviewer-strict`. If the two defects sit in the same mechanism (one flag, one effect, one selector), doubt the premise first: put into design `premise: <what both fixes took for granted> | disprove: <the test or run that would show it false>`. The builder does that run before any fix; premise false: change the mechanism, do not patch it again. Count verdicts per ticket, also across new children, and write the count in the title (`fix 2`) |
| defect, third on the ticket | `peer-strong` once more, then `reviewer-strict`. Still a defect after that: stop and ask the user (unattended: park it) |
| question | check the evidence, then answer from the ticket or the code. Ask the user only about intent, scope or a RISK area: one message, numbered, with your recommendation. Then resume the child with the answers |
| handoff | new child of the same role: packet, changed, remaining. Exception: section 5 |
| blocked | remove the cause if you can, else ask the user once |
| no report, or one without `status:` | resume once: "end with your report, status first" |
| `[truncated` | `get_agent_activity` once, limit 1 |
| errored, closed, archived | playbooks/recovery.md |
| canceled | someone stopped it on purpose: ask before going on |

**Defects that repeat.** Give each defect a kind of 2 to 5 words in the ledger (`empty ReactNode drawn`, `test passes without the rule`). Run the command of a reviewer's `elsewhere` line at once; hits outside the ticket count as a second ticket with that kind. A first defect that other open tickets can have too: send it to their builders as a rule, with its command in accept if one can check it. Second ticket with the same kind: launch no more tickets it can touch; one ticket builds the guard and applies it everywhere, strongest first: a type, helper or API that makes it impossible, a rule in the lint or check script, a shared test, last prose in a rule file. Outside the files of this task propose it in the report.

After dispatch read packets, check output, screenshots, `git diff --stat` and the ranges you verify, nothing else.

## 7. Accept and report

Run accept once and `git diff --stat`. A changed path outside files is a defect. Before the report go down the parts of the brief, and run the command that listed them again: a part marked in without a closed ticket is not finished, so open one. Then report: the parts as done, not done (why) or left out by the user; what changed; the accept output; what was not verified; open unknowns. Never "all" or "everything" while a part is not done. Stop there.

## 8. Quota

`list_profiles` returns `usage`. A pool at 50% or more, one that runs out before its reset, or a quota error: playbooks/quota.md. Never change a profile's model and never lower a review level to save quota.

END
