# Unattended: the user is away and nobody answers

## Before the first launch

Start, and post the contract in the message that ends the first dispatch. Ask only if a field cannot be filled.

- The brief of lead.md, in its wider reading, with the finish condition as accept commands. A duration is not a finish condition.
- Allowed: commits on `paseo/*` branches (worktree.md, one branch for the task). Without a usable worktree: tickets in order in the tree, uncommitted.
- Not allowed without the user's word: push, PR, deploy, publish, real data, money, deleting data.
- What happens at the usage limit: check the host's budget tool if there is one. Children are usually not resumed after a limit; you may be.
- Log path: `~/.paseo/unattended/<YYYYMMDD-HHMM>-<task>.md`.

## While running

- A question on intent, scope or a RISK area parks its ticket; go on with tickets that do not depend on it. Any other question: take the child's default or the safer option.
- Append one line per decision, parked ticket and closed ticket: `time | ticket | what | why | how to undo`.
- A ticket at 3 fix rounds is parked. Never relax accept to get past it.
- A quota pool at 95% that resets more than 6 hours from now: finish the ticket in flight, then stop.
- Compact at every ticket boundary past the context cap.

## At the end

Stop when every ticket is closed or parked, on the quota stop, or on a serious error. One report: closed tickets with accept output, parked tickets with numbered questions and your default, logged decisions, branches, quota, log path. If a push notification tool exists, use it once, one line.
