#!/usr/bin/env bash
# Build media + timelines from your locally synced OneDrive folder, for previewing before a push.
#   scripts/sync_local.sh            then: python3 -m http.server  → http://localhost:8000
set -euo pipefail
cd "$(dirname "$0")/.."
ONEDRIVE_PROJECTS="${ONEDRIVE_PROJECTS:-$HOME/Library/CloudStorage/OneDrive-Personal/OneDrivePictures/Projects}"

ONEDRIVE_PATH="${ONEDRIVE_PATH:-OneDrivePictures/Projects}"

# Captions live only on OneDrive's servers (set on the website), so fetch a listing with them if this Mac's
# rclone login works. Without it the build still runs and keeps the captions it already has.
listing="$(mktemp)"; trap 'rm -f "$listing"' EXIT
listing_args=()
if command -v rclone >/dev/null && rclone lsjson -R --files-only -M --hash "onedrive:$ONEDRIVE_PATH" \
     --filter "- .*" --filter "+ */publish/**" --filter "- **" > "$listing" 2>/dev/null; then
  listing_args=(--listing "$listing")
else
  echo "note: couldn't list OneDrive with rclone (run: rclone config reconnect onedrive:); captions not refreshed" >&2
fi

python3 scripts/build_media.py --source "$ONEDRIVE_PROJECTS" ${listing_args[@]+"${listing_args[@]}"} "$@"
python3 scripts/build_timeline.py --local-repos "$HOME/Dev"
du -sh media 2>/dev/null || true
