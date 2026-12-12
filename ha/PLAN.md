# 全案驗收追蹤

使用者已補充這是學校專題。優先完成可展示的單 VM active／backup、提案需求對照、
實驗結果與重跑文件；kernel 計費研究候選另存，不把未部署修改混入主展示。
原提案缺口仍如下表明列，不等同全部驗收完成。展示入口見 [CURRENT](CURRENT.md)。

以 free5GC_HA_Proposal_v5.pdf 為需求來源，實作採單 VM、逐 NF active/backup。
文件中的規範方向不代表現有程式已符合規範；不能用容器重啟代替 Session 接手。

| 工作 | 狀態 | 完成證據／下一個門檻 |
|---|---|---|
| 原始 baseline 與整合環境 | 已有 | `README.md`、`lab/`；持續保留失敗紀錄 |
| AMF 穩定 Session 接手 | 限定範圍通過 | IP/COUNT/ref 保留、無重註冊；23:16 後三組 control/failover 全通過 |
| AMF 釋放等待區間接手 | 限定範圍通過 | 已處理回覆遺失／尚未處理兩種故障，SMF 恰執行一次 |
| 多 UE AMF／SMF 接手 | 兩 UE 限定範圍通過 | `multi-ue-third-20261208.json`；兩 UE 在 AMF 與 SMF 接手時各 300/300 ping，reference／COUNT／IP 保留；接手後釋放 UE2 不影響 UE1 |
| AMF／SMF 計畫性關閉 | 雙 UE 正常接手通過 | `k8s-planned-third-20261208.json` 與獨立 postflight；修正 AMF 關閉撤銷 RAN readiness、SMF 關閉釋放全部 Session。兩 NF exit code 0、兩 UE 各 300/300 ping；`k8s-standby-first-20261208.json` 另證明待命退出不影響 owner／Session。正常 Pod 替換已由 `k8s-pod-first-20261208.json` 通過；主備副本縮成單容器再恢復已由 `k8s-nf-scale-first-20261208.json` 通過；非跨邏輯 NF Session 遷移 |
| AMF stable idle 接手 | 雙 UE 正反兩輪通過 | `k8s-idle-takeover-third-20261208.json`、`k8s-idle-takeover-reverse-20261208.json` 及 postflight；期限／COUNT／原 Session 保留、一次 Service Request 喚醒，UE1 各 300/300 ping。反向喚醒 10 發 9 收；下行 paging 亦已正反通過，實際自然到期另已限定驗收 |
| SMF stable idle 接手 | 正反兩輪通過 | `k8s-smf-idle-first-20261208.json`、`k8s-smf-idle-reverse-20261208.json`；保留完整 Session/PFCP 狀態，UE1 300/300，UE2 一次 Service Request 喚醒及後續操作成功 |
| 下行 paging 接手 | AMF／SMF 正反兩輪通過 | `k8s-paging-{amf,smf}-{first,reverse}-20261208.json`；UE1 均 300/300，UE2 由 DN 下行觸發一次 Service Request，無重新註冊／認證／Session 建立；喚醒 10 發 9 收。AMF 反向與 SMF 兩輪另驗證喚醒後 IP／TEID／計費 reference 保留及 DN 5/5 |
| AMF idle 計時器自然到期 | 單輪限定驗收通過 | `k8s-timer-expiry-second-20261208.json`；T3512=30、兩個 270 秒階段各切換 AMF，保留期限／COUNT／refs，UE2 及 SMF Session 到期移除；UE1 5600/5600。使用真實時間與原 240 秒 margin；未涵蓋故障恰與 callback 重疊或清理 SBI 失敗 |
| AMF 其他交易、idle、handover／大量 UE | 未完成 | idle baseline 已通過 Service Request、原 Session 保留；已整合並部署 AMF v4 idle checkpoint、計時器期限、SMF 停用確認及穩定 idle Session 保存；race 通過。修正 relay stream 上限配置，`k8s-idle-takeover-third-20261208.json` 通過穩定 idle UE2 的 AMF 接手與 Service Request；SMF idle 接手已另行正反驗收；下行 paging 控制組及 AMF／SMF 正反接手皆通過，實際自然到期已驗收；故障恰與到期重疊仍未實測。periodic registration 的 connected／deactivated 邊界已以 v5 修正並驗收（`k8s-periodic-third-20261208.json`）；喚醒 10 發 9 收、隨後雙向各 5/5、UE1 600/600；其他交易與容量仍待驗收 |
| MongoDB Replica Set | 單 VM 主節點故障通過 | 新環境重測 majority 寫入、既有 UE 與新 UE 均通過，無秒級停頓；觀測寫入恢復 11.136 秒，不是無中斷資料庫 |
| SMF 狀態持久化及接手 | 限定穩定 Session 原型通過 | 已保存 graph、配置器、訂閱與計費 reference／序號；正向及 policy 修改後反向接手均 300/300 ping；釋放、CHF 終止、新舊 Session 資源不重複及 PCC/N4 修改通過。未完成交易及完整計費一致性未涵蓋；指定穩定雙 UE 的 SMF＋warm UPF 故障正反兩輪約 208–210 ms；冷啟動曾未達 1 秒 |
| AMF／SMF／UPF／DB 共用整合環境 | 單 VM 依序故障通過 | `integrated-takeover-second-20261208.json`；UPF 回覆間隔 520.546 ms，AMF／SMF 各 300/300 ping，DB 寫入恢復約 11.112 秒，既有及新 UE 連線通過 |
| UPF 規則恢復 | 限定範圍四次通過 | 觀測回覆間隔 419–634ms；第四次加入首尾 probe 必須回覆的判定；仍限 SMF 存活、穩定規則及明確啟動 UPF，線上配額與 offline usage gap 未恢復 |
| UPF 擴容與排空 | 兩 UE 限定範圍通過 | `upf-scale-third-20261208.json` 及獨立 postflight；新 UPF 分擔 UE2，舊 UPF 保留 UE1 至主動釋放；兩次 SMF 接手各 UE 均 300/300 ping，保存拓樸及 drain 狀態，刪除後舊 UPF 維持停止 |
| AMF／SMF 水平分片 | 未涵蓋 | 目前採單一 active／backup owner；增加待命副本不算分擔 Session 負載 |
| Kubernetes／Helm | 全新預設部署與十階段跨 NF 驗收通過 | `k8s-relay-default-deploy-first-20261208.json`、`k8s-relay-default-integrated-first-20261208.json` 與獨立 postflight；包括 relay 正反／AMF backend、雙 UE、UPF 排空與 DB。限單 VM 依序程序故障，不代表任意 Pod／節點失效 |
| Checkpoint 拒絕啟動 | 八個實際 binary 案例通過 | `k8s-checkpoint-refusal-second-20261208.json`；AMF／SMF missing、dirty、malformed、checksum 均拒絕。修正 AMF 遺失 checkpoint 被當作空白啟動的缺口；唯讀啟動及交易 dirty／commit 寫入失敗已有指定情境測試；AMF＋SMF 及 SMF＋UPF 已有指定組合驗收；任意未完成交易組合仍未涵蓋 |
| AMF＋SMF 近同時故障 | 雙 UE 正反兩輪通過 | `k8s-paired-first-20261208.json`、`k8s-paired-reverse-20261208.json`，命令跨度 73.308／78.359 ms，所有探測 300/300；SMF＋UPF 第二輪通過（`k8s-paired-upf-second-20261208.json`），雙 UE 回覆間隔約 514 ms；第一輪失敗及 NodeID 修正保留記錄 |
| 重複 SMF＋UPF 故障 | warm UPF 修正版正反兩輪低於 1 秒；冷啟動曾失敗 | `k8s-paired-upf-wait-20261208.json`；SMF 保留 owner 等待 UPF，兩 Session 恢復、備機不重啟；原最大回覆間隔約 26.575 秒；將 kubelet 退避上限設為 1 秒後，首輪約 934.5 ms、立即反向重測約 1769.4 ms（`k8s-paired-upf-backoff-repeat-20261208.json`），仍未全數達 1 秒 |
| N2／N4 短暫網路中斷 | 各兩輪限定驗收通過 | `k8s-n2-partition-{first,repeat}-20261208.json`、`k8s-n4-partition-{first,repeat}-20261208.json`；N2 保留原 SCTP socket、N4 恢復 PFCP；均確認規則清除 |
| N3／N6 資料流中斷 | 各一輪限定驗收通過 | `k8s-n3-partition-first-20261208.json`、`k8s-n6-partition-first-20261208.json`；阻擋三秒後原 Session 恢復，後續釋放／建立正常；不是 NF 接手延遲或外部 DN 故障驗收 |
| N2 relay 程序／socket 故障 | EINTR 修正版雙向完整實測通過 | `k8s-relay-eintr-takeover-{first,reverse}-20261208.json`；兩 UE 各 300/300、原 socket／Session／COUNT 保留、接手後釋放／建立通過；AMF backend 故障亦通過；新的 pair 已交接待命者。只涵蓋同 Pod 程序接手 |
| 多節點／宿主故障 | 環境尚缺 | 目前只有單 VM，不能產生實體故障域驗收證據 |
| 文件與上游貢獻 | 進行中 | 結果、版本與重跑步驟；未發送上游 PR |

