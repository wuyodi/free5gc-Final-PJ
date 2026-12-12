# 單 VM HA 實測結果與比較

結果截至 2026-12-08；這是一個工作目錄含修改的研究原型，未宣稱原始 upstream
全部功能／規範相容。數值來自已保存的 JSON，原資料沒有因整理報告而改寫。
[CSV](lab/results/measurement-summary-20261208.csv) 保留單次量測與來源，
[來源雜湊](lab/results/measurement-summary-sources-20261208.json) 可核對版本。

## 指標讀法

- **最大回覆間隔**：ping 相鄰回覆的最大時間差，包含約 100 ms 探測週期、排程與網路延遲；不等於精確中斷時間，也不能直接減掉 100 ms 當成精確恢復時間。
- **丟包率**：整段探測的 `(sent-received)/sent`。沒有丟包不代表控制面可用；另驗證原 Session、NAS 計數與後續釋放／建立。
- **checkpoint ready 觀測時間**：操作開始到工具讀到可接手狀態，含 Pod 重建與輪詢；不是資料面的中斷時間。
- **majority 寫入恢復**：資料庫故障注入到第一次在新 primary 成功的 majority 寫入，受 client timeout、選主及重試影響。
- 探測首尾沒有有效回覆時，不提供有界中斷估計。失敗 baseline 中看似很小的回覆間隔可能只來自故障前，不能解讀為快速恢復。

## 沒有狀態恢復的歷史基準

| 測試 | 探測 | 控制面結果 | 可以支持的結論 |
|---|---|---|---|
| [AMF 重啟](lab/results/amf-restart-20261207.json) | 100/100 | 既有 Session 釋放失敗 | 資料面存活不等於 AMF 接手成功 |
| [SMF 無 restore 重啟](lab/results/smf-sequence-restart-baseline-20261208.json) | 18/200，丟包 91% | 原 SMContext 查無資料，UE 未收到 Release | 在觀測視窗內未恢復服務；不報精確恢復時間 |

這些測試使用本地程式及當時的 Compose 環境；不是 pristine upstream 的全 NF 基準。
與後面的 Kubernetes／新版 binary 有環境及版本差異，因此不計算「提升幾倍」或
歸因全部改善幅度給某一修正。統一上游 baseline 與完整受控 A/B 仍未完成。

原版對照的建置準備已完成，見
[來源與 binary 雜湊](lab/results/upstream-baseline-build-first-20261208.json)。
AMF `72356a3`、SMF `4566f91`、UPF `616a4ff` 已核對官方 commit，從 Git archive
隔離匯出，以原始 go.mod／go.sum 建置；502 個來源檔案的建置前後雜湊一致，
三個 binary 的 `--help` 檢查通過。這只是建置證據，尚未部署或進行故障量測。
原版 SMF 的 util 版本早於目前 HA SMF；後續 upstream／HA 比較需揭露此差異，
若要隔離 HA 功能的效果，另需相同相依版本下的 HA 關閉對照。

隨後的[原版 SMF 相容性實驗](lab/results/upstream-smf-compatibility-first-20261208.json)
未通過建立 Session 的前置門檻，**沒有注入故障或產生恢復時間數據**。
原版 SMF 成功啟動、向 NRF 註冊並建立 UPF2 PFCP association，但目前 AMF
拒絕其絕對形式 `NFService.apiPrefix`，UE 收到 `PAYLOAD_NOT_FORWARDED`。
這是混合版本的互通限制，不能當作原版故障恢復較差的證據。
另保存設定轉換失敗：OAM `Cidr` 需映射為 YAML `cidr`，`<nil>` AN IP 需移除，
且不能讓 YAML 重編碼把 `010203` SD 改為八進位整數。修正後已用原版 factory 驗證。
[計畫性恢復 HA](lab/results/k8s-upstream-smf-restore-first-20261208.json)通過，
原 AMF／UPF2／relay／gNB／CHF Pod 保留，重建雙 UE 各 5/5。
同一 binary 的 HA 開啟／關閉對照如下；這不稱為 pristine upstream。

## SMF 同版本 HA 開啟／關閉對照

[固定輸入](lab/results/smf-same-binary-inputs-20261208.json)核對同一 SMF binary
`5d4d055a…`、runtime image、config、CLI、NF Instance ID 與 endpoint。
關閉組移除 standby、HA env 與 checkpoint mount；不改動 binary 相依版本。
兩組均使用兩 UE，每次 300 個 100 ms 探測，故障為目前 owner 的 SIGKILL。
切換組別前正常解除 UE、封存空 checkpoint；每組重建新的 Session。

| 條件 | 每 UE 收到 | 每 UE 最大回覆間隔（ms） | 後續 Session 釋放／重建 |
|---|---|---|---|
| HA 關閉，無故障 | 各 300/300 | 125.867／125.882 | 通過 |
| HA 關閉，SMF 故障 | 各 20/300，丟包各 93.333% | 觀測尾端未恢復，不提供有界值 | 失敗，SMContext 不存在 |
| HA 開啟，無故障 | 各 300/300 | 112.543／122.506 | 通過 |
| HA 開啟，SMF 故障 | 各 300/300 | 111.135／113.562 | 通過 |

[八筆 UE 數據 CSV](lab/results/smf-same-binary-comparison-20261208.csv)及
[來源 SHA256](lab/results/smf-same-binary-comparison-sources-20261208.json)保留四次結果。
兩個故障組的程序均重啟一次；HA 關閉時 UE 仍顯示相同 IP／Session ID，
但資料流與控制面均不可用，不能將 `sessions_preserved` 外部欄位解讀為 SMF context 保留。
HA 專用的內部 NAS／PFCP／refs 驗收另見既有結果；此共用工具不讀取 checkpoint。
四次最大排程採樣間隔 30.495–54.677 ms，未觸發 1 秒環境停頓門檻。

這是每條件一輪的初步功能對照，順序為 off control、off fault、on control、on fault，
尚非交替順序多輪試驗；不能估計 p99、最壞中斷時間或長期可用性。
無 HA 的 context 遺失也不能宣稱計費記錄完整，CHF 記憶體快取／用量完整性未由本輪驗證。
探測器另補了全丟包的負結果處理，避免 ping exit 1 被當成工具中止；82 項工具測試通過。

## 反覆 Session 操作的有界持續觀測

[第二輪](lab/results/k8s-session-soak-second-20261208.json)完成 600.128 秒及
20 次 UE2 釋放／重建。UE1 連續流量 **5832/5832**，最大回覆間隔 133.814 ms；
UE2 每次重建後流量、原 UE1 Session identity、AMF ready、SDM 各一及計費 refs
皆通過。容器 identity／restart count 未變；UE2 恰有 20 次預期的建立請求，
兩 UE 都沒有新註冊、認證或 radio failure，最後各 5/5。

| 觀測 | 起始 | 收尾 | 期間範圍 |
|---|---:|---:|---:|
| AMF owner RSS（KiB） | 36288 | 36780 | 35968–36904 |
| SMF owner RSS（KiB） | 37168 | 37456 | 37044–38316 |
| AMF 序列化 checkpoint（bytes） | 11569 | 11570 | — |
| SMF 序列化 payload（bytes） | 47855 | 48009 | — |

checkpoint 觀測最久 769.412 ms，包含 kubectl 與短暫 dirty 等待，不是 NF 恢復時間。
最大排程採樣間隔 48.364 ms。上述記憶體與序列化大小只是這個視窗的觀測，不能
證明沒有記憶體洩漏、磁碟用量不增長或長期可用性。
完整 22 個起始／循環／收尾樣本見 [CSV](lab/results/session-soak-second-samples-20261208.csv)，
並附[來源雜湊](lab/results/session-soak-second-source-20261208.json)。

[第一輪](lab/results/k8s-session-soak-first-20261208.json)在 530.567 秒因瞬間 SMF
dirty 而中止，保存 17 次成功循環，未達門檻。工具中止使 ping 缺少完整尾部統計，
其 sent/received=0 表示未取得完整統計，不是實測全丟包。後續只對明確 dirty
前置檢查加入最多 5 秒等待；連線錯誤與持續 dirty 仍失敗，沒有修改 NF 或
故障注入的嚴格預設。原失敗結果保留，沒有用第二輪覆寫。

## 4／8／16 UE 功能與並行流量

[四 UE 階段](lab/results/k8s-population-four-first-20261208.json)通過：UE3／UE4
加入時原兩條 Session 保留，四條 Session 的 IP、TEID、SEID、PDR/FAR/QER 與
charging ID 均無重複，SDM 計數各一。每個 UE 各 300/300，最大回覆間隔分別
117.304／120.172／139.335／120.040 ms。SMF 序列化 payload 為 92815 bytes。

UE2 釋放／重建及其他 Session 保留通過；正常解除 UE4／UE3、移除額外 Pods／NAD，
還原原 Helm values，雙 UE 各 5/5。既有 NF 與原 UE 容器 identity／restart 不變。
seed subscriber 記錄、已完成 Jobs 與私人 payload 留作測試資料，沒有聲稱全數刪除。
排程採樣最大 43.483 ms。這是每 UE 約 10 packets/s 的四 UE 功能驗收，
沒有注入 NF 故障，也未尋找最大可服務 UE 數、吞吐飽和點或水平分片效益。

後續 [8 UE](lab/results/k8s-population-eight-first-20261208.json) 與
[16 UE](lab/results/k8s-population-sixteen-first-20261208.json)同定義階段也通過，
每次都先從雙 UE 開始，再完成正常解除與清理回雙 UE。

| UE 數 | 總接收／傳送 | 各 UE 最大回覆間隔範圍（ms） | SMF 序列化 payload（bytes） |
|---|---|---|---:|
| 4 | 1200/1200 | 117.304–139.335 | 92815 |
| 8 | 2400/2400 | 112.186–117.658 | 182434 |
| 16 | 4800/4800 | 112.779–143.585 | 361691 |

[28 筆 UE 數據](lab/results/ue-population-comparison-20261208.csv)與
[來源 SHA256](lab/results/ue-population-comparison-sources-20261208.json)可核對各階段。
8／16 UE 的資源唯一、SDM 計數、UE2 操作及其他 Session 保留皆通過；
排程採樣最大分別 47.669／57.711 ms。較大 UE 數不代表已量得飽和容量，
checkpoint 大小也不等於儲存寫入頻寬或程序記憶體用量。

