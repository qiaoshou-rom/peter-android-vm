# 方舟上 GitHub 云编译（Actions）可行性

更新：2026-12-28。草案在 `cloud/.github/workflows/fangzhou-ci.yml`，
**未建仓库、未推送、未注册账号**——需 Jamie 账号与明确批准后才动。
状态以 STATUS.md 顶部为准。

## 结论先行
能装，而且是质变：公开仓库 Linux runner 4 vCPU / **16GB 真内存**
（本机有效约1.7GB），还有 /dev/kvm。方舟直跑不用再抢 Balloon 窗口，
线一虚拟机从 TCG 慢跑变 KVM 硬件加速，8G/10G/ROM 从“分层等效”
变真内存真跑。代价：每次 job 冷启动、引擎要现下载、样本 APK 要入仓
或走 artifact/Release 传入、结果靠 artifacts 回传。

## 额度与上限（公开资料，建仓前以 GitHub 官方文档复核）
- 公开仓库：标准 runner 免费、分钟不限；4 vCPU/16GB，磁盘约14GB 可用起。
- 私有仓库：2 vCPU/8GB；Free 每月约2000 Linux 分钟额度，超了计费。
- 单 job 上限 6 小时（360 分钟），草案主动收紧到 120/240 分钟防挂死。
- actions/cache 约10GB/仓，7 天不读会被回收；artifacts 免费额度小
  （Free 约500MB），截图日志设 retention 14 天、别传大文件。
- 嵌套虚拟化非官方支持：/dev/kvm 通常在但需 udev/chmod 放行，
  是否真加速以首跑实测为准，不夸大。

## 上云缺口审计（2026-12-28 本机实查）
1. **路径假设：基本干净。** bin/peter-vm 用 `Path(__file__).parent.parent`
   定 ROOT，runtime/state/logs 全相对项目根，无 /home/hatch 硬编码。
   入仓只带脚本+文档+小源码；runtime 9.7G、state 1.9G 不入仓。
2. **引擎运行时：现下载。** `bin/peter-vm install` 从 dl.google.com /
   corretto.aws 官方下载并校验哈希（JDK sha256、系统镜像 sha1），
   云上直连比本机代理更顺。apksim/simulator 引擎同理按 SELECTION.md
   官方来源装，下载目录进 actions/cache 免每跑重下。
3. **egress 代理/CA：云上要关。** 本机靠代理+CA 刷新（快路径已省
   2.7s/启动）；云上直连无代理，workflow 里 unset *_proxy，
   refresh-egress-truststore 不跑或保持快路径空转。联网型 APK
   --cellular on 规则不变。
4. **bwrap/userns/Xvfb：需装+放行。** runner 默认无 bubblewrap/Xvfb，
   apt 装；Ubuntu 24.04 限制 unprivileged userns，草案加 sysctl 放行
   （失败不致命，断网隔离降级要记录）。软件渲染 llvmpipe 同本机。
5. **内存门禁：放宽不取消。** 16GB 真内存下 800/1500/2000MB 门禁
   几乎恒过，但保留防并行自伤（本机实锤 3 JVM 压 avail 到65MB）；
   mem-window 雷达云上退化为记录仪。standby 预热池、流水线、
   分 dex 并行在真内存下可重新 A/B（本机降级的并行可能翻案）。
6. **样本与证据：** 样本 APK 入仓注意体积与版权，只放自有/开源样本；
   不可信 APK 仍只进断网隔离。截图/logs 走 upload-artifact 回传。
7. **线一预期：** KVM 若通，6G boot 本机 TCG 约1660s，云上预期
   分钟级（待实测不夸大）；8192/10240 档真内存直接验，ROM 包
   （Jamie 兄弟说需8G）云上 16GB 正好。mem-path 落盘可退役或保留对照。

## 合规边界
- 只作 APK 测试 CI（首帧矩阵、安装闭环、大内存专项），
  不用作通用算力、常驻服务、挖矿或绕额度滥用；公开仓免费不等于无限滥用。
- 不入仓：密钥、keystore、私人数据、第三方大运行时、未授权样本。
- 建仓/推送/注册账号需 Jamie 明确批准；批准前草案只躺在 cloud/。

## 落地顺序（批准后）
1. Jamie 建仓（公开=16GB免费，私有=8GB有额度，二选一他拍板）。
2. 脚本+文档+小源码入仓，workflow 移到仓库根 .github/workflows/。
3. 首跑 fangzhou 模式验：依赖装齐、引擎下载校验、矩阵首帧、artifact 回传。
4. 再跑 vm-kvm 模式验 /dev/kvm 真加速与 8192 档，数字回来更新本文与 STATUS。
