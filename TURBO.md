# Peter Turbo 直装组加速器（2026-12-28 发明）

GitHub 创意缝合：ccache/Bazel 内容寻址缓存 + systemd-oomd PSI 压力门禁
+ QEMU taskset 绑核调优，结合宿主设定（4 vCPU AVX-512、真内存~1.7GB、
btrfs compress-force=zstd:3、zswap 3.4x、swappiness=1）。
实现：`bin/peter-turbo.py`（gate/run/cache/bench）。

## 四组件
1. **PSI 双门禁** `gate`：avail + /proc/pressure/memory。PSI some avg10>20
   判 thrash 不开引擎（avail 好看也拦）；≥1500 线一+线二、≥800 线二、
   ≥500 线二轻量。替代只看 avail 的窗口误判。
2. **绑核调度** `run --cores 0,1 -- cmd`：taskset + ionice + oom_score_adj
   降 0 防杀（子进程继承）。建议直跑绑 0,1、TCG 绑 2,3 互不抢。
3. **内容寻址缓存** `cache_get/put`：sha256(APK)+tag → state/turbo-cache/
   （btrfs 自动 zstd 压缩）。inspect/转换结果复用，出一进一可清。
4. **bench 探针**：绑核抖动/缓存/zstd 离线实测。

## 实测（2026-12-28 06:45，avail~770MB，logs/peter-turbo-bench-20261228-0645.json）
- 绑核：CPU 循环均值 0.319→0.311s，**变异系数 11.91%→3.50%，抖动降 3.4x**，
  max 0.409→0.332s。绑核不提均速、砍长尾——首帧计时更稳、超时误判更少。
- 缓存：hello.apk miss 3.8ms → hit 0.2ms（19x；大包 inspect/转换收益更大，
  转换缓存已有 644MB 落盘先例）。
- zstd：APK 已压缩，-3 比 1.07/0.02s，-19 比 1.08/0.37s → **高级别证伪**，
  缓存靠 btrfs zstd:3 自动压缩足够，不手动压。
- run 包装实证：affinity=[2,3]、oom_adj=0 生效。
- gate 实证：avail780 + PSI mem 0.14 → line2-light（旧 800 门禁会误判全关）。

## 下一步（≥800MB 窗口）
- apksim/simulator 启动命令套 `peter-turbo run --cores 0,1`，A/B 首帧长尾。
- inspect 结果接 cache，batch2 八样本二跑验证命中。
- PSI 门禁接进 apksim-matrix --min-avail 旁路判定。

## 火种001缝合（2026-12-28 06:50，avail~400MB离线）
- `clone src dst`：copy_file_range进程内克隆，64MB median 1.96ms vs
  shutil 157.72ms（约80x，hash一致）；注意cp本身已走快通道且Python
  启动~60ms掩盖收益，快照/缓存克隆须进程内调用clone_file，别shell逐文件。
- `run --batch`：SCHED_BATCH(3)+ionice idle+绑核实证，后台转换让交互。
- `ab-prep -- <engine cmd>`：生成绑核/不绑A/B命令+PSI门禁判定，
  avail>=800窗口交替3轮比首帧max/CV（直跑0,1/TCG2,3）。
证据 logs/turbo-clone-batch-20261228-0650.log

## 火种001 inspect接线（2026-12-28 06:54）
inspect 结果接内容缓存（inspect-v2 钥匙）+ 路由预测预热 WILLNEED
（门禁 avail>=500/PSI<=20，有界96MB）。batch2 八样本 miss 4.79s
→ hit 1.61s。证据 logs/inspect-turbo-cache-prewarm-20261228.json。

