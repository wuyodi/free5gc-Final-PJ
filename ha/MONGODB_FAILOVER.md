# MongoDB 寫入恢復實驗

在單 VM 的 free5GC 整合環境中，暫停原 Primary 後，E5 寫入恢復時間中位數從 **23.589 秒降至 3.592 秒**。完整調校組 8 輪均在 5 秒內恢復。這是 MongoDB 4.4.30 的實驗設定，保留三個投票資料成員、原本的 NF 連線 URI 與多數寫入要求。

## 設定

| 位置 | 參數 | 原設定 | 調校後 |
|---|---|---:|---:|
| 副本集 | `electionTimeoutMillis` | 10000 | 2500 |
| 副本集 | `catchUpTimeoutMillis` | -1 | 500 |
| 副本集 | `heartbeatIntervalMillis` | 2000 | 500 |
| 副本集 | `heartbeatTimeoutSecs` | 10 | 10 |
| 每個 mongod | `oplogNetworkTimeoutBufferSeconds` | 5 | 1 |
| 每個 mongod | `oplogFetcherSteadyStateMaxFetcherRestarts` | 1 | 0 |

新部署由 [Compose 覆寫檔](lab/db-replica.yaml) 提供三個成員的啟動參數。[Kubernetes 準備程式](k8s/prepare.py) 從 Compose 產生工作負載，請重新產生部署檔。[初始化程式](lab/db_replica.py) 只在首次執行 `rs.initiate` 時指定副本集設定。重跑 `init` 會保留既有設定。

### 既有實驗副本集

1. 先用 `rs.conf()` 記錄原設定，用 `rs.status()` 確認三個成員健康。保留各成員原本的資料目錄。
2. 套用上表兩個 mongod 啟動參數，從 Secondary 開始逐一重建容器，最後處理 Primary。每次等三個成員都健康、恰有一個 Primary 再繼續。逐一在各成員的 mongo shell 執行下列指令，確認值分別為 1、0。

```js
db.adminCommand({
  getParameter: 1,
  oplogNetworkTimeoutBufferSeconds: 1,
  oplogFetcherSteadyStateMaxFetcherRestarts: 1
})
```

3. 連到目前的 Primary，在 mongo shell 更新副本集。使用正常的多數決重設流程，保留其他設定。

```js
var cfg = rs.conf()
assert.eq(cfg._id, "cndifp")
assert.eq(cfg.members.map(function (m) { return m.host }).sort(),
          ["db:27017", "db2:27017", "db3:27017"])
cfg.settings.electionTimeoutMillis = 2500
cfg.settings.catchUpTimeoutMillis = 500
cfg.settings.heartbeatIntervalMillis = 500
cfg.settings.heartbeatTimeoutSecs = 10
assert.commandWorked(rs.reconfig(cfg))
```

4. 在三個成員上核對 `rs.conf().settings`、`rs.status()` 與啟動參數。還原時先在 Primary 讀取最新的 `rs.conf()`，將上述四個欄位改回記錄值並提交，再逐一還原各成員的啟動參數。

## E5 整合測試結果

2026-12-13，以 PR #5 合併點 `ed84070` 為基準，在同一 VM 的單節點 kind 叢集測試。使用 tmpfs 儲存資料。從發出暫停指令起算，到 [E5 探測器](lab/db_failover.py) 在新 Primary 完成多數寫入及讀回檢查。保留 `w: "majority"`、`j: true`、5 秒寫入等待上限及原 shell 逾時設定。舊主在服務檢查期間保持暫停。

| 組別 | 5 秒內 | 選舉開始中位秒數 | 多數可寫中位秒數 | E5 中位秒數 | E5 最慢秒數 |
|---|---:|---:|---:|---:|---:|
| K00 原設定 | 0/2 | 10.959 | 17.585 | 23.589 | 23.631 |
| K01 僅改副本集，選舉 3 秒 | 2/2 | 3.217 | 3.727 | 3.729 | 3.750 |
| K02、K03 完整調校 | 8/8 | 2.636 | 3.539 | 3.592 | 4.361 |
| K04 選舉 2.5 秒，還原兩個 oplog 參數 | 1/5 | 2.582 | 13.587 | 13.589 | 23.509 |

完整調校組的原始 E5 秒數依序為 3.333、3.454、3.607、3.577、3.746、3.492、4.361、3.646。8 輪均通過既有 UE 的 ping 及同一訂戶重建 UE Pod 後的 Session 與 ping 檢查。恢復三成員後，兩支探測器已確認的 840 個 ID 均可查到。UE 檢查時間另計。

K04 首輪約 3 秒進入新任期，倖存的 Secondary 在 10.121 秒重建 oplog cursor，17.296 秒才更換同步來源。多數提交等到 17.504 秒，E5 在 23.509 秒通過。各組注入時點有差異，不能單獨推算每個 oplog 參數的貢獻。

更頻繁的心跳增加背景工作，較短的選舉逾時提高短暫延遲造成誤切的風險，限制追趕時間也減少落後節點補齊資料的餘裕。部分參數屬於此版 MongoDB 的內部設定。實驗僅涵蓋程序暫停，未測整台 VM 失效、跨機網路分割或斷電耐久性。
