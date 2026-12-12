# 專題進度分享（2026-12-08）

本分支提供單 VM active／backup HA 程式、部署工具與測試證據，供同學與老師檢閱。這是程序故障接手展示，整份 PDF 的要求尚未全部完成。

## 建議閱讀順序

1. [目前架構與驗收入口](CURRENT.md)
2. [專題報告與展示](SCHOOL_REPORT.md)
3. [原版目標 NF 對照](BASELINE_COMPARISON.md)
4. [完整規劃與未完成項目](PLAN.md)

五輪核心展示 5/5 通過；AMF／SMF／relay 各收到 3000/3000，UPF 2990/3000，最差回覆間隔 209.428 ms。另完成 12 組固定周邊的逐 NF 對照。這些是既有實驗結果，不代表跨主機 HA、整套原版比較或重複 A/B 統計已完成。全新部署指同一台既有 kind／kernel VM 上清空應用狀態後部署，並非從全新 OS 驗證。

## 對應程式版本

| 元件 | 本分支採用版本 |
|---|---|
| AMF／N2 relay | [16b976be](https://github.com/wuyodi/amf-Final-PJ/commit/16b976be3e90a9d5dd9fdf16a9933c05133363d8) |
| SMF | [4e531762](https://github.com/wuyodi/smf/commit/4e531762713ae3a6e79e381b14a9a131bf2488bc) |
| UPF | [616a4ff6](https://github.com/wuyodi/go-upf/commit/616a4ff6cbd2e7de2bccd39399f37425f373bcc8) |
| NRF | [daceecf5](https://github.com/wuyodi/nrf-Final-PJ/commit/daceecf54640580d18074479608b9058ca3fbc94) |
| CHF | upstream `724a2b9d` 加 [專題完整 patch](contributions/chf-project-snapshot.patch) |

[UPF MeasurementPeriod 研究候選](https://github.com/wuyodi/go-upf/commit/666b94b046715775211e41a32e3d2e98ade4d79a) 尚未部署，不在本分支 UPF pin 內；kernel 修正也仍是研究候選。CHF patch 僅分享至本專題，尚未提交官方上游 PR。

## 取得與建置

```bash
git clone --branch progress/single-vm-ha-20261208 --recurse-submodules https://github.com/wuyodi/free5gc-Final-PJ.git
cd free5gc-Final-PJ
git -C NFs/chf apply --check ../../ha/contributions/chf-project-snapshot.patch
git -C NFs/chf apply ../../ha/contributions/chf-project-snapshot.patch
make local-ha
```

先安裝相容 Go toolchain（本次使用 Go 1.26.2）。建置工具優先使用固定版本的 NFs submodules，也保留原本相鄰 checkout 的 fallback。部署另需 Docker、kind、kubectl、Helm、UERANSIM、gtp5g 核心模組與環境設定；依 [部署文件](README.md) 與 [目前入口](CURRENT.md) 準備。此分享快照未在另一台全新 VM 完成端到端驗證。

`ansible-helm` 的雙節點 SSET 部署與本分支 `ha/` 的單 VM 本機鎖／checkpoint 實驗是不同範圍。此分支保留主線同學已合併的工作，不將兩者宣稱為同一套驗收。

## 發布前檢查與限制

AMF、SMF 相關套件 race tests、CHF 的 cgf／charging／processor race tests 通過。Python 工具 154 項測試完成（2 項 skipped），包含新增的 pinned-submodule 建置案例。

UPF 秒數換算獨立 race regression 通過；完整 forwarder 測試失敗，核心 link 建立回報 operation not permitted，失敗路徑同時出現 race 與 nil-pointer panic。研究分支不視為可部署版本。

標準 NF Set／多 TNLA／SBI Binding、跨主機故障、完整 CHF 帳務持久化等缺口見 PLAN。N2 socket 接手依賴同一 Pod 中仍存活的 socket 持有者，不能抵抗整台 VM 消失。

不發布現場 runtime、checkpoint、資料庫、CDR、binary、封包擷取或私鑰；歷史文件中的這類本機路徑僅供原實驗環境追查。`lab/results` 保留量測及失敗證據。`lab/fixtures` 是公開的合成測試資料，見其 README。原量測以證據中記錄的 binary hash 為準，不宣稱重新建置會產生完全相同的位元組。
