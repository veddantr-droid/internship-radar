#!/bin/bash
# Installs the Internship Radar Workday checker on this Mac (runs every 30 minutes while the Mac is awake).
# Remove it any time with:  launchctl unload ~/Library/LaunchAgents/com.veddant.internshipradar.plist && rm -rf ~/.internship-radar ~/Library/LaunchAgents/com.veddant.internshipradar.plist
set -e
DIR="$HOME/.internship-radar"
PLIST="$HOME/Library/LaunchAgents/com.veddant.internshipradar.plist"
mkdir -p "$DIR" "$HOME/Library/LaunchAgents"

if ! /usr/bin/python3 -c "print()" >/dev/null 2>&1; then
  echo "Python 3 is missing. macOS will offer to install the Command Line Tools: click Install, then run this command again."
  xcode-select --install || true
  exit 1
fi

curl -fsSL "https://raw.githubusercontent.com/veddantr-droid/internship-radar/main/mac/wd_check.py" -o "$DIR/wd_check.py"

if [ ! -s "$DIR/ntfy_topic" ]; then
  echo ""
  echo "Type your ntfy topic (the same private word your phone's ntfy app is subscribed to), then press Return."
  echo "It stays on this Mac. Leave it blank to get Mac notifications only."
  read -r TOPIC < /dev/tty
  printf "%s" "$TOPIC" > "$DIR/ntfy_topic"
  chmod 600 "$DIR/ntfy_topic"
fi

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.veddant.internshipradar</string>
  <key>ProgramArguments</key><array><string>/usr/bin/python3</string><string>$DIR/wd_check.py</string></array>
  <key>StartInterval</key><integer>1800</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$DIR/launchd.log</string>
  <key>StandardErrorPath</key><string>$DIR/launchd.log</string>
</dict></plist>
EOF

launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo ""
echo "Installed. The first check runs now and saves what is already open quietly (takes about 4 minutes)."
echo "After that it checks every 30 minutes; you get a notification for each new Workday internship. Progress: cat ~/.internship-radar/log.txt"
