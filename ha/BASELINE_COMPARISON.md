# 官方原版目標 NF 與 HA 架構對照

## 比較範圍

這是逐一替換 AMF、SMF、UPF 的受控對照：每一對維持相同的周邊 NF、runtime image、
網段、設定與 UE 探測，變更目標 NF 的原版單程序／HA 主備實作。
**不是整套 pristine upstream 部署與整套 HA 的比較，也不是五輪交替統計實驗。**
本次每個目標 NF 各有原版／HA 的無故障控制組與 SIGKILL 故障組。

隔離環境使用 `free5gc-baseline` namespace、`10.205.0.0/24` 與 UE pool `10.64/16`，
私有 state 不與 `free5gc-ha` 共用。既有已驗收 HA 展示環境沒有被切換成原版。
測試仍共用同一 VM／kind／kernel，因此每次都記錄排程監測；不是跨節點測試。

| 目標 NF | 未修改原版 commit | HA binary SHA-256 前綴 |
|---|---|---|
| AMF | `72356a32a7d1162afc4f438870966ccb8a449bf9` | `b0d6cb1f…` |
| SMF | `e8066b3b4dd3d9549454ea4e9e9d5495bded7d78` | `e8ec2e64…` |
| UPF | `616a4ff6cbd2e7de2bccd39399f37425f373bcc8` | `e89a5e45…` |

