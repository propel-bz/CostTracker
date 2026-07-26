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

# (#3, 2026-07-26 audit) The check above only ever saw the literal Bash command
# string — a plain `python3 script.py` defeated it completely even when
# script.py itself referenced Sonic and issued writes, since neither regex ever
# looked inside the file being executed. This widens coverage to the CONTENTS
# of any locally-readable *.py/*.sh file this command appears to hand to an
# interpreter — it does NOT close the gap. Still a heuristic: it cannot see
# into files fetched/generated at runtime, piped from stdin, base64-decoded, or
# otherwise assembled dynamically, and it remains Bash-matcher-only (any
# non-Bash code-execution path is outside this hook's reach entirely). The
# read-only DB role + bounded statement_timeout (worker/db/sonic.py, genuinely
# exercised by tests/test_sonic_connection.py's real write/DDL attempts) is the
# actual enforcement layer regardless of whether this heuristic catches a
# given case — see ADR-0001 and this audit's own "held up well" findings.
#
# `tests/` and `.claude/` are excluded from this content scan (live-confirmed
# necessary while writing this fix: `bash -n .claude/hooks/guard-prod-db-
# writes.sh` and `pytest tests/test_sonic_connection.py` both false-positived
# without this exclusion — the former is this guard's own source discussing
# its own patterns, the latter is the test suite that deliberately attempts
# real INSERT/UPDATE/DELETE against a Sonic-shaped DSN to PROVE the read-only
# guarantee holds). Both directories are reviewed, version-controlled project
# infrastructure, not the ad-hoc "an agent writes and runs a one-off script"
# scenario this widening targets — narrowing scope here trades a small amount
# of theoretical coverage for not blocking ordinary development on this repo.
#
# A *.py/*.sh TOKEN ONLY COUNTS AS "BEING EXECUTED" (live-confirmed necessary,
# same session: a plain `grep pattern sonic_source_adapters.py
# poc_azure_cost_usage.py` false-positived here at first, since those two
# large, legitimate root-level source files both happen to contain a Sonic
# reference and a write-shaped keyword somewhere in their own comments/
# docstrings -- grep READS a file, it doesn't execute it) if it is either
# the command's own first word (argv[0], e.g. `./script.py ...`) or the
# nearest non-flag word before it is a known interpreter (`python`/`python3`/
# `python3.x`/`bash`/`sh`/`source`/`.`). Anything else referencing a *.py/
# *.sh path as a plain argument -- grep, cat, rm, chmod, pytest collecting a
# test file, etc. -- is not scanned.
read -ra _tokens <<< "$command"
_n=${#_tokens[@]}
for ((_i = 0; _i < _n; _i++)); do
  candidate="${_tokens[$_i]//[\'\"]/}"
  case "$candidate" in
    *.py|*.sh) ;;
    *) continue ;;
  esac
  case "$candidate" in
    tests/*|.claude/*) continue ;;
  esac

  is_exec_target=0
  if [ "$_i" -eq 0 ]; then
    is_exec_target=1
  else
    _j=$((_i - 1))
    while [ "$_j" -ge 0 ]; do
      prev="${_tokens[$_j]}"
      case "$prev" in
        -*) _j=$((_j - 1)); continue ;;
      esac
      case "$prev" in
        python|python3|python3.*|python2|bash|sh|source|.)
          is_exec_target=1
          ;;
      esac
      break
    done
  fi

  if [ "$is_exec_target" -eq 1 ] && [ -f "$candidate" ] \
    && grep -qiE "$sonic_ref" "$candidate" 2>/dev/null \
    && grep -qiE "$write_sql" "$candidate" 2>/dev/null; then
    echo "BLOCKED by guard-prod-db-writes.sh: this command executes '$candidate', which itself references the Sonic database connection AND contains a write/DDL-shaped SQL keyword. Writes to Sonic production are never permitted from this repo (ADR-0001: read-only boundary). If this is a false positive (the file only mentions these keywords in a comment/string, or references a different, non-Sonic database), route the actual verification through db-safety-auditor instead of running it directly." >&2
    exit 2
  fi
done

exit 0