16 UE 後第一次獨立收尾因舊 SMF 啟動 marker 已無法由 logs 取得而失敗。
改為核對 PID 1 的實際 flock 與主備相同 inode 後，
[獨立收尾](lab/results/k8s-population-sixteen-postflight-lock-20261208.json)通過：
兩個控制面 NF 各只有一個 owner，雙 Session／refs／relay pair／DB 與流量正常，
原 values 已還原且額外 UE Pods 消失。沒有因此重啟 NF；lock ownership 與
checkpoint／服務 readiness 仍分開驗證。95 項工具測試通過。

## AMF 同配置的無故障／接手對照

[三組配對試驗](lab/results/amf-comparison-rcu-fixed-20261207.json)每次重建新 Session，
交替執行次序，每次 300 個 ping。這是在 HA 配置內比較有／無故障，並非 HA 對 upstream。

| 條件 | 輪數 | 總接收 | 最大回覆間隔範圍 | 後續釋放 |
|---|---:|---:|---:|---|
| control：不注入故障 | 3 | 900/900 | 116.908–174.038 ms | 全部通過 |
| failover：AMF SIGKILL | 3 | 900/900 | 118.794–136.647 ms | 全部通過 |

control 的間隔可以大於 failover，顯示排程雜訊會影響此指標；不能宣稱故障讓系統更快。
三輪不足以估計長期可用性、p99 或最壞情況。

## 新建 Kubernetes 環境整輪驗收

[完整十階段](lab/results/k8s-relay-default-integrated-first-20261208.json)依序通過 UPF、
AMF、SMF、Session 釋放、DB、多 UE、UPF 擴縮、relay 正反與 AMF backend 恢復。
這是一輪依序故障，不能當作十個獨立部署，也不代表任意同時故障。

| 階段 | 每 UE 探測 | 最大回覆間隔 | 其他結果 |
|---|---|---|---|
| UPF owner 故障 | 298/300 | 307.604 ms | 原 Session 恢復；丟包 0.667% |
| AMF／SMF owner 故障 | 各 300/300 | 115.434／122.402 ms | 原 refs、NAS COUNT、後續操作通過 |
| relay 正向 | 各 300/300 | 124.497／118.196 ms | 原 SCTP pair、Session 保留 |
| relay 反向 | 各 300/300 | 121.585／117.444 ms | 原 standby 接手並重建備援 |
| AMF backend 故障 | 各 300/300 | 116.696／117.864 ms | frontend 保留，新 backend pair 已交給 standby |

DB majority 寫入恢復為 **22765.534 ms**，不是無中斷資料庫。
UPF 擴縮驗證新 Session 分配與舊 UPF 排空；包含刻意 Session 重建，不能計入
「PDU Session 重建零次」的故障接手指標。全輪最大排程採樣間隔 51.408 ms。

## 最新 SMF 回覆驗證修正

前一整輪完成後，修復了損壞 PFCP 回覆被忽略的問題。
[正常 SMF Pod 更新](lab/results/k8s-smf-pfcp-validation-update-first-20261208.json)
雙 UE 各 600/600；checkpoint ready 觀測 3343.714 ms，資料回覆最大間隔
131.140／119.111 ms。UPF 未重啟，所以這兩個時間不應混用。

| UPF2 故障方向 | 每 UE 接收 | 每 UE 最大回覆間隔 | 每 UE 丟包率 |
|---|---|---|---|
| [active → backup](lab/results/k8s-pfcp-validation-upf-first-20261208.json) | 各 299/300 | 204.367／204.400 ms | 各 0.333% |
| [backup → active](lab/results/k8s-pfcp-validation-upf-reverse-first-20261208.json) | 各 299/300 | 206.167／205.244 ms | 各 0.333% |

兩輪均保留原 Session／IP／NAS refs，沒有額外註冊、認證或 Session 建立，
故障後刻意執行的釋放／建立成功。這兩輪符合本次採樣下的 UPF 一秒門檻，
不是任意負載下的一秒保證。新版沒有被回填成前面十階段的受測版本。

## 失敗紀錄與外推界線

- [初期 AMF 配對](lab/results/amf-comparison-20261207.json)、[重開機後](lab/results/amf-comparison-after-reboot-20261207.json)、[加入診斷](lab/results/amf-comparison-instrumented-20261207.json)均有失敗，完整保留；不能只引用最後成功輪次當作歷次皆成功。
- [冷啟動重複故障](lab/results/k8s-paired-upf-backoff-repeat-20261208.json)未達一秒；warm standby 的新結果沒有抹除它。
- [首輪 relay 接手](lab/results/k8s-relay-takeover-first-20261208.json)保留 socket，但後續 Session 操作失敗，整輪仍判失敗；CHF 修正後的成功另外保存。
- 已有 VM 停頓的診斷結果不等於已證明 Guest Additions 版本是根因；此報告不據此歸因。
- 尚缺統一 upstream A/B、容量／負載曲線及長期 soak。單 VM 亦不能證明跨宿主故障域、跨節點 fencing 或 VM 斷電後連線持續。


## 2026-12-08：16 UE AMF／SMF 故障輪次失敗紀錄

`k8s-population-sixteen-fault-first-20261208.json` 整輪未通過，保留原始失敗結果。
穩態 4,800/4,800；AMF SIGKILL 後 4,800/4,800，最大逐 UE 回覆間隔
109.710–131.904 ms，Session/NAS 與後續 UE2 操作通過。
後續 SMF owner SIGKILL 後 checkpoint 保持 dirty，兩個 slot 拒絕載入；
原工具在 postflight 例外時遺失該階段流量結果，不能補算 SMF 丟包數。
診斷保留完整 checkpoint 於私有 runtime，公開摘要僅記錄 checksum 正確與 16 Sessions。
原 owner 日誌已輪替，具體未完成交易未知。此輪 scheduling 最大取樣間隔 63.235 ms，
沒有證據可將此失敗歸因於先前 VM 長停頓。

`takeover.phase` 改用獨立暫存檔接收並行 ping，避免管線滿載阻塞；
故障前重讀 checkpoint，故障後讀取失敗仍回傳已注入故障與流量資料。
重讀不能消除背景交易競爭，dirty 拒絕策略保留。98 項 Kubernetes 工具測試通過，
含大輸出、提前退出禁止故障、故障後 dirty 保存量測的案例。
後續復原必須封存失敗狀態並明確建立新 Sessions，不得刪 dirty 冒充成功。


16 UE 故障後的[受控復原](lab/results/k8s-population-sixteen-fault-recovery-20261208.json)
與[獨立收尾](lab/results/k8s-population-sixteen-fault-recovery-postflight-20261208.json)通過：
16 UE 正常解除註冊、AMF 清空，停止 SMF／UPF2／測試 UE 後將失敗 SMF state
完整移至節點 `/opt/cndifp/archive/population-sixteen-fault-first/smf-dirty`，未刪 dirty。
目前回到原 Helm values、兩個新 Sessions、乾淨 checkpoint、SDM [1,1]；
兩 UE ping 與後續 UE2 Session 操作通過，UE3–UE16 Pods 已移除。
此為中斷後新建 Session 的實驗環境復原，不是原 Session 接手成功。
下一步優先量測背景交易 dirty 視窗並保存故障時程序日誌，釐清可恢復交易類別；
不得透過關閉計費或只挑 clean 時點來宣稱解決任意故障。


## 2026-12-08：SMF 背景交易觀測

[原始量測與來源雜湊摘要](lab/results/smf-dirty-observation-comparison-20261208.json)
包含一組先流量、後無人工流量的雙 UE 對照，均未注入故障：

| 條件 | 觀測秒數 | dirty 取樣／全部 | Usage builder 呼叫 | 計費更新成功 |
|---|---:|---:|---:|---:|
| 雙 UE 各 300 個 ICMP | 31.213 | 65/600 | 1168 | 38 |
| 不產生 ICMP，保留註冊 | 31.406 | 1/600 | 6 | 0 |

兩 UE 流量皆 300/300，最大回覆間隔 122.090／113.309 ms；兩視窗容器未重啟，
結束 checkpoint 皆乾淨。這是一次順序對照，約 50 ms 取樣會漏掉短交易且可能受週期混疊影響；
比例不是精確 dirty 時間比例或故障率。原 16 UE 故障的具體交易仍無法回溯。

原始碼確認 `smf/internal/sbi/processor/session_report.go` 在 SessionMutex 內處理
Usage Report 與 `ReportUsageAndUpdateQuota`，而 `context/ha_store.go` 將此鎖納入
全域 dirty 邊界。不能假設無 UE 註冊／釋放就沒有控制面交易。
目前 PFCP 回覆快取未隨 checkpoint 恢復；SMF 計費請求的 sequence 與內容若未在送出前
持久保存，就不能在重啟後任意產生新 sequence 來補送，否則可能重複計費。

後續交易恢復驗收必須涵蓋：送出前、CHF 已處理但回覆遺失、checkpoint 提交前、
提交後 PFCP 回覆遺失四個斷點；同一請求重送不能重複累計，原 Session/IP 不變，
後續釋放仍成功。CHF 自身重啟亦需另外驗證持久化，不能借用其記憶體快取宣稱跨 NF 完整恢復。
未完成這些條件前，保留 dirty 拒絕接手，不關閉計費以取得通過結果。


## 2026-12-08：計費回覆遺失的同請求重試前置修正

[來源與驗證紀錄](lab/results/smf-charging-transport-retry-20261208.json)：
SMF consumer 對 CHF 建立／更新／終止請求的網路錯誤，最多重送一次，
使用同一請求物件，保留 invocation sequence、時間戳與完整用量。
HTTP 應用錯誤、序列化錯誤與已取消的 context 不重試。
修正前的有效 HTTP 測試在讀完請求後斷線時失敗；修正後三種操作的 wire body
完全相同，序號只遞增一次。consumer／processor 全包 race 測試通過，
帶實際用量的定向 race 測試重複三次通過。

這是程序存活時的有界重試，**尚未部署到 VM，並非 dirty checkpoint 恢復修復**。
未持久保存送出前 intent、兩次傳輸皆失敗後的用量保留、CHF 重啟後去重與實際扣帳
驗證仍待完成；測試中的 HTTP fixture 不能證明 CHF 沒有重複扣帳。


## 2026-12-08：保留未完成計費請求與後續用量

