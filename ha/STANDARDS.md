# 規範版本與本機實作對照

2026-12-08 核對以下 Release 17 原文；這是設計對照，不是標準相容性認證。
先固定已核對版本，避免將不同版次的章節或機制混用。其餘提案規範仍待逐條核對。

| 原文 | 本輪核對範圍 | 與目前程式的差異 |
|---|---|---|
| [TS 23.501 V17.15.0](https://www.etsi.org/deliver/etsi_ts/123500_123599/123501/17.15.00_60/ts_123501v171500p.pdf#page=295) | §5.21.2.2 規劃移除；§5.21.2.3 自動恢復；§5.21.3 NF Set | 原文的移除流程區分有／無 UDSF，並涉及 Context 與 RAN／NRF 協作。本機 checkpoint 與 relay 保留 socket，不代表已實作所有標準 AMF Set 移除步驟。 |
| [TS 29.500 V17.16.0](https://www.etsi.org/deliver/etsi_ts/129500_129599/129500/17.16.00_60/ts_129500v171600p.pdf#page=117) | §6.12.1 Binding Indication | 原文可將後續資源請求綁定到 NF instance／service instance／set。本機固定 SMF endpoint 與單 owner 提供續接路由，但沒有據此證明跨邏輯 SMF 的標準 binding 實作。 |
| [TS 23.527 V17.6.0](https://www.etsi.org/deliver/etsi_ts/123500_123599/123527/17.06.00_60/ts_123527v170600p.pdf#page=9) | §4.2、§4.3.2 UPF 恢復；§4.7.3 成組 PFCP 控制轉移 | 原文含 restart detection／PFCP 恢復，以及使用 Session Set Modification 改變 Report 目的 SMF。本機已測指定規則恢復；SMF 接手維持原 endpoint，不能稱為不同 SMF IP 的成組轉移驗收。 |
| [TS 38.413 V17.15.0](https://www.etsi.org/deliver/etsi_ts/138400_138499/138413/17.15.00_60/ts_138413v171500p.pdf#page=110) | §8.7.3 AMF Configuration Update；§8.13.1 UE TNLA Binding Release | Binding Release 是要求 RAN 解除 UE TNLA binding 並保留 user plane／UE context 的協定程序。本機 relay 保留原 gNB socket，不能算已驗證此程序或多 TNLA。 |
| [TS 29.244 V17.10.0](https://www.etsi.org/deliver/etsi_ts/129200_129299/129244/17.10.00_60/ts_129244v171000p.pdf#page=84) | §5.22.1 SMF Set 控制模式 | 規範區分每 Set 一條 association 與每 SMF 各自 association；本機維持單一 logical SMF identity，不據此宣稱已完成 Set 能力協商。 |
| [TS 33.501 V17.16.0](https://www.etsi.org/deliver/etsi_ts/133500_133599/133501/17.16.00_60/ts_133501v171600p.pdf#page=66) | §6.4.5 NAS COUNT | 同一 KAMF 下不能任意將 COUNT 歸零。本機 `ha_store.go` 保存／還原 UL／DL COUNT 與安全狀態，測試拒絕超出 24-bit 的計數；指定接手實測確認 COUNT 保留。未涵蓋所有 access type／handover 的安全程序。 |
| [TS 38.412 V17.0.0](https://www.etsi.org/deliver/etsi_ts/138400_138499/138412/17.00.00_60/ts_138412v170000p.pdf#page=8) | §7 SCTP transport | NGAP PPID 60、目的 port 38412，區分 UE／非 UE streams，並描述多路徑／端點冗餘。本機 relay 使用單 IPv4，保留 stream 與原 socket；未驗收 multihoming、DTLS 或多 gNB。 |
| [RFC 9260](https://www.rfc-editor.org/rfc/rfc9260.html#section-6.4) | §6.4 multihoming；§5.2.4 restart | SCTP 網路多路徑與 association restart 是不同於程序持有 FD 的機制。本機 SCM_RIGHTS 只保留同 kernel 內原 association；不能以此證明跨主機移轉。TS 38.412 此版引用 RFC 4960，RFC 9260 是另列的更新參考。 |
| [TS 29.281 V17.5.0](https://www.etsi.org/deliver/etsi_ts/129200_129299/129281/17.05.00_60/ts_129281v170500p.pdf#page=27) | §7.2 Echo、§7.3.1 Error Indication | Echo 為路徑存活探測，Error Indication 涉及未知 tunnel。本機 N3／N6 drop 只證明指定短暫中斷後恢復，沒有等同驗證所有 GTP-U path/error 處理。 |
| [TS 23.502 V17.15.0](https://www.etsi.org/deliver/etsi_ts/123500_123599/123502/17.15.00_60/ts_123502v171500p.pdf#page=93) | §4.2.7.3 AMF 故障／維護；§4.17.12.2 binding | AN 偵測到 AMF 故障後的 TNLA 處理，及 consumer 根據 binding 選擇後續請求目的地，是具體協定流程。本機 relay 保持 frontend、固定 endpoint 接手，並不等同所有標準 reselection 程序。 |

從主專案目錄解析的程式核對入口：`../amf-Final-PJ/internal/n2relay/`、
`../smf/internal/context/ha_store.go`、`../smf/internal/sbi/processor/upf_restoration.go`。
固定 endpoint、同一 logical NF identity 與本機 ownership 是目前 active／backup
設計的前提；要擴充為多邏輯 NF 的 Set 路由，需另外實作、驗證 discovery、binding、
Context 轉移與排他控制，不能只加 header 或名稱就宣稱完成。

PFCP Request／Response 的編碼應核對 TS 29.244 §7.5.2／§7.5.3；
RESTI 條件及含義見 §7.5.2、§8.2.136，不能把保留明確 IP／TEID 的本機恢復，
推論為已涵蓋 UPF 動態配置地址的全部情境。

提案所列九份 TS 與 RFC 已固定閱讀版本；以上只核對列出的相關條款。
仍需完成相關研究比較，並補足上表未驗證的功能與逐程序證據。
版本對照僅建立閱讀基準，不會把原有未完成項目改列為已完成。
