// Paseo chain guard for opencode sessions started by Paseo.
// QUESTIONS UP: a Paseo child agent (Peer / Reviewer / Scout) never asks the user directly.
//   Nobody watches child sessions, so a question card there blocks the whole job.
// REPORT: a child reports only by ending its turn with the packet as its final message; the
//   finish notification delivers it to Lead. A child send_agent_prompt would wake Lead a second
//   time with the same packet, so children never send.
// LAUNCH: `paseo run` / `paseo send` (CLI) register no finish subscription, so a child launched
//   or resumed that way finishes silently. Lead uses the paseo MCP tools.
// Sessions not started by Paseo are untouched.
import { readdirSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const ASK_TOOLS = new Set(["question", "plan_exit", "plan_enter"]);
const SHELL_TOOLS = new Set(["bash", "shell"]);
const CODE_TOOLS = new Set(["execute", "codemode"]);
const AGENTS_DIR = join(process.env.PASEO_HOME || join(homedir(), ".paseo"), "agents");
// Command position only, so `rg "paseo run" notes.md` passes.
const CMD_POS = String.raw`(?:^|[;&|(\x60\n]|\$\(|\b(?:do|then|else|xargs|exec|env|time|nohup)\s)\s*(?:\w+=\S*\s+)*(?:\S*/)?`;
const CLI_DISPATCH = new RegExp(CMD_POS + String.raw`paseo\s+(?:agent\s+)?(?:run|send)\b`);
const CODE_SEND = /send_agent_prompt/;
const CODE_CLI = /\bpaseo\s+(?:agent\s+)?(?:run|send)\s/;
const REPORT_RULE =
  "End your turn with the packet as your final message (IO keys, max 3000 characters, no tool call after it); " +
  "the finish notification delivers it to Lead. Children never send.";
const cache = new Map(); // sessionID -> { paseo: boolean, parent: string|null, at: ms }

function lookup(sessionID) {
  const hit = cache.get(sessionID);
  if (hit && (hit.paseo || Date.now() - hit.at < 60000)) return hit;
  let found = { paseo: false, parent: null, at: Date.now() };
  let dirs = [];
  try {
    dirs = readdirSync(AGENTS_DIR);
  } catch {
    return found;
  }
  outer: for (const dir of dirs) {
    let files = [];
    try {
      files = readdirSync(join(AGENTS_DIR, dir));
    } catch {
      continue;
    }
    for (const file of files) {
      if (!file.endsWith(".json")) continue;
      let rec;
      try {
        const text = readFileSync(join(AGENTS_DIR, dir, file), "utf8");
        if (!text.includes(sessionID)) continue;
        rec = JSON.parse(text);
      } catch {
        continue;
      }
      if (rec?.runtimeInfo?.sessionId !== sessionID && rec?.persistence?.sessionId !== sessionID) continue;
      found = { paseo: true, parent: rec?.labels?.["paseo.parent-agent-id"] || null, at: Date.now() };
      break outer;
    }
  }
  cache.set(sessionID, found);
  return found;
}

function questionsUp(tool) {
  return (
    `PASEO CHAIN QUESTIONS UP: you are a Paseo child; only Lead talks to the user, and a question shown ` +
    `here blocks the job because nobody watches this session. Do not call ${tool}. ` +
    `Return a question packet to Lead instead, with the full context so Lead can verify and decide without ` +
    `asking back: status question; blockers = one line per question: question | why it blocks | options, each ` +
    `with its effect | recommended default and why; evidence = path:start-end | fact for every fact it rests on, ` +
    `plus the command and output that showed the problem; changed = every edited path with what changed; ` +
    `done = what is finished and verified; remaining = what is left and what depends on the answer; unknowns = ` +
    `what you did not check. End the turn with that packet as your final message; the finish notification ` +
    `brings it to Lead (never send_agent_prompt). Lead verifies it, answers or asks the user, and resumes you ` +
    `with the answer. If the doubt is minor, take the safer option, note it in unknowns and continue.`
  );
}

const LAUNCH_RULE =
  "PASEO CHAIN LAUNCH: nothing in this shell command ran, so re-run its other parts on their own. `paseo run` / `paseo send` (CLI) register no finish subscription, so that child finishes " +
  "silently and you never get its packet. Use the paseo MCP tools create_agent / send_agent_prompt " +
  "with the full agent id (create_agent takes subscribe: true; send_agent_prompt takes no subscribe field, and if it returns subscribed: false call subscribe_agent once). If those tools are missing from your tool list, stop and " +
  "tell the user to restart this Lead session.";

// One guard for both plugin APIs. Throwing blocks the tool call.
function guard(toolName, args, sessionID) {
  const tool = String(toolName || "");
  args = args || {};
  const isAsk = ASK_TOOLS.has(tool);
  const isSend = /(^|_)send_agent_prompt$/.test(tool);
  const isCreate = /(^|_)create_agent$/.test(tool);
  const cmd = SHELL_TOOLS.has(tool) && typeof args.command === "string" ? args.command : null;
  const code = CODE_TOOLS.has(tool) && typeof args.code === "string" ? args.code : null;
  const cliHit = (cmd !== null && CLI_DISPATCH.test(cmd)) || (code !== null && CODE_CLI.test(code));
  const codeSend = code !== null && CODE_SEND.test(code);
  if (!isAsk && !isSend && !isCreate && !cliHit && !codeSend) return;
  if (!sessionID) return;

  const who = lookup(String(sessionID));
  if (!who.paseo) return;
  if (who.parent) {
    if (isAsk) throw new Error(questionsUp(tool));
    if (cliHit) throw new Error("PASEO CHAIN REPORT: a child never runs `paseo run` or `paseo send`. " + REPORT_RULE);
    if (isSend || codeSend)
      throw new Error("PASEO CHAIN REPORT: children never call send_agent_prompt. " + REPORT_RULE);
    return;
  }
  // Lead (root Paseo agent)
  if (cliHit) throw new Error(LAUNCH_RULE);
  // Paseo 0.22: create_agent takes subscribe and rejects notifyOnFinish; send_agent_prompt takes neither.
  if (isSend || isCreate) delete args.notifyOnFinish;
  if (isSend) delete args.subscribe;
  if (isCreate && args.subscribe === false) args.subscribe = true; // the only wake
}

// opencode v1 plugin API
const PaseoQuestionsUp = async () => ({
  "tool.execute.before": async (input, output) => guard(input?.tool, output?.args, input?.sessionID),
});

export default {
  id: "paseo-questions-up",
  server: PaseoQuestionsUp,
  // opencode v2 plugin API (2.x calls only setup)
  async setup(ctx) {
    await ctx.tool.hook("execute.before", (event) => {
      guard(event?.tool, event?.input, event?.sessionID ?? event?.sessionId ?? event?.session?.id);
    });
  },
};
