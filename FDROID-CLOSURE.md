# F-Droid 安装闭环备战（方舟线二）

更新：2026-12-28 09:35 (Asia/Shanghai)，离线备好待窗口。

## 已实锤（flow3，2026-12-28 09:27–09:32）

- `APKSIM_EXTRA_ARGS='--cellular on'`，avail 838→743MB，总 80.4s。
- tap-text 路线全通前段：wait-text "4 My Travels" → 进详情 →
  Anti-Features 弹窗 "Got it" → Install → "Continue with mobile
  data?"（59.74MB）→ Download → 45s 后 nodes 出现
  `Preparing installation…`。坐标 tap 已淘汰（flow2 未导航）。
- 证据：logs/apksim-interact-fdroid-install-flow3-20261228-0130.json、
  artifacts/apksim-fdroid-{detail,install}3-20261228.png。
- 未测到：安装完成 / Open / Uninstall，即 PackageInstaller 边界。

## 一键续跑（≥800MB 窗口）

```bash
bin/fdroid-closure-probe.sh          # 真跑；avail<800 或有重型进程 rc3 拦截
bin/fdroid-closure-probe.sh --dry-run # 只打印 20 步计划
```

- 复刻 flow3 前段 + 长等分段：Preparing 120s → 静置 45s →
  wait-text Open 120s → wait-text Uninstall 30s，nodes+截图三段留痕
  （detail / preparing / closure，带时间戳不覆盖旧图）。
- APKSIM_TIMEOUT=900（flow3 前段 80s + 下载/安装长等约 315s + 余量）。
- 跑后自动读本轮 json 出 verdict 一行，不用人工翻 steps。

## 判据表

| verdict | 判据 | 结论/下一步 |
|---|---|---|
| PASS-closure | nodes 含 `text="Open"` 且 `text="Uninstall"` | 方舟安装闭环成立；下一步可 tap Open 验被装 app 首帧 |
| installer-boundary | nodes/log 含 Installation failed / INSTALL_FAILED / PackageInstaller 原文 | 定性 apksim 安装边界，原文记 STATUS；安装类需求归线一虚拟机，不原样重跑 |
| preparing-stuck | 只到 Preparing installation，长等后无 Open 无报错 | 疑 PackageInstaller session 无人应答/替身缺失；查 log 原文定性后分流，不原样重跑 |
| inconclusive | 以上皆无 | 看 json steps 死点（多半前段回归），修前段再跑 |

注意：Open 判据用带引号的 `text="Open"` 精确匹配，避免 app 描述
长文本里 "Open source" 之类误报（flow3 离线核查：open=False、
uninstall=False、preparing=True，判据无误报）。

## 离线验证（2026-12-28 09:35，avail 约 373–420MB）

- bash -n 过；--dry-run rc0 打出 20 步；非法参数 rc2。
- 真跑门禁实测：avail 420MB 时 rc3 正确拦截，未启动 apksim。
