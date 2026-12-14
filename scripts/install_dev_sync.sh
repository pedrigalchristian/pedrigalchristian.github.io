#!/usr/bin/env bash
# Install (or reinstall) the launchd agent that runs scripts/dev_sync.py:
#   - whenever a folder is added to or removed from ~/Dev, ~/Dev/public or ~/Dev/private
#   - daily at 09:00, to catch changes deeper inside group folders (e.g. ~/Dev/public/utilities/new-repo)
# Log: ~/Library/Logs/dev-sync.log
#
#   scripts/install_dev_sync.sh            install / update
#   scripts/install_dev_sync.sh --remove   uninstall
#
# Re-run this after moving the portfolio folder, since the agent stores the script's full path.
set -euo pipefail

LABEL="com.${USER}.dev-sync"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
SCRIPT="$(cd "$(dirname "$0")" && pwd)/dev_sync.py"
DOMAIN="gui/$(id -u)"

launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
if [[ "${1:-}" == "--remove" ]]; then
  rm -f "$PLIST"
  echo "removed $LABEL"
  exit 0
fi

mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$(command -v python3)</string>
    <string>$SCRIPT</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>WatchPaths</key>
  <array>
    <string>$HOME/Dev</string>
    <string>$HOME/Dev/public</string>
    <string>$HOME/Dev/private</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>9</integer><key>Minute</key><integer>0</integer></dict>
  <key>ThrottleInterval</key><integer>60</integer>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/dev-sync.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/dev-sync.log</string>
</dict>
</plist>
EOF
plutil -lint "$PLIST" >/dev/null
launchctl bootstrap "$DOMAIN" "$PLIST"
echo "installed $LABEL → $SCRIPT (log: ~/Library/Logs/dev-sync.log)"
