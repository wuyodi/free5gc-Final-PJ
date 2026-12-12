# 相關研究與本專案的比較邊界

閱讀日期：2026-12-08。以下選取三篇直接涉及 AMF 狀態、SCTP 入口或 UPF 恢復的
研究；不是完整文獻回顧，也沒有重現其實驗。規範依據另見 [STANDARDS](STANDARDS.md)，
本機實測見 [RESULTS](RESULTS.md)。論文描述與本專案判斷分開列出。

## Kubernetes、AMF 狀態與 SCTP 入口

Sourav Paul、Tanvi Keluskar、Mythili Vutukuru，*A Scalable and Fault-Tolerant
5G Core on Kubernetes*。作者比較 stateful、procedurally stateless 與 fully stateless
設計，並討論 UDSF 及 LoxiLB 的 L4／L7 SCTP 入口；展示的主要評估是 AMF 初始註冊。
來源：[作者公開全文，§IV–V](https://www.cse.iitb.ac.in/~mythili/research/papers/2025-5gcore-k8s.pdf)。

對本專案的啟示：checkpoint 的保存邊界決定哪些交易可以恢復，不能只問是否有備份。
本專案在不確定交易時拒絕接手，目前只驗證指定穩定／釋放／idle 邊界；這不是任意
註冊步驟的可恢復性。relay 保留同 kernel 的 SCTP FD，也不是可任意擴充的 AMF
流量分配器。未來比較必須分開記錄新註冊成功率與既有 Session 的資料／控制面連續性。

## AMF／UDSF 分區時的狀態一致性

Siddhesh Pratim Sovitkar、Shwetha Vittal、Antony Franklin，*RECAP 5GC:
Resilience and CAP aware 5G Core for Consistent and High Availability Service*，
NOMS 2024，DOI 10.1109/NOMS59830.2024.10575767。研究關注 AMF／UDSF 間的
分區與服務／狀態一致性，實驗包含兩節點 active／active 配置。
來源：[作者公開全文，§III–V](https://newslab.iith.ac.in/media/publications/pdfs/RECAP_5GC_Resilience_and_CAP_aware_5G_Core_for_Consistent_and_High_Availability_Service.pdf)。

對本專案的啟示：程序存活、資料庫可讀、以及可安全接手是不同條件。本專案的同機
flock 能避免本機雙 owner，dirty checkpoint 會拒絕接手；這些都不能證明跨節點網路
分區時的 fencing。三個同 VM MongoDB 成員也不提供三個實體故障域。本專案沒有
實作該研究的 active／active 或 AMF／UDSF 架構，不能引用它替本機結果背書。

## UPF 恢復與固定 endpoint

Shirin Behnaminia、Pardis Yavari、Zeinab Zali、Mohammad Reza Heidarpour，
*A Dynamic UPF Fault Recovery Mechanism for Enhanced Resilience in 5G Core
Networks*，arXiv:2610.03245v1（2026-10-02，預印本）。研究在 OAI 環境實作
應用層 Session 恢復，並評估重啟 UPF、以相同 IP 啟動替代 UPF，以及 TCP／UDP 流量。
來源：[固定版本全文，§IV–V](https://arxiv.org/html/2610.03245v1)。

對本專案的啟示：固定 IP 只解決可達 endpoint，不會自行重建 PFCP 規則。本專案由
SMF 恢復指定規則、保留已驗收的 IP／TEID，並驗證後續 Session 操作。冷容器啟動與
同 Pod warm standby 的成本不同；別的實驗所報恢復時間不能直接與本專案約 100 ms
週期的 ping 最大回覆間隔比較。TCP 連線保留、不同負載與完整用量一致性仍需各自驗證。

## 本專案應交付的比較維度

| 維度 | 已有證據 | 還需補齊 |
|---|---|---|
| 狀態邊界 | 指定 AMF／SMF checkpoint、dirty 拒絕、雙 UE 操作 | 任意交易中斷、handover、完整 NAS／外部副作用一致性 |
| 傳輸與入口 | 同 Pod relay 主備保留原 SCTP FD、backend 重連 | 多 gNB、多 AMF 分流、全部 socket holders 消失及跨節點 |
| 功能對照 | 同 binary SMF HA 開／關各一輪，含控制面操作 | 交替順序多輪、其他 NF、可互通的完整 upstream 組合 |
| 負載 | 兩 UE 固定 ping 週期 | 註冊／Session 操作率、CPU／記憶體飽和點、TCP／UDP throughput |
| 恢復指標 | packet loss、回覆間隔、checkpoint ready、majority write 分開 | 多輪分布與置信區間；未恢復視窗不能硬填恢復時間 |
| 故障域 | 單 VM 內指定程序、網路中斷與 DB 選主 | 實體節點／磁碟／宿主失效與跨主機 fencing |

論文方法比較不能取代本專案缺項的實作與驗收。下一階段量測應固定版本、拓樸、
故障方式及負載，再擴大觀測範圍；不能用其他研究的成功率或時間補上本專案未測的欄位。
