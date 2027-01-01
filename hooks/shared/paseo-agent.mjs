// Who a Paseo agent is, read from ~/.paseo/paseo.db (one JSON file per agent before 2027-01-01).
// Shared by the opencode plugins and the Pi extensions. Unknown or unreadable: { found: false }, callers fail open.
// The sqlite3 program is used because Node and Bun have different SQLite modules.
import { execFileSync } from "node:child_process";
import { homedir } from "node:os";
import { join } from "node:path";

function find(where) {
  const db = join(process.env.PASEO_HOME || join(homedir(), ".paseo"), "paseo.db");
  try {
    const out = execFileSync("sqlite3", ["-readonly", "-cmd", ".timeout 1000", db, `SELECT record_json FROM agents WHERE ${where} LIMIT 1`],
      { encoding: "utf8", timeout: 2000, maxBuffer: 16e6, stdio: ["ignore", "pipe", "ignore"] });
    if (!out.trim()) return { found: false, parent: null };
    return { found: true, parent: JSON.parse(out).labels?.["paseo.parent-agent-id"] || null };
  } catch {
    return { found: false, parent: null };
  }
}

const safe = (id) => /^[\w-]+$/.test(String(id ?? ""));
export const byAgent = (id) => (safe(id) ? find(`id = '${id}'`) : { found: false, parent: null });
export const bySession = (id) =>
  safe(id)
    ? find(`json_extract(record_json, '$.runtimeInfo.sessionId') = '${id}' OR json_extract(record_json, '$.persistence.sessionId') = '${id}'`)
    : { found: false, parent: null };
