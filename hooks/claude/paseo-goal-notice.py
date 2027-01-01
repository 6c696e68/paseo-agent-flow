#!/usr/bin/env python3
"""UserPromptSubmit hook: warn when the user sets /goal on a Paseo root agent (Lead). Never blocks.

/goal starts a new turn after every turn. It waits for Claude Code's own background work, but Paseo
children are not seen as such, so Lead is woken with nothing to do and re-reads its whole window.
"""

import json
import os
import re
import sys

import paseo_agent

GOAL = re.compile(r"^\s*/goal\s+(?!(?:clear|stop|off|reset|none|cancel)\s*$)\S", re.I)
USER = (
    "Paseo: child agents wake the Lead by themselves when they finish. /goal makes it run empty waiting turns "
    "that cost tokens. If this task is split over several agents, run /goal clear once the Lead starts dispatching."
)
LEAD = (
    "The user set /goal. If you take the TEAM route, tell them once, at the first dispatch, that children wake "
    "you by themselves and that `/goal clear` saves tokens. On SOLO say nothing about it."
)


def main():
    agent = os.environ.get("PASEO_AGENT_ID", "").strip()
    if not agent:
        return
    prompt = json.load(sys.stdin).get("prompt")
    if not isinstance(prompt, str) or not GOAL.match(prompt):
        return
    if paseo_agent.parent(agent):
        return
    print(json.dumps({
        "systemMessage": USER,
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": LEAD},
    }, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a notice must never break a prompt
    sys.exit(0)
