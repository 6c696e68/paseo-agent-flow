# Worktree: isolation for parallel builders, a requested branch, or an unattended run

Needs a git repo on a named branch with an empty `git status --short`, because a worktree starts from a commit and leaves uncommitted work behind. It also lacks ignored files (dependencies, .env, caches) unless `paseo.json` worktree.setup installs them or `.worktreeinclude` copies them. If any of this is missing, say so and run the tickets one after another in the tree.

## Parallel tickets

1. Per ticket: `create_workspace {isolation: "worktree", mode: "branch-off", branchName: "paseo/<ticket>", baseBranch: "refs/heads/<current branch>"}`. A ticket that needs one closed ticket branches from `refs/heads/paseo/<that ticket>`; one that needs several waits until they are home.
2. Launch its children with that `workspaceId`. Paths in files stay relative to the repo root.
3. Close: run accept and `git status --short` in the worktree. A path outside files is a defect. Then commit there once: `git add -A && git commit -m "<goal>"`.
4. Bring it home, from the user's tree: `git -C <worktree> diff --binary HEAD~1 HEAD | git apply`. The change lands uncommitted, as if built there. A patch that does not apply changes nothing: blocked, name the files.

## One branch for the whole task

For a branch or PR the user asked for, and for every unattended run: one worktree on `paseo/<task>`, tickets in order, one commit per closed ticket, nothing brought home. The report names the branch. Push or open a PR only on the user's word.

## Limits

Commit only on `paseo/*` branches. Never force, never delete a branch. Use `archive_workspace` once the change is home or the branch is in the report; if it answers blocked, report that.
