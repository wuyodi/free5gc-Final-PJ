# 目前架構與驗收入口

## 學校專題展示入口

最新[官方原版目標 NF／HA 對照](BASELINE_COMPARISON.md)已完成 AMF、SMF、UPF 共 12 組觀察。這是固定周邊的逐 NF 比較；整套原版與多輪交替比較仍未完成。

[專題報告與展示操作](SCHOOL_REPORT.md)已整理。最新[五輪連續核心 HA 驗收](lab/results/school-v6-five-rounds-first-20261208/summary.json) **5/5 通過**；AMF／SMF／relay 各 3000/3000，UPF 2990/3000，最差回覆間隔 209.428 ms。完整統計與範圍見報告。

本專題採 **單 VM、逐 NF active／backup**。展示重點是故障前後原 UE／Session、
IP、NAS 計數與後續控制操作是否保留；不是只展示 Pod 重新啟動。
現場版本與量測在下方「最新重跑結果」，kernel 計費修正仍是未部署的研究候選。

在 `free5gc-Final-PJ` 執行：

```bash
python3 ha/k8s/demo.py --output-dir ha/lab/results/my-school-demo
```

需已有目前雙 UE／UPF2 環境及 Docker 存取權。輸出目錄必須不存在。
預設 `bin/smf` 已提升為現場驗收的 v6；[部署資料包核對](lab/results/school-default-v6-payload-20261208.json)
包含五個主要 binary 雜湊、runtime image ID、主備掛載與 Helm 渲染結果。
`school-default-v6-first` 已從空白 NF／DB 狀態完成[全新部署驗證](lab/results/k8s-school-default-v6-deploy-first-20261208.json)：三副本 DB 初始化、主備 owner、NG Setup、UE 註冊與一條 Session、5/5 ping 均通過。
舊現場已正常解除兩個 UE 註冊，16 份 CDR 雜湊校驗封存；[維護紀錄](lab/results/k8s-school-default-v6-maintenance-first-20261208.json)記載舊狀態封存位置。這是同一台既有 kind／kernel VM 上的全新應用部署，並非重裝 VM。
指令依序執行 AMF／SMF 正常接手、UPF owner 故障恢復、N2 relay owner 故障，
每階段都驗證流量與後續 Session 操作；失敗即停止後續故障注入。
這會實際終止測試 owner，並刻意釋放／重建 UE2 Session 做控制面驗證。
查看 `summary.json` 與各階段 JSON；不能把刻意重建算成故障期間 Session 遺失。


[先前單輪 v6 專題展示](lab/results/school-demo-v6-second-20261208/summary.json)全部通過，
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
該次收尾 AMF／SMF／UPF2 owner 為 active，relay 為 backup；最新狀態以下方收尾為準。
[第一輪](lab/results/school-demo-v6-first-20261208/summary.json)在 AMF 成功後因短暫 dirty
前置檢查停止；修正工具沿用既有 bounded dirty-only wait 後重跑成功，沒有清除 dirty。
[116 項工具測試](lab/results/school-demo-tools-20261208.json)通過。
展示涵蓋現場核心 HA，不等於整份提案、標準 NF Set／Binding、原始 upstream 比較或跨主機容錯全部完成。

口頭展示建議依序說明：
1. Kubernetes 重啟程序為何不等於保存 5G Session。
2. 每組單一 owner、本機鎖、checkpoint、固定端點；N2 relay 保存 SCTP socket。
3. 執行展示並對照原 Session、重註冊次數、封包損失與回覆間隔。
4. 區分已通過情境與限制：同 Pod socket 持有人存活、單 VM、dirty 交易拒絕接手。

提案仍須如實列出缺口：標準 AMF／SMF Set、多 TNLA、SBI Binding／成組轉移、
AMF／SMF 負載分片、整套原版架構的多輪比較與正式上游 PR，不能因學校專題就標為完成。
UPF 新 Session 分配與排空有歷史證據；增加 standby 不算水平分攤負載。
MongoDB 選主有讀寫恢復證據，但有可觀測中斷，且三副本仍在同一 VM。

交付優先順序是：完成目前版本核心展示、整理提案 A–F 對照與量測、補必要比較與重跑
說明；額外的 kernel／完整 CHF 帳務研究保留程式與失敗證據，不作為展示成功的前提。
原始完整追蹤仍保留在 [PLAN](PLAN.md)，未完成項目不隱藏。