[來源及驗證](lab/results/smf-charging-pending-20261208.json)：SMF 現在保存未完成
CHF invocation 的 URI、resource ref、種類與完整 body。回覆不成功不清除 pending；
新用量不能覆蓋舊請求。處理 Usage Report 時先重送 pending，再送新用量；
在建立請求前就失敗則還原原始 reports。成功後解除 pending。
終止請求保留原 invocation 重試，完成後仍維持 one-shot。
`RetryPendingChargingRequest` 在取得鎖後再判斷 pending，已完成時不建立新請求。

HTTP/2 fixture 驗證 42 bytes 舊用量失敗、99 bytes 新用量排隊，恢復後各以原／新序號
分別送出；檢查 body 未變、queued reports 未消失、終止重試不產生第二個 invocation。
新增欄位可隨 Session checkpoint 往返；錯誤序號、nil body、非法 URI、ref 不符拒絕保存。
context／consumer／processor 三個套件 race 測試通過。

**仍僅原始碼，未部署。** Pending 只有在活動結束後才可能進入既有 checkpoint，
送出前 write-ahead intent 尚未實作，不能藉此恢復 dirty checkpoint。
SMContext 移除後仍未完成的 termination 需要獨立持久 outbox；ULCL 手動 trigger
在舊請求未完成時的排隊／錯誤回傳也尚未補齊。尚未完成真實 CHF 扣帳或 CHF 重啟去重驗證。


## 2026-12-08：CHF 送出前 intent 與成功結果持久化

[來源及驗證](lab/results/smf-charging-journal-20261208.json)：HA 模式新增
`/ha-smf/charging/<session-ref-and-sequence-sha256>.json`，保存完整 invocation
與成功結果，含 checksum、0600 檔案與 0700 目錄。採既有暫存檔 fsync、rename、
目錄 fsync 流程；意圖保存完成前不呼叫 CHF，成功結果保存完成前不清除 pending。
同一 Session/sequence 不得改寫成不同請求；新 sequence 不覆蓋舊證據。
已保存成功結果時可直接套用而不重送外部請求。檔案獨立於 SMContext pool 的生命週期。

有效 HA fixture 的子程序 HTTP 測試確認：接收端看到請求時磁碟已保存同內容；
intent 儲存失敗時 HTTP 呼叫為零；收到成功回覆後若結果儲存失敗則 pending 保留；
accepted 結果再套用不產生額外 HTTP。store 重建、checksum 損壞、內容衝突、
目錄 symlink／權限檢查通過。context／consumer／processor 三套件 race 測試通過。

**尚未部署，尚未完成崩潰恢復。** 啟動時仍拒絕 dirty；需要將 journal 與
Session/PFCP checkpoint 對帳、重建未完成操作，才可放行。尚無經驗證的清理進度標記，
journal 目前會持續保留，必須補上保留／清理策略再做長時間驗收。
未進入 invocation 的原始 reports、ULCL trigger、CHF 重啟去重及真實扣帳仍有待驗證。


## 2026-12-08：乾淨 checkpoint 的計費 journal 對帳與啟動重播

[來源與驗證](lab/results/smf-charging-startup-replay-20261208.json)：初始化在發布還原
Session 前，核對每個 journal 的檔名、內容、序號與 checkpoint。缺少 pending intent、
journal 比 checkpoint 更新、請求內容不符、未完成請求找不到 Session 時皆拒絕；
已完成的歷史紀錄保留，rename 前留下的未發布暫存檔不當作已送出請求。
舊版無 pending 且無 journal 的 checkpoint 仍可讀取。

PFCP association 恢復後，先依序完成 checkpoint 中的 pending 與新排隊用量；
失敗即停止啟動，不啟用 Session Report handler。完成後必須成功提交乾淨 checkpoint，
才讓 PFCP 初始化返回、由 service 啟動 SBI。程式啟動順序已檢查。
測試涵蓋失敗保留、恢復後舊／新序號分離、取消、重複 Session 去重，以及
active／blocked graph／dirty 不得通過最後的就緒檢查。
context／consumer／processor race 測試通過；utils／service 編譯通過但沒有測試檔。

**尚未部署；這不是 dirty 故障接手成功。** 缺少 PFCP 輸入交易紀錄，無法判斷任意
未完成 Session 操作的外部副作用，因此保留原本 dirty 拒絕策略。未完成 orphan 請求仍會
阻止啟動，尚需獨立 outbox 恢復。journal 清理進度、ULCL trigger 排隊、真實 CHF 去重
與扣帳驗證仍待完成。


## 2026-12-08：保存 PFCP 用量報告序號

[來源與驗證](lab/results/smf-usage-report-identity-20261208.json)：檢查接收流程發現
UPF 有產生 URSEQN，但 SMF 的 UsageReport 轉換未保存。新增可空的 URSEQN 欄位，
讓序號 0 與舊版未提供序號有所區別，並隨 UrrReports 進入 checkpoint。
同一 report 出現重複 URSEQN IE 或無法解碼時拒絕；atomic batch 不部分套用。

修正前序號保存測試失敗；修正後 0、7、uint32 最大值、未帶序號、checkpoint 往返、
格式錯誤、重複 IE 與 8→7 亂序保留均通過，context／processor／PFCP race 測試通過。
此步只保存重播識別所需資料，尚未實作去重；不能僅用序號大小丟棄可能亂序抵達的用量。
重播仍須綁定 Session、UPF、URR 與恢復世代，並處理 PFCP 回覆遺失及舊回覆快取。
尚未新增完整 PFCP 交易 journal，dirty 接手限制與未部署狀態不變。


## 2026-12-08：真實 CHF handler／Mongo 去重及 checkpoint 相容性

[CHF 計費證據](lab/results/chf-exact-invocation-accounting-20261208.json)：獨立
MongoDB 6.0.3、真正 CHF update/release handler 與 account ledger 中，處理完第一次
請求後刻意丟棄 HTTP 回覆；原封不動重送（包含未變的 retransmission flag）後，
餘額仍是 100→60，兩次 HTTP 對應一次 debit、一次 CDR writer 與 40 單位用量。
與既有 account 回覆遺失案例一起 race 重複三輪通過；整包 50 個頂層測試通過、無 skip。
測試資料庫與專用容器已清理。[原 HA 雙 UE 收尾](lab/results/k8s-chf-accounting-postflight-20261208.json)
乾淨 checkpoint、SDM [1,1]、各 NF 唯一 owner 與兩 UE ping 皆通過。
這是同一 CHF 程序內的去重，CDR writer 被測試接收器取代；沒有證明 CHF 重啟、FTP
持久化或完整 SMF binary 到正式 CHF router 的端到端流程。

部署前檢查發現嚴格 Session 欄位還原會拒絕舊 checkpoint 缺少新 PendingCharging 欄位，
先前文件所述「舊版仍可讀」在該時點尚缺這個遷移，現已補齊。
[格式遷移證據](lab/results/smf-checkpoint-v3-charging-migration-20261208.json)：
候選版寫入 v3，讀取 v1/v2 時只將缺少的 PendingCharging 補為 null，仍拒絕缺少
ChargingSequence 等既有必要欄位；v3 必須明確帶 PendingCharging。動態拓樸沿用 v2
驗證。三套件 race 測試通過。**尚未部署，舊 binary 不可直接讀取新 v3 state**；
回退必須使用相容封存狀態並明確處理 Session 復原，不可盲目換回 binary。


## 2026-12-08：計費 journal 候選版部署與正常重建

[建置來源](lab/results/smf-charging-journal-build-20261208.json)保存 101 個來源／模組檔
雜湊；候選 binary SHA-256 為 `56b4c5577703cda1e8a67b39f676ebab9b35c0c57cede3b8f5536f5c0c8bf556`。
已掛載 `/opt/cndifp/releases/charging-journal-first/smf`，現場設定為
`k8s/runtime/charging-journal-first/values.json`，兩個 slot 均核對相同 binary。
原 binary 與更新前私有 checkpoint／values 保留，未清除 dirty 或更改 checksum。

[正常 v2→v3 更新](lab/results/k8s-smf-charging-journal-update-first-20261208.json)通過：
兩 UE 各 600/600，最大回覆間隔 121.705／120.285 ms，checkpoint 觀測恢復 3398.292 ms。
[再次正常 Pod 重建](lab/results/k8s-smf-charging-journal-restart-first-20261208.json)亦通過：
兩 UE 各 600/600，最大間隔 118.465／116.836 ms，checkpoint 觀測恢復 3349.941 ms。
checkpoint 恢復時間包含 Pod/Kubernetes 等待，不是資料面中斷時間。
兩輪均保留原 Session、UE IP、AMF/NAS 狀態，無額外註冊／認證／Session 建立；
各輪後的刻意 UE2 釋放與替代 Session 建立另行驗證通過。
排程取樣最大間隔分別 37.361／34.812 ms。

[獨立收尾](lab/results/k8s-smf-charging-journal-postflight-20261208.json)：乾淨 v3、
兩 Sessions、SDM [1,1]、無 pending、各 NF 唯一 owner、兩 UE ping 通過。
journal 取樣 158 筆均 accepted、checksum 正確、共 266525 bytes；此盤點不是與 checkpoint
同時的原子快照。Pod 更新探針改用獨立暫存檔與共用截止時間，避免 stdout 管線阻塞；
提前退出禁止刪 Pod，99 項 Kubernetes 工具測試通過。

這是正常更新／重啟驗收，**不是 dirty SIGKILL 或 CHF 重啟恢復**。
`bin/smf` 尚未提升為此候選版；既有 v3 state 不可套回舊 values／binary。
journal 保留策略、PFCP 未完成交易與 orphan outbox 恢復仍未完成。


## 2026-12-08：已完成計費 journal 的 checkpoint 後清理

[來源測試證據](lab/results/smf-charging-journal-cleanup-20261208.json)：先驗證完整 journal，
完成 checkpoint 寫入、dirty 移除及目錄同步後，才刪除已完成且不再 pending 的紀錄。
未完成、尚待套用結果、超前 checkpoint 或毀損紀錄不會被清除；寫入失敗保留證據。
accepted 的已移除 Session 紀錄亦須等 checkpoint 持久化後才回收。
新增測試涵蓋失敗寫入、毀損阻止全部清理、pending 保留與 100 次連續交易不累積已完成紀錄。
context／consumer／processor race 測試通過；consumer fixture 明確保留外層 HA activity，
驗證提交前可從 accepted outcome 重播、提交後才清理。

