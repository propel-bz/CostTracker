#!/usr/bin/env bash
# PreToolUse guard: blocks any Bash command that looks like it issues a write/DDL statement
# against the Sonic production database, regardless of which actor (subagent) issues it.
# Exit 2 blocks the call and the stderr message is fed back to the model as the denial reason;
# exit 0 allows it.
#
# This is a mechanical backstop, not a substitute for the db-safety-auditor review or for the
# Sonic-provisioned credential itself being a genuinely read-only role (the strongest guarantee,
# since it holds regardless of any code or hook bug). It specifically catches the case a code
# review can miss: an agent running a one-off, ad-hoc SQL command directly in the shell (psql,
# a raw python -c with psycopg2, etc.) rather than through the vetted, read-only-enforcing
# connection helper.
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

# Matches a reference to the Sonic DSN/host, either directly (a hardcoded host substring specific
# to Sonic's prod/dev Postgres naming) or indirectly via the env var this repo's own code uses to
# hold it (SONIC_DATABASE_URL / SONIC_DATABASE_REPLICA_URL).
sonic_ref='SONIC_DATABASE_URL|SONIC_DATABASE_REPLICA_URL|proddashboarddatabase|dashboarddev\.postgres\.database\.azure\.com|\.postgres\.database\.azure\.com'

# Write/DDL-shaped SQL keywords. Deliberately broad and case-insensitive — false positives here
# cost a rerun with an explicit sponsor override path; false negatives risk a real prod write.
write_sql='\b(INSERT|UPDATE|DELETE|ALTER|DROP|TRUNCATE|CREATE|GRANT|REVOKE|MERGE)\b'

if printf '%s' "$command" | grep -qiE "$sonic_ref"; then
  if printf '%s' "$command" | grep -qiE "$write_sql"; then
    echo "BLOCKED by guard-prod-db-writes.sh: this command references the Sonic database connection AND contains a write/DDL-shaped SQL keyword. Writes to Sonic production are never permitted from this repo (ADR-0001: read-only boundary) — the on-disk connection helper (worker/db/sonic.py) already enforces this at the session level; a raw command bypassing it is exactly the gap this guard exists to catch. If this is a false positive (e.g. SQL text that only mentions these keywords in a comment or string literal, not an executed statement), route the actual verification through db-safety-auditor instead of running it directly." >&2
    exit 2
  fi
fi

exit 0