提案 Phase 3 的 A–F，可在報告中用下表對照；本次 v6 整合已重跑 UPF 擴容／排空、雙 UE、NF 故障與 DB，網路分割仍引用歷史證據。

| 提案實驗 | 專題目前證據 | 報告應說明的範圍 |
|---|---|---|
| A：Scale-out | [UPF 擴容](lab/results/upf-scale-third-20261208.json)通過 | 新 UPF 承接新 Session；AMF／SMF 沒有負載分片 |
| B：多 UE | 目前雙 UE；[歷史整合](lab/results/k8s-relay-default-integrated-first-20261208.json)通過 | 兩個 UE 是功能展示，不是容量上限 |
| C：SBI 路由 | 固定 endpoint 與單一 owner，接手後釋放／建立可用 | 自訂 active／backup；尚非標準 SBI Binding Indication |
| D：Scale-in | [UPF 排空](lab/results/upf-scale-third-20261208.json)通過 | 等舊 Session 主動釋放後移除；不宣稱無縫群組遷移 |
| E：NF 故障 | `demo.py` 重跑 AMF／SMF 計畫性接手、UPF／relay owner SIGKILL | 原 Session 連續性與後續控制操作分開驗證 |
| F：網路／DB | [N2](lab/results/k8s-n2-partition-repeat-20261208.json)、[N4](lab/results/k8s-n4-partition-repeat-20261208.json)、[含 DB 的整合](lab/results/k8s-warm-integrated-first-20261208.json) | 單 VM 的指定故障；DB 有寫入恢復等待，不是零中斷 |

可用的初步對照為[同一 SMF binary 開關 HA 的一輪實驗](lab/results/smf-same-binary-comparison-20261208.csv)：
故障組 HA 關閉時兩 UE 各收到 20/300，開啟時各 300/300；控制組均 300/300。
這不是未修改 upstream free5GC 的比較，也沒有足夠重複實驗可宣稱統計優勢。
回覆最大間隔受 100 ms 探測間隔影響，不等同精確的協定 failover time。


效能數字、對照與失敗紀錄摘要見 [RESULTS.md](RESULTS.md)，相關研究比較見
[RELATED_WORK.md](RELATED_WORK.md)。

本頁描述目前預設的單 VM Kubernetes active／backup 實作。完整開發紀錄在
[README](README.md)，逐項缺口在 [PLAN](PLAN.md)，規範對照在 [STANDARDS](STANDARDS.md)。不能將限定情境通過視為整份 PDF 通過。

```mermaid
flowchart LR
    UE[兩個測試 UE] --> G[gNB]
    G -- SCTP --> R[relay Pod：active／backup，共用原 socket]
    R -- SCTP --> A[AMF Pod：單一 owner／待命，UE checkpoint]
    A -- 固定 SBI endpoint --> S[SMF Pod：單一 owner／待命，Session checkpoint]
    S -- PFCP --> U[UPF Pod：單一 owner／待命，SMF 恢復規則]
    G -- GTP-U --> U
    U --> DN[單 VM 資料網路]
    A --> DB[MongoDB：三成員 Replica Set]
    S --> CHF[CHF：單程序，FTP 上傳序列化]
```

- AMF、SMF、UPF、relay 分別接手；不以重啟整組核心網代替 NF 接手。
- 每組主備共用該 Pod 的網路命名空間及私有 hostPath。固定 IP 配合本機鎖，只允許一個有效 owner。
- AMF／SMF 在交易中寫 dirty，完成後提交 checkpoint；不確定或損壞狀態拒絕接手，不重播不明 NAS／外部副作用。
- relay 透過 Unix socket 傳遞原 SCTP FD，待命程序回 ACK 後才發布新 pair。AMF 重啟時保留 gNB 端、重連 backend。此模式目前只支援一個 gNB association。
- UPF 待命程序取得鎖後啟動；SMF 依 checkpoint 重建規則。新的邏輯 UPF 可承接新 Session，舊 UPF 排空後移除。
- 資料庫選主仍有可觀測寫入中斷。CHF 的 FTP 競爭已修復，但其記憶體計費狀態沒有 HA。

## 可重跑的部署與驗收

