# 边用边迭代记录 2026-12-28
- 解包审计：334K tarball，脚本+文档+小源码，无不明二进制（bin 全脚本/Java源），网络只走 dl.google.com/corretto.aws 官方下载+校验，apksim 不盲跑 install.sh。安全。
- 本机实测：doctor 正常，x86_64/4核/7.8GiB，Balloon 回收 6292MB、可用仅 288MB，无 /dev/kvm；linux-apk doctor ready=false（引擎运行时不在分享包内，需 install 现下载，且内存门禁 800MB 未过）。
- 形态：线二 Linux 直跑 APK（apksim/Robolectric 族，秒级首帧 7/8）+ 线一 Android 模拟器兜底（TCG 慢）。不是 AndVM 本体，不能直接跑 arm64 厂商皮整机。
- ROM 测试评估：测普通 APK/自有应用/空壳 APK 首帧与安装闭环可行；测传音/Oxygen/eu 整包开机不行（那是 system 镜像+框架，不是单个 APK）。arm64-only 靠桥分流，重 native 受限。
- 云编译：GitHub Actions 公开仓 4核16GB+KVM 预期（草案 cloud/.github/workflows/fangzhou-ci.yml 已备，未建仓未推送）；CircleCI 30k credits/月。云上 16GB 真内存+KVM 若通，线一从 TCG 分钟级变硬件加速，8G/10G 档真跑。缺口：引擎现下载、bwrap/Xvfb 需 apt、egress 代理云上关、样本 APK 入仓版权、artifacts 回传。需用户批准建仓后首跑实测。
- 下一步：用户批准建 GitHub 仓→首跑 fangzhou 模式→再验 KVM；本机等内存窗口≥800MB 再 install 引擎试 smoke。
