# 帳本 Ledger

把投資（台股、美股）和現金帳戶放在同一本帳裡的 Mac 桌面 app。交易用一行字記，報價和匯率自動抓，資料只存在本機。

## 安裝

需要 Apple Silicon（M1 以後）的 Mac，macOS 13 以上。打開「終端機」貼上這行，更新也用同一行：

```sh
curl -fsSL https://raw.githubusercontent.com/Nobby3190/Portfolio-Ledger/main/scripts/install.sh | bash
```

更新前先按 ⌘Q 結束舊版，資料會保留。每版的改動見 [Releases](https://github.com/Nobby3190/Portfolio-Ledger/releases/latest)。

## 自己打包

需要：

- macOS
- [uv](https://docs.astral.sh/uv/)（`brew install uv`）
- Node.js（`brew install node`）

```sh
git clone https://github.com/Nobby3190/Portfolio-Ledger.git
cd Portfolio-Ledger
./scripts/build_app.sh --install
```

會產生 `dist/帳本 Ledger.app` 並複製到「應用程式」。不加 `--install` 就只產生、不複製。

## 不打包直接執行

```sh
uv sync
npm --prefix frontend install
npm --prefix frontend run build
uv run portfolio-ledger
```

## 關閉與結束

按 × 或 ⌘W 只會收起視窗，程式留在背景繼續更新報價和提醒；點 Dock 圖示叫回視窗。要真的結束，按 ⌘Q。

## 刷卡帶入

可以從 Mac 的「郵件」讀信用卡刷卡通知，列在「收支」最上面，勾選後才記成支出。目前支援國泰世華。

1. 「系統設定 → 隱私權與安全性 → 完全取用磁碟」加入帳本 Ledger，再重新打開
2. 在「設定」打開「從『郵件』帶入刷卡通知」，選每張卡記到哪個信用卡帳戶；從哪天開始在「進階」改

標「可能已記過」「可能重複」「可能有退款」的預設不勾，確認後再記。退款請自己記。讀不懂的通知會列出日期，裡面的刷卡請自己記。

預設關閉。只讀本機信件，不更動信件，也不連網；資料庫只存消費的日期、金額、店名等欄位，不存信件內容。

## 資料

資料庫在 `~/Library/Application Support/帳本 Ledger/data.db`，每次啟動和每天換日時自動備份到同資料夾的 `backups/`（保留 10 份）。
