# 闲鱼自动化 Python 脚本集（xianyuPYjiaobiao）

三个**只针对闲鱼平台**的 Python 自动化脚本。它们不依赖任何第三方库（纯标准库），通过 [iOS-MCP](https://github.com/witchan/ios-mcp) 远程操控越狱 iPhone 上的闲鱼 App（`com.taobao.fleamarket`），自动完成「闲鱼币」相关的每日任务。

| 脚本 | 干什么 | 体量 | 特点 |
|------|--------|------|------|
| [`xianyu_task1_channel.py`](xianyu_task1_channel.py) | 任务「**点击指定频道好物**」独立脚本 | ~1200 行 | 单任务、规则最干净，10 轮制（每轮点 10 个宝贝 → 领 1 次奖励） |
| [`xianyu_tasks_auto.py`](xianyu_tasks_auto.py) | **闲鱼币三任务自动化 v3**：导航 + 识别 + 领取全链路 | ~1650 行 | 决策可追溯 + 结果自验证 + 跨机自学习（知识库） |
| [`xianyu_video_auto.py`](xianyu_video_auto.py) | **每日视频任务**全自动 | ~7000 行 | 零 token 消耗、状态机 R1~R12、非杀恢复链、可选 LLM 兜底 |

三个脚本互不依赖，可以单独运行，也可以被同一个「任务调度器」分别拉起。

> **三者的关系**：`tasks_auto` 是通用引擎（页型识别 / 决策日志 / 知识库都从这里长出来），`task1_channel` 是从中独立出来的**单任务精简版**（规则更干净、无知识库负担），`video_auto` 是**最重**的一个（广告与弹窗花样最多，状态机 R1~R12）。
> 另有两个同源脚本 `xianyu_task2_fuli.py` / `xianyu_task2_phone.py`（福利好物浏览任务）不在本仓库范围内。

**开发史**：三个脚本的完整演进过程、每一版修的坑，见 [`开发过程.md`](开发过程.md)。

---

## 一、运行前提

| 依赖 | 说明 |
|------|------|
| 越狱 iPhone | RootHide / Dopamine 等，App 需能装 `/Applications` 下；iOS-MCP 需注入 SpringBoard（装完要 `sbreload`，重启后 jbroot 路径随机化需重新激活） |
| **iOS-MCP 服务端** | `com.witchan.ios-mcp`，**需 ≥ 1.2.8**（46 个工具）。在手机上监听 **8090** 端口，提供 HTTP JSON-RPC 2.0（`POST /mcp`：`get_ui_elements` / `tap_screen` / `swipe_screen` / `screenshot` / `launch_app` / `run_command` / `frontmost` …） |
| **Python 3.8+** | 脚本用标准库（`urllib`/`json`/`re`/`base64`/`struct`/`argparse`/`logging`/`threading`），手机自带 3.9.9 即可 |
| 网络 | Mac 与手机同一局域网。**手机 IP 会变**（历史用过 192.168.1.141 → .2.120 → .2.19 → .2.74 → .1.242），连不上先确认当前 IP |

**真机上的额外前提**：

- 闲鱼 App **已登录**
- 屏幕**解锁且亮着**，自动锁定建议设「永不」——锁屏时 iOS-MCP 会拒绝 `run_command` / `tap_screen`（报「屏幕不可读」），脚本会先 `wake_and_home` 唤醒再操作
- 分辨率**不写死**：运行时解析屏幕尺寸，仅滑动手势用比例。已验证 iPhone 13 mini（375×812）与 15 Pro（393×852）

---

## 二、快速开始

### 方式 A：命令行直接跑（Mac 上）

```sh
# 任务一：点击指定频道好物
python3 xianyu_task1_channel.py --host 192.168.2.19 --port 8090

# 只看任务列表、不点任何东西（安全巡检）
python3 xianyu_task1_channel.py --host 192.168.2.19 --inspect

# 三任务自动化（带决策日志 + 知识库）
python3 xianyu_tasks_auto.py --host 192.168.2.19 --journal logs/decisions.jsonl

# 视频任务（默认做到没有可做的任务为止）
python3 xianyu_video_auto.py --host 192.168.2.19 --rounds 0
```

### 方式 B：用「PY脚本助手」悬浮球跑（手机上）

本仓库的三个脚本设计时就是给 **PY脚本助手**（XianyuHUD）当任务的：把 `.py` 传到手机 `/var/mobile/xianyu/`，App 会自动列出来，一键「跑 / 暂停 / 继续 / 停止」，日志实时滚动。

- App 源码与 deb：https://github.com/wjhong30/py-jiaobenzhushou （安装包 `XianyuHUD.deb`，Release v2.1.0）
- 脚本用 `python3 <脚本名> --host 127.0.0.1 --port 8090` 启动即可（手机本机回环）；App 侧的启停用的是系统信号 `SIGSTOP`/`SIGCONT`/`SIGKILL`，对这三个脚本同样生效

---

## 三、脚本详解

### 3.1 `xianyu_task1_channel.py` — 点击指定频道好物

**任务机制**（2026-10-21/22 真机实测确认，13 mini 完整跑通到 10/10）：

1. 闲鱼币游戏棋盘页 → 任务行「点击指定频道好物」→ 点「去完成」进工作台
2. 顶部横幅「点击 N 个宝贝，可获得步数 +3」
3. 点一个宝贝 → 进详情页 → 点返回回工作台，横幅 N 减 1
4. **必须换不同的宝贝**（重复点同一个商品数字不减）；有些点击不触发计数，就继续换 / 下滑
5. **任务是 10 轮制**：每轮 N 归 0 发一轮 +3、进度 +1（列表行显示 `+3(N/10)`），中间每轮回列表顶部「领取奖励」，做满 10/10 才算完成

**关键判据**：只用横幅数字 `点击\s*(\d+)\s*个宝贝` 判断进度，绝不「点了就算成功」；卡片去重按「格子（左右半屏 × y/60）+ 标题文本」双锁。

**危险项**：页面里混着「现金夺宝 / 小金豆 / 0 元抢」等广告位，点进去会花闲鱼币 —— 必须识别后立刻退回。

| 参数 | 说明 |
|------|------|
| `--host` / `--port` | iOS-MCP 地址，默认 `192.168.2.19:8090` |
| `--inspect` | 只找任务行，不点（巡检用） |
| `--dry-run` | 空跑：不碰手机 |
| `--max-click` | 单轮最多点多少次宝贝，默认 50 |
| `--shots DIR` | 逐帧截图留档，与决策序号一一对应 |
| `--log` / `--events` | 日志文本 / 决策流 JSONL（桌面控制台实时 tail 用；桌面控制台会固定传 `--log`，缺它会 argparse 报 `unrecognized arguments`） |

### 3.2 `xianyu_tasks_auto.py` — 三任务自动化 v3

v2 的病根（用户原话：「决策有很多时候弄不好」）：

1. 页型判定靠「某个字出现就算」→ 假阳性（棋盘页含「赚闲鱼币」被判成「我的」页，状态机原地空转）
2. 行动靠「做了就算成功」→ 不看是否走到了期望的页
3. 失败后只有一条兜底链，没有「为什么失败」的记录 → 每次换机换版本都要重新试错

**v3 三条硬规则**：

- **R1 每一步都留决策凭证**：`Journal.consider()` 记录 `[页型 + 证据 token + 候选动作及理由/预期页型 + 被选中的动作 + 执行后实际页型 + 判定(ok/nochange/wrong_page/trap) + 耗时]`，控制台人类可读版 + `logs/decisions_*.jsonl` 机器版，跑完自动生成复盘 md
- **R2 动作必须被验证（execute → observe → judge）**：任何 tap/back/scroll 都返回 `Observed(after_page, changed, latency)`；预期页型 = 实际页型 → ok；页面没动 → nochange；走到别的页 → wrong_page（记入知识库当反例）
- **R3 知识库自学习（换机器直接受益）**：`kb.edges[(from_page, action)] -> {to_page: 成功次数}`，下一轮同页型同动作按历史成功率排序候选；`kb.anchors[(w,h)]` 记录「图标类按钮」探测成功的比例坐标

脚本内固化了 **D40~D58** 共 19 条实测规则（例如 D40 棋盘页也含「赚闲鱼币」→ 判「我的页」必须用「鱼力值/我的收藏/我发布的」这类强特征；D50 列表里 5~7 个同名「去完成」，必须用 `scan_rows()` 配出来的行坐标点，否则会误点到闪购行跳淘宝；D58 交互必须走 AX 元素而不是坐标，换机型不用改代码）。

| 参数 | 说明 |
|------|------|
| `--host` / `--port` | iOS-MCP 地址 |
| `--journal` | 决策日志 jsonl 路径 |
| `--kb` | 知识库文件路径（默认 `xianyu_kb.json`，跨机复用就在这里） |
| `--inspect` | 只枚举任务列表 |
| `--dry-nav` | 只做导航不执行任务 |
| `--no-learn` | 不读写知识库（临时排障时用，避免污染统计） |
| `--shots DIR` | 每步截图留档，文件名 = 决策序号 |
| `--max-nav` | 导航最大步数，默认 16 |
| `--selfcheck` | **离线自检**：用 `fixtures/` 里的真机 OCR 快照验证识别/配对/解析，完全不碰设备 |

### 3.3 `xianyu_video_auto.py` — 每日视频任务

导航到任务列表 → 识别视频任务行 → 点「去完成」→ 状态机（R1~R12）处理广告/浏览/弹窗/跨 App 跳转 → 回列表领奖 → 循环直到没有可做的视频任务。

- **默认全程 0 次 LLM 调用、0 网络外依赖**，纯 Python3 标准库
- **点击只有三种来源**（去坐标化硬性要求）：① `tap_element` 文字/控件匹配（AX 树）② OCR 运行时 tap 坐标 ③ AX 控件运行时中心点。**不含任何硬编码或按比例换算的点击坐标**；swipe 滑动手势按截图尺寸比例计算（手势不是点击，允许比例）
- **非杀恢复策略（用户指示，最高优先级）**：常规任何场景都不允许 `kill_app com.taobao.fleamarket`。降级链：
  1. 前台是外部 App → 等 10 秒 → 杀外部 App → `launch_app` 闲鱼（对后台存活进程只是切回，不杀）
  2. 前台是闲鱼但卡住 → OCR 顶部 X/返回点位 → AX 返回/关闭控件中心点 → `swipe_down_close` 下滑关弹层，每步后复核页面变化
  3. UI 恢复全部无效 → `wake_and_home` 回桌面 → `launch_app` 闲鱼 → 复核屏幕可读且页面确已变化（**与恢复前相同判假成功**）
  4. 全程 `log_decision(RECOVER-*)`；完整链连续 2 次无变化 → 返回 False，上层记 `round_timeout`/`nav_failed`，不无限循环
  - 唯一例外：闲鱼/淘宝反复拉扉、恢复循环达 5 次仍脱不了困，才破例杀闲鱼进程冷启动脱困
- **人工接管通道**：`--cmd-path`（桌面控制台写入、脚本读到即执行并删除）、`--events`（决策事件流实时 tail）、`--state-path`（每拍覆写的状态快照）

| 参数 | 说明 |
|------|------|
| `--host` / `--port` | iOS-MCP 地址，默认 `192.168.2.107:8090` |
| `--rounds` | 视频任务轮数，`0` = 做到没有为止（默认 0） |
| `--dry-run` | 只识别不点击 |
| `--log` / `--events` | 日志文本 / 决策事件流 JSONL（空串关闭） |
| `--cmd-path` / `--state-path` | 人工接管指令 / 状态快照文件 |
| `--llm-fallback` | 开启云端多模态 LLM 兜底决策层（默认关） |

**LLM 兜底**：默认关闭。开启后也仅在规则连续无命中、页型无法识别时才调用用户自备的 OpenAI 兼容多模态接口，受「同一页面最多问一次」节流约束，**LLM 异常一律安全降级不中断主流程**。配置读环境变量 `XIANYU_LLM_CONFIG`，或脚本同目录 `llm_config.json`：

```json
{ "api_base": "https://<你的中转>/v1", "api_key": "sk-...", "model": "<多模态模型>" }
```

> `llm_config.json` 含真实密钥，已在 `.gitignore` 中排除；仓库里只有 `llm_config.example.json` 模板。

**这个脚本的版本里程碑**（每一次都是一次真机实战，详见 [`开发过程.md`](开发过程.md)）：

| 版本 | 里程碑 |
|------|--------|
| v1~v7 | 状态机 + 导航链成型；修掉陷阱页干滑 2.5 分钟、OCR 合并字形、AX 子串误命中等一系列问题 |
| v9 | 游戏页内嵌闭环打通（闲鱼币 6764 → 7524） |
| v10~v11 | R12「抓住奖励机会 → 我要更快拿奖」两段式弹窗处理 |
| v12 | 残留奖励页的导航修复 |
| v13 | 淘宝-88VIP 页面的 X 关闭标记识别 |
| v14 | LLM 兜底提前触发（规则链连续 1 拍无命中即介入） |
| v15 | `RECOVER-KILL-XY` 阈值定为 5（恢复循环 5 次仍脱困才允许破例杀闲鱼冷启动） |
| v16 | 完整链路验证通过，退出码 0 |

---

## 四、三条通用工程铁律

写在最前面，因为这是三个脚本能跨机型稳定跑的根本原因：

1. **交互必须走「元素」，不写死坐标**
   AX（`get_ui_elements`）给出可点元素的语义标签 + 当前 tap 点，换机型 / 换分辨率都不用改代码；OCR 只用来补图标文字和进度横幅；老设备 AX 返回空时自动退化成纯 OCR，逻辑不变。滑动手势是例外，允许按截图尺寸比例计算。
2. **每一步都要 execute → observe → judge**
   点了不等于成功。必须复核「实际页型 == 预期页型」，页面没动 = nochange，走到别的页 = wrong_page（当反例记进知识库）。
3. **绝不做「做了就算成功」的假设**
   典型反例：点一下宝贝就认为计数 +1 —— 实际有些点击不触发；完成一个浏览任务可能顺手完成列表里其它同质任务（必须 `claim_all()` 扫一遍所有可领）。

另外两条来自用户现场纠正：

4. **不杀闲鱼后台**：除极端死循环（恢复链 5 次仍脱困）外一律用非杀恢复链。
5. **决策必须留痕**：每一步写 `log_decision`（人类可读控制台 + JSONL 事件流），出错时能倒查是哪一步、为什么错。

还有两个**已知的能力边界**：

- **AX 树对 WebView 可能失效**：落地页 / H5 广告页里 AX 常常读不到元素，只能靠 OCR + 比例探测（所以这些页面是规则链里最脆的一段）
- **倒计时不能当进度**：逛逛商城顶部「限时下单得 5000 10:36:21」是活动倒计时，误当进度会永远等不到 —— 进度只能取服务端给的**递减型**指示器（横幅「点击 N 个宝贝」、「滑动浏览 Ns」）
- **「任务完成」≠「奖励到账」**：脚本曾因此整轮白跑（漏领奖），现在回列表必须无条件扫一遍可领的行

---

## 五、离线自检

不碰设备就能验证识别逻辑是否还正常（改了识别规则后必跑）：

```sh
python3 xianyu_tasks_auto.py --selfcheck
```

它用 `fixtures/` 里 11 份真机 OCR 快照（首页 / 我的页 / 棋盘页 / 任务弹层 / 领取弹层 / 兑换商城 / 浏览 feed / 点击 feed …）跑页型识别、任务行配对、余额与进度解析，输出逐项 CHECK 结果。

新增快照的方式：在真机上跑 `--inspect` 采集，然后把对应 JSON 存进 `fixtures/`。

---

## 六、目录结构

```
xianyuPYjiaobiao/
├── xianyu_task1_channel.py     # 任务一：点击指定频道好物
├── xianyu_tasks_auto.py        # 三任务自动化 v3（决策日志 + 知识库）
├── xianyu_video_auto.py        # 每日视频任务（零 token 状态机 R1~R12）
├── fixtures/                   # 真机 OCR 快照（--selfcheck 用，11 份）
├── llm_config.example.json     # LLM 兜底配置模板（真实密钥不进仓库）
├── docs/
│   ├── 闲鱼币每日任务规则.md       # 任务规则与判定标准
│   ├── iOS_MCP_闲鱼币自动化_交接文档.md   # 导航路径 + 早期时间线
│   └── 闲鱼币自动化_工作交接与技术文档.md # 状态机 / 陷阱表 / 版本里程碑
├── 开发过程.md                   # 这三个脚本是怎么一步步写出来的（踩坑史）
└── README.md
```

---

## 七、版本与发布约定

本仓库从 **v0.1.0** 起按语义化版本管理，每个版本都有对应的 git tag 和 GitHub Release（Release 附上该版本的三个脚本快照）。

| 版本 | 内容 |
|------|------|
| **v0.1.0** | 首次发布：`xianyu_task1_channel.py` / `xianyu_tasks_auto.py` / `xianyu_video_auto.py` 三个脚本 + `fixtures/` 离线自检快照 + README + 开发过程记录 |

**后续改动请照这个流程走**（仓库里已备好一键脚本）：

```sh
bash release.sh v0.1.1 "修了什么 / 为什么 / 验证结果"
```

脚本会自动做：语法检查 → 离线自检（`--selfcheck`）→ 密钥扫描 → 提交 → 打 tag → 推送 → 建 Release 并附上三个脚本。
也可以手工走：

1. 改动代码 → 在真机或 `--selfcheck` 上验证
2. 提交：`git commit`，提交信息写清「修了什么 / 为什么」
3. 升版本、改 `VERSION` 说明（README 的版本表）
4. 打 tag：`git tag vX.Y.Z && git push origin main --tags`
5. 发 Release：`gh release create vX.Y.Z --title "闲鱼脚本 vX.Y.Z" --notes "<更新说明>" xianyu_task1_channel.py xianyu_tasks_auto.py xianyu_video_auto.py`
6. Release notes 里写**这次改了什么、为什么改、验证结果**

改动性质与版本号对应：修 bug → patch（v0.1.1）；加规则 / 加参数 → minor（v0.2.0）；动状态机主结构 → major（v1.0.0）。

---

## 八、相关项目

- **PY脚本助手**（iOS 悬浮球 + 脚本控制台，就是本仓库脚本的启动器）：https://github.com/wjhong30/py-jiaobenzhushou
- **iOS-MCP**（手机上跑的 HTTP JSON-RPC 服务端，本仓库所有脚本的唯一外部依赖）：https://github.com/witchan/ios-mcp

## License

个人项目，仅供学习研究。脚本会操作闲鱼 App 的账号数据，请自行承担账号风险。