先完成可重現的功能與故障驗證，再擴大部署範圍。失敗、未執行和通過分別記錄；
UPF 1 秒目標必須實測，不能以探測輪詢時間或程序啟動時間替代。

SMF checkpoint 已依下列相依關係實作每條 Session 單 UPF／single-hop 的穩定 Session 版本；
v2 可保存多個 UPF 的動態拓樸及 draining 狀態。
未完成交易、完整計費一致性與更廣泛拓樸仍需擴充，不能直接把 `SMContext` 做 JSON dump：

1. `DataPathNode`／`GTPTunnel` 存在雙向參照，PCC rules、PFCP rules 和 tunnel 共用物件；
   checkpoint 要以 ID 重建同一份物件，不能各自反序列化成互不連動的副本。
2. 保存並還原私有的 QoS 映射、UE 訂閱計數、SEID／TEID／rule ID 配置狀態、UPF UUID、
   charging reference；mutex、logger、timer callback 則重新建立，未支援的交易階段拒絕接手。
3. 所有 SBI、PFCP report、association failure、timer 及非同步 callback 的修改都必須納入
   dirty／commit 邊界，避免用舊 checkpoint 重播已發送的外部操作。
4. 必須在啟動 listener／NRF 註冊前完成單一 owner 與完整 restore。現有 go-upf 收到
   Association Setup 會清掉舊 Session，不能沿用一般 SMF 啟動流程；需核對 UPF recovery
   epoch 後延續 association，或明確走規則恢復。不能只固定 SMF recovery timestamp。
5. 驗收需包含原 Session 修改／釋放、新 Session 配置無重複、重複 SIGKILL、兩個 owner
   競爭、checkpoint 損壞、寫入失敗、未完成交易及 UPF 同時失效。

2026-12-08 最新 SMF 結果見 README 尾段及 `lab/results/smf-*-20261208.json`。
多 Session 釋放後的 AMF readiness 已修復：要求 NAS／N2 釋放完成均被 SMF 接受，
再收到 RELEASED 通知並移除 Context，才重新檢查剩餘 Session。未完成釋放仍拒絕 checkpoint。
`core-takeover-first-20261208.json` 通過第二條 Session 建立／釋放，以及後續依序 AMF、SMF
接手（各 300/300 ping）。這不是同時故障驗收，也未涵蓋多 UE 或任意交錯的未完成交易。
Replica Set、SMF 主備與 UPF 恢復已在同一環境通過依序故障驗收。
第一輪整合測試找到 RELEASED callback 早於最後 SBI 回應的順序競爭；已修復並保留失敗紀錄。
另補強 UPF 全部規則恢復前的 SMF dirty 邊界，避免新 epoch 與舊規則被當成可接手狀態。
兩 UE 接手及後續 Session 操作已通過；修正 SBI middleware 原本錯將單 UE 操作撤銷全部
UE readiness 的範圍問題。未知路徑仍採保守行為，詳細證據及失敗紀錄見 README 尾段。
UPF 擴縮第三輪及獨立收尾檢查已通過；已建立獨立 kind 單節點叢集及專案內 kubectl／Helm。
`ansible-helm/install.yaml` 仍是原始安裝流程，沒有部署這套 HA 修改，不能算已驗收。
部署必須先保持下列已驗證前提，再加入 Kubernetes 故障注入：

1. AMF 主備共用持久化 state 與相同網路端點；SMF 亦同。單 VM 的 flock 只作本機
   fencing，不能以共享磁碟路徑宣稱跨節點 fencing。
2. 區分 NF container 故障與整個 Pod／端點故障。N2 relay 的 SCTP association 仍是
   單點；Kubernetes Service 不能保存已消失的 SCTP socket。
3. 先驗證實際 NF binary、設定、權限與持久化掛載，再執行既有兩 UE、UPF 恢復、
   DB 主節點故障及擴縮流程；不可用 Pod Ready 代替原 Session 接手。
4. 多節點 fencing、宿主故障及網路故障域隔離仍需額外主機；單 VM 報告保留這些限制。

2026-12-08 重複 warm UPF 組合故障仍未通過：第三輪暴露 SMF 訂閱計數洩漏，兩個 UE 各一條 Session 但各計數為二，clean checkpoint 無法還原。SMF 已暫停，原狀態封存；沒有修改 checkpoint／清除 dirty 繞過驗證。修正保存前計數驗證、UDM DELETE 404 的已不存在處理，以及其他清理失敗保留 counted context；三組 Go race 測試通過（`smf-sdm-regression-first-20261208.json`），尚待重建基線與實際驗收。歷史 UDM 回應未確認，不將 404 宣稱為已證實原因。

