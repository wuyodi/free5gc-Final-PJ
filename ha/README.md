# 單機 Active／Backup 實驗

[期末交付與實驗分批結果](final/README.md) · [部署及測試手冊](person4/README.md)

效能數字、對照與失敗紀錄摘要見 [RESULTS.md](RESULTS.md)。

MongoDB 的選舉與複寫設定、既有副本集更新步驟和 E5 實測見 [MongoDB 寫入恢復](MONGODB_FAILOVER.md)。

目前架構、部署入口與證據界線請先看 [CURRENT.md](CURRENT.md)；以下保留各輪歷史紀錄。

本目錄包含單 VM 整合環境、N2 relay、AMF 穩定 Session 與特定釋放程序的 Active／Backup 接手原型，
以及 MongoDB Replica Set 故障測試與 SMF 存活時的 UPF 規則重建實驗。全案缺口見 `PLAN.md`。
**端到端 Active／Backup 尚未完成；不能將目前成果稱為 PDF 全部驗收通過。**

## 架構決策

AMF、SMF、UPF 與部署測試一起開發，使用同一套 UE 註冊、Session 與故障驗收。
執行時仍保留 NF 邊界；正式目標是逐 NF 的 Active／Backup，AMF 故障不應順帶
重啟 SMF／UPF。整合開發不等於整組重啟。

既有 `supervisor.py`／`local-group.json` 保留作為整組冷備的所有權實驗，
不是正式 HA 資料路徑。兩個 supervisor 競爭同一本機鎖，取得鎖者啟動整組 NF；
它尚未接入下述 Docker baseline，也不負責 UE／PFCP 狀態保存。

這是單 VM 程序實驗，無法保護 VM／宿主機故障。
後續 Kubernetes 版本需使用適當的跨 Pod 所有權與 fencing 機制，不能把本機
flock 當成跨節點的分散式鎖。
Kubernetes Lease 可作選主基礎，但不會自動終止仍在執行的舊 NF：
https://kubernetes.io/docs/concepts/architecture/leases/

## 建置與已驗證範圍

從主專案目錄執行：

```sh
make local-nfs
python3 -m unittest discover -s ha -v
```

`local-nfs` 直接使用上層目錄的 `amf-Final-PJ`、`smf`、`go-upf`、
`nrf-Final-PJ`，輸出至 `bin/`。不會誤用空的 `NFs/*` submodule。
需要 Go 1.26.2，以及可寫的 Go module／build cache；依賴遵循各自的 go.mod/go.sum。
若預設快取不可寫，可指定：

```sh
GOMODCACHE=/tmp/cndifp-gomod GOCACHE=/tmp/cndifp-review-cache make local-nfs
```

`local-nfs` 只建置四個本機 NF；`local-lab` 另建置六個共用 NF 與 N2 relay，
UERANSIM 與 WebUI 使用本機既有映像。
程序接手測試使用獨立的測試程序，不會啟動真實 NF、修改網路或資料庫。
涵蓋 NF 退出後交接、正常停止、supervisor 被 SIGKILL 後排除雙主、
錯誤設定與部分啟動失敗的清理。

## 手動程序實驗

先備妥所有共用 NF、MongoDB、可用的設定檔與測試訂閱資料。
UPF 需要 gtp5g 與網路管理權限。`local-group.json` 是實際 NF 命令範例，
目前不提供安裝、權限提升、NRF readiness 或 UE 建檔。
不要與既有 `run.sh` 同時使用相同 IP／port。

在主專案目錄建立只有實驗使用者可寫的鎖目錄：

```sh
mkdir -p ha/runtime
chmod 700 ha/runtime
```

終端 A：

```sh
python3 ha/supervisor.py --config ha/local-group.json --cwd "$PWD" \
  --lock "$PWD/ha/runtime/core.lock" --member a
```

終端 B：

```sh
python3 ha/supervisor.py --config ha/local-group.json --cwd "$PWD" \
  --lock "$PWD/ha/runtime/core.lock" --member b
```

兩者必須使用相同實體鎖檔，且只能直接啟動不會自行 daemonize 或關閉繼承鎖
描述符的程序。`a`／`b` 只是名稱；先取得鎖者啟動，沒有優先權或自動 failback。
使用 `started` 事件的 PID 模擬單一 NF 故障，觀察 `group_stopped` 與另一方
的 `owner_acquired`。`owner_acquired` 僅代表程序所有權，不代表服務 ready。

任一 NF 退出時，supervisor 先對整組發 SIGTERM，最多等待 5 秒後 SIGKILL，
確定直接子程序退出再釋放鎖。backup 此時才啟動。失敗的 supervisor 會退出，
不會立刻搶回所有權。勿在執行期間刪除或替換鎖檔。

supervisor 被 SIGKILL 時，存活 NF 仍持有鎖，backup 會繼續等待。
這是 fail-closed 行為：需確認並停止舊 NF 後才能接手；目前不具備自動處理
supervisor 硬故障或 NF 卡死的能力。5 秒停止上限也不是 PDF 的 1 秒恢復保證。

## 可重跑的整合環境

需求：Linux SCTP、已載入 gtp5g、Docker Compose、`/dev/net/tun`、Go 1.26.2。
四個主 NF 使用 workspace 的 sibling checkout，共用 NF 使用主 repo 鎖定的 submodule：

```sh
git submodule update --init NFs/ausf NFs/udm NFs/udr NFs/pcf NFs/nssf NFs/chf
GOMODCACHE=/tmp/cndifp-gomod GOCACHE=/tmp/cndifp-review-cache make local-lab
bash ha/lab/lab.sh up
bash ha/lab/lab.sh check
bash ha/lab/lab.sh down
```

`up` 重新啟動名為 `cndifp-ha` 的實驗並重設其模擬訂閱
`imsi-208930000000001`；`down` 保留專用 MongoDB volume。
沒有發布 host port，使用獨立 `10.203.0.0/24` Docker network。
UE 使用單一切片 `1/010203`、DNN `internet`；ping 對象為實驗網路 gateway，
不依賴外部 Internet。`prepare.sh` 在忽略提交的 `ha/runtime/cert` 產生本機測試憑證。
HTTP、OAuth 關閉、範例密鑰只用於這個實驗。

Compose 以本機 image ID 固定已驗證的 runtime，且 `pull_policy: never`；
十個 NF 都掛載本次 source build。這些 ID 不是可下載的 registry digest：
其他 VM 需先用 Docker save/load 搬移對應映像，或另做映像建置與驗證。
WebUI、UERANSIM、seed 的執行程式沿用這些固定映像。
設定及模擬訂閱改編自此 VM 的 `ci-test` checkout；
原授權保留於 `lab/UPSTREAM-LICENSE`。

## N2 的實作與邊界

`amf-Final-PJ/cmd/n2relay` 接受 gNB 的 SCTP（`10.203.0.19:38412`），
連到目前唯一的 AMF endpoint（`10.203.0.18:38412`）。
後端斷線時保留前端 association，重連並重送 NG Setup；
只有後端回覆與初次 NG Setup Response 相同才繼續。
UE 的 NAS 訊息不會被盲目重送，SCTP stream 編號維持原值。

這只處理傳輸連線。後端仍需在接收 UE 訊令之前恢復 NAS 金鑰、UL/DL COUNT、
AMF/RAN UE NGAP ID、UE/GUTI 與 SMF 關聯。下述 opt-in AMF HA 模式已實作穩定 Session 的還原；一般 baseline 模式仍不保存這些狀態。
relay 是單點；不處理自身故障或跨主機接手。AMF HA 模式由取得本機鎖的程序使用同一個後端 endpoint，relay 不另作選主。
後端寫入失敗因交付結果不明會關閉前端；預設重連上限為 10 秒。
支援 16 個 stream、最多 32 個 gNB 連線、每方向最多排隊 16 個訊息；
超過 262143 bytes 的訊息拒收。這些是實驗限制，不是生產容量保證。

## 已量測結果與驗收

2026-12-07：
- SMF 的 NRF profile 與服務端點解析已修正；IPv4、IPv6、FQDN、
  relative prefix、舊版 absolute prefix 和 service map 有回歸測試。
- 經 relay 完成 UE 註冊、PDU Session 建立，UE IP 為 `10.60.0.1`；
  baseline 的 5 次 ping 全數成功。
- SMF context/util/consumer/processor 的 race 測試通過；Python 的 8 個測試通過。
- 真實 SCTP 測試驗證保留前端連線、後端重連、stream 保持、
  拒絕改變 AMF identity 的 NG Setup 回覆與錯誤首封訊息。
- AMF SIGKILL／同容器重啟：100/100 ping 成功，沒有新的 gNB SCTP 連線，
  沒有 UE 重新註冊／認證／Session 建立，但後續 Session 釋放失敗。
  **因此 HA 驗收失敗**。結果在 `lab/results/amf-restart-20261207.json`。

重跑 AMF 故障對照（會釋放或中斷這個模擬 UE 的 Session）：

```sh
bash ha/lab/lab.sh up
python3 ha/lab/amf_fault.py
# 修復完成前應 exit 1，不能把它改成忽略控制面錯誤以取得綠燈。
bash ha/lab/lab.sh up
```

重跑時曾在同時執行編譯的情況觀察到 UERANSIM radio link failure、5 次 ping 僅 3 次成功；
尚未確定原因。編譯結束後完整重建實驗，5/5 成功。這不是負載穩定性的證據。

此 probe 僅驗證 AMF 程序重啟，不能當成主備切換或 UPF 延遲量測。
ping 100% 成功也不代表 Session 控制恢復。未量測完整 HA 的中斷時間、
雙向主動發流、負載規模或 PDF 的小於 1 秒目標。

## AMF 主備接手實作（2026-12-07）

此模式是同一個邏輯 AMF 的兩個程序，不是兩個不同 AMF identity 的 AMF Set。
`amf-ha.yaml` 讓兩個容器共用 `amf-endpoint` 的網路命名空間；
SBI/N2 IP 固定為 `10.203.0.18`，NF instance ID 也固定一致。
`AMF_HA_DIR` 啟用 HA；未設定時保留原本行為。`AMF_HA_RELAY_IP` 限制還原綁定的 relay 來源。

- 啟動前取得 `owner.lock` 的 flock；Backup 等待，不能註冊 NRF 或開啟 listener。
- 每個 NGAP／SBI／timer 事件開始前先持久化 `dirty`。事件可並行；
  所有事件與排程的背景工作完成後才提交一致快照。
- 使用明確的 UE/Session 資料欄位，保存 NAS 金鑰與 UL/DL COUNT、GUTI、
  AMF/RAN UE NGAP ID、SMF URI／context ref、AMF status 訂閱及 ID allocator 高水位。
  不序列化 socket、mutex、timer 或循環物件參照。
- 快照附 SHA-256 checksum，並以 private temporary file、fsync、rename、directory fsync 提交，
  再移除 dirty。資料夾須 0700，檔案為 0600；內容包含明文測試金鑰，
  不可上傳、印到 log 或用於真實訂閱資料。
- Backup 在取得鎖後先驗證版本、設定、識別碼、計數器及完整性，再還原 UE，
  最後才註冊 NRF／接受 N2。relay 的 NG Setup 成功後綁回原 RAN/UE。
- 一般 dirty、損毀檔、不同設定、未完成程序或不支援的狀態會拒絕啟動。
  不會自動清掉標記或倒退使用較舊的 NAS COUNT。

可重跑指令（從主專案目錄）：

```sh
GOMODCACHE=/tmp/cndifp-gomod GOCACHE=/tmp/cndifp-review-cache make local-ha
bash ha/lab/ha.sh reset
python3 ha/lab/amf_takeover.py

# 使用全新的隔離實驗測試交易中斷；此測試預期拒絕接手。
bash ha/lab/ha.sh reset
python3 ha/lab/amf_interrupted.py

# 恢復正常實驗；或使用 down 停止所有 HA 容器。
bash ha/lab/ha.sh reset
bash ha/lab/ha.sh down
```

`reset` 會停止整套 cndifp-ha 實驗、刪除其 HA checkpoint/dirty、重設模擬訂閱，
並重新建立 UE/Session。它不是正式故障恢復方法；不要手動刪除執行中的 owner.lock。
HA 模式請用 `ha.sh` 管理，避免 baseline 的 `lab.sh up` 遺留額外 HA 容器。

已通過的穩定 Session 實測在 `lab/results/amf-takeover-20261207.json`：
不同 AMF 程序接手、100/100 ping、UE IP、接手時 NAS COUNT、SMF Session reference 與 AMF status 訂閱不變、
沒有重新註冊／認證／Session 建立、原 Session 釋放成功；
舊 Active 重啟後只等待鎖。
中斷安全測試在 `lab/results/amf-interrupted-20261207.json`：暫停 SMF 後觸發
Session 釋放，在 dirty 存在時終止 Active；Backup 拒絕舊狀態且未成為 owner。
這是安全拒絕恢復的通過結果，服務連續性沒有恢復。

釋放是測試主動要求的操作；UERANSIM 在釋放後自動建立的新 Session 不算故障期間重建。
`observed_rebind_ms` 是 Docker/log 輪詢觀察時間，不能當作封包中斷時間或小於 1 秒的 SLA 證據。

目前可恢復的邊界只涵蓋已完成 PDU Resource Setup（含 Service Request 的
Initial Context Setup）的 3GPP CM-CONNECTED UE。新的 NAS／控制操作會撤銷
可恢復資格，直到下一個支援的穩定邊界；CM-IDLE、進行中的認證、handover、
timer、event exposure／N1N2 訂閱等狀態不在此版恢復範圍。除下述明確啟用的釋放等待區間外，交易中崩潰仍拒用舊狀態。
已驗證單 UE，尚未驗證多 UE 負載。SMF、UPF、DB、relay、endpoint 容器與 VM
都仍是單點；Active 若只是卡住且未終止，Backup 不會搶鎖。
同 VM flock 不適用跨節點，不能直接搬到 Kubernetes。

## 釋放程序進行中的接手（額外 opt-in）

`amf-release.yaml` 同時啟用 `AMF_HA_RELEASE_REPLAY=1` 與
`SMF_HA_RELEASE_REPLAY=1`。目前只涵蓋 **UE 發起 PDU Session Release、
AMF 已驗證上行 NAS 並更新 COUNT、正在等 SMF 回覆** 的區間。

1. AMF 在呼叫 SMF 前保存更新後的 UE 快照、內層 GSM 釋放要求、Session ID
   與固定操作 UUID，再寫入對應的 `release:<UUID>` dirty 標記。
2. 備援必須同時驗證 checkpoint checksum、標記及操作內容。relay 完成 NG Setup
   與 RAN 綁定後，才以同一 UUID 重送內層要求；不重解碼舊的受保護 NAS，也不倒退 COUNT。
3. SMF 以 UUID、Session reference 與請求內容辨識重複操作。
   完整回覆先保存再送出；並行或遺失回覆後的重試取得相同結果，不再次執行釋放。
   同 UUID 的不同內容回覆 409；無法判定完成結果時保存終止錯誤，不能重新執行副作用。
4. 任何其他並行 ingress 會撤銷可恢復標記。AMF 收到 SMF 回覆後，
   在編碼／送出下行 NAS 前也先恢復一般 dirty；這之後崩潰仍安全拒絕接手。
   備援等待 RAN／SMF 期間拒絕其他 SBI、略過非 NG Setup 的 NGAP，並不提供訊息佇列恢復。

```sh
# 先依上節 make local-ha 編譯 AMF 與 SMF；每次測試從新實驗開始。
bash ha/lab/ha.sh reset release
python3 ha/lab/amf_release_recovery.py
bash ha/lab/ha.sh down release
```

本次 checkpoint schema 為 3，不能載入舊版快照，也不能在同一份快照上切換
release opt-in 設定；這是測試環境的明確版本拒絕，使用 `reset` 開新實驗。
不要在既有真實 Session 上直接替換舊版二進位檔。

結果記錄於 `lab/results/amf-release-recovery-20261207.json`。故障注入先暫停 SMF，
讓主 AMF 提交待完成操作，再 SIGKILL 主 AMF；待備援用原操作重送後解除暫停。
驗證相同操作 ID、接手前後已接受的 NAS COUNT 不變、SMF 只執行一次、
UE 收到釋放命令、沒有重新註冊／認證或 gNB SCTP 重連。
釋放後 UERANSIM 自動建立新 Session，因此這個測試不以 IP 不變或不中斷 ping 作為成功條件。

本輪另外保留 `lab/results/amf-takeover-release-mode-radio-failure-20261207.json`：
穩定 Session 接手、原 IP／SMF reference 與後續釋放正常，但 UE 在量測期間出現
radio link failure，經 Service Request 恢復；ping 為 96/100，NAS COUNT 因新控制操作改變，
因此該輪嚴格回歸判定為失敗。不能將釋放恢復測試的成功推論成零丟包保證。

AMF context／GMM／NAS／NGAP／SBI／service 與 SMF SBI 的 race 測試通過，
Python 回歸 8 項通過。完整測試曾暴露 HA store 與計時器 callback 的發布競爭，已改用
atomic pointer；另一個既有 350 ms 計時器斷言曾在忙碌時失敗，後續 context 重跑通過。
摘要保存在 `lab/results/amf-release-tests-20261207.txt`。

**限制：** SMF 去重回覆只存在該 SMF 程序記憶體中，最多 256 筆且不淘汰，
滿額回覆 503；每筆回覆上限 64 KiB。這是有界的單 VM 實驗，不是正式長時間服務方案。
SMF 必須持續存活，不能藉由重啟清空紀錄後重送待完成操作。
SMF 重啟／主備、所有控制程序、下行已送達與否的歧義、第二次故障發生在恢復切換區間，
都尚未被這項功能解決。後續需將去重結果與 SMF 持久化狀態整合，並擴充逐程序的恢復邊界。

## Radio failure 與 AMF 接手的對照診斷（2026-12-07）

新增 `lab/amf_compare.py`，每輪都重設相同的單 UE 實驗，交替執行無故障 control
與主 AMF SIGKILL；每輪都驗證資料流、原 Session 的後續釋放、註冊／認證／Session
重建次數、UE IP、NAS COUNT、SMF reference、gNB SCTP 與 radio 事件。
失敗紀錄保留，不會自動重試後用成功結果覆蓋，也不會覆寫既有結果檔。

