#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

# Tests installer/lib/ca.sh (Athena's name-constrained certificate authority).  Run:  bash installer/tests/ca_test.sh
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT
export LOG_FILE="$D/log" CA_DIR="$D/ca"
# shellcheck source=/dev/null
. "$ROOT/installer/lib/ui.sh"
# shellcheck source=/dev/null
. "$ROOT/installer/lib/ca.sh"
pass=0; fail=0
t() { local name="$1"; shift; if "$@"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $name"; fi; }
no() { ! "$@"; }

# sign_leaf NAME_TYPE NAME: a server certificate signed by a throwaway intermediate under the CA,
# the same shape Caddy makes. Prints the openssl verify result for that name.
sign_leaf() {
  local type="$1" name="$2" w="$D/leaf"; rm -rf "$w"; mkdir -p "$w"
  openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$w/int.key" 2>/dev/null
  openssl req -new -key "$w/int.key" -subj "/CN=Test Intermediate" -out "$w/int.csr" 2>/dev/null
  printf 'basicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign\n' >"$w/int.ext"
  openssl x509 -req -in "$w/int.csr" -CA "$CA_DIR/root.crt" -CAkey "$CA_DIR/root.key" -CAcreateserial \
    -days 7 -extfile "$w/int.ext" -out "$w/int.crt" 2>/dev/null
  openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$w/leaf.key" 2>/dev/null
  openssl req -new -key "$w/leaf.key" -subj "/" -out "$w/leaf.csr" 2>/dev/null
  printf 'subjectAltName=%s:%s\nextendedKeyUsage=serverAuth\n' "$type" "$name" >"$w/leaf.ext"
  openssl x509 -req -in "$w/leaf.csr" -CA "$w/int.crt" -CAkey "$w/int.key" -CAcreateserial \
    -days 1 -extfile "$w/leaf.ext" -out "$w/leaf.crt" 2>/dev/null
  openssl verify -CAfile "$CA_DIR/root.crt" -untrusted "$w/int.crt" -purpose sslserver "$w/leaf.crt" 2>&1
}

# --- an IP address host
t makes_ca          ensure_ca 172.29.102.50 >/dev/null
t is_new            [ "$CA_NEW" = 1 ]
t key_private       [ "$(stat -c %a "$CA_DIR/root.key")" = 600 ]
t dir_private       [ "$(stat -c %a "$CA_DIR")" = 700 ]
t constrained       bash -c "openssl x509 -in '$CA_DIR/root.crt' -noout -ext nameConstraints | grep -q 'IP:172.29.102.50/255.255.255.255'"
t constraint_critical bash -c "openssl x509 -in '$CA_DIR/root.crt' -noout -ext nameConstraints | grep -q critical"
t server_auth_only  bash -c "openssl x509 -in '$CA_DIR/root.crt' -noout -ext extendedKeyUsage | grep -qx '[[:space:]]*TLS Web Server Authentication'"
t ten_years         bash -c "openssl x509 -in '$CA_DIR/root.crt' -noout -checkend $((3600 * 86400)) >/dev/null"
t covers_host       ca_covers 172.29.102.50
t not_other_ip      no ca_covers 172.29.102.51
t not_a_name        no ca_covers athena.cpl.org
t athena_cert_ok    bash -c "$(declare -f sign_leaf); D='$D' CA_DIR='$CA_DIR' sign_leaf IP 172.29.102.50 | grep -q ': OK$'"
t other_ip_refused  bash -c "$(declare -f sign_leaf); D='$D' CA_DIR='$CA_DIR' sign_leaf IP 172.29.102.99 | grep -q 'permitted subtree violation'"
t ipv6_refused      bash -c "$(declare -f sign_leaf); D='$D' CA_DIR='$CA_DIR' sign_leaf IP 2001:db8::1 | grep -q 'subtree violation'"
t website_refused   bash -c "$(declare -f sign_leaf); D='$D' CA_DIR='$CA_DIR' sign_leaf DNS www.google.com | grep -q 'permitted subtree violation'"

# --- running again keeps the same CA, so staff computers keep trusting it
key_before="$(cat "$CA_DIR/root.key")"
CA_NEW=0
t keeps_ca          ensure_ca 172.29.102.50 >/dev/null
t not_new_again     [ "$CA_NEW" = 0 ]
t same_key          [ "$(cat "$CA_DIR/root.key")" = "$key_before" ]

# --- a new address gets a new CA (the old one could not vouch for it)
t new_host_new_ca   ensure_ca athena.cpl.org >/dev/null
t is_new_for_host   [ "$CA_NEW" = 1 ]
t key_changed       [ "$(cat "$CA_DIR/root.key")" != "$key_before" ]
t covers_name       ca_covers athena.cpl.org
t name_cert_ok      bash -c "$(declare -f sign_leaf); D='$D' CA_DIR='$CA_DIR' sign_leaf DNS athena.cpl.org | grep -q ': OK$'"
t ip_for_name_refused bash -c "$(declare -f sign_leaf); D='$D' CA_DIR='$CA_DIR' sign_leaf IP 8.8.8.8 | grep -q 'excluded subtree violation'"
t other_name_refused bash -c "$(declare -f sign_leaf); D='$D' CA_DIR='$CA_DIR' sign_leaf DNS outlook.office.com | grep -q 'permitted subtree violation'"
t similar_name_refused bash -c "$(declare -f sign_leaf); D='$D' CA_DIR='$CA_DIR' sign_leaf DNS evilathena.cpl.org | grep -q 'permitted subtree violation'"

# --- a CA without a constraint (like Caddy's own) is replaced
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -keyout "$CA_DIR/root.key" \
  -subj "/CN=Caddy Local Authority" -days 3650 -out "$CA_DIR/root.crt" 2>/dev/null
t unconstrained_not_covering no ca_covers athena.cpl.org
t unconstrained_replaced     ensure_ca athena.cpl.org >/dev/null
t now_constrained            ca_covers athena.cpl.org

t no_host_refused   no bash -c ". '$ROOT/installer/lib/ui.sh'; . '$ROOT/installer/lib/ca.sh'; ensure_ca ''" 2>/dev/null
t fingerprint       bash -c "$(declare -f ca_fingerprint); CA_DIR='$CA_DIR' ca_fingerprint | grep -qE '^([0-9A-F]{2}:){31}[0-9A-F]{2}$'"

echo "passed: $pass  failed: $fail"; [ "$fail" -eq 0 ]