#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

# Plain-bash tests for the installer's pure functions.  Run:  bash installer/tests/run.sh
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export LOG_FILE=/dev/null
. "$ROOT/installer/lib/ui.sh"; . "$ROOT/installer/lib/validate.sh"; . "$ROOT/installer/lib/config.sh"; . "$ROOT/installer/lib/firewall.sh"; . "$ROOT/installer/lib/emailsetup.sh"
pass=0; fail=0
t() { local name="$1"; shift; if "$@"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $name"; fi; }
no() { ! "$@"; }

for h in athena.library.lan 192.168.1.50 athena a-b.c; do t "host ok $h" valid_host "$h"; done
for h in "" "bad host" "-x.com" "999.1.1.1" "a..b" "x_y.com" "1.2.3"; do t "host bad '$h'" no valid_host "$h"; done
t cidr1 valid_cidr 192.168.1.0/24;  t cidr2 no valid_cidr 192.168.1.5/24; t cidr3 no valid_cidr nonsense; t cidr4 no valid_cidr ""
t in1 ip_in_cidr 192.168.1.20 192.168.1.0/24; t in2 no ip_in_cidr 10.0.0.5 192.168.1.0/24; t in3 no ip_in_cidr "" 192.168.1.0/24
t cidr_of [ "$(cidr_of 192.168.1.23/24)" = "192.168.1.0/24" ]
for m in 1 7 12; do t "month $m" valid_month "$m"; done
for m in 0 13 "" a 07 -1; do t "month bad '$m'" no valid_month "$m"; done
t tz1 valid_timezone America/New_York; t tz2 no valid_timezone Mars/Base; t tz3 no valid_timezone ""
t ssh [ "$(ssh_client_ip '10.1.2.3 5555 22')" = "10.1.2.3" ]

# firewall plan
t fw_ok   plan_firewall 192.168.1.0/24 192.168.1.9 >/dev/null
t fw_lock no plan_firewall 192.168.1.0/24 10.9.9.9
t fw_rules bash -c ". '$ROOT/installer/lib/validate.sh'; . '$ROOT/installer/lib/firewall.sh'; plan_firewall 192.168.1.0/24 '' | grep -q 'allow from 192.168.1.0/24 to any port 80,443 proto tcp'"

# env generation
D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT
cat >"$D/.env.example" <<'X'
POSTGRES_USER=athena
POSTGRES_PASSWORD=change-me
APP_DB_PASSWORD=change-me
TOTP_ENCRYPTION_KEY=change-me
ATHENA_HOST=athena.example.lan
RETENTION_DAYS=30
# comment line stays
X
write_env "$D/.env.example" "$D/.env" athena.test America/New_York 7
t env_perm [ "$(stat -c %a "$D/.env")" = "600" ]
t env_host [ "$(env_get "$D/.env" ATHENA_HOST)" = "athena.test" ]
t env_tz   [ "$(env_get "$D/.env" LIBRARY_TIMEZONE)" = "America/New_York" ]
t env_fy   [ "$(env_get "$D/.env" FISCAL_YEAR_START_MONTH)" = "7" ]
t env_kept [ "$(env_get "$D/.env" RETENTION_DAYS)" = "30" ]
t env_pw2  [ "$(env_get "$D/.env" POSTGRES_PASSWORD)" != "change-me" ]
t env_pw3  [ "$(env_get "$D/.env" POSTGRES_PASSWORD)" != "$(env_get "$D/.env" APP_DB_PASSWORD)" ]
t env_key  [ "$(env_get "$D/.env" TOTP_ENCRYPTION_KEY | wc -c)" -ge 44 ]
t env_cmt  grep -q '^# comment line stays' "$D/.env"
t env_nooverwrite no write_env "$D/.env.example" "$D/.env" x.y UTC 1 2>/dev/null

# email setup: validators
for v in 1 25 587 465 65535; do t "port ok $v" valid_port "$v"; done
for v in 0 65536 "" abc 0587 -1 5.5; do t "port bad '$v'" no valid_port "$v"; done
for v in starttls ssl none; do t "security ok $v" valid_smtp_security "$v"; done
for v in "" tls STARTTLS yes; do t "security bad '$v'" no valid_smtp_security "$v"; done
t addr1 valid_email_address digitalnav@mylibrary.org
t addr2 valid_email_address lib.nav+test@gmail.com
for v in "" nobody @x.org a@b a@@b.org "a b@x.org"; do t "addr bad '$v'" no valid_email_address "$v"; done
for v in 'abcdefghijklmnop' 'pa$$word' 'p@ss!word'; do t "env safe $v" env_safe_value "$v"; done
for v in "" "has space" 'has"quote' "has'quote" 'back\slash' 'has#hash'; do t "env unsafe '$v'" no env_safe_value "$v"; done
for h in smtp.gmail.com smtp.googlemail.com; do t "gmail $h" is_gmail_host "$h"; done
for h in smtp.office365.com mail.mylibrary.org notgmail.com; do t "not gmail $h" no is_gmail_host "$h"; done
t esc1 [ "$(env_escape 'a$b$$c')" = 'a$$b$$$$c' ]
t esc2 [ "$(env_unescape 'a$$b')" = 'a$b' ]
t esc3 [ "$(env_unescape "$(env_escape 'x$y$$z')")" = 'x$y$$z' ]

# email setup: saving into .env
cp "$D/.env" "$D/.env.before"
cat >>"$D/.env" <<'X'
SMTP_HOST=
SMTP_PORT=587
X
EMAIL_CONFIGURE=1; EM_HOST=smtp.gmail.com; EM_PORT=587; EM_SECURITY=starttls
EM_USER=lib.digitalnav@gmail.com; EM_PASS='ab$cdefghijklmnop'; EM_FROM=lib.digitalnav@gmail.com
apply_email_settings "$D/.env"
t em_host [ "$(env_get "$D/.env" SMTP_HOST)" = "smtp.gmail.com" ]
t em_user [ "$(env_get "$D/.env" SMTP_USERNAME)" = "lib.digitalnav@gmail.com" ]
t em_pass [ "$(env_get "$D/.env" SMTP_PASSWORD)" = 'ab$$cdefghijklmnop' ]
t em_from [ "$(env_get "$D/.env" SMTP_FROM)" = "lib.digitalnav@gmail.com" ]
t em_once [ "$(grep -c '^SMTP_HOST=' "$D/.env")" = "1" ]
t em_perm [ "$(stat -c %a "$D/.env")" = "600" ]
t em_secrets_kept [ "$(env_get "$D/.env" POSTGRES_PASSWORD)" = "$(env_get "$D/.env.before" POSTGRES_PASSWORD)" ]
t em_key_kept     [ "$(env_get "$D/.env" TOTP_ENCRYPTION_KEY)" = "$(env_get "$D/.env.before" TOTP_ENCRYPTION_KEY)" ]
t em_cmt_kept     grep -q '^# comment line stays' "$D/.env"
EMAIL_CONFIGURE=0; EM_HOST=changed.example.org; apply_email_settings "$D/.env"
t em_skip_noop [ "$(env_get "$D/.env" SMTP_HOST)" = "smtp.gmail.com" ]

# email setup: unattended mode (ATHENA_YES=1) and reading the current values back
(ATHENA_YES=1; collect_email_settings "$D/.env"; [ "$EMAIL_CONFIGURE" = 0 ]); t em_unatt_off [ $? = 0 ]
t em_unatt_gmail bash -c "
  . '$ROOT/installer/lib/ui.sh'; . '$ROOT/installer/lib/validate.sh'; . '$ROOT/installer/lib/config.sh'; . '$ROOT/installer/lib/emailsetup.sh'
  export ATHENA_YES=1 ATHENA_SMTP_HOST=smtp.gmail.com ATHENA_SMTP_USERNAME=x.y@gmail.com ATHENA_SMTP_PASSWORD='abcd efgh ijkl mnop'
  collect_email_settings ''
  [ \"\$EMAIL_CONFIGURE\" = 1 ] && [ \"\$EM_PASS\" = abcdefghijklmnop ] && [ \"\$EM_FROM\" = x.y@gmail.com ] && [ \"\$EM_PORT\" = 587 ]"
t em_unatt_other bash -c "
  . '$ROOT/installer/lib/ui.sh'; . '$ROOT/installer/lib/validate.sh'; . '$ROOT/installer/lib/config.sh'; . '$ROOT/installer/lib/emailsetup.sh'
  export ATHENA_YES=1 ATHENA_SMTP_HOST=smtp.mylibrary.org ATHENA_SMTP_PORT=465 ATHENA_SMTP_SECURITY=ssl ATHENA_SMTP_USERNAME=nav ATHENA_SMTP_PASSWORD=secret ATHENA_SMTP_FROM=nav@mylibrary.org
  collect_email_settings ''
  [ \"\$EMAIL_CONFIGURE\" = 1 ] && [ \"\$EM_PORT\" = 465 ] && [ \"\$EM_SECURITY\" = ssl ] && [ \"\$EM_FROM\" = nav@mylibrary.org ]"
t em_unatt_badport no bash -c "
  . '$ROOT/installer/lib/ui.sh'; . '$ROOT/installer/lib/validate.sh'; . '$ROOT/installer/lib/config.sh'; . '$ROOT/installer/lib/emailsetup.sh'
  export LOG_FILE=/dev/null ATHENA_YES=1 ATHENA_SMTP_HOST=smtp.mylibrary.org ATHENA_SMTP_PORT=99999 ATHENA_SMTP_USERNAME=nav ATHENA_SMTP_PASSWORD=secret
  collect_email_settings '' >/dev/null 2>&1"

echo "passed: $pass  failed: $fail"; [ "$fail" -eq 0 ]