修正版與 fresh warm UPF 基線已部署，雙 UE UDM 重啟後兩次 Session 釋放／建立保持計數各一；實際 DELETE 為 204，未重現 404。`k8s-paired-upf-warm-sdm-first-20261208.json` 首輪 SMF＋UPF 同時故障通過，雙 UE 回覆間隔約 208 ms，原 Session 保留；反向重複驗收正在進行。原冷啟動／錯誤 checkpoint 的失敗證據仍保留。

`k8s-paired-upf-warm-sdm-reverse-20261208.json` 反向亦通過：最大回覆間隔 208.937／209.504 ms，各最多連續缺一個回覆，命令跨度 76.478 ms。兩輪皆原備機接手、保留原 Session、後續釋放／建立通過；修正版已更新 `bin/smf`。此證據僅適用單節點穩定 Session、AMF／relay 存活的容器故障，不能外推任意交易或實體故障域。

Periodic registration 已以真實 T3512=30 重現（`k8s-periodic-first-20261208.json`）：註冊完成但 UE 為 connected、原資料通道已停用，舊 readiness 拒絕此狀態。候選 checkpoint v5 明確保存停用確認，保留 v3/v4 支援範圍讀取；Registration Complete 完成後重算穩定邊界，未確認停用與舊 RAN active 通道仍拒絕。三組 AMF race 測試已通過，實際接手／資料喚醒驗收進行中。當前測試 T3512=30，還原必須用 `runtime/periodic-candidate-first/normal-values.json`（含新版 binary）；不可套回舊 binary 讀取 v5。

`k8s-periodic-third-20261208.json` 完整通過 periodic registration → connected/deactivated AMF 接手 → 原 Session 下行喚醒與上行恢復。喚醒 10 發 9 收，後續下行／上行各 5/5，UE1 600/600、最大回覆間隔 117.436 ms。原始 wake_packets 誤用帶時間戳 parser 的衍生欄位已標為無效，正確 sent/received/lost 另列；未宣稱喚醒低於 1 秒。還原一般 T3512=3600 正在執行，使用 `runtime/periodic-candidate-second/normal-values.json`。

`k8s-periodic-normal-restore-first-20261208.json` 已通過：T3512 恢復 3600、UE1 Session／COUNT 保留、UE1 300/300，兩 UE 各 5/5。驗收後已更新 `bin/amf-ha` 為第二候選修正版；目前仍為單 VM 原型，其他未完成規劃依 PLAN 繼續。

UPF 主備已納入 prepare/deploy 正式流程；57 個 Kubernetes 測試與真實 payload/Helm render 通過。獨立 UPF 故障工具已支援選取目前 owner，正反實測皆通過並恢復兩 UE；新預設全新部署及整輪擴縮後續已通過（`k8s-warm-default-deploy-first-20261208.json`、`k8s-warm-integrated-first-20261208.json`），render 與現場證據分開記錄。

新版預設 warm UPF 已從空白現場部署通過（`k8s-warm-default-deploy-first-20261208.json`），舊完整 state 封存於 kind node `/opt/cndifp/archive/warm-default-first/state`；整合驗收 `k8s-warm-integrated-first-20261208.json` 執行中。另補 UPF2 實際 owner 與跨 UPF lock inode 不同的檢查，58 個 Kubernetes 測試通過，避免兩個獨立 UPF 爭同一把鎖。

`k8s-warm-integrated-first-20261208.json` 七階段全數通過：warm UPF、AMF、SMF、後續釋放、DB 主節點故障、兩 UE、UPF 擴容／排空。UPF 最大觀測回覆間隔 210.035 ms、最多連續缺一個回覆；DB majority 寫入恢復 23883.688 ms；排程採樣最大間隔 52.251 ms。UPF 與 UPF2 實際鎖 inode 不同，兩組各自唯一 owner，兩次 SMF 接手保存拓樸與 drain 狀態。排空使用刻意 Session 釋放／重建，並非無縫 Session 遷移。最終基線為兩 UE 在 UPF2、原 UPF 已移除；後續故障工具須選 UPF2，不能假設仍有 upf-0。

獨立 `k8s-warm-integrated-postflight-20261208.json` 通過：AMF v5 ready、兩條 Session、訂閱計數各一、AMF／SMF／UPF2 唯一 owner、T3512=3600、舊 UPF 已移除、兩 UE 各 5/5。下一項為 N4 網路中斷驗收；`k8s-n4-preflight-first-20261208.json` 僅完成唯讀確認 UPF2 network namespace、IP 10.204.0.9 與 iptables 可用，尚未安裝封包過濾規則，不是網路故障驗收證據。

N4 定向網路中斷第一輪通過（`k8s-n4-partition-first-20261208.json`）：阻擋 SMF→UPF2 UDP/8805 十秒、1394 個封包；dirty 邊界被觀測、解除後原 Session 恢復、容器與 UPF epoch 未變、後續 Session 操作通過、規則確認移除。這是控制平面單向中斷，非 N3/N6／SCTP socket／實體網路故障域或同時 NF 故障驗收；重複驗收進行中。

`k8s-n4-partition-repeat-20261208.json` 重複驗收通過，實際阻擋 1372 個 PFCP 封包；兩 UE 各 300/300 回覆，最大回覆間隔 116.436／122.196 ms。dirty、恢復、原 Session 身分、後續操作與規則清理均再次通過。


N2 短暫網路中斷第一輪通過（`k8s-n2-partition-first-20261208.json`）：只在 AMF
network namespace 阻擋 relay 10.204.0.19 → AMF 10.204.0.18、SCTP destination
port 38412 三秒。工具等待規則安裝確認後發起 UE2 Session 釋放／建立，實際阻擋
6 個 SCTP 封包。AMF、relay、gNB 的 association ID、socket inode 與兩端位址／port
均保留；容器未替換、無初始註冊／認證／radio failure，UE1 300/300，最大回覆間隔
122.930 ms，兩 UE 最後各 5/5。操作耗時 8712.712 ms 包含 Session 操作及 5 次 ping，
不是純信令恢復時間。規則已清除。這證明存活 SCTP socket 的短暫網路中斷恢復，
不證明 relay 程序／Pod／socket 消失後的 SCTP HA，也不外推長時間斷線或實體故障域。

工具：`python3 ha/k8s/n2_partition.py --output ha/lab/results/k8s-n2-new.json`。
三個新增測試覆蓋 association identity 解析、未就緒不得注入、node-side 失敗時
刪除精確規則；與 N4 的三個測試一起通過。重複現場測試另列。

N2 重複驗收 `k8s-n2-partition-repeat-20261208.json` 通過：實際阻擋 7 個 SCTP 封包，原 association／容器保留，UE1 300/300，最大回覆間隔 121.221 ms，兩 UE 最後各 5/5，規則清除。含後續 ping 的操作耗時 9719.41 ms；仍不宣稱 relay 程序或 socket 消失後可接手。

獨立收尾 `k8s-data-network-postflight-first-20261208.json` 通過：AMF ready、兩條 Session、訂閱計數各一；AMF 與 UPF2 namespace 無殘留測試規則，AMF／SMF／UPF2 各有唯一 owner，SCTP association 數仍為 AMF 1／relay 2／gNB 1。下一個實作門檻為 relay 程序故障的處理，不能以本次存活 socket 的網路恢復宣稱 SCTP 完整 HA。