```sh
# 會重設整套 cndifp-ha 測試環境；量測期間不要同時編譯或跑另一套故障測試。
python3 ha/lab/amf_compare.py --rounds 3 --packets 300 \
  --output ha/lab/results/my-comparison.json

# 單輪使用前同樣先重設；control 絕不 kill/start AMF，但最後會主動釋放測試 Session。
bash ha/lab/ha.sh reset release
python3 ha/lab/amf_takeover.py --control --packets 300
```

測試工具修正：

- `lab.sh check` 現在會先輸出失敗的 ping 結果再傳回錯誤碼，避免 `set -e` 令健康檢查失敗卻留下空白紀錄。

- 接手當下與整段 probe 結束的 NAS COUNT 分開記錄，避免把後續 Service Request
  增加的 COUNT 誤稱為「還原時改變」。UE 消失也會記錄為失敗，不因索引不存在而丟失結果。
- 固定 `ping -c` 發送數量。診斷第一版同時使用 `-c` 與 `-w`，在丟包情況下
  實際發送數曾變成 387／301／303；已移除 `-w`，仍由外部 timeout 限制命令執行時間。
  舊數據保留其實際發送／接收數，不冒充固定 300 包的成功結果。
- 記錄最大連續缺失回覆、最大回覆間隔、RTT、radio／Service Request 時間戳。
  回覆間隔與 Docker 輪詢接手時間都不是精確的業務中斷時間。
- 最終版（`diagnostic_version: 2`）增加獨立的 20 ms 採樣執行緒，區分 monotonic
  執行間隔與 wall clock 跳動。超過 1 秒的執行間隔會標示 `environment_stall_observed`，
  並使該輪穩定性判定失敗；不刪除失敗、不更改 UERANSIM 的失聯門檻。

第一輪三組診斷結果在 `lab/results/amf-comparison-20261207.json`：

| 組別 | 模式 | 收到／送出 ping | Radio failure | 原 Session 釋放 | 判定 |
|---|---|---|---|---|---|
| 1 | control | 300／300 | 1 | 失敗 | 失敗 |
| 1 | failover | 300／300 | 0 | 成功 | 通過 |
| 2 | failover | 12／387 | 1 | 失敗 | 失敗 |
| 2 | control | 224／301 | 2 | 失敗 | 失敗 |
| 3 | control | 300／300 | 1 | 失敗 | 失敗 |
| 3 | failover | 300／303 | 1 | 成功 | 失敗 |

三輪 failover 都完成原 UE 的 RAN 綁定，接手當下 NAS COUNT 相同，
但兩輪後續失敗，不能因此宣告 HA 穩定。一分鐘的額外乾淨 Session control 曾達到
600／600；長時間閒置後的另一個 UE preflight 則為 0／600，未將它混入上述乾淨 Session 對照。

`lab/results/radio-stall-evidence-20261207.json` 保存關聯證據：
台北時間 17:09:11 左右，**沒有切換 AMF** 的 control 組內，獨立 guest 程序約
12.53 秒未獲執行，UDP radio 心跳同時中斷約 12.59 秒，隨即出現 radio failure。
wall clock 與 monotonic 的間隔相同，不是僅 wall clock 跳動。
宿主機是否休眠／暫停／資源不足尚未確認；這證實存在整個 VM 執行停頓，
不代表已確認所有失敗的唯一原因。單 VM 內的 active／backup 無法在 VM 整體停止執行時
繼續提供服務，不能靠加長模擬器 timeout 宣稱解決。

最終版工具的額外一組結果在 `lab/results/amf-comparison-instrumented-20261207.json`：
control 為 300／300、釋放成功、最大採樣間隔 545.585 ms，通過。
failover 也是 300／300，原 IP、NAS COUNT、Session reference 保留、無 gNB SCTP 重連；
但 probe 後、釋放前量到 2530.717 ms 執行停頓並出現 radio failure，
UE 經 Service Request 與 T3582 重試後才完成釋放，因此穩定性判定失敗。
工具也明確拒絕 probe 結束後至釋放完成間的 radio failure／重新註冊／認證，
不只檢查 ping 期間。

13 項 Python 測試涵蓋 control 不注入故障、preflight 失敗保留、空 UE 結果、
封包缺口，以及時鐘調整與排程停頓的區分。
故障試驗後 UE 健康檢查未通過，已用 `ha.sh reset release` 恢復乾淨實驗，
最後健康檢查為 5／5，主 AMF 運作、Backup 等待鎖；這不是長時間穩定性的證據。
下一個環境驗收條件是宿主機保持運作、VM 排程沒有秒級停頓，再重跑至少三組對照。
在這之前，SMF 回覆後／下行送達不確定區間的恢復與整份 PDF 仍未驗收完成。

## VM 停頓的進一步調查

詳細證據在 `lab/results/vm-diagnosis-20261207.txt`。17:09:11 的執行停頓除了自製 sampler
與 radio 心跳之外，也有系統 `rtkit-daemon` 的 canary starvation 紀錄佐證；
核心在更早的 15:08:45 已記錄約 10.7 秒的 clocksource long-readout interval。
目前仍不能只憑 guest 端資料確定宿主機的根因。

已確認宿主機 VirtualBox 為 7.2.18，而安裝的 Guest Additions 是 6.1.32。
舊版模組在目前 6.8.0-149 核心上編譯失敗；實際載入的是核心內建的 vboxguest。
核心還出現 vboxsf 的舊版選項警告與 vboxguest/vboxsf 路徑的 UBSAN 警告。
這是要修正的相容性問題，**尚未證明是停頓的直接原因**。
[Oracle 官方文件](https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/guestadditions.html)
建議 Guest Additions 與宿主機版本一致；相符光碟已掛載於 `/media/user/VBox_GAs_7.2.18`。
本輪只完成檢查，沒有安裝驅動、重啟 VM、切換 clocksource 或更改宿主設定。

檢查當下可用記憶體約 4.6 GiB，沒有持續 swap-in/out；沒有找到 guest 的 OOM 或
suspend/hibernate 紀錄。這些現況不能排除先前或宿主機的資源壓力。
專案與 Docker 資料都在 ext4，不直接依賴共享資料夾執行。
`VBoxControl` 讀取宿主屬性失敗另經 strace 確認是 `/dev/vboxguest` 權限限制，
不能把該錯誤單獨當成驅動失效的證據。

後續已收到宿主機 `VBox.log`，摘要見 `lab/results/vbox-host-log-analysis-20261207.txt`。
確認 Windows 11 的 Memory Integrity 已啟用、Windows hypervisor 存在；VirtualBox
無法直接使用 VT-x，轉用 NEM 並明確記錄 `Snail execution mode` 與效能限制。
CPU execution cap 是 100%，因此不是 VirtualBox 設定了低 CPU 百分比上限。
反覆出現 guest heartbeat 中斷與 timer catch-up 放棄的紀錄，佐證 VM 層的時間異常；
累積 timer lag 不能當成同長度的單次停頓。

NEM／Windows hypervisor 是新增的重要疑點，不能再只查 Guest Additions。
先單獨對齊 Guest Additions 版本、驗證驅動並重跑測試；若仍停頓，再另作宿主機執行模式對照。
更動 VBS／Memory Integrity 會降低宿主防護，也可能影響 WSL2／依賴 Hyper-V 的 Docker，
不能與驅動更新混在同一輪測試。本輪未更改這些設定。
詳細相容性與效能注意事項見 [Oracle troubleshooting](https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/Troubleshooting.html)。

## Guest Additions 更新後檢查（2026-12-07 17:48）

使用者更新後，已確認 VBoxControl、VBoxService，以及實際載入的 `vboxguest`／`vboxsf`
均為 7.2.18。模組於 17:45:43 載入，但 VM 開機時間仍為 14:30:49，尚未重啟。
載入當下出現一次 `rcu_sched_clock_irq` kernel warning；原因未確定。
30 秒短測最大採樣間隔 29.284 ms，但 **17:48:43 又出現 rtkit canary starvation**，
因此只能確認版本更新成功，不能確認停頓已排除。
需先保存工作並乾淨重啟 guest，再做相同對照驗證；本輪檢查未自行重啟或改設定。
紀錄：`lab/results/guest-additions-update-check-20261207.txt`。

## 重啟後三組比較（2026-12-07）

VM 於 17:51:55 重啟，載入的 vboxguest、vboxsf 均為 7.2.18 r175117。
完整資料：`lab/results/amf-comparison-after-reboot-20261207.json`。
每次試驗重建實驗環境，300 個 ping；比較期間沒有同時編譯。

| 輪次 | 模式 | ping 收到／送出 | 最大採樣間隔 | 結果 |
|---|---|---|---|---|
| 1 | control | 300/300 | 83.349 ms | 通過 |
| 1 | failover | 300/300 | 224.169 ms | 通過 |
| 2 | failover | 99/300 | 7169.127 ms | 失敗，radio failure、釋放未完成 |
| 2 | control | 300/300 | 60.273 ms | 通過 |
| 3 | control | 280/300 | 6819.886 ms | 失敗，Service Request、COUNT 改變 |
| 3 | failover | 300/300 | 109.543 ms | 通過 |

三次切換均保留接手時的 IP、NAS COUNT、Session reference，且沒有 gNB SCTP 重連；
但完整穩定性驗收未通過。控制組也出現秒級停頓，更新 Guest Additions 並重啟不足以排除問題。
這仍不是 NEM 或宿主資源壓力的因果證明；宿主執行模式對照仍待進行。

## SMF 成功回覆遺失的故障測試

另建專用 SMF binary，在釋放處理完成、成功結果已存入 replay cache 後，暫扣第一次 HTTP 回覆。
只有 `ha_fault_injection` build tag 加上實驗環境變數才會啟用；一般 build 不包含故障注入實作。
備援的相同 operation ID 請求可直接取得 cache，不必等待舊 HTTP 連線。

```bash
make smf-reply-loss-lab
bash ha/lab/ha.sh reset reply-loss
python3 ha/lab/amf_release_recovery.py --lost-reply
# 完成後還原一般 SMF，並重建乾淨實驗狀態
bash ha/lab/ha.sh reset release
```

測試先確認 SMF 已執行一次釋放、UE 尚未收到 Release Command，再暫停 SMF 並終止主 AMF。
備援重新開啟同一筆 journal 後，解除 SMF 暫停，驗證 cache hit、UL COUNT 保留、
N1/N2 釋放完成、沒有重新註冊／認證／gNB SCTP 重連，以及原 HTTP 呼叫已斷線。
暫停發生在成功結果保存之後，僅供確實讀取備援的 pending checkpoint；失敗路徑也會解除暫停。
SMF process 全程存活，cache 仍是記憶體資料；這不是 SMF HA，也沒有涵蓋下行送達不確定區間。

驗證：15 項 Python 測試通過；SMF `go test -race ./internal/sbi/...` 及
`go test -race -tags ha_fault_injection ./internal/sbi/...` 均通過。
實際容器測試通過，紀錄為 `lab/results/amf-release-lost-reply-20261207.json`：
SMF 執行一次、cache hit 一次、相同 operation ID 與 UL COUNT、N1/N2 釋放完成，
無新增註冊／認證／gNB SCTP 連線；最大採樣間隔 47.739 ms，回覆閘門沒有逾時。
換回一般 SMF 後，原本的「SMF 尚未處理時暫停、AMF 故障」回歸測試亦通過，
紀錄為 `lab/results/amf-release-wait-regression-20261207.json`，最大採樣間隔 26.627 ms。
試驗結束後由 backup 持續服務，原主 AMF 已啟動並等待 ownership；使用一般 SMF，
最終健康檢查 5/5 ping 通過。這是當下健康狀態，不代表秒級停頓已消失。

## 尚待完成的整合工作

| 項目 | 完成條件 |
|---|---|
| AMF/N2 狀態恢復 | 穩定 Session 與釋放的 SMF 等待區間接手已通過；仍需其他交易階段、idle、handover、訂閱與多 UE 驗證 |
| SMF/N4 狀態恢復 | 原 UE IP、PDU Session、PFCP context 與 allocator 恢復；避免 association 故障直接釋放 Session |
| UPF/N3/N6 狀態恢復 | 恢復 SEID、TEID、PDR/FAR/QER/URR/BAR 與規則；處理未完成交易、重複請求及計費狀態 |
| 逐 NF 主備接手 | AMF 單 VM 程序主備已實作；SMF/UPF 接手與跨節點 fencing 尚未完成 |
| Kubernetes／Helm | 固定 endpoint、跨 Pod fencing、readiness、部署與故障注入；不能直接沿用本機 flock |
| DB 與驗收 | 決定 context store 後驗證存儲故障；分別量測重新註冊、Session 重建、IP、丟包與中斷時間 |

Active／backup 的 backup 不承接平時流量；水平分流需多組主備並另驗證安全排空。
單 VM 可驗證程序／容器故障，不提供實體主機容錯證據。

## MongoDB 單節點故障（2026-12-07）

`ha.sh reset database` 啟用三個資料節點的 `cndifp` Replica Set，使用獨立 volume，
不轉換或刪除原本單節點 `dbdata`。NRF、UDR、PCF、CHF、WebUI 都使用三個種子位址、
`replicaSet=cndifp` 與 `w=majority`；每個 mongod 的 WiredTiger cache 限為 0.25 GiB。
沒有對宿主發布資料庫 port。本機既有 MongoDB 4.4 映像只用於重現實驗，不代表已完成版本升級。

```sh
bash ha/lab/ha.sh reset database
python3 ha/lab/db_failover.py --output ha/lab/results/db-primary-failure-new.json
```

測試維持同一個 Mongo client 跨越 primary 故障，以 majority+journal 寫入並讀取故障前的資料；
SIGKILL 後不啟動舊 primary，先驗證既有 UE ping，再刻意重啟 UE 驗證新註冊／認證與 Session。
最後重啟故障節點，確認三個成員健康。刻意重啟 UE 的階段不能算作 Session 連續性證據。

第一次結果：`lab/results/db-primary-failure-20261207.json`。
功能檢查通過：primary 從 db 換成 db3；約 11.224 秒後觀測到新 primary 成功寫入；
既有 UE 與重新註冊 UE 的 ping 都通過，故障前後未自行重註冊或重建 Session。
但 sampler 量到 2277.434 ms 停頓，因此完整試驗 `passed=false`，保留原始失敗結果。
這個時間包含選舉、client retry 與採樣，不是 NF failover latency，也不是 UPF 中斷時間。

