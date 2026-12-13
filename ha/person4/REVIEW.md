# 交接程式審查與修正

審查範圍涵蓋原包的 lab.py、baseline.py、probe.py、report.py、test_person4.py，並追查 PR #5 的建置、Compose、Helm、kind、Multus、DB client、owner、整合與 demo 呼叫關係。預期負載為單節點、兩個合成 UE、每次一項故障，正式比較共 60 次獨立部署。原包 SHA256SUMS 的 20 個檔案一致，原 13 項測試皆通過。以下為檢查發現與已採取的修改。

## 可能破壞既有環境或產生錯誤結論

1. **錯誤叢集也會被接受**。原 lab_ready 只認 cndifp-ha-control-plane，這恰好是現役節點名稱。db-repeat、verify 及 add-ue2 可能直接改動現場。現在專用 cndifp-p4，檢查 node UID、Docker ID、namespace UID 及本地部署紀錄。啟動拒絕重用節點，回收前比對身分。測試覆蓋原節點及身分變更。
2. **資料不足仍通過 A/B**。原測試用一個虛擬 NF、零份流量就能判 12 組完成。現在檢查十個 NF 及槽位雜湊、部署識別、兩 UE、排程、故障、對照組、版本一致性和交替順序。測試保留相同反例，另驗證有真實量測格式的服務失敗仍可計入完成組數。結果檔應由信任的工具產生，未做數位簽章。
3. **流量尾端與故障時點**。原本最後收到第 299/300 包也可能判為有界，且僅 sleep 後就注入。現在先確認兩個 UE 各有至少五個回覆，核對時間戳、序號、送收數及故障前後的樣本。第一或最後一包缺失時保守標為無界。時間跳動或取樣間隔過大列為無效，無故障組需 300/300。
4. **命令成功不代表故障成立**。前版刪除指令返回就視為成功，也會把新 Pod 當成容器重啟。現在區分 Pod UID、容器 ID 與 restartCount，檢查 Ready condition、固定目標位址、peer UID、peer 容器、owner、Session、非預期 NAS 事件、UE2 刻意重建與最後通訊。整個 Pod 消失可能使 SCTP socket 無法延續，端點與服務分開列示。新增輪詢重試與 terminating Pod 測試。
5. **DB 選主與讀回證據不足**。原 client 只讀第 0 筆，primary 欄缺失也可能被判為已換主。現在 journal + majority write 後以 majority read 驗證舊值和這次新值，要求另一個已知成員為 primary，分別記錄寫入與讀回時間。核對三成員、暫停前後、恢復、UE 重建 UID 與事件，統計拒絕重複輪次及缺證結果。
6. **中斷時可能留下暫停中的 primary**。調整 pause 與清理順序，增加 SIGTERM 處理、重試及 RUNNING 核對。呼叫器先給 DB 子程序清理機會。SIGKILL、節點斷電或 Docker API 持續失效仍無法保證自動恢復，需核對本次 task。

## 重現性與維護

7. **原版建置受未使用的 submodule 阻擋**。實際只初始化十個 NF 時原程式失敗。改核對每個必要的 gitlink、工作樹與 ignored 檔案。官方候選十個 NF 實際建置成功。HA 的 CHF patch 在建置後還原，其他組員核心原始碼不變。
8. **原版啟動等待與 chart 不合**。StatefulSet 使用 OnDelete，改查 Pod Ready 並等待實際 NG Setup、UE 註冊、Session 和 ping。去掉可由 python -O 略過的 assert，MongoDB ping 改成精確比對。兩套 Compose 及 Helm 已實際渲染，互通仍待測。
9. **缺少跨案例協調**。新增 accept 及 suite，鎖定同一 checkout，每案例單用一份實驗，明示 --inject 與 --recycle-created。拒絕重用驗收過的部署。完整流程尚未跑完，特別需要在獨立 VM 確認第二輪重建與 owner 檢查。
10. **部署失敗容易被忽略**。新報告包含 fresh 失敗、無資料、DB-only 與 K8s+UE 分組、獨立統計及原始證據位置。偵測缺漏或破損 JSON。環境檢查加入實際遇到的 Docker 儲存不足及 inotify 共存問題。容量門檻屬本工具設定，不能當作官方資源需求。

## 審查結論

可供受控實驗與重現審查，仍需完成 Ubuntu 新機、Kubernetes 端到端、Pod 故障及完整 A/B 後才能簽收。工具的回歸測試無法證明 NF 或 DB 在實際負載下的可用性。