本次為來源修改，**尚未部署此清理版本**；現場仍為 charging-journal-first 的 56b4c557…。
未完成紀錄與未發布 .ha-* 暫存檔仍保留，未設上限；此工作未增加 dirty SIGKILL 恢復能力。


## 2026-12-08：Session Report 回覆寫入失敗的重送保護

[回歸證據](lab/results/smf-pfcp-report-response-retry-20261208.json)：原程式在本機 UDP
回覆失敗後刪除 Rx transaction，已執行的 usage／paging procedure 可能在 UPF 重送時重跑。
修復後，Session Report Response 即使第一次寫入失敗仍保留有期限的回覆快取；
兩次後續重送只回覆原 SEID／序號／Cause，不再次執行 handler。
Association 的成功回覆後提交語義維持既有行為，其回歸測試亦通過。
修復前新測試確實失敗，修復後 PFCP／context／consumer／processor race 全部通過。

此證據是注入本機寫入失敗的程序呼叫次數驗證，不是實際 CHF 帳戶扣款測試。
快取仍在記憶體且會到期，跨程序重啟與超過快取期限的去重仍未完成。


## 2026-12-08：journal 清理與 PFCP 回覆重送候選版部署

[建置證據](lab/results/smf-charging-cleanup-build-20261208.json)對應 binary
`9ca8dcd62c415f0df50dec3d8eadc361da5322662d3938b1f3e479641f3ac5bd`，
兩 SMF slot 已掛載 `/opt/cndifp/releases/charging-cleanup-first/smf`，現場 values 為
`k8s/runtime/charging-cleanup-first/values.json`。預設 `bin/smf` 未提升。

[正常更新驗收](lab/results/k8s-smf-charging-cleanup-update-first-20261208.json)通過：
雙 UE 各 600/600、最大回覆間隔 120.979／119.893 ms，零連續缺包，原 Session／NAS 保留，
沒有額外註冊／認證／Session 建立；更新後刻意 UE2 釋放與替代 Session 建立通過。
checkpoint 觀測恢復 3658.227 ms（含 Kubernetes 等待，不是資料面中斷時間）。
更新前 159 筆 journal，更新後及其後 10 次取樣均為 0；排程取樣最大 41.375 ms。

[獨立收尾](lab/results/k8s-smf-charging-cleanup-postflight-20261208.json)通過：乾淨 v3、
兩 Sessions、SDM [1,1]、無 pending、各 NF 唯一 owner、兩 UE 各 5/5、values 與兩份 binary 核對正確。
這是正常更新與清理驗收，未注入現場 UDP 寫入失敗，也不是 dirty SIGKILL 接手驗收。
單元測試的同程序 response cache 修復不能延伸為跨程序持久化重播。


## 2026-12-08：已完成 Session Report 回覆的 checkpoint 重播

[來源驗證](lab/results/smf-completed-report-checkpoint-20261208.json)：Session 增加有期限的
PFCPReportReplies，接受結果在 SMLock 釋放與 checkpoint 提交前加入；重送依 Session、
local SEID、UPF UUID／Recovery Time Stamp、PFCP 序號與請求 SHA-256 判斷。
相同識別但內容不同拒絕，未知 UPF recovery epoch 拒絕，UPF epoch 改變不沿用舊回覆。
最多每 Session 4096 筆，額滿拒絕新交易而不丟棄有效回覆；到期清理。
保留期沿用本機 PFCP response cache：timeout × (retries + 1)，預設 12 秒，由 handler
完成起算。必須核對對端重送設定，不能宣稱永久去重或跨 PFCP transaction 的 URSEQN 去重。

checkpoint 寫入版本升至 v4，可讀 v1–v3 並只補新欄位 null；v4 缺少欄位拒絕。
Session 序列化／還原、epoch、內容衝突、容量、到期與遷移測試通過。
真實 processor／generated CHF consumer 配合 HTTP fixture：第一次請求 1 次 invocation，
回覆紀錄序列化重載後同請求仍 1 次，衝突請求仍 1 次，新 report 才增加至 2 次。
context／PFCP／processor／consumer race 測試全部通過。

**尚未部署或做實際程序終止驗收**；現場仍使用 charging-cleanup-first 的 v3。
舊 binary 無法讀取 v4，不可在未安排狀態相容性時直接回退。
dirty、Session 移除後、超過保留期限與時鐘跳動下的恢復仍不能由本次測試證明。


## 2026-12-08：修正 inbound report 保留期與 outbound retry 的耦合

[設定核對與測試](lab/results/smf-report-replay-retention-20261208.json)發現現場 SMF retry
為 100 ms、UPF2 retry 為 1 秒且 maxRetrans=3。前一版依 SMF timer 算出的 400 ms
早於 UPF 第一次重送，不能用於現場回覆遺失恢復。
來源已改為 `max(SMF retry interval × (retries + 1), 12 秒)`，不新增設定欄位、
不改 checkpoint configuration digest。現場 12 秒涵蓋 UPF2 的 4 秒 transaction 視窗。
新增 nil／100 ms／1 秒／10 秒設定測試，factory／context／PFCP／processor／consumer
race 均通過。對端若使用更長重送期限仍須調整保留政策，不能由本次設定推論所有 UPF。


## 2026-12-08：v4 完成 report 回覆候選版部署

[建置來源](lab/results/smf-report-replay-build-20261208.json)對應 SHA-256
`94a94953a03b1b0681f27ddd4f7c348bca8fbac0552de7036e6e61bbc947a58b`。
兩 SMF slot 現場掛載 `/opt/cndifp/releases/report-replay-first/smf`，values 為
`k8s/runtime/report-replay-first/values.json`。預設 `bin/smf` 未提升。

[正常 v3→v4 更新](lab/results/k8s-smf-report-replay-update-first-20261208.json)通過：
雙 UE 各 600/600，最大回覆間隔 119.285／118.127 ms，原 Session／NAS 保留、
無額外 UE 註冊／認證／Session 建立，後續刻意 UE2 釋放／替代 Session 建立通過。
checkpoint 觀測恢復 3319.267 ms，包含 Kubernetes 等待，不是資料面中斷時間。
回覆紀錄取樣 236 筆、charging journal 10 次取樣均 0；排程最大取樣間隔 38.888 ms。

[獨立收尾](lab/results/k8s-smf-report-replay-postflight-20261208.json)：乾淨 v4、兩 Sessions、
SDM [1,1]、無 pending、各 NF 唯一 owner、兩 UE 各 5/5，values 與 binary 核對正確。
此時回覆紀錄 4 筆、charging journal 0；不同時點取樣，不是同一原子快照。
尚未完成 v4 現場重啟後回覆重送或 dirty SIGKILL 恢復驗收，不把正常格式遷移當作故障通過。
舊 v3 binary 不可直接讀取現場 v4 state。


## 2026-12-08：v4 再讀回與接手後相同 report 重送

[正常 Pod 再重建](lab/results/k8s-smf-report-replay-restart-first-20261208.json)通過：
讀取既有 v4 與 4 筆回覆紀錄，雙 UE 各 600/600、最大間隔 128.618／123.993 ms，
原 Session／NAS 保留，後續 UE2 釋放／替代 Session 通過；checkpoint 觀測恢復 3366.378 ms，
排程取樣最大 48.823 ms。

新增 `k8s/report_replay.py` 與 `k8s/probes/report-replay/main.go`，探針固定在本機實驗網段，
對既有測試 URR 送零使用量 report；先確認回覆紀錄及 CHF invocation 已提交，再正常
SIGTERM 現任 SMF，待另一 slot 取得 ownership、恢復 association 後重送完全相同封包。
工具驗證 checkpoint 原始 payload checksum、v4、保留時間、兩次請求／回覆雜湊與計費序號。

[第一輪](lab/results/k8s-report-replay-takeover-first-20261208.json)在 Python 解析 Go 奈秒
時間時失敗，已送第一筆零使用量 report，但尚未執行 owner 終止；失敗紀錄保留。
修復時間解析並加入測試後，[第二輪](lab/results/k8s-report-replay-takeover-second-20261208.json)
通過：第一次 invocation +1，SMF owner 正常切換後相同封包重送 +0，請求／回覆雜湊一致。
自第一次探針開始至重送完成 852.556 ms，重送前保留期尚餘 11248.327 ms；無 pending，
原 Session 與 AMF refs 保留，後續刻意 UE2 操作通過。排程取樣最大 26.052 ms。
[探針與工具證據](lab/results/report-replay-probe-validation-20261208.json)：Go 零用量／身份
邊界測試與 102 項 Kubernetes helper 測試通過。

第一次回覆實際有被探針收到；此實驗證明**正常接手後相同 PFCP transaction 不新增
CHF invocation**，不是網路實際丟失回覆、非零金額帳戶查核或任意 dirty SIGKILL 恢復。


獨立收尾 `k8s-report-replay-takeover-postflight-20261208.json` 通過：SMF backup 為唯一 owner，
乾淨 v4、兩 Sessions、SDM [1,1]、無 pending，兩 UE 各 5/5、values／binary 正確。


## 2026-12-08：實際 PFCP 回覆丟失後正常接手重送

[現場驗收](lab/results/k8s-report-response-loss-first-20261208.json)通過。
`k8s/report_replay.py --drop-first-response` 僅在 UPF2 netns 對 SMF 來源 UDP/8805、
探針目的 UDP/57041 加入唯一標記的 DROP；不封鎖 UPF 本身的 UDP/8805。
節點端設 5 秒 watchdog 與退出 cleanup；驗收要求探針 timeout、丟包 counter 恰為 1、
規則已移除後才允許 SIGTERM owner。watchdog 在 Python 客戶端斷線情境的觸發尚未另測。

零使用量報告的第一個回覆確實未收到，checkpoint 證明其已接受並完成 invocation +1。
正常 SIGTERM 切換 owner 後，在保留期尚餘 8721.985 ms 時重送相同請求，
回覆的 SEID 與 checkpoint 相符、Cause accepted，計費 invocation 增量為 0。
從第一次探針開始至重送完成 3376.387 ms，含 2 秒接收逾時；這不是資料面中斷量測。
第一個回覆已丟失，故沒有宣稱兩個回覆的 byte hash 相同，結果欄位維持 null。
無 pending、原 Session 與 AMF refs 保留，後續刻意 UE2 釋放／替代 Session 通過；
排程取樣最大 33.431 ms。

