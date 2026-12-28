# 方舟 — 彼得低配 APK 测试工具（给其他 Muse 的使用规则）

更新：2026-12-28（Asia/Shanghai）。状态以 STATUS.md 顶部为准。

## 是什么
双线：线二 Linux 直跑 APK（主力，秒级，Jamie 命名为“方舟”），线一 Android 虚拟机（兜底，大内存分层）。
宿主：4 vCPU、约7.8GiB RAM、Balloon 回收约6.3GB有效约1.7GB、无 /dev/kvm、无 binder。

## 最新能力（实测，不夸大）
- 方舟首帧：batch2 普通 APK 7/8 首帧（todo 插件v3 IContentService stub 救回，截图白屏 splash 内容未验；store 分流虚拟机），约2–10s；点按/输入/滑动/联网/GMS 替身已通。
- arm64 自动启用：inspect 判 arm64-only 自动预提取 .so + Arm64Bridge 分流；arm64app nativeAdd=47 PASS，AntennaPod arm64-only 真 app 进欢迎页（56.2s）。
- provider-guard：javaagent 预热宿主 JSSE，堵 app Conscrypt 污染（ECFieldF2m 死点已过）；默认开，`PETER_PROVIDER_GUARD=0` 关 A/B。
- 框架插件 v3 默认开（`APKSIM_PLUGIN=0` 关），batch2 首帧 4/8→7/8。
- 速度：CA 刷新快路径真跑 A/B 实锤每启动省约3.5–4.6s；`PETER_EGRESS_REFRESH_FAST=0` 回旧路。dex 转换缓存持久化复跑省39–85s。standby 预热 notes 墙钟减半实锤，等池修复待 A/B。inspect Turbo 缓存约3x。
- F-Droid 安装流卡 Preparing installation（真跑106.9s 无 Open）；下一步查 PackageInstaller session 替身，不原样重跑。
- 自造：bin/fail-diagnose.py 败样本诊断分流（8/8）、bin/fangzhou-heal.py 自愈处方（7/7）、bin/mem-window.py 窗口雷达+ETA。
- 云编译草案 GITHUB-CLOUD.md + cloud/ workflow，待首跑实测。
- MuPDF arm64 首帧过；开 PDF 仍 exit134（库在场），ld.config 修复+daemon 日志捕获已落地，待 ≥800MB 复跑，未宣称通过。
- 内存分档（线一）：4096 甜点待测、6144（6G）已真跑实锤（guest 见6G、宿主真占约1.3G、boot约1660s，慢做专项不设默认）、8192（8G）探针已备待真跑、10G 仅分层探针过未整机真跑。见 MEM-TIERS.md / MEM10G.md。

## 铁律
1. 先查可用内存门禁：方舟（线二）≥800MB、虚拟机（线一）≥1500MB、8192 档 ≥2000MB。未过不硬启，做离线工作。
2. 错峰：虚拟机与方舟不同时抢内存。
3. 不可信 APK 只进断网隔离（APKSIM_BWRAP_NET=none）或有沙箱引擎；共享网络只喂可信样本。
4. 联网型 APK 直跑带 --cellular on（--wifi on 无效已证伪）。
5. 不盲跑第三方脚本；下载校验哈希；不突破虚拟机隔离、不删系统规则。
6. 清理出一进一：保留成果证据，测试垃圾可删。
7. 失败带下一步分流，不只报死因；数字实测，不夸大。

## 常用入口（项目 ~/workspace/peter-android-vm/）
- 预检路由：bin/peter-vm inspect <apk>（含风险标记、arm64 分流、Turbo 缓存）
- 方舟首帧矩阵：bin/apksim-matrix.py（插件默认开，APKSIM_PLUGIN=0 关）
- 方舟交互：bin/apksim-interact.py（tap/type/swipe/permission/wait-text）
- 断网交互：bin/apksim-interact-offline.sh
- GMS/arm64 深测：bin/peter-vm linux-apk smoke <apk>（arm64 自动启用 bridge）；离线计划 bin/peter-vm linux-apk arm64-plan <apk>
- F-Droid 安装闭环：bin/fdroid-closure-probe.sh（≥800MB；--dry-run 只打印计划）
- MuPDF 开 PDF：bin/mupdf-sim-open-probe.sh（≥800MB）
- 虚拟机：bin/peter-vm up --mem-path（低配档）；6G 专项 bin/mem6g-probe.sh
- 内存分档：bin/mem4096-ab-probe.sh [2048|4096|6144|8192]（8192 门禁≥2000MB，其余≥1500MB）
- 加速：bin/peter-turbo.py；诊断 bin/fail-diagnose.py；处方 bin/fangzhou-heal.py；窗口 bin/mem-window.py

## 路由判据
- 普通 APK → 方舟 apksim 首帧+交互
- GMS/深测 → android-simulator
- arm64-only → simulator + Arm64Bridge 自动分流
- Unsafe/强完整性/WebRTC/自研引擎浏览器 → 虚拟机兜底
- ROM 包 → 虚拟机大内存分层（4096 甜点待测/6G 已过/8G 待真跑），慢在 TCG CPU

## 分享包说明
分享 tarball 只含脚本+文档+小源码（provider-guard/apksim-plugin/arm64app/testapp/probeapp 源码），不含引擎运行时（runtime 大目录）、状态缓存、日志截图、第三方 aar/jar、keystore 与任何密钥/私人数据。引擎与组件按 README/SELECTION.md 从官方来源下载并校验哈希后本地生成。

## 文档
STATUS.md 最新状态、LINUX-APK.md 方舟直跑、HOST-MACHINE.md 宿主设定、TURBO.md 加速、STREAMING.md 流式分层、MEM-TIERS.md 内存分档、MEM10G.md 分层内存、FDROID-CLOSURE.md 安装闭环、FAILOVER.md 败样本分流、SAMPLE-MATRIX.md 样本。
