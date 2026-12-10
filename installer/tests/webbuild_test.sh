#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

# Tests build_web in installer/lib/deploy.sh (audit finding L-8) with a pretend docker that sends
# back a tar stream of built pages.  Run:  bash installer/tests/webbuild_test.sh
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT
pass=0; fail=0
t() { local name="$1"; shift; if "$@"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $name"; fi; }
no() { ! "$@"; }

# The pretend docker sends $D/built as a tar stream, or fails if FAIL is set.
mkdir -p "$D/bin"
cat >"$D/bin/docker" <<'X'
#!/usr/bin/env bash
echo "docker $*" >>"$FAKE_LOG"
[ -n "${FAIL:-}" ] && { echo "pretend build failure" >&2; exit 1; }
tar -C "$BUILT" -cf - .
X
chmod +x "$D/bin/docker"
ATHENA_INSTALL_OWNER="$(id -u):$(id -g)"
export PATH="$D/bin:$PATH" FAKE_LOG="$D/log" BUILT="$D/built" LOG_FILE="$D/install.log" ATHENA_INSTALL_OWNER
# shellcheck source=/dev/null
. "$ROOT/installer/lib/ui.sh"
# shellcheck source=/dev/null
. "$ROOT/installer/lib/deploy.sh"

new_world() {   # an installed Athena with old pages and an old node_modules, and a fresh build
  rm -rf "$D/opt" "$D/built"; : >"$D/log"
  mkdir -p "$D/opt/web/dist/assets" "$D/opt/web/node_modules/x" "$D/built/assets"
  echo old >"$D/opt/web/dist/index.html"; echo old >"$D/opt/web/dist/assets/old.js"
  echo new >"$D/built/index.html"; echo new >"$D/built/assets/app.js"
  chmod 600 "$D/built/assets/app.js"
  ln -s /etc/hostname "$D/opt/web/dist/old-link"
}

new_world
t builds              build_web "$D/opt" 2>"$D/err"
t uses_webbuild       grep -q "compose run --rm -T webbuild$" "$D/log"
t new_pages           [ "$(cat "$D/opt/web/dist/index.html")" = "new" ]
t new_assets          [ "$(cat "$D/opt/web/dist/assets/app.js")" = "new" ]
t old_files_gone      [ ! -e "$D/opt/web/dist/assets/old.js" ] && [ ! -L "$D/opt/web/dist/old-link" ]
t readable_by_caddy   [ "$(stat -c %a "$D/opt/web/dist/assets/app.js")" = 644 ]
t nobody_else_writes  [ -z "$(find "$D/opt/web/dist" -perm /022 -print -quit)" ]
t node_modules_gone   [ ! -e "$D/opt/web/node_modules" ]

# Caddy follows symlinks, so a link in the build could serve the CA key or any other file it can reach.
new_world
ln -s /athena-ca/root.key "$D/built/key.txt"
ln -s /etc "$D/built/assets/etc"
ln -s assets/app.js "$D/built/alias.js"   # even a link inside the folder: plain files only
mkfifo "$D/built/pipe"
t builds_with_links   build_web "$D/opt" 2>"$D/err"
t links_dropped       [ -z "$(find "$D/opt/web/dist" ! -type f ! -type d -print -quit)" ]
t says_what_it_dropped grep -q "Dropped (not a plain file): .*pipe" "$D/err"
t inner_link_dropped  grep -q "Dropped (not a plain file): .*alias.js" "$D/err"
t rest_still_there    [ "$(cat "$D/opt/web/dist/index.html")" = "new" ]

# A failed or empty build keeps the pages already there.
new_world
t failure_reported    no env FAIL=1 bash -c ". '$ROOT/installer/lib/ui.sh'; . '$ROOT/installer/lib/deploy.sh'; build_web '$D/opt'" 2>"$D/err"
t failure_keeps_pages [ "$(cat "$D/opt/web/dist/index.html")" = "old" ]
t failure_says_so     grep -q "Building the web pages failed" "$D/err"

new_world
rm "$D/built/index.html"
t empty_build_refused no build_web "$D/opt" 2>"$D/err"
t empty_keeps_pages   [ "$(cat "$D/opt/web/dist/index.html")" = "old" ]
t empty_says_so       grep -q "produced no index.html" "$D/err"

# A path that climbs out of the folder is refused by tar, so nothing lands outside it.
new_world
python3 - "$D" <<'PY'
import io, sys, tarfile
d = sys.argv[1]
with tarfile.open(f"{d}/evil.tar", "w") as tar:
    for name, data in (("index.html", b"new"), ("../../escaped.txt", b"bad")):
        info = tarfile.TarInfo(name); info.size = len(data); tar.addfile(info, io.BytesIO(data))
PY
cat >"$D/bin/docker" <<'X'
#!/usr/bin/env bash
cat "$EVIL"
X
EVIL="$D/evil.tar" build_web "$D/opt" 2>"$D/err"
t no_escape           [ ! -e /escaped.txt ] && [ ! -e "${TMPDIR:-/tmp}/escaped.txt" ] && [ ! -e "$D/opt/web/escaped.txt" ]

echo "passed: $pass  failed: $fail"; [ "$fail" -eq 0 ]