### Relay 程序故障：kernel 能力驗證（尚未部署）

`lab/results/sctp-socket-retention-first-20261208.json` 記錄新增 Go race 測試。
子程序實際在 stream 2 收送 NGAP，確認與保留者的 socket inode 相同；
驗證子程序被 SIGKILL 後，父程序在原 association 雙向收送並保留 stream 3，
不重新 Dial／Accept、兩端位址不變。連續三次與完整 relay 套件 race 測試通過。
測試位於 `amf-Final-PJ/internal/n2relay/socket_retention_test.go`。

這只證明 Linux 保留 FD 可承受其中一個持有程序死亡。正式 relay 尚未修改，
不能算 relay failover 通過。現有 sctp v1.2.0 的 `SCTPConn.Close()` 先執行
`shutdown(SHUT_RDWR)`，會影響所有 FD 副本；正常交接必須先停止 reader，
再只釋放本程序 FD，不能直接呼叫該 Close。

下一個實作門檻是讓獨立備援程序在 owner 故障前取得兩端 FD 與一致的
NG Setup／轉送狀態，再驗證唯一 reader、備機死亡／重建、owner 死亡及連續接手。
本輪僅使用 child 啟動時 FD 繼承，尚未驗證 SCM_RIGHTS。必須另處理已從 kernel
讀出但尚未完成轉送的訊息，不能盲目重送 protected NAS；也不能用新增一個
未受保護的 keeper，宣稱整個 relay 已消除單點。所有 FD 持有者／Pod namespace／
VM 同時消失，仍不在本機 FD 保留能處理的範圍。


Relay FD 交接元件已加入 `amf-Final-PJ/internal/n2relay/handoff_linux.go`。
`lab/results/sctp-handoff-first-20261208.json` 記錄三輪完整 relay race 測試通過：
Unix seqpacket／同 UID 的 SCM_RIGHTS 交接兩端 connected IPv4 SCTP FD 與
NG Setup request／response；接收時原子設定 CLOEXEC、驗證兩端不同 socket，
拒絕截斷／多餘或缺少 rights／錯誤 socket／錯誤 setup，失敗路徑無測得的 FD 洩漏。
獨立子程序在 exec 後建立兩端 SCTP、傳送 FD、實際雙向轉送，SIGKILL 後接收者
使用同兩端 association 繼續轉送；不是繼承 SCTP FD 的前一版測試。

元件尚未接入正式 relay。ACK／版本化狀態、唯一 reader fencing、備援重建、
未完成訊息與 backend reconnect 的狀態更新，以及實際雙 UE 接手仍待完成。
現場 binary／部署未變，不把 isolated transport 測試當作完整 SCTP HA。


Relay retained 轉送函式已加入（`amf-Final-PJ/internal/n2relay/retained_linux.go`）。
`lab/results/sctp-retained-forward-first-20261208.json` 記錄三輪完整 relay race 通過：
共享 inode 的 flock 排除第二個 owner，journal 綁定兩端 socket inode 與 NG Setup
內容；每次從 kernel 讀訊息前 dirty，成功轉送後 clean，單一 owner 也不得啟動
第二個 reader。錯誤 NGAP 保留 dirty，禁止原 owner 重入及備援重送。
跨程序測試已改用此轉送函式：原 owner 雙向傳輸、SIGKILL，備援取得 flock 後
使用 SCM_RIGHTS 取得的原 association 繼續雙向轉送並保留 stream。

此函式尚未接入 `cmd/n2relay`，現場部署仍使用既有 Relay。新函式目前遇 backend
斷線會保留 dirty 並退出，不能直接替換原本支援 AMF reconnect 的 Relay；必須先
完成 listener／standby ACK、備援重建、backend FD 與 journal identity 更新，
再進行真實雙 UE 驗收。未完成訊息仍採拒絕重送，並非任意交易無縫接手。


Standby ACK 元件已加入 `internal/n2relay/replicate_linux.go`，交接 wire 更新為 v2，
帶每次隨機 16-byte nonce。ACK 綁定該 nonce、兩端 socket identity 與 NG Setup；
同一組 socket 的舊 ACK 也無法確認新交接。錯誤 identity、過長 ACK、無回覆逾時、
零 nonce 與 ACK 寫入失敗均拒絕，失敗接收者只釋放 FD 副本。
`lab/results/sctp-standby-ack-first-20261208.json` 記錄三輪 relay race 通過，
跨程序 SIGKILL／flock 接手測試亦已包含 ACK。

另驗證原 holder 關閉後，以新 control channel 再次取得相同 socket pair；
這是副本重新取得測試，尚非自動程序重啟／發現。ACK 僅證明當下收到，不能代替
持續存活檢查。正式 command、listener 與 backend reconnect 尚未整合，現場未替換。


Retained backend 重連已實作於 `internal/n2relay/reconnect_linux.go`，共用既有
NG Setup 回覆一致性檢查及重試流程。僅明確 backend read EOF／connection reset
觸發重連；寫入結果不明及錯誤 NGAP 不重送。新 backend 必須先交給 standby、
收到 ACK，才更新 journal socket identity 並轉成 clean。重連失敗維持 dirty。

`lab/results/sctp-backend-reconnect-first-20261208.json`：三輪完整 relay race 通過，
涵蓋傳輸中 backend 斷線，以及開始轉送前已斷線；兩者均保留 front socket，恢復
雙向 stream 傳輸，新的 standby 副本在正常停止後可取得 owner。NG Setup 改變與
缺少 ACK 均維持舊 identity dirty。socket identity 改成不依賴連線存活狀態，
使新 owner 能觀測既有 socket 的 EOF；交接時仍要求 connected SCTP socket。

尚需 retained listener／初始 association、command 的主備 lifecycle 與備機自動
重新發現，然後才可替換現場及做雙 UE 故障驗收。本輪仍未部署；未完成交易不盲目重送。


Retained listener 與初始 association 流程加入 `internal/n2relay/listener_linux.go`。
`lab/results/sctp-listener-initial-first-20261208.json`：三輪 relay race 通過。
Accept4 取得 CLOEXEC FD，與 Close 同步避免 FD 被重用的競爭；監聽端關閉後
可重綁相同位址，已接受的 association 維持雙向傳輸，並可接受另一個新連線。
實測 library 的 listener shutdown 回 EOPNOTSUPP，但後續仍關閉兩個 FD；wrapper
只排除該錯誤，保留其他關閉錯誤。重綁並非跨程序完整故障驗收。

初始流程已實際走 NG Setup→backend 回覆→standby ACK→gNB 回覆→owner 轉送→
正常停止與備援取得 owner，保留 stream。錯誤首訊息／非零 setup stream 會拒絕
並關閉 front FD；缺 ACK 不回覆 gNB，journal 維持 dirty。
正式 main 的主備 lifecycle、control-channel discovery 與備機自動重建尚待整合，
現場 binary 仍未替換，完整雙 UE relay 故障驗收尚未完成。


