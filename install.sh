#!/usr/bin/env bash
# Install (or update) the Sessions plugin from this checkout.
#
#   ./install.sh [--no-bar] [--keep-original]
#
#   --no-bar         copy the plugin, but leave it disabled
#   --keep-original  don't disable csnasci's io.github.csnasci.sessions
#
# Copies the plugin to ~/.config/omarchy/plugins/stateoff.sessions, restarts
# the Omarchy shell when anything changed (a running shell keeps the QML it has
# loaded), and enables the plugin the first time. The fork reads and writes the
# same sessions as the original (~/.local/share/omarchy-sessions), so the
# original is disabled rather than left running beside it.
#
# tmux sessions need this fork's tmux-resurrect (it knows RESURRECT_NO_CLIENT)
# in ~/.local/share/tmux/plugins/tmux-resurrect, or wherever
# OMARCHY_SESSIONS_RESURRECT points; see README.md.
set -euo pipefail

ID=stateoff.sessions
ORIGINAL=io.github.csnasci.sessions
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/$ID"
FILES=(Panel.qml manifest.json i18n bin lib vendor LICENSE README.md preview.png)

bar=yes
keep_original=no
while (($#)); do
  case "$1" in
    --no-bar) bar=no ;;
    --keep-original) keep_original=yes ;;
    -h | --help) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "install.sh: unknown option $1" >&2; exit 1 ;;
  esac
  shift
done

if [[ $EUID -eq 0 ]]; then
  echo "install.sh: run this as your user, not root" >&2
  exit 1
fi

# Stage the plugin, then compare it with what is installed.
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
for f in "${FILES[@]}"; do
  if [[ -e $SRC/$f ]]; then cp -a "$SRC/$f" "$stage/"; fi
done
find "$stage" -name __pycache__ -type d -prune -exec rm -rf {} +

changed=no
if ! diff -rq "$stage" "$DEST" >/dev/null 2>&1; then
  # Built next to the plugins folder, not in it: the shell would see a
  # half-copied plugin there.
  next="$(dirname "$(dirname "$DEST")")/.$ID.new"
  mkdir -p "$(dirname "$DEST")"
  rm -rf "$next"
  cp -a "$stage" "$next"
  rm -rf "$DEST"
  mv "$next" "$DEST"
  chmod 755 "$DEST/bin/omarchy-sessions" "$DEST/vendor/hypr-layout"
  changed=yes
  echo "Installed $ID to $DEST"
else
  echo "$ID is up to date"
fi

command -v omarchy >/dev/null || exit 0

enabled() {
  omarchy plugin list --json 2>/dev/null |
    jq -e --arg id "$1" 'any(.[]; .id == $id and .enabled)' >/dev/null
}

# A running shell keeps the QML it has already loaded.
if [[ $changed == yes ]]; then
  timeout 20 omarchy-restart-shell >/dev/null 2>&1 || true
  sleep 2
fi

# First install: take the original's place in the bar, else the right end.
if [[ $bar == yes ]] && ! enabled "$ID"; then
  if enabled "$ORIGINAL"; then
    omarchy plugin enable "$ID" --after "$ORIGINAL" || true
  else
    omarchy plugin enable "$ID" --section right || true
  fi
fi

if [[ $keep_original == no ]] && enabled "$ORIGINAL"; then
  omarchy plugin disable "$ORIGINAL" || true
fi