## 方舟速度专项（2026-12-28 09:42，avail~380-450MB 离线）
全链剖析（6 样本 logs/apksim-matrix-20261228-{063816,0713-plugin}.json
阶段戳 + 本轮实测）：墙钟中位占比 Top3 =
① 启动前 egress CA 刷新 ~2.77s（约40%，快样本过半）
② 首帧后退出/截图/存翻译类 0.46-2.79s（约24%）
③ framework-ready 段 0.73-2.26s（约15%）；jvm+index 约6%、
activity 约8%、渲染约6%。inspect 已缓存 0.12-0.34s 非瓶颈；
交互单步 0-0.35s、截图 0.18s（fdroid flow3 json），等待占大头
是业务等待非引擎。simulator 侧 startup totalMs 约10-11s
（applicationMs 4.5-5.0s 最大，antennapod/mupdf 日志），
smoke 墙钟 15-56s 含转换/截图/停机，另排。
- **① 真因**：bin/apksim-bwrap 每启动跑 refresh-egress-
  truststore.py，其 subject() 对 bundle 121 张证书逐个 spawn
  openssl，且 Hatch CA 排最后（index120）= 每启动 121 次
  openssl 约2.77s，CA 没轮换也照付。
- **修复落地**：refresh 脚本加快路径——存量 CA pem 仍逐字在
  bundle 且 truststore 在 = 未轮换，纯字符串匹配跳过 openssl；
  miss（真轮换）才全扫描。A/B 开关 PETER_EGRESS_REFRESH_FAST=0
  回旧扫描。离线 A/B：2.768s→0.057s，中位省 **2.71s/启动
  （49x）**，CA/truststore 哈希不变，轮换-miss 模拟正确走
  全扫描保现有。证据 logs/fangzhou-speed-refresh-ab-
  20261228-0942.log。投影 matrix 墙钟：password 5.3→约2.6s、
  music 5.8→约3.1s、pdf 6.3→约3.6s，batch8 省约21.7s；
  成功率不降（逻辑等价，未轮换时输出文件零改动）。
- **≥800MB 窗口 A/B**：同两样本交替跑
  `bin/apksim-matrix.py --min-avail 800 music=artifacts/external/batch2/music-7.0.3.apk password=artifacts/external/batch2/password-4.6.2.apk`
  与 `PETER_EGRESS_REFRESH_FAST=0` 同命令，判据 wall 各降
  约2.5s±0.5、first_frame_ms 不变（±15%）、result 同 pass、
  peak_rss 不升；再跑一联网样本（如 F-Droid interact）确认
  https 不破。
- 下一速度队列：② 首帧后 saved translated classes/退出段
  （查 apksim 缓存写是否可异步/跳过已缓存样本）；③ framework
  段预热（常驻 daemon 复用 framework）；simulator
  applicationMs 与 smoke 墙钟差段剖析。
- **② 第二刀（09:38–09:40，avail~294-356MB 离线）**：首帧后段
  量化（wall-ff-CA2.77）：首跑存类样本 post 中位 2.22s
  （notes745类2.02/calendar1337类2.82/fm977类2.42/pdf3类1.81），
  复跑无存类中位 0.69s（music0.49/password0.88）。存翻译类是
  首跑大头且摊销合理（复跑省约1.5s）；pdf 只存3类却1.81s 的
  异常指向批内竞争——apksim 启动器 per-APK AOT 缓存 miss 时
  detach 后台 --build-apk-aot --wait-pid，本样本退出即与下一样本
  抢 CPU/内存写 63-100MB .aot：0638 批测窗口内两构建
  （06:38:28-48、06:38:52-39:02）+两失败（06:39:58、06:40:08，
  build.log record rc=10 白烧），cds 共411MB。
  **落地（bin/apksim-matrix.py child_env/parse_exit）**：
  ① 矩阵默认 APKSIM_APK_AOT_AUTO=0（PETER_MATRIX_AOT_AUTO=1
  恢复；AOT 命中照用只不新建，批测不再被后台构建污染墙钟/RSS/
  avail）；② -Dapksim.exitMarks=true 经 JAVA_TOOL_OPTIONS 注入
  （走 --jvm 会禁 AOT 命中故不用），退出分段 net flush/profile/
  class cache/scratch + saved_classes + post_first_frame_sec
  解析进 JSON（PETER_MATRIX_EXIT_MARKS=0 关）；③ 一次性预筛
  开关 PETER_MATRIX_CLASS_CACHE=0 跳存类（默认开，复跑受益）。
  离线实测：py_compile、dry-run、parse 单测、env 四开关全过，
  证据 logs/fangzhou-speed-postframe-20261228-0945.log；旧版
  备份 /tmp/apksim-matrix.py.bak-0945。矩阵 RSS 轮询 0.72ms/次
  非瓶颈、插件 jar 3.5KB 拷贝可忽略，均已排除。
