# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

# shellcheck shell=bash
# Athena's own certificate authority (CA). Staff computers trust its root certificate, so it is
# limited with X.509 Name Constraints to Athena's own address: even someone who stole its private
# key could not make a certificate that those computers accept for any other website.
# Caddy uses it to issue Athena's HTTPS certificates (see caddy/Caddyfile). Needs ui.sh.

: "${CONF_DIR:=/etc/athena}"
: "${CA_DIR:=$CONF_DIR/ca}"
CA_DAYS=3650           # the root lasts 10 years; Caddy renews the short-lived certificates under it
export CA_NEW=0        # set to 1 when ensure_ca makes a new root, so the caller can reset Caddy

ca_is_ip() { [[ "$1" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; }

# ca_constraint HOST: the nameConstraints value that allows HOST and nothing else.
# Each kind of name needs its own rule, because a rule only limits names of its own kind:
#   an IP address host also allows only the DNS name "invalid" (a reserved name nothing can use);
#   a DNS name host (and, per RFC 5280, names under it) also forbids every IP address.
ca_constraint() {
  if ca_is_ip "$1"; then printf 'critical, permitted;IP:%s/255.255.255.255, permitted;DNS:invalid' "$1"
  else printf 'critical, permitted;DNS:%s, excluded;IP:0.0.0.0/0.0.0.0, excluded;IP:::/::' "$1"; fi
}

# ca_expected HOST: the name lines `openssl x509 -ext nameConstraints` prints for ca_constraint HOST.
ca_expected() {
  if ca_is_ip "$1"; then printf 'DNS:invalid\nIP:%s/255.255.255.255\n' "$1"
  else printf 'DNS:%s\nIP:0.0.0.0/0.0.0.0\nIP:0:0:0:0:0:0:0:0/0:0:0:0:0:0:0:0\n' "$1"; fi
}

# ca_covers HOST: true if the CA exists, has exactly HOST's limits, and has more than 30 days left.
ca_covers() {
  local host="$1" nc
  [ -s "$CA_DIR/root.crt" ] && [ -s "$CA_DIR/root.key" ] || return 1
  openssl x509 -in "$CA_DIR/root.crt" -noout -checkend $((30 * 86400)) >/dev/null 2>&1 || return 1
  nc="$(openssl x509 -in "$CA_DIR/root.crt" -noout -ext nameConstraints 2>/dev/null)" || return 1
  printf '%s\n' "$nc" | grep -q 'critical' || return 1
  [ "$(printf '%s\n' "$nc" | grep -oE '(IP|DNS):[^[:space:]]+' | sort)" = "$(ca_expected "$host" | sort)" ]
}

# ensure_ca HOST: keep the CA if it already covers HOST, otherwise make a new one.
ensure_ca() {
  local host="$1" cfg
  [ -n "$host" ] || die "No ATHENA_HOST is set in .env, so Athena cannot make its certificate."
  if ca_covers "$host"; then
    ok "Athena's certificate authority is limited to $host."
    return 0
  fi
  [ -e "$CA_DIR/root.crt" ] && warn "Making a new certificate authority for $host. Staff computers must install the new certificate (see the end of this script)."
  install -d -m 700 -o root -g root "$CA_DIR" 2>/dev/null || install -d -m 700 "$CA_DIR"
  cfg="$(mktemp)"
  cat >"$cfg" <<EOF
[req]
distinguished_name = dn
prompt = no
x509_extensions = v3_ca
[dn]
O = Project Athena
CN = Athena CA for $host ($(date +%Y-%m-%d))
[v3_ca]
basicConstraints = critical, CA:TRUE, pathlen:1
keyUsage = critical, keyCertSign, cRLSign
extendedKeyUsage = serverAuth
nameConstraints = $(ca_constraint "$host")
subjectKeyIdentifier = hash
EOF
  if ! ( umask 077
         openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$CA_DIR/root.key.new" \
           && openssl req -x509 -new -key "$CA_DIR/root.key.new" -sha256 -days "$CA_DAYS" -config "$cfg" \
                -out "$CA_DIR/root.crt.new" ) >>"$LOG_FILE" 2>&1; then
    rm -f "$cfg" "$CA_DIR/root.key.new" "$CA_DIR/root.crt.new"
    die "Could not make the certificate authority. See $LOG_FILE."
  fi
  rm -f "$cfg"
  chmod 600 "$CA_DIR/root.key.new"; chmod 644 "$CA_DIR/root.crt.new"
  mv -f "$CA_DIR/root.key.new" "$CA_DIR/root.key"
  mv -f "$CA_DIR/root.crt.new" "$CA_DIR/root.crt"
  CA_NEW=1
  ok "Made a certificate authority that can only vouch for $host."
}

# caddy_reset_pki: make Caddy forget the certificates it made under an earlier CA, then restart it.
# Caddy keeps reusing a stored intermediate certificate even after its root changes.
caddy_reset_pki() {
  docker compose exec -T caddy rm -rf /data/caddy/pki/authorities/local /data/caddy/certificates/local \
    >>"$LOG_FILE" 2>&1 || true
  docker compose restart caddy >>"$LOG_FILE" 2>&1 || warn "Could not restart the web server. Run:  athena restart"
}

# ca_fingerprint: the root certificate's SHA-256 fingerprint, for checking copies on staff computers.
ca_fingerprint() { openssl x509 -in "$CA_DIR/root.crt" -noout -fingerprint -sha256 | cut -d= -f2; }