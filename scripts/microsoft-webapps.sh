#!/usr/bin/env bash
set -euo pipefail
BIN="$(command -v microsoft-edge-stable || command -v microsoft-edge || command -v chromium || command -v chromium-browser || true)"
[[ -n "$BIN" ]] || { echo 'Install Microsoft Edge or Chromium first.' >&2; exit 2; }
APPS="$HOME/.local/share/applications"
mkdir -p "$APPS"
write_app() {
  local name="$1" url="$2" slug
  slug="$(printf '%s' "$name" | tr '[:upper:] ' '[:lower:]-')"
  cat > "$APPS/aether-$slug.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=$name
Comment=Open $name web application
Exec=$BIN --app=$url
Terminal=false
Categories=Office;Network;
EOF
  chmod 0644 "$APPS/aether-$slug.desktop"
}
write_app Word https://www.office.com/launch/word
write_app Excel https://www.office.com/launch/excel
write_app PowerPoint https://www.office.com/launch/powerpoint
write_app Outlook https://outlook.office.com/mail/
write_app OneDrive https://onedrive.live.com/
write_app Teams https://teams.microsoft.com/
write_app OneNote https://www.onenote.com/notebooks
write_app SharePoint https://www.office.com/launch/sharepoint
write_app PowerBI https://app.powerbi.com/
write_app PowerApps https://make.powerapps.com/
write_app PowerAutomate https://make.powerautomate.com/
echo "Created Microsoft 365 web-app launchers in $APPS. Sign in using your own licensed account."
