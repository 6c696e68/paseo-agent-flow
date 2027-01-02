# Risk: the rules check before the first builder of a RISK ticket

Your rules are the design: a fault in them is built as written and then passes review, because a reviewer judges the diff against out. So launch one `reviewer-strict` on the rules alone, once per task, about 60K, with this packet:

- `accept: nothing to run, nothing is built yet`
- `goal: find a sequence of events in which every rule is followed and the requirement is still broken: <the user's sentence, verbatim>`
- `out: 1. each blocker is one line: rule | the sequence, step by step, with times where they matter | why the rules allow it | the smallest change of the rule 2. only a sequence that ends with money, access or data wrong (moved twice, lost, given, gone) and that this code can prevent; the rest is one line in unknowns 3. at most 3, the likeliest first; nothing on messages, wording, layout or tests`
- `refs`: one file outside the repo that holds goal, out, design and constraints of the tickets, and the contract docs
- `constraints: read-only, these refs and nothing else, no source, no test run, no browser`

It never answers done. Each blocker changes the rule it names, inside the ticket that owns that rule, with one case: it adds no ticket and no rule of its own, and what stays open is parked for the report. Do not ask it twice.
