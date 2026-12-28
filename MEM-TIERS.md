# 内存分档备战：4096 甜点 / 6G 基线 / 8G 分档（线一）

更新：2026-12-28 09:35 (Asia/Shanghai)，离线审计+探针扩展待窗口。

## 基线（已实锤，STATUS 2026-12-28 07:24–08:01）

6G（6144）+ mem-path 真跑：boot_completed 约 **1660s**；guest
MemTotal 6082252kB、MemAvailable 约 5.5GB；qemu RSS 采样峰
1312MB、关机前 1408MB；宿主 avail 最低 986MB、swap 峰约 432MB。
内存判据全过但 PeterHello install 280s / launch 220s 均超时
（瓶颈 TCG CPU 非内存），6G 不设默认、做大内存专项。

## 审计发现与修复（本轮）

`bin/mem4096-ab-probe.sh` 原固定 `--timeout 1500` + 外层 1600s，
**6G/8G 档 boot 约 1660s 起步会被超时假杀**。已最小扩展：

- MEM_MB 白名单 2048/4096/6144/8192（非法 rc2），8192 即 8G 分档。
- ≥6144 档 up 超时放宽 2100s（外层 2200s）；≤4096 保持 1500s。
- 8192 档门禁抬到 avail≥2000MB（guest 超宿主总量 7997MB，靠
  mem-path 落盘+分层等效，留 Balloon 波动余量）；其余档 1500MB。
  注：peter-vm up 内部门槛仍 1500MB，探针外层门禁更严，以探针为准。

## 判据表（同 harness，探针自动汇总）

| 指标 | 4096 甜点判据 | 6144 基线（已测） | 8192 8G 判据 |
|---|---|---|---|
| boot_wall | 显著 <1660s | 约1660s | boot_completed=1（≤2100s） |
| guest MemTotal | ≈4096MB | 6082252kB | ≈8192MB |
| install/launch | 300s/240s 内完成 | 均超时 | 不要求快，记录墙钟 |
| qemu RSS 峰 | <1800MB | 1312MB | <1800MB（真占不随 guest 线性涨） |
| avail 低点 | >600MB | 986MB | >600MB，宿主不塌 |
| 截图 | 非空非黑 | 非黑（Launcher ANR） | 非空 |

4096 若 boot 明显快于 6G 且 install/launch 不超时 → 升日常大档；
8192 只验「guest 见 8G、宿主真占仍约 1.3–1.8G」等效成立，
不追求可用性（CPU 瓶颈预期更慢）。

## 窗口顺序（错峰，不与方舟重型轮抢内存）

1. avail≥1500MB 第一优先：`bin/mem4096-ab-probe.sh`（默认 4096
   mem-path）找甜点，一轮约 boot+install+launch+down。
2. 4096 结论出来后、avail≥2000MB 的大窗口：
   `bin/mem4096-ab-probe.sh 8192` 打 8G 分档。
3. 6144 不重跑（基线已有）；仅当要 mem-path 消融时
   `bin/mem4096-ab-probe.sh 6144 --no-mem-path`，优先级最低。

## 离线验证（2026-12-28 09:35，avail 约 402–419MB）

- bash -n 过；dry-run 4096/6144/8192 三档命令生成正确
  （-memory 对应值、mem-path+shared、超时 1500/2100/2100、
  门禁 1500/1500/2000），dry_rc=0，未启动 emulator、未改 AVD。
- 非法 MEM 3072 rc2；--no-mem-path 模式命令正确。