SMF 採用[官方已合併的服務 URI 修正](https://github.com/free5gc/smf/commit/e8066b3b4dd3d9549454ea4e9e9d5495bded7d78)，
直接從 Git archive 建置，159 個來源檔案前後一致；沒有修補原版來讓實驗通過。
[SMF 建置證據](lab/results/upstream-smf-modern-build-20261208.json)、
[AMF／UPF 原版建置證據](lab/results/upstream-baseline-build-first-20261208.json)、
[SMF 比較設計](lab/results/upstream-smf-comparison-design-20261208.json)與
[AMF／UPF 設定比較](lab/results/upstream-amf-upf-comparison-design-20261208.json)保存完整雜湊。

原版 SMF 與 HA 的 util 相同，但[實際 binary 的 NAS／OpenAPI 依賴不同](lab/results/upstream-smf-dependency-comparison-20261208.json)，
來源基準也不同。因此結果比較的是指定版本的架構，不能把差異全歸因於 checkpoint。
先前的[同 binary 開關 HA 對照](lab/results/smf-same-binary-comparison-20261208.csv)是另一項互補證據。

## 測試方法

1. 先建立兩 UE 與 Session，確認各 3 次 ping 成功及目標 binary SHA-256 正確。
2. 各 UE 發送 300 次、間隔 100 ms 的 ping；故障組開始後約 1 秒對 owner 發 SIGKILL。
3. 核對 peer Pod、原 UE IP／Session ID、非預期註冊／認證／建立事件。
4. 觀測後刻意請 UE2 釋放 Session，檢查 Release Command、替代 Session 建立與雙 UE 流量。
5. 每組控制組必須先通過；故障後失去連續性屬於量測結果，不能當作工具錯誤刪除。

外部探測不需要 HA checkpoint，兩組使用同一個 `k8s/baseline_probe.py`。
UE 本地顯示相同 IP／Session ID 不代表核心網仍持有該狀態；必須同時檢查流量與後續信令。
若流量到觀測結束仍未恢復，回覆間隔標為無界／未恢復，不能用故障前的短間隔冒充恢復時間。

## 結果

所有六組無故障控制組均通過，兩 UE 各 300/300，後續操作正常。故障組如下：

| 目標 NF | 組別 | UE1／UE2 收到（各送 300） | 最差有界回覆間隔 ms | 後續釋放／替代建立 |
|---|---|---|---|---|
| AMF | 原版 | 300／300 | 121.133 | 未完成 |
| AMF | HA | 300／300 | 122.309 | 成功 |
| SMF | 原版 | 20／20 | 觀測窗內未恢復 | 未完成 |
| SMF | HA | 300／300 | 123.582 | 成功 |
| UPF | 原版 | 296／296 | 520.971 | 成功 |
| UPF | HA | 299／299 | 205.528 | 成功 |

[彙總 JSON](lab/results/upstream-target-comparison-20261208.json)列出全部 12 份控制／故障來源；[逐 UE CSV](lab/results/upstream-target-comparison-20261208.csv)共 24 筆，未恢復時間保持空值。
排程監測最大取樣間隔 51.856 ms；本輪未觀察到秒級 VM 停頓。


AMF 的結果須特別注意：原版在故障後仍能轉送資料，但後續 Session 控制操作失敗。
SMF 原版則在重啟後失去服務連續性。這直接說明 Pod／容器恢復與 5G 服務恢復並不等價。

UPF 的原版組保留相同的 stale gtp5g device 清理 entrypoint；本輪兩組最差回覆間隔都低於 1 秒，原版並非沒有恢復。兩組的 SMF 都啟用 HA
規則恢復，因此它比較的是「單 UPF 程序重啟」與「待命程序接手」的差異，不能用來代表
原始 SMF／UPF 全組合的恢復能力。N2 relay 亦是兩組共同的周邊元件。

這些是單 VM、每個條件一次的觀測；沒有信賴區間或長期可靠度結論。
原版 AMF／SMF 的後續操作在工具觀測窗內未完成，不代表證明它永遠無法恢復。
最大回覆間隔受 100 ms 探測間隔影響，並非精確協定 failover time。

## 版本配對與保留的失敗

先前原版 SMF `4566f918…` 與目前周邊 NF 的服務 URI 格式不相容：先被新版 AMF
拒絕 absolute apiPrefix，換相容 AMF 後又無法建立 UDM SDM client。
[本次互通診斷](lab/results/upstream-isolated-compatibility-followup-20261208.json)與
兩次隔離部署失敗結果均保留；它們沒有進行效能故障注入。
原版更新至官方 `e8066b3…` 後，雙 UE 啟動與無故障控制組才通過。

初次隔離設定另有殘留 initContainer 掛載與 binary 執行權限問題，正式量測前已修正，
並以新的空白 state／Pod 部署；沒有把這些啟動失敗算進原版故障恢復表。

## 重現入口

需要先部署本文所列的隔離測試組。一般探測指令如下；`--inject` 才會發出 SIGKILL，
輸出檔必須不存在，SHA-256 必須對應現場目標 binary。

```bash
python3 ha/k8s/baseline_probe.py --namespace free5gc-baseline --gateway 10.205.0.1 \
  --nf smf --binary-sha256 df79b640382a6958657e3da2cd1b75b4523e763469ca3fe554522dbdcc5de5b2 \
  --output ha/lab/results/new-baseline-control.json
```

部署資料包與當次操作腳本保存在私有 `k8s/runtime/upstream-isolated-*` 及
`k8s/runtime/upstream-comparison-operations-first`，屬於本次固定路徑的稽核紀錄。
測試狀態與 CDR 在停止各隔離測試組前保存；不要將舊 state 複製到新的對照組。


[隔離環境收尾](lab/results/upstream-comparison-cleanup-20261208.json)完成：四組測試各保存
2 份 CDR（合計 8 份），私有 DB／state 保留，隔離 workloads 已全部停止。
[原 HA 環境獨立收尾](lab/results/k8s-main-ha-after-upstream-comparison-20261208.json)通過：
AMF ready、SMF v6、雙 UE 各 5/5、兩 Session、SDM [1,1]，pending／outbox／journal／
CHF 殘留規則皆 0；binary／values 一致。owner 仍為 AMF active，SMF／UPF2／relay backup。

[本次 229 檔部署與觀測工具雜湊](lab/results/upstream-comparison-manifest-20261208.json)
與[6 項工具測試](lab/results/upstream-baseline-observer-tests-20261208.json)已保存。
`baseline_probe.py` 新增 namespace／gateway 選擇；NF 展示 binary 未改動。
先前五輪展示的 116 檔 manifest 是當時版本紀錄，觀測工具後續變更以本次 manifest 為準。
