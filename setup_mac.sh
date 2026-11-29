#!/bin/bash
# One-time setup. Run with:  bash ~/Desktop/protein-deals/setup_mac.sh
# It: moves the project to your home folder, connects it to GitHub, turns on the
# GitHub page your phone opens, and schedules the automatic weekly update.
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/protein-deals"
REPO=protein-deals

say() { printf "\n\033[1m%s\033[0m\n" "$1"; }

say "1/5  Checking git"
if ! git --version >/dev/null 2>&1; then
  echo "Git isn't installed yet. A window should pop up offering to install it."
  echo "Click Install, wait for it to finish, then run this same command again."
  xcode-select --install 2>/dev/null || true
  exit 1
fi
echo "ok"

say "2/5  Moving the project to $DEST"
# macOS blocks background jobs from reading the Desktop, so it can't live there.
if [ "$SRC" != "$DEST" ]; then
  if [ -e "$DEST" ]; then
    echo "There's already a folder at $DEST. Rename or delete it, then run this again."
    exit 1
  fi
  mv "$SRC" "$DEST"
fi
cd "$DEST"
rm -rf .venv .github   # rebuilt below; updates run on this Mac, not GitHub's servers (Coles blocks those)
python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
chmod +x update.sh
echo "ok"

say "3/5  Connecting to GitHub"
read -r -s -p "Paste your GitHub token (nothing shows while you paste, that's normal), then press Enter: " TOKEN
echo
api() { curl -sS -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github+json" "$@"; }
GHUSER=$(api https://api.github.com/user | python3 -c 'import sys, json; print(json.load(sys.stdin).get("login", ""))')
if [ -z "$GHUSER" ]; then
  echo "GitHub didn't accept that token. Make a new one (step 2 of the instructions) and run this again."
  exit 1
fi
echo "Signed in as $GHUSER"
if [ "$(api -o /dev/null -w '%{http_code}' "https://api.github.com/repos/$GHUSER/$REPO")" = "404" ]; then
  api -X POST https://api.github.com/user/repos \
    -d "{\"name\":\"$REPO\",\"private\":false,\"description\":\"Personal protein deals tracker\"}" >/dev/null
  echo "Created github.com/$GHUSER/$REPO"
fi

# Save the token in the Mac keychain so the weekly update can push without asking.
if git credential-osxkeychain 2>&1 | grep -qi usage; then
  git config --global credential.helper osxkeychain
  printf "protocol=https\nhost=github.com\nusername=%s\npassword=%s\n\n" "$GHUSER" "$TOKEN" | git credential-osxkeychain store
else
  git config --global credential.helper store
  printf "protocol=https\nhost=github.com\nusername=%s\npassword=%s\n\n" "$GHUSER" "$TOKEN" | git credential-store store
fi

say "4/5  Uploading and turning on your page"
[ -d .git ] || git init -q
git checkout -q -B main
git config user.name "$GHUSER"
git config user.email "$GHUSER@users.noreply.github.com"
git add -A
git commit -qm "Protein deals" || true
git remote remove origin 2>/dev/null || true
git remote add origin "https://github.com/$GHUSER/$REPO.git"
git push -q -u origin main --force
api -X POST "https://api.github.com/repos/$GHUSER/$REPO/pages" \
  -d '{"source":{"branch":"main","path":"/docs"}}' >/dev/null || true
echo "ok"

say "5/5  Scheduling the automatic update (every evening 7pm check, full update Wednesdays)"
PLIST="$HOME/Library/LaunchAgents/com.proteindeals.update.plist"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.proteindeals.update</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$DEST/update.sh</string></array>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>19</integer><key>Minute</key><integer>7</integer></dict>
  <key>StandardOutPath</key><string>$DEST/update.log</string>
  <key>StandardErrorPath</key><string>$DEST/update.log</string>
</dict>
</plist>
EOF
launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "ok"

URL="https://$(echo "$GHUSER" | tr '[:upper:]' '[:lower:]').github.io/$REPO/"
say "Done! Your app: $URL"
echo "(GitHub takes 1-2 minutes to switch the page on the first time.)"
echo "Open that link on your phone, then: Share > Add to Home Screen."