部署與多數寫入設計依據：[MongoDB Replica Set 部署](https://www.mongodb.com/docs/manual/tutorial/deploy-replica-set/)、
[Write Concern](https://www.mongodb.com/docs/manual/reference/write-concern/)。
三個容器仍在同一 VM，沒有宿主故障容錯；這套 DB 目前保存 free5GC 資料，
AMF 的 checkpoint 仍使用本機持久目錄，不能把 Replica Set 通過視為 AMF context store 已分散化。

## UPF 規則重建實驗

```sh
# 先重建 sibling smf 的 bin/smf
bash ha/lab/ha.sh reset upf
python3 ha/lab/upf_recovery.py --output ha/lab/results/upf-recovery-new.json
```

`SMF_HA_RESTORE_UPF=1` 僅供目前 go-upf 的固定 endpoint 實驗：此 UPF 在 Association Setup
會刪除舊 association 的 Session。SMF 在 association 中斷時保留 Session，重新建立 association 後，
以原 CP SEID、UE IP、TEID 與穩定規則重建 PDR/FAR/QER/URR/BAR，驗證回覆後更新 UPF SEID。
不重送一次性的 End Marker；有未完成規則變更、活躍 5GSM timer 或線上配額的 Session 會拒絕恢復。
若建立回覆不確定，不盲目用新交易重試；釋放受影響 Session 並重設 association。
一般模式仍維持原來的 association 失效處理。

此實驗使用 `heartbeatInterval: 200ms`、`retransTimeout: 100ms`；一般 PFCP 重傳預設仍為 3 秒，
可設定範圍是 100ms–10s。短 timeout 適用本機實驗，不應直接當成 WAN 部署建議。
測試以 Docker 外部 SIGKILL 再明確 start 模擬重啟，驗證 StartedAt 改變；不是 backup 接手或節點容錯。
使用 `restart: on-failure` 的實際自動復原時間尚未由這個測試驗證。

限制：SMF 必須存活；尚未回報的故障前 offline usage 無法重建，會明確記錄 unknown，
不能宣稱計費連續性。原 UPF SEID 可以變更，但 CP SEID、對 UE 的 Session 與 TEID 應保留。

故障測試同時修正原本 charging update 的 nil response panic：CHF 接受更新但沒有 body／新配額時，
不得解參照 nil，也不得把 Session 留在 PFCPModification。新測試涵蓋兩種空回覆。

保留的結果：

- `upf-restoration-preflight-20261207.json`：首次建立 UE 時 radio failure，ping 0/5，未注入 UPF 故障。
- `upf-restoration-20261207.json`：原容器內 kill PID 1 未生效，**不能作為 UPF 恢復證據**；另遇 charging panic 與 VM 停頓。
- `upf-restoration-real-crash-20261207.json`：確實重啟並完成規則重建，IP/ref/COUNT 保留；266/300 ping，最大回覆間隔 3648.372 ms；後段最長 8929.649 ms 排程停頓及 radio failure，整體失敗。

以上檔案均在 `lab/results/`。測試不覆蓋既有輸出；失敗紀錄不以重跑成功取代。

`upf-restoration-fast-20261207.json` 使用 100ms retransTimeout：UPF 確實重啟、SMF 完成重建，
但測試中出現 5749.985 ms 與 5067.208 ms 排程停頓、兩次 radio failure，僅 70/300 ping。
整體失敗；只有收到封包之間的 106.230 ms 間距，**不能代表尾端連續丟包期間的中斷時間**。
因此尚無本環境下的 1 秒 UPF 恢復驗收證據，不再把反覆重跑當成穩定性修復。

程式驗證：19 項 Python 測試通過；SMF 的 factory、PFCP 與 SBI 套件 race 測試均通過。
端到端驗收的阻礙仍是反覆的 VM 秒級停頓；unit tests 通過不取代真實流量驗收。
本輪最後已切回 `ha.sh reset release`，關閉 UPF 恢復實驗設定，健康檢查 5/5 ping 通過。
來源版本與當時工作檔 SHA-256 清單見 `lab/results/source-manifest-20261207.json`；
各 repo 尚有未提交修改，單獨的 HEAD 不能代表本次測試來源。

## 23:16 後的環境與 IP allocator 驗證（2026-12-07）

工作目錄內的 `amf-comparison-rcu-fixed-20261207.json` 記錄三組 control/failover 均通過，
六輪最大採樣間隔 47.513–117.521 ms；先前 VM 停頓的失敗結果保留，不能當作目前環境仍失敗的證據。
這些是限定測試期間的觀察，不能推論任何長時間負載都已穩定。

SMF 的 UE IP allocator 已修正：先以 `To4()` 正規化位址，才能讀取 IPv4 整數。
原程式會把 16-byte `net.ParseIP` 結果的前四個 byte 當作地址，短資料也可能 panic。
現在 4-byte、16-byte 與 IPv4-mapped 格式可保留同一地址，重複保留會失敗，釋放會歸還正確位址；
非 IPv4、短資料及 IPv6 CIDR 均拒絕，且不更動既有分配。
SMF context/pool 與 SBI 套件的 race 測試通過，新的 binary 已用於後續實驗。

`upf-restoration-rcu-fixed-20261207.json` 是新環境第一次 UPF 恢復通過：
300 個 ping 收到 295 個，最大觀測回覆間隔 633.974 ms，最大採樣間隔 50.694 ms；
原 UE IP、Session reference、NAS COUNT 保留，無新增註冊／認證／Session 或 radio failure，
故障後 ping 與 N1/N2 Session 釋放均成功。這仍是 SMF 存活、單 VM、固定 endpoint 的恢復實驗，
不是 SMF 主備完成，也不是精確的單向中斷延遲量測。

新增 SMF 重啟基準測試：

```sh
bash ha/lab/ha.sh reset release
python3 ha/lab/smf_baseline.py --output ha/lab/results/smf-baseline-new.json
# 此測試故意破壞原 Session，結束後重建實驗
bash ha/lab/ha.sh reset release
```

測試確定 SMF 程序重啟後，量測既有 UE 流量，再以原 Session reference 要求釋放，
以免只看到 AMF 還保存 reference 就誤判 SMF 已恢復。基準未具備狀態恢復，預期服務連續性不通過。

後續兩輪使用相同設定、每輪重建 Session，也通過：

| 紀錄 | ping 收到／送出 | 最大觀測回覆間隔 | 最大採樣間隔 |
|---|---|---|---|
| `upf-restoration-rcu-fixed-20261207.json` | 295/300 | 633.974 ms | 50.694 ms |
| `upf-restoration-rcu-fixed-round2-20261207.json` | 295/300 | 618.491 ms | 72.584 ms |
| `upf-restoration-rcu-fixed-round3-20261207.json` | 297/300 | 418.733 ms | 78.756 ms |

三輪皆完成故障後 ping 與 Session 釋放，無重新註冊／認證／Session 重建，且沒有秒級停頓。
以上代表這三輪的限定範圍結果，仍不能宣稱任意故障或計費狀態都可恢復。

SMF 基準結果 `smf-restart-baseline-20261207.json`：確實重啟後僅收到 18/200 ping，
連續缺少 182 個回覆；原 UE IP、AMF reference 與 NAS COUNT 仍相同，但釋放原 Session 時
SMF 明確記錄 `SMContext[...] is not found`，UE 沒有收到 Release Command。
最大採樣間隔 88.758 ms、無 radio failure 或秒級停頓；這是 Session 狀態未恢復的失敗證據。
**SMF 主備仍未實作，allocator 修正與這個基準測試不能代替 Session checkpoint／接手。**

量測工具另增加 `reply_window_bounded`：第一個及最後一個 probe 都有回覆，才允許以
兩者之間的最大回覆間距判定 sampled 1 秒目標，避免尾端持續斷流卻因前段回覆很快而誤判通過。
22 項 Python 測試通過；SMF context/pool 與 SBI 套件 race 測試通過。

新增邊界判定後的實測 `upf-restoration-bounded-probe-20261207.json` 亦通過：
首尾 probe 皆收到回覆，295/300 ping，最大回覆間隔 619.520 ms，最大採樣間隔
67.350 ms。UE IP、Session reference、NAS COUNT 保留，無重新註冊／認證／Session
建立；故障後流量與釋放皆通過。這是採樣結果，並非精確的封包中斷時間或自動主備切換時間。

MongoDB 重新驗證 `db-primary-failure-stable-vm-20261207.json` 通過：終止 `db2`
主節點後，`db` 接任；同一 client 恢復 majority+journal 寫入並讀回故障前資料，
觀測寫入恢復時間 11,136.278 ms。舊主節點仍離線時，既有 UE ping 和刻意重啟 UE
後的新註冊／Session／ping 皆通過，既有 UE 沒有非預期重新註冊或建立 Session。
最大採樣間隔 65.501 ms，沒有秒級停頓；結束時三個副本已恢復。
這輪取代先前受 VM 停頓影響的驗收結論，但保留舊紀錄；不代表零寫入中斷或宿主故障容錯。
實驗環境目前保留 `database` 模式（三個 MongoDB 副本與 AMF 主備）。
故障測試結束後另執行 `bash ha/lab/lab.sh check` 通過，UE ping 5/5、零丟包。

## SMF 接手前置：持久化 PFCP 交易序號（2026-12-08）

SMF 新增可選的 `SMF_PFCP_SEQUENCE_DIR`。啟動時先取得該目錄的本機獨占鎖，
才建立 SMF app；未設定時維持原來的記憶體 allocator。這個鎖只保護使用同一個目錄的
程序，不是跨主機 fencing，也尚未實作等待接手的 SMF backup。

每批 4096 個 PFCP 序號在使用前，以 checksum、暫存檔、fsync、rename 及目錄 fsync
提交上限；重啟跳過上一批的剩餘序號，避免撞上 UPF 的舊交易快取。`Free` 不會讓
持久化模式重用序號。遺失已初始化的 state、checksum 錯誤、寫入失敗或第二個 owner
都拒絕繼續，不會自動清空紀錄。狀態目錄與檔案必須是私有的。

24-bit 空間用完後拒絕再發送新交易，**尚未實作安全繞回**。不能刪掉 state 來規避：
那可能重新使用 UPF 仍記得的交易序號。長期運行前需加入可驗證的 peer 快取等待／epoch
策略；目前是單 VM 實驗的接手前置功能，不是生產環境的無限期 allocator。

```bash
bash ha/lab/ha.sh reset sequence
python3 ha/lab/smf_baseline.py --output ha/lab/results/smf-sequence-baseline-new.json
bash ha/lab/ha.sh reset sequence
```

`reset sequence` 保留 `ha/runtime/pfcp-sequence`，不會隨新實驗清除交易序號。
以上 baseline 仍應回報 Session 連續性失敗，因為 Session checkpoint／restore 尚未實作。
不要把序號測試通過解讀為 SMF 主備通過。

Go race 測試涵蓋程序直接退出後重開、兩個 owner、跨批次並行分配、遺失／損壞／公開權限／
symlink state、寫入失敗、24-bit 耗盡，以及兩代 PFCP server 的實際 UDP 封包序號。
`internal/pfcp/...`、`pkg/utils/...` 與 `cmd/...` 測試通過，SMF binary 已重建。

實機紀錄 `smf-pfcp-sequence-20261208.json`：第二個 SMF 使用同一 state 目錄時，在
建立 app 前退出；原 SMF SIGKILL／啟動後，保留上限由 8192 前進至 12288。
同輪 `smf-sequence-restart-baseline-20261208.json` 仍為 18/200 ping、原 Context 查無資料、
釋放失敗；最大採樣間隔 60.540 ms，沒有 VM 停頓。序號保護通過，Session 接手未通過。
測試後已重建正常 Session，ping 5/5、零丟包。目前執行 `sequence` 模式（AMF 主備、
SMF 持久化序號、單一資料庫）；Replica Set 的獨立 volume 與先前驗收紀錄仍保留，
可用 `reset database` 切回資料庫驗證模式。

## SMF 穩定 Session 主備原型（2026-12-08，後續進度）

此節取代前文「SMF 主備未實作」的現況描述；舊基準與失敗紀錄保留。
新增 `smf` 模式，兩個 SMF 共用 `smf-endpoint` 的固定 SBI／PFCP 位址 10.203.0.2，
固定 NF instance ID，並在建立 app、NRF 註冊及監聽 socket 前取得本機 owner lock。
backup 等待原程序退出；不會在原 owner 存活時搶回服務。

`SMF_HA_STATE_DIR` 下的 checkpoint 保存 Session reference、UE IP、SEID／TEID、
PDR／FAR／QER／URR、PCC 與 tunnel 的共用物件關係、配置器的使用紀錄與游標、
UE 訂閱計數與 UDM profile、計費 reference 與 CHF invocation sequence。
SBI 請求及 Session lock 會先持久化 dirty marker；所有重疊工作結束且 graph 穩定後，
才寫入帶 checksum 的 checkpoint、fsync 並移除 dirty。殘留 dirty、損壞／遺失的紀錄，
以及設定或 NF ID 不符，都拒絕接手。

backup 還原後先以 PFCP Heartbeat 核對 UPF recovery timestamp；確認是同一個 UPF
程序後延續既有 association，不發出會清掉舊 Session 的 Association Setup。
UPF 不可用或 epoch 改變時拒絕啟動服務。PFCP Session Report handler 在此確認前不開放。

另修正兩個接手後操作需要的既有問題：CHF 請求原本一直使用 invocation sequence 0，
現改為每 Session 遞增並保存；PCF policy callback 原本不會在完成後回到 Active，
現只有 N4 成功後才回到 Active，UPF 拒絕時回覆 502 並保留未完成狀態。

重跑方式（每次換新的 output 檔名）：

```bash
bash ha/lab/ha.sh reset smf
python3 ha/lab/smf_takeover.py --output ha/lab/results/smf-takeover-new.json
python3 ha/lab/smf_allocations.py --output ha/lab/results/smf-allocations-new.json
python3 ha/lab/smf_policy_update.py --output ha/lab/results/smf-policy-new.json
```

第一個測試終止 active，檢查 backup 還原、300 個連續 ping、IP／reference／COUNT、
既有 Session 釋放與後續建立、CHF 更新／終止。第二個測試在原 Session 存活時建立另一個
Session，檢查 IP、TEID、CP／UP SEID、PDR／FAR／QER 及 charging ID 不重複，兩條連線都能
傳輸。第三個以實驗 PCF callback 改變既有 PCC precedence，檢查 N4 規則與 checkpoint
確實更新、原 Session 識別資料保留且流量正常；不是 UE 主動發起 QoS negotiation 的驗收。

目前限制：

- 單 VM、本機磁碟與共用 network namespace；端點容器及宿主故障不在此驗收內。
- 僅穩定、active IPv4 Session、單一 UPF 與 single-hop 路徑；ULCL、NR-DC、idle、handover、
  活躍 NAS／計費 timer、online quota 及 event exposure subscription 不可接手。
- 未完成的交易會拒絕接手，不會猜測遠端操作是否成功。SMF 與 UPF 同時失效尚未整合恢復。
- 此模式停用 AMF release replay；該 SMF response cache 尚未持久化，不能宣稱兩種故障可同時恢復。
- PFCP 收到的報告之回覆快取尚未持久化；CHF 請求成功不代表回覆遺失時的 usage exactly-once
  已獲保證。完整計費帳務一致性仍需另外驗收。
- 24-bit PFCP sequence 耗盡仍會停止分配；沒有自動繞回。失效的容器需重新啟動補回等待的 backup。

失敗紀錄 `smf-takeover-first-20261208.json`：backup 因設定中的隨機 fallback UUID 導致
指紋不同而拒絕還原。已改成使用實際固定 NF ID 計算指紋，並新增回歸測試。
`smf-takeover-second-20261208.json` 通過流量與 Session 操作，但當時判定尚未包含 CHF
HTTP 錯誤，不能作為計費通過證據；後續 `smf-takeover-charging-20261208.json` 已加入
計費終止成功與零 CHF HTTP 錯誤的條件並通過。

最終實機驗收（2026-12-08）：

- `smf-takeover-final-20261208.json`：正向接手通過，300/300 ping，既有識別資料保留，
  釋放及後續建立成功，CHF 終止成功且沒有計費 HTTP 錯誤。
- `smf-allocations-final-20261208.json`：兩個同時存在的 Session 資源不重複，
  各自可傳輸；釋放第二個後原 Session 保留。
- `smf-policy-after-takeover-20261208.json`：policy callback 回覆 204，PCC precedence、
  N4 路徑與 PDR 更新並持久化，原 Session 識別資料保留，流量正常。
- `smf-takeover-modified-session-20261208.json`：修改後再 SIGKILL backup，由原 SMF
  反向接手成功；300/300 ping，最大觀測回覆間隔 143.514 ms，非中斷時間上限保證。
  IP／reference／NAS COUNT 保留；釋放、CHF 終止及新 Session 連線通過。
  最大排程採樣間隔 71.473 ms，沒有達到測試門檻的 VM 停頓。

`smf-takeover-after-policy-20261208.json` 是未注入故障的 preflight 失敗紀錄。
新增／釋放第二個 Session 後，AMF checkpoint 的 `Ready=false`，原因為尚未達到它
支援的 settled session boundary。SMF checkpoint 已穩定且實際流量正常；本測試只終止
SMF，因此已移除「AMF 也必須可故障接手」的前置條件，仍比對 AMF UE／Session 資料並
記錄其 readiness。沒有修改 AMF 的 readiness 判定；此狀態下 AMF 故障接手仍待驗證。

收尾已啟動 `free5gc-smf-backup` 並確認它等待本機 owner lock；原 SMF 為 active，
持有一個乾淨的 Session checkpoint，`lab.sh check` 5/5 ping。現在是 `smf` 模式。
相關 Go race 測試通過；Python lab 測試共 26 個通過。

### 多 Session 釋放與依序接手（2026-12-08，後續進度）

已修復上節 AMF `Ready=false` 的釋放完成邊界：記錄 SMF 接受的 NAS Release Complete
及 N2 Release Response，收到 RELEASED 通知並移除 Context 後才重新檢查剩餘 Session。
缺少任一確認、Context 尚未移除或沒有剩餘 active Session 時，不開啟這個恢復邊界。
尚在釋放中的 Session 會阻擋 checkpoint，即使另一個 Setup 程序剛完成也一樣。
這不是任意交錯交易的恢復機制；中途故障仍保守拒絕接手。

`lab/results/core-takeover-first-20261208.json`：第二條 Session 建立／釋放後 readiness 恢復，
再依序終止 AMF、SMF，各自 300/300 ping；最大觀測回覆間隔分別為 133.830、154.403 ms，
沒有達門檻的 VM 停頓。兩次接手保留識別資料，後續釋放通過，SMF 的 CHF HTTP 錯誤為零。
測試使用同一輪 live 環境，沒有在兩次 NF 故障之間重建整個實驗。

```bash
bash ha/lab/ha.sh reset smf
python3 ha/lab/core_takeover.py --output ha/lab/results/core-takeover-new.json
```

相關 AMF context／GMM／NGAP／SBI processor race 測試通過；Python lab 測試 28 個通過。

### 共用整合環境（限定範圍驗收通過）

`ha.sh reset integrated` 同時啟用 AMF／SMF 主備、UPF 恢復及三成員 MongoDB Replica Set；
兩個 SMF 使用相同的恢復設定。`integrated_takeover.py` 依序驗證 UPF、AMF／SMF、資料庫，
前一段失敗就不注入後續故障。這個模式仍在單 VM 中，不提供節點故障隔離。

第一輪 `integrated-takeover-first-20261208.json`：UPF 恢復通過（296/300 ping，最大觀測
回覆間隔 518.921 ms）；第二條 Session 的資源與連線檢查通過，但 AMF readiness 未恢復，
因此沒有注入 AMF／SMF／DB 故障。找到 RELEASED callback 先於最後 SBI 回應到達的競爭，
已改為每個完成事件都重新檢查完整條件，並加入順序回歸測試。

另補強 SMF 的恢復邊界：從 UPF 失聯後保留 Session，到新 association 的全部規則恢復前，
整段保持 dirty；其他已完成請求不能發布新 epoch 配上舊規則的 checkpoint。
相關 AMF／SMF race 測試通過，整合實測需以後續結果為準。

第二輪 `lab/results/integrated-takeover-second-20261208.json` 全部階段通過：

| 階段 | 實測結果 |
|---|---|
| UPF 重啟並恢復規則 | 296/300 ping；最大觀測回覆間隔 520.546 ms；IP／Session reference／NAS COUNT 保留 |
| 第二條 Session 建立／釋放 | 資源無重複，兩條連線可傳輸；釋放後 AMF readiness 恢復 |
| AMF 接手 | 300/300 ping；最大觀測回覆間隔 133.984 ms；後續釋放通過 |
| SMF 接手 | 300/300 ping；最大觀測回覆間隔 127.186 ms；CHF HTTP 錯誤為零，後續釋放與新 Session 通過 |
| MongoDB 主節點故障 | 觀測寫入恢復 11111.743 ms；既有 Session 與主節點仍停止時的新 UE 均可傳輸；三成員已補回 |

整輪最大排程採樣間隔 59.561 ms，未達 VM 停頓門檻。以上回覆間隔是抽樣觀測，不是
任意負載下的中斷時間上限；資料庫切換也不是無中斷寫入。NF 故障依序發生，並非同時失效。
本輪最後刻意重新啟動 UE 以驗證資料庫讀取；不能把這次主動操作算成故障期間零重註冊的反例。

```bash
bash ha/lab/ha.sh reset integrated
python3 ha/lab/integrated_takeover.py --output ha/lab/results/integrated-takeover-new.json
```

建置指紋記錄於 `lab/results/integrated-build-20261208.json`（工作樹包含未提交修改）。
收尾已補回等待 owner lock 的原 SMF；backup AMF／SMF 為目前 active，原 AMF 為待命。
AMF checkpoint Ready、SMF checkpoint clean，均為一 UE／一 Session；現在執行 `integrated`
模式。Python lab 測試 29 個通過。多 UE、動態擴縮／排空及 Kubernetes 實際部署仍待完成。

### 多 UE 接手（兩 UE 限定範圍通過）

`multi-ue.yaml` 和 `multi_ue_takeover.py` 在 integrated 模式中加入第二個合成 UE，
檢查兩 UE 的資源不重複、同時傳輸、AMF／SMF 依序接手，以及接手後釋放 UE2 不影響 UE1。
兩個 UE 的測試結果分別記錄；不是重複執行單 UE 測試。

首輪 `multi-ue-first-20261208.json` 因 seed 掛載點位於唯讀 fixtures 目錄而失敗，
未啟動 UE2 或注入故障；已將掛載點移到容器根目錄下的獨立檔案。
第二輪 `multi-ue-second-20261208.json` 已有兩 UE／兩 Session，但 AMF readiness 未恢復，
故未注入故障。原因是 SBI middleware 將 UE2 的操作也視為撤銷所有 UE 的恢復資格。
已限定兩個確認過的單 UE 路徑（N1/N2 transfer、SM Context status notification）只影響
目標 UE；AMF status subscription 本身由原 checkpoint transaction 保存，不撤銷 UE。
未知路徑或無法找到目標 UE 時仍保守撤銷全部。相關 SBI／context／NGAP／GMM race 測試通過。

第三輪 `lab/results/multi-ue-third-20261208.json` 通過：

- 兩 UE 同時持有各一條 active IPv4 Session，IP、TEID、CP／UP SEID、PDR／FAR／QER、
  charging ID 不重複。
- AMF 接手時兩 UE 各 300/300 ping，最大觀測回覆間隔 116.251／115.971 ms。
- SMF 接手時兩 UE 各 300/300 ping，最大觀測回覆間隔 114.516／116.265 ms。
- 兩次接手的 Session reference、NAS COUNT、IP 及 SMF 識別資料保留；各 UE 的
  非預期重註冊、認證、Session 建立與 radio failure 均為零。
- 接手後刻意釋放 UE2，再確認它以新 reference 建立 Session；UE1 的原 Session 識別資料
  保留，兩條連線最後均 5/5 ping。最大排程採樣間隔 57.375 ms。

`multi-ue-third-postflight-20261208.json` 確認兩 UE／兩 Session checkpoint 穩定，
backup AMF／SMF 為 active，補回的原程序均等待 owner lock，沒有在本次啟動取得 owner。
目前環境是 integrated 加 ue2；重新 `reset integrated` 會停止並移除 ue2 容器。

```bash
bash ha/lab/ha.sh reset integrated
python3 ha/lab/multi_ue_takeover.py --output ha/lab/results/multi-ue-new.json
```

若沿用先前的主備切換環境，需用 `--amf-active`、`--smf-active` 指定實際 active 服務。
腳本會拒絕覆蓋結果檔，確認待命程序尚未取得 owner 後才注入故障。
Python lab 測試 31 個通過。這是兩 UE 的功能驗收，不是大量 UE 容量或任意並行交易驗收；
idle、handover、同時 NF 故障與計費 exactly-once 仍未涵蓋。

### 動態 UPF 擴容與排空（兩 UE 限定範圍通過）

沿用 SMF 的 `/upi/v1/upNodesLinks` 新增 API，加入
`PUT /upi/v1/upNodesLinks/{name}/drain`，body 為 `{"draining":true}` 或 `false`。
排空節點不接新 Session；舊 Session 不被搬移或釋放。回應包含 `allocatedAddresses`
及 `drained`，涵蓋尚未建立 PFCP 規則的 IP 預留。既有 DELETE 現在要求已排空、沒有
IP 配置或 PDR 規則，且至少保留一個 UPF；否則回覆 409，不再直接終止使用者連線。
ULCL 排空目前拒絕。移除後停止該 association lifecycle，避免背景程序重新建立它。

SMF checkpoint v2 保存執行中的拓樸及 draining 狀態，支援多個 UPF 各自承載 single-hop
Session。恢復時只對已有規則的 UPF 延續 association；空節點走一般建立流程。
新版本仍可讀 v1 checkpoint；舊 binary 不能讀 v2，不能直接對已產生 v2 的 state 降版。
修正拓樸匯出遺漏的 AN link／Addr／DNAI／PDU type，並統一動態新增和還原的 IP pool
邊界排除。預設 PCC 路徑改用該 Session 已選定的 PSA，避免不同 UPF 共用 DNN 快取時
把新 Session 的規則送到舊 UPF；明確 DNAI steering／ULCL 保留既有選路。

`upf-scale-first-20261208.json`：新增 UPF 後 UE2 建立 Session、舊 UPF 保留 UE1、
拒絕刪除 active UPF 均已觀察到；但 SMF checkpoint 未穩定，因此沒有注入 SMF 故障。
後續結果才可作為完整擴縮與接手的證據。

第二輪 `upf-scale-second-20261208.json` 的兩次 SMF 接手與 Session／拓樸檢查通過：
兩 UPF 接手時兩 UE 均 300/300 ping（最大回覆間隔 123.961／120.253 ms），
移除舊 UPF 後反向接手均 300/300（131.475／127.384 ms）。但獨立收尾檢查
`upf-scale-second-postflight-20261208.json` 發現舊 UPF 被重新啟動，因此不能視為
完整縮容成功。原因是 Compose `start` 在補回 SMF 時連帶啟動相依服務；已改為
只啟動查得的單一容器，並將「舊 UPF 在接手後仍停止」納入整輪通過條件。

重跑方式（會重建私有 lab 並清除其 checkpoint，保留結果檔）：

```bash
bash ha/lab/ha.sh reset integrated
python3 ha/lab/upf_scale.py --output ha/lab/results/upf-scale-new.json
```

排空不會即時搬移現有 Session。測試刻意由 UE1 釋放原 Session，再建立到 UPF2，
等待舊 UPF 沒有 IP 預留與 PDR 才刪除；這次主動釋放不代表無縫 Session 遷移。
UE2 的既有 Session 必須維持原識別資料。這是 UPF 擴縮，不是 AMF／SMF 水平分片。

第三輪 `lab/results/upf-scale-third-20261208.json` 全部通過：

| 階段 | 實測結果 |
|---|---|
| 新增 UPF2 並排空 UPF | UE1 留在原 UPF，UE2 使用 UPF2；刪除仍有 Session 的 UPF 回覆 409 |
| 兩 UPF 狀態下 SMF 接手 | 兩 UE 各 300/300 ping；最大觀測回覆間隔 165.741／119.598 ms；draining 狀態保留 |
| 舊 UPF 排空後移除 | UE1 主動釋放後轉用 UPF2；UE2 原 Session 識別資料保留；兩 UE 連線通過 |
| 移除後反向 SMF 接手 | 兩 UE 各 300/300 ping；最大觀測回覆間隔 114.007／121.600 ms；拓樸僅剩 UPF2，舊 UPF 仍停止 |

兩次接手均保留 Session reference、IP、NAS COUNT 與 SMF 識別資料，非預期重註冊、
認證、Session 建立及 radio failure 均為零。最大排程採樣間隔 82.669 ms，未達停頓門檻。
回覆間隔是本次抽樣觀測，並非任意負載下的故障時間上限。

`upf-scale-third-postflight-20261208.json` 獨立確認 AMF Ready、SMF clean、兩 UE／兩
Session 均在 UPF2、SMF backup 等待 owner、舊 UPF 停止及兩 UE 各 5/5 ping。
目前原 SMF 為 active；不要為了補待命而啟動整組相依服務。`reset integrated` 會回到
原單 UPF 環境。建置指紋見 `upf-scale-build-20261208.json`；工作樹尚未提交。
SMF context／SBI／consumer／processor race 測試通過；Python lab 測試 34 個通過。

### Kubernetes 基礎環境（NF 部署尚未驗收）

`ha/k8s/bootstrap.sh` 建立獨立的 `cndifp-ha` kind 單節點叢集，API 僅監聽
127.0.0.1；工具與 kubeconfig 留在專案的 ignored 目錄，不改預設 kubeconfig。
目前固定 kind v0.31.0、Kubernetes v1.35.0（映像摘要固定）、Helm v4.3.3；
工具以固定 SHA256 檢查，kubectl 從該固定節點映像取得。重跑 bootstrap 沿用既有叢集，
不會刪除或重建它。現有 Compose lab 與資料不被此腳本修改。

```bash
bash ha/k8s/bootstrap.sh
ha/k8s/tools/kubectl --kubeconfig ha/k8s/runtime/kubeconfig get pods -A
```

`lab/results/k8s-bootstrap-20261208.json` 記錄一個 Ready 節點與九個 Ready 基礎 Pod，
當次 restart count 均為零。這只證明叢集基礎元件啟動；尚未部署 free5GC HA chart，
也沒有證明 Kubernetes 下原 Session 接手、Pod 替換或儲存恢復。
接續工作是固定 NF 網路端點、主備共享 state／本機 fencing，以及實際故障驗收。

依據：[kind 固定版本與映像](https://github.com/kubernetes-sigs/kind/releases/tag/v0.31.0)、
[Pod 共用網路與儲存語意](https://kubernetes.io/docs/concepts/workloads/pods/)、
[Helm 安裝方式](https://helm.sh/docs/intro/install/)。同一 Pod 的主備可以共用網路命名空間，
但整個 Pod 消失仍會丟失 socket；不能用此部署方式宣稱 SCTP association 已跨 Pod 保存。

固定次要網路使用 Multus v4.3.2-thick（固定映像摘要）及 CNI bridge v1.10.0，
在 kind 節點建立 `ha-core` bridge、10.204.0.0/24，與 Compose 的 10.203.0.0/24 分開。
每個 NF 的 NetworkAttachmentDefinition 使用獨立的 host-local 單位址 pool；同一 NF
只能有一個持有位址的 Pod，AMF／SMF 主備預計在各自 Pod 內共用端點與 state。
這是單節點位址租約，不是跨節點 fencing。強制刪除尚未真正停止的 Pod 也未涵蓋。

```bash
bash ha/k8s/network.sh
python3 ha/k8s/network_check.py --output ha/lab/results/k8s-network-new.json
```

chart 目前部署 19 個固定網路定義，尚無 NF 工作負載。Helm lint 與重複 IP 拒絕測試
通過。`k8s-network-first-20261208.json` 在專用暫時 namespace 驗證 .240／.241 互通、
第二個 Pod 競爭同一位址得到 IPAM exhaustion、原 Pod 正常刪除後替代 Pod 取得相同 IP
並恢復 ping；測試資源已清除。腳本拒絕覆蓋既有結果，記錄測試與清理失敗。
使用專案內腳本重跑的 `k8s-network-second-20261208.json` 同樣通過全部條件，
測試 namespace 已清除；Multus DaemonSet 為 1/1 Ready。Python lab 測試 36 個通過。

初次使用 kind 匯入 Multus 映像時遇到 multi-platform digest 缺失；最終由 kubelet
直接拉取固定摘要成功，`network.sh` 不依賴該匯入路徑。上游部署依據：
[Multus quickstart](https://github.com/k8snetworkplumbingwg/multus-cni/blob/v4.3.2/docs/quickstart.md)。

### Kubernetes NF 首次部署（單 UE baseline 通過）

`k8s/prepare.py --output <新的目錄>` 從 integrated Compose 設定產生隔離 payload 與
Helm values，將 10.203.0.x 改為 10.204.0.x。它不複製活躍 AMF／SMF checkpoint 或
MongoDB volume；既有輸出目錄直接拒絕，避免覆寫正在掛載的 binary。合成訂閱仍沿用 lab fixtures。
`chart/templates/workloads.yaml` 以每個 NF 一個單副本 StatefulSet 部署，AMF／SMF
各含 active、backup 兩個容器，共用 Pod 網路與私有 state；OnDelete 更新策略避免 Helm
更新直接輪替持有 Session 的 Pod。state 目前位於 kind 節點 `/opt/cndifp/state/`，
可跨 Pod 重建保留，但不能抵抗 kind 節點刪除或 VM 故障。

第一次部署找到並修復兩個問題：

- hostPath DirectoryOrCreate 預設權限不符合 HA 0700 要求；加入 init container 設定私有權限。
- relay 後端 SCTP 原本未綁來源，會宣告次要 NF IP 與原生 Pod IP，AMF 因固定 relay 身分
  不符拒絕 NG Setup。已將後端初次連線與重新連線綁到前端 listener 的來源 IP，保留
  AMF 原本的嚴格檢查；SCTP reconnect race 測試也檢查只宣告該 IP。

另確認 UERANSIM gNB 初次遇到 relay 尚未就緒時不會自行重試；此次先完成 DB／核心 NF、
relay 與 seed，再重新啟動 gNB／UE 才建立連線。完整自動化部署仍需把這個順序做成
明確 gate，不能直接同時啟動所有 Pod 後僅看 Running。

`lab/results/k8s-baseline-first-20261208.json`：一 UE／一 Session，AMF Ready、SMF clean，
兩個 backup 都等待 owner。資料流量 100/100 ping，最大觀測回覆間隔 109.437 ms，
最大排程採樣間隔 30.976 ms。這次沒有注入故障，不是 Kubernetes HA 接手證據。
目前 17 組工作負載執行中，seed Job 完成；Compose lab 仍保留，兩者 DB／state 分開。
Python 測試 37 個及 relay race 測試通過。下一步完成部署腳本與 Kubernetes NF 接手實測。

### Kubernetes 容器接手（首輪單 UE 通過）

`k8s/takeover.py` 先檢查 checkpoint、基線流量及待命 owner，再從 Kubernetes 取得
active container ID，透過該 kind 節點的 containerd 注入 SIGKILL。AMF 通過才進行 SMF。
驗收同時核對 Pod UID、備機 container ID、原程序 restart count／新 ID 與等待 owner
紀錄；故障後不能出現額外有效 owner。結果檔以 exclusive create 建立，保留失敗紀錄。

`k8s-takeover-first-20261208.json` 通過：AMF、SMF 依序故障各 300/300 ping，最大
觀測回覆間隔分別 111.572／113.315 ms；Session reference、IP、NAS COUNT 與 SMF
識別資料保留，非預期重註冊、認證、Session 建立與 radio failure 均為零。
Pod 及備機容器未替換，原程序各由 kubelet 重啟一次並回到待命。最大排程採樣間隔
42.189 ms。`k8s-takeover-first-release-20261208.json` 額外確認接手後 UE 可主動釋放
原 Session、收到釋放命令、以新 reference 建立 Session 並 5/5 ping。

```bash
python3 ha/k8s/takeover.py --output ha/lab/results/k8s-takeover-new.json
# 兩 NF 都已由 backup 持有 owner 時，反向測試：
python3 ha/k8s/takeover.py --active backup --output ha/lab/results/k8s-takeover-reverse-new.json
```

目前腳本也把最後的主動釋放與重建納入整輪結果；這個主動操作與故障期間零重建分開記錄。
本驗收只涵蓋 Pod 與 relay 存活時的 NF 容器故障；不涵蓋整個 AMF／SMF Pod、relay、
Kubernetes 節點或 VM 同時消失。

`k8s-takeover-reverse-20261208.json` 反向接手也通過：AMF／SMF 各 300/300 ping，
最大觀測回覆間隔 114.491／112.342 ms；Session／COUNT 保留與非預期 UE 事件為零，
被終止的 backup 容器重啟後等待 owner。後續主動釋放、以新 reference 建立 Session 及
5/5 ping 通過。最大排程採樣間隔 38.959 ms。目前兩 NF 都由名為 active 的容器持有
owner，backup 等待；容器名稱僅是槽位，不是永久角色。Python lab 測試 39 個通過。

### Kubernetes 分階段自動部署（空白 state 實測通過）

`k8s/deploy.py` 已將手動步驟收斂為：檢查環境為空 → 匯入既有本機映像與隔離 payload →
三個 DB 及 Replica Set → NRF SBI → 核心 NF 單 owner／待命 → relay SCTP listener →
seed Job → gNB NG Setup → UE／checkpoint → 實際 ping。每段未通過即停止；不以
Container Running 代替後續協定檢查。它拒絕現存 StatefulSet 或非空 state，也不刪除資料。

目前 VM 的工具、Multus、Compose lab 設定及 binary 已準備；在**空白 Kubernetes lab**
中可使用下列命令（payload 目錄與結果檔都必須是新名稱）：

```bash
python3 ha/k8s/prepare.py --output ha/k8s/runtime/fresh-run
python3 ha/k8s/deploy.py --payload ha/k8s/runtime/fresh-run \
  --output ha/lab/results/k8s-deploy-new.json
```

首次建立 kind／Multus 仍先執行 `bootstrap.sh`、`network.sh`；prepare 的輸入是已準備
好的 integrated lab 設定、憑證及 binary。這不是從完全空白作業系統安裝所有 free5GC 原始碼
的工具。既有環境若需重測，先停止本 release 並確認全部 Pod 已刪除，再封存節點內
`/opt/cndifp/state`；不可在 NF 仍存活時移走 state。此次手動部署的 state 已封存到
`/opt/cndifp/archive/manual-first-state`，未刪除，也未更動 Compose 的 state／DB。

`k8s-deploy-first-20261208.json` 與 `k8s-deploy-first-postflight-20261208.json` 通過：
全新 state 完成 17 個工作負載，全部 Ready、restart count 均零，沒有手動重啟 gNB；
AMF／SMF 各只有 active 取得 owner，backup 等待，一 UE／一 Session，AMF Ready、
SMF clean，最後 5/5 ping。這是部署驗證，沒有在這輪重新注入故障。
Python lab 測試 41 個通過，包含既有工作負載拒絕修改與雙 owner 不可算就緒。

### Kubernetes UPF 恢復（單 UE 限定範圍通過）

`k8s/upf_recovery.py` 在基線流量與 checkpoint 就緒後，SIGKILL UPF 容器，由 kubelet
自動重啟；SMF 與 Pod 存活。驗證相同 Pod、新 UPF container、SMF 容器未變、PFCP
規則恢復紀錄、原 UE Session／IP／TEID／NAS COUNT，以及恢復後的主動釋放與重建。

首輪 `k8s-upf-first-20261208.json` 失敗：Pod 網路命名空間保留了舊 `upfgtp` 介面，
新 UPF 以 `open link: create: file exists` 退出並反覆重啟，SMF 正確保持 dirty。
流量未在觀測視窗內恢復，不能把故障前的短回覆間隔當成成功。已保留失敗紀錄。

新增 `k8s/upf-entrypoint.sh`，僅用於這個單容器、專用 UPF Pod：kubelet 已停止舊容器
後，檢查殘留 `upfgtp` 必須是 gtp5g 類型，才刪除並啟動新 UPF；同名非 gtp5g 介面
會拒絕操作。它不在共享宿主網路執行，也不是跨節點 owner fencing。刪除會清掉舊轉送
規則，後續依靠存活 SMF 還原；沒有把殘留核心狀態當成可持久化的 UPF checkpoint。

第二輪 `k8s-upf-second-20261208.json` 通過：296/300 ping，最大觀測回覆間隔
520.129 ms、連續缺少 4 個回覆，首尾 probe 都有回覆。原 Session reference、UE IP、
TEID 與 NAS COUNT 保留，沒有非預期重註冊、認證、Session 建立或 radio failure；
SMF 完成一條 Session 的規則恢復，後續主動釋放、新 reference 建立與 5/5 ping 通過。
最大排程採樣間隔 32.611 ms。這次符合 1 秒內的抽樣目標，不是所有負載下的時間上限。

```bash
python3 ha/k8s/upf_recovery.py --output ha/lab/results/k8s-upf-new.json
```

仍限 Pod 與 SMF 存活、穩定規則；offline usage gap／線上配額及同時 SMF 故障未恢復。
修正已納入 prepare 產生的新 payload，Python lab 測試 46 個通過。下一步驗收 Kubernetes
的 MongoDB 主節點故障，再擴大為多 UE、UPF 擴縮與跨 NF 整合流程。

### Kubernetes MongoDB 主節點無回應（限定範圍通過）

`k8s/db_failover.py` 使用 containerd pause 暫停 primary task；Pod 仍存在，原 primary
在所有服務檢查完成前都不恢復。這與 Compose 的 SIGKILL 情境不同，能測到 TCP 仍開著
但伺服器不處理請求的情況。持續 client 沿用相同連線，成功寫入都要求 majority+journal，
並讀取故障前的第一筆紀錄確認保留。成功選主本身不算寫入恢復。

第一輪 `k8s-db-first-20261208.json` 失敗：legacy mongo shell 沒有 socket read deadline，
送往暫停 primary 的請求持續等待，60 秒內沒有新 primary 的成功寫入證據，因此沒有
進行後續 UE 重啟；finally 已恢復三個成員。`wtimeout` 只限制伺服器的寫入確認等待，
不能替代 client 的網路讀取 deadline。

第二輪的驗證 client 明確使用 `socketTimeoutMS=3000`、`connectTimeoutMS=2000`。
`k8s-db-second-20261208.json` 通過：原 primary db3 暫停，db 成為新 primary，
觀測 majority 寫入恢復 23018.413 ms；既有 Session 5/5 ping，沒有非預期重註冊或
Session 建立。接著刻意替換 UE Pod，重新註冊、建立 Session 及 5/5 ping 通過，
並確認此時原 primary task 仍 PAUSED。最大排程採樣間隔 35.409 ms。

`k8s-db-second-postflight-20261208.json` 確認三個成員恢復為一 primary、兩 secondary，
AMF Ready、SMF clean、一 UE／一 Session。這不是無中斷寫入，也沒有證明所有 NF
進行中的 DB 請求都有適當 deadline 或可安全重試；本輪只驗證指定 client 和切換後 UE 流程。
故障前已在進行中的任意業務交易、計費一致性仍未涵蓋。

```bash
python3 ha/k8s/db_failover.py --output ha/lab/results/k8s-db-new.json
```

寫入 probe 現由 Compose 與 Kubernetes 共用 `lab/db_failover.py:continuity_script`，
避免兩邊使用不同的 durability 條件。Python lab 測試 48 個通過。後續推進兩 UE 與
UPF 擴縮的 Kubernetes 驗收，再統整成一輪跨 NF 流程。

### Kubernetes 兩 UE 接手（限定範圍通過）

`k8s/multi_ue.py` 讀取目前 Helm values，在保留原 UE 與 NF Pod 的情況下，加入
第二個合成訂閱與 UE2（固定 10.204.0.52）。獨立 payload 儲存其設定與 seed Job；
已有 UE2 時拒絕覆寫。AMF／SMF 接手共用 `takeover.py`，它現在檢查 checkpoint 中
UE 身分一一對應，並對每個 UE 同時啟動流量量測，不以總 Session 數量代替驗證。

`k8s-multi-first-20261208.json` 通過：

- 兩 UE 的 IP、TEID、CP／UP SEID、PDR／FAR／QER 與 charging ID 不重複。
- AMF 接手時兩 UE 各 300/300 ping，最大回覆間隔 112.468／110.241 ms。
- SMF 接手時兩 UE 各 300/300 ping，最大回覆間隔 111.182／111.997 ms。
- 兩次均保留 Session reference、IP、NAS COUNT 與 SMF 識別資料；非預期重註冊、
  認證、Session 建立與 radio failure 均為零。Pod 與備機 container ID 保留，原程序
  由 kubelet 重啟後回到待命。
- 接手後刻意釋放 UE2、以新 reference 建立 Session，UE1 原 Session 識別資料保留；
  最後兩 UE 各 5/5 ping。最大排程採樣間隔 42.730 ms。

`k8s-multi-first-postflight-20261208.json` 確認兩 UE／兩 Session checkpoint 穩定，
原 active 槽位都等待 owner；目前 AMF／SMF 實際 owner 都是 backup 槽位。

```bash
# 從一 UE、兩 NF active 槽位持有 owner 的環境開始：
python3 ha/k8s/multi_ue.py --payload ha/k8s/runtime/ue2-new \
  --output ha/lab/results/k8s-multi-new.json
```

`--active backup` 可指定兩 NF 均由 backup 持有 owner 的起始情況；角色不符會在注入
故障前拒絕。Python lab 測試 50 個通過。這仍是兩 UE 的功能驗收，不是容量測試；
整個 Pod／relay／節點失效、idle／handover 與任意交錯交易尚未涵蓋。


### Kubernetes UPF 擴容與排空（限定範圍通過）

`k8s-scale-first-20261208.json` 與獨立 postflight 通過。`k8s/upf_scale.py`
新增 UPF2、將舊 UPF 標記 draining，確認有 Session 時 DELETE 回覆 409。
刻意釋放 UE2 後，新 Session 使用 UPF2，UE1 保留在原 UPF。
第一次 SMF 接手兩 UE 各 300/300 ping，最大回覆間隔 109.535／113.614 ms；
draining 狀態保留。再刻意釋放 UE1，確認舊 UPF 已排空才刪除拓樸和 workload。
第二次 SMF 接手兩 UE 各 300/300 ping，最大回覆間隔 110.804／113.539 ms，
舊 UPF 維持移除。最大排程採樣間隔 38.430 ms。

這是新 Session 分配與安全排空，不是既有 Session 無縫遷移；兩次主動釋放均驗證
另一 UE 的 Session 識別資料保留。獨立 postflight 確認兩 UE／兩 Session、
AMF Ready、SMF clean、拓樸只剩 UPF2、舊 UPF workload 不存在。

```bash
# 從兩 UE 都在原 UPF、SMF backup 槽位持有 owner 的環境開始：
python3 ha/k8s/upf_scale.py --payload ha/k8s/runtime/scale-new \
  --output ha/lab/results/k8s-scale-new.json --active backup
```

`k8s/integrated.py` 串接同一環境的 UPF 恢復、AMF／SMF 接手、釋放、DB
主節點暫停、兩 UE 接手、UPF 擴縮；任一步失敗即停止後續故障注入。
它要求乾淨部署後的一 UE 環境，不會自行清除既有實驗資料，並從目前 container
啟動後的 log 辨識各 NF owner。54 個 Python 測試通過，含故障流程停止與
owner 不明時拒絕注入。整輪實測結果另行記錄，不以各別階段通過代替。

```bash
python3 ha/k8s/integrated.py --payload ha/k8s/runtime/integrated-new-stages \
  --output ha/lab/results/k8s-integrated-new.json
```


### Kubernetes 整輪跨 NF 驗收（限定範圍通過）

`k8s-integrated-first-deploy-20261208.json` 從空白狀態部署成功。
原實驗資料先在停止 workloads 後封存於 kind node 的
`/opt/cndifp/archive/before-integrated-first`，沒有刪除 checkpoint 或 DB 資料；
Compose 環境不變。其後 `k8s-integrated-first-20261208.json` 在同一環境依序通過：

| 階段 | 觀測結果 |
|---|---|
| UPF container 故障恢復 | 最大 ping 回覆間隔 930.899 ms，連續遺失 8 個 probe，首尾有回覆；接手後釋放／重建成功 |
| AMF／SMF 接手（單 UE） | 各 300/300 ping，最大間隔 115.823／109.650 ms |
| 接手後 Session 釋放 | 新 reference、後續流量通過 |
| DB primary 暫停 | majority 寫入恢復 23985.375 ms；既有流量、新註冊 UE 及三成員恢復通過 |
| AMF 接手（雙 UE） | 各 300/300 ping，最大間隔 109.455／110.794 ms |
| SMF 接手（雙 UE） | 各 300/300 ping，最大間隔 110.050／113.816 ms |
| 兩 UPF 承載時 SMF 接手 | 各 300/300 ping，最大間隔 115.818／115.017 ms |
| 舊 UPF 排空移除後 SMF 接手 | 各 300/300 ping，最大間隔 112.149／112.893 ms |

全輪最大排程採樣間隔 40.320 ms。`k8s-integrated-first-postflight-20261208.json`
確認兩 UE／兩 Session、AMF Ready、SMF clean、兩 NF active 槽位持有 owner、
兩 Session 均使用 UPF2、舊 UPF 不存在，DB 一 primary／兩 secondary 健康。

930.899 ms 只是這次採樣的回覆間隔，接近 1 秒門檻，不能當作保證的最壞恢復時間。
本輪是依序故障；不證明同時故障、整 Pod／relay／節點失效或任意未完成交易安全。
UPF 排空中仍使用刻意 Session 釋放／重建，不能算原 Session 無縫遷移。
後續驗收門檻仍包括計畫性 AMF／SMF 移除、Pod 生命週期、故障拒絕邊界與
原始架構比較；跨宿主 fencing 與實體故障域須另備環境。


### 計畫性關閉驗收（進行中）

新增 `k8s/planned.py`：從兩個穩定 UE 開始，辨識 owner，依序對 AMF／SMF
發送 SIGTERM，驗證 exit code 0、原 Session 識別資料與 NAS COUNT、每 UE
300 個 ping、原程序回到待命，以及後續 UE2 釋放不影響 UE1。
這仍保留 Pod 與 relay；不是永久縮容或整 Pod 移除。

`k8s-planned-first-20261208.json` 失敗：AMF 正常關閉時撤銷 RAN 狀態，
checkpoint 變成 `UE RAN procedure pending or disconnected`，雙方隨後拒絕啟動。
未繼續 SMF 故障注入。失敗 state 在所有 Pod 停止後封存於 kind node
`/opt/cndifp/archive/planned-first-failed`，未刪除 dirty 或改寫 checkpoint。

AMF 修正：HA 模式關閉不送出邏輯 AMF 不可用通知或撤銷 NRF 身分；
NGAP 本機停止後不把讀取結束當成遠端 RAN 斷線，避免關閉 callback 撤銷 readiness。
正常停止 listener、scheduler 並等候 heartbeat 結束，仍保留 owner lock 到程序退出。
context／NGAP service／service race 測試通過；Python 56 個測試通過。
修正的實際 SIGTERM 結果需由第二輪驗收確認。


第二輪 `k8s-planned-second-20261208.json`：AMF 正常退出及備機接手通過，
兩 UE 各 300/300 ping（最大間隔 111.546／113.626 ms），Session reference、
NAS COUNT、IP 識別資料保留，沒有非預期 UE 事件。
SMF 階段失敗：原程序 exit code 0，但關閉 PFCP monitor 的 context cancellation
走到 `releaseAllResourcesOfUPF`，兩 UE 各出現兩次 Session establishment；
探測首尾不完整，不能將其短暫回覆間隔當成中斷時間。整輪仍標為失敗。
SMF 修正本機 HA owner 關閉時保留 UPF Session，並保留邏輯 NRF 身分；
第三輪驗收尚待完成。


第三輪 `k8s-planned-third-20261208.json` 及獨立 postflight 通過：

- AMF SIGTERM：exit code 0，兩 UE 各 300/300 ping，最大間隔 112.319／110.509 ms。
- SMF SIGTERM：exit code 0，兩 UE 各 300/300 ping，最大間隔 112.345／112.763 ms。
- 兩次接手均保留 reference、NAS COUNT 與 SMF Session 識別資料；非預期註冊、
  認證、Session establishment、radio failure 全為零；原 owner 重啟後待命。
- 接手後刻意釋放 UE2，替換 Session 可通且保留 UE1 原 Session。
- 最大排程採樣間隔 37.509 ms。postflight 確認 AMF Ready、SMF clean、
  兩 UE／兩 Session、兩 NF backup 槽位持有 owner、active 待命，兩 UE 各 5/5 ping。

`k8s-planned-third-build-20261208.json` 保存此次 AMF／SMF binary SHA-256。
AMF context／NGAP service／service 與 SMF processor race 測試通過；
SMF service／utils 套件可編譯但沒有單元測試，本次關閉行為以實際雙 UE 驗收驗證。
Python 57 個測試通過。前兩輪失敗紀錄保留；第二輪 state 封存於 kind node
`/opt/cndifp/archive/planned-second-failed`。

```bash
# 已有兩個穩定 UE；自動辨識各 NF owner：
python3 ha/k8s/planned.py --output ha/lab/results/k8s-planned-new.json
```

這只證明穩定 Session 下同 Pod 的正常 owner 終止與備機接手；
不包含永久移除副本、整 Pod 替換、relay／節點故障、任意進行中交易的正常關閉。
另外 AMF 待命程序仍使用阻塞 flock，SIGTERM 的取消等待尚需改善及驗收。


### 待命程序正常退出（通過）

AMF `OpenHA` 改為接受 application context，以非阻塞 flock 加可取消等待取得
owner；取消等待會關閉檔案、正常返回，不註冊 NRF 或建立 checkpoint。
SMF 亦在嘗試鎖定前檢查取消，CLI 將取消等待視為正常退出。
測試包含鎖已被持有時取消、取消後不修改 checkpoint、取消後鎖可再次取得，
以及一開始就取消時不能取得空閒鎖。相關 Go race 測試通過。

`k8s-standby-first-20261208.json` 在乾淨雙 UE 環境通過：

| 階段 | 每 UE probe | 最大回覆間隔（UE1／UE2） |
|---|---|---|
| AMF standby SIGTERM | 各 100/100 | 109.080／110.843 ms |
| SMF standby SIGTERM | 各 100/100 | 116.671／111.987 ms |
| AMF owner SIGTERM | 各 300/300 | 112.820／113.576 ms |
| SMF owner SIGTERM | 各 300/300 | 113.144／110.932 ms |

待命退出為 exit code 0，owner container ID 不變，待命容器重啟一次後回到等待；
Session reference、NAS COUNT、SMF 識別資料保留。隨後正常 owner 接手與
UE2 釋放檢查亦通過，最大排程採樣間隔 35.255 ms。
`k8s-standby-first-postflight-20261208.json` 獨立確認 AMF Ready、SMF clean、
兩 UE／兩 Session、兩 NF backup 槽位持有 owner、active 待命。
Binary SHA-256 見同前綴 `build` 結果；Python 58 個測試通過。

```bash
python3 ha/k8s/planned.py --standby-first --output ha/lab/results/k8s-standby-new.json
```

這仍是容器生命週期驗收，不等同永久縮容或 Pod 替換；下一步需將同一 Pod 的
主備一起終止，再驗證新 Pod 的固定端點、checkpoint 與原 Session 接手。


### AMF／SMF 整 Pod 正常替換（同節點通過）

`k8s/pod_replace.py` 依序正常刪除 AMF、SMF Pod，兩個容器一起終止，
由 StatefulSet 建立新 Pod；不使用 force delete。使用現有 local state，
確認新 Pod UID、固定 secondary IP、恢復 log、Session reference／NAS COUNT／
SMF 識別資料，以及 relay／UPF／兩 UE 的 Pod UID 保留。
每次替換後再刻意釋放並重建 UE2 Session，要求 UE1 原 Session 保留，
避免只用存活的 UPF 資料面推論控制面已恢復。

`k8s-pod-first-20261208.json` 通過：

| 替換 | 觀測穩定 checkpoint 恢復 | 每 UE ping | 最大回覆間隔（UE1／UE2） |
|---|---|---|---|
| AMF Pod | 3961.639 ms | 各 600/600 | 119.090／112.184 ms |
| SMF Pod | 3350.585 ms | 各 600/600 | 121.120／112.314 ms |

兩階段均無非預期 registration、authentication、Session establishment、radio failure。
固定端點維持 AMF 10.204.0.18、SMF 10.204.0.2；最大排程採樣間隔 40.015 ms。
`k8s-pod-first-postflight-20261208.json` 獨立確認兩 UE／兩 Session、AMF Ready、
SMF clean、兩 NF active 槽位持有 owner、backup 待命及固定端點。
此次 binary 同 `k8s-standby-first-build-20261208.json`；Python 60 個測試通過。

```bash
# 需要兩個穩定 UE，原 UPF、relay 存活：
python3 ha/k8s/pod_replace.py --output ha/lab/results/k8s-pod-new.json
```

恢復時間由送出 delete 起算到觀測到新 Pod owner 和穩定 checkpoint，包含 API 與
輪詢開銷；不是所有控制請求的延遲上限，也不能以零 ping 遺失稱為控制面無中斷。
這是同節點的正常替換，不包含強制刪除、網路隔離、節點毀損或共享 state 遺失。
relay 仍為單點；永久縮容及相關故障邊界仍須後續驗收。


### AMF／SMF 主備副本縮減與恢復（通過）

`k8s/nf_scale.py` 將 Helm desired containers 從 active＋backup 改為只保留
backup 槽位，透過正常 Pod 替換接手既有 Session，然後恢復兩容器配置。
這次被移除的 active 不會由 kubelet 自動重啟；並非單純 kill container。
每一步檢查 desired／running containers、單一 owner、端點與 Session 身分，
再刻意釋放重建 UE2，確認 UE1 原 Session 保留。

`k8s-nf-scale-first-20261208.json` 通過，每階段兩 UE 均各 600/600 ping：

| 階段 | 觀測 checkpoint 恢復 | 最大回覆間隔（UE1／UE2） |
|---|---|---|
| AMF 兩容器 → 一容器 | 3549.525 ms | 128.214／133.090 ms |
| SMF 兩容器 → 一容器 | 3231.931 ms | 114.082／112.582 ms |
| AMF 一容器 → 主備 | 3093.251 ms | 115.881／113.941 ms |
| SMF 一容器 → 主備 | 3473.526 ms | 114.164／114.406 ms |

每階段無非預期 UE 註冊／認證／Session 建立／radio failure，Session reference、
NAS COUNT 與 SMF 識別資料保留。最大排程採樣間隔 34.317 ms。
`k8s-nf-scale-first-postflight-20261208.json` 確認 Helm 與實際 Pod 均恢復
active＋backup，active 槽位持有 owner，backup 待命，AMF Ready／SMF clean，
兩 UE／兩 Session。Python 62 個測試通過，binary 同 standby-first build。

```bash
python3 ha/k8s/nf_scale.py --payload ha/k8s/runtime/nf-scale-new \
  --output ha/lab/results/k8s-nf-scale-new.json
```

這是單一邏輯 NF 的 HA 副本維護，不是 AMF／SMF 水平分片或跨邏輯 NF 的
Session 成組遷移；增加 backup 不會分擔 Session 負載。單容器期間沒有待命副本。
同節點 shared state、固定端點、relay 與 UPF 存活仍是前提。
流程在失敗時停止後續 workload 變更，需依保留的 values 與實際狀態決定恢復，
不能未檢查 checkpoint 就自動覆寫失敗環境。


### Checkpoint 拒絕啟動邊界（八案例通過）

檢查發現 AMF 原先將 checkpoint 遺失當成全新啟動。現在初次啟動先保存空的
checkpoint，再落盤 `initialized`；有效舊 checkpoint 可升級並建立此標記。
已初始化但 checkpoint 遺失時拒絕啟動，對齊 SMF 的保守恢復行為。
單元測試驗證全新狀態、遺失 checkpoint、正常讀取、初始落盤順序及既有拒絕條件。

`k8s/checkpoint_refusal.py` 使用實際 AMF／SMF binary 與目前設定，在
`--network none` 容器中掛載獨立合成 state，測試 missing、dirty、malformed JSON、
checksum mismatch。每案要求非零退出、對應拒絕原因、未公布 owner，dirty 不被清除。
不複製或修改真實 UE checkpoint；測試容器使用目前 UID，避免 root 暫存檔案。

`k8s-checkpoint-refusal-first-20261208.json`：八項功能檢查成功，但 root 建立的
暫存目錄無法由主程序清理，整輪標為失敗；殘留已於第二輪後清理。
`k8s-checkpoint-refusal-second-20261208.json`：八項及收尾均通過。
這是啟動拒絕驗收，不代表進行中的任意交易可恢復或所有檔案系統故障皆已涵蓋。

`k8s-checkpoint-upgrade-first-20261208.json`：新 AMF 在既有雙 UE checkpoint 上
正常替換 Pod，觀測恢復 3498.566 ms，兩 UE 各 600/600 ping，最大間隔
114.065／112.428 ms。reference、NAS COUNT、SMF 識別資料保留，無非預期 UE
事件，initialized 已建立，後續 UE2 釋放保留 UE1。最大排程採樣間隔 35.228 ms。
新 binary 已部署並更新 `bin/amf-ha`，SHA-256 見 `k8s-checkpoint-build-20261208.json`。
Python 63 個測試及相關 AMF race 測試通過。

```bash
python3 ha/k8s/checkpoint_refusal.py --amf-binary bin/amf-ha --smf-binary bin/smf \
  --output ha/lab/results/k8s-checkpoint-refusal-new.json
```

initialized 與 checkpoint 都被刪除時，無法與真正空白 state 區分；需要獨立外部
資料生命週期管理才能辨識整個 state 遺失。此標記不是備份或跨節點 fencing。


### 寫入失敗邊界（指定情境通過）

`k8s-checkpoint-readonly-first-20261208.json`：AMF／SMF 的 state 以唯讀方式
掛載於無網路測試容器，兩者均因 owner lock 儲存不可寫而非零退出，未公布 owner。
連同 missing、dirty、malformed、checksum，10 個實際 binary 案例通過。
這驗證的是啟動儲存不可寫，不能代替運作中的 checkpoint 寫入失敗測試。

另新增 AMF／SMF `internal/context/ha_write_failure_test.go`：測試子程序直接
執行真實 transaction/activity 邊界，以目錄佔用目標檔名讓 atomic rename 確定失敗，
避免以 root 執行時 chmod 注入無效。驗證：

- 無法寫入 dirty：程序 fatal 退出，下一個業務操作標記不得建立。
- 無法提交 checkpoint：程序 fatal 退出，已寫入的 dirty 仍存在。
- AMF 後續載入拒絕失敗交易；SMF 既有 save 測試另驗證提交失敗不移除 dirty，
  啟動拒絕 dirty 已由實際 binary 測試涵蓋。

兩個 context 套件 race 測試通過，摘要為 `checkpoint-write-failure-20261208.json`。
Python 63 個測試通過。本輪沒有修改 NF 生產程式，也未改動執行中 checkpoint；
binary 與前輪相同。未模擬實體磁碟斷電、fsync 回報成功但資料毀損、所有 ENOSPC
時間點或共享磁碟跨節點鎖失效，不能將這些結果推廣為所有儲存故障皆可恢復。


### AMF＋SMF 近同時 owner 故障（正反兩輪通過）

`k8s/paired_failure.py` 讓兩個既有 takeover 流程在各自完成 baseline／standby
檢查後通過同一 barrier，再由兩個執行緒發送 SIGKILL；任何一方 preflight 失敗會
中止 barrier，阻止另一方單獨注入。分別記錄命令開始與返回的 monotonic 時間，
要求兩次命令總跨度低於 1 秒。這不是精確到同一 CPU 時刻的故障，也不能代表
所有故障順序與時間差；不以命令時間當作服務恢復時間。

`k8s-paired-first-20261208.json` 與 `k8s-paired-reverse-20261208.json` 通過：

| 輪次 | 故障命令總跨度 | AMF 探測最大間隔（UE1／UE2） | SMF 探測最大間隔（UE1／UE2） |
|---|---|---|---|
| 正向 | 73.308 ms | 129.994／119.898 ms | 110.050／111.304 ms |
| 反向 | 78.359 ms | 110.563／110.149 ms | 109.406／116.322 ms |

每輪每個 NF 流程各對雙 UE 發送 300 個 ping，全部收到回覆；同一 UE 因此有
兩組並行 probe。reference、NAS COUNT 與 SMF Session 識別資料均保留，
非預期註冊／認證／Session 建立／radio failure 均為零。原 owner 由 kubelet
重啟後待命，兩輪間及第二輪後刻意釋放 UE2，確認新 reference 及 UE1 保留。
最大排程採樣間隔分別 27.506、29.702 ms。

`k8s-paired-postflight-20261208.json` 確認 AMF Ready／SMF clean、兩 UE／兩 Session、
兩 NF active 槽位持有 owner、backup 待命。Python 64 個測試通過，包含其中一方
preflight 失敗會阻止另一方注入。NF binary 同 `k8s-checkpoint-build-20261208.json`。

```bash
python3 ha/k8s/paired_failure.py --output ha/lab/results/k8s-paired-new.json
```

本輪 Pod、共享資料、relay、UPF 與 DB 存活；未驗證 SMF＋UPF 同時失效。
後者會改變 UPF recovery epoch，目前 SMF 接手對變動 epoch 採拒絕策略，
需要獨立驗證及實作規則恢復，不能援用本輪通過結果。


### SMF＋UPF 故障恢復擴充（驗證中，尚未通過）

候選 SMF 在 `SMF_HA_RESTORE_UPF=1` 且接手時觀測到更新的 UPF epoch 時，
先開啟跨整個恢復的 dirty 邊界、檢查所有 Session 的穩定規則，再發送一次
Association Setup 並確認 Cause 與 epoch，重建規則完成後才提交 checkpoint。
舊 epoch、setup 期間 epoch 再變、拒絕與不確定回覆都拒絕，不能盲目重試有副作用的
Session establishment。第二版在 UPF 短暫不可達時只重試無副作用 heartbeat，最多 3 秒；後續重複故障暴露此期限不足，修正見下段。

`k8s-smf-paired-upf-upgrade-20261208.json` 證明第一版候選在 UPF 存活時一般接手
成功，雙 UE 各 600/600 ping；這不是組合故障通過證據。
`k8s-paired-upf-first-20261208.json` 組合故障失敗，命令跨度 81.809 ms：
UE2 回覆間隔 838.730 ms，但 UE1 連續遺失 595 個 probe 且尾端無回覆；
預期 standby 先因 heartbeat timeout 退出，重啟的原 owner 只重建 1 個 Session。
不得以 UE1 初期短暫回覆間隔推論恢復成功，整輪保持 failed。

診斷發現舊 Session 使用 FQDN NodeID，checkpoint runtime topology 卻轉成 IP，
嚴格 NodeID 比對漏收該 Session；PFCP Report 查找另受 IPv4 位元組表示差異影響。
第二版候選保留匯出的 FQDN、驗證並統一還原的 PFCP NodeID，UPF 查找採 IP 值比較。
加入原始／較舊／變更 epoch、setup 拒絕或逾時、Session 逾時、不穩定規則、
FQDN／IP 還原與 IPv4 表示差異測試；context／processor／PFCP message race 通過。
Python 65 個測試通過。第一輪失敗 state 封存於 kind node
`/opt/cndifp/archive/paired-upf-first-failed`，第二輪從乾淨雙 UE 部署、先 roundtrip
SMF Pod，再進行組合故障；結果未出爐前不得聲稱此組合已完成。


第二輪 `k8s-paired-upf-second-20261208.json` 通過，前置乾淨部署與 SMF Pod
checkpoint roundtrip 均通過。兩次故障命令跨度 87.345 ms，SMF 備機原容器接手，
UPF container 重啟一次，兩個 Session 均在 SBI 開始服務前完成規則恢復。
UE1／UE2 最大回覆間隔 513.310／514.421 ms，各連續遺失 4 個 probe，首尾有回覆。
AMF reference、NAS COUNT、Session reference、IP、TEID、ChargingID 保留，
無非預期註冊／認證／Session 建立／radio failure。UPF 的 Remote SEID 可重新配置，
不把舊 UP SEID 不變當作此類恢復的必要條件。
後續刻意釋放 UE2、新 Session 流量成功，UE1 原 Session 保留。
最大排程採樣間隔 31.760 ms。

`k8s-paired-upf-second-postflight-20261208.json` 獨立確認兩 UE／兩 Session、
AMF Ready、SMF clean、SMF backup 持有 owner、兩個 PFCP NodeID 與拓樸一致、
兩 UE 各 5/5 ping。Binary SHA-256 見同前綴 build 檔案；修正版已更新 `bin/smf`。

```bash
python3 ha/k8s/paired_upf.py --output ha/lab/results/k8s-paired-upf-new.json
```

這是單次指定雙 UE、單 UPF、穩定 checkpoint 的組合故障通過，不是任意交易或
所有故障順序的證明；epoch 相同的不可辨識重啟、完整線上配額、遺失 usage、
不確定 PFCP 回覆後的自動續作仍未涵蓋。dirty 保留時維持拒絕接手，不強制清除。


### 重複 SMF＋UPF 故障與 kubelet backoff（2026-12-08）

`k8s-paired-upf-reverse-20261208.json` 保留失敗結果：兩 UE 最大回覆間隔約
14.791 秒，141 個連續 probe 無回覆，原 Session 最終恢復，但預期接手的
SMF container 也重新啟動，故功能與 1 秒門檻均未通過。Kubernetes 事件顯示
UPF `BackOff`，20:19:17Z 結束、20:19:31Z 重啟；SMF 原本每等待 3 秒即退出，
又引入額外重啟。排程採樣最大間隔 30.797 ms，這輪沒有支持 VM 秒級停頓的證據。

修正讓 `SMF_HA_RESTORE_UPF=1` 的接手者在 SBI 開放前持續保留本機 owner，
僅重試受 PFCP transport timeout 限制的 heartbeat，可由應用程式 context 取消。
沒有重試結果不確定的 Association Setup／Session Establishment。
此修正避免 SMF 因 UPF 延遲重啟而反覆退出，不能消除 kubelet 的重啟退避。
context／processor race 測試通過，並新增等待期間取消的測試。

`k8s-smf-peer-wait-upgrade-20261208.json` 是部署前掛載名稱檢查失敗，未修改服務；
主備使用不同 volume 名稱、指向相同 binary，修正部署腳本同時更新兩者。
`k8s-smf-peer-wait-upgrade-second-20261208.json` 升級通過：兩 UE 各 600/600 ping，
最大回覆間隔 118.289／127.447 ms，checkpoint 恢復觀測 4.802 秒；後續 UE2
釋放及重建成功、UE1 保留原 Session。這不是重複組合故障已通過的證據。


`k8s-paired-upf-wait-20261208.json` 的修正版重複故障結果：
`functional_passed=true`、`standby_container_preserved=true`，兩個原 Session 在
SBI 開放前恢復，reference／NAS COUNT／IP／TEID 保留，無額外註冊、認證或
Session 建立，後續 UE2 釋放及重建通過。命令跨度 89.206 ms。
但 UE1／UE2 最大回覆間隔 26574.241／26574.700 ms，各連續遺失 254 個 probe，
因此 `sampled_gap_below_1s=false`、整輪 `passed=false`。排程採樣最大間隔
33.364 ms。等待修正解決 SMF 連鎖重啟；目前依靠 kubelet 重啟單一 UPF 的部署，
不能承諾重複故障均在 1 秒內恢復，不能用先前單次約 514 ms 的通過覆蓋此結果。


`k8s-paired-upf-wait-runtime-20261208.json` 保存 UPF 實際結束／啟動時間
20:27:02Z／20:27:28Z 與 kubelet BackOff 事件，確認重啟等待約 26 秒。
`k8s-paired-upf-wait-postflight-20261208.json` 再次切換 SMF 通過：兩 UE
各 300/300 ping，恢復後 checkpoint 可交接，UE2 再次釋放及重建成功、UE1
保留原 Session，最後兩 UE 各 5/5 ping、兩 Session、SMF active owner。
目前部署及 `bin/smf` SHA-256 為
`0570b579d3c600659dd7b1221b54345f105090ecdfa5300f1174056128783511`。

下一項須處理 UPF 快速恢復部署的重複故障限制，並繼續 AMF idle／其他交易、
relay 故障邊界及容量驗收；不能將本輪功能恢復視為全案完成。


### 縮短實驗叢集的 kubelet 重啟退避（2026-12-08）

依 Kubernetes 1.35 的 [Pod lifecycle 文件](https://v1-35.docs.kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/)，
啟用 `KubeletCrashLoopBackOffMax` 並將 `crashLoopBackOff.maxContainerRestartPeriod`
設為 `1s`。這是該節點所有容器的重啟退避上限，不是端到端恢復時間保證；
持續失敗容器會更頻繁重啟，限此獨立實驗環境使用。
`ha/k8s/kind.yaml` 已加入 KubeletConfiguration patch，供新建叢集使用；
既有叢集不會因重新執行 bootstrap 自動更新設定。

目前實驗節點已備份 `/var/lib/kubelet/config.yaml`、套用並重啟 kubelet；
`k8s-kubelet-backoff-20261208.json` 記錄透過 node proxy `configz` 確認有效上限為
1 秒，兩 UE checkpoint 正常。原設定留在
`ha/k8s/runtime/kubelet-backoff-first/original.yaml`，還原命令：

```bash
docker cp ha/k8s/runtime/kubelet-backoff-first/original.yaml cndifp-ha-control-plane:/var/lib/kubelet/config.yaml
docker exec cndifp-ha-control-plane systemctl restart kubelet
```

`k8s-paired-upf-backoff-first-20261208.json` 通過：雙 UE 最大回覆間隔
934.419／934.501 ms，各連續遺失 8 個 probe；備機容器保持不變、恢復原 Session、
NAS COUNT 保留、UE2 後續釋放及重建成功。這輪在 kubelet 重啟後執行，退避計數
會重設，不能單靠它證明重複故障已達標；另進行立即反向重測。


`k8s-paired-upf-backoff-repeat-20261208.json` 立即反向重測：功能通過，雙 UE
原 Session 與 NAS COUNT 保留、無非預期註冊／認證，UE2 後續操作成功；
但最大回覆間隔 1769.366／1764.320 ms，各連續遺失 16 個 probe，因此整輪
仍為 failed。命令跨度 80.108 ms，排程採樣最大間隔 33.852 ms。
與先前 26.575 秒相比已縮短，但不滿足所有指定重複故障均低於 1 秒的要求。
單一 UPF 容器依靠 kubelet 重啟的方案仍有偵測、啟動、PFCP 恢復成本；
不能把退避設定為 1 秒等同總中斷小於 1 秒，也不透過調整驗收門檻掩蓋此差距。


### Idle／Service Request baseline 與計時器準備（2026-12-08）

目前 UERANSIM gNB 支援 `ue-release <ue-id>`，可用 AMF checkpoint 的
`AmfUEID` 對應 `ue-list` 後指定合成 UE2；不能假設 gNB ID 永遠是 2。
`k8s-idle-baseline-20261208.json` 的初次測試因要求喚醒流量全部回覆而失敗，
沒有注入任何 NF 故障。`k8s-idle-baseline-second-20261208.json` 補記實際喚醒
探測為 10 發 9 收，後續 UE2 為 5/5、UE1 為 5/5；UE2 發出一次 Service Request，
無重新註冊、認證或 PDU Session 建立，恢復 CM-CONNECTED，原 Session
reference／IP／本地 TEID／ChargingID 保留，最後兩 UE checkpoint 正常。
這是可喚醒的 baseline，不是無丟包或 idle HA 通過。

idle 期間實際 AMF checkpoint 為 `Ready=false`，原因
`UE RAN procedure pending or disconnected`，只包含另一個 connected UE。
因此目前不能在此時讓 AMF 備機接手；不能移除 readiness 保護來宣稱支援。

AMF 原始碼已為 mobile reachable／implicit deregistration 計時器加入絕對截止時間，
並讓恢復入口使用剩餘時間：若 mobile reachable 已過期，直接進入原定的 implicit
期限；兩者都過期則立即排程去註冊，不把期限從接手時重新計算。
停止計時器時清除截止時間。context race 測試通過，包含已過期的兩種階段；
記錄在 `amf-idle-timer-tests-20261208.json`。
這項準備尚未接入 checkpoint、尚未部署；下一步須保存 idle UE 與計時器階段，
驗證載入、到期及 Service Request，並處理 timer callback 對其他 UE readiness 的影響。


Idle checkpoint 整合前另發現 `upCnxReleased` 只代表送過停用，不能證明 SMF 已接受。
新增獨立的停用確認旗標，`DeactivateUpCnx` callback 回傳是否成功；函式本身的
回傳值仍表示是否送出，保留原本連線所有權／延遲釋放防護。三個 NGAP 停用路徑
統一經過同一個 helper，SBI 200／204 才確認，SMF error／ProblemDetails／傳輸失敗
不確認。成功啟用新連線時清除舊停用確認；遲到的舊連線釋放不得影響新連線。
`HAIdleDeactivated()` 提供後續 idle checkpoint 使用的鎖定查詢。

`amf-idle-deactivation-tests-20261208.json` 記錄 context／NGAP／GMM race 全數通過，
含實際 fixture 的 HTTP 200、204、403、500 與不確定回覆／舊連線測試。
第二次測試曾遇到移除 logger 欄位後遺漏引用的編譯失敗，已修正；第三次使用 fixture
未支援的 400／503，實際仍回覆 200，故改用 fixture 真正支援的 403／500 驗證拒絕。
此變更仍未部署，尚未開放 idle checkpoint；下一步整合 idle UE／計時器保存與還原。


### Idle checkpoint v4 候選與升級驗收（2026-12-08）

AMF checkpoint v4 新增 idle UE 的 timer phase、絕對截止時間與下一階段時長。
沒有 RAN binding 的 UE 仍保存 NAS 計數、安全狀態與 Session；所有 Session 的
停用必須被 SMF 確認，缺失計時器或未確認停用仍拒絕。還原時不建立虛構的 RAN
connection，並在本機 owner 發布後恢復剩餘期限。可載入舊 v3 checkpoint，
後續寫入 v4；舊 binary 不支援 v4，因此主備需一起升級，不可直接降版繼續讀取。
Reachability timer callback 保留 HA transaction，僅此類 timer 不再撤銷其他
connected UE 的 readiness；其他 timer 的既有保守行為保留。

`amf-idle-checkpoint-build-20261208.json` 記錄 candidate SHA-256 與 context／NGAP／GMM
race 通過，涵蓋混合 idle／connected 保存還原、原計數與期限、缺失 deadline、
錯誤 phase、未停用 Session、舊版本誤含 idle、idle 誤含 RAN ID 的拒絕案例。
`k8s-amf-idle-upgrade-first-20261208.json` 通過主備整 Pod 升級：兩 UE 各 600/600
ping、後續 UE2 釋放及重建通過。候選已更新 `bin/amf-ha` 與 K8s 掛載；
此項升級驗收本身不證明 idle 時故障接手成功。

```bash
python3 ha/k8s/idle_takeover.py --output ha/lab/results/k8s-idle-takeover-new.json
```

此驗收需要兩個穩定 UE，動態對應 UE2 的 gNB ID，確認 idle checkpoint 與剩餘
期限後才注入 AMF 故障。UE1 持續流量；接手後檢查 idle 期限／COUNT／Session，
再喚醒 UE2，最後操作 UE2 Session。首個喚醒 probe 可能遺失，須記錄，不能稱無丟包。


第一輪 `k8s-idle-takeover-first-20261208.json` 在注入 AMF 故障前停止，保持 failed。
後續診斷確認 AMF idle checkpoint 已為 Ready，但 SMF 仍因只接受 ACTIVATED Session
而保留 dirty，整體 preflight 不成立。另在後續 Service Request 使用 SCTP stream 5
時，relay 出現 `backend write failed ... stream=5 ... invalid argument`，終止 gNB
association；AMF 接收上限原為 5，但 relay 向 gNB 宣告可接收 16。兩者同時存在，
不可把整輪失敗只歸因於測試腳本。

SMF 現在允許 DEACTIVATED 且 Active 的穩定 Session，但要求完整 downlink path、
未停用的 PDR 與 Buff/Nocp、非 Forw/Drop 的 FAR，並沿用所有規則提交狀態檢查。
ACTIVATING、RULE_UPDATE 等未完成狀態仍拒絕；`smf-idle-checkpoint-build-20261208.json`
記錄 roundtrip／拒絕案例及 context／processor race 通過。
初次嘗試將實驗設定 `ha/lab/config/amfCfg.yaml` 的 `maxInstreams` 改為 16；此嘗試後來被 AMF 設定驗證拒絕，最終配置見下段。
這是固定實驗配置的修正，沒有新增任意不同 stream 上限的動態轉換。

失敗實驗 state 封存目標為 kind node `/opt/cndifp/archive/idle-first-failed`，
新部署使用獨立 payload `ha/k8s/runtime/idle-second`；部署結果另記
`k8s-idle-second-deploy-20261208.json`，不能當作舊環境的原 Session 恢復證據。


`k8s-idle-second-deploy-20261208.json` 部署失敗：AMF 設定驗證實際上限為 10，
雖然錯誤訊息寫 20，故拒絕 16。沒有藉此放寬 AMF validator；最終保持 AMF
`maxInstreams: 5`，relay 的 NumOstreams／MaxInstreams 都設為 5。
SCTP stream 可供多個 UE 使用，這不是 UE 數量上限。更換兩側 stream 配置時仍須
維持此對齊條件；目前沒有任意不同協商上限的動態 stream 映射。

Relay race 測試驗證最高可用 stream 4 的轉送／後端重連通過，另修正 gNB 在讀取
NG Setup 後提前關閉時 `LocalAddr()` 為 nil 的 panic；現在回傳錯誤並關閉該 association。
紀錄及 binary SHA-256 見 `n2relay-idle-stream-build-20261208.json`。
第二次失敗部署封存目標為 `/opt/cndifp/archive/idle-second-failed`，第三次使用
`ha/k8s/runtime/idle-third`，結果見 `k8s-idle-third-deploy-20261208.json`。


第三次部署通過，已封存前兩個失敗 state，雙 UE baseline 正常。
`k8s-idle-takeover-second-20261208.json` 在故障注入前因 Python 3.8 無法直接解析
Go 的 9 位小數 RFC3339 時間而停止；沒有終止 AMF。驗收器現僅在比較剩餘時間時
將小數截至微秒，實際 checkpoint Deadline 不改動，接手前後仍比較完整原字串。
另在 baseline ping 後重新讀取 checkpoint，避免喚醒舊 idle UE 後沿用過時 RAN ID。
新增時間解析與 gNB ID 對應／preflight 不注入故障測試，三項 Python 測試通過。


`k8s-idle-takeover-third-20261208.json` 實際 idle AMF 接手通過：UE2 的 v4 idle
checkpoint 載入備機後仍維持 idle，完整 Deadline／phase／duration、NAS COUNT、
AMF Session reference 及 SMF Session 狀態保留；Pod 與 standby container 不變。
UE1 300/300 ping，最大回覆間隔 120.745 ms；UE2 以一次 Service Request 喚醒，
本輪 10/10 ping，無重新註冊、認證或 PDU Session 建立，恢復原 reference。
最後雙 UE 各 5/5 ping、UE2 刻意釋放及重建成功、UE1 保留原 Session。
最大排程採樣間隔 37.998 ms。

此結果限兩 UE、穩定 mobile reachable 階段、AMF container 故障且 relay／SMF／UPF
與本機 state 存活；不包含 timer 在實際接手期間到期、paging、SMF idle 接手、
idle＋UPF 故障或 handover。計時器到期目前只有指定 unit/race 測試，不能推論全流程已驗收。


`k8s-idle-takeover-reverse-20261208.json` 反向接手亦通過，UE1 300/300 ping、
最大回覆間隔 113.486 ms；UE2 喚醒為 10 發 9 收，恢復後 5/5，保留原 Session、
NAS COUNT 與完整 idle 期限，無重新註冊／認證／Session 建立，後續 Session 操作通過。
此輪最大排程採樣間隔 31.120 ms。喚醒首包遺失仍如實保留，不能宣稱全程零丟包。
`k8s-idle-takeover-postflight-20261208.json` 獨立確認兩 UE 都 connected、兩 Session、
AMF Ready／SMF clean、兩 NF active owner、雙 UE 各 5/5 ping，relay association error
為 0；同檔案保存三個實際 binary SHA-256。Python 共 68 個測試通過。

下一個驗收範圍為 SMF 在 stable idle Session 時接手，接著是 paging 與實際到期流程；
AMF 正反 stable idle 通過不代表這些邊界也已完成。


### SMF stable idle 接手（2026-12-08）

`idle_takeover.py` 新增 `--nf smf`，沿用同一個兩 UE idle／Service Request 流程，
要求 SMF 備機記錄還原兩個 Session 並延續既有 PFCP association；AMF 模式保持預設。
新增未知 NF 與 SMF baseline 未穩定時不得注入故障的測試，五項指定 Python 測試通過。

```bash
python3 ha/k8s/idle_takeover.py --nf smf --output ha/lab/results/k8s-smf-idle-new.json
```

`k8s-smf-idle-first-20261208.json` 通過：SMF 備機原容器接手，Pod 不變，完整
SMF Session 狀態／PFCP reference、AMF reference／NAS COUNT／idle 期限保留；
UE1 300/300 ping，最大回覆間隔 113.449 ms。UE2 喚醒 10/10，只有一次 Service
Request，無重新註冊、認證或 Session 建立，後續 UE2 釋放及重建成功。
最大排程採樣間隔 32.460 ms。這項驗收讓 AMF、UPF、relay 與 state 持續存活，
不涵蓋同時 UPF 故障、paging 或 timer 在接手期間到期。


`k8s-smf-idle-reverse-20261208.json` 反向亦通過：UE1 300/300 ping，最大回覆間隔
114.339 ms，UE2 喚醒 10/10、一次 Service Request、原 reference／COUNT／期限與
完整 SMF Session 狀態保留，後續 UE2 Session 操作通過；最大排程採樣間隔 32.051 ms。
這兩輪只證明 stable idle Session 可經 SMF 主備交接後由 UE 發起上行恢復，
尚未以來自 DN 的下行封包驗證 PFCP Downlink Data Report → AMF Paging。


`k8s-smf-idle-postflight-20261208.json` 獨立確認兩 UE connected、兩 Session、AMF Ready／
SMF clean、AMF／SMF active owner，以及兩 UE 各 5/5 ping。另列的下行診斷失敗是
UPF 映像沒有 `ping` executable，沒有送出 ICMP，不能據此判定資料平面或 paging 失敗。
UPF route lookup 指向 `upfgtp`，但這只證明路由查詢結果；下一步需以獨立 DN 測試端
送出真實下行封包，先驗證 connected UE，再驗證 idle paging。


### DN 下行探測與 paging readiness 修正（2026-12-08）

`ha/k8s/dn.py` 在現有 Helm 部署加入獨立 DN probe（10.204.0.60），路由經主要 UPF，
使用既有映像；不掛載 NF state。`k8s-dn-first-20261208.json` 證明兩個 connected UE
下行各 5/5，原 NF Pod／Session 未變。新部署先有兩 UE，再執行：

```bash
python3 ha/k8s/dn.py --payload ha/k8s/runtime/dn-new --output ha/lab/results/k8s-dn-new.json
python3 ha/k8s/idle_takeover.py --control --wake downlink --output ha/lab/results/k8s-paging-control-new.json
python3 ha/k8s/idle_takeover.py --nf amf --wake downlink --output ha/lab/results/k8s-paging-amf-new.json
python3 ha/k8s/idle_takeover.py --nf smf --wake downlink --output ha/lab/results/k8s-paging-smf-new.json
```

第一個實際 paging baseline（`k8s-paging-baseline-first-20261208.json`）失敗：UE 已因
IDLE-PAGING 回到 connected、下行恢復，但 Configuration Update Complete 完成後沒有
重新檢查 readiness。修正在 AMF 完成處理呼叫既有 `HAUEEstablished`，仍要求 Session
連接已確認，且 checkpoint 仍檢查未完成程序／計時器，不強制設定 Ready。
context／gmm／ngap race 測試與八個指定 Python 測試通過。

為取得穩定升級基準，刻意釋放／重建 UE2 Session，結果保存在
`k8s-paging-rebaseline-20261208.json`；這不是原失敗 Session 的自動復原。
`k8s-amf-paging-upgrade-first-20261208.json` 驗證修正版正常 Pod 替換：兩 UE 各
600/600，原 references／COUNT／完整 SMF identity 保留，沒有額外註冊或認證，
後續 Session 操作成功。最大排程採樣間隔 49.038 ms。

新的下行驗收要求 DN 先喚醒 UE2，從 UE 日誌確認 IDLE-PAGING Service Request，
且在發送任何 UE2 uplink probe 之前確認 connected；有 uplink-data 觸發則拒絕通過。


`k8s-paging-baseline-second-20261208.json` 拒絕通過：UE2 在下行 probe 前已自行因
IDLE-UPLINK-DATA-PENDING 喚醒，不能作 paging 證據。新 TUN 有 IPv6 link-local 位址，
此次 lab 僅配置 IPv4 PDU Session；下行模式因此只停用 UE2 的 `uesimtun0` IPv6，
排除 router solicitation 等 IPv6 背景封包，保留對任何非預期 uplink 喚醒的拒絕判定。
尚未封包擷取證明第二輪上行的確切來源；不將推測列為已確認根因。


`k8s-paging-baseline-third-20261208.json` 通過下行控制組：先保留 idle 30 秒，再由
DN 喚醒，只有一次 IDLE-PAGING Service Request，沒有重新註冊／認證／Session
建立。UE1 300/300、最大回覆間隔 110.942 ms；UE2 喚醒 10 發 9 收，後續雙 UE
各 5/5、readiness 恢復及 Session 操作成功。最大排程採樣間隔 34.448 ms。

`k8s-paging-amf-first-20261208.json` 通過相同流程的 AMF 故障接手：備機原容器
接手，保留 idle 絕對期限、COUNT、AMF references 與接手當下完整 SMF 狀態。
UE1 300/300、最大回覆間隔 134.565 ms；UE2 由 paging 喚醒 10 發 9 收，原 Session
references 保留，只有一次 Service Request，後續操作成功。最大排程採樣間隔
33.187 ms。此輪不包含 UPF／relay 故障或 timer 到期，不能宣稱喚醒零丟包。


下列三輪亦通過，均保留接手時 idle 期限、COUNT、AMF references 與完整 SMF 狀態；
UE2 只有一次 paging Service Request、無重新註冊／認證／Session 建立，後續操作成功。
額外確認喚醒後的 UE IP、TEID、計費 reference 保留，以及 DN 下行 5/5：

| 結果檔（`lab/results/`） | UE1 收包／最大回覆間隔 | UE2 喚醒 | 最大排程採樣間隔 |
|---|---|---|---|
| `k8s-paging-smf-first-20261208.json` | 300/300、113.896 ms | 10 發 9 收 | 34.401 ms |
| `k8s-paging-amf-reverse-20261208.json` | 300/300、114.260 ms | 10 發 9 收 | 32.245 ms |
| `k8s-paging-smf-reverse-20261208.json` | 300/300、116.078 ms | 10 發 9 收 | 32.471 ms |

這些結果涵蓋 stable idle 後 NF 故障，再由下行觸發 paging；不涵蓋正在 paging／
GUTI 配置交易中故障，也不涵蓋 timer 到期、relay／UPF 同時失效。


`k8s-paging-postflight-20261208.json` 獨立收尾通過：兩 UE connected、兩 Session、
AMF Ready／SMF clean、AMF／SMF 均 active owner，上下行各 5/5；同檔保存部署版本
SHA-256。Python 驗收工具 73 個測試通過。

### 到期 timer 還原邊界（進行中，2026-12-08）

AMF 還原 idle timers 時使用既有 transaction mutex，阻擋已到期 callback 在其他
UE timer 安裝完成前執行。新增一個已到期 UE 與 32 個尚未到期 UE 同時還原的測試，
檢查完成邊界及到期後持久化剩餘 UE。context／gmm／ngap race 全通過，指定回歸測試
連續 20 次通過；以編譯 overlay 移除保護則觸發 callback 與還原重疊的 race。
證據摘要 `amf-expiry-restore-tests-20261208.json`。這仍是程式測試，尚不是實際
NAS／SMF／UPF 到期清理驗收。下一輪暫以新註冊 UE 的 T3512=30 秒測試；保留正常
設定，測後恢復。既有還原 UE 保留原協商計時器，不改寫 checkpoint 期限。


`k8s-amf-expiry-upgrade-first-20261208.json` 通過 timer 修正版與暫時設定的正常 Pod
替換：兩 UE 各 600/600，Session／COUNT 保留，後續操作成功。暫時 T3512=30 僅用於
新註冊 UE；正常 Helm values 保存於該 payload 的 `normal-values.json`。

第一輪實測 `k8s-timer-expiry-first-20261208.json` 提前失敗，錯誤為 owner 工具在
故障容器 `terminated` 時讀取不存在的 `running` 欄位。UE2 由 finally 恢復執行，
未完成到期；長流量 probe 在辨識精確命令後刻意停止，不計為流量通過。共用 owner
判斷現會跳過 waiting／terminated 容器，仍要求恰一個正在執行的 owner；回歸測試
涵蓋已退出 victim 與存活 backup。中止後 UE2 periodic registration 留下不穩定
Session，`k8s-timer-rebaseline-first-20261208.json` 透過刻意釋放／重建恢復基準，
UE1 保留；此步不是自動故障復原，periodic registration 的穩定邊界仍需另查。


到期驗收工具（需先部署測試設定）及測後恢復：

```bash
python3 ha/k8s/timer_expiry.py --output ha/lab/results/k8s-timer-expiry-new.json
python3 ha/k8s/timer_expiry.py --restore-values /path/to/same-run-normal-values.json --output ha/lab/results/k8s-timer-normal-restore-new.json
```

前者刻意重新註冊 UE2、確認取得 T3512=30，再釋放 RAN／暫停 UE2，於兩個 idle
計時階段各切換一次 AMF。保留 240 秒 margin，自然等到清理；不改 checkpoint。
後者確認 saved values 的 T3512=3600，刻意解除 UE2 註冊，保留 UE1 並正常替換
AMF Pod，再重新啟動 UE2 取得一般計時器。兩操作均將主動 Session 重建列為測試
準備／清理，不能計為無重註冊故障復原。

UPF 本機待命原型 `upf_backup.py`／`upf-owner.sh` 尚未部署或驗收。兩個容器在
執行既有 stale gtp5g 清理及 UPF 前競爭同一個 flock，目的是避開 kubelet 重啟
退避。`paired_upf.py` 可辨識冷重啟或本機主備，後者另要求原 standby 接手。
此鎖只適用本機；UPF PFCP Recovery Timestamp 仍為秒級，極短間隔的重複啟動
是否可辨識尚未驗證，不能把待測原型當作已達成任意重複故障低於 1 秒。


還原用的 values 必須在同一次測試前由當前 release 保存；舊的 `amf-expiry-first/normal-values.json` 早於 UPF 主備與新增探測設定，重套會回退這些配置，不可用於目前環境。

`k8s-timer-expiry-second-20261208.json` 通過真實自然到期：UE2 重新註冊取得 T3512=30，
進入 idle 後暫停以模擬失聯。mobile reachable 與 implicit deregistration 各 270 秒，
於兩個階段各切換 AMF，原 standby 接手、Pod 不變、期限／COUNT／references／完整
SMF 狀態保留。第二階段到期後，UE2 與其 SMF Session 自動移除，UE1 保留。
UE1 5600/5600 ping，最大回覆間隔 130.906 ms；最大排程採樣間隔 38.965 ms。

工具在原 implicit deadline 後約 1472.718 ms 觀察到清理完成；這包含約 2 秒一次的
檢查間隔，不能當作精確的清理延遲。此輪沒有縮短原 240 秒 margin，也沒有修改
checkpoint deadline。它證明階段內接手後仍按原期限清理，不證明故障恰與 timer
callback 重疊，亦不涵蓋清理中的 SBI 拒絕／遺失回應、UPF／DB 故障或跨主機失效。


`k8s-timer-normal-restore-first-20261208.json` 通過恢復一般設定：T3512=3600、
UE2 刻意重新註冊，UE1 原 Session／COUNT 保留、300/300 ping，雙 UE 最終各 5/5。
最大排程採樣間隔 37.293 ms。此時 timer 驗收與其清理均已完成。

UPF 主備安裝與重測命令（安裝需正常替換整個 UPF Pod，會另量測中斷）：

```bash
python3 ha/k8s/upf_backup.py --payload ha/k8s/runtime/upf-backup-new --output ha/lab/results/k8s-upf-backup-install-new.json
python3 ha/k8s/paired_upf.py --output ha/lab/results/k8s-paired-upf-warm-new.json
```

owner lock 必須保留同一 inode，不能在任何 owner 存活時刪除／替換 lock 路徑。
本機待命只避免等待 kubelet 啟動下一個 UPF 程序，PFCP／轉送規則仍由 SMF 恢復，
不會保存已遺失的 UPF usage counter 或緩衝封包。全新 `prepare.py` 部署目前仍是
單 UPF 容器，需在雙 UE 基準建立後明確安裝此待命配置；不能把舊單容器流程當作
已具備 UPF 主備。


`k8s-upf-backup-install-first-20261208.json`：本機 UPF standby 已安裝，兩個原 Session
恢復、AMF references／COUNT／UE IP／TEID 保留、後續 Session 操作成功。安裝替換
整個 UPF Pod，雙 UE 最大回覆間隔約 29.24／29.26 秒，各最多連續缺 280 個回覆。
這只是安裝功能完成，明確不符合 1 秒中斷目標；原因尚未直接量測確認。

後續 `k8s-paired-upf-warm-first-20261208.json` 留下空檔且無存活程序，不能作驗收
證據。再次觀察時全部 NF／UE 容器已有同時重啟紀錄；不推定重啟根因。
`k8s-paired-upf-warm-second-20261208.json` 在基準 ping 就拒絕注入：UE 無 TUN。
日誌顯示 gNB 在 relay 尚未監聽時 SCTP connect refused，之後沒有重試。

新增 gNB 的 NGAP startup／readiness／liveness probes；UE 的 startup probe 要求
此 lab 固定配置的 PDU Session TUN 出現。UE 不加持續 liveness probe，以免誤殺
合法 idle／Session 操作。已更新 fresh prepare 與現場模板；gNB 正常重建後 NGAP
恢復，UE1 自行重註冊恢復流量，UE2 limited-service 另刻意重建。這是基準重建，
不是原 Session 在全部容器重啟後無縫接手；probe 自動逾時重試尚待獨立故障驗證。

UPF owner 觀測改查 PID 1 的程序及繼承的 flock fd，並比對各 slot lock 的 device／
inode；避免 heartbeat 日誌輪替後啟動 marker 消失造成誤判。不同 inode、未知狀態
或非唯一 owner 仍拒絕。已驗證目前只有 active 持鎖、backup 等待，並補上回歸測試。


### 2026-12-08 SMF 訂閱計數與 warm UPF 故障回歸

`k8s-paired-upf-warm-third-20261208.json` 未通過：兩 UE 各只有一條 Session，
但 SMF checkpoint 的訂閱計數各為二。沒有 dirty 標記仍不代表可還原；備機正確拒絕
這份不一致資料。失敗現場先封存於 kind node 的
`/opt/cndifp/archive/warm-third-failed`，停止整套測試後的完整 state 另封存於
`/opt/cndifp/archive/sdm-rebaseline-first/state`。未修改計數、checksum 或 dirty 來繞過檢查。

修正包括：保存與還原共用訂閱計數驗證；UDM DELETE 回傳 404 時按已不存在處理；
其他 SDM 清理失敗保留 inactive counted context，避免移除 Session 卻留下訂閱計數。
後者仍會阻止 checkpoint，尚無自動重試，亦未涵蓋同 SUPI 並行建立／釋放。
歷史 UDM 的確切錯誤回應尚未確認，不能將 404 宣稱為已證實原因。

`smf-sdm-regression-first-20261208.json` 記錄三組 Go race 測試與候選 binary hash。
HTTP/2 測試覆蓋 DELETE 204、404、500；checkpoint 回歸測試拒絕計數洩漏及缺少 UE。
Kubernetes 故障注入前亦加入訂閱計數驗證，52 個 Kubernetes 單元測試通過。
新環境以 `runtime/sdm-rebaseline-first` 分階段部署，直接包含 UPF active／backup，
T3512 維持 3600 秒；重建是測試準備，不是既有 Session 故障恢復證據。
實際故障驗收仍須以後續結果為準。

`k8s-sdm-rebaseline-first-20261208.json` 已通過新環境單 UE 註冊、clean checkpoint
與 5/5 ping。第二 UE 隨後加入。UDM 重啟第一輪的探測錯用 localhost 而中止；
第二輪改用 10.204.0.12:8000，連續兩次 UE2 釋放／建立均通過，UE1 身分保留，
兩 UE 各 5/5 ping、訂閱計數均為一。實際 UDM DELETE 為 204，沒有觸發要求的 404，
所以保留第二輪原始 `passed:false`，另以 `k8s-sdm-udm-restart-observation-20261208.json`
區分功能通過與未重現的 404；不得用此測試推論歷史計數洩漏的根因。

`k8s-paired-upf-warm-sdm-first-20261208.json` 通過修正版的首次雙 UE SMF＋UPF
近同時 SIGKILL：命令跨度 96.139 ms，原備機直接成為 owner，原 Pod／端點、
AMF refs／NAS COUNT、SMF 穩定 Session 身分保留。兩 UE 最大觀測回覆間隔
208.073／207.532 ms，各最大連續缺少一個回覆；後續 UE2 釋放／建立也通過。
排程最大採樣間隔 35.657 ms。這是單 VM、AMF 與 relay 存活下的指定穩定 Session
情境；不是零丟包或任意交易／整個 Pod／宿主失效的保證，反向重複結果另列。

`k8s-paired-upf-warm-sdm-reverse-20261208.json` 反向亦通過，兩 UE 最大觀測回覆間隔 208.937／209.504 ms，各最大連續缺一個回覆，命令跨度 76.478 ms、排程採樣最大間隔 38.277 ms；原 Session 及後續 UE2 操作保留。兩輪驗收後更新 `bin/smf` 為本次候選 binary；hash 見 `k8s-sdm-payload-hashes-20261208.json`。尚未證明任意未完成交易、線上計費完整性、跨節點 fencing 或宿主失效。


### Periodic registration 的 connected／deactivated 邊界

`k8s-periodic-first-20261208.json` 使用真實 T3512=30 重現：UE2 完成 periodic
registration，NAS 訊號連線存在，但原 PDU Session 的使用者資料通道仍已停用。
舊 checkpoint readiness 把這個穩定狀態當作未完成。候選 v5 在每個 Session
加入明確 `DeactivationAccepted`，只有 SMF 已確認的停用才可保存及還原；connected
且未確認停用、active 通道仍綁舊 RAN、未完成 Registration／N2／NAS timer 均拒絕。
Registration Complete 成功進入 Registered 後重新計算 readiness，並保留其他穩定性檢查。

v5 reader 仍可讀取原支援的 v3／v4；舊 reader 不支援 v5，不能直接降版 binary。
`amf-periodic-tests-first-20261208.json` 記錄 context／GMM／NGAP race 測試與候選 hash。
測試用正常設定備份在 `runtime/periodic-candidate-first/normal-values.json`，此檔已保留
新 binary 與現有 UPF 主備、DN、探測設定；更舊的 timer 備份不得套回目前環境。

`k8s-periodic-candidate-first-20261208.json` 未通過整輪：v5 periodic readiness 與
AMF 備機接手成功，COUNT／refs／原 Session／停用確認保留，UE1 600/600、最大
回覆間隔 128.053 ms；但 DN 喚醒失敗。找到還原時錯把舊 RAN 的停用狀態綁到
新的訊號連線，導致合法 PDU Resource Setup Response 被過期回應防護擋住。
第二候選修正這個綁定，新增回歸測試涵蓋還原後合法啟用與目前 RAN 停用仍拒絕；
三組 race 再次通過（`amf-periodic-tests-second-20261208.json`），實際重測另列。

`k8s-periodic-candidate-second-20261208.json` 的 readiness、接手、原 Session 與上行
均成功，UE1 600/600，但該輪把喚醒要求為 5/5，因此保留 `passed:false`。
`k8s-periodic-third-20261208.json` 以事先明定的喚醒最多缺一個回覆、恢復後雙向
各 5/5 驗收，結果通過：喚醒 10 發 9 收，原 IP／TEID／計費 reference、COUNT／refs
與備機容器均保留，UE1 600/600、最大回覆間隔 117.436 ms，排程最大採樣間隔
39.137 ms。這不是零丟包；DN probe 沒有時間戳，不能宣稱喚醒間隔低於 1 秒。
原第三輪 JSON 的 `wake_packets` 時間戳 parser 衍生欄位已明確註記無效，
應讀取 `wake_packet_summary` 及原始輸出；工具已改用封包總數解析並補回歸測試。

可重跑 `python3 ha/k8s/periodic_registration.py --output ha/lab/results/k8s-periodic-new.json`，
前提為事先分階段部署 T3512=30 且基線兩 UE ready；它會刻意重新註冊 UE2。
結束後用同輪正常 values 還原（包括新版 AMF binary），保留 UE1 並讓 UE2 取得 3600 秒。

`k8s-periodic-normal-restore-first-20261208.json` 已通過：T3512 恢復 3600、UE1 Session／COUNT 保留、UE1 300/300，兩 UE 各 5/5。驗收後已更新 `bin/amf-ha` 為第二候選修正版；目前仍為單 VM 原型，其他未完成規劃依 PLAN 繼續。


### UPF 主備納入正式部署流程

`prepare.py` 現在預設產生兩個 UPF slot，使用同一個本機 flock inode，並在鎖取得後
才執行既有 gtp5g 清理入口。共享配置位於 `upf_ha_config.py`；既有環境安裝工具
與新部署使用相同實作。`deploy.py` 在開始 relay／gNB／UE 之前檢查唯一 UPF owner。
`ha_ownership.py` 提供共用 owner 觀測，AMF／SMF 仍按目前容器啟動日誌，UPF 讀取
實際繼承的 flock descriptor 與 inode；本機 fencing 不能外推跨節點。

`upf_recovery.py` 會選擇實際 owner，確認 warm standby 存活，並檢查原 standby
容器真正接手；仍相容舊的單容器重啟情境。測試前若待命尚未運行則不注入故障。
`k8s-warm-default-stage-first-20261208.json` 證明以真實 Docker inputs 產生兩 slot、
固定 lock path、wrapper 與 Helm manifest，並記錄目前 AMF／SMF binary hash；
57 個 Kubernetes 測試通過。此項是 staging/render 驗證，尚不是新工具全新現場部署驗收。

`k8s-upf-warm-tool-first-20261208.json` 通過 SMF 存活下的獨立 UPF owner 故障：
最大回覆間隔 311.392 ms、300 發 298 收、原 standby 接手、原 Session 保留及後續
操作通過。工具要求單 UE，所以測試前刻意 deregister UE2，結束後重新註冊並恢復
兩 UE ready；這些準備動作不算 UE2 的服務連續性證據。

反向 `k8s-upf-warm-tool-reverse-20261208.json` 通過，最大回覆間隔 312.021 ms，封包 {'sent': 300, 'received': 298}，測試後恢復兩 UE。


### 新預設完整部署與跨 NF 驗收

`k8s-warm-default-deploy-first-20261208.json` 從空白 state 部署通過，使用 v5 AMF、
SDM 計數修正 SMF 與 warm UPF。既有完整 state 保留於 kind node
`/opt/cndifp/archive/warm-default-first/state`；此次重建不是原 Session 恢復證據。

`k8s-warm-integrated-first-20261208.json` 在該同一環境七階段通過：UPF、AMF、SMF、
後續 Session 操作、MongoDB 主節點故障、兩 UE、UPF 擴容／排空。UPF 故障最大觀測
回覆間隔 210.035 ms、最多連續缺一個回覆；MongoDB majority 寫入恢復 23883.688 ms，
不能宣稱秒級或零中斷資料庫。整輪排程採樣最大間隔 52.251 ms。

擴容明確驗證 UPF／UPF2 有不同實際 lock inode，各自唯一 owner；有活躍 Session
時刪除被拒絕，新 Session 能走 UPF2，既有 Session 留在原 UPF。兩次 SMF 接手均
保留拓樸／drain 狀態，刻意釋放並重建既有 Session 後才刪除空 UPF。這不是跨 UPF
無縫 Session 遷移。最終兩 UE 位於 UPF2（10.204.0.9），原 upf-0 已不存在；
後續故障注入與 DN 路由必須依當前拓樸，不可直接套用原 UPF 的位址與工具前提。

58 個 Kubernetes 單元測試及現場結果分別保存，不以 manifest render 取代現場驗收。

獨立 `k8s-warm-integrated-postflight-20261208.json` 通過：AMF v5 ready、兩條 Session、訂閱計數各一、AMF／SMF／UPF2 唯一 owner、T3512=3600、舊 UPF 已移除、兩 UE 各 5/5。下一項為 N4 網路中斷驗收；`k8s-n4-preflight-first-20261208.json` 僅完成唯讀確認 UPF2 network namespace、IP 10.204.0.9 與 iptables 可用，尚未安裝封包過濾規則，不是網路故障驗收證據。


### N4 網路中斷驗收

`ha/k8s/n4_partition.py` 在目前單一 UPF 的 network namespace 注入限時 10 秒的
INPUT drop，只匹配 SMF 10.204.0.2 → 該 UPF、UDP source/destination port 8805。
它先核對 container identity、實際 net1 IP 與兩 UE checkpoint／資料流；不改 host
network namespace，不阻擋 GTP-U。node-side 程序有 EXIT trap，Python 端另做精確
規則清理與驗證；三個測試涵蓋範圍驗證、未就緒不得注入，以及插入後發生錯誤仍清除。

`k8s-n4-partition-first-20261208.json` 通過：實際阻擋 1394 個 PFCP 封包，期間觀測
SMF dirty，解除後記錄兩 Session 規則恢復完成；原 refs／NAS COUNT／IP／TEID／
計費 reference／UPF recovery epoch 保留，NF 與 UE 容器均未替換，沒有 UE 初始註冊、
認證、Session 重建或 radio failure。兩 UE 最大觀測回覆間隔 124.326／115.877 ms，
未觀測到遺失回覆，後續 UE2 刻意釋放／建立亦通過。規則已確認移除。

此情境是單 VM 的定向 N4 控制平面中斷，資料通道及所有 NF 程序存活；不能外推
實體網路故障域、N3／N6 中斷、SCTP socket 消失、同時 NF 故障，或完整 usage／quota
計費一致性。它也不證明 dirty 期間備機實際接手；本輪沒有殺死 SMF。

重跑命令：`python3 ha/k8s/n4_partition.py --output ha/lab/results/k8s-n4-new.json`。
工具會依 checkpoint 選取 UPF 或 UPF2，要求兩 UE 同在單一 UPF。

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


### N3／N6 定向中斷（2026-12-08）

共用 `k8s/n4_partition.py` 新增 `--plane n3|n4|n6`；未指定仍為 N4。
執行前要求兩 UE 的 clean checkpoint 與單一 UPF 拓樸，核對實際 owner 的
network namespace 位址。規則具唯一標記、node-side EXIT trap 與最後清理檢查。

```sh
python3 ha/k8s/n4_partition.py --plane n3 --output ha/lab/results/k8s-n3-new.json
python3 ha/k8s/n4_partition.py --plane n6 --output ha/lab/results/k8s-n6-new.json
```

在完成排空後的 UPF2 基線，各執行一次三秒中斷：

| 結果檔（`lab/results/`） | 阻擋封包 | UE1／UE2 最大回覆間隔 | 各 UE 最多連續缺少回覆 |
|---|---:|---:|---:|
| `k8s-n3-partition-first-20261208.json` | 58 | 3121.597／3127.449 ms | 29 |
| `k8s-n6-partition-first-20261208.json` | 58 | 3120.715／3129.303 ms | 29 |

N3 僅阻擋 gNB→UPF2 的 UDP destination 2152；N6 僅阻擋從 upfgtp
轉送至 net1、UE pool 10.62.0.0/16→測試 gateway 10.204.0.1 的封包。
兩輪均保留原 Session IP／TEID／reference、NAS COUNT、PFCP Session 身分、
UPF epoch 與容器；無初始註冊／認證／自發新 Session／radio failure。
解除後兩 UE 各 5/5，隨後刻意釋放／重建 UE2 通過。規則已清除。

這些回覆間隔包含刻意阻擋的三秒，不能拿來判定 NF 接手的一秒目標；
亦未涵蓋外部 DN、雙向完整隔離、實體網路故障域或 relay socket 故障。
66 個 Kubernetes 工具測試通過，包括新增 N3/N6 規則範圍與拒絕未知 plane。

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
