# Report: where an agent team spends its quota, and what we changed

English | [Tiếng Việt](report.vi.md)

December 2026

## Summary

1. **Session length decides the cost.** The largest 10% of sessions made 73% of it. Most of the money of the Lead and of the builders went into requests with more than 150,000 tokens of context.
2. **A context limit is the strongest lever.** Replaying 30 days of real requests with a limit of 120,000 tokens costs 26 to 32% less.
3. **The prompt matters less than expected.** Taking the Lead's rules out of the child agents saves about 3% of their cost. It is still worth doing, because it costs nothing and gives the models fewer rules to mix up.
4. **A provider without prompt caching is expensive.** On this host, sessions without cache hits made 22% of the cost with 8% of the requests.

## How it was measured

The data is the request log of one Paseo host over 30 days: about 1,000 sessions and 50,000 requests, on several providers. For each request the log has the fresh input, cache read, cache write and output tokens.

To compare models, tokens are weighted the way providers price them: input 1, cache read 0.1, cache write 1.25, output 5. "Cost" in this report means that weighted sum, not money.

Limits of the data:

- One host, one user, mostly coding work. Yours may differ; `tools/usage_report.py` shows your numbers.
- Roles are read from session titles. For about 480 sessions the title did not name a role, so it was guessed from keywords.
- Zero cache hits may mean that a provider does not cache, or only that it does not report it.

## Where the cost goes

| Role | Share of cost | Requests per session, median | Context per request, median | Cost above 150k context |
|---|---|---|---|---|
| Lead and other top-level sessions | 38% | 6 | 175k | 70% |
| Builders | 47% | 24 to 58 | 113k to 140k | 44 to 64% |
| Reviewers | 12% | 14 to 20 | 56k to 66k | 20 to 54% |
| Scouts | 2% | 10 to 14 | 58k to 69k | 1 to 5% |
| Docs | 0.4% | 73 | 105k | 33% |

Three things stand out.

**Few sessions carry the cost.** The top 1% of sessions made 29% of it, the top 5% made 62%.

**Most top-level sessions are tiny.** 58% had at most 10 requests. Loading a full team process for each of them is waste.

**Scouts are cheap.** Reading a large area through a scout costs little and keeps that text out of the Lead's context, where it would be paid for on every later request.

## What a context limit would save

The replay walks through the real requests. When the context passes the limit, it pretends that a new session takes over. The takeover is paid for: a summary, the first prompt, and 15,000 to 30,000 tokens to read files again.

| Limit | All sessions | Lead | Child agents |
|---|---|---|---|
| 100k | 25 to 34% | 28 to 38% | 23 to 32% |
| **120k** | **26 to 32%** | **29 to 37%** | **24 to 30%** |
| 150k | 25 to 29% | 29 to 33% | 23 to 26% |
| 200k | 20 to 22% | 24 to 27% | 17 to 19% |

We chose 120,000 because it holds up when handoffs are expensive. If a new session has to read 45,000 tokens again, a limit of 100,000 saves nothing, while 120,000 still saves 19%. At 80,000 the result swings from 35% saved to 18% lost, so lower limits are a gamble.

This is an estimate. It assumes the new session does the same work in the same number of requests, and that every session obeys the limit. A handoff can also lose knowledge, which a replay cannot see.

## What we changed

| Before | Now | Why |
|---|---|---|
| One prompt of 7,400 tokens in every agent, 59% of it only for the Lead | 1,700 tokens for all; the Lead's playbook is a file | Children paid for rules they had to ignore |
| Rare cases always loaded | Five playbooks, read when the case occurs | Most tasks never need them |
| Two files or any logic change started a team | The Lead works alone up to 3 files if one check proves the result | A team has a fixed price: two agents, their first prompts, several wake-ups of the Lead |
| A builder could be reused for four tickets | New ticket, new builder; the size is checked before a resume | Old context is paid for on every request |
| Strict review for some paths | Strict for named risks at any size; no review where a check proves the change | Review effort goes where a mistake is expensive |
| Profile notes of 2,400 tokens, loaded with every profile list | 200 tokens | They repeated the role rules |
| UI work checked only by its builder | A reviewer opens the running screen | In our test it found the planted layout bug |
| Web research by the most expensive agent | A Researcher | Keeps web pages out of the Lead's context |
| No rule for quota | A warning at 50%, one child at a time at 95%, no launch at 100% | All cheap roles can share one quota |
| No unattended mode | A contract, a log, parked questions, stop conditions | Work can go on without guessing what the user wants |

Roles are named in the first line of a packet (`role: peer`). We first planned to put the Lead's rules into the Lead profile. The host's records showed that top-level sessions are often started without that profile, on several providers. The Lead would have lost its rules without any error.

## Compared with a "mini company" of six agents

