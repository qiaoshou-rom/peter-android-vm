# 方舟 — 彼得低配 APK 测试工具

双线架构：线二 Linux 直跑 APK（主力，秒级，Jamie 命名为“方舟”），
线一 Android 虚拟机（兜底，大内存分层）。无 KVM 的低配 Linux 上测普通 APK
（不测游戏）：方舟首帧 batch2 7/8（todo 插件v3 救回，store 分流虚拟机）、arm64-only 自动分流真 app 已通、
provider-guard 堵 Conscrypt 污染、框架插件默认开；虚拟机 6G 分层已真跑
实锤（慢做专项），8G/10G 待真跑不夸大。

选型理由见 [SELECTION.md](SELECTION.md)，最新状态见 [STATUS.md](STATUS.md)，
使用规则见 [USAGE-FOR-MUSE.md](USAGE-FOR-MUSE.md)，
性能调参见 [PERF.md](PERF.md) / [TURBO.md](TURBO.md)。

## 快速开始

```bash
cd ~/workspace/peter-android-vm
./bin/peter-vm doctor          # 检查宿主与组件
./bin/peter-vm install         # 下载官方 Java/Android 组件并建 AVD（可重复跑）
./bin/peter-vm up --profile balanced
./bin/peter-vm status
./bin/peter-vm inspect /path/to/app.apk   # 静态预筛：ABI/GMS/minSdk→建议引擎，不启动虚拟机
./bin/peter-vm linux-apk doctor           # 线二单进程预筛引擎自检（不启动）
./bin/peter-vm linux-apk smoke /path/to/app.apk  # Linux 直跑：启动/UI树/截图/日志/停止（可用<800MB 拒绝盲启）
./bin/peter-vm linux-apk smoke --keep app1.apk   # session 常驻；下一包 smoke --reuse --keep app2.apk 换包复用，收尾 linux-apk stop
./bin/peter-vm linux-apk batch --tap-center app1.apk app2.apk  # 批量预筛：常驻 session 逐个换包，JSON 报告 logs/linux-apk-batch-report.json
./bin/peter-vm linux-apk arm64-plan app.apk  # arm64-only 离线计划+预提取，不启动
./bin/fdroid-closure-probe.sh --dry-run      # F-Droid 安装闭环计划（真跑需可用≥800MB）
./bin/mupdf-sim-open-probe.sh --dry-run      # MuPDF 开 PDF 真渲染计划（真跑需可用≥800MB）
./bin/mem4096-ab-probe.sh --dry-run          # 内存分档计划（4096/6144 门禁≥1500MB，8192≥2000MB）
./bin/peter-vm install-apk /path/to/app.apk
./bin/peter-vm launch com.example.app
./bin/peter-vm shot artifacts/shot.png
./bin/peter-vm logs --lines 300
./bin/peter-vm smoke --apk /path/to/app.apk --package com.example.app
./bin/peter-vm down
```

## 三档配置

| 档位 | guest 核 | guest RAM | 分辨率 | 用途 |
|---|---|---|---|---|
| low | 2 | 1536 MB | 540x960 | 日常低配（QEMU `-m 1536` 透传绕过模拟器 2048 下限，2026-12-27 实测 boot 315s+ready 98s、非黑截图、APK 冒烟全链路通过） |
| balanced | 3 | 2048 MB | 720x1280 | 日常 APK 测试（默认方向） |
| max | 4 | 3072 MB | 720x1280 | 吃满 CPU；宿主可用内存不足时会 swap/OOM，慎用 |

最终默认档以实测基准为准，见 PERF.md。单次覆盖：
`./bin/peter-vm up --cores 4 --memory 3072 --width 540 --height 960`

## 内存分档（线一，大内存专项）

| 档位 | 状态 | 门禁 | 说明 |
|---|---|---|---|
| 4096 | 探针已备待真跑 | 可用≥1500MB | 甜点候选：boot 显著快于 6G 且 install/launch 不超时才升日常大档 |
| 6144（6G） | 已真跑实锤 | 可用≥1500MB | guest 见6G、宿主真占约1.3G、boot约1660s；慢在 TCG CPU，不设默认 |
| 8192（8G） | 探针已备待真跑 | 可用≥2000MB | 只验 guest 见8G、宿主真占仍约1.3–1.8G 等效成立 |
| 10240（10G） | 仅分层探针过 | — | 地址空间+热冷分层等效，未整机真跑 |

入口 `bin/mem4096-ab-probe.sh [2048|4096|6144|8192]`，判据见
[MEM-TIERS.md](MEM-TIERS.md)；方舟日常门禁可用≥800MB。

## 速度与开关

- 启动前 CA 刷新快路径真跑 A/B 实锤：music/password 墙钟每启动
  省约3.5–4.6s、RSS 不升；旧路 `PETER_EGRESS_REFRESH_FAST=0`。
- dex 转换缓存持久化（state/sim-cache），同包复跑免重转大包省39–85s。
- standby 预热池 opt-in（PETER_FANGZHOU_STANDBY=1）：notes 墙钟
  2.4s→1.2s 实锤；等池修复已落地待窗口 A/B。快渲染/流水线/
  lean client 均为 opt-in 待窗口判据，不宣称默认收益。
- 自造工具：bin/fail-diagnose.py 败样本自动分流诊断（标注集8/8）、
  bin/fangzhou-heal.py 失败自愈处方生成（自测7/7）、
  bin/mem-window.py 窗口雷达（五档匹配+ETA 预测抢跑）。
- GitHub 云编译草案：GITHUB-CLOUD.md + cloud/.github/workflows/
  fangzhou-ci.yml（公开仓4核16GB+KVM 预期，待首跑实测不夸大）。
- provider-guard 默认开，`PETER_PROVIDER_GUARD=0` 关；
  框架插件默认开，`APKSIM_PLUGIN=0` 关。
- inspect Turbo 内容缓存约3x；Peter Turbo 绑核/PSI 门禁/克隆缓存，
  见 [TURBO.md](TURBO.md)。

## 分享包

分享 tarball 只含脚本+文档+小源码，不含引擎运行时大目录、状态缓存、
日志截图、第三方 aar/jar、keystore 与任何密钥/私人数据。引擎与组件按
SELECTION.md 从官方来源下载、校验哈希后本地生成；不可信 APK 只进断网
隔离，门禁与铁律见 USAGE-FOR-MUSE.md。

## 说明

- 镜像：API 30 `google_apis` x86_64（可调 `config/default.json`）。
- 渲染：SwiftShader 软件渲染，`hw.gpu.enabled=yes`，否则截图黑屏。
- 已关闭：音频、摄像头、传感器、动画、定位/Wi-Fi 扫描等非必要项。
- 下载只走官方来源（dl.google.com、corretto.aws），带校验和验证；
  sdkmanager 在本机代理下会崩，脚本自动改走官方仓库直下同一批包。
- 无 KVM 时冷启动和装大 APK 是分钟级；普通 APK 尽量流畅，
  大型游戏/arm64-only 重 native 应用仍受限。
- 宿主内存会被 hypervisor Balloon 大幅回收（实测最高 6292/7997MB，
  有效内存约 1.7GB，加压也不回落）。`up` 默认要求启动前可用
  ≥1500MB，否则拒绝启动防 swap/OOM（`--min-available`/`--force`
  可调）；`doctor`/`status` 会显示 Balloon。
