# free5GC HA｜第 1～3 人驗收與答辯分工

依原分工整理共同實作的證據。這份資料用來分配說明責任，不能據此推定每行程式的作者。整合實驗採單節點 Kubernetes 與 active/backup。

## 第 1 人｜AMF、NAS 與 N2

展示 af15442 的 amf、relay、relay_reverse、relay_amf_backend。AMF 容器被 SIGKILL 後由 backup 接手，保留 NAS 計數及 Session 身分，該階段非預期註冊、認證與 Session 建立均為 0。relay 故障時備援已持有兩端 socket，原 SCTP 身分檢查通過。AMF 後端重連時須分開說明 gNB 端與後端。

答辯重點是哪些程序仍持有 socket。AMF 整 Pod 刪除採新 Pod 還原。不能推論所有 socket 持有者同時消失後仍保留原 association。標準 AMF Set、多 TNLA、跨主機接手及任意 NAS 交易中斷未全面驗證。

## 第 2 人｜SMF、SBI 與 N4

展示 af15442 的 smf、release、scale。固定 SBI 端點由單一 owner 服務，接手時保留原 Session 身分與 NAS 計數，後續刻意釋放及替代連線成功。說明 SMF 對 UPF 的 PFCP 規則恢復與第 3 人如何配合。

接著用簡報第 8～10 頁對照早期失敗與 LIVE-08。19ce1d8 搭配 SMF 4003bd4，合資格的純用量報告先持久化 PFCP 回覆及計費請求。5、10、20 UE 各一輪均通過。另附 9b90da7 只有指定測試，未納入三輪。標準 SBI Binding、跨 SMF 成組遷移、跨節點分割下唯一 owner 與實際扣款去重未完整驗證。

## 第 3 人｜UPF、N3、N6 與擴縮

展示 af15442 的 upf 與 scale。UPF 備援接手並完成恢復，收到 299/300 個 ping，最大觀測回覆間隔 203.132 ms。另一次拆分配置整 Pod 故障收到 598/600，最大間隔 200.227 ms。兩次取樣均低於 1 秒，無法精確量出中斷長度。

擴容時新 Session 分配至 UPF2，舊 Session 留在原 UPF。尚有活動 Session 時刪除會被拒絕。縮容透過刻意釋放、替換及排空完成，未證明既有 Session 能無縫搬移。雙向業務與任意拓樸的容量結論需要額外證據。

## 內部交接包的證據索引

以下為組內離線封存路徑。GitHub 提供[實驗摘要](README.md)與[多 UE 數據](live08/results.csv)。

- 第 4 人交付包內 evidence/P4-final-live-accept-0HXu0G.zip 的 accept/verification/integrated.json 記錄十個整合階段。
- evidence/P4-delivery-62874e6.zip 的 evidence/pod-both/REPORT.md 與 evidence/previous/patched/SUMMARY.md 分列整 Pod 及 CHF 修補版比較。未修改原版兩批各止於 6/60。
- evidence/SMF-LIVE-08-results.zip 的 round1、round2、round3 依序為 10、5、20 UE。只統計 AMF 與 SMF 的 owner 容器故障，不計入 UPF 故障輪數。
- 第 4 人負責環境、Kubernetes、Helm、MongoDB、量測方法與各批次比較限制。各人可依上述段落準備口頭答辯。