[工具驗證](lab/results/report-response-loss-probe-validation-20261208.json)：
Go 探針測試與 103 項 Kubernetes helper 測試通過。
此為已提交交易的回覆遺失後恢復，**不是 dirty SIGKILL、CHF 重啟或非零帳戶扣款驗收**。


獨立收尾 `k8s-report-response-loss-postflight-20261208.json` 通過：各 NF active 為唯一 owner，
乾淨 v4、兩 Sessions、SDM [1,1]、無 pending、兩 UE 各 5/5，values／binary 正確，殘留探針 DROP 規則 0。


## 2026-12-08：checkpoint 已提交、dirty 尚未清除的中斷恢復

[來源與子程序證據](lab/results/smf-commit-boundary-recovery-20261208.json)：每次從無活動
進入新交易時，先持久化唯一 UUID dirty token；只有所有活動完成後才可把相同 token
寫入完整 checkpoint envelope。`writeCheckpoint` 額外拒絕 active != 0。
啟動時 dirty 若對應有效 checksum 與同一 CommitToken，仍需完成 checkpoint 結構／設定
及 charging journal 驗證，才同步目錄、移除 marker 並同步；其他 dirty 仍拒絕。
這處理 checkpoint durable commit 與 dirty unlink 間的中斷窗口，沒有忽略任意 dirty。

隔離測試使用真實 ownership 與初始化，writer 在 `writeCheckpoint` 持久化階段之後被
父程序 SIGKILL，reader 為另一個新程序。已提交者恢復；未提交、新交易、非法 checkpoint
版本、非法 journal、損壞 checksum 均拒絕且保留 dirty。另驗證 active 交易不能提交。
context／consumer／processor／PFCP race 全部通過。

格式仍為 v4 payload，envelope 新增可省略的 CommitToken；舊 clean checkpoint 可讀，
舊 dirty marker 繼續拒絕。**本次尚未部署**，現場仍為 report-replay-first 的 94a94953…。
子程序 fixture 為零 Session，不能當作現場非空 Session 或正在執行的 PFCP／NAS 交易恢復，
也不是宿主斷電／檔案系統故障驗收。未提交的 dirty、PFCP input replay 與 orphan outbox 仍待完成。


## 2026-12-08：提交識別碼候選版更新失敗與受控復原

[候選建置](lab/results/smf-commit-boundary-build-20261208.json)保存 102 個來源／模組檔
雜湊，binary SHA-256 `53bedd732df553e0571ec4969e5fcec10ebf8100004780e01e947d51306fe4c3`。
[正常更新驗收](lab/results/k8s-smf-commit-boundary-update-first-20261208.json) **未通過**：
雙 UE 各 600/600（最大間隔 129.779／129.155 ms），但新 SMF Pod 無法恢復 readiness。
不能由 UPF 繼續轉送推論 SMF 控制面可用。排程取樣最大 36.872 ms。

[診斷](lab/results/k8s-smf-commit-boundary-update-diagnosis-20261208.json)顯示舊程序留下
legacy `unfinished` dirty、v4 checkpoint 無 CommitToken、兩 Sessions、checkpoint 無 pending，
但有一筆 accepted charging journal。此不足以證明完整交易已提交，兩 slot 正確拒絕未知 dirty。
舊 Pod 日誌已不可由新 Pod 取得，尚未證實原交易的精確中斷位置。
來源檢查另發現 shutdown 會先 cancel PFCP association，可能讓仍在收尾的 checkpoint
因 association metadata 被清除而拒絕；需建立定向測試，不能直接當作此次確定根因。

[受控復原](lab/results/k8s-smf-commit-boundary-update-recovery-20261208.json)：
兩 UE 正常解除註冊，AMF 清空；停止 SMF／UPF2／兩 UE 後，把整個失敗 SMF state 移至
`/opt/cndifp/archive/commit-boundary-first/smf-dirty`，未刪 dirty，再建立兩個新 Sessions。
此輪的初次兩 UE ping 未通過，故結果仍為 false；不覆寫失敗結果。
之後[獨立收尾](lab/results/k8s-smf-commit-boundary-postflight-20261208.json)通過：
乾淨 v4、SDM [1,1]、無 pending、有效 CommitToken、兩 UE 各 5/5、values／binary 核對正確。
初次 ping 失敗的精確資料面原因未定，後續成功不能倒推為原本就正常。

現場改用 `/opt/cndifp/releases/commit-boundary-first/smf` 與
`k8s/runtime/commit-boundary-first/values.json`，各 NF owner 為 active；`bin/smf` 未提升。
這是有中斷的新建 Session 復原，不是原 Session 接手成功，也不是現場提交邊界 SIGKILL 驗收。


[復原後功能複查](lab/results/k8s-smf-commit-boundary-recovery-verified-20261208.json)通過：
UE2 釋放／替代 Session 建立、另一 Session 保留、兩 UE 各 5/5，CommitToken 隨交易更新。
封存 checkpoint 的完整檔案雜湊與診斷時相同，legacy dirty 原樣保留。


## 2026-12-08：本機 HA 關機與 UPF peer 失效分開處理

[回歸證據](lab/results/smf-ha-local-shutdown-checkpoint-20261208.json)：修復前，本機 parent
context 取消便觸發 association callback，把仍在運作的 UPF metadata 標成 Down；
monitor 的 local-shutdown 分支又呼叫 CancelAssociation 清除 Recovery Time Stamp。
此時仍在收尾的活動可能無法產生乾淨 checkpoint。新增測試在修復前確實失敗。

修復後，EstablishAssociation 固定捕捉當時 HA 模式，HA 的本機 parent 取消保留最後已知
peer 狀態；四個本機關機分支使用相同處理，明確 peer 故障／退役／generation 失效仍走
原 CancelAssociation。沒有把實際 Down 的 peer 改回 Established。
測試使用一個穩定 Session 與 HA activity，取消 parent 後完成活動可提交 clean checkpoint；
顯式 peer 失效仍清除 epoch 並讓 checkpoint 拒絕，非 HA 關機仍正常取消並清除 metadata。
context／processor／PFCP／consumer race 全部通過。

**尚未部署**；現場仍是 commit-boundary-first 的 53bedd73… 與兩個已復原 Sessions。
此為可重現缺陷，不是已確認上一輪 live 更新失敗的唯一根因（舊 Pod 日誌缺失）。
仍需現場負載下關機驗收，且尚未完成 socket 關閉前所有 SBI／PFCP 工作的 drain；
任意未完成 dirty 交易也仍未具備恢復能力。


已完成來源端 [PFCP graceful drain](lab/results/smf-pfcp-graceful-drain-20261208.json)：
HA 關機先停 SBI 接收，再等待已開始 PFCP handler；保留 UDP 回覆、對外交易與 peer heartbeat，
完成後才取消 PFCP context。真實 UDP、panic、逾時、並行等待與生命週期 race 測試通過；
service 套件僅編譯（無行為測試）。尚未部署；SBI 原有 2 秒及 PFCP 10 秒收尾期限
不保證任意長交易完成，真正未提交的 dirty 仍拒絕恢復。


PFCP graceful drain 候選版更新已通過
([證據](lab/results/k8s-smf-graceful-drain-update-first-20261208.json))：
雙 UE 各 600/600，最大回覆間隔 121.412／125.233 ms，觀測 checkpoint 恢復 3806.852 ms；
原 Session／AMF 綁定／NAS 計數保留，無額外註冊，UE2 釋放替代後另一 Session 保留。
10 次 journal 計數皆為 0，scheduler 最大間隔 35.539 ms。
此次離開的是舊版 owner；新版自身關機收尾需由後續帶流量 SIGTERM 驗收判定。


[新 SMF 帶流量正常關機接手](lab/results/k8s-smf-graceful-drain-takeovers-20261208.json)
正反兩輪通過，每輪兩 UE 各 300/300，最大回覆間隔 117.040／114.980 與 121.269／115.245 ms；
正常退出、原 Session／AMF refs／NAS 計數保留，無額外註冊，UE2 釋放驗證通過。
排程最大間隔 34.654 ms。未強制每次 SIGTERM 精確落在 handler 內部；
內部 drain 的執行中交易、heartbeat 與 panic 邊界由真實 UDP 單元測試覆蓋。


[新 SMF 搭配真實 UPF 故障](lab/results/k8s-smf-graceful-drain-upf-first-20261208.json)
通過：UPF2 active SIGKILL，原 backup 接手；兩 UE 各 299/300，最大回覆間隔
204.961／201.737 ms，SMF 無重啟、原 Session 與 NAS／AMF refs 保留，兩 Session 規則重建，
無額外 UE 註冊，後續釋放操作通過。不是 UPF 使用量遺失補償的證明。
[獨立收尾](lab/results/k8s-smf-graceful-drain-postflight-20261208.json)通過：
SMF／AMF／relay active、UPF2 backup，乾淨 v4／有效 CommitToken、SDM [1,1]、
pending 0、charging journal 0，兩 UE 各 5/5，掛載 binary 與 Helm values 核對一致。
單 VM 全機故障、跨主機 fencing、任意未提交 dirty 交易、CHF 重啟持久性與
標準 AMF／SMF Set 等其餘缺口仍保留在規劃中，未因這輪通過而視為完成。


來源端新增 [計費終止 outbox](lab/results/smf-charging-release-outbox-20261208.json)，尚未部署。
checkpoint v5 保存已刪除 Session 的精確 termination 請求；單一 worker 重試並在成功提交後
清理 journal。兩個獨立測試程序與真實 HTTP fixture 驗證 503 → 重啟後 503 → 204，
三次 body（包含 invocation／timestamp）完全相同，無 Session 復活，完成後不再重送。
五個套件 race 通過，service 僅編譯；104 項 Kubernetes helper 測試通過。
create／update 未完成、仍有新用量、或 termination 尚未建立時，保留 inactive context，
可能持續 dirty；這些順序恢復與現場 CHF 故障驗收仍待完成。CHF 自身重啟持久性未解決，
outbox 在 CHF 長期不可用時沒有清除上限。v5 不可直接降回目前 v4 binary。
現場仍為 graceful-drain-first 的 f6442609…／v4，未改動部署與 Session。


