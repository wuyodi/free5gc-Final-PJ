# Person 4 — 實驗結果

實際讀取 0 份 NF 探測結果；預計 A/B 60 組。

**完整 A/B 驗收：尚未完成**

- Missing or duplicate planned cases: 60

## NF 結果

![實測丟包率](packet-loss.svg)

| NF | Fault | Variant | 完成/嘗試 | 服務通過 | 端點通過 | 收/送 | 丟包率 % | 未恢復樣本 | 有界最大回覆間隔 ms |
|---|---|---|---|---|---|---|---|---|---|

## DB 選主

![DB](db.svg)

Docker only 未包含 UE 與 Kubernetes。下表為 majority 寫入時間，讀回另見 db.csv。

| 來源 | 通過/預定 | 最小 ms | 中位 ms | 最大 ms |
|---|---|---|---|---|
| Docker only docker-db-01/db-only.json | 0/5 | — | — | — |
| Docker only docker-db-02/db-only.json | 5/5 | 10625.04 | 21186.111 | 23351.134 |

## 部署紀錄

- accept-01/deployment/fresh.json — Two kind clusters exhausted inotify at 128 on the lab VM; raise the instance limit or use a separate VM
- accept-02/deployment/fresh.json — Two kind clusters exhausted inotify at 128 on the lab VM; raise the instance limit or use a separate VM | Only 79523840 bytes free on Docker storage; allow space for the node, image imports, binaries and three databases

## 解讀限制

未恢復樣本的 gap 留空，不以故障前回覆冒充恢復。
有界回覆間隔不是精確協定 failover latency；成功率分母為已完成測試，未完成測試另外揭露。
整套 A/B 比較涵蓋十個 NF binary、DB 拓樸及 N2 relay 的差異；不能歸因於單一機制。
未執行試驗不能填成 0 或通過。
