# Quota: a pool is half used, nearly used up or refused

`list_profiles` returns `usage` when the host reports it; a profile without a report shares the pool of its model prefix.

- Look at the age of a report first (`observedAt`, or its `Reading` detail), whatever `stale` says. Older than 6 hours: write its age next to the number, launch as usual, and let a quota error decide (playbooks/recovery.md).
- 50% used, or `runsOutAt` before `resetsAt`: one line in the report.
- 95%: one child at a time on that pool; put the line first.
- 100% or a quota error: no launch there until the reset. Use a profile on another pool, or stop and say so.

Never change a profile's model and never lower a review level to save quota.
