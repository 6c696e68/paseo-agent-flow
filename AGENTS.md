# AGENTS.md

You are an AI agent. This file has two parts: installing the flow for a user, and editing this repo.

# Install the flow

Goal: this flow active in the user's Paseo host, nothing else changed, and a way back.

Rules while you install:

- `config.json` holds credentials. Never print it, never copy it anywhere except the backup the installer makes.
- Never change the model of a profile that already exists, unless the user agrees to `--replace-models`.
- Never restart the Paseo daemon; it may be running you. `paseo reload` is enough and the installer calls it.
- Ask the user once, with everything in one message. Then finish.
- If you are a child agent (your first message starts with `role:`), stop and report: a top-level session has to do this.

## 1. Look

The default is the whole flow, exactly as the author runs it: the command `full`.

```bash
paseo --version && python3 --version
paseo daemon status --json      # use "home" from the output as --home if it is not ~/.paseo
git clone https://github.com/6c696e68/paseo-agent-flow ~/paseo-agent-flow && cd ~/paseo-agent-flow
python3 install.py full --dry-run
```

It writes nothing. It lists every change, what of the user stays as it is, and a line `missing:` for each program this machine lacks:

| Needed | For |
|---|---|
| Claude Code, signed in, and `jq` | Lead (in Code Mode), Peer-strong, Reviewer, Reviewer-strict |
| OpenCode, signed in to OpenCode Go | Scout, Scout-analyze, Peer, Secretary |
| Pi, signed in to OpenCode Go | Researcher, Reviewer-ui |
| `sqlite3` | the OpenCode and Pi hooks |
| Python with Playwright and its Chromium | `ui-check.py` |

Check that the models exist here: `paseo provider ls`, then `paseo provider models <provider> --thinking` against `profiles/models.full.json`. Install what is missing with the user's agreement. A sign-in is theirs to do. Is a provider not available to them, copy `profiles/models.full.json` to `models.json`, change only those roles by section 3, and pass `--models models.json`.

Then ask once (section 4), run `python3 install.py full` with the agreed options, and go on with section 6. Sections 2 and 3 are for hosts that have a prompt, profiles or other models of their own. Only if the user wants single parts: `apply` in section 5.

Tell the user before you install: the profiles of `full` run without permission prompts (`bypassPermissions`, `auto_accept`), since nobody watches a child session. Somebody who does not want that changes `modeId` in `models.json`.

`full` keeps a model, rule section or file the user already has and says so. To get the same flow as the author, offer these:

- `--replace-models`: also sets the models of role profiles that exist. `uninstall` puts them back.
- `--replace-prompt`, `--drop-profile-prompts`: section 2.
- Rule files reported as `kept`: compare them with `rules/` and propose what to merge.

## 2. An existing prompt

The flow goes into the config key `daemon.appendSystemPrompt`, between two marker lines. Text that is already there stays, unless you pass `--replace-prompt`.

Read only these two keys; they hold no credentials:

```bash
paseo daemon config get daemon.appendSystemPrompt      # add --home if needed
paseo daemon config get daemon.agentProfiles
```

| The old prompt | Do |
|---|---|
| is empty, or only about style, language or project facts | nothing, it stays |
| only defines agent roles, a lead or a dispatch process | recommend `--replace-prompt`. Two processes in one prompt contradict each other |
| mixes both | put the lines to keep in a file and use `--keep-text FILE` instead. Show the user which lines go |

In the last two cases the old text is saved, and `uninstall` puts it back.

Profiles named like the ones here may have a `systemPrompt` of their own. The flow already has a block for each role, so recommend `--drop-profile-prompts`, unless that prompt says something the block does not. `uninstall` restores it.

## 3. Models

Profiles the user already has keep their models. For each profile listed as `needs a model`, look at what is there:

```bash
paseo provider ls
paseo provider models <provider> --thinking
```

Then write `models.json` in the repo folder (git ignores it):

```json
{
  "cheap":  {"provider": "<provider>", "model": "<model>", "modeId": "<mode>", "thinkingOptionId": "<level>", "options": {"auto_accept": true}},
  "strong": {"provider": "<provider>", "model": "<model>", "modeId": "<mode>"},
  "reviewer-strict": {"provider": "<another provider>", "model": "<model>", "modeId": "<mode>"}
}
```