- **≥800MB 窗口 A/B（合并第一刀）**：music+password 交替跑
  默认 vs `PETER_EGRESS_REFRESH_FAST=0 PETER_MATRIX_AOT_AUTO=1`，
  判据 wall 各降约2.5s、first_frame ±15%、同 pass、RSS 不升、
  截图字节同量级、exit_marks 落 JSON 且 class_cache 段与
  saved_classes 对应；再一新样本首跑验 post 段与后台无 cds
  新文件。下一队列：③ framework 常驻预热；simulator
  applicationMs/smoke 差段；exit_marks 实测后若 scratch/net
  段大再打。

## 方舟速度路A：framework 常驻预热 standby（2026-12-28 09:40，avail~300MB 离线）
- 量化（6 样本 matrix 063816+0713-plugin 阶段戳）：jvm-main 中位
  131ms、apk-indexed 段 281ms、**framework 段（indexed→ready）
  中位 1030ms（734–2262）**、activity 段 575ms、render 段 444ms。
  framework 是首帧前最大单段。
- simulator 差段：startup totalMs vs smoke 墙钟 = arm64app
  9.16s/15.3s、AntennaPod 10.96s/56.2s、MuPDF 16.45s/30.4s、
  todo 15.93s/105.8s。差段大头是 dex 转换（MuPDF 转换 7.0s
  日志实锤、todo 含转换）+ hierarchy/截图/stop + 等待，不是
  applicationMs 本身（3.8–9.3s）；转换缓存命中后差段应收窄，
  复跑同包是判据。
- **真因**：apksim 自带 warm launch standby（framework 已 boot
  的 JVM 等 APK，amd64 约 105MB），但 Linux 默认关
  （APKSIM_STANDBY=1 才开），且 socket 在 /tmp——方舟 bwrap
  每跑 tmpfs /tmp，standby 跨跑不可见，每启动冷付 framework。
- **落地（opt-in）**：bin/apksim-bwrap 新增
  PETER_FANGZHOU_STANDBY=1：per-work 持久目录 bind /tmp +
  APKSIM_STANDBY=1（池 APKSIM_STANDBYS 默认1）；离线模式
  （APKSIM_BWRAP_NET=none）强制冷启防 netns 串扰；默认关，
  =0/未设即旧冷路 A/B。离线实测 bash -n 过、双模式
  --version rc0（0.151/0.073s）、不误 spawn standby。
  证据 logs/fangzhou-standby-routeA-20261228-0945.log。
- **≥800MB 窗口 A/B**：同两样本（music/password）matrix 先冷
  跑一轮（standby 池填充，首跑不计），再
  PETER_FANGZHOU_STANDBY=1 连跑两轮 vs 冷跑，判据
  framework-ready 段降 ≥700ms、wall 降 ≥0.7s、first_frame
  同 pass、standby RSS ≤150MB 且 avail 不塌；联网样本验
  https 不破；离线样本验仍冷启隔离。过判据再议默认开
  （batch/interact 连续启动收益最大，单发首跑无收益）。
- **路A盲点修正（同日）**：`--plugin` 不在 warm 白名单
  （EXTRA `-Dapksim.plugin.*` 落 `*` 清 WARM_OK）且
  APK_AOT_OFF=1，矩阵默认带插件 → music/password standby
  A/B 恒冷启、会误判 standby 无效。启动器自报实锤：
  `cold launch: the option -Dapksim.plugin.0 rules a standby
  out`。已落地：bwrap standby+plugin 时 WARN +
  APKSIM_COLD_WHY_LOG=1 留痕；matrix JSON 记
  standby/warm_eligible，批末自动 --stop-standbys 回收
  约105MB（PETER_STANDBY_KEEP=1 保留）。证据
  logs/fangzhou-standby-plugin-guard-20261228-0948.log。
  **修正 A/B**：standby 判据样本须无插件（notes/calendar
  APKSIM_PLUGIN=0 连跑，首跑填池不计）；music/password
  只验插件冷路。长线：插件两修复烘焙进 patched jar
  （android 包已有 ApkSimPatch 路线，IPM wrap 待钩子）
  才能全样本 warm+AOT，排速度队列下一项。

