#!/bin/bash
# Refresh NBA data on this Mac and push it to GitHub.
# stats.nba.com doesn't answer GitHub's runners, so the fetch has to happen here.
#
#   sync_nba.sh            refresh, commit and push once
#   sync_nba.sh --install  also run it automatically every day at 4:00 (macOS launchd)
#
# Stop the daily run:
#   launchctl bootout gui/$(id -u)/com.fantasytracker.nbasync
set -euo pipefail

SCRIPT="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
REPO="$(cd "$(dirname "$SCRIPT")/../.." && pwd)"
VENV="$HOME/.fantasy-tracker-venv"
LABEL="com.fantasytracker.nbasync"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [ ! -x "$VENV/bin/python" ]; then
    /usr/bin/python3 -m venv "$VENV"
    "$VENV/bin/pip" install -q requests 'urllib3<2'
fi

if [ "${1:-}" = "--install" ]; then
    mkdir -p "$(dirname "$PLIST")"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$LABEL</string>
    <key>ProgramArguments</key>
    <array><string>/bin/bash</string><string>$SCRIPT</string></array>
    <key>StartCalendarInterval</key>
    <dict><key>Hour</key><integer>4</integer><key>Minute</key><integer>0</integer></dict>
    <key>StandardOutPath</key><string>$HOME/Library/Logs/fantasy-tracker-nba.log</string>
    <key>StandardErrorPath</key><string>$HOME/Library/Logs/fantasy-tracker-nba.log</string>
</dict>
</plist>
EOF
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "Installed: runs daily at 4:00 (or on wake if the Mac was asleep)."
fi

cd "$REPO"
git pull --rebase --autostash
(cd "python/FBB pipeline" && PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" update_nba_daily.py)

git add "Past FBB Data" "Past FBB Gamelog" frontend/public/nba_data frontend/public/nba_gamelog
if ! git diff --cached --quiet; then
    git commit -q -m "NBA data refresh $(date +%Y-%m-%d)"
fi
git push
