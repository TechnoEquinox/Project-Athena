# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

# shellcheck shell=bash
# Shared by install.sh and upgrade.sh: put Athena's files in place and keep its containers patched.
# Needs ui.sh. Safe to run again.

: "${INSTALL_OWNER:=${ATHENA_INSTALL_OWNER:-root:root}}"   # tests set ATHENA_INSTALL_OWNER to their own user

# copy_release SRC DEST
# Copies Athena's files into the installed folder. DEST/.env and the built web pages are kept.
# Root runs `docker compose` in DEST every night and the server agent works from it, so every
# file must belong to root and nobody else may be able to change it.
copy_release() {
  local src="$1" dest="$2"
  mkdir -p "$dest"
  if [ "$(readlink -f "$src")" != "$(readlink -f "$dest")" ]; then
    tar -C "$src" --exclude=./.env --exclude=./web/dist --exclude=./web/node_modules -cf - . \
      | tar -C "$dest" --no-same-owner -xf -
  fi
  chown -R "$INSTALL_OWNER" "$dest"
  chmod -R go-w "$dest"
}

# refresh_images
# Downloads the newest PostgreSQL, Caddy and Node images and rebuilds Athena's own images on
# the newest Python image, so their security fixes reach this server. Run it in the installed
# folder. If Docker Hub can't be reached, Athena carries on with the images it already has.
refresh_images() {
  say "Downloading security updates for the database, web server and Python images..."
  if docker compose --profile tools pull db caddy web >>"$LOG_FILE" 2>&1 \
     && docker compose --profile tools build --pull api mailer migrate >>"$LOG_FILE" 2>&1; then
    ok "Images are up to date."
  else
    warn "Could not download newer images, so Athena keeps the ones it has. See $LOG_FILE. You can try again later with 'Update Athena's containers' on the Maintenance page."
  fi
}

# build_web DIR
# Builds the web pages in the webbuild container (see docker-compose.yml) and puts them in
# DIR/web/dist (audit finding L-8). The container sends them back as a tar stream, which is
# unpacked here, owned like the rest of DIR. Anything that is not a plain file or folder is
# dropped: Caddy follows symlinks, so one could expose its own files, such as the CA key.
# If the build fails, the pages already there are kept. Callers use it after || or in an if,
# where bash ignores set -e, so every step checks for itself.
build_web() {
  local - dir="$1" new
  set -o pipefail   # a failed build must not look like an empty, successful one (local - keeps this in here)
  rm -rf "$dir/web/node_modules"   # left by builds before v0.8.0, which ran as root in this folder
  new="$(mktemp -d)" || return 1
  if ! docker compose run --rm -T webbuild | tar -C "$new" --no-same-owner --no-same-permissions -xf -; then
    rm -rf "$new"; echo "Building the web pages failed." >&2; return 1
  fi
  find "$new" -mindepth 1 ! -type f ! -type d -print -delete | sed 's/^/Dropped (not a plain file): /' >&2
  if [ ! -s "$new/index.html" ]; then
    rm -rf "$new"; echo "The web build produced no index.html." >&2; return 1
  fi
  mkdir -p "$dir/web/dist" \
    && find "$dir/web/dist" -mindepth 1 -delete \
    && cp -R "$new"/. "$dir/web/dist"/ \
    && chown -R "$INSTALL_OWNER" "$dir/web/dist" \
    && chmod -R u=rwX,go=rX "$dir/web/dist" \
    || { rm -rf "$new"; echo "Could not put the new web pages in place." >&2; return 1; }
  rm -rf "$new"
}