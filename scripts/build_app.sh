#!/usr/bin/env bash
# Build "dist/帳本 Ledger.app". Pass --install to also copy it into /Applications.
set -euo pipefail
cd "$(dirname "$0")/.."

# Signed with a fixed certificate, macOS keeps 完全取用磁碟 after a rebuild; an ad-hoc signature changes every time.
# The certificate is self-signed, so scripts/install.sh refuses such a build: for a Release use
# LEDGER_SIGN_IDENTITY=- (ad-hoc), see RELEASE.md.
IDENTITY="${LEDGER_SIGN_IDENTITY:-Personal Projects Code Signing}"
if [[ "$IDENTITY" != - ]]; then
  found="$(security find-identity -p codesigning)" || {
    echo "查詢憑證失敗，沒有打包：確認登入鑰匙圈正常後再執行一次" >&2
    exit 1
  }
  if [[ "$found" != *"\"$IDENTITY\""* ]]; then
    echo "找不到憑證「${IDENTITY}」"
    IDENTITY=-
  fi
fi

npm --prefix frontend ci
npm --prefix frontend run build
[[ -f packaging/Ledger.icns ]] || ./scripts/make_icon.sh
uv sync
uv run pyinstaller --noconfirm --clean Ledger.spec

codesign --force --deep --sign "$IDENTITY" "dist/帳本 Ledger.app" || {
  echo "簽章失敗：登入鑰匙圈可能鎖住了，解鎖後再執行一次" >&2
  exit 1
}
if [[ "$IDENTITY" == - ]]; then
  echo "簽章：臨時簽章（ad-hoc），換成這一版後要重新允許「完全取用磁碟」"
else
  echo "簽章：固定憑證「${IDENTITY}」"
fi
echo "Built dist/帳本 Ledger.app"

if [[ "${1:-}" == "--install" ]]; then
  rm -rf "/Applications/帳本 Ledger.app"
  ditto "dist/帳本 Ledger.app" "/Applications/帳本 Ledger.app"
  echo "Installed to /Applications/帳本 Ledger.app"
fi