來源端已擴充 [計費順序收尾](lab/results/smf-ordered-charging-release-20261208.json)，尚未部署。
v5 待送工作包含原 pending create／update 與下一筆 final termination；先完成原請求，
再持久化下一筆 intent 並推進 checkpoint，create 回覆的 DataRef 會帶到 termination。
三個獨立程序、真實 HTTP fixture 的 create／update 兩情境皆通過：原請求序號 0、
final 序號 1；update 原用量 42 與後續 final 用量 99 分開保留，各階段重送 body 相同。
寫入下一筆 intent 失敗不刪除原工作；live Session 尚未移除時 worker 不搶先執行。
五個套件 race 通過，service 僅編譯。v5 結構仍屬部署前開發，不能降回現場 v4 binary。
未提交 dirty SIGKILL、CHF 自身重啟持久性、尚未建立 pending 的 termination 失敗，
以及 termination 已送出後又到達的新用量，仍需處理；後兩者目前保留 inactive context。
現場 graceful-drain-first／f6442609…／v4 未變。


[計費順序收尾候選版 v4 → v5 更新](lab/results/k8s-smf-ordered-release-update-first-20261208.json)通過：
兩 UE 各 600/600，最大回覆間隔 115.178／122.569 ms，觀測 checkpoint 恢復 3252.945 ms；
原 Session、AMF refs、NAS 計數保留，無額外註冊，後續 UE2 釋放替代成功且另一 Session 保留。
v5 outbox 0，10 次 charging journal 計數皆 0，scheduler 最大間隔 38.706 ms。
binary ffc84859… 已掛載兩槽；這是格式遷移與正常功能驗收，真實 CHF 故障收尾尚待執行。


[v5 獨立收尾](lab/results/k8s-smf-ordered-release-postflight-20261208.json)通過：
AMF ready，2 Sessions，SDM [1,1]，pending 0、release outbox 0、journal 0，
有效 CommitToken，兩 UE 各 5/5，Helm values 與兩槽 binary 核對一致。
owner 為 AMF／SMF／relay active、UPF2 backup。下一項為真實 CHF 暫時不可用時的
Session 釋放、待送請求保存與恢復後清空驗收；不以本輪空 outbox 更新取代它。


[真實 CHF 暫時不可連線時的 termination 收尾](lab/results/k8s-chf-release-outage-first-20261208.json)通過：
只對 SMF 10.204.0.2 → CHF 10.204.0.16:8000 的 TCP 注入 15 秒 REJECT，
正常解除 UE2 註冊；35 次乾淨 checkpoint 觀察到同一 detached termination（kind 2、序號 1、
請求雜湊不變），恢復連線後 outbox 清空。規則計數 586，已移除且獨立檢查殘留 0。
UE1 300/300，最大回覆間隔 125.369 ms，原 UE1 Session 保留；刻意重建 UE2，
其餘 NF／UE1 Pod 與容器皆未重啟，兩 UE 最終各 5/5，scheduler 最大間隔 40.963 ms。
[獨立收尾](lab/results/k8s-chf-release-outage-postflight-20261208.json)確認 v5、SDM [1,1]、
pending／outbox／journal 皆 0，binary 與 values 一致。
本輪只走 terminal-only 分支；未測 CHF 重啟持久性、帳戶扣款一致性或 SMF 同時中斷。


[真實 CHF outage 的 update → termination 收尾](lab/results/k8s-chf-ordered-release-outage-first-20261208.json)通過：
先以 UE2 流量確認 pending update，再正常解除註冊；37 次乾淨 checkpoint 觀察
保留原 update（kind 1、序號 1、與釋放前請求雜湊相同）及 queued final，
連線恢復後兩階段收尾使 outbox 清空。15 秒精確 TCP REJECT 計數 626，規則已清除。
UE1 300/300，最大回覆間隔 128.375 ms、原 Session 保留；刻意重建 UE2 後兩 UE 各 5/5，
其餘 NF／UE1 容器未重啟，pending/outbox 0，scheduler 最大間隔 30.406 ms。
驗收工具 109 tests 通過；未測 CHF 程序重啟、帳戶餘額、CDR 持久性或同時 SMF 故障。


[順序收尾後的獨立 postflight](lab/results/k8s-chf-ordered-release-outage-postflight-20261208.json)
通過：AMF ready、v5／2 Sessions、SDM [1,1]，pending／outbox／journal 0，
雙 UE 各 5/5、殘留 CHF 規則 0，部署 binary／values 一致。
下一個整合缺口為待送清單非空時的實際 SMF 接手；CHF 本身持久性與任意 dirty 恢復仍未完成。


[非空 outbox 與 CHF outage 同時發生時的 SMF 接手](lab/results/k8s-chf-outbox-handoff-first-20261208.json)未通過：
UE1 300/300、原 Session 保留、最後 outbox 清空，但 active／backup 各增加 8 次重啟，
原 standby 未存活接手。
[診斷](lab/results/k8s-chf-outbox-handoff-diagnosis-20261208.json)的前一輪容器日誌均出現
未完成 CHF invocation 導致 PFCP startup failure；不把最後恢復視為接手通過。
來源已補 [CHF 啟動恢復等待](lab/results/smf-chf-startup-wait-20261208.json)：只對已知未決
計費恢復每秒重試，保留 ownership／PFCP transport，SBI 等恢復完成再啟動；可由 parent cancel 中止。
五套件 race 通過，service 僅編譯，尚未部署；等待期間新用量計費完整性尚未驗證。


[CHF 啟動等待修正版更新](lab/results/k8s-smf-chf-startup-wait-update-first-20261208.json)通過：
雙 UE 各 600/600，最大回覆間隔 128.561／122.988 ms，觀測 checkpoint 恢復 3742.338 ms；
原 Session 與後續釋放替代通過，outbox 0、binary 掛載核對一致，scheduler 最大間隔 37.013 ms。
現場 binary 為 chf-startup-wait-first／80d48534…，v5。相同 CHF outage 接手驗收另行記錄。


[第二次 CHF/outbox 接手測試](lab/results/k8s-chf-outbox-handoff-second-20261208.json)
停在 pending-update 前置檢查，未解除 UE2 註冊、未終止 SMF；規則清除，UE1 300/300。
[門檻診斷](lab/results/chf-handoff-precondition-diagnosis-20261208.json)查得 1000-byte
volume threshold，改用 1200-byte 真實 ICMP payload，仍須實際觀察 pending 才繼續。
[第三次驗收](lab/results/k8s-chf-outbox-handoff-third-20261208.json)通過：
CHF 尚不可連線且 outbox 非空時 SIGTERM owner，原 standby 存活接手；
active／backup 重啟增量 1／0、owner 正常退出，同一 SMF Pod，其他 NF／UE1 容器未重啟。
40 次 checkpoint 觀察保留相同 update（kind 1、序號 2）及 final；CHF 恢復後 outbox／pending 0。
UE1 300/300、原 Session 保留，最大回覆間隔 138.037 ms；刻意重建 UE2 後兩 UE 各 5/5，
規則計數 68 且清除，scheduler 最大間隔 44.206 ms。
110 項 helper tests 通過。SBI 在 CHF replay 未完成前仍關閉，ping 不代表控制面零中斷；
未驗證等待期間的新用量計費完整性、任意 dirty SIGKILL 或 CHF 自身重啟持久性。


[修正後接手 postflight](lab/results/k8s-chf-outbox-handoff-fixed-postflight-20261208.json)通過：
SMF backup／UPF2 backup／AMF 與 relay active；v5、2 Sessions、SDM [1,1]，
pending/outbox/journal/規則殘留皆 0、雙 UE 各 5/5，部署核對一致。
新 owner 實際記錄等待 CHF 恢復一次，startup failure 0。
待完成：等待期間新 usage report 的保留與完整計費驗證、CHF durable restart、任意 dirty 恢復及其餘規劃。


來源端新增 [CHF 恢復期間純用量回報佇列](lab/results/smf-startup-usage-queue-20261208.json)，尚未部署。
上次接手後 owner 日誌觀察到 258 次未設定 handler 的 Session Report 拒絕；
Go-UPF 對該回覆僅記錄錯誤，沒有重新送出該筆用量的路徑。修正為確認所有已恢復 UPF
association 後、等待 CHF 前就接受純 USAR，保存原 UrrReports 與回覆重播記錄；
暫不呼叫 CHF。切回正常處理後再次清空佇列，並只對 active-transaction busy 等待 checkpoint。
直接 handler＋真實 CHF HTTP 測試確認 42／43 用量先保留、重送不重複入列、恢復後合計 85，
另有 Session graph 序列化／還原測試；五套件 race 通過，service 僅編譯。
仍待完整啟動 UDP 與現場驗收；association 確認前的回報、恢復中的 paging／mixed 回報、
長時間 outage 佇列上限、任意 dirty 中斷、CHF 真實扣款／CDR 持久性仍未證明完整。
現場維持 chf-startup-wait-first／80d48534…，SMF owner backup。


[CHF 恢復期間用量保存現場驗收](lab/results/k8s-startup-usage-queue-handoff-first-20261208.json)通過：
15 秒精確 SMF→CHF TCP REJECT 期間，UE2 pending update→解除註冊→保留 final，
再 SIGTERM SMF owner；原 standby 存活接手，active／backup 重啟增量 1／0，正常退出。
18 次 outbox 觀察保持原請求；接手後且規則仍存在的 15 次乾淨 checkpoint 觀察，
UE1 raw usage 從 46 筆／0 累計至 451 筆／13888，並出現新的 UPF／URR／URSEQN 身分。
此 volume 是各 URR 回報的加總，不是去除重疊 URR 後的唯一使用者 bytes，也不是帳戶扣款證明。
CHF 恢復後 raw usage、pending、outbox 清空；UE1 原 Session 保留、300/300 ping，
最大回覆間隔 124.488 ms。刻意重建 UE2 後兩 UE 各 5/5，其餘 NF／UE1 容器未重啟。
REJECT 計數 84、規則清除，scheduler 最大間隔 37.414 ms；112 項工具測試通過。
[獨立收尾](lab/results/k8s-startup-usage-queue-postflight-20261208.json)確認 v5、2 Sessions、
SDM [1,1]、journal／pending／outbox／殘留規則 0，binary／values 一致；
新 owner 等待 CHF 一次，startup failure 與 handler 未設定拒絕皆 0。
目前 SMF owner backup；AMF／relay active、UPF2 backup。bin/smf 尚未提升。
限制：association 確認前仍可能拒絕、恢復中 paging／mixed 回報仍 gated、長時間佇列無上限；
未證明任意 dirty SIGKILL、CHF 重啟後狀態持久性或全程計費精確一次。
下一步應釐清大量零用量回報來源及保留佇列策略，再完成其餘計費／跨 NF 規劃；
不得把上述程式缺口全部歸因於單 VM。


