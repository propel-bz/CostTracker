#!/usr/bin/env bash
# PreToolUse guard for the SDLC swarm: blocks destructive/irreversible Bash commands
# regardless of which actor (subagent) issues them. Exit 2 blocks the call and the
# stderr message is fed back to the model as the denial reason; exit 0 allows it.
#
# This backs constitution.md rule 5 — it is the structural gate, not just the prompt
# instructions in devops.md.
set -euo pipefail

payload="$(cat)"

command="$(printf '%s' "$payload" | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
    print(data.get("tool_input", {}).get("command", ""))
except Exception:
    print("")
')"

blocklist='git push[^|&;]*(--force|-f\b)|git reset --hard|git clean -f|rm -rf|terraform destroy|pulumi destroy|cdk destroy|DROP (TABLE|DATABASE)|TRUNCATE'

if printf '%s' "$command" | grep -qiE "$blocklist"; then
  echo "BLOCKED by guard-destructive.sh: command matches a destructive-command pattern reserved for explicit, per-run sponsor confirmation (constitution.md rule 5). Get sponsor sign-off, then run it manually outside the swarm." >&2
  exit 2
fi

exit 0
