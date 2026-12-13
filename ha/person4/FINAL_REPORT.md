# free5GC 第 4 人實驗報告

2026-12-12 · DB、Kubernetes、Helm、UERANSIM、故障注入與整合驗證

**可確認的成果**為三成員 MongoDB 在 Docker 隔離環境下五次換主及讀寫恢復、一次 kind 次要網路驗證，以及兩套十個 NF 的建置和 Helm 渲染。當日未取得 Kubernetes 上的完整 UE 故障數據，無法判定整套 HA 相較原版改善多少。

## 驗收矩陣

| 工作 | 目前狀態 | 可查證範圍 |
|---|---|---|
| 1. 全新 Ubuntu VM | 受阻，未驗收 | 使用既有 Ubuntu 22.04 VM。無 /dev/kvm 或另行提供的空白主機。建立兩個先後獨立的 kind 測試節點，第一個經重試通過次要網路驗證。 |
| 2. 一鍵部署及整合 | 已實作，實跑受阻 | accept 兩次在前置檢查退出。手動逐階段已完成建置與模板，第二個叢集網路未就緒。當日十階段整合與五輪 demo 未跑。 |
| 3. Pod 故障及恢復 | 工具已實作，0/4 實測 | AMF、SMF、UPF、relay 皆未注入。網路測試只重建探測 Pod，不能計為 NF 測試。 |
| 4. MongoDB 五輪 | Docker 5/5，Kubernetes + UE 0/5 | 證實 majority 寫入、讀回及原成員復原。實際 UE 連線與故障期間新註冊待驗。 |
| 5. 完整原版與 HA | 建置完成，正式 0/60 | 原版及 HA 各十個 NF 已編譯、14 個映像已核對，兩種 Helm 模板已渲染。首輪 12 組未執行，沒有可引用的 A/B 效果量。 |
| 6. 報告及統計 | 現有資料已交付 | [彙總](results/REPORT.md)、[狀態](results/status.json)、[DB 逐輪 CSV](results/db-rounds.csv)、[A/B 計畫](AB_PLAN_5_ROUNDS.csv)。沒有實測的指標留空。 |

## MongoDB 實驗

以獨立 Docker internal network 啟動三個 MongoDB 4.4 資料成員，沿用專題固定映像。第一次嘗試建立 journal 時出現 No space left on device，在選主實驗前停止，見[初始化失敗](evidence/docker-db-01/db-only.json)。第二次改用工作區磁碟的獨立資料目錄，使用同一個 replica set 連續做五輪。每輪先確認一主二從及至少三次成功寫入，暫停 primary 容器，在其仍被暫停時由其餘成員完成選主、journal + majority 寫入及 majority 讀回，再恢復原成員與三成員健康狀態。

| 輪次 | primary 變化 | 寫入恢復 s | 讀回完成 s |
|---|---|---:|---:|
| 1 | db → db2 | 23.351 | 23.352 |
| 2 | db2 → db3 | 10.625 | 10.626 |
| 3 | db3 → db | 23.129 | 23.131 |
| 4 | db → db2 | 21.186 | 21.186 |
| 5 | db2 → db3 | 21.029 | 21.029 |
| 最小值 | | 10.625 | 10.626 |
| 中位數 | | 21.186 | 21.186 |
| 最大值 | | 23.351 | 23.352 |

![五輪讀寫恢復時間](results/db.svg)

[原始紀錄](evidence/docker-db-02/db-only.json)包含失敗 probe、寫入完成時間、讀回時間、primary 名稱與前後健康狀態。計時從呼叫 pause 前到同一個 Mongo client 觀察到新 primary 的成功操作，包含驅動重試、逾時與排程影響。寫入時間取自有通過讀回驗證的操作。資料時間戳解析度為毫秒，表中的兩個時間有時相同。這五輪沒有 UE，也沒有獨立的排程監測，不能推論故障期間服務無中斷或跨主機可用性。

## 部署證據與失敗原因

- [環境及版本](evidence/environment.json)記錄 Ubuntu 22.04、kernel 6.8.0-149-generic、gtp5g 0.9.5、Go 1.26.2、kind 0.31.0、Kubernetes 1.35.0、Helm 4.3.3，以及原版與 HA 的 NF SHA、binary SHA-256、網路位址、values 與渲染雜湊。原版 [官方 commit](https://github.com/free5gc/free5gc/commit/780b3f35373c8d68853a1fda6b14a58ec88bb46e) 的十個原始 NF 皆未修改，見[建置清單](evidence/official-build.json)。HA 模板為初始單 UE 17 個 workload，原版為雙 UE 15 個 workload。正式 A/B 會在 HA 另外加 UE2。
- 第一次節點 Multus 初次逾時，重試後 [固定 IP、互通、重複租約拒絕及替換後互通](evidence/network-retry.json)全部為真。Docker 儲存區當時無一般可用空間。回收專題測試節點後，改把第二個節點的 /var 與 /opt/cndifp 掛到工作區磁碟。第二次首次套用網路時 kubeconfig 尚未完成，等待 kind Ready 後重試，仍因 [Multus 與 kube-proxy 錯誤](evidence/network-failure.json)無法進入 NF 部署。
- 兩套 kind 共用 VM，inotify 上限為 128。第二次記錄時 Multus 重啟 53 次，kube-proxy 重啟 78 次。升高限制後能否排除此現象未經實驗驗證。本機 sudo 需要密碼，未變更系統參數。[一鍵預檢](evidence/accept-02/deployment/fresh.json)另量到 Docker 儲存區只剩 79,523,840 bytes。沒有清理或重置既有實驗。兩個本次專用測試叢集已回收。
- [運行映像清單核對](evidence/archive.json)包含匯出檔的 SHA-256，尚未在第二台主機執行 docker load。映像與現場資料未放入 Git。
- [第 4 人 24 項測試](evidence/person4-tests.txt)和[原專案 154 項測試](evidence/project-tests.txt)通過。這些是工具檢查。見[審查紀錄](REVIEW.md)及[重現步驟](README.md)。

## 待完成的比較與限制

五輪各含 AMF、SMF、UPF，兩種架構及無故障／容器 SIGKILL 兩種條件。首輪 12 組完整且 control 合格後才續跑，正式共 30 次故障及 30 組 control。每次使用新部署與兩個合成 UE，各送 300 個間隔 100 ms 的探測封包。保留真實故障造成的未恢復，首尾缺回覆時不填最大有界間隔。整 Pod 採 Kubernetes 正常刪除，端點可達、原 Session 與後續控制操作需分開判定。原版用單 DB、直接 N2，HA 用三成員 DB、N2 relay 及主備 NF，版本差異也會影響結果。比較範圍是十個核心 NF 與共用實驗周邊，不能把全部差異歸因於 checkpoint。

2026-12-08 的 [十階段整合含 UPF 擴容排空](../lab/results/k8s-school-v6-integrated-first-20261208.json)、[N2 分割](../lab/results/k8s-n2-partition-repeat-20261208.json)、[N4 分割](../lab/results/k8s-n4-partition-repeat-20261208.json) 的歷史結果均為通過。當日[逐 NF 原版比較](../BASELINE_COMPARISON.md)與[主備程序展示](../SCHOOL_REPORT.md)分別有其實驗條件，未合併到本次統計。原 relay 的同 Pod socket 持有者無法在整 Pod 消失時保留原 FD。單 VM 本機鎖、程序接手和同機 MongoDB 三成員也無法證明跨節點容錯。