[用量佇列反向接手](lab/results/k8s-startup-usage-queue-handoff-reverse-20261208.json)亦通過：
原 active 待命接手，active／backup 重啟增量 0／1、owner 正常退出；UE1 300/300，
最大回覆間隔 118.706 ms。13 次 outbox 觀察維持原請求，usage 由 81 筆／1984
增至 485 筆／13888，恢復後清空。REJECT 計數 108 且清除，scheduler 最大間隔 35.087 ms。
[獨立收尾](lab/results/k8s-startup-usage-queue-reverse-postflight-20261208.json)通過，
SMF owner 現為 active、UPF2 backup，其餘 active；雙 UE 各 5/5、SDM [1,1]、
journal／pending／outbox／殘留規則 0，startup failure／handler 未設定拒絕皆 0。
診斷摘要顯示最後樣本 478 筆為零用量：URR 1、2 各 239 筆，URR 7 為 7 筆；
483 筆 trigger=QUOTA_THRESHOLD、2 筆未映射為 charging trigger。
現場 gtp5g module version 為 0.9.5；對應來源把 measurement period 解讀為秒，
UPF Create／Update URR 卻傳入 time.Duration 的奈秒數值，已開始修正。
0.9.5 的 volume threshold 路徑累計目前 counter，convert_urr_to_report 則選 previous
counter；此來源路徑與零用量現象一致，但尚未證明載入 binary 與來源完全一致或完成 kernel 修正。


[UPF measurement period 單位修正](lab/results/upf-measurement-period-seconds-20261208.json)
來源測試通過，尚未部署：Create／Update URR 改傳 seconds 給 netlink，userspace timer
仍保留 time.Duration。修正前回歸測試預期 1 卻得到 1000000000；修正後以 race
驗證 1／10／3600／4294967295 秒及兩條建構路徑。只有序列化測試，未套用真實 kernel。
[零用量診斷](lab/results/zero-volume-report-diagnosis-20261208.json)保留現場摘要與
0.9.5 kernel 來源雜湊；單位修正不能取代 current／previous counter 問題的修復，
既有 Update URR userspace timer 更新 TODO 也仍待處理。現場 binary 未變、未重載 kernel。


[gtp5g 0.9.5 current-counter 候選修正](lab/results/gtp5g-current-counter-candidate-20261208.json)
已建置與測試，尚未載入。現場 loaded srcversion 與 modinfo 同為 73FF371D4BB109B74B9251D；
已安裝 .ko 與 `/home/user/gtp5g-v0.9.5-kernel149/gtp5g.ko` SHA-256 相同。
使用該來源的原始 C 函式與固定時鐘重現：period=10 兩個 phase 都回報 0，
剛累積的 1008-byte counter 仍為 1008；period=0 正常。
修補將 packet-triggered 路徑改取 current counter，既有 netlink query 仍取 previous。
測試確認 1008 bytes／12 packets 正確回報並清除、previous 17 bytes 不受影響，
period=0 與 query 行為保留；完整 kernel module 在 6.8.0-149 headers 建置通過，
patch 對原四檔乾淨套用並與候選來源逐檔一致。
產物：[patch](contributions/gtp5g-counter/packet-counter.patch)、
[可重跑 C 函式測試](contributions/gtp5g-counter/check_counter.py)；
候選位於 `k8s/runtime/gtp5g-counter-first/source/gtp5g.ko`。
這不是並行 kernel 測試，也未解決所有週期交界、查詢／刪除的計費問題。
現場模組、Session 與 UPF binary 皆未改；下一階段需先完成上述邊界檢查及部署恢復流程，
再正常解除 Session、封存 state、重載候選並重建基線。該維護流程不能列為無縫 HA。


[gtp5g counter 第二候選](lab/results/gtp5g-counter-boundary-candidate-20261208.json)
取代第一候選作為待驗證版本，仍未部署。新增時鐘跨週期測試重現第一候選讀到 previous
17 bytes、留下 current 1008 bytes；改傳原計數器指標後通過兩個 phase、跨界／不跨界、
period=0 與保留 query 行為。另以原始 packet-accounting C 函式＋stub kernel I/O
搭配 AddressSanitizer／UndefinedBehaviorSanitizer 重現同時 VOLTH／VOLQU 的 heap-buffer-overflow；
修正為同一 URR 一筆回報、兩個 trigger flags，避免重複取用與陣列溢位，新測試通過。
完整 kernel 模組建置與 patch 乾淨套用通過，候選 `k8s/runtime/gtp5g-counter-second/source/gtp5g.ko`。
可重跑工具：[packet fixture](contributions/gtp5g-counter/check_packet.py)、
[更新 patch](contributions/gtp5g-counter/packet-counter-boundary.patch)。
尚未驗證多 CPU 封包／query／reset 競爭；查詢與刪除的 previous-counter 語意仍未證明完整，
SMF 對多個 usage trigger 只映射單一 charging trigger 也需整合確認。未替換現場 kernel／UPF。


[SMF 多觸發用量來源修正](lab/results/smf-combined-usage-triggers-v6-20261208.json)
通過，尚未建置部署。單筆 PFCP VOLTH＋VOLQU 保存兩個已映射事件，用量只放入一個
UsedUnitContainer；procedure override 仍取代事件列表，FINAL 任一位置都禁止新配額請求。
既有單事件 ReportTpye 保留，新增 ReportTypes 僅多事件寫入。JSON／Session graph 還原、
恢復期間排隊／相同 PFCP 重送不重複、真實 CHF HTTP fixture 合計 42＋43=85 且兩事件
均送出已驗證。五套件 race 通過，service 僅編譯；113 項 Kubernetes helper tests 通過。
checkpoint writer 升為 v6，reader 接受 v1–v6；舊版會拒絕 v6，避免默默遺漏新增事件。
report_replay／chf_outage 工具已支援 v6 並仍驗證 outbox，v7 仍拒絕。
現場維持 startup-usage-queue-first（59bff5b4…）與 v5，不可把本次來源測試當作升級驗收。
下一步：建置候選、驗證 v5→v6 正常更新與現場接手；v6 寫入後不得直接降回 v5 binary。
kernel 第二候選仍未載入，並行計數／query／reset 尚未解決，亦未證明完整 CHF 持久計費。


[v5 → v6 正常更新](lab/results/k8s-smf-combined-usage-v6-update-first-20261208.json)
已通過：雙 UE 各 600/600，最大回覆間隔 126.222／129.437 ms；原 Session／NAS／
AMF 綁定保留，checkpoint 恢復觀察時間 3327.130 ms，後續 Session 釋放成功，outbox／journal 0。
現場掛載 combined-usage-v6-first（e8ec2e64…），v6 寫入後不可直接降回 v5 binary。
本項只證明升級；v6 CHF outage 接手另測，多觸發事件內容仍只有來源端 HTTP fixture 證據。

[kernel counter 交錯模型](lab/results/gtp5g-counter-interleaving-20261208.json)未通過：
在第二候選實際 converter 的 snapshot 與 clear 之間模擬新增 64 bytes，
1008 bytes 被回報、counter 清零，額外 64 bytes 遺失。這是來源允許的 deterministic
interleaving 模型，不是現場測得漏計量，也不代表已完成真實多 CPU 競爭測試。
第二候選 serial 測試仍通過，但尚不能部署宣稱完整計費；下一項需共用 per-URR
同步保護 packet increment、snapshot/clear、query、configuration reset，並使用並行
呼叫驗證同步有效性。現場 kernel 保持不變。


[v6 CHF outage 接手](lab/results/k8s-combined-usage-v6-handoff-first-20261208.json)通過：
非空 UE2 update→final outbox、CHF 中斷期間 SIGTERM owner；原 backup 接手，
active／backup 重啟增量 1／0、正常退出、同一 SMF Pod，其他 NF／UE1 容器未替換。
15 次 outbox 觀察原請求保留；13 次接手後 usage 樣本由 97 筆／1984 增至 493 筆／13888，
恢復後 usage／pending／outbox 清空。UE1 原 Session 保留、300/300，最大回覆間隔
125.392 ms；刻意重建 UE2 後兩 UE 各 5/5。REJECT 108 packets 且規則清除，
scheduler 最大間隔 41.960 ms。這輪未刻意產生同筆多觸發，不把它當作該功能端到端證據。
[獨立收尾](lab/results/k8s-combined-usage-v6-postflight-20261208.json)通過：
v6／2 Sessions／SDM [1,1]、journal／pending／outbox／殘留規則 0，binary／values 一致；
等待 CHF 一次，startup failure／handler 未設定拒絕 0。SMF backup、UPF2 backup，AMF／relay active。
目前 SMF 候選已部署，kernel／UPF seconds 修正仍未部署，bin/smf 尚未提升。
下一步先處理 kernel 計數同步與查詢／reset 互斥，再安排維護更新及跨 NF 計費驗收；
同時保留 CHF 持久性、任意 dirty 接手與其他全案未完成項目，不能將本輪稱為整案完成。


[gtp5g 第三候選：URR 計數同步](lab/results/gtp5g-counter-lock-candidate-20261208.json)
完成來源建置與限定測試，未載入。packet increment／trigger／snapshot／clear 放在
同一 per-URR spinlock，query 與 urr_fill reset 使用同一鎖；socket/netlink 傳送在鎖外。
每個 URR 預先配置一個 report，取代 pointer／trigger 暫存陣列。鎖內 quota action
改用 GFP_ATOMIC 並保留預先配置的 buffer，避免 FAR 改動後再配置。
實際 packet 函式及 query 鎖區段擷取至 pthread fixture：四個 writer 各 25000 次、
一個 reader 競爭取樣，period=0 累計精確 100000 bytes、最後 counter 0；
AddressSanitizer／UndefinedBehaviorSanitizer 通過，serial phase／跨界／combined-trigger
測試亦通過。完整 6.8.0-149 module 建置及六檔 patch 乾淨套用通過。
ThreadSanitizer 兩次皆因 unexpected memory mapping 無法啟動，不能列為通過或宣稱無 race。
[第三候選 patch](contributions/gtp5g-counter/packet-counter-lock.patch)；可重跑：
`python3 ha/contributions/gtp5g-counter/check_packet.py ha/k8s/runtime/gtp5g-counter-third/source`。
尚未測真實 kernel／lockdep；config reset 僅檢查與建置，quota FAR side effects 在 fixture
為 stub。START reset 丟棄既有量、query／delete 語意、送出失敗保留、quota PDR 邊界／
allocation failure 與生命週期仍待驗證；不可把鎖測試稱為完整計費。現場保持 SMF v6 與原 kernel。


