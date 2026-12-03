# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

# shellcheck shell=bash
# Pure functions: easy to test, no side effects.

# A hostname (athena.library.lan) or an IPv4 address.
valid_host() {
  local h="${1:-}"
  [ -n "$h" ] && [ "${#h}" -le 253 ] || return 1
  if [[ "$h" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    python3 -c 'import ipaddress,sys; ipaddress.IPv4Address(sys.argv[1])' "$h" 2>/dev/null
    return
  fi
  [[ "$h" =~ ^[0-9.]+$ ]] && return 1   # digits and dots that are not a valid IPv4 address
  [[ "$h" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$ ]]
}

# A network like 192.168.1.0/24
valid_cidr() {
  python3 -c 'import ipaddress,sys; ipaddress.IPv4Network(sys.argv[1], strict=True)' "${1:-}" 2>/dev/null
}

# ip_in_cidr IP CIDR -> 0 if inside
ip_in_cidr() {
  python3 -c '
import ipaddress, sys
sys.exit(0 if ipaddress.IPv4Address(sys.argv[1]) in ipaddress.IPv4Network(sys.argv[2], strict=False) else 1)
' "${1:-}" "${2:-}" 2>/dev/null
}

# cidr_of ADDR/PREFIX -> network, e.g. 192.168.1.23/24 -> 192.168.1.0/24
cidr_of() {
  python3 -c 'import ipaddress,sys; print(ipaddress.IPv4Interface(sys.argv[1]).network)' "${1:-}" 2>/dev/null
}

valid_month() { [[ "${1:-}" =~ ^([1-9]|1[0-2])$ ]]; }

valid_timezone() {
  python3 -c 'import zoneinfo,sys; zoneinfo.ZoneInfo(sys.argv[1])' "${1:-}" 2>/dev/null
}

# Fiscal year default for a month: Connecticut libraries commonly use July.
# Extract the client address from an SSH_CLIENT-style string ("1.2.3.4 5555 22").
ssh_client_ip() { printf '%s' "${1:-}" | awk '{print $1}'; }

# A port number from 1 to 65535.
valid_port() { [[ "${1:-}" =~ ^[1-9][0-9]{0,4}$ ]] && [ "$1" -le 65535 ]; }

valid_smtp_security() { case "${1:-}" in starttls|ssl|none) return 0 ;; *) return 1 ;; esac; }

# A plain email address such as name@example.org.
valid_email_address() { [[ "${1:-}" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]]; }

# A value that can be saved in .env as it is: no spaces, quotes, backslashes or # signs.
env_safe_value() { [[ "${1:-}" =~ ^[^[:space:]\"\'\\#]+$ ]]; }

# Gmail's mail servers (Google Workspace uses them too).
is_gmail_host() {
  case "${1:-}" in smtp.gmail.com|*.gmail.com|smtp.googlemail.com|*.googlemail.com) return 0 ;; *) return 1 ;; esac
}