正式 `cmd/n2relay` 已接入 `-ha-dir <private shared directory> -ha-slot a|b`。
每個 slot 為程序身分，透過本機 flock 選 owner；控制通道自動發現 standby、取得
ACK 並在 standby 重啟後重建副本。接手者可在原程序尚未重啟時先轉送既有流量。
此 HA 模式目前限單一 gNB association，符合現場一個 gNB／兩 UE 拓樸；未指定
HA 選項仍使用既有 Relay。不能把一個已結束的 association 當作可任意重新註冊的服務。

`lab/results/sctp-service-lifecycle-first-20261208.json`：含兩個獨立程序的完整 race
三輪通過。流程含 standby SIGKILL／重啟、owner 正反 SIGKILL 接手、每次副本重建，
以及接手後 backend 重連；全程使用原 front association 並保留雙向 stream。
主備端點設定不符會在 ACK 前拒絕。候選 binary 保存於
`ha/k8s/runtime/relay-retained-first/n2relay`，尚未替換現場 `bin/n2relay`。

目前 standby 不在時可延續既有轉送，但此時再遇 backend 中斷會 fail closed；
未涵蓋該組合故障。所有 FD 持有者或整個 Pod network namespace 消失仍無法保留
association。下一步為 Kubernetes 主備部署、實際兩 UE 的容器故障驗收及後續操作。


Relay 主備已實際部署：`k8s-relay-install-first-20261208.json` 通過，正常 deregister
兩 UE 後替換 relay／gNB／UE，核心 AMF／SMF／UPF2／DB Pod 保留；重新註冊後
兩 UE 各 5/5，AMF ready、兩 Session 在 UPF2。這是初次安裝，不是無重註冊接手。
`relay_ha_config.py`、`relay_install.py` 與 `relay_takeover.py` 已加入；71 個 K8s
工具測試通過。relay owner 以實際 service 與 association flock 檢查，不看 Running。

**`k8s-relay-takeover-first-20261208.json` 整輪失敗，不能列為通過。** 原 standby
接手、兩端 SCTP association／Pod／Session reference／NAS COUNT 保留，兩 UE
各 300/300，最大回覆間隔 116.845／120.223 ms，重啟的 standby 取得同兩個 socket。
但後續 UE2 釋放後建立新 Session 未收斂。診斷見
`k8s-relay-first-diagnosis-20261208.json`：CHF Init 等約十秒逾時，AMF 的 CreateSmContext
先逾時，SMF 延後的 N1N2 callback 因 AMF 已無該 SMContext 而回 404。CHF 同時有 FTP
回覆交錯錯誤；原 sendFile 的 NoOp 在 connMutex 外，需補同步及重現驗證。

另修正 relay 將 poll EINTR 誤判為 standby 死亡的分支，race 通過但尚未部署；
不能因此宣稱現場反覆重連已消失。現場仍是首候選 relay，owner 為 backup，
UE2 新 Session 尚未恢復；先處理 CHF 與恢復有效基線，再重跑正反故障驗收。


CHF FTP 同步缺口已重現並修正：`NFs/chf/internal/cgf/cgf_test.go` 使用真實 FTP
client 與本機 server，原程式在 connMutex 被持有時仍送出 NOOP，測試失敗；修正後
健康檢查／登入／STOR／LIST 共用同一把鎖，Login 拆成持鎖 helper，Terminate 也在
鎖內關閉並清除連線。CGF 三輪 race、charging 與 SBI processor race 全通過，見
`chf-ftp-serialization-first-20261208.json`。這證明同步缺口存在，不宣稱已恢復現場
所有逾時或計費一致性；既有 FTP I/O timeout 與失敗登入資源管理不在本輪修正範圍。

候選 CHF 與含 EINTR 修正的 relay binary 位於 `ha/k8s/runtime/chf-ftp-first/`，
尚未部署。`chf-cdr-preservation-first-20261208.json` 記錄現場兩份 CDR 已封存，
原檔複製前後與 tar 內容 SHA256 一致；沒有清除 cache、重啟 CHF 或更動計費紀錄。
封存並非恢復記憶體中的未完成操作。下一步為受控更新、恢復 UE2 的有效 Session，
再完成 relay 正反故障與跨 NF 驗收；現場仍未恢復雙 UE 完整驗收基線。


CHF 修正版已實際更新，見 `k8s-chf-ftp-update-first-20261208.json`：只替換 CHF Pod，
其他 NF／relay／UE Pod 保留。更新前再次封存兩份 CDR 並逐檔確認雜湊。
UE2 正常重試後恢復資料傳輸；由於舊 CHF 記憶體計費 cache 沒有恢復，隨後透過
正常協定依序釋放／重建 UE2 與 UE1，取得兩個新的 ChargingDataRef。
`k8s-chf-session-renewal-first-20261208.json` 通過，這是刻意 Session renewal，
不是計費狀態無縫接手，舊未完成操作仍保留限制與封存紀錄。

**完整 relay 接手重測 `k8s-relay-takeover-chf-fixed-first-20261208.json` 通過。**
此次 backup 容器被 SIGKILL，原 active 待命者取得 owner；原兩端 SCTP association、
Pod／Session／NAS COUNT 保留，兩 UE 各 300/300，最大回覆間隔 124.797／115.466 ms。
重啟者重新持有同兩端 socket；後續 UE2 釋放／建立亦通過，無自發重註冊或認證。
首輪 CHF 逾時失敗結果仍保留，不改寫成成功。

`k8s-chf-relay-postflight-first-20261208.json` 獨立收尾通過：AMF ready、兩 Session、
訂閱計數各一、計費 reference 非空；自 06:16:01 UTC 觀測到 CHF 42 次成功上傳，
沒有 CHF ERRO／5xx。已將這個實測 CHF binary 更新為 `bin/chf`，舊預設另存。
現場 relay 仍為首候選，EINTR 修正尚未部署；下一步受控更新 relay，再完成
正反方向與 AMF backend 故障的現場整合驗收。不能以此單輪涵蓋 Pod／VM 消失。


2026-12-08 relay EINTR 修正版部署與雙向驗收：
`k8s-relay-eintr-install-first-20261208.json` 通過；安裝時依協定解除雙 UE 註冊，
停止全部舊 socket holders 後封存整個 relay journal，再建立新 Pod／註冊基線。
這段屬計畫性維護，不算無重註冊接手。
`k8s-relay-eintr-takeover-first-20261208.json` 與
`k8s-relay-eintr-takeover-reverse-first-20261208.json` 均完整通過：
active→backup、backup→active，兩 UE 每輪各 300/300，最大回覆間隔
117.819／116.245 ms、117.890／114.262 ms。原 SCTP association、Session、
NAS COUNT 與 Pod 均保留，重啟待命者重新持有 socket，後續釋放／建立通過。
這僅證明同 Pod、同 network namespace、穩定交易邊界的程序故障；整 Pod／VM
失效或全部 socket holders 消失不在保護範圍。EINTR 修正已部署，但未以現場
訊號追蹤證明先前每次控制通道抖動都來自 EINTR。


