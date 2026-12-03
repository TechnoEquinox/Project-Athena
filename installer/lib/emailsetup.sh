# shellcheck shell=bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey
#
# Optional email setup: asks for the mail account Athena sends appointment emails
# through, and saves the answers in .env. Athena only sends email, it never receives any.

# In .env a $ sign must be written $$ (Docker would otherwise treat it as a variable).
env_escape()   { printf '%s' "${1//\$/\$\$}"; }
env_unescape() { printf '%s' "${1//\$\$/\$}"; }

# collect_email_settings ENV_FILE
# Asks the questions and sets EMAIL_CONFIGURE (1 or 0) plus EM_HOST, EM_PORT, EM_SECURITY,
# EM_USER, EM_PASS and EM_FROM. Reads the current values from ENV_FILE when it exists, so
# running the installer again shows what is already saved. Writes nothing.
# Unattended mode (ATHENA_YES=1) sets up email only if ATHENA_SMTP_HOST is given, together
# with ATHENA_SMTP_USERNAME and ATHENA_SMTP_PASSWORD (and optionally ATHENA_SMTP_PORT,
# ATHENA_SMTP_SECURITY and ATHENA_SMTP_FROM).
collect_email_settings() {
  local envfile="${1:-}" cur_host="" cur_port="" cur_sec="" cur_user="" cur_pass="" cur_from=""
  EMAIL_CONFIGURE=0; EM_HOST=""; EM_PORT=""; EM_SECURITY=""; EM_USER=""; EM_PASS=""; EM_FROM=""

  if [ -n "$envfile" ] && [ -f "$envfile" ]; then
    # "|| true": env_get fails when a line is missing (an .env from before v0.7.0)
    cur_host="$(env_get "$envfile" SMTP_HOST || true)"
    cur_port="$(env_get "$envfile" SMTP_PORT || true)"
    cur_sec="$(env_get "$envfile" SMTP_SECURITY || true)"
    cur_user="$(env_unescape "$(env_get "$envfile" SMTP_USERNAME || true)")"
    cur_pass="$(env_unescape "$(env_get "$envfile" SMTP_PASSWORD || true)")"
    cur_from="$(env_unescape "$(env_get "$envfile" SMTP_FROM || true)")"
  fi

  if [ "${ATHENA_YES:-0}" = "1" ]; then
    [ -n "${ATHENA_SMTP_HOST:-}" ] || return 0
    EM_HOST="$ATHENA_SMTP_HOST"
    if is_gmail_host "$EM_HOST"; then EM_PORT=587; EM_SECURITY=starttls
    else EM_PORT="${ATHENA_SMTP_PORT:-587}"; EM_SECURITY="${ATHENA_SMTP_SECURITY:-starttls}"; fi
    EM_USER="${ATHENA_SMTP_USERNAME:-}"
    EM_PASS="${ATHENA_SMTP_PASSWORD:-}"
    if is_gmail_host "$EM_HOST"; then EM_PASS="${EM_PASS//[[:space:]]/}"; EM_FROM="$EM_USER"
    else EM_FROM="${ATHENA_SMTP_FROM:-$EM_USER}"; fi
    valid_host "$EM_HOST"             || die "Invalid ATHENA_SMTP_HOST."
    valid_port "$EM_PORT"             || die "Invalid ATHENA_SMTP_PORT."
    valid_smtp_security "$EM_SECURITY" || die "ATHENA_SMTP_SECURITY must be starttls, ssl or none."
    env_safe_value "$EM_USER"         || die "ATHENA_SMTP_USERNAME is missing or has characters that cannot be saved in .env."
    env_safe_value "$EM_PASS"         || die "ATHENA_SMTP_PASSWORD is missing or has characters that cannot be saved in .env."
    valid_email_address "$EM_FROM"    || die "ATHENA_SMTP_FROM must be an email address."
    EMAIL_CONFIGURE=1
    return 0
  fi

  say ""
  say "Athena can email clients about their appointments: a confirmation, a reminder,"
  say "a follow-up, and notices when an appointment is rescheduled or cancelled."
  say "It only sends email. It never receives any."
  if [ -n "$cur_host" ] && [ -n "$cur_user" ]; then
    say "Email is already set up here (server $cur_host, account $cur_user)."
    confirm "Change the email settings?" n || return 0
  else
    confirm "Set up email now? You can also do it later by running this installer again." y || return 0
  fi

  say ""
  say "Athena sends email by signing in to an email account. The simplest choice is a"
  say "Google (Gmail) account used only for Athena:"
  say "  1. Create a new Google account, for example yourlibrary.digitalnav@gmail.com."
  say "     Do not use a personal account."
  say "  2. Turn on 2-Step Verification for it (Google Account > Security)."
  say "  3. Open  https://myaccount.google.com/apppasswords  name the app \"Athena\" and"
  say "     click Create. Google shows a 16 letter app password. Copy it now: Google will"
  say "     not show it again. It is not the account's normal password."
  say "Using another email provider? Ask whoever runs your email for the SMTP server"
  say "name, port, security type, username and password."
  say ""

  while :; do
    EM_HOST="$(ask "Mail server" "${cur_host:-smtp.gmail.com}")"
    valid_host "$EM_HOST" && break
    warn "That does not look like a server name. Example: smtp.gmail.com"
  done

  if is_gmail_host "$EM_HOST"; then
    EM_PORT=587; EM_SECURITY=starttls
    say "Gmail uses port 587 with STARTTLS. Set automatically."
  else
    while :; do
      EM_PORT="$(ask "Port (587 for starttls, 465 for ssl)" "${cur_port:-587}")"
      valid_port "$EM_PORT" && break
      warn "Please enter a port number from 1 to 65535."
    done
    say "Security: starttls (usually port 587), ssl (usually port 465), or none"
    say "(none is only for a mail server on your own trusted network)."
    while :; do
      EM_SECURITY="$(ask "Security" "${cur_sec:-starttls}")"
      valid_smtp_security "$EM_SECURITY" && break
      warn "Please type starttls, ssl or none."
    done
  fi

  while :; do
    if is_gmail_host "$EM_HOST"; then
      EM_USER="$(ask "Gmail address Athena will send from" "$cur_user")"
    else
      EM_USER="$(ask "Username" "$cur_user")"
    fi
    env_safe_value "$EM_USER" && break
    warn "Please enter the username. It cannot contain spaces, quotes, backslashes or # signs."
  done

  local hint="Password"
  is_gmail_host "$EM_HOST" && hint="App password (typing is hidden)" || hint="Password (typing is hidden)"
  [ -n "$cur_pass" ] && hint="$hint, press Enter to keep the saved one"
  while :; do
    EM_PASS="$(ask_secret "$hint")"
    [ -z "$EM_PASS" ] && EM_PASS="$cur_pass"
    is_gmail_host "$EM_HOST" && EM_PASS="${EM_PASS//[[:space:]]/}"   # Google shows app passwords in groups with spaces
    env_safe_value "$EM_PASS" && break
    warn "Please enter the password. It cannot contain spaces, quotes, backslashes or # signs."
  done

  if is_gmail_host "$EM_HOST"; then
    EM_FROM="$EM_USER"
    say "Gmail always sends as the signed-in account, so emails will come from $EM_FROM."
    valid_email_address "$EM_FROM" || warn "That does not look like an email address. You can run the installer again to fix it."
  else
    while :; do
      EM_FROM="$(ask "Send emails from (address)" "${cur_from:-$EM_USER}")"
      valid_email_address "$EM_FROM" && break
      warn "Please enter an email address, for example digitalnav@mylibrary.org"
    done
  fi

  say ""
  say "Email settings: server $EM_HOST, port $EM_PORT, $EM_SECURITY, account $EM_USER, from $EM_FROM."
  if confirm "Save these email settings?" y; then
    EMAIL_CONFIGURE=1
  else
    warn "Email settings were not saved."
  fi
}

# apply_email_settings ENV_FILE : saves what collect_email_settings gathered.
# Only the six SMTP_ lines change. Passwords and keys already in .env are never touched.
apply_email_settings() {
  local envfile="$1"
  [ "${EMAIL_CONFIGURE:-0}" = "1" ] || return 0
  env_set "$envfile" SMTP_HOST "$EM_HOST"
  env_set "$envfile" SMTP_PORT "$EM_PORT"
  env_set "$envfile" SMTP_SECURITY "$EM_SECURITY"
  env_set "$envfile" SMTP_USERNAME "$(env_escape "$EM_USER")"
  env_set "$envfile" SMTP_PASSWORD "$(env_escape "$EM_PASS")"
  env_set "$envfile" SMTP_FROM "$(env_escape "$EM_FROM")"
  chmod 600 "$envfile"
}
