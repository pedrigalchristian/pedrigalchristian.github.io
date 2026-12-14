#!/usr/bin/env bash
# Install the portfolio commit-msg hook into a project repo.
#
#   scripts/install_hooks.sh <repo-path> <OneDrive project folder name> [--require]
#
# Example:
#   scripts/install_hooks.sh ~/Dev/public/thermistor thermistor
#   scripts/install_hooks.sh ~/Dev/public/ball-on-beam ball-on-beam --require
#
# The hook is symlinked, so later improvements to hooks/commit-msg apply automatically.
set -euo pipefail

ONEDRIVE_PROJECTS="${ONEDRIVE_PROJECTS:-$HOME/Library/CloudStorage/OneDrive-Personal/OneDrivePictures/Projects}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"

repo="${1:?usage: install_hooks.sh <repo-path> <OneDrive project folder> [--require]}"
folder="${2:?usage: install_hooks.sh <repo-path> <OneDrive project folder> [--require]}"
require=false
[[ "${3:-}" == "--require" ]] && require=true

hooks_dir="$(git -C "$repo" rev-parse --absolute-git-dir)/hooks"
if [[ -n "$(git -C "$repo" config --get core.hooksPath || true)" ]]; then
  echo "note: $repo sets core.hooksPath; installing into that folder instead" >&2
  hooks_dir="$(cd "$repo" && cd "$(git config --get core.hooksPath)" && pwd)"
fi
target="$hooks_dir/commit-msg"

if [[ -e "$target" && "$(readlink "$target" || true)" != "$HERE/hooks/commit-msg" ]]; then
  mv "$target" "$target.backup.$(date +%s)"
  echo "existing commit-msg hook backed up next to it"
fi

mkdir -p "$hooks_dir" "$ONEDRIVE_PROJECTS/$folder/publish"
chmod +x "$HERE/hooks/commit-msg"
ln -sf "$HERE/hooks/commit-msg" "$target"
git -C "$repo" config portfolio.mediaDir "$ONEDRIVE_PROJECTS/$folder/publish"
git -C "$repo" config portfolio.requireMedia "$require"

echo "installed in $repo → media folder $folder/publish (require media: $require)"