AMF backend 整合 `k8s-relay-eintr-amf-backend-first-20261208.json` 通過：
AMF active→backup，原 gNB SCTP association 保留、AMF backend 已更換，
兩 relay 容器皆持有新的 socket pair；relay owner／Pod 未替換。
兩 UE 各 300/300，最大回覆間隔 124.110／120.632 ms，Session／NAS COUNT
保留且無額外註冊／認證，後續 UE2 釋放／建立成功。
可重跑 `python3 ha/k8s/relay_backend.py --output <新的結果路徑>`；
前提為乾淨雙 UE 基線、完整 relay 主備與待命 AMF，執行會終止目前 AMF owner。

已將驗證 binary 提升為 `bin/n2relay`，舊版保留於私人 runtime，見
`relay-default-promotion-first-20261208.json`。`prepare.py` 現在預設產生 relay
雙 slot／共享 journal，`deploy.py` 等待 HA listener，再於 NG Setup 後檢查真實
socket owner。73 項 Kubernetes 工具測試通過；`relay-default-first` 新 payload
的 hash、雙 slot 與 Helm render 已確認，尚未執行整套全新部署。
尚須完成新部署重跑及全案需求／限制對照；不能把本次三項實測宣稱為全案完成。


2026-12-08 全新預設部署重跑：
`k8s-relay-default-maintenance-first-20261208.json` 記錄雙 UE 正常解除註冊，
兩份 CDR 複製前後及 tar 內容雜湊一致；所有舊 Pod 停止後，完整 state 封存至
`/opt/cndifp/archive/relay-default-first/state`。這是計畫性重新建立環境，不是 HA 接手。
`k8s-relay-default-deploy-first-20261208.json` 通過新的空白環境部署：
relay／AMF／SMF／UPF 主備、三成員 DB、單 UE 註冊與 5/5 ping、AMF ready／SMF clean。
`relay-default-source-manifest-20261208.json` 記錄五個 source repository 與五個 binary
雜湊；工作目錄含未提交變更，不宣稱 pristine upstream。

`integrated.py` 現要求預設雙 slot relay，在原七階段後追加 relay 正反及 AMF backend
測試；缺少雙 slot 時在任何故障前拒絕。75 項 Kubernetes 工具測試通過。
目前整輪結果仍需待 `k8s-relay-default-integrated-first-20261208.json` 完整輸出後判定。
最新架構與操作入口在 `CURRENT.md`，已核對規範版本與實作差異在 `STANDARDS.md`。


**全新預設環境十階段驗收通過**：
`k8s-relay-default-integrated-first-20261208.json` 包含 UPF、AMF、SMF、release、
DB、multi_ue、scale、relay、relay_reverse、relay_amf_backend，均為 passed。
UPF 298/300，最大回覆間隔 307.604 ms、最大連續遺失 2；功能恢復與後續操作通過。
AMF／SMF 單 UE 各 300/300；relay 正反方向兩 UE 各 300/300，最大回覆間隔
124.497／118.196 ms、121.585／117.444 ms；backend 故障兩 UE 各 300/300，
116.696／117.864 ms，frontend 保留、新 backend pair 已傳給待命者。
資料庫 majority 寫入恢復 22765.534 ms，不是無中斷資料庫；三成員恢復確認通過。
全輪最大排程採樣間隔 51.408 ms。這是同環境依序故障，不能支持任意同時故障。

獨立 `k8s-relay-default-postflight-first-20261208.json` 通過：AMF ready、雙 Session／
SDM 各一、charging refs 非空、主備均持有 relay pair、三 DB 成員健康、雙 UE 各 5/5。


2026-12-08 規範對照後的 PFCP 回覆驗證修正：
`pfcp-response-validation-first-20261208.json` 記錄兩個可重現缺口：Created PDR 中
UE IP／F-TEID 欄位截斷時，原程式忽略解析錯誤並提交 remote SEID。
修正後只接受合法的 optional-IE 缺省（ErrIENotFound），其他解析錯誤均拒絕提交。
同時補齊測試自身 CPNodeID／ExternalAddr fixture，避免依賴測試執行順序。
指定案例 race 三輪、processor 與 PFCP message race 回歸通過，候選 binary 已建置
於 `ha/k8s/runtime/pfcp-validation-first/smf`，尚未部署或替換預設 binary。
上一輪十階段成功仍對應舊 binary；下一步需受控更新並重測 UPF 恢復，不能直接
將舊現場證據算在此修正之上。規範版本與差異已擴充於 `STANDARDS.md`。


2026-12-08 PFCP validation SMF 候選已部署：
`k8s-smf-pfcp-validation-update-first-20261208.json` 正常替換 SMF Pod 通過，
checkpoint 恢復觀測約 3343.714 ms，雙 UE 各 600/600，原 Session／NAS COUNT／
固定 endpoint 保留；後續 UE2 釋放／建立通過。資料面最大回覆間隔
131.140／119.111 ms；checkpoint 恢復時間與資料流中斷是不同量測。

新增 `k8s/upf_two_ue.py` 可在雙 UE、單一已知 UPF／UPF2 的基線測試 owner
故障；拒絕未穩定 checkpoint、未知／多 UPF 拓樸。兩個 ping 使用獨立暫存檔，
避免 pipe 未讀取而阻塞量測。Pod 替換工具也依 checkpoint 拓樸檢查存活 UPF，
不再假設排空後舊 UPF 仍存在。77 項 Kubernetes 工具測試通過。
`k8s-pfcp-validation-upf-first-20261208.json` 通過，雙 UE 各 299/300，
最大間隔 204.367／204.400 ms，最大連續遺失 1；SMF 不重啟、原 Session／
NAS refs 保留、兩條規則恢復與後續操作通過。反向及獨立收尾結果另行記錄。


`k8s-pfcp-validation-upf-reverse-first-20261208.json` 亦通過：終止 backup owner，
原 active 接手；雙 UE 各 299/300、最大間隔 206.167／205.244 ms，最多連續遺失一個，
兩 Session 恢復、NAS／refs 保留、SMF 不重啟，後續釋放／建立正常。
新版 SMF 的正常回覆路徑經正反實測，格式損壞回覆則由確定性單元測試證明拒絕；
沒有在現場注入損壞 PFCP 封包，不能把單元測試描述為網路故障注入。

獨立 `k8s-pfcp-validation-postflight-first-20261208.json` 通過：主備 SMF 均為
`5d4d055a57bdbc649e010cf719167ca6c2505d8cce15b12d563feca1a61d708e`，AMF ready、
雙 Session／SDM 各一、有效計費 refs、relay pair、雙 UE 各 5/5。已將此版本提升為
`bin/smf`，舊預設保存在私人 runtime；後續 prepare 使用此版本。


