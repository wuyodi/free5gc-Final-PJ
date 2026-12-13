# 第 4 人部署與驗證手冊

本目錄整合自 2026-12-12 交接包。以 [PR #5](https://github.com/wuyodi/free5gc-Final-PJ/pull/5) 的 `89493893248fa544f0d7fd8f27124b41baea85b1` 為基底，另開 `feat/person4-deployment-validation`。本機交付版未推送，僅下載 PR #5 不會得到這些工具。請先讀 [本次報告](FINAL_REPORT.md) 與 [審查紀錄](REVIEW.md)。

## 取得原始碼

在獨立 Ubuntu x86_64 實驗 VM 上操作。若使用交付 ZIP，先解壓，將其中的 person4.patch 複製到 /tmp。若已取得本次 Git 分支並切到該版本，跳過下方 clone、switch 及 git am。

```bash
git clone --no-checkout https://github.com/wuyodi/free5gc-Final-PJ.git person4
cd person4
git switch -c feat/person4-deployment-validation 89493893248fa544f0d7fd8f27124b41baea85b1
git am /tmp/person4.patch
git submodule update --init NFs/{amf,smf,upf,nrf,ausf,udm,udr,pcf,nssf,chf}
python3 -m unittest discover -s ha/person4 -v
python3 -m unittest discover -s ha
```

所有命令從專案根目錄執行。使用 Bash、Python 3.10 以上、Go 1.26.2、git、make、curl、ripgrep、tar、openssl、sha256sum、Docker Engine 與 Compose v2。需要本機 Docker 權限、SCTP、TUN、與 kernel 相容且已載入的 gtp5g 0.9.5。原 VM 使用 Ubuntu 22.04、6.8.0-149-generic。準備階段請先核對以下資訊。

```bash
uname -r
cat /sys/module/gtp5g/version
test -d /sys/module/sctp
test -c /dev/net/tun
cat /proc/sys/fs/inotify/max_user_instances
docker info --format '{{.DockerRootDir}}'
df -h . "$(docker info --format '{{.DockerRootDir}}')"
docker compose version
go version
```

本次在兩個 kind 共存、inotify 上限 128 時發生 watcher 建立失敗。建議在獨立 VM 操作，若需要調整，由管理者在測試 VM 暫時執行 `sudo sysctl -w fs.inotify.max_user_instances=512` 並記錄原值。程式不自動變更主機設定。Docker 儲存區低於 4 GiB 時工具會提早退出，這是經驗保護值，未計入所有映像、Go cache 及長時間資料成長。建議另備至少 15 GiB 可用空間並監看。請勿清除既有叢集資料來騰空間。

## 固定映像與來源

在有完整 14 個原始映像的來源 VM 執行一次即可。本次已完成匯出。將 tar 及同名 .sha256 透過私人管道放在目標 VM 的 /tmp。檢查 [archive.json](evidence/archive.json) 的雜湊。這些映像供隔離教學使用，未做映像內每一層的公開發布審查。

```bash
python3 ha/person4/lab.py export-images --output /tmp/p4-runtime-images.tar
```

在目標 VM 可先匯入一次，以下指令可避免每個 case 重複載入。也可向 fresh、accept 或 suite 直接傳入 `--images /tmp/p4-runtime-images.tar`。本機 Docker 使用 OCI 索引 digest 作為映像識別值，若新 VM 的 Docker 匯入後只辨識 config digest，工具會停止。尚未在不同 Docker 儲存後端驗證。kind、Multus、BusyBox、Go modules、CNI plugins 不在此 tar 內，目標需能連外取得指定版本。

```bash
(cd /tmp && sha256sum -c p4-runtime-images.tar.sha256)
docker load -i /tmp/p4-runtime-images.tar
git clone --no-checkout https://github.com/free5gc/free5gc.git /tmp/p4-upstream
git -C /tmp/p4-upstream checkout --detach 780b3f35373c8d68853a1fda6b14a58ec88bb46e
git -C /tmp/p4-upstream submodule update --init NFs/{amf,smf,upf,nrf,ausf,udm,udr,pcf,nssf,chf}
```

不要預先套 CHF patch。工具在 HA 建置期間套用，結束後反向還原。原版十個 NF 僅用官方 gitlink 建置。請先建立一份還沒有 kind、runtime、UE 或 DB 的乾淨 VM 快照，將每個大項的輸出存到快照之外。不同 VM 要維持相同絕對路徑、資源、時鐘與工具版本。

## 從乾淨快照選擇一種流程

1. 一鍵執行 HA 部署、三成員 DB 五輪、十階段整合與五輪 demo。開頭只有一個 UE，整合途中才會新增 UE2。這會注入程序故障，對 DB primary 暫停並恢復，刻意替換 UE Pod，亦會進行 UPF 擴容排空。

```bash
python3 ha/person4/lab.py accept --inject --output /tmp/p4-results/accept
```

2. 如需分段，從另一份乾淨快照執行。verify 內含 DB 五輪。只跑 DB 可將第二行換成 `python3 ha/person4/lab.py db-repeat --inject --rounds 5 --output /tmp/p4-results/db`。

```bash
python3 ha/person4/lab.py fresh --variant ha --output /tmp/p4-results/deploy
python3 ha/person4/lab.py verify --inject --db-rounds 5 --demo-rounds 5 --output /tmp/p4-results/verify
```

3. 整 Pod 測試及完整架構比較也各從乾淨快照執行。下列兩個 suite 命令都只處理工具當次建立、身分吻合的 cndifp-p4 測試叢集。每個有效案例結束後會刪除這個短期叢集，包括其合成狀態，保留外部結果。控制組失敗、測量無效或啟動失敗會停止，保留故障環境。不要將既有 kubeconfig 放進此 checkout。

```bash
python3 ha/person4/suite.py pod --inject --recycle-created --output /tmp/p4-results/pods
python3 ha/person4/suite.py ab --upstream /tmp/p4-upstream --rounds 5 --inject --recycle-created --output /tmp/p4-results/ab
```

A/B 第一輪 12 組通過完整性檢查後才繼續，共 60 組。單跑 smoke 使用 --rounds 1，輸出另存並與正式資料分開。服務故障會保留為負面觀察，不能透過刪除失敗紀錄重跑來改善數字。若要手動操作，HA fresh 後執行 `python3 ha/person4/lab.py add-ue2`，再執行以下命令，每個部署限一次。原版 fresh 使用 --variant baseline、--upstream 及 --upstream-commit，部署已含雙 UE。

```bash
python3 ha/person4/probe.py --provenance /tmp/p4-results/deploy/provenance.json --target amf --fault pod --round 1 --inject --output /tmp/p4-results/pod-amf
```

4. 獨立 MongoDB 診斷不要求 Kubernetes。每次建立專用 internal network 及三個全新 MongoDB 容器，完成後回收本次容器和網路。資料留在忽略的 ha/k8s/runtime/p4-db-*，不納入報告。若被硬中斷請先檢查本次暫停的容器。這項測試不包含 UE。

```bash
python3 ha/person4/db_only.py --inject --output /tmp/p4-results/db-only
python3 ha/person4/report.py report --rounds 5 --input /tmp/p4-results --output /tmp/p4-report
```

報告目錄須不存在。無資料時會產生未完成標示，產檔成功不代表驗收成功。核對 status.json、每輪 JSON 與各項失敗原因。歷史結果、smoke、單元測試和正式 A/B 應存放在不同目錄。若只要重建此次報表，將 --input 改為 ha/person4/evidence。

## CHF 診斷

在空白且通過預檢的專用 VM 使用以下指令。每次使用新的輸出目錄。兩個模式均使用兩個 UE，各部署一次 baseline 和 HA，沒有故障注入。每個成功案例會回收該案建立的叢集。失敗時先保留實驗環境及證據。

```bash
export PATH="$HOME/.local/p4/go/bin:$PATH"
python3 ha/person4/suite.py ftp-control --recycle-created --upstream ~/p4-upstream --output ~/p4-ftp-control
python3 ha/person4/suite.py smf-control --recycle-created --upstream ~/p4-upstream --output ~/p4-ftp-disabled
```

ftp-control 保留 FTP 匯出，baseline 僅在暫存副本套用既有 CHF 連線鎖修正。其餘九個 NF 維持原版。每個案例的 ftp.json 紀錄各 UE 的 CHF 匯出成功訊息、503 和傳輸錯誤。此紀錄無法替代帳務端獨立核對。smf-control 僅關閉兩組的 FTP 匯出，保留計費處理。報表會分列這兩組診斷。正式 ab 仍使用未修改的上游原版，不得混入任一診斷結果。

## 單節點分 Pod 接手試驗

使用已通過預檢、沒有容器的專用 VM。以下兩個命令各自建立新的 cndifp-p4 叢集。成功完成量測後會回收該次叢集。若發生部署或量測錯誤，先保留現場與紀錄。每個命令只改變被測 NF 的部署，兩者均為額外診斷，與 pod 四項及正式 ab 分開保存。

```bash
export PATH="$HOME/.local/p4/go/bin:$PATH"
python3 ha/person4/suite.py split-relay --inject --recycle-created --output ~/p4-split-relay-results
python3 ha/person4/suite.py split-upf --inject --recycle-created --output ~/p4-split-upf-results
```

在同一 kind 節點分開部署主備 Pod，沿用單機檔案鎖。刪除持鎖主 Pod，要求原備援 Pod 接手，保留其 UID 與容器。relay 使用 kind 容器內的網路命名空間，僅對 ha-core 橋上的 relay 至 AMF SCTP 連線保留來源 IP，核對刪除前後兩個 socket 的 inode 與連線紀錄。UPF 各用獨立的次要網路介面與 IPAM 租約（.238 和 .239），持鎖者把 net1 改為服務位址 .8 與固定 MAC。Multus 的原始註解仍是租約位址，探測程式讀取實際介面。只驗證單次整 Pod 刪除，不涵蓋同 Pod 容器重啟、跨機接手或網路分割。判定仍要求兩 UE 有界回覆間隔小於一秒、原 Session 持續、UE2 重建與最後雙 UE 通訊。

### FTP-enabled patched comparison

Use `suite.py patched-ab` with the same arguments as `ab` in a fresh output directory.
The baseline builds CHF with the upload lock in a temporary checkout. Both variants
keep FTP enabled. Each control requires successful exports for both UEs.
Use `report.py report --patched-ab` on that directory alone. Only
`patched_ab_complete` can be true for this comparison. The original A/B remains separate.

### Combined Pod verification

Run `python3 ha/person4/suite.py pod-both --inject --recycle-created --output NEW_PATH`
on the isolated P4 node with empty Docker. Each of the four targets uses a fresh deployment
with both relay and UPF standbys in separate Pods. This opt-in topology keeps both pairs
on the same kind node. Results stay separate from the default Pod suite and A/B.
