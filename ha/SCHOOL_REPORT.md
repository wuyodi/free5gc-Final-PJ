# free5GC Active／Backup 學校專題報告

## 目的與驗收方法

在一台 VM 內實作 free5GC 各 NF 的 active／backup，檢查 owner 程序退出後，
原 UE／PDU Session、UE IP、NAS 計數及後續控制操作能否保留。
Kubernetes 重啟成功本身不算驗收成功；流量、狀態身分與後續 Session 操作必須一起檢查。

測試環境為單 VM、單 kind 節點、UERANSIM gNB 與兩個 UE、MongoDB 三成員 Replica Set。
此部署共用 VM 與 kernel，沒有跨主機故障隔離。SMF checkpoint 格式為 v6。

## 架構與實作

```mermaid
flowchart LR
  U[兩個 UE] --> G[UERANSIM gNB]
  G -- N2 SCTP --> R[relay active／backup]
  R --> A[AMF active／backup]
  A -- SBI --> S[SMF active／backup]
  S -- N4 PFCP --> P[UPF active／backup]
  G -- N3 GTP-U --> P
  P -- N6 --> D[資料網路]
  A --> M[MongoDB 三成員]
  S --> C[CHF 單程序]
```

每組主備共用固定端點、Pod 網路空間與本機狀態；以本機鎖保證單一 owner。
AMF 保存 UE／NAS 狀態，SMF 保存 Session 與 UPF 拓樸。交易未完成或 checkpoint
無法確認時拒絕接手，避免使用不確定的狀態；這仍會限制任意時刻故障的可用性。
UPF standby 取得所有權後啟動，SMF 依保存的 Session 重建轉送規則。

N2 relay 讓待命程序持有原 SCTP socket 的檔案描述符，透過 Unix socket 傳遞與確認，
在 relay owner 故障時保留原 association。AMF backend 故障則保留 gNB 端連線，
重建 backend。這依賴同 Pod 的另一個 socket 持有人存活，目前只驗證一個 gNB；
不代表整個 Pod／VM 消失後仍能保存 SCTP association。

## 已完成的整合驗收

[全新部署](lab/results/k8s-school-default-v6-deploy-first-20261208.json)從空白 NF／DB
狀態啟動，三副本初始化、NG Setup、UE 註冊、Session 建立與 5/5 ping 通過。
[十階段整合](lab/results/k8s-school-v6-integrated-first-20261208.json)包括 UPF、AMF、
SMF 故障、Session 釋放、DB 選主、雙 UE、UPF 擴容／排空、relay 正反接手與 AMF
backend 故障，全部通過。舊資料已封存，這次重建是計畫性維護，不算 HA 接手。

UPF 故障測試收到 299/300，最大回覆間隔 203.271 ms；AMF／SMF 單 UE 探測均全收。
DB 多數寫入恢復 23.489 秒，有明顯中斷。UPF 擴容讓新 Session 使用新 UPF，排空須
等待舊 Session 主動釋放；不宣稱既有 Session 的無縫遷移。

## 五輪重複驗收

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

每輪使用相同工具與版本，依序 AMF／SMF SIGTERM、UPF SIGKILL、relay SIGKILL；
每個 NF 的兩 UE 各送 300 次探測，間隔 100 ms，並驗證後續 Session 操作。
刻意釋放／重建 UE2 用於控制面檢查，與故障期間的非預期 Session 重建分開計算。
任一階段失敗就停止後續故障。未完成的輪次不計為通過；本次五輪皆完成。

最大回覆間隔受探測週期、VM 排程與網路影響，不等於精確 failover latency。
五輪同 VM 的觀察成功率不代表正式可靠度或容量上限；本組重複驗收不包含 DB 選主，
DB 數字來自前述整合測試。AMF／SMF 此組是正常交接，不能替代任意時刻 SIGKILL 測試。

## 原版對照補充

[逐 NF 官方原版／HA 比較](BASELINE_COMPARISON.md)已完成，共 12 組 control／fault。
原版 AMF 雖無丟包，後續 Session 操作失敗；HA 正常。原版 SMF 故障各 20/300，
HA 各 300/300。UPF 原版與 HA 分別各 296/300、299/300，最差回覆間隔 520.971、
205.528 ms；兩組共用 HA SMF 規則恢復。這是逐目標比較，非整套 pristine upstream，
每個條件只做一輪；不要與前述五輪 HA 展示混成五輪 A/B。

## 提案對照與限制

| 項目 | 證據與範圍 |
|---|---|
| A：擴容 | UPF 新 Session 分配已驗證；AMF／SMF 尚無負載分片 |
| B：多 UE | 雙 UE 功能及歷史多 UE 測試；不是容量承諾 |
| C：SBI 路由 | 自訂固定端點／單 owner；未完成標準 SBI Binding |
| D：縮容 | UPF 排空後移除；不是成組 Session 遷移 |
| E：故障恢復 | 指定程序故障／正常交接已驗證；dirty 交易仍可能拒絕接手 |
| F：網路與 DB | 歷史 N2／N4 網路測試與本次 DB 選主；不是跨主機容錯 |

標準 NF Set、多 TNLA、SBI Binding、成組轉移、AMF／SMF 分片、整套原版架構的多輪
比較與正式上游 PR 仍有缺口。既有同 binary 的 HA 開／關比較只是一輪對照，不是
未修改 upstream 的公平比較。CHF 自身重啟與完整帳務一致性沒有 HA 保證。
完整追蹤見 [PLAN](PLAN.md)，歷史失敗與量測見 [RESULTS](RESULTS.md)。

## 展示版本與操作

[版本清單](lab/results/school-v6-delivery-manifest-20261208.json)記錄 116 個部署／設定／
測試檔案的 SHA-256，以及五個主要 binary 與 runtime image ID。原始碼工作區有未部署
研究修改，應使用已驗證的 binary，不能只靠 Git commit 宣稱可重建完全相同版本。
不要以舊 SMF binary 讀取 v6 checkpoint。此清單是本機交付版本識別，並非完整 VM 映像。

在目前雙 UE／UPF2 環境，從 `free5gc-Final-PJ` 執行：

```bash
python3 ha/k8s/demo.py --output-dir ha/lab/results/my-school-demo
```

輸出路徑必須不存在；需有 Docker／Kubernetes 存取權。工具會真的終止 owner，
應在本專題實驗環境執行。先說明架構，再執行測試，最後展示 `summary.json` 與各階段
流量／身分檢查。若失敗，保留結果及狀態，先診斷；不要刪除 dirty 或改 checksum。
空白環境的部署與十階段驗收指令見 [CURRENT](CURRENT.md#可重跑的部署與驗收)。


[五輪後獨立收尾](lab/results/k8s-school-five-rounds-v6-postflight-20261208.json)通過：
AMF ready、SMF v6、兩 Session、SDM [1,1]、雙 UE 各 5/5；pending／outbox／journal
與 CHF 殘留規則皆 0，binary／values 一致。最新 owner 為 AMF active、SMF／UPF2／relay
backup。版本清單 116 檔案於五輪後再校驗一致；新增統計工具 2 項測試、既有 demo
3 項測試均通過。未修改或重新部署 NF binary。
