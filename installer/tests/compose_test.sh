#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT
pass=0; fail=0
t() { local name="$1"; shift; if "$@"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $name"; fi; }

cat >"$D/.env" <<'EOF'
POSTGRES_USER=test_owner
POSTGRES_PASSWORD=test-owner-password
POSTGRES_DB=athena
APP_DB_PASSWORD=test-app-password
TOTP_ENCRYPTION_KEY=test-totp-key
ATHENA_HOST=athena.test.lan
RETENTION_DAYS=90
SMTP_PASSWORD=test-smtp-password
EOF

docker compose -f "$ROOT/docker-compose.yml" --env-file "$D/.env" --profile tools config --format json >"$D/config.json" \
  || { echo "FAIL: docker compose config"; exit 1; }

# q EXPRESSION: true if a Python expression about the services (as s) is true.
q() { python3 -c "import json,sys; s=json.load(open(sys.argv[1]))['services']; sys.exit(0 if ($1) else 1)" "$D/config.json"; }

# L-1: the retention period in .env reaches the web app
t retention_from_env  q "s['api']['environment']['RETENTION_DAYS'] == '90'"

# L-2: the database container gets only what it needs
t db_env_exact        q "sorted(s['db']['environment']) == ['APP_DB_PASSWORD','POSTGRES_DB','POSTGRES_PASSWORD','POSTGRES_USER']"
t db_no_totp_key      q "'TOTP_ENCRYPTION_KEY' not in s['db']['environment']"
t db_no_smtp_password q "'SMTP_PASSWORD' not in s['db']['environment']"
t db_log_terse        q "'log_error_verbosity=terse' in s['db']['command']"
t caddy_no_secrets    q "list(s['caddy']['environment']) == ['ATHENA_HOST']"
t no_env_file         bash -c "! grep -Eq '^[[:space:]]*env_file:' '$ROOT/docker-compose.yml'"

# L-3: every container's logs are capped
t all_logs_capped     q "all(v.get('logging',{}).get('driver') == 'json-file' and v['logging'].get('options',{}).get('max-size') and v['logging']['options'].get('max-file') for v in s.values())"
t checked_all         q "set(s) >= {'db','api','mailer','caddy','migrate','web','webbuild','test'}"

# L-8: the web build runs as an ordinary user, with no extra powers, and can't change the source
t webbuild_not_root   q "s['webbuild']['user'].split(':')[0] not in ('', '0', 'root')"
t webbuild_no_caps    q "s['webbuild']['cap_drop'] == ['ALL']"
t webbuild_no_privs   q "'no-new-privileges:true' in s['webbuild']['security_opt']"
t webbuild_src_ro     q "[v['read_only'] for v in s['webbuild']['volumes'] if v['target'] == '/src'] == [True]"
t webbuild_one_mount  q "len(s['webbuild']['volumes']) == 1"
t webbuild_no_scripts q "'npm ci --ignore-scripts' in ' '.join(s['webbuild']['command'])"

echo "passed: $pass  failed: $fail"; [ "$fail" -eq 0 ]