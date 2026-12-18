#!/usr/bin/env bash
# Creates a team and prints its API key. The key is shown only once: the database keeps
# its SHA-256 hash, which is what the gateway compares when a request comes in.
#
# Usage:  Project/k8s/create-team.sh <team-name> [daily-token-quota]
set -euo pipefail

NAME="${1:?usage: $0 <team-name> [daily-token-quota]}"
QUOTA="${2:-100000}"
NS=tokenwise

API_KEY="tw_$(openssl rand -hex 24)"
API_KEY_HASH="$(printf '%s' "$API_KEY" | sha256sum | cut -d' ' -f1)"

# values go in as psql variables (:'name'), so a weird team name cannot break the SQL
kubectl -n "$NS" exec -i statefulset/postgres -- sh -c \
  'psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
     -v name="$1" -v hash="$2" -v quota="$3"' sh "$NAME" "$API_KEY_HASH" "$QUOTA" <<'SQL'
INSERT INTO teams (name, api_key_hash, daily_token_quota)
VALUES (:'name', :'hash', :'quota'::bigint);
SQL

echo "Team \"$NAME\" created (daily quota: $QUOTA tokens)."
echo "API key (save it now, it cannot be shown again):"
echo "  $API_KEY"
