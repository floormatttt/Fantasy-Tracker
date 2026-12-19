#!/bin/bash
# Refresh NBA data on this Mac and push it to GitHub.
# stats.nba.com doesn't answer GitHub's runners, so the fetch has to happen here.
#
# It works in its own copy of the repository (~/.fantasy-tracker-sync), so it
# never touches unfinished work in your project folder.
#
#   sync_nba.sh            refresh, commit and push once
#   sync_nba.sh --install  also run it automatically every day at 4:00 (macOS launchd)
#
# Stop the daily run:
#   launchctl bootout gui/$(id -u)/com.fantasytracker.nbasync
#   rm ~/Library/LaunchAgents/com.fantasytracker.nbasync.plist
set -euo pipefail

REPO_URL="https://github.com/floormatttt/Fantasy-Tracker.git"
CLONE="$HOME/.fantasy-tracker-sync"
VENV="$HOME/.fantasy-tracker-venv"
LABEL="com.fantasytracker.nbasync"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/fantasy-tracker-nba.log"

install_job() {
    mkdir -p "$(dirname "$PLIST")"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$LABEL</string>
    <key>ProgramArguments</key>
    <array><string>/bin/bash</string><string>$CLONE/python/FBB pipeline/sync_nba.sh</string></array>
    <key>StartCalendarInterval</key>
    <dict><key>Hour</key><integer>4</integer><key>Minute</key><integer>0</integer></dict>
    <key>StandardOutPath</key><string>$LOG</string>
    <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "Installed: runs daily at 4:00 (or on wake if the Mac was asleep)."
}

# Everything runs inside main so that updating this file mid-run is harmless.
main() {
    echo "=== $(date) ==="

    if [ ! -x "$VENV/bin/python" ]; then
        /usr/bin/python3 -m venv "$VENV"
        "$VENV/bin/pip" install -q requests 'urllib3<2'
    fi

    [ -d "$CLONE/.git" ] || git clone -q --depth 1 "$REPO_URL" "$CLONE"
    cd "$CLONE"
    # This copy belongs to the script: always start from what GitHub has.
    git fetch -q origin main
    git reset -q --hard origin/main

    (cd "python/FBB pipeline" && PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" update_nba_daily.py)

    git add "Past FBB Data" "Past FBB Gamelog" frontend/public/nba_data frontend/public/nba_gamelog
    # The manifest only holds a timestamp, so on its own it isn't new data.
    if git diff --cached --quiet -- . ':!frontend/public/nba_data/manifest.json'; then
        echo "No data changes."
    else
        git commit -q -m "NBA data refresh $(date +%Y-%m-%d)"
        git push -q origin HEAD:main
        echo "Pushed NBA data."
    fi

    if [ "${1:-}" = "--install" ]; then
        install_job
    fi
}

main "$@"
exit
