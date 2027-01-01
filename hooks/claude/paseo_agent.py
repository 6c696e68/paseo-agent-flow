"""Paseo's record of one agent, for the hooks here. None when unknown or not readable: hooks fail open."""
import glob
import json
import os
import sqlite3


def record(agent_id):
    home = os.environ.get("PASEO_HOME") or os.path.expanduser("~/.paseo")
    db = os.path.join(home, "paseo.db")
    try:
        if os.path.exists(db):  # since 2027-01-01; before that one JSON file per agent
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2)
            try:
                row = con.execute("SELECT record_json FROM agents WHERE id = ?", (agent_id,)).fetchone()
            finally:
                con.close()
            return json.loads(row[0]) if row else None
        for path in glob.glob(os.path.join(glob.escape(home), "agents", "*", glob.escape(agent_id) + ".json")):
            with open(path) as f:
                return json.load(f)
    except (sqlite3.Error, OSError, ValueError):
        pass
    return None


def parent(agent_id):
    return ((record(agent_id) or {}).get("labels") or {}).get("paseo.parent-agent-id")