An entry with a role id wins over `cheap` and `strong`; `default` is the last resort. Use only values the provider lists; `thinkingOptionId` and `options` are optional. Set `modeId` whenever the provider has modes: a child runs with nobody watching, so it needs one that does not stop to ask for permission. Pi has no modes.

Good choices:

- cheap: a fast model with prompt caching. It serves scouts, Peer, Reviewer, Reviewer-ui, Researcher and Secretary. Without caching every request pays the full price for the whole conversation.
- strong: the best model the user wants to pay for. It serves Lead, Peer-strong and Reviewer-strict. The Lead profile is only a shortcut: every session the user starts is a Lead, whatever its model.
- Peer-strong and Reviewer-strict on different models, so one does not repeat the blind spots of the other.
- At least one role on a second provider, so work can go on when one quota is empty.
- Researcher needs web search. Reviewer-ui needs browser tools or a browser command-line tool.

## 4. Ask once

One message to the user: the plan in short, your recommendation on the old prompt, the models you propose, the context limit (120,000 tokens unless they want another), and every `kept` or `missing:` line that makes this host differ from the author's. `full` installs the hooks for Claude Code, OpenCode and Pi ([hooks/README.md](hooks/README.md)); with `apply` they are optional. The installer stops on a backup folder that holds files and no `.safe-backup` marker; if the user wants that folder, run `touch <folder>/.safe-backup`, after telling them that folders in it whose name starts with a date more than 7 days back will then be removed.

## 5. Single parts with `apply`

```bash
python3 install.py apply --models models.json      # plus --home, --replace-prompt or --keep-text, --drop-profile-prompts,
                                                   # --hooks claude,opencode,pi, --context-cap N as agreed
python3 install.py verify                          # with the same --home; it remembers the other options
```

If `apply` fails it has changed nothing, or it names the backup. Report the message; do not edit `config.json` by hand.

## 6. Check it live

Sessions that are open keep their old prompt, yours included. Ask the user to open a new session in Paseo and to send it these two messages:

1. Any small question. It answers alone, without loading files or launching agents.
2. "Which route would you take to add a feature across 12 files, and what do you read first?" It names the TEAM route and `lead.md`.

## 7. Report

Tell the user what changed, which profiles still need a model, the backup path, and how to undo: `python3 install.py uninstall`, with `--home` if you used it. The cloned folder is needed for that.

## Plugins

The flow runs without any plugin. The author also uses `paseo-smart-session` (npm), which keeps a state file per session and asks for a compaction in time; the Lead playbook names its folder for the ledger. It is third-party code: offer it, do not install it unasked.

## Without Python

Replace the three `{{...}}` names in `flow/core.md` and `flow/lead.md` (`FLOW_DIR`: where you put the `flow` folder, for example `~/.paseo/flow` as an absolute path; `BACKUP_DIR`: any folder outside the project; `CONTEXT_CAP`: 120000). `BACKUP_DIR` is also in `flow/bin/safe-backup`; create that folder with an empty file `.safe-backup` in it. Copy the `flow` folder there, make the files in `flow/bin` executable, then put the text of `core.md` into the host setting "Append system prompt" and create the profiles of `profiles/profiles.json` under Settings, Host, Agent profiles.

# Edit this repo

- `flow/core.md` is paid for by every request of every agent. Keep it under 3,000 tokens (characters / 4). A rule for one situation belongs in a playbook.
- One rule in one place. Do not repeat a rule of `core.md` in `lead.md` or a profile note.
- Numbers in `flow/lead.md` section 1 are enforced by `hooks/claude/paseo-lead-read-budget.py`; change both.
- A change to a rule also updates `docs/guide.md` and `docs/guide.vi.md`. English and Vietnamese pages say the same.
- No personal paths, keys or project names in any file. Model names only in `profiles/models.full.json` and `rules/opencode-agents/`.
- A file the flow needs is installed by `install.py` or `full.py`, with a test. `full` on an empty host must give the whole flow.
- Check: `python3 -m unittest discover -s tests`.
