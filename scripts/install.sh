#!/bin/bash
# 安裝或更新「帳本 Ledger」：
#   curl -fsSL https://raw.githubusercontent.com/Nobby3190/Portfolio-Ledger/main/scripts/install.sh | bash
# 只會換掉 App 本身，不會動到 ~/Library/Application Support/帳本 Ledger/ 裡的資料。
set -euo pipefail

API="https://api.github.com/repos/Nobby3190/Portfolio-Ledger/releases/latest"
NAME="帳本 Ledger.app"
DEST="${LEDGER_INSTALL_DIR:-/Applications}"
TMP=""
STAGE=""

fail() { echo "✗ $*" >&2; exit 1; }

cleanup() {
  trap '' INT TERM HUP  # 還原到一半不能再被中斷
  # 換到一半失敗時，把舊版放回去
  if [[ -n "$STAGE" && -d "$STAGE/old.app" && ! -e "$DEST/$NAME" ]]; then
    if mv "$STAGE/old.app" "$DEST/$NAME"; then
      echo "已放回舊版。" >&2
    else
      echo "✗ 舊版在 $STAGE/old.app ，請手動移回「${DEST}」並改名為「${NAME}」。" >&2
      STAGE=""
    fi
  fi
  [[ -z "$STAGE" ]] || rm -rf "$STAGE"
  [[ -z "$TMP" ]] || rm -rf "$TMP"
}

json() { plutil -extract "$1" raw -o - "$TMP/release.json" 2>/dev/null; }

check_not_running() {
  local status=0
  pgrep -f "$DEST/$NAME/Contents/MacOS/" >/dev/null || status=$?
  case "$status" in
    0) fail "帳本 Ledger 還開著。請切到它按 ⌘Q 結束（關掉視窗不算），再執行一次。" ;;
    1) ;;  # 沒有開著
    *) fail "無法確認帳本 Ledger 是不是還開著，沒有安裝。" ;;
  esac
}

# 全部包在 main 裡：下載到一半斷線時，不會執行不完整的腳本
main() {
  [[ "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" == 1 ]] || fail "只支援 Apple Silicon（M1 以後）的 Mac。"
  local os; os="$(sw_vers -productVersion)"
  [[ "${os%%.*}" -ge 13 ]] || fail "需要 macOS 13 以上，這台是 ${os}。"
  [[ -d "$DEST" && -w "$DEST" ]] || fail "沒有權限寫入 ${DEST}，請改用管理員帳號執行。"
  check_not_running

  trap cleanup EXIT
  trap 'exit 130' INT TERM HUP
  TMP="$(mktemp -d)"

  echo "查詢最新版…"
  curl -fsSL --retry 2 -o "$TMP/release.json" "$API" || fail "連不到 GitHub，請稍後再試。"
  local tag i=0 asset url="" digest=""
  tag="$(json tag_name)" || fail "讀不到版本資訊，請稍後再試。"
  while asset="$(json "assets.$i.name")"; do
    if [[ "$asset" == *-arm64.zip ]]; then
      url="$(json "assets.$i.browser_download_url")" || url=""
      digest="$(json "assets.$i.digest")" || digest=""
      break
    fi
    i=$((i + 1))
  done
  [[ -n "$url" ]] || fail "$tag 沒有可以安裝的檔案。"
  [[ "$digest" == sha256:* ]] || fail "$tag 沒有雜湊值，無法核對下載的檔案。"

  echo "下載 ${tag}…"
  curl -fL --retry 2 --progress-bar -o "$TMP/ledger.zip" "$url" || fail "下載失敗，請再試一次。"
  [[ "sha256:$(shasum -a 256 "$TMP/ledger.zip" | cut -d' ' -f1)" == "$digest" ]] \
    || fail "下載的檔案不完整，請再試一次。"
  ditto -x -k "$TMP/ledger.zip" "$TMP/app" || fail "解壓縮失敗。"
  codesign --verify --deep --strict "$TMP/app/$NAME" 2>/dev/null || fail "App 內容不完整，沒有安裝。"

  # 先完整複製到同一個磁碟，再換上去；中途失敗時舊版還在
  STAGE="$(mktemp -d "$DEST/.ledger-install.XXXXXX")"
  ditto "$TMP/app/$NAME" "$STAGE/new.app" || fail "複製失敗，可能是磁碟空間不足。"
  check_not_running
  if [[ -e "$DEST/$NAME" ]]; then
    mv "$DEST/$NAME" "$STAGE/old.app" || fail "無法換掉舊版，沒有更動。"
  fi
  mv "$STAGE/new.app" "$DEST/$NAME" || fail "安裝失敗。"

  echo "✓ 已安裝帳本 Ledger ${tag#v}"
  open "$DEST/$NAME" || echo "請到「應用程式」打開帳本 Ledger。"
}

main "$@"