2026-12-08 實測交付報告已整理於 `RESULTS.md`，22 筆數值在
`lab/results/measurement-summary-20261208.csv`，並附來源 JSON SHA256。
已核對本地連結、數值來源、未恢復 baseline 的空白中斷欄位；原始結果未改寫。
AMF 三組 control／fault 對照與歷史無 restore baseline 分開呈現，未宣稱為
同版本 upstream A/B；資料回覆間隔、checkpoint 觀測與 DB majority 恢復分別定義。
`STANDARDS.md` 補入 TS 23.502 V17.15.0；九份 TS 與 RFC 的閱讀版本已固定，
不代表已完成全部協定相容性。受控 upstream 比較、容量／長期觀測與相關研究仍待完成。

2026-12-08 原版 baseline 建置準備：
`upstream-baseline-build-first-20261208.json` 保存官方 AMF／SMF／UPF commit、
Git archive、go.mod／go.sum 及 binary SHA256。獨立匯出位於私人 runtime
`upstream-baseline-first`，沒有 checkout/reset 現有修改。三個原版 binary 建置與
CLI help 通過，502 個來源檔案建置前後一致；沒有替換現場 binary。
原版 SMF 缺少的 pinned util 已下載至獨立 cache，未改寫版本；其版本與 HA
不同，不能把兩者結果差異純粹歸因於 checkpoint。

接續受控比較的驗收條件：先正常解除 UE、核對零 Session 與封存狀態，再切換
單一目標 NF；同一 Kubernetes/runtime image、固定 endpoint、雙 UE、300 個
100 ms ping、相同 SIGKILL 與後續釋放操作。原版單程序重啟與 HA 主備接手是
不同架構，需分別記錄容器重啟／ready 時間，不能隱去 Kubernetes backoff。
其他 NF 保持既定版本，稱為「原版目標 NF 對照」，不是全套 pristine upstream。
每次換組重建新 Session，保留 source／binary／設定雜湊、排程監測與失敗結果。
不以 HA checkpoint helper 判定原版成功；原版需檢查原 UE IP、UE 事件、
存活 peer／SCTP、控制面釋放結果。觀測結束尚未恢復時僅報未恢復／丟包，
不把故障前的最大回覆間隔當恢復時間。最後恢復 HA 並獨立驗證雙 UE。

2026-12-08 共用外部觀測工具 `k8s/baseline_probe.py` 已實作，原版不需提供
checkpoint。先核對 binary SHA256、容器布局、唯一雙 UE IPv4 Session、初始流量，
再進行 300 個 100 ms 探測；原始最大間隔與有界間隔分開，未恢復尾端不報有界值。
檢查 peer Pods、原 UE IP／Session ID、意外註冊／認證／建立、故障後釋放及
替代 Session／雙 UE 流量。這些外部觀測不能證明內部 NAS COUNT／PFCP SEID，
仍需原有 HA 專用驗收補充。81 項 Kubernetes 工具測試通過。
`k8s-common-probe-ha-control-first-20261208.json` 與
`k8s-common-probe-ha-fault-first-20261208.json` 均通過：兩 UE 各 300/300，
control 最大回覆間隔 123.683／119.715 ms，SMF SIGKILL 為 116.000／117.288 ms，
後續釋放／替代建立與最終 ping 正常，無意外 UE 事件。此為探測器現場驗證，
不是 upstream A/B，兩次 UE2 Session 經刻意重建且沒有交替順序多輪設計。
原版單 SMF 的 values 已隔離產生於 `upstream-baseline-first/smf-values.json`，
保持 image／config／NF Instance ID／固定 endpoint，移除 backup、HA env 與
checkpoint mounts；尚未套用。切換前仍須正常解除 UE 與核對空狀態，不能直接
把現有 Session 切到無狀態原版。

2026-12-08 原版 SMF 現場前置驗收未通過，但已完成 HA 恢復：
初次設定轉換失敗保留在 `k8s-upstream-smf-install-first-20261208.json`；
OAM 的 `Cidr` 與 YAML `cidr` 不同，AN IP 的 `<nil>` 不可直接寫回設定，
PyYAML 重編碼另會將 SD `010203` 解析成八進位。修正為只替換拓樸區段、
保留其餘原始文字後，原版 `factory.ReadConfig` 驗證通過。
`k8s-upstream-smf-install-corrected-20261208.json` 仍未通過：SMF 正常啟動、
NRF 註冊與 PFCP association 成功，但目前 AMF 拒絕其 absolute apiPrefix，
兩 UE 無法建立 Session；詳細解讀見 `upstream-smf-compatibility-first-20261208.json`。
沒有注入故障，不能將此當成 HA 效能對照或修改原版後仍稱 pristine upstream。

`k8s-upstream-smf-restore-first-20261208.json` 已通過。原 HA SMF binary 恢復，
原空 checkpoint 保留於 `/opt/cndifp/archive/upstream-baseline-first/smf-empty`，
目前使用全新 HA state；原 AMF／UPF2／relay／gNB／CHF Pod 保留，雙 UE 各 5/5。
現場 SMF config 已改為 `upstream-baseline-first/smf-upf2-v2.yaml`，明確描述 UPF2，
不再僅靠 checkpoint 覆蓋指向已移除 UPF 的舊設定。新的完整 values 保存在
`upstream-baseline-first/restore-final-values.json`。下輪應以此為現況，不能套用
較早 `pfcp-validation-first/values.json` 回退拓樸。接續改用同 binary 的 HA 關閉
對照，並將 pristine upstream 互通問題獨立列為限制／後續版本配對工作。

2026-12-08 同 binary SMF HA 開啟／關閉初步對照已完成。
`smf-same-binary-inputs-20261208.json` 核對 binary、image、config、CLI、固定 NF ID；
關閉組僅移除 standby、HA env 與 checkpoint mounts。四個
`k8s-same-binary-smf-{off,on}-{control,fault}-first-20261208.json` 結果完整保留。
兩個 control 均雙 UE 各 300/300 與後續釋放／重建成功。off fault 程序重啟一次，
雙 UE 各 20/300、280 個連續缺失，觀測尾端未恢復，後續釋放失敗，另有
`k8s-same-binary-smf-off-diagnosis-first-20261208.json` 確認 SMContext 不存在。
on fault 程序重啟一次、雙 UE 各 300/300，最大回覆間隔 111.135／113.562 ms，
無額外 UE 註冊／認證／建立，後續釋放／重建與最終 ping 通過。

`k8s-same-binary-smf-restore-first-20261208.json` 已恢復主備，仍使用 UPF2 明確設定，
AMF／UPF2／relay／gNB／CHF Pod 保留；原空 checkpoint 封存於
`/opt/cndifp/archive/smf-same-binary-first/smf-empty`。當前 values 是
`smf-same-binary-first/restore-final-values.json`，與上一輪恢復後的 values 相同。
CSV、來源 SHA256 與解讀見 RESULTS；本輪只是一組固定順序功能對照，尚無多輪
交替統計、容量或長時間觀測結論。沒有因負結果而降低通過門檻或改寫歷史結果。
共用探測器補全丟包 exit 1 處理，仍將 kubectl 連線失敗當工具錯誤；82 項測試通過。

