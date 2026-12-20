# R09 — 60個交易日曆核實與富果歷史深度驗證

## 新證據（2026-12-20）

富果首頁 FAQ（https://developer.fugle.tw/）仍稱近30日分鐘資料；新版 Historical Candles（https://developer.fugle.tw/docs/data/http-api/historical/candles/）則列出分K可追溯至2023-05-23、單次區間少於一年。兩個公開說明不一致，故修正 R07 的「30日必然上限」為帳戶權限尚待實測；不能由文件推定本人方案已取得長期行情或保存權利。

已逐月查核證交所實際市場成交報表（非推算工作日、非個股分K）：
- https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?date=20260901&response=html ：20日
- https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?date=20261001&response=html ：19日
- https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?date=20261101&response=html ：21日

固定三組各20日：9/1–9/30、10/1–11/2、11/3–11/30。正式研究上市股日曆60日合計；未使用市場報表的指數或金額判斷策略。確切日期及 SHA-256 由 calendar() 輸出（a4e21842a38a8a9058dda8ae9cfd2a46e3eb0e553467c52d6a7af7e7556a21e9）。此為日曆事前準備，不是完整資料凍結、也不是60日個股行情、當時交易資格或策略績效。R05/R06的12/14–18不重疊。R09深度測試日7/1和12/11也不在樣本中。

## 具有辨識力的新測試

選用先前已用於連線QA的1101，舊日2026-07-01（證交所7月 FMTQIK證實有交易）、近期控制2026-12-11（同上12月 FMTQIK可確認）。只為辨別歷史權限，不是選股推薦、不作策略回放。至多兩次原有金鑰認證請求，非30日內品質重測。不重試401/403/429，不繞過權限；400/404才容許再測近期控制。若服務忽略日期而回傳近期資料，R06時間校驗會拒絕。稀疏但有效同日資料只能確認該舊日可讀取，不能算完整樣本。

Windows 單檔交付：Daytrade_R09_Preflight.py。預設無網路只輸出日期；--probe-and-restore 需本人輸入 PROBE 確認私人研究授權、其他API客戶端閒置及同意盤外暫停；僅週末或平日晚間19:00–23:50，確認既有 V1.09.1-shadow 排程狀態後暫停、沿用 mutex 和60秒冷卻、原使用者 DPAPI 金鑰在記憶體內讀取、不印出、不儲存行情、不傳給第三方（只向既有官方 API 認證）。無排程變更、無安裝、無推播無下單。finally 嘗試恢復原排程並檢查 Running、預期版本、恢復時起的新心跳。強制關閉或電源中斷可能阻止恢復，需保持視窗開啟；如 RESTORE_NOT_VERIFIED 或 RESTORE_REVIEW_REQUIRED，回傳畫面勿重複停止。

本機 15 項工程測試通過，僅測試權限拒絕/日期誤回/恢復分支等；Windows DPAPI、實際 API 及本機排程尚未執行。雲端實際執行預設日曆模式 CALENDAR_VERIFIED_ENTITLEMENT_PENDING；Windows 模式 WINDOWS_REQUIRED；0真實行情請求、0新真實策略績效，deploy_allowed=false。此輪不混用模擬績效。

## 進入R08實證的其餘門檻

1. 舊日可讀也僅代表測試日可讀；下一步確認帳戶方案的完整日期範圍、個人回測及本機原始資料保存權利。若不能保存，需另建不落地的本機逐階段處理；不得虛假確認R07 storage attestation。若舊日拒絕且近期可讀，向富果客服 tech.support@fugle.tw 詢問可用方案與費用；不購買、不自行擴權。
2. 取得事前定義個股池各交易日資格（證交所每日當日沖銷交易標的及歷史暫停先賣後買名單 https://www.twse.com.tw/zh/report-index.html；盤前有效證據、帳戶權限仍需核對），不使用當日實際當沖成交量或今天可當沖股票名單倒填，不選擇事後績效好的股票。以實際佣金、所有適用交易稅、滑價及資金上限凍結 R08 參數；交易額度不得當作實有資本。
3. 把上列60日曆與授權資料、完整點時名單及成本串入 R08 freeze/screen/final；維持全樣本准入、固定候選及雙倍成本，不因盤外讀取成功就部署。仍缺原始行情與點時資格/成本，尚未執行實證。R08程式不改；正式掃描V1.09.1、APP V1.08.15、100元上限、原風控及配對不變。

## R09.1 實機回報與互斥釋放等待修正

本人第一次實機輸入PROBE：SCANNER_BUSY、requests_attempted=0、RUNNING_VERSION_HEARTBEAT_VERIFIED。後續只讀盤點：AI-Daytrade-V108-Shadow Running；Private-Push、V109-Research Ready；符合start_hidden.py的Python程序只有1個。此結果不支持當時存在重複掃描，但不能證明暫停瞬間的Mutex忙碌原因。原程式將Task Scheduler Ready直接當作可立即嘗試互斥，未容許程序退出的清理時間。

R09.1只修正預檢，不改正式掃描。保留使用者明示同意與單次暫停；等待原Task Ready且互斥鎖自行釋放（最多16次嘗試、約45秒額外等待，查詢本身另計），只對SCANNER_BUSY等待，不略過互斥、不強制殺程序、不修改排程。取得鎖後、每次API前重新檢查原排程仍Ready；若自動重啟或狀態不可讀即停止並恢復；保留60秒冷卻及最高2次API請求。22項本機測試通過（新增7項），沒有實機Windows驗證。新的單檔為Daytrade_R09_Preflight2.py。若仍然SCANNER_LOCK_TIMEOUT或SCANNER_TASK_NOT_READY，停止繼續重試，先另行診斷。舊日行情權限及策略績效仍未驗證，未部署。