## 方舟速度：simulator dex 转换缓存持久化（2026-12-28 09:44，avail~300MB 离线）
- 量化：MuPDF 同包转换 6996+9509ms 两次、AntennaPod 38858ms、
  todo 84635ms、5621 类包三次 14–21s。缓存默认
  /root/.cache/composeai 临时区，VM 重启即丢（09:22 重启后
  只剩 MuPDF 3.6M），同包复跑必重付转换，是 smoke 墙钟差段
  最大头。
- 落地：bin/peter-vm linux_env 默认
  XDG_CACHE_HOME=state/sim-cache（持久），PETER_SIM_CACHE=0
  回旧路，调用方 XDG 不覆盖；存量缓存已迁移。离线 env 三
  模式实测过，证据 logs/fangzhou-dexcache-persist-20261228-0950.log。
- ≥800MB 判据：MuPDF 复跑无 converting 行、墙钟降约7–9s、
  同 pass；大包（todo/AntennaPod）首跑后复跑应省 39–85s。

## 方舟速度路B：activity/render/indexed 细拆 + 快渲染档 opt-in（2026-12-28 09:46，avail~205-347MB 离线）
- 细拆（6 样本阶段戳，logs/apksim-{notes,calendar,filemanager,pdf}-
  20261228-063816.log + {music,password}-0713-plugin.log）：
  indexed 中位 281ms（冷批 312–480，约2k entries；暖批 248–250；
  pdf 463 entries 仅 200，索引与 entries 相关且缓存已持久在
  work-bind/.apksim-cache，不重复造）、framework 1030ms、
  activity 575ms（454–963，music 963 含 MusicService 启动）、
  render 443ms（长尾 filemanager 1487/calendar 1011/notes 590，
  pdf/password 89）。默认截图 822x1782=411x891dp@2（1.46M px）。
- **落地 bin/apksim-matrix.py**：① `PETER_MATRIX_FAST_RENDER=1`
  opt-in 快渲染档 `--device 411x891@1 --anim-scale 0`（同 dp 布局、
  像素量 1/4、关动画等待；PETER_MATRIX_DEVICE 覆盖档位；两属性
  -Dapksim.device/-Dapksim.animScale 均在 standby warm 白名单，
  不破预热资格）；默认关=旧路，截图证据分辨率不变。②
  parse_stages 分段（indexed/framework/activity/render）落 JSON，
  A/B 直接判。离线实测 py_compile、6 日志 parse 中位与剖析一致、
  双模式 dry-run 正确，证据 logs/fangzhou-speed-routeB-20261228-0952.log，
  旧版备份 /tmp/apksim-matrix.py.bak-routeB-0146。
- **≥800MB 窗口 A/B**：filemanager+calendar（render 长尾）默认 vs
  PETER_MATRIX_FAST_RENDER=1 交替跑，判据 render 段降 ≥30% 或
  first_frame 降 ≥300ms、同 pass、截图 411x891 非黑布局同、
  RSS 不升；过判据议预筛默认开、深测关。activity 段 app 自身
  onCreate 为主，无通用跳过；indexed 靠既有持久缓存+standby。

## 方舟变态提速路C：预测式流水线预备下一样本（2026-12-28 09:47，avail~220-662MB 离线）
- 量化：批测全串行（apksim-matrix for 循环、linux-apk batch for 循环，
  代码实锤）；simulator dex 转换 2.5-11ms/类（22 条日志：todo
  84635ms/12708类、AntennaPod 38858/8427、MuPDF 6996/1447），
  转换器 dex2jar 2.4.39 无 parallel/thread 开关（jar strings 零命中），
  多 dex 样本多（signal 6 dex、fdroid/newpipe/password 3 dex）但
  simulator 无 convert-only CLI，预转换须起第二 JVM 与当前样本抢
  内存，低配门禁下不落地，只排队列等窗口判据。