2026-12-08 持續驗收與交付準備：新增 `k8s/session_soak.py`，在 UE1 持續流量時
定期釋放／重建 UE2，記錄各次 AMF readiness、SDM counts、計費 refs、checkpoint
序列化大小、owner RSS、容器 identity／restart 與 UE 事件。排程與失敗停止測試
通過，Kubernetes 工具共 85 項測試通過。10 分鐘／20 次現場量測啟動中；結果未出前
不得視為通過，也不能把這個有界觀測稱為容量或長期可用性驗收。

相關研究比較已整理於 `RELATED_WORK.md`：AMF／UDSF 與 Kubernetes/SCTP 入口、
RECAP 5GC 的分區一致性、OAI UPF 恢復預印本。固定來源、閱讀範圍與本專案差異，
不直接比較不同定義的恢復時間，也未宣稱重現論文實驗。

首份獨立交付候選在 `contributions/chf-ftp-serialization/`：官方 CHF base commit
已核對；兩個檔案的 patch 能套用乾淨 archive，結果與先前 race 通過的檔案 hash 一致。
包含本機 PR 草稿、驗證命令及限制。量測期間沒有重新跑 build/race；沒有建立遠端
PR 或對外訊息。這完成可檢閱的本機候選，不等同上游接受或整份提案交付完成。

2026-12-08 第一輪持續觀測未通過：`k8s-session-soak-first-20261208.json`
在約 530.567 秒遇到 SMF dirty 前置檢查而停止，保存了 17 次成功循環，沒有完成
600 秒／20 次門檻。連續 ping 被工具中止，沒有完整統計尾行，因此結果中的
sent/received=0 是缺少完整統計，不能解讀成真的沒有送包或全部遺失。
隨後唯讀連續取樣確認可恢復兩 Session、AMF ready、SDM 各一，也再次觀察到短暫
dirty；沒有因而重啟 NF。`session_soak` 對明確 dirty 前置檢查加入最多 5 秒等待，
kubectl transport 錯誤仍直接失敗；持續 dirty 仍停止，不繼續釋放。
`release_check` 只新增可選 preflight，原本呼叫者與故障注入的嚴格預設不變。
90 項工具測試通過，包括短暫 dirty、持續 dirty timeout 與連線錯誤不可吞掉。

負載擴充準備：`multi_ue.add_ue` 保留原 UE2 行為，另接受 synthetic UE 3–16，
逐一驗證前置 Session 數、UE 編號連續性、IP 不衝突與全部既有 Session identity。
測試涵蓋 UE2 原身份不變、UE3 fixture／設定生成、原兩 Session 保留及錯誤拓樸拒絕。
這只是工具支援的索引上限，不是已量得 16 UE 容量；現場尚未擴充。

多 UE 階段工具 `k8s/ue_population.py` 已備妥：從已驗證的雙 UE 開始，逐一
增加到 4／8／16，核對全部 Session 間資源不重複與 SDM counts，並以每 UE
300 個、100 ms 週期的並行 ping 量測；各輸出使用暫存檔，避免 pipe 阻塞。
驗證 UE2 釋放／重建後，正常解除新增 UE，核對存活兩 Session，還原既有 Helm
values、移除額外 UE Pods／NAD。只有 live values 與剛才套用的版本相同才執行清理；
錯誤時保留 `cleanup_pending` 與階段設定，不把未完成清理說成通過。
合成 subscriber 記錄、完成的 seed Jobs 與私人 payload 保留供重跑／診斷。
工具與清理安全測試共 94 項通過，現場擴充尚未執行；它不測飽和吞吐量或 NF 水平分片。

持續觀測完成且雙 UE 收尾通過後，第一階段命令為：

```bash
python3 ha/k8s/ue_population.py --total 4 \
  --payload ha/k8s/runtime/population-four-first \
  --output ha/lab/results/k8s-population-four-first-20261208.json
```

同一個 runtime 環境不應同時執行此工具與故障／Session 操作工具。新增 UE 的
觀測時間包含 seed Job、Kubernetes 啟動及輪詢，不是純 NAS 註冊延遲。

第二輪持續觀測 `k8s-session-soak-second-20261208.json` 完整通過：600.128 秒、
20 次 UE2 釋放／重建，UE1 5832/5832、最大回覆間隔 133.814 ms。AMF ready、
雙 Session、SDM 各一、計費 refs 與最後雙 UE 5/5；所有被觀測容器 identity／restart
不變，UE2 恰 20 次預期建立請求，沒有新註冊／認證／radio failure。
checkpoint 觀測最大 769.412 ms，排程採樣最大 48.364 ms。RSS 與序列化大小已列於
RESULTS；不以十分鐘樣本宣稱無洩漏或長期可用性。第一輪失敗仍保留。

四 UE 階段 `k8s-population-four-first-20261208.json` 已通過：原兩 Session 保留、
四 UE 的八類資源無重複、SDM 各一、每 UE 各 300/300；最大回覆間隔
117.304／120.172／139.335／120.040 ms，排程採樣最大 43.483 ms。
UE2 釋放／重建與其他 Session 保留正常，額外 UE 正常解除、Pods／NAD 移除，
原 Helm values 與兩條存活 Session 保留，最後雙 UE 各 5/5。
測試 subscriber／seed Jobs／私人 payload 保留供重跑；沒有負載飽和或四 UE NF 故障結論。
Kubernetes 工具共 94 項測試通過，下一階段為 8／16 UE 的同定義觀測。

2026-12-08 8／16 UE 同定義階段完成：
`k8s-population-eight-first-20261208.json`、`k8s-population-sixteen-first-20261208.json`
皆通過，每 UE 各 300/300；最大回覆間隔範圍 112.186–117.658／112.779–143.585 ms。
八類資源唯一、SDM 各一、UE2 釋放／重建與其他 Session 保留正常，每階段都恢復
原 Helm values、正常解除並移除新增 UE Pods／NAD，保留原兩條 Session 與原容器。
SMF 序列化 payload 分別 182434／361691 bytes，不等同 RSS／寫入頻寬。
28 筆 UE 結果與來源 hash 已整理於 `ue-population-comparison-20261208.csv` 及配套 JSON。
這仍是低速 ICMP 功能驗收，沒有大 UE 故障或飽和吞吐量結論。

首次獨立收尾 `k8s-population-sixteen-postflight-20261208.json` 失敗，原因是
owner 工具依賴的 SMF 啟動日誌 marker 已不在目前 logs。唯讀 `/proc/1/fdinfo`
確認 AMF／SMF 各一個真實 flock owner，兩 slot lock inode 相同；沒有雙 owner。
修正 `ha_ownership` 對 AMF／SMF 也使用真實 lock 觀測，核對程序名、FD 與路徑 inode、
PID 1 的 exclusive flock；缺失／分裂 inode／模糊 owner 仍拒絕。新增回歸先失敗後通過，
95 項工具測試通過。這只辨識 ownership，不能取代既有 checkpoint 與服務 readiness。
`k8s-population-sixteen-postflight-lock-20261208.json` 完整通過，並確認舊 marker
確實不可取得、雙 UE 各 5/5、relay pair 及三成員 DB 健康；沒有重啟 NF。失敗檔保留。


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