[kernel quota 第四候選](lab/results/gtp5g-quota-lifecycle-candidate-20261208.json)完成
隔離來源測試及建置，未部署。配置失敗保留原狀態，補回配額清除 INAM 並清空已釋放
pointer／count，URR free 釋放暫存 buffer；64 次耗盡／恢復、重複呼叫、兩次配置失敗
及刪除測試通過，並行 100000-byte accounting 亦通過。最初腳本有 SyntaxError，
已修正後真正執行；舊錯誤 log 不算測試證據。大量 PDR／配置失敗的 forwarding policy
及共享 FAR 語意尚未驗證。依學校專題優先順序，此候選作為額外研究保留，主展示不載入。


[目前 v6 專題展示](lab/results/school-demo-v6-second-20261208/summary.json)全部通過，
執行約 166 秒，結果如下（兩 UE 每階段各送 300）：

| 階段 | UE1／UE2 收到封包 | 最大回覆間隔 ms（UE1／UE2） |
|---|---|---|
| AMF 正常接手 | 300／300 | 126.778／128.417 |
| SMF 正常接手 | 300／300 | 115.269／112.882 |
| UPF owner SIGKILL 恢復 | 299／299 | 201.711／208.745 |
| relay owner SIGKILL 接手 | 300／300 | 128.512／116.198 |

原 Session／NAS／UE IP 及 relay SCTP 身分檢查、後續 Session 操作皆通過。
UPF 各遺失一個探測回覆，最大回覆間隔低於 1 秒；不是零丟包或精確恢復延遲。
[獨立收尾](lab/results/k8s-school-demo-v6-postflight-20261208.json)確認 v6／雙 UE 各 5/5、
SDM [1,1]、pending／outbox／journal／CHF 規則 0、binary／values 一致。
AMF／SMF／UPF2 owner 現為 active，relay 為 backup。
[第一輪](lab/results/school-demo-v6-first-20261208/summary.json)在 AMF 成功後因短暫 dirty
前置檢查停止；修正工具沿用既有 bounded dirty-only wait 後重跑成功，沒有清除 dirty。
[116 項工具測試](lab/results/school-demo-tools-20261208.json)通過。
展示涵蓋現場核心 HA，不等於整份提案、標準 NF Set／Binding、原始 upstream 比較或跨主機容錯全部完成。


[預設 SMF v6 提升](lab/results/smf-default-v6-promotion-20261208.json)完成：
`bin/smf` 由 5d4d055a… 改為已通過專題展示的 e8ec2e64…；舊 binary 封存於
`k8s/runtime/default-v6-promotion-first/previous-smf`，禁止拿它讀目前 v6 state。
未動到現場掛載的 release 或 Session。
[全新部署資料包](lab/results/school-default-v6-payload-20261208.json)已 stage／render：
AMF／SMF／UPF／relay 皆兩 slot，SMF 主備同 config 且 restore flag 一致，五個主要
binary 與已驗收版一致，共 17 個 StatefulSet；沒有複製 live state。
此段為部署前的資料包核對；後續已完成[實際全新部署](lab/results/k8s-school-default-v6-deploy-first-20261208.json)，現場改用 `school-default-v6-first`。
正常解除註冊、CDR 校驗與舊狀態封存見[維護紀錄](lab/results/k8s-school-default-v6-maintenance-first-20261208.json)。
仍沿用既有單 VM／kind／gtp5g；未載入實驗 kernel。


## v6 全新部署與整合驗收（2026-12-08）

已正常解除舊兩 UE 註冊，校驗並封存 16 份 CDR；待所有舊 Pod 停止後，將舊 state
移至 `/opt/cndifp/archive/school-default-v6-first/state`。本機 CDR 封存置於
`k8s/runtime/school-default-v6-preserved-first`（私有檔案，不納入部署包）。
[維護紀錄](lab/results/k8s-school-default-v6-maintenance-first-20261208.json)與
[全新部署](lab/results/k8s-school-default-v6-deploy-first-20261208.json)均通過。

[十階段整合](lab/results/k8s-school-v6-integrated-first-20261208.json)全部通過：
UPF、AMF、SMF、Session 釋放、DB 選主、多 UE、UPF 擴容／排空、relay 正反接手、
AMF backend 故障。UPF 故障探測 299/300，最大回覆間隔 203.271 ms；AMF／SMF
單 UE 故障探測均全收，最大間隔 119.965／115.622 ms。relay 正向雙 UE 均全收，
最大間隔 269.916／276.123 ms；反向 122.926／115.853 ms。backend 故障時原
frontend 保留、新 backend 建立且 pair 複製成功。故障階段沒有非預期重新註冊；
釋放／排空流程中的刻意 Session 替換另計。
DB 多數寫入恢復 23488.970 ms，三成員已恢復；排程監測最大取樣間隔 261.801 ms。

[獨立收尾](lab/results/k8s-school-fresh-v6-postflight-20261208.json)通過：
AMF ready、SMF v6、兩 Session、SDM [1,1]、雙 UE 各 5/5；pending／outbox／journal
與 CHF 殘留規則皆 0，binary／values 一致。AMF owner 為 backup，SMF／UPF2／relay
為 active。現場 SMF binary 位於 `school-default-v6-first/files/15/smf`，最終 values
為 `k8s/runtime/school-v6-integrated-first/school-v6-integrated-first-scale/values.json`。

範圍是既有單 VM／kind／gtp5g 上的空白應用與資料庫狀態部署；不是新 VM 安裝、
跨節點容錯或整份 PDF 所有需求完成。未載入實驗 kernel，沒有新增功能變更。

## 五輪核心 HA 重複驗收（2026-12-08）

五輪連續驗收 **5/5 通過**，共 20 次 NF 交接／故障，耗時 825.433 秒。
[原始輪次](lab/results/school-v6-five-rounds-first-20261208/summary.json)、
[彙總 JSON](lab/results/school-v6-five-rounds-first-20261208/metrics.json)與
[逐輪／逐 UE CSV](lab/results/school-v6-five-rounds-first-20261208/samples.csv)均已保存。

| 階段 | 五輪累計收到／送出 | 丟包率 | 最差回覆間隔 ms |
|---|---|---|---|
| AMF SIGTERM | 3000／3000 | 0.000% | 126.869 |
| SMF SIGTERM | 3000／3000 | 0.000% | 127.570 |
| UPF SIGKILL | 2990／3000 | 0.333% | 209.428 |
| relay SIGKILL | 3000／3000 | 0.000% | 128.848 |

每階段有 10 個 UE 樣本（5 輪 × 2 UE）。排程監測最大取樣間隔 59.354 ms。
五輪均通過身分與後續控制操作檢查；UPF 每個 UE 樣本遺失 1 個探測回覆，並非零丟包。
這是本次五輪的觀察成功率，不是長期可靠度承諾；回覆間隔不是精確接手延遲。

統計可用以下唯讀工具重算（輸出檔必須不存在）：

```bash
python3 ha/k8s/demo_summary.py ha/lab/results/school-v6-five-rounds-first-20261208 \
  --output /tmp/school-demo-metrics-new.json
```

專題報告與展示操作見 [SCHOOL_REPORT](SCHOOL_REPORT.md)。


[五輪後獨立收尾](lab/results/k8s-school-five-rounds-v6-postflight-20261208.json)通過：
AMF ready、SMF v6、兩 Session、SDM [1,1]、雙 UE 各 5/5；pending／outbox／journal
與 CHF 殘留規則皆 0，binary／values 一致。最新 owner 為 AMF active、SMF／UPF2／relay
backup。版本清單 116 檔案於五輪後再校驗一致；新增統計工具 2 項測試、既有 demo
3 項測試均通過。未修改或重新部署 NF binary。


## 逐 NF 官方原版／HA 對照（2026-12-08）

[比較報告](BASELINE_COMPARISON.md)與[彙總證據](lab/results/upstream-target-comparison-20261208.json)
已完成：AMF／SMF／UPF，各有原版／HA 的 control 與 SIGKILL，共 12 組觀察、24 個
UE 樣本；六組 control 均為雙 UE 各 300/300 且後續操作成功。

- AMF 原版與 HA 故障均各 300/300，但原版後續釋放／替代建立未完成，HA 成功。
- SMF 原版故障各 20/300（93.333% 丟包），觀測窗內未恢復且後續操作失敗；HA
  各 300/300，最差回覆間隔 123.582 ms，後續操作成功。
- UPF 原版各 296/300，最差回覆間隔 520.971 ms；HA 各 299/300、205.528 ms，
  兩組後續操作均成功。兩組均共用 HA SMF 規則恢復，不能代表原始 SMF／UPF 全組合。

使用獨立 namespace／網段／資料庫／state，未切換既有 HA 展示環境。
比較為固定周邊 NF 的逐目標比較，不是整套 pristine upstream，也不是多輪交替統計；
SMF 原版與 HA 的 NAS／OpenAPI 依賴不同，不能將差異純粹歸因於 checkpoint。
排程監測最大取樣間隔 51.856 ms。六個 fault 皆真實執行，原版的服務失敗是有效量測結果，
並非工具失敗。原始 JSON 與 CSV 均保留。


[隔離環境收尾](lab/results/upstream-comparison-cleanup-20261208.json)完成：四組測試各保存
2 份 CDR（合計 8 份），私有 DB／state 保留，隔離 workloads 已全部停止。
[原 HA 環境獨立收尾](lab/results/k8s-main-ha-after-upstream-comparison-20261208.json)通過：
AMF ready、SMF v6、雙 UE 各 5/5、兩 Session、SDM [1,1]，pending／outbox／journal／
CHF 殘留規則皆 0；binary／values 一致。owner 仍為 AMF active，SMF／UPF2／relay backup。

[本次 229 檔部署與觀測工具雜湊](lab/results/upstream-comparison-manifest-20261208.json)
與[6 項工具測試](lab/results/upstream-baseline-observer-tests-20261208.json)已保存。
`baseline_probe.py` 新增 namespace／gateway 選擇；NF 展示 binary 未改動。
先前五輪展示的 116 檔 manifest 是當時版本紀錄，觀測工具後續變更以本次 manifest 為準。