在主專案目錄執行。需已有本機建置 binary、runtime images、gtp5g 與 kind 節點；
前置環境建立步驟見 [README 的 Kubernetes 部署段落](README.md#kubernetes-nf-首次部署單-ue-baseline-通過)。

```bash
python3 ha/k8s/prepare.py --output ha/k8s/runtime/fresh-run
python3 ha/k8s/deploy.py --payload ha/k8s/runtime/fresh-run \
  --output ha/lab/results/fresh-deploy.json
python3 ha/k8s/integrated.py --payload ha/k8s/runtime/fresh-integrated \
  --output ha/lab/results/fresh-integrated.json
```

每次使用未存在的 payload／結果路徑。deploy 只接受無 workloads、無舊 state 的環境，
不會自行抹除現場。既有環境要重建時，先正常解除 UE 註冊、封存並核對 CDR，停止
全部 Pod 後封存整個 state；不要手動刪 dirty 或修改 checksum 來取得 ready。

完整驗收依序執行 UPF、AMF、SMF、Session 釋放、資料庫、多 UE、UPF 擴縮、relay
正向與反向、AMF backend 故障。任何階段失敗即停止後續故障注入。擴縮階段包含
刻意釋放／重建 Session，不能算無縫遷移；故障階段則檢查原 Session 與無額外註冊。

已有雙 UE 且完成 UPF2 排空流程的環境，可個別執行：

```bash
python3 ha/k8s/relay_takeover.py --output ha/lab/results/relay-new.json
python3 ha/k8s/relay_backend.py --output ha/lab/results/backend-new.json
python3 ha/k8s/upf_two_ue.py --output ha/lab/results/upf-pair-new.json
```

這些指令會終止所測 NF 目前的 owner 容器，並量測流量、Session 與後續信令。

## 最新重跑結果

[原版對照後收尾](lab/results/k8s-main-ha-after-upstream-comparison-20261208.json)通過：主 HA 環境仍為 v6／雙 UE 各 5/5，狀態乾淨、版本一致。對照的隔離 workloads 已停止。


[五輪後獨立收尾](lab/results/k8s-school-five-rounds-v6-postflight-20261208.json)通過：
AMF ready、SMF v6、兩 Session、SDM [1,1]、雙 UE 各 5/5；pending／outbox／journal
與 CHF 殘留規則皆 0，binary／values 一致。最新 owner 為 AMF active、SMF／UPF2／relay
backup。版本清單 116 檔案於五輪後再校驗一致；新增統計工具 2 項測試、既有 demo
3 項測試均通過。未修改或重新部署 NF binary。

下述全新部署整合紀錄在五輪重複測試之前，owner 當時的值保留為歷史：

[本次全新部署後十階段整合](lab/results/k8s-school-v6-integrated-first-20261208.json)與
[獨立收尾](lab/results/k8s-school-fresh-v6-postflight-20261208.json)全部通過。
目前雙 UE 各 5/5、兩 Session、SDM [1,1]，pending／outbox／journal 與 CHF 殘留規則皆 0。
AMF owner 為 backup，SMF／UPF2／relay 為 active。UPF 故障 299/300，最大回覆間隔
203.271 ms；DB 多數寫入恢復 23.489 秒，不是零中斷。詳細結果見 [RESULTS](RESULTS.md#v6-全新部署與整合驗收2026-12-08)。

目前 VM 已從空白應用狀態部署預設 v6，checkpoint 為 **v6**，掛載 binary 為
`/opt/cndifp/releases/school-default-v6-first/files/15/smf`，SHA-256
`e8ec2e64309a5727c7f94711a08c5e2533835e3acfb34ef930b018f3680d2a59`，values 為
`k8s/runtime/school-v6-integrated-first/school-v6-integrated-first-scale/values.json`；`bin/smf` 已同步為相同 v6 binary。
[先前 v5 → v6 更新](lab/results/k8s-smf-combined-usage-v6-update-first-20261208.json)通過，
雙 UE 各 600/600，原 Session 保留；[v6 CHF outage 接手及新用量保存](lab/results/k8s-combined-usage-v6-handoff-first-20261208.json)已通過。
先前 [v4 → v5 更新](lab/results/k8s-smf-ordered-release-update-first-20261208.json)通過：
兩 UE 各 600/600，原 Session／AMF 綁定／NAS 計數保留，後續釋放替代 Session 通過。
本次 outbox 為空；未以這個正常更新結果宣稱真實 CHF 故障收尾已驗收。
已完成兩種真實 CHF 暫時斷線驗收：
[termination 重試](lab/results/k8s-chf-release-outage-first-20261208.json)與
[update → termination](lab/results/k8s-chf-ordered-release-outage-first-20261208.json)。
兩輪 UE1 各 300/300，原 Session 保留；UE2 為刻意解除註冊後重建。
[最後收尾](lab/results/k8s-combined-usage-v6-postflight-20261208.json)確認
pending／outbox／journal／殘留規則皆 0，雙 UE 各 5/5。
這些結果不涵蓋 CHF 自身重啟或帳戶扣款一致性。
v6 不能直接降回 v5 或更舊 binary；先前 graceful-drain-first 的兩輪正常接手與 UPF 故障驗收
仍保留為歷史證據，但不是新版所有故障情境的重跑結果。

先前提交識別碼版本[更新未通過](lab/results/k8s-smf-commit-boundary-update-first-20261208.json)：
舊程序留下沒有 CommitToken 的 legacy dirty，新程序拒絕接手。
已封存完整失敗 state 至 `/opt/cndifp/archive/commit-boundary-first/smf-dirty`，
正常解除註冊後建立兩個新 Sessions。[獨立收尾](lab/results/k8s-smf-commit-boundary-postflight-20261208.json)
確認乾淨 v4、有效 CommitToken、SDM [1,1]、無 pending、兩 UE 各 5/5；各 NF owner 為 active。
這是中斷後復原，不是原 Session HA 成功。shutdown 與背景交易交錯的缺口仍待定位修復。
checkpoint 保持 v4；舊 v3 binary 不可直接讀取此 state。


最新 16 UE 故障輪次 **未通過**：
[原始結果](lab/results/k8s-population-sixteen-fault-first-20261208.json)中，
穩態與 AMF 接手的 16 UE 各 300/300，AMF 接手後 UE2 Session 釋放／重建通過；
後續 SMF 故障留下 dirty，兩個 slot 均拒絕恢復。
[診斷](lab/results/k8s-population-sixteen-fault-diagnosis-20261208.json)確認 checkpoint
checksum 正確、保留 16 Sessions，但原 owner 日誌已輪替，無法判定當時的具體交易。
不能將此輪視為 16 UE 跨 NF HA 通過，亦不能只因瞬間看到 clean 就宣稱可承受任意時刻故障。
工具已補上故障前再次檢查，以及故障後 checkpoint 不可用時仍保存流量與注入紀錄；
再次檢查不是交易互斥屏障，未解決交易中 SMF 接手限制。


2026-12-08，從空白 state 部署預設主備後，
[完整十階段](lab/results/k8s-relay-default-integrated-first-20261208.json)通過。
UPF 最大回覆間隔 307.604 ms，298/300；relay 正反與 backend 故障雙 UE 各
300/300，最大間隔 116.696–124.497 ms。DB majority 寫入恢復 22.766 秒。
[獨立收尾檢查](lab/results/k8s-relay-default-postflight-first-20261208.json)亦通過：雙 UE、乾淨 checkpoint、relay pair 與三成員 DB 健康。
這些是指定負載與觀測視窗的結果，不是最壞情況保證。目前 99 項 Kubernetes 工具測試通過。

隨後更新 SMF 的 PFCP 回覆驗證，
[正常 Pod 更新](lab/results/k8s-smf-pfcp-validation-update-first-20261208.json)雙 UE 各 600/600。
[UPF 正向](lab/results/k8s-pfcp-validation-upf-first-20261208.json)與
[反向](lab/results/k8s-pfcp-validation-upf-reverse-first-20261208.json)恢復皆通過，
每 UE 各 299/300，最大間隔 204.367–206.167 ms；原 Session 與後續操作保留。
[收尾與預設版本更新](lab/results/k8s-pfcp-validation-postflight-first-20261208.json)通過，新版已成為 `bin/smf`。
上述十階段整輪仍對應更新前 binary；新版證據是這次定向更新／恢復驗收。

後續 [600 秒／20 次 Session 操作](lab/results/k8s-session-soak-second-20261208.json)
完整通過，UE1 5832/5832、容器無重啟；
[4／8／16 UE 並行流量](RESULTS.md#4816-ue-功能與並行流量)每 UE 各 300/300，
資源唯一與後續操作通過，每階段正常清理回雙 UE。這些結果不等同長期可用性或容量上限。

## 證據的適用範圍

| PDF 工作 | 目前可支持的結論 | 尚不能支持的結論 |
|---|---|---|
| AMF／NAS／N2 接手 | 穩定 connected、idle、paging、periodic registration 與指定釋放邊界已有驗收 | 任意 NAS 交易中途、handover、大量 UE、標準 AMF Set／多 TNLA 全部程序 |
| SMF／Owner Routing／PFCP | 固定邏輯 NF endpoint 與單 owner，原 Session 操作及指定 PFCP 恢復 | 不同邏輯 SMF 間的標準 Binding Indication 路由、Session 成組遷移 |
| UPF／N3／N6 | 指定故障規則恢復、新 UPF 新 Session 分配、排空與短暫網路中斷 | 任意拓樸、無縫遷移、完整線上配額及離線使用量不遺失 |
| 擴縮 | UPF 分擔新 Session；AMF／SMF 待命副本縮放與計畫性替換 | AMF／SMF 水平分片負載分配；增加 backup 不算擴充服務容量 |
| Database HA | 三個同 VM 成員中的 primary 程序故障與 majority 寫入恢復 | 三個獨立實體故障域、VM／宿主斷電後仍可用 |
| 傳輸層 HA | relay 同 Pod 程序接手保留 SCTP；固定端點與指定網路故障 | 全部 socket holders／network namespace 消失後保留原 SCTP；跨節點 fencing |
| 效能比較 | 同 binary SMF：HA 關閉故障雙 UE 各 20/300、控制面失敗；HA 開啟各 300/300、控制面通過，見 RESULTS | 每條件僅一輪；尚無所有 NF 的統一上游基準、交替多輪或容量結論 |
| 開源交付 | 本機程式、測試、Helm 與證據 | 尚未發送上游 PR；規範研究與獨立變更整理仍需完成 |

單 VM 無法證明實體故障域隔離。其他未涵蓋項目是實作或驗收缺口，不能一律歸因於 VM。
目前的固定 endpoint／本機 ownership 是使用者選擇 active／backup 後的實作方式，
不等同於已完整實作提案列出的所有標準 NF Set 機制。


16 UE 故障後的[受控復原](lab/results/k8s-population-sixteen-fault-recovery-20261208.json)
與[獨立收尾](lab/results/k8s-population-sixteen-fault-recovery-postflight-20261208.json)通過：
16 UE 正常解除註冊、AMF 清空，停止 SMF／UPF2／測試 UE 後將失敗 SMF state
完整移至節點 `/opt/cndifp/archive/population-sixteen-fault-first/smf-dirty`，未刪 dirty。
目前回到原 Helm values、兩個新 Sessions、乾淨 checkpoint、SDM [1,1]；
兩 UE ping 與後續 UE2 Session 操作通過，UE3–UE16 Pods 已移除。
此為中斷後新建 Session 的實驗環境復原，不是原 Session 接手成功。
下一步優先量測背景交易 dirty 視窗並保存故障時程序日誌，釐清可恢復交易類別；
不得透過關閉計費或只挑 clean 時點來宣稱解決任意故障。


後續[背景交易對照](lab/results/smf-dirty-observation-comparison-20261208.json)確認：
雙 UE 流量期間 dirty 取樣 65/600，無人工流量時 1/600；前者有 38 次計費更新。
這是取樣結果，不是故障率；原 16 UE 的具體未完成交易仍未知。
目前優先補足 PFCP／計費交易持久重播與重複計費防護，不能將瞬間 clean 當成原子故障屏障。


計費候選版的[第二輪正常重建](lab/results/k8s-smf-charging-journal-restart-first-20261208.json)
與[獨立收尾](lab/results/k8s-smf-charging-journal-postflight-20261208.json)通過。
兩 UE 再次各 600/600，最大回覆間隔 118.465／116.836 ms；目前乾淨 v3、
SDM [1,1]、無 pending，158 筆 journal 取樣均已完成且 checksum 正確。
此結果不延伸到 dirty／任意交易中故障。現場已部署候選版，但預設 `bin/smf` 尚未提升。


後續已完成[checkpoint 後 journal 清理的來源測試](lab/results/smf-charging-journal-cleanup-20261208.json)，
三套件 race 通過；清理只涵蓋已完成且已提交的結果，尚未部署，現場版本不變。


最新來源已加入[完成 Session Report 的 checkpoint 重播](lab/results/smf-completed-report-checkpoint-20261208.json)，
使用 v4 格式，四套件 race 通過；尚未部署，現場仍為上述 v3 binary。dirty 恢復仍未完成。


[接手後精確重送](lab/results/k8s-report-replay-takeover-second-20261208.json)與
[獨立收尾](lab/results/k8s-report-replay-takeover-postflight-20261208.json)已通過。
零使用量 report 的第一次 CHF invocation +1，正常 SIGTERM 接手後重送相同封包 +0，
原 Session 保留；未注入實際回覆丟失或 dirty 中斷。現任 SMF owner 為 **backup**，
AMF／UPF2／relay 為 active；乾淨 v4、SDM [1,1]、無 pending、charging journal 0，雙 UE 各 5/5。
目前 Kubernetes helper 測試為 102 項。


最新[實際回覆丟失驗收](lab/results/k8s-report-response-loss-first-20261208.json)與
[獨立收尾](lab/results/k8s-report-response-loss-postflight-20261208.json)通過：
精確丟棄探針第一個 PFCP 回覆，正常 SIGTERM 接手後重送同請求，CHF invocation 不再增加。
現任 SMF owner 已回到 **active**，其餘 NF 亦為 active；乾淨 v4、SDM [1,1]、無 pending，
charging journal 0，兩 UE 各 5/5，殘留探針 DROP 規則 0。103 項 Kubernetes helper 測試通過。
這是已提交交易的回覆遺失恢復，不是 dirty 中途故障或非零計費帳戶驗收。


最新來源已補[提交後 dirty 清理窗口的恢復](lab/results/smf-commit-boundary-recovery-20261208.json)，
零 Session 子程序 SIGKILL 與四套件 race 測試通過；尚未部署。現場 binary 與版本未變，
真正未提交的 dirty 交易仍拒絕接手。


[復原後功能複查](lab/results/k8s-smf-commit-boundary-recovery-verified-20261208.json)通過：
UE2 釋放／替代 Session 建立、另一 Session 保留、兩 UE 各 5/5，CommitToken 隨交易更新。
封存 checkpoint 的完整檔案雜湊與診斷時相同，legacy dirty 原樣保留。


已在來源修復[HA 本機關機清除 peer metadata 的競爭](lab/results/smf-ha-local-shutdown-checkpoint-20261208.json)，
修復前測試失敗、修復後四套件 race 通過；尚未部署或在現場負載下驗收。


已完成來源端 [PFCP graceful drain](lab/results/smf-pfcp-graceful-drain-20261208.json)：
HA 關機先停 SBI 接收，再等待已開始 PFCP handler；保留 UDP 回覆、對外交易與 peer heartbeat，
完成後才取消 PFCP context。真實 UDP、panic、逾時、並行等待與生命週期 race 測試通過；
service 套件僅編譯（無行為測試）。尚未部署；SBI 原有 2 秒及 PFCP 10 秒收尾期限
不保證任意長交易完成，真正未提交的 dirty 仍拒絕恢復。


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


[非空 outbox 與 CHF outage 同時發生時的 SMF 接手](lab/results/k8s-chf-outbox-handoff-first-20261208.json)未通過：
UE1 300/300、原 Session 保留、最後 outbox 清空，但 active／backup 各增加 8 次重啟，
原 standby 未存活接手。
[診斷](lab/results/k8s-chf-outbox-handoff-diagnosis-20261208.json)的前一輪容器日誌均出現
未完成 CHF invocation 導致 PFCP startup failure；不把最後恢復視為接手通過。
來源已補 [CHF 啟動恢復等待](lab/results/smf-chf-startup-wait-20261208.json)：只對已知未決
計費恢復每秒重試，保留 ownership／PFCP transport，SBI 等恢復完成再啟動；可由 parent cancel 中止。
五套件 race 通過，service 僅編譯，尚未部署；等待期間新用量計費完整性尚未驗證。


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


[修正後獨立收尾](lab/results/k8s-chf-outbox-handoff-fixed-postflight-20261208.json)通過：
SMF owner 為 backup（AMF／relay active、UPF2 backup），v5／2 Sessions、SDM [1,1]，
pending／outbox／journal／殘留規則 0，雙 UE 各 5/5，binary 與 values 一致。
新 owner 日誌有一次「等待 CHF 恢復並保留 ownership」，startup failure 0。
下一項是檢查等待期間新 PFCP usage report 是否被完整保留；目前沒有計費完整性的通過證據。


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


[用量佇列候選版正常更新](lab/results/k8s-smf-startup-usage-queue-update-first-20261208.json)通過：
兩 UE 各 600/600，最大回覆間隔 124.050／124.143 ms，checkpoint 恢復觀察時間
4144.912 ms，原 Session／NAS 身分保留，後續 Session 釋放通過、outbox／journal 0。
此項是正常 Pod 更新；CHF 中斷期間的新用量保存與接手另行驗收。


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
