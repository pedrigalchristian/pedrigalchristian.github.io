#!/usr/bin/env bash
# Build media + timelines from your locally synced OneDrive folder, for previewing before a push.
#   scripts/sync_local.sh            then: python3 -m http.server  → http://localhost:8000
set -euo pipefail
cd "$(dirname "$0")/.."
ONEDRIVE_PROJECTS="${ONEDRIVE_PROJECTS:-$HOME/Library/CloudStorage/OneDrive-Personal/OneDrivePictures/Projects}"

python3 scripts/build_media.py --source "$ONEDRIVE_PROJECTS" "$@"
python3 scripts/build_timeline.py --local-repos "$HOME/Dev"
du -sh media 2>/dev/null || true
