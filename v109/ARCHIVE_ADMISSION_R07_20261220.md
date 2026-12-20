# R07 — 真實歷史行情來源及樣本外回測准入（2026-12-20）

## 實測與新發現

- R05：515/520 分K，1/2 stock-days 完整；R06：2078/2080，7/8 完整，2 個缺分鐘尚不能判定原因。沒有保留原始行情；兩輪並非策略回測。
- R07 執行來源容量診斷：富果公開 FAQ 說明近三十日分K；以 2026-12-20 為基準，前30曆日中排除 R05/R06 測試日期後，週一至週五最多16日（尚未扣除休市日）。即使每日取得資料，無法完成三段各20不同交易日的預先註冊要求。
- 實際執行 `python -m v109.r07_archive_gate diagnose`：BLOCKED_RETAIL_HISTORY_HORIZON；`freeze` 缺授權歷史檔案及成本輸入，BLOCKED_AUTHORIZED_ARCHIVE_AND_COST_INPUT_REQUIRED。0 新 API 請求、0 策略績效評估、無部署准許。這是可行性診斷，不是盈利結論。
- 官方來源：<https://developer.fugle.tw/>、<https://developer.fugle.tw/docs/data/http-api/historical/candles/>、<https://eshop.twse.com.tw/zh/category/sub/8>。上市交易資料另有官方歷史資料商品；訂閱、保存與加工許可需確認。未購買任何商品；未擷取/上傳私人資料。

## 准入方案

1. 先取得授權的歷史原始分鐘行情，覆蓋至少60個互不重疊的實際交易日，且排除 2026-12-14~18。來源如既有授權 archive，或向資料供應者洽詢歷史深度及合法保存範圍。無授權不得自行建立 raw archive。若無長期資料，另設未來前瞻樣本計畫，不縮短或混用本輪 holdout。
2. 盤前已知名單 CSV 欄位：symbol,date,exchange,instrument,known_at,long_allowed,short_allowed。須提供當時交易資格，不得用今天名單回填；日曆由官方實際開休市/停市紀錄建立，不用週一至週五推定真實交易日。
3. 本機 provenance JSON 欄位見 r07_archive_gate.freeze：source_kind 固定 AUTHORIZED_LOCAL_FUGLE_SCHEMA_ARCHIVE；license_reference、calendar_reference、eligibility_reference、cost_reference 是私人參考識別，不得上傳 GitHub；from、to、trading_dates 指定完整計畫日期；五個授權/完整/成本 attestation 必須為 true，僅代表本人確認，不是獨立稽核。費用為實際入場/出場全成本基點（佣金、交易稅、滑價等依適用條件保守估計），另需明確資本、可用總部位與風險預算；不可假定帳戶信用額度等於資本。
4. `freeze` 先封存來源中繼資料、盤前名單、程式、參數、日期分割的 SHA-256。60日是最低研究門檻，不保證足夠交易筆數或統計功效。此時不讀行情檔。完整准入後 `screen` 分別比較 discovery 及 holdout 中 A immediate_fixed / B confirm_trail / cash。必須兩段皆通過才准入 `final`。沿用 R06 所有預計 stock-days 皆完整、無補值、無漏日淘汰規則；不繞道不合格樣本。final 需同一 plan 的 screen 報告，hash 不是外部稽核/防蓄意重跑工具。缺資料則無績效。
5. 評估原有 R04 策略與資金限制；包含扣成本收益、交易數、勝率、期望值、回撤、成本加倍壓力測試、對現金及基準相對效益。只輸出匯總，無網路、無 raw 寫入、無金鑰、無掃描/推播/下單。另需考量成交假設、最低手續費、實際滑價/跳空、未實現回撤，不能據此直接宣稱部署有效。

## 本次閉環

R06 資料品質 → R07 來源跨度反證 → 授權檔案/實際日曆/點時資格/成本准入 → 時序凍結 → 真實歷史回測（尚未進行）。9 項本機 gate 測試，不含人工行情策略績效。正式 V1.09.1 不變；100 元（含）推播上限、私人推播設定及風控不變；介面修正另走獨立 main PR #85，不混入本研究。
