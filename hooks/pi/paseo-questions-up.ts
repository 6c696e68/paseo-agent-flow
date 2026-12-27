// Paseo chain guard for pi sessions started by Paseo (env PASEO_AGENT_ID).
// QUESTIONS UP: a Paseo child agent (Peer / Reviewer / Scout) never asks the user directly.
//   Nobody watches child sessions, so a question card there blocks the whole job.
// REPORT: a child reports only by ending its turn with the packet as its final message; the
//   finish notification delivers it to Lead. A child send_agent_prompt would wake Lead a second
//   time with the same packet, so children never send (direct or via codemode).
// LAUNCH: `paseo run` / `paseo send` (CLI) register no finish subscription, so a child launched
//   or resumed that way finishes silently. Lead uses the paseo MCP tools.
// A child has a `paseo.parent-agent-id` label in ~/.paseo/agents/*/<id>.json.
// pi sessions not started by Paseo are untouched.
// @ts-nocheck

import { readdirSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const AGENTS_DIR = join(process.env.PASEO_HOME || join(homedir(), ".paseo"), "agents");
// ask_user (pi-ask-user), ask_user_question (rpiv), question / questionnaire, AskUserQuestion, plan approval
const ASK_TOOL = /^(ask|question|questionnaire|ask_?user.*|.*user_?question.*|exit_?plan_?mode|plan_?(exit|enter|approve))$/i;
const SEND_TOOL = /(^|__|_)send_agent_prompt$/;
const CREATE_TOOL = /(^|__|_)create_agent$/;
// Command position only, so `rg "paseo run" notes.md` passes.
const CMD_POS = String.raw`(?:^|[;&|(\x60\n]|\$\(|\b(?:do|then|else|xargs|exec|env|time|nohup)\s)\s*(?:\w+=\S*\s+)*(?:\S*/)?`;
const CLI_DISPATCH = new RegExp(CMD_POS + String.raw`paseo\s+(?:agent\s+)?(?:run|send)\b`);
// codemode runs JS that can call tools.mcp__paseo__* or a shell string, so check its code text too.
const CODE_TOOLS = new Set(["codemode", "execute"]);
const CODE_SEND = /send_agent_prompt/;
const CODE_CLI = /\bpaseo\s+(?:agent\s+)?(?:run|send)\s/;
const REPORT_RULE =
  "End your turn with the packet as your final message (IO keys, max 3000 characters, no tool call after it); " +
  "the finish notification delivers it to Lead. Children never send.";
const LAUNCH_RULE =
  "PASEO CHAIN LAUNCH: nothing in this shell command ran, so re-run its other parts on their own. `paseo run` / `paseo send` (CLI) register no finish subscription, so that child finishes " +
  "silently and you never get its packet. Use the paseo MCP tools create_agent / send_agent_prompt " +
  "with the full agent id (create_agent takes subscribe: true; send_agent_prompt takes no subscribe field, and if it returns subscribed: false call subscribe_agent once; in pi they are native tools, " +
  "found with tool_search if not active). If those tools are missing, stop and tell the user to restart this Lead session.";

let record: { found: boolean; parent: string | null } | undefined;

function lookup(agentId: string) {
  if (record?.found) return record;
  let dirs: string[] = [];
  try {
    dirs = readdirSync(AGENTS_DIR);
  } catch {
    return { found: false, parent: null };
  }
  for (const dir of dirs) {
    try {
      const rec = JSON.parse(readFileSync(join(AGENTS_DIR, dir, agentId + ".json"), "utf8"));
      record = { found: true, parent: rec?.labels?.["paseo.parent-agent-id"] || null };
      return record;
    } catch {
      continue;
    }
  }
  return { found: false, parent: null };
}

export function questionsUpReason(tool: string): string {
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

export default function (pi) {
  const agentId = (process.env.PASEO_AGENT_ID || "").trim();
  if (!agentId) return;

  pi.on("tool_call", async (event) => {
    // Paseo-launched pi exposes the paseo MCP as one proxy tool: mcp__paseo {tool, args}.
    const proxy = event?.toolName === "mcp__paseo" && event?.input && typeof event.input.tool === "string";
    const tool = proxy ? String(event.input.tool) : String(event?.toolName || "");
    const input = (proxy ? event.input.args : event?.input) || {};
    const isAsk = ASK_TOOL.test(tool);
    const isSend = SEND_TOOL.test(tool);
    const isCreate = CREATE_TOOL.test(tool);
    const cmd = tool === "bash" && typeof input.command === "string" ? input.command : null;
    const code = CODE_TOOLS.has(tool) && typeof input.code === "string" ? input.code : null;
    const cliHit = (cmd !== null && CLI_DISPATCH.test(cmd)) || (code !== null && CODE_CLI.test(code));
    const codeSend = code !== null && CODE_SEND.test(code);
    if (!isAsk && !isSend && !isCreate && !cliHit && !codeSend) return;

    const who = lookup(agentId);
    if (!who.found) return;
    if (who.parent) {
      if (isAsk) return { block: true, reason: questionsUpReason(tool) };
      if (cliHit)
        return { block: true, reason: "PASEO CHAIN REPORT: a child never runs `paseo run` or `paseo send`. " + REPORT_RULE };
      if (isSend || codeSend)
        return { block: true, reason: "PASEO CHAIN REPORT: children never call send_agent_prompt. " + REPORT_RULE };
      return;
    }
    // Lead (root Paseo agent)
    if (cliHit) return { block: true, reason: LAUNCH_RULE };
    // Paseo 0.22: create_agent takes subscribe and rejects notifyOnFinish; send_agent_prompt takes neither.
    if (isSend || isCreate) delete input.notifyOnFinish;
    if (isSend) delete input.subscribe;
    if (isCreate && input.subscribe === false) input.subscribe = true; // the only wake
  });
}
