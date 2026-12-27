# AGENTS.md

You are an AI agent. This file has two parts: installing the flow for a user, and editing this repo.

# Install the flow

Goal: this flow active in the user's Paseo host, nothing else changed, and a way back.

Rules while you install:

- `config.json` holds credentials. Never print it, never copy it anywhere except the backup the installer makes.
- Never change the model of a profile that already exists.
- Never restart the Paseo daemon; it may be running you. `paseo reload` is enough and the installer calls it.
- Ask the user once, with everything in one message. Then finish.
- If you are a child agent (your first message starts with `role:`), stop and report: a top-level session has to do this.

## 1. Look

```bash
paseo --version && python3 --version
paseo daemon status --json      # use "home" from the output as --home if it is not ~/.paseo
git clone https://github.com/6c696e68/paseo-agent-flow ~/paseo-agent-flow && cd ~/paseo-agent-flow
python3 install.py plan
```

`plan` writes nothing. It lists the prompt change, each profile as kept, updated, created or `needs a model`, and the files.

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

One message to the user: the plan in short, your recommendation on the old prompt, the models you propose, the context limit (120,000 tokens unless they want another), and whether to install hooks. Hooks are optional. They refuse a few forbidden actions in Claude Code, OpenCode and Pi ([hooks/README.md](hooks/README.md)). Recommend them for the tools the user actually uses.

## 5. Apply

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

## Without Python

Replace the three `{{...}}` names in `flow/core.md` and `flow/lead.md` (`FLOW_DIR`: where you put the `flow` folder, for example `~/.paseo/flow` as an absolute path; `BACKUP_DIR`: any folder outside the project; `CONTEXT_CAP`: 120000). Copy the `flow` folder there, then put the text of `core.md` into the host setting "Append system prompt" and create the profiles of `profiles/profiles.json` under Settings, Host, Agent profiles.

# Edit this repo

- `flow/core.md` is paid for by every request of every agent. Keep it under 1,900 tokens (characters / 4). A rule for one situation belongs in a playbook.
- One rule in one place. Do not repeat a rule of `core.md` in `lead.md` or a profile note.
- Numbers in `flow/lead.md` section 1 are enforced by `hooks/claude/paseo-lead-read-budget.py`; change both.
- A change to a rule also updates `docs/guide.md` and `docs/guide.vi.md`. English and Vietnamese pages say the same.
- No model names, personal paths, keys or project names in any file.
- Check: `python3 -m unittest discover -s tests`.
