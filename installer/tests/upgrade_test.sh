#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

# Tests installer/upgrade.sh with pretend docker/curl/backup programs.  Run:  bash installer/tests/upgrade_test.sh
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT
pass=0; fail=0
t() { local name="$1"; shift; if "$@"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $name"; fi; }
no() { ! "$@"; }

mkdir -p "$D/bin" "$D/sbin" "$D/etc"
cat >"$D/bin/docker" <<'X'
#!/usr/bin/env bash
echo "docker $*" >>"$FAKE_LOG"
[ "$1" = "inspect" ] && { echo healthy; exit 0; }
[ -n "${FAIL_ON:-}" ] && case "$*" in *"$FAIL_ON"*) echo "pretend failure"; exit 1;; esac
exit 0
X
printf '#!/usr/bin/env bash\nexit 0\n' >"$D/bin/curl"
cat >"$D/sbin/athena-backup" <<'X'
#!/usr/bin/env bash
echo "backup" >>"$FAKE_LOG"
[ -z "${BACKUP_FAILS:-}" ]
X
chmod +x "$D/bin/"* "$D/sbin/athena-backup"

new_world() {   # a fresh installed 0.5.1 and an unpacked 0.6.0
  rm -rf "$D/opt" "$D/src"; mkdir -p "$D/opt/web/dist" "$D/src/web" "$D/src/installer"
  echo 0.5.1 >"$D/opt/VERSION"; echo "SECRET=keep" >"$D/opt/.env"; echo old >"$D/opt/web/dist/index.html"
  echo 0.6.0 >"$D/src/VERSION"; echo "SECRET=NEW-SHOULD-NOT-COPY" >"$D/src/.env"; echo newfile >"$D/src/web/app.txt"
  cp -r "$ROOT/installer/lib" "$D/src/installer/lib"; cp "$ROOT/installer/upgrade.sh" "$D/src/installer/upgrade.sh"
  : >"$D/log"
}
run_upgrade() {
  PATH="$D/bin:$PATH" FAKE_LOG="$D/log" ATHENA_DIR="$D/opt" SBIN_DEST="$D/sbin" LOG_FILE="$D/up.log" \
    STATE_DIR="$D/state" ATHENA_UPGRADE_SKIP_HOST_FILES=1 ATHENA_YES=1 bash "$D/src/installer/upgrade.sh" >"$D/out" 2>&1
}

new_world
t ok_run run_upgrade
t copies_new_files   [ "$(cat "$D/opt/web/app.txt" 2>/dev/null)" = "newfile" ]
t version_updated    [ "$(cat "$D/opt/VERSION")" = "0.6.0" ]
t env_untouched      [ "$(cat "$D/opt/.env")" = "SECRET=keep" ]
t dist_untouched     [ "$(cat "$D/opt/web/dist/index.html")" = "old" ]
t backup_first       [ "$(head -1 "$D/log")" = "backup" ]
t migrates           grep -q "run --rm migrate" "$D/log"
t restarts           grep -q "up -d --build$" "$D/log"
t builds_web         grep -q "npm ci && npm run build" "$D/log"

new_world
t backup_failure_stops      no env BACKUP_FAILS=1 bash -c "$(declare -f run_upgrade); D='$D'; run_upgrade"
t backup_failure_changes_nothing  [ "$(cat "$D/opt/VERSION")" = "0.5.1" ]
t backup_failure_no_docker  no grep -q "migrate" "$D/log"

new_world
t migration_failure_stops   no env FAIL_ON=migrate bash -c "$(declare -f run_upgrade); D='$D'; run_upgrade"
t migration_failure_message grep -q "Your data was backed up first" "$D/out"
t migration_failure_no_restart no grep -q "up -d --build$" "$D/log"

new_world; rm "$D/opt/.env"
t refuses_without_env       no bash -c "$(declare -f run_upgrade); D='$D'; run_upgrade"
t refuses_without_env_nochange [ "$(cat "$D/opt/VERSION")" = "0.5.1" ]

echo "passed: $pass  failed: $fail"; [ "$fail" -eq 0 ]