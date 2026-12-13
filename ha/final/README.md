# free5GC HA｜單節點 Active/Backup 期末成果

[書面報告](free5GC-report.pdf) · [Word](free5GC-report.docx) · [簡報](free5GC-HA.pdf) · [PowerPoint](free5GC-HA.pptx) · [四分鐘展示](DEMO.md) · [分工與答辯](TEAM_HANDOFF.md) · [部署手冊](../person4/README.md)

我們在單節點 Kubernetes 上以 UERANSIM 測試既有連線。每次故障後除了檢查 ping，也驗證 Session 身分、NAS 計數與後續信令。以固定端點和單一服務擁有者實作接手，讓備援能從檢查點恢復。各批使用不同版本，結果分開判讀。

## 各批次的結果

|實測範圍|版本|觀察|
|---|---|---|
|乾淨安裝|af15442|全新 Ubuntu 22.04.5 客體完成安裝與預檢。完整故障測試另在實驗 VM 執行。|
|標準整合與展示|af15442|整合 10/10，展示 5/5。MongoDB 三成員切換 5/5，觀測多數寫入恢復中位數 23.390 秒，包含探測等待。|
|整 Pod 故障|af15442|選用 pod-both 配置 4/4。UPF 及 N2 relay 由另一 Pod 接手，AMF 和 SMF 由新 Pod 還原。|
|未修改原版 A/B|22632cb、a016fe4|兩批各止於第六案的無故障控制。UE2 未能建立替代連線，各有 54 案未測。|
|CHF 修補版 A/B|d0ce5ca|五輪共 60 案，無故障控制 30/30，故障服務檢查 HA 15/15、修補基準組 0/15。基準組 CHF 加了 FTP 連線鎖，保留計費和 FTP。|
|多 UE 故障追蹤|247ff0e|10 UE 的 SMF 拒絕未提交交易。資料面仍收到 3,000/3,000 個回覆，控制面接手失敗。|
|多 UE 修正後重測|19ce1d8，SMF 4003bd4|5、10、20 UE 各一輪。六次 AMF 或 SMF 容器接手均通過。正常和故障階段合計收到 31,500/31,500 個回覆。[分階段數據](live08/results.csv)|

交付分支另外合入 62874e6 的報表檢查與 main 的 [MongoDB 調校](../MONGODB_FAILOVER.md)。合併後執行 Python 回歸，未在合併版重新做實機驗收。書面報告中的 evidence 路徑指組內離線交付包。GitHub 不附原始私有日誌、執行期金鑰及映像檔。

## 對照提案的設計取捨

- AMF 與 N2 採 relay 保留 gNB 端 SCTP，AMF 後端可重連。保留 socket 的前提是仍有程序持有檔案描述符。未全面實作標準 AMF Set 與多 TNLA。
- SMF 透過固定 SBI 端點和單一 owner 接手。純用量報告符合條件時，先持久化 PFCP 回覆與計費請求再送往 CHF。一般交易仍保留未提交保護。未完成標準 SBI Binding、跨 SMF 成組遷移或實際扣款去重稽核。
- UPF 擴容時新 Session 可選擇 UPF2。縮容等待既有 Session 釋放及排空，不保證無縫遷移。AMF、SMF 增加備援副本不代表分擔服務負載。
- 單節點實驗無法證明整台主機故障後仍能提供服務。多 UE 各規模只測一輪，仍觀測到短暫快照阻塞。恢復日誌時間不能直接當成封包中斷時間。

## 重現 LIVE-08

在獨立、Docker 無既有容器的 VM 準備部署手冊列出的映像與相依工具。交付分支的腳本會檢查測試目錄是否為原實測版本。從交付分支根目錄使用 Bash，每次使用新目錄。下面命令會部署測試叢集並對 AMF 和 SMF 容器注入故障。若只需看成果，請使用離線簡報。

```bash
set -eu
umask 077
KIT="$PWD/ha/final/live08"
WORK=$(mktemp -d "$HOME/live08-XXXXXX")
git clone --no-checkout https://github.com/wuyodi/free5gc-Final-PJ.git "$WORK/repo"
cd "$WORK/repo"
git checkout --detach 19ce1d817759e9cbef9b1c6c348156d24c73729c
git submodule update --init NFs/{amf,smf,upf,nrf,ausf,udm,udr,pcf,nssf,chf}
export D="$WORK/results" PYTHONPATH="$PWD/ha/person4:$PWD/ha/k8s"
mkdir "$D"
unset RESUME_UE2
n=10
rc=0
python3 -B "$KIT/scripts/population.py" "$n" || rc=$?
echo "trial exit=$rc results=$D"
python3 -B "$KIT/summarize.py" "$D/pop-$n" > "$D/trace.json"
test "$rc" -eq 0
```

原始重測在複製 VM 上核對停止容器清單後執行。上面的重現腳本保留更嚴格的空 Docker 檢查。需預先載入實驗映像，若使用已驗證的網路快取，請將 P4_NETWORK_CACHE 設為其絕對路徑。成功輪會回收當輪叢集，失敗輪保留現場。不要刪除 dirty 標記。摘要成功僅表示追蹤可解析，仍須核對 population.json 及用量路徑事件。