- **落地 bin/apksim-matrix.py**：`PETER_MATRIX_PIPELINE=1` opt-in
  流水线——当前样本跑首帧时后台线程预备下一样本（拷贝 APK 进
  WORK tmp+rename 原子 + WILLNEED<=32MB + sha256 预计算），
  门禁 avail>=max(400,min_avail-200) 且 PSI some avg10<=20，
  未过只记录 pipeline_skip 不抢内存；预备失败不拖垮批测；
  JSON 记 pipeline_prep/prep_sec/sha256。默认关 A/B 可回滚
  （旧版 /tmp/apksim-matrix.py.bak-routeC）。
- 离线实测：py_compile 过；avail341 门禁正确 skip；avail610
  四样本 prep 0.075-0.205s/样本（串行总 0.584s），与上一样本
  墙钟 5-13s 重叠即完全隐藏；overlap 模拟墙钟不增。证据
  logs/fangzhou-pipeline-routeC-20261228-0955.log。
- **≥800MB 窗口 A/B**：batch2 四样本默认 vs PETER_MATRIX_PIPELINE=1
  交替，判据 batch 总墙钟降>=0.3s、同 pass、RSS/avail 不塌、
  pipeline_prep=true 落 JSON。变态队列下一项：simulator 预转换
  流水线（需 convert-only 入口或第二 session 限核限内存实测）、
  分 dex 并行转换（改 simulator 转换器，收益投影多 dex 包 2-3x）。

## 方舟速度路A2：simulator client 瘦身 hierarchy/截图/stop（2026-12-28 09:45–09:52，avail~286–826MB 离线，不打包）
- 量化：simulator smoke 每跑起 5 次 JVM（start+hierarchy cmd+
  screenshot cmd+logs+stop，antennapod/mupdf/arm64app 日志各
  5 条 bwrap 行实锤），后 4 次是纯 client 只连 daemon 控制
  socket、不跑 app 代码，却继承全套 JAVA_TOOL_OPTIONS：
  provider-guard javaagent+arm64 agentpath/props+代理/truststore。
  离线实测死 session `cmd hierarchy`：lean 中位 0.309s vs
  guard 0.874s（每 client 白付约0.56s，smoke 约2.2s，batch
  tap+截图再 2 次）；经 peter-vm 入口 lean 0.837 vs 旧路
  1.77s（宿主负载噪声大，方向一致）。apksim 侧 nodes
  0.05–0.35s/shot 0.09–0.19s/quit 0.35–0.41s（interact json）
  本就便宜，非瓶颈；固定等待另有 smoke 轮询 sleep10 x2、
  截图黑屏重试 sleep5 x2。
- **落地 bin/peter-vm lean_client_env()**：cmd/logs/stop 与
  smoke/batch 全部 post-start client 调用剥 guard/agentpath/
  peter props/elf.dir/代理/truststore（保留 java.io.tmpdir，
  session 文件在其下；bwrap 前缀保留，namespace 不变）；
  start/blockers 保持全 env（guard/bridge 必须在跑 app 的
  daemon JVM；reuse-update 新 JVM 由 daemon spawn 继承其 env，
  非 client env）。PETER_SIM_CLIENT_LEAN=0 回旧路 A/B。
  轮询 sleep10→2（lean client 约0.3s，平均少等约4s/命中）、
  截图重试 5s x3→2s x6（同约10s 预算更早命中）。旧版备份
  /tmp/peter-vm.bak-leanclient。离线实测 py_compile、env
  单测（lean 只剩 tmpdir、off 保留 guard）、入口 A/B 如上，
  证据 logs/fangzhou-leanclient-ab-20261228-0952.log。
- **≥800MB 窗口判据**（并入既有队列 MuPDF 复跑一并验）：
  smoke 墙钟较同包旧跑降约2s 量级（转换缓存命中另计）、
  同 pass、截图字节同量级、hierarchy 节点同量级、stop 后
  无残留 session；PETER_SIM_CLIENT_LEAN=0 对照一跑墙钟回升
  约2s 即实锤。下一刀：logs 调用与截图并行（daemon 并发
  cmd 未验，窗口先小样本试）、hierarchy+screenshot 合并需
  上游多命令通道（cmd 只收单命令，help 实锤）。