This work started with a [widely shared post](https://x.com/poteto/status/2116576229319233596) about six agents that work like a company: chief of staff, researcher, builder, designer, verifier and night shift. We compared the design, not the product. We could not open the post itself. Of the pages it lists, we read [How to be like poteto](https://thoughtfulbits.ai/how-to-be-like-poteto) and [Small, strong bot team](https://thegrokbotguide.com/tips/small-strong-bot-team/). Neither mentions the six roles, the 36 prompts or the alerts at 50% and 80%.

| Idea | Here |
|---|---|
| One contact person | The Lead |
| Independent verification | Reviewer, Reviewer-strict, Reviewer-ui. They rerun the check instead of trusting the report |
| Research as its own job | Researcher |
| Usage alerts | The quota rule |
| Night shift | A mode of the Lead, not another agent |
| Never touch the main branch | Worktrees for parallel builders and unattended runs |
| Designer with three proposals | Not included. A design skill does this better than a permanent role |
| More agents and prompts | Not adopted. Every agent has a fixed price |

## What was tested

The flow was installed on the host it was measured on, and checked in new sessions.

| Test | Result |
|---|---|
| First request of a child agent, without its packet | 21,200 tokens before, 15,900 now: 25% less. Same provider, model and folder |
| A cheap model installs the flow, given only `AGENTS.md` and a temporary home | Done without help. It kept the existing model and did not print the test password. It also reported several unclear places in the guide; we changed the guide and the installer because of them |
| A small question in a new session | One answer, no files loaded, no agents |
| "A feature across 12 files, with billing" | Team route with strict review. The first version of the rule let the model plan before it had read the playbook, so we made the rule stricter. After that it named the playbook as its first step |
| "Do this overnight" | Posted the contract with finish condition, limits and stop conditions, then stopped as asked |
| Reviewer-ui on a page with a planted layout bug | Found the bug and reported nothing false |
| Install, verify, uninstall on a copy of the real configuration | Configuration identical to the original afterwards |
| Reviews before publishing | Strict reviewers found nine problems in the installer and its tests, a docs reviewer ten in the prompts and guides. All are fixed |

Not tested yet:

- **The saving from the context limit in daily use.** 26 to 32% is a replay. Compare your own numbers with `tools/usage_report.py` after two weeks.
- **Real overnight runs.** We only checked how a run starts.
- **Quota rules at a real limit.** No quota ran out during the tests.
- **Packet formats with weak models.** In one test a cheap model gave correct answers in the wrong line format.

## What is left to you

- **Models.** Give Peer-strong and Reviewer-strict other models than Peer and Reviewer. If they are the same, strict review only adds a second look by the same eyes.
- **A second quota.** If all child roles use one plan, the whole team stops when it runs out.
- **Tools.** Each connected MCP server adds its tool descriptions to the first prompt of every agent. On this host the first request of most sessions had 22,000 to 50,000 tokens, depending on the coding tool (the child in the test above is at the low end). That is far more than these rules. Remove servers that you do not use.

## Tuning run, 2027-01-01 to 2027-01-02

After the report above, the flow was tuned and measured once more.

All numbers come from a lab: one task (a dialog that changes a balance, with a stand-in backend), the same prompt and fixture for every chain. No real project run has been measured with the tuned flow yet. "K" = thousand tokens weighted by price (cache read 0.1, cache write 1.25, input 1, output 5), summed over the Lead and all children of a chain.

| flow | chains | cost of each chain | mean | minutes |
|---|---|---|---|---|
| before the run | 3 | 1778K, 2913K, 1976K | 2222K | 55, 106, 65 |
| tuned, no rules check | 4 | 1024K, 1274K, 1365K, 1079K | 1186K (-47%) | 27, 28, 28, 18 |
| tuned, with the rules check for RISK tickets (what is published) | 3 | 1765K, 1912K, 1859K | 1845K (-17%) | 34, 32, 34 |

- Every tuned chain without the check was cheaper than every chain before (exact test 1/35 = 0.029).
- Browser runs per chain 30, 49, 44 before; 15, 23, 13, 14 tuned. Failed ones 23, 28, 23 before; 8, 14, 4, 7 tuned.
- A task without a RISK area (a refunds page) on the TEAM route: 495K, 398K, 479K; no rules check is launched there.

Quality, each build judged by a fresh strict reviewer with one neutral packet:

| measure | before | tuned, no check | tuned, with the rules check |
|---|---|---|---|
| builds with a proven double send of the money request | 3 of 3 | 4 of 4 | 0 of 3, two reviews each |
| other blockers, first review | 3, 4, 4 | 2, 2, 1, 0 | 2, 2, 2 |
| hidden checks of the lab | 33 or 34 of 34, 2 of 2 | the same | the same |

- 0 of 3 against 7 of 7 without a check: exact test 1/120 = 0.008. The check costs about 57K per task.
- A longer form of the rules check was tried and dropped: 1 of 3 builds still had the double send, at 1841K, 2068K and 3627K.
- A closing review after the fix round was tried and dropped: 3 of 4 fixed builds still had a proven fault, 380K to 540K per build.
- Samples are small (3 or 4 chains per row, one task): the direction is clear, the exact numbers may move.

Tools:

- `ui-check.py` on 56 known-answer cases: the version before the run got 2 right, refused 40 (step kinds it did not have) and gave 2 wrong verdicts; the published version gets 57 of 57, also on pages built of web components.
- Screen reviewers on the cheap model: before the rules 19 of 19 real sessions ran past 15 minutes (median 39) and 17 never used `ui-check.py`; after, 0 of 14 lab sessions ran past 15 minutes (median 4.7).
- Test cases of the six tools 131 before, 330 now. Seeded faults that the suites notice: lead hook 93 -> 182 of 206, flow-report 88 -> 188 of 247, safe-backup 63 -> 90 of 115, packet-lint 45 -> 83 of 94, heavy 10 -> 26 of 27, ui-check 205 of 214 (not measured before).
