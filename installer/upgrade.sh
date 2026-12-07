#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey
#
# Upgrades an installed Athena to the version in the folder this script is run from.
# The server agent runs it after downloading a release and checking its checksum.
# You can also run it by hand from an unpacked release:  sudo ./installer/upgrade.sh
#
# Order: back up, copy the new files over (keeping .env), rebuild, update the database,
# restart, wait until Athena answers. 

set -Eeuo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTALL_DIR="${ATHENA_DIR:-/opt/athena}"
SBIN_DEST="${SBIN_DEST:-/usr/local/sbin}"
LOG_FILE="${LOG_FILE:-/var/log/athena-upgrade.log}"
export INSTALL_DIR SBIN_DEST LOG_FILE

# shellcheck source=/dev/null
. "$SRC_DIR/installer/lib/ui.sh"
# shellcheck source=/dev/null
. "$SRC_DIR/installer/lib/backupsetup.sh"
# shellcheck source=/dev/null
. "$SRC_DIR/installer/lib/agentsetup.sh"
# shellcheck source=/dev/null
. "$SRC_DIR/installer/lib/deploy.sh"
# shellcheck source=/dev/null
. "$SRC_DIR/installer/lib/ca.sh"

: >>"$LOG_FILE" 2>/dev/null && chmod 600 "$LOG_FILE" 2>/dev/null || true
trap 'printf "\n[stopped] The upgrade did not finish. See %s for details.\n" "$LOG_FILE" >&2' ERR

NEW_VERSION="$(tr -d '[:space:]' <"$SRC_DIR/VERSION")"
OLD_VERSION="$(tr -d '[:space:]' <"$INSTALL_DIR/VERSION" 2>/dev/null || echo unknown)"

# run_logged "what" cmd...   Output goes to the log; on failure the last lines are shown.
run_logged() {
  local what="$1"; shift
  say "$what"
  if ! "$@" >>"$LOG_FILE" 2>&1; then
    tail -15 "$LOG_FILE" >&2 || true
    die "$what failed. Your data was backed up first. See $LOG_FILE."
  fi
}

step "Upgrading Athena $OLD_VERSION to $NEW_VERSION"
[ -f "$INSTALL_DIR/.env" ] || die "No .env found in $INSTALL_DIR. This does not look like an installed Athena, so nothing was changed."
[ -x "$SBIN_DEST/athena-backup" ] || die "The backup program is missing, so nothing was changed."

step "1 of 5: Backing up first"
ATHENA_DIR="$INSTALL_DIR" "$SBIN_DEST/athena-backup" >>"$LOG_FILE" 2>&1 \
  || die "The backup failed, so nothing was changed. See $LOG_FILE."
ok "Backup made."

step "2 of 5: Copying the new files (your .env is kept)"
copy_release "$SRC_DIR" "$INSTALL_DIR"
cd "$INSTALL_DIR"
ok "Files copied."

step "3 of 5: Building"
prepare_agent_dirs
ensure_ca "$(grep -m1 '^ATHENA_HOST=' .env | cut -d= -f2-)"
refresh_images
run_logged "Building the web pages..." docker compose run --rm --user 0:0 web sh -c "npm ci && npm run build"
run_logged "Starting the database..." docker compose up -d --build db
for _ in $(seq 1 60); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' athena-db-1 2>/dev/null)" = "healthy" ] && break
  sleep 2
done
[ "$(docker inspect -f '{{.State.Health.Status}}' athena-db-1 2>/dev/null)" = "healthy" ] \
  || die "The database did not become ready. See: docker compose logs db"

step "4 of 5: Updating the database and restarting"
run_logged "Updating database tables..." docker compose run --rm migrate
run_logged "Restarting Athena..." docker compose up -d --build
HEALTHY=0
for _ in $(seq 1 60); do
  if curl -fsS --max-time 3 http://127.0.0.1:8000/health >/dev/null 2>&1; then HEALTHY=1; break; fi
  sleep 2
done
[ "$HEALTHY" = 1 ] || die "Athena was updated but is not answering yet. Run:  cd $INSTALL_DIR && docker compose logs api"
ok "Athena is running."
if [ "$CA_NEW" = 1 ]; then
  caddy_reset_pki
  warn "Athena now has a new certificate. Until it is installed on each staff computer, browsers will present a security warning. On the server run 'athena cert', then follow 'Replacing an older certificate' in the README."
fi

step "5 of 5: Refreshing the helper programs"
if [ "${ATHENA_UPGRADE_SKIP_HOST_FILES:-0}" = "1" ]; then
  say "Skipped (test mode)."
else
  install -m 644 installer/files/athena.cron /etc/cron.d/athena
  sed -i "s|@INSTALL_DIR@|$INSTALL_DIR|g" /etc/cron.d/athena
  install -m 644 installer/files/athena.logrotate /etc/logrotate.d/athena
  install -m 755 installer/files/athena /usr/local/bin/athena
  sed -i "s|@INSTALL_DIR@|$INSTALL_DIR|g" /usr/local/bin/athena
  SKIP_FIRST_BACKUP=1 setup_backups
  setup_agent
fi

ok "Athena is now version $NEW_VERSION."