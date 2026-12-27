# Feature map: find code without another scout

One index per repo, at the path the rule file names, else `.paseo/feature-map.md` (keep it out of git with a line in `.git/info/exclude`).

One line per feature: `feature | entry path:line | key files, max 5 | verified YYYY-MM-DD`

- Reading: the map is a pointer, not evidence. Read the range before you answer or write design. A line whose path is gone is stale.
- Writing: only when this task already produced the facts, from a scout inventory or a closed ticket that moved an entry point. Then one `secretary` ticket at the end, review skip, listing the lines to add, change or drop. Never launch a scout just to fill the map.
