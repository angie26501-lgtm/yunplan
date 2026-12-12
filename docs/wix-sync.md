# GitHub 主版本 → Wix 預覽 → 確認後正式發布

本流程僅適用 yunplan。GitHub `main` 是網站程式的主要版本；Wix 不反向寫回 GitHub。
神助理與綠點帳本尚未接入，資料庫與瀏覽器帳本資料也不在此流程內。

## 已設定的流程

1. GitHub `main` 更新或手動執行 **Wix preview**，會產生預覽、正式兩份網站檔案與 SHA-256 清單。
2. 預覽全部加入 `noindex, nofollow, noarchive`。正式版本保留來源頁面的搜尋設定，不會直接移除原有私密頁的 noindex。
3. `WIX_PREVIEW_ENABLED=true` 且 `wix-preview` 環境有 `WIX_API_KEY` 才會使用官方 `wix preview` 建立獨立版本預覽；不覆蓋已發布的網站。
4. 預覽連結寫入 Actions 執行摘要，逐一讀取網址上的網站檔案核對；成功後保存對應 GitHub 提交的預覽收據。每個預覽保持原版本，後續更新會取得新的預覽連結。
5. 正式發布只可手動執行 **Wix production after approval**，指定已確認的預覽 run ID 與完整 commit SHA。
6. 正式發布受 `wix-production` 環境審核者核准。沒有成功預覽收據、SHA 不一致、未設定獨立正式站，均停止發布。
7. 發布採用原先預覽 run 產生的正式檔案，不重建較新提交。Artifacts 保留 30 天，超過期限需重新產生及確認預覽。

## 一次性部署授權

- 在 Wix 官方頁建立合適權限的 CI API key；不在聊天或程式碼中貼入。
- 將金鑰放在 GitHub `wix-preview` 環境的 `WIX_API_KEY` Secret。
- 核對權限及目標站後，將 repo variable `WIX_PREVIEW_ENABLED` 設為 `true`。
- 第一次自動部署成功且收據驗證通過，才算預覽自動同步已啟用。
- 預覽不使用舊版 ZIP 下載介面，避免將該介面不接受 CI 金鑰的限制誤當成網站檔案不存在。
- 正式站位置需另行確認後填入 `wix-sync.json` 的 `production`，不得填預覽站或直接替換既有 Wix 編輯器網站。
- 正式發布環境的部署金鑰獨立設定，並保留人工核准規則；本設定不修改 DNS、不購買方案。
- 正式站第一次檔案發布需要先確認並初始化；腳本遇到無法讀取現有檔案的站會停止，不把讀取失敗當成空站覆蓋。

## 檔案與資料

只從 Git 追蹤的網站檔案挑選：根目錄頁面與 `50plus/`、`assets/`、`ilan-care/`、`morning/`、`observe/`、`tools/`。
不發布 `.env`、SQL、README、GitHub 設定、部署工具、測試或備份。檔案白名單與 Git 追蹤清單共同決定內容。
Wix 端若有 GitHub 沒有的檔案，停止同步並等待刪除或保留決定，不自動刪除。
網站內容請先改 GitHub。若有人改了 Wix，先將修改合回 GitHub 再發布，避免版本互相覆蓋。

## 手動重跑與回復

- 預覽同步：GitHub Actions → Wix preview → Run workflow，選 `main`。
- 正式發布：確認預覽 → Wix production after approval → 填 run ID 與 SHA → 檢查待核准部署 → Approve。
- 回復：指定仍保有完整 artifact 與成功預覽收據的舊 run，重新執行人工核准流程；若會刪除目前站上的檔案，需先另外處理刪除核准。
- 不確定發布是否成功時，先讀回 Wix，勿直接重複發布。

## 官方依據

- https://dev.wix.com/docs/api-reference/account-level/sites/skills/upload-a-website-or-html-files.md
- https://dev.wix.com/docs/wix-cli/cli/command-reference/global-commands/login
- https://dev.wix.com/docs/wix-cli/cli/command-reference/global-commands/token
- https://docs.github.com/en/rest/deployments/environments
