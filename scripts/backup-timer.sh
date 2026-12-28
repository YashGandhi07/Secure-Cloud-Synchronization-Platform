#!/usr/bin/env bash
# GitHub's own schedule leaves out most turns. This lets the Mac start "Watch" every three hours: scripts/backup-timer.sh install | remove | status
# GitHub then looks whether a backup is due, makes it and restores it. The Mac only asks, with the sign-in that gh has in the keychain. A turn
# missed while the Mac slept is made up when it wakes. About 240 of the 2,000 free minutes a month, and the backups.
set -euo pipefail
name=com.personalcloud.backup-timer file=$HOME/Library/LaunchAgents/$name.plist log=$HOME/Library/Logs/personalcloud-backup-timer.log
owner=YashGandhi07 gh=$(command -v gh)
# No path inside Documents: macOS doesn't let background jobs read there.
ask="date -u; GH_TOKEN=\$($gh auth token --user $owner) $gh workflow run watch.yml --repo $owner/Secure-Cloud-Synchronization-Platform -f backup=false"
case "${1:-}" in
  install)
    mkdir -p "$(dirname "$file")"
    { echo '<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">'
      echo "<plist version=\"1.0\"><dict><key>Label</key><string>$name</string>"
      echo "<key>ProgramArguments</key><array><string>/bin/sh</string><string>-c</string><string>$ask</string></array>"
      echo '<key>StartCalendarInterval</key><array>'
      for h in 0 3 6 9 12 15 18 21; do echo "<dict><key>Hour</key><integer>$h</integer><key>Minute</key><integer>41</integer></dict>"; done
      echo "</array><key>StandardOutPath</key><string>$log</string><key>StandardErrorPath</key><string>$log</string></dict></plist>"; } > "$file"
    plutil -lint "$file"
    launchctl bootout "gui/$UID/$name" 2>/dev/null || true
    launchctl bootstrap "gui/$UID" "$file"; echo "installed" ;;
  remove) launchctl bootout "gui/$UID/$name" 2>/dev/null || true; rm -f "$file"; echo "removed" ;;
  status) launchctl print "gui/$UID/$name" 2>/dev/null | grep -E "state|runs|last exit" || echo "not installed"; tail -4 "$log" 2>/dev/null || true ;;
  once) env -i HOME="$HOME" USER="$USER" PATH=/usr/bin:/bin /bin/sh -c "$ask" ;;      # exactly what the timer does, now
  *) sed -n 2,4p "$0"; exit 2 ;;
esac
