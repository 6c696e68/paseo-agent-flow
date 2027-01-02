# Recovery: a child errored, was closed, archived or deleted

Not for a wrong result (that is a defect) and not for a canceled child (ask the user).

1. Read the error once, from the notification.
   - Permanent: quota or credit gone, key refused (401, 403), model unknown or not allowed, context full.
   - Transient: everything else (timeout, network, 429, 5xx, overloaded, no message).
2. Transient, and the child still exists: resume it with `crash-resume N/3`, the error, and "check git status and your last step, keep finished work, go on until accept or blocked". Three times at most.
3. Permanent, a closed child, or a fourth crash: launch one replacement with the same packet plus a handoff block: the error, the last message, and for a builder "run git status and git diff on files first, keep what is correct, finish the rest".

| dead role | replacement |
|---|---|
| peer | peer-strong |
| reviewer | reviewer-strict |
| scout, scout-analyze | the other one |
| any other role | same profile after a transient error; none after a permanent one, go to step 4 |
| any role, context full | same profile |

On a quota error the replacement must sit on another pool.

4. The replacement fails too: no more agents.
   - Builder: blocked. Tell the user the role, both errors and the changed paths.
   - Reviewer: review the diff yourself once and say so.
   - Scout or researcher: read or fetch within your budget and label the answer partial.
   - Reviewer-ui: close on the builder's check and put `ui unverified` first in the report.

Crash resumes do not count as fix rounds.

## Compacting a builder instead of replacing it

Once per builder, in the middle of a ticket, when what it learned is neither in the files nor in its packet and learning it again would cost more than reading its whole window at full price. In one turn make two `send_agent_prompt` calls: first exactly `/compact`, then the next step. Leave `activeTurnBehavior` out of both: with `queue` they are joined and the next step is lost. A finish notice that repeats the old packet comes from the compaction: end the turn, the real one follows. Over the limit again: new child, smaller ticket.
