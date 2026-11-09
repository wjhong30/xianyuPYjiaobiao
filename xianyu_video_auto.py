#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
xianyu_video_auto.py —— 闲鱼每日视频任务「零 token 消耗」全自动脚本
====================================================================

用途
----
通过 iOS MCP（越狱 iPhone 上的 HTTP JSON-RPC 服务）远程操控闲鱼 App，
自动完成每日「看视频领奖励」类闲鱼币任务：导航到任务列表 -> 识别视频任务行
-> 点「去完成」-> 用状态机(R1~R10)处理广告/浏览/弹窗/跨 App 跳转 -> 回列表领奖
-> 循环直到没有可做的视频任务为止。

默认全程 0 次 LLM 调用、0 网络外依赖，仅用 Python3 标准库
(urllib / json / os / struct / time / base64 / argparse / logging)。
可选开启云端多模态 LLM 兜底决策层(--llm-fallback，见下文专章)：开启后
也仅在规则连续无命中/页型无法识别时才调用用户自备的 OpenAI 兼容多模态
接口，并受"同一页面最多问一次"节流约束，LLM 异常一律安全降级不中断主流程。

去坐标化硬性要求：点击只允许三种来源——
  (a) tap_element 文字/控件匹配（AX 树，含图标按钮的控件名如「返回」「关闭」「Close」）；
  (b) OCR 返回的运行时 tap 坐标（设备实时回报，非硬编码）；
  (c) AX 控件运行时中心点（get_ui_elements 回报的 tap/rect 中心，经 tap_screen 执行）。
不含任何硬编码或按比例换算的点击坐标；swipe 滑动手势按截图尺寸比例计算
（手势不是点击，允许比例）。广告页无退出控件时以非杀恢复
(recover_to_xianyu)脱困：绝不 kill_app 闲鱼进程，见下文专章。

非杀恢复策略（用户指示，最高优先级）
----------------------------------------
  禁止杀闲鱼后台：常规任何场景都不允许 kill_app com.taobao.fleamarket。
  唯一例外(用户规则 v15)：闲鱼/淘宝反复拉扉、恢复循环达 XY_KILL_AFTER_LOOP(5)
  次仍脱不了困(卡广告 webview 找不到关闭 X / 漂到桌面拉不回闲鱼)时，破例
  kill 闲鱼进程后重新 launch 冷启动脱困，绝不无限循环。
  kill_app 仅可用于外部 App(App Store/淘宝/京东/拼多多等)，且保持
  「先等 10 秒再杀」现有逻辑(R6/recover_to_xianyu a 分支)。
  原所有 kill+relaunch 恢复路径(force_restart、exit_ad_page 第三级兜底、
  NAV-RECOVER、FORCE-EXIT 单轮超时、R10 升级、LLM-ACT-NOEFFECT、
  R-TRAP 兜底、goto_task_list 重试)全部改走 recover_to_xianyu(reason)
  非杀恢复原语，降级链：
    a. 前台是外部 App -> 等 10 秒 -> kill 外部 App -> launch_app 闲鱼
       切回前台(对后台存活进程只是切回，不杀进程)；
    b. 前台是闲鱼但卡住 -> OCR 顶部 X/返回点位 -> AX 返回/关闭控件
       中心点 -> swipe_down_close 下滑关弹层，每步后复核页面变化；
    c. UI 恢复全部无效 -> wake_and_home(sequence=auto) 回桌面 ->
       launch_app 闲鱼(前台唤起，不杀进程) -> 复核屏幕可读且页面确已
       变化(Task#21 B2：与恢复前相同判假成功，该级失败)；
    d. 全程 log_decision(RECOVER-*)；完整降级链连续
       RECOVER_NOCHANGE_LIMIT(2) 次无变化 -> 返回 False，上层记
       round_timeout/nav_failed，不再无限循环。
  历史章节(第四~七次实测)中提及的 kill+relaunch 均为当时行为记录，
  现已全部被上述非杀恢复取代。

Task#20/#21(v4/v5 实测 @192.168.1.242)合并修复
----------------------------------------
  A1  导航入口外部 App 拦截：_goto_task_list_once 开头先查 frontmost，
      前台为外部 App(非闲鱼非 springboard，如启动时残留的 App Store)
      -> 先 recover_to_xianyu('nav_entry_external_app')(a 分支：等10秒
      →杀外部App→launch 闲鱼)再继续导航(决策 NAV-ENTRY)。
  A2  launch 复核放宽：ensure_xianyu 前台非闲鱼时最多
      LAUNCH_VERIFY_MAX(3) 次 launch+每次等 SLEEP_LAUNCH_VERIFY(6) 秒
      (原 3 秒×2 次，v4 实测闲鱼冷启动约 8 秒被误判)；耗尽返回
      not_foreground 后 goto_task_list 不再单次 nav_failed exit 2，
      进入 NAV_RETRY_ROUNDS 重试循环(每轮入口 A1 自动恢复前台)。
  A3  复核每轮记决策日志 NAV-LAUNCH-RETRY(含第几次/上限)。
  B1  OCR 关闭标记 X 识别：新增 _find_ad_close——先走 _find_trap_close
      (陷阱页左上角严格窗口)，未命中且整屏含广告/弹层特征
      (_ad_page_context，含『奖励将于/更快拿奖』补充词)时放宽为全屏
      匹配：文字 strip 后(小写)精确∈ AD_CLOSE_MARK_TEXTS
      (x/×/✕/<x/〈x/╳/关闭/close) 且长度<=CLOSE_MARK_MAX_LEN(2)，
      多候选取 y 最小；接入 exit_ad_page 第一级(优先于 AX/跳过)与
      recover_to_xianyu b1 分支。点其 OCR 运行时 tap 点(合规)。
      2026-10 增强：文字判定收口公共 _is_ad_close_mark(补 X 形状变体
      ＜x/＞x/>x/ⓧ/⊗/❌/✗/✘，含汉字 token 一律判噪声如『以x』)；全屏
      min-y 前先右上角优先窗口(x>0.85W,y<0.15H)；整屏未命中且广告特征
      为真时 _rescan_topright_close 右上角 region 低置信度局部复扫；
      R10 has_close 统一到同一判定；exit_ad_page 在 AX 后新增右上角
      定点兜底(A-右上：_probe_topright_close 两次 0.90/0.085→0.915/0.095，
      受控例外)再走恢复。
  B2  非杀恢复假成功拦截：recover_to_xianyu 重构为 wrapper+
      _recover_chain_once：每级动作后 _texts_similar(0.7) 复核；
      RECOVER-HOME 后页面与恢复前相同 -> 判该级失败，立即重试一遍
      降级链(此时 B1 的 OCR-X 应命中)；完整链连续 2 次仍无变化 ->
      返回 False：exit_ad_page 返回 'recover:failed'，run_ad_round
      据此记 round_timeout，goto_task_list 据此 nav_failed，不再
      原地循环(修 v5 23:06-23:11 同一支付宝广告页 3 轮导航重试
      假成功后 exit 2)。

2026-10 真机日志修复(二)：左上角箭头退出/R-RESUME/复核噪声/连点上限
----------------------------------------
  背景(日志 /private/tmp/xianyu_qa_verify.log 佐证的五个根因)：拼多多广告
  落地页/陷阱页退出失败全链剖析——
  RC1  整屏 OCR 把左上角『＜』+『✕』合并成『<X』(rect≈{12,56,50,22})，其
       运行时 tap 是几何中心 (37,67)，落在两图形之间的空隙，R-CLOSE-X 连点
       30 次全部无效；复扫拆出独立『×』@(53,67) 一击即中。
  RC2  单独箭头『＜ ＞ < > ‹ ›』不在任何识别集合；『＜返回』『<返回』因
       含汉字被 _is_ad_close_mark 判噪声拒绝。
  RC3  落地页滚动横幅(『XX获得YY』中奖跑马灯)每 2-3 秒变化，_texts_similar
       复核误判『页面已变化』，对无效关闭标记反复重试拖满 150s。
  RC4  ax_find 子串匹配使 EXIT_AX_CLOSE_KEYS 单字母 "X" 命中商品标题
       『iPhone17 ProMax…』被反复误点，还触发过跳转 App Store 的副作用。
  RC6  视频打断弹窗『继续播放视频内容/继续逛15秒/继续去逛/继续体验』零
       规则，R10 盲滑/误点商品标题/恢复链全灭，奖励丢失。
  修复六件套：
  A 左上箭头退出  新增 _is_topleft_arrow_mark(单独箭头+组合体白名单≤3字符)/
       _find_topleft_arrow_close(左上窗口 x<0.18W 且 y<0.12H，合并体优先)/
       _rescan_topleft_close(左上 region 0.22Wx0.12H 低置信度复扫，可拆分
       合并体)/_tap_merged_arrow_split(合并体拆分点击：先复扫拆独立 ×/X，
       拆不开点框右端 X 侧 rect.x+0.85w、复核无变化再点左端箭头侧 0.15w，
       坐标由 OCR 运行时 rect 推算)；_ad_page_context 补落地页特征
       (立即下载/百亿补贴/应用权限/开发者：+有限公司)；exit_ad_page 识别
       顺序改为 _find_ad_close→左上箭头→右上复扫→跳过→AX→右上比例兜底；
       R-TRAP 内独立 X 优先、合并体走拆分、纯箭头次之。
  B R-RESUME  『继续播放/继续观看/继续逛/继续去逛/继续体验/继续任务』类
       打断弹窗恢复按钮直接点(子串匹配)；防护仅两条：token 文本含
       下载/支付/转账/红包排除、整屏有 TRAP 特征词绝不点；位置(y)只记
       日志不作硬门槛(用户指示：匹配只按文字，坐标用 token 自带运行时
       tap 点)；同一 token 最多点 2 次，第 3 次判无效升级退出链。规则链
       优先级：R-TRAP > … > R11 > R-RESUME > R-CLOSE-X > R10。
  C 配套  ax_find 单字符关键词只精确匹配禁止子串(RC4)；_texts_similar
       比对前剔除动态噪声 token(跑马灯『XX获得YY』/纯倒计时 Ns/时间戳，
       RC3)；同坐标连点上限(±10pt 容差同一坐标至多 2 次，超限降级，RC1)；
       陷阱页对 <X/拆分点击无效 2 次后跳过 UI 级恢复中间步骤直接
       swipe_ios_back→仍失败直接恢复链 c 级(wake_and_home+launch)，不再
       耗满 150s；R3 红按钮点击后落入陷阱/落地页计数，同轮第 2 次起不再点。

第七次实测(192.168.1.242, v7)陷阱页处理效率修复
----------------------------------------
  BugT1 陷阱页干滑空转(严重)：『商家转账-来自拼多多』类陷阱页 OCR/AX 均
        无退出控件，LLM 兜底一轮后同页被节流，R10 连续干滑 24 次约 2.5
        分钟才脱困(150s FORCE-EXIT)。修复三件套：
  R-TRAP  陷阱页特征(商家转账-来自拼多多/转账商家/恭喜获得红包+限时
          领取)在全部规则之前判定(优先级最高)：先点左上角 OCR 关闭
          标记(X/✕，运行时点位，文字语义定位合规)并复核消失；未消
          失直接 kill+relaunch；无关闭标记则立即 exit_ad_page。注意
          这是「识别陷阱并逃离」，绝不点击陷阱按钮——与下载/支付
          黑名单语义严格区分。
  LLM-ACT-NOEFFECT  llm_fallback_decide_and_act 执行完动作(close/
          skip/tap_text/back)后 sleep 3 -> 重新 OCR 用 _texts_similar
          复核：页面未变化 -> 记 LLM-ACT-NOEFFECT 决策并直接走
          exit_ad_page；升级退出仍无控件 -> force_restart 结束本轮
          (返回 stuck_restart)，绝不让脚本带着「已知无效」状态回规
          则循环干滑。
  节流修正  同一页面 LLM 已回答过且动作被复核判定无效 -> 该页面后续
          直接走升级退出路径，不再滑等。
  BugT2  vision OCR 单次卡 60s+：ocr_screen vision 带参调用单独
        OCR_VISION_TIMEOUT(20s) 超时、无参降级调用 OCR_PLAIN_TIMEOUT
        (30s)，超时快速降级，不让单次 OCR 卡死整轮。

第六次实测(192.168.2.115, v6)导航缺陷修复
----------------------------------------
  BugN1 游戏页绕远路：起点落在闲鱼币游戏页(棋盘/圈数挑战，无底部标签栏)
        时点不到『我的』，NAV-RECOVER kill+relaunch 绕远路。修复：每次导
        航尝试开始先 OCR 判游戏页特征(『圈数挑战』子串或『第N圈』模式)
        -> 跳过『我的』直连活动弹窗『做任务领奖励』或『赚更多』进列表；
        已在任务列表则直接 confirmed(决策 NAV-DIRECT)。
  BugN2 详情页单次失败即放弃：点弹窗后落在任务详情页(『浏览20秒获得100
        闲鱼币奖励』+商品流)，NAV-VERIFY 单次失败即 nav_failed exit 2
        (全程仅40秒)。修复：goto_task_list 整体重试最多 NAV_RETRY_ROUNDS
        (3) 次，每次失败判当前页型——任务详情/广告页(闲鱼币奖励/浏览X秒/
        搜索+闲鱼币) -> _recover_from_subpage(AX 返回/关闭控件，无则
        exit_ad_page 含 kill+relaunch)退出；其他闲鱼页 -> 下轮重走导航链
        (若落在游戏页则自动走直连)；复核已在列表则直接 confirmed；
        3 次耗尽才 nav_failed(决策 NAV-RETRY)。
  BugN3 弹窗落点不校验：点『做任务领奖励』后不校验落点，详情页被当终点。
        修复：弹窗/『赚更多』点击后统一经 _verify_task_list 校验，非列表
        页不作终点，交由重试循环恢复后再重点『赚更多』。

第五次实测遗留缺陷修复
----------------------------------------
  BugA  漏领奖(严重)：pick_video_task 只认『去完成』类按钮，回列表后按钮
        为『领取奖励』的行整条链路无人认领(no_task 提前退出，币 +0)。
        修复：行级判定新增 exact『领取奖励』按钮识别(CLAIM_BUTTON_TEXT)
        -> 命中直接 claim_rewards() 领奖并继续主循环(CLAIM-ON-LIST)；
        主循环每次回列表确认后先无条件 claim_rewards() 兜底；无可领奖
        行且无可做视频行才判 no_task。
  BugB  R7 必超时(中)：浏览页(含『浏览』+『秒』，如红果短剧『直投点击并
        浏览广告详情15秒』)只重复上滑，服务端 15 秒后已发放奖励但页面
        文字静止 -> 耗尽 ROUND_TIMEOUT 被记为超时轮。修复：R7 增加同页
        面停留跟踪(_texts_similar 重合度判定)，持续 >=R7_DWELL_EXIT(15
        秒)主动 exit_ad_page 退出回列表领奖(R7-DWELL-EXIT)。
  BugC  summarize 剩余统计与 pick 同根误判 0(低)。修复：抽共享行级判定
        _classify_row(含领奖行 claim)，pick 与 summarize 复用。

第四次实测(@192.168.2.115)遗留缺陷修复
----------------------------------------
  Bug1  round_timeout 与 invalid 同等对待：不计完成数、不领奖、重新识别，
        摘要分开统计 timeout_rounds（杜绝「完成轮数」虚报）；
  Bug2  R-HOME：前台=闲鱼但屏幕既非任务列表也无广告标记且命中首页特征
        -> 立即结束本轮并 goto_task_list 重导航（修 R10 首页空转 150s）；
  Bug3  R10 升级点击后截图/OCR 复核页面变化，连续 2 次无效 -> force_restart
        结束本轮（修同一控件被点 11 次的死循环）；
  Bug4  R10 升级退出改用同一份 AX/OCR 快照决策，不再经 exit_ad_page 二次
        查询导致预检/执行结论摇摆；
  R11   系统弹层『无法连接 iTunes Store』-> 下滑手势关闭并复核（优先级在
        R10 升级之前；下滑为手势，按比例合规）。

云端多模态 LLM 兜底决策层（--llm-fallback，可选）
----------------------------------------
  规则脚本变量太多（闲鱼每个视频/弹窗几乎都不一样），当规则(R1~R10/导航链)
  全部未命中时，由云端多模态模型看截图兜底决策。默认关闭；不开启时行为
  与纯规则版本完全一致，0 次 LLM 调用。

  配置  读取顺序：环境变量 XIANYU_LLM_CONFIG 指定的 JSON 路径
        -> 脚本同目录 llm_config.json。字段 api_base/api_key/model
        缺一不可；api_key 仍为模板占位符视为未配置 -> LLM 兜底自动
        禁用并 WARNING 一次(仅启动时校验一次)。

  触发点(三处；均受节流防刷钱)：
    a) run_ad_round：规则链连续 LLM_VISION_MISS_STREAK(2) 拍无任何规则命中
       -> v2 提前触发(2026-10)：模型看图决策，协议见下"v2 视觉兜底"；
    b) goto_task_list 重试循环：一次尝试失败且页型无法识别(非任务列表/
       游戏页/任务详情页)时，走 v2 视觉兜底 llm_vision_decide_and_act
       (2026-10 缺口2 起；频控经 goto_task_list 入口重置，与广告轮共用)；
    c) 恢复链卡死场景：同旧协议通道(force 节流绕过)。

  调用  当前 screenshot 原始图 -> base64 -> POST {api_base}/chat/completions
        (OpenAI 兼容，model 取配置，temperature=0，timeout=30s)。
        system prompt 限定只输出严格 JSON {"action","text","reason"}，
        action 仅限 tap_text/close/skip/back/swipe_browse/wait/abort，
        硬性禁止建议点击下载/安装/支付/转账/领取红包/开抢类按钮。

  双闸  tap_text 执行前必须过两道校验：
        闸1 存在性——text 必须能在当前 OCR items 中找到(先 exact 后包含)，
            找不到 -> 记日志放弃并非杀恢复(recover_to_xianyu)；
        闸2 黑名单——text 或整屏上下文命中黑名单词(下载/安装/支付/转账/
            领取红包/立即领取红包/开抢) -> 拒绝执行，走 exit_ad_page。

  执行  tap_text 点该 OCR 项的运行时 tap 点(坐标来源=ocr，非硬编码)；
        close/skip 走现有关闭/跳过原语(exit_ad_page/find_skip)；
        back 走 AX 返回控件或非杀恢复；swipe_browse 上滑；
        wait 等 5 秒；abort 结束本轮(不计完成数)。

  降级  网络/解析失败、非法 action、校验拒绝一律记 [LLM] 日志并安全
        降级(recover_to_xianyu 或 exit_ad_page)，绝不让 LLM 异常中断主流程。

  v2 视觉兜底(2026-10，用户要求)：run_ad_round 规则链连续 2 拍无任何规则
        命中即提前触发 LLM 看图决策(llm_vision_decide_and_act，R10 盲滑
        第二拍前介入，新套路第一次出现即处理而非拖到超时)。协议改为
        {tap_text(target)/swipe_up/swipe_down/back_gesture/wait(seconds<=5)/
        give_up}；tap_text 按 精确->前缀->包含 匹配 OCR token 原文，点其
        自带运行时 tap 坐标(模型不许直接输出坐标)；执行前按钮级黑名单
        (下载/安装/支付/转账/确认付款/红包/同意 并/开通 -> LLM-BLOCK)；
        频控：每轮最多 LLM_DECISIONS_PER_ROUND(8) 次、同 target 最多点
        2 次(复用连点守卫 _tap_coord_allowed)、连续 2 次决策后页面无变化
        (噪声过滤后 _texts_similar)则本轮禁用；请求/解析失败静默降级回
        规则链。旧协议通道(llm_fallback_decide_and_act，abort/restart
        语义)保留给恢复链(RECOVER 层)“最后手段”触发；导航链 2026-10
        缺口2 起也切 v2(NAV 入口 _llm_vision_round_reset 重置频控)。

用法示例
--------
    python3 xianyu_video_auto.py --host 192.168.2.107
    python3 xianyu_video_auto.py --host 192.168.2.107 --port 8090 --rounds 4
    python3 xianyu_video_auto.py --dry-run              # 只识别、打印决策，不点击
    python3 xianyu_video_auto.py --log /tmp/xianyu_auto.log
    python3 xianyu_video_auto.py --llm-fallback         # 开启云端多模态 LLM 兜底

参数
----
    --host     MCP 主机地址，默认 192.168.2.107
    --port     MCP 端口，默认 8090
    --rounds   要做的视频任务轮数，默认 0（= 做到没有视频任务为止）
    --dry-run  只识别不点击（OCR/截图照常，所有点击/滑动仅记录日志）
    --log      日志文件路径，默认 /tmp/xianyu_auto.log
    --llm-fallback  开启云端多模态 LLM 兜底决策层（默认关；配置读环境变量
                    XIANYU_LLM_CONFIG 或脚本同目录 llm_config.json）

规则来源
--------
状态机 R1~R10 与导航/领奖流程，均来自用户在真机（越狱 iPhone 13 mini）上
多轮纠正后确认的行为规范，逐条落地为代码，详见 run_ad_round() 内注释。
"""

import argparse
import base64
import json
import logging
import logging.handlers
import os
import re
import struct
import sys
import time
import urllib.request

# ============================================================
# 一、全局常量（时长/超时/滑动比例/AX 关键词）
# ============================================================

# ---- Bundle ID ----
BUNDLE_XIANYU = "com.taobao.fleamarket"          # 闲鱼
# 常见跳转外部 App（用于日志识别；实际以 get_frontmost_app 返回值为准）
BUNDLE_TAOBAO = "com.taobao.taobao4iphone"        # 淘宝
BUNDLE_JD = "com.360buy.jdmobile"                 # 京东
BUNDLE_SPRINGBOARD = "com.apple.springboard"      # 桌面/锁屏(熄屏时前台为此，屏幕不可读)

# ---- MCP 协议 ----
MCP_METHOD = "tools/call"
MCP_TIMEOUT = 60                                  # 单次 HTTP 请求超时(秒)
# BugT2：OCR 单独短超时——vision 引擎卡死时快速降级，不让单次 OCR 卡死整轮
OCR_VISION_TIMEOUT = 20                           # ocr_screen vision 带参调用单独超时(秒)
OCR_PLAIN_TIMEOUT = 30                            # ocr_screen 无参(降级)调用单独超时(秒)
SCREENSHOT_PATH = "/tmp/mcp_img.png"              # 启动首帧截图路径(照 mcp_cli 做法)
FINAL_SCREENSHOT_PATH = "/tmp/xianyu_final.png"   # 终态截图路径(观察项B，区别于首帧)

# ---- sleep 时长常量(秒) ----
SLEEP_LAUNCH = 4                                  # launch_app 后等待 App 起来
SLEEP_NAV = 3                                     # 每步导航后等待页面切换
SLEEP_AFTER_GO = 6                                # 点「去完成」后等广告加载
SLEEP_OCR_POLL = 4                                # 广告轮 OCR 轮询间隔(规范:每 3~5 秒)
SLEEP_APPSTORE = 10                               # R5 App Store 弹层先等 10 秒再点完成
SLEEP_CROSS_APP = 10                              # R6 跳外部 App 先等 10 秒再杀
SLEEP_BROWSE = 7                                  # R7 浏览页滑动后停留(规范:6~8 秒)
SLEEP_R10 = 5                                     # R10 兜底上滑后等待
SLEEP_CLAIM = 3                                   # 每次领奖后等待
SLEEP_SWIPE = 2                                   # 普通上滑后等待
SLEEP_EXIT = 2                                    # 退出类点击后等待
SLEEP_SCROLL_SETTLE = 0.8                         # 2026-10(滚动停稳)：滚动步进后首次等待(动量滚动未停稳即 OCR 会截半行文字)
SLEEP_SETTLE_GAP = 0.4                            # 2026-10(滚动停稳)：停稳复核两次 OCR 帧间隔
SLEEP_KILL = 2                                    # 杀外部 App kill_app 后等待(闲鱼绝不杀)
SLEEP_RETRY = 1                                   # OCR 失败重试间隔
SLEEP_WAKE = 3                                    # 唤醒重试：launch 闲鱼后等待秒数
# Task#20 修复(A2)：launch 闲鱼后前台复核放宽——最多 3 次、每次等 6 秒
# (原 3 秒×2 次；v4 实测前台=App Store 时闲鱼冷启动约 8 秒才被误判 nav_failed)
LAUNCH_VERIFY_MAX = 3                             # launch 闲鱼后 frontmost 复核最大次数
SLEEP_LAUNCH_VERIFY = 6                           # 每次 launch 复核前等待秒数

# ---- 轮次状态机（Bug1 修复：防「假轮次」）----
LEAVING_GRACE = 20                 # 点「去完成」后 leaving 宽限期(秒)，期间禁止判回列表
R10_STUCK_LIMIT = 4                # R10 连续无命中 N 次且见关闭类控件 -> 升级退出(观察项A)
R10_CLICK_INEFF_LIMIT = 2          # Bug3：R10 升级点击连续 N 次页面无变化 -> 非杀恢复结束本轮
R7_DWELL_EXIT = 15                 # BUG-B：R7 浏览页同页面持续 >=N 秒 -> 视为服务端已发奖，退出回列表领奖(无屏幕提示秒数时的回退值)
R7_DWELL_BUFFER = 2                # 用户规则：按屏幕提示词解析出 N 秒后，再多等缓冲秒确保服务端已发放奖励
# ---- R12(v9 用户规则)：离开确认弹窗『确认要离开吗？放弃奖励离开/抓住奖励
#      机会』-> 点『抓住奖励机会』留下等奖励发放；同轮停留上限防死循环 ----
LEAVE_CONFIRM_MARK = "确认要离开"      # 弹窗标题特征
LEAVE_CONFIRM_KEEP = "抓住奖励机会"    # 用户规则：点它留下等奖励发放
LEAVE_CONFIRM_ABANDON = "放弃奖励离开"  # 停留耗尽后的安全离开按钮
LEAVE_CONFIRM_MAX = 2                # 同轮最多停留次数(超出则放弃离开)
LEAVE_CONFIRM_SPEEDUP = "更快拿奖"    # 用户规则：点『抓住奖励机会』后奖励 倒计时并未启动，须再点红按钮『我要更快拿奖』倒计时才走(2026-10 实测修复：同屏顶部横幅『15秒更快拿奖』是描述文案不可点，token 选择见 _pick_redbtn_token)

# ---- 导航弹窗（Bug2 修复）----
NAV_POPUP_KEYS = ("限时惊喜", "每日首次登录", "立刻前进")       # 干扰弹窗特征文字
NAV_POPUP_CLOSE_TEXTS = ("✕", "×", "关闭", "跳过", "我知道了")  # OCR 找关闭控件(子串，按序优先)

# ---- 超时保护 ----
ROUND_TIMEOUT = 150                               # 单轮广告流程超时(秒) -> 非杀恢复强制脱困
GLOBAL_TIMEOUT = 25 * 60                          # 整体运行超时(秒) -> 安全退出
MAX_CLAIM = 5                                     # 单次回列表最多领奖次数
OCR_RETRY = 2                                     # OCR 失败重试次数
WAKE_MAX_RETRY = 3                                # 锁屏/熄屏唤醒重试最大次数

# ---- 滑动手势比例（手势不是点击，允许按截图尺寸比例计算）----
# 说明：截图返回的是「点尺寸」(1 图像像素 = 1 屏幕点)，与 tap_screen 同一坐标空间。
#       点击类操作一律不用比例坐标（原 RATIO_BACK / RATIO_AD_CLOSE /
#       RATIO_APPSTORE_DONE 已删除），只允许 tap_element(AX) 或 OCR/AX 运行时坐标。
#       2026-10 受控例外(与滑动手势比例同级)：exit_ad_page 最后手段的
#       「右上角比例兜底点击」(TOPRIGHT_FALLBACK_RATIO)——右上角复扫/AX 均失败
#       且广告特征为真时一次性 tap(0.915W,0.095H)，详见 exit_ad_page 注释。
RATIO_SWIPE_FROM = (0.5, 0.73)       # 上滑起点(屏幕中下方)
RATIO_SWIPE_TO = (0.5, 0.26)         # 上滑终点(屏幕中上方)
RATIO_SWIPE_DOWN_FROM = (0.5, 0.25)  # R11 下滑关闭系统弹层起点(屏幕中上方)
RATIO_SWIPE_DOWN_TO = (0.5, 0.75)    # R11 下滑关闭系统弹层终点(屏幕中下方)
SWIPE_DURATION = 500                 # 上滑/下滑手势时长(毫秒)

# ---- AX 退出关键词（get_ui_elements 控件名/别名，找返回/关闭类图标按钮）----
# 2026-10：EXIT_AX_CLOSE_KEYS 补 "X"——ax_find 匹配是 lower 后比较，"X" 同时
# 覆盖 x/X(实测广告页『带圆圈 X』按钮 AX label 恰为 X，旧集合漏判)
EXIT_AX_BACK_KEYS = ("返回", "Back", "关闭广告", "关闭", "Close", "✕", "×", "跳过")
EXIT_AX_CLOSE_KEYS = ("关闭广告", "关闭", "Close", "✕", "×", "X", "跳过", "返回", "Back")

# ---- 『我的』页特征文字与底部标签栏约束（Bug#1 导航校验）----
MINE_PAGE_MARKERS = ("闲鱼币", "收藏", "足迹")
NAV_MAX_RETRY = 2                  # 『我的』点击/落点校验失败后的重试次数
NAV_TAB_BAR_MIN_Y_RATIO = 0.82     # OCR 找底部标签栏的 y 下限(比例 * 屏幕高)

# ---- 第六次实测修复：游戏页(闲鱼币棋盘)直连与导航整体重试 ----
GAME_PAGE_KEYS = ("圈数挑战",)     # 游戏页特征子串(另支持『第N圈』模式扫描)
NAV_RETRY_ROUNDS = 3               # goto_task_list 整体重试次数(失败按页型恢复后再试)
NAV_RECOVER_NOCHANGE_LIMIT = 2     # 2026-10(缺口1)：_recover_from_subpage AX 点击后
                                   # 页面无变化累计 N 次 -> 升级走 exit_ad_page
NAV_RESCUE_MAX = 2                 # 2026-10(NAV-RESCUE)：导航重试耗尽挽救每轮最多触发次数
                                   # (防『耗尽->点继续观看->无效->耗尽』死循环)
NAV_RESCUE_WINDOW = 60             # 两次 NAV-RESCUE 间隔超过 N 秒视为新问题(计数归零)
# ---- Task#22 修复：游戏页优先直连与『赚更多』点击复核重试 ----
EARN_MORE_CLICK_MAX = 2            # 『赚更多』点击未生效(页面相似)时的最大点击次数
EARN_MORE_SWIPE_MAX = 2            # OCR 找不到『赚更多』时上滑露出+重找的最大次数
EARN_MORE_VERIFY_SLEEP = 2         # 『赚更多』点击后复核前等待秒数(规范 2~3 秒)
RATIO_SWIPE_UP_SMALL_FROM = (0.5, 0.62)  # 小幅上滑起点(露出『赚更多』入口用)
RATIO_SWIPE_UP_SMALL_TO = (0.5, 0.44)    # 小幅上滑终点(位移小，避免滑过入口)
RATIO_IOS_BACK_FROM = (0.02, 0.5)   # iOS 系统左边缘右滑返回手势起点(左缘中部)
RATIO_IOS_BACK_TO = (0.45, 0.5)     # iOS 系统左边缘右滑返回手势终点(屏中部)
# 2026-10(滚动停稳)：半屏步进手势(滚动扫描/回滚用)。全屏步进(位移 0.47H)
# 会跳过两屏间的任务行，且动量滚动行文字易被截半——13:50:59 实测未完成
# 视频任务行(观看视频领取奖励(1/3)/看视频领奖励(1/4))在屏却误报 no_task。
RATIO_SWIPE_HALF_FROM = (0.5, 0.70)  # 半屏上滑起点(位移约 0.28H，行完整入镜)
RATIO_SWIPE_HALF_TO = (0.5, 0.42)    # 半屏上滑终点
RATIO_SWIPE_HALF_DOWN_FROM = (0.5, 0.42)  # 半屏下滑回滚起点(与上滑对称，全屏回滚会冲过头越过顶部)
RATIO_SWIPE_HALF_DOWN_TO = (0.5, 0.70)    # 半屏下滑回滚终点

# 兜底屏幕尺寸（仅在截图与 OCR 都拿不到尺寸时使用；这是尺寸不是点击坐标）
DEFAULT_SCREEN = (375, 812)          # iPhone 13 mini 竖屏点尺寸

# ---- 云端多模态 LLM 兜底决策层（--llm-fallback，默认关）----
LLM_CONFIG_ENV = "XIANYU_LLM_CONFIG"             # 配置文件路径环境变量(优先)
LLM_CONFIG_FILENAME = "llm_config.json"          # 脚本同目录默认配置文件名
LLM_KEY_PLACEHOLDER = "在这里填你的KEY"           # 模板占位符：仍为此值=未配置
LLM_TRIGGER_MISS = 1                # (已由 v2 取代)旧 R10-LLM 触发拍数；2026-10 起提前触发改用 LLM_VISION_MISS_STREAK(2)，本常量不再被 R10 引用仅作文档兼容
LLM_TIMEOUT = 30                    # LLM 请求超时(秒)
LLM_WAIT_SECONDS = 5                # LLM 决策 wait 的等待秒数
LLM_VERIFY_SLEEP = 3                # BugT1：LLM 动作执行后复核前的等待秒数
# 黑名单词（闸2）：tap_text 的 text 或整屏上下文命中任一 -> 拒绝执行
LLM_BLACKLIST_WORDS = ("下载", "安装", "支付", "转账", "领取红包", "立即领取红包", "开抢")
# 闸2 整屏上下文级黑名单(v9 实测收紧)：裸『支付/转账』会误中『支付宝-商家
# 专用收款码』『商家转账-来自拼多多』等广告正文导致 LLM 任何 tap 都被拒；
# 整屏级改用具体短语，按钮级仍用裸词(LLM_BLACKLIST_WORDS)不放松
LLM_BLACKLIST_SCREEN_WORDS = ("下载", "安装", "立即下载", "立即支付", "确认支付",
                              "免密支付", "转账商家", "商家转账", "领取红包",
                              "立即领取红包", "开抢")
# LLM 允许输出的动作全集（超出即拒绝执行）
LLM_VALID_ACTIONS = ("tap_text", "close", "skip", "back", "swipe_browse", "wait", "abort")
# system prompt（中文）：限定只输出严格 JSON，硬性禁令见文末
LLM_SYSTEM_PROMPT = (
    "你是 iOS 屏幕操作决策器，负责在 iPhone 上远程操控闲鱼 App 完成每日任务。"
    "用户会给你一张 iPhone 屏幕截图（闲鱼 App 的广告页/浏览页/弹窗/异常页）"
    "和当时的 OCR 文字列表。请判断下一步唯一动作，只输出严格 JSON 对象，"
    "禁止输出任何解释文字或 markdown 代码块。"
    "JSON 格式：{\"action\":\"...\",\"text\":\"...\",\"reason\":\"...\"}。"
    "action 仅限以下取值之一："
    "\"tap_text\"=点击 text 指定的按钮文字；"
    "\"close\"=关闭当前弹层/弹窗；"
    "\"skip\"=跳过当前广告或倒计时；"
    "\"back\"=返回上一页；"
    "\"swipe_browse\"=上滑浏览当前页面；"
    "\"wait\"=不做任何操作等待页面自行变化；"
    "\"abort\"=屏幕状态无法处理建议放弃本轮。"
    "text 仅 tap_text 时必填，必须是截图中可见的按钮文字原文（一字不差），"
    "其他 action 填空字符串；reason 用一句话中文说明决策理由。"
    "硬性禁令：绝对禁止建议点击任何下载、安装、支付、转账、领取红包、"
    "立即领取红包、开抢类按钮；绝对禁止建议点击任何可能跳转到外部 App、"
    "产生费用或泄露信息的按钮；若屏幕上只有上述被禁止的按钮，必须输出 "
    "{\"action\":\"close\"} 或 {\"action\":\"abort\"}。"
    "决策优先级：能跳过/关闭就跳过/关闭，其次返回上一页；拿不准时输出 "
    "wait 或 abort，绝不冒险点击。"
)
# user 消息中的问题模板（%s 会被替换为当前 OCR 文字拼接）
LLM_USER_QUESTION = (
    "这是当前 iPhone 屏幕截图。请根据截图判断下一步唯一动作，"
    "只输出严格 JSON：{\"action\":\"...\",\"text\":\"...\",\"reason\":\"...\"}。"
    "参考 OCR 文字（可能不完整或识别有误，以截图为准）：%s"
)

# ---- 2026-10 LLM 视觉兜底 v2（提前触发+看图决策协议，用户要求）----
# 触发时机：规则链连续 LLM_VISION_MISS_STREAK(2) 拍无任何规则命中即由模型
# 看图决策(R10 盲滑前介入)；NAV 链触发点 b 同样调 v2(2026-10 缺口2)；
# 旧“最后手段”通道 llm_fallback_decide_and_act 仅保留给 RECOVER 层
# (原 LLM_TRIGGER_MISS 不再被 R10 引用，仅作文档兼容)。
LLM_VISION_MISS_STREAK = 2     # 提前触发：连续 N 拍无规则命中(R10 内 r10_miss 计数)
LLM_DECISIONS_PER_ROUND = 8    # 频控1：每轮(round)LLM 视觉决策最多 N 次
LLM_VISION_TARGET_LIMIT = 2    # 频控2：同一 target_text 最多点 N 次(防死循环)
LLM_VISION_NOEFFECT_LIMIT = 2  # 频控3：连续 N 次决策后页面无变化 -> 本轮禁用 LLM
LLM_VISION_GRAPHIC_MAX = 2     # 频控4(B)：每轮 tap_graphic 最多 N 次(独立于 tap_text 预算)
LLM_VISION_TOKENS_MAX = 25     # 输入 token 列表条数上限(防 prompt 过长)
LLM_VISION_WAIT_MAX = 5        # wait 动作秒数上限(协议要求 N<=5)
LLM_CB_THRESHOLD = 5          # 2026-10(LLM 熔断)：连续失败 N 次 -> 开熔断(跨轮累计)
LLM_CB_COOLDOWN = 1800        # 熔断冷却秒数(30 分钟)；到期探活一次，失败再顺延
# v2 按钮级黑名单(执行前拦，模型返回前不拦)：target 文本或命中的 token 文本
# 含任一即拒绝执行并记 LLM-BLOCK。只查按钮本身不查整屏(旧闸2 整屏级会误拦
# 广告正文致任何 tap 都被拒，v2 按用户要求不做整屏级)。
LLM_VISION_BLOCK_WORDS = ("下载", "安装", "支付", "转账", "确认付款",
                          "红包", "同意 并", "开通")
# B：tap_graphic 的 reason 黑名单(图形无文字可查，只审模型给的 reason)
GRAPHIC_REASON_BLOCK_WORDS = ("下载", "支付", "转账")
# v2 允许输出的动作全集(超出即拒绝执行；B：+tap_graphic 图形按钮归一化坐标直点)
LLM_VISION_VALID_ACTIONS = ("tap_text", "tap_graphic", "swipe_up", "swipe_down",
                            "back_gesture", "wait", "give_up")
# v2 system prompt(中文)：把用户总结的经验写进去(页面目标->动作映射)
LLM_VISION_SYSTEM_PROMPT = (
    "你在看一台 iPhone 的闲鱼 App 赚币任务截图，目标是完成「看视频/浏览 N 秒」"
    "类任务拿奖励。闲鱼套路多变，先判断当前页面目标再选动作："
    "广告视频播放中->不要退出，返回 wait 等倒计时，或点「跳过/继续播放/"
    "继续观看/继续逛」类恢复按钮；"
    "广告落地页/下载页->点左上角箭头＜或右上角✕/X 退出，绝不点「立即下载/去下载」；"
    "商家转账/红包陷阱页->点左上角返回箭头或✕ 立即离开；"
    "奖励领取页->点「领取/知道了」。"
    "若截图上有图形化的返回箭头 ‹、关闭 ⊗/✕(OCR token 列表里没有对应文字的图标)，"
    "用 tap_graphic 给出归一化 0-1 坐标直接点它(左上返回箭头通常在 (0.06-0.10, 0.09-0.13)，"
    "右上关闭 ✕/⊗ 通常在 (0.86-0.93, 0.06-0.10))；"
    "只能从用户给出的 OCR token 列表里选 target(引用 token 原文或唯一前缀)，"
    "禁止选择含 下载/安装/支付/转账/红包 字样的 token。"
    "不确定时返回 wait 或 give_up，不要乱点。"
    "只输出严格 JSON 对象，禁止输出任何解释文字或 markdown 代码块。"
)
# v2 user 消息模板（%s 会被替换为 token 列表：序号|文字|tap坐标|位置）
LLM_VISION_USER_TMPL = (
    "当前 iPhone 屏幕截图如下。OCR token 列表(序号|文字|tap坐标|位置)：\n%s\n"
    "请判断下一步唯一动作，只输出严格 JSON："
    "{\"action\":\"tap_text\",\"target\":\"<token 原文或唯一前缀>\",\"reason\":\"...\"}；"
    "或 {\"action\":\"tap_graphic\",\"x\":<0-1 小数>,\"y\":<0-1 小数>,\"reason\":\"...\"}"
    "(OCR 没有文字的图形返回箭头 ‹ /关闭 ⊗/✕，归一化坐标，仅限屏幕边缘，禁止中心区) / "
    "{\"action\":\"swipe_up\"} / {\"action\":\"swipe_down\"} / "
    "{\"action\":\"back_gesture\"} / {\"action\":\"wait\",\"seconds\":N(<=5)} / "
    "{\"action\":\"give_up\"。"
)

# ---- 视频任务标题关键词（用于识别任务行 / 判断是否回到列表）----
VIDEO_TASK_KEYS = [
    "观看视频领取奖励",
    "看视频领奖励",
    "看15秒视频领奖励",
    "看15秒视频",
    "看视频奖励",
]
# 任务行「去完成」类按钮文字（照 do_video_task.py 的匹配集合）
GO_BUTTON_TEXTS = ("去完成", "去逛逛", "去参加")
# BUG-A：任务行『领取奖励』按钮文字（必须 exact 匹配：子串会误中任务标题
# 『观看视频领取奖励』；nearest_claim_button/_classify_row 用它做行级领奖识别）
CLAIM_BUTTON_TEXT = "领取奖励"
# 任务列表页特征文字
LIST_MARKER = "累积任务奖励"
# 活动弹窗特征文字
POPUP_MARKER = "做任务领奖励"
# 广告页特征标记：判 done 的完成证据之一（本轮至少见过一个，Bug1）
AD_SEEN_MARKERS = ("跳过", "限时领取", "再逛", "恭喜获得奖励", "奖励已领取", "去体验")
# at_task_list 反证标记：屏幕含任一 => 一定是广告页，不算回到任务列表（Bug1 加严）
AD_LIST_BLOCKERS = ("跳过", "限时领取", "再逛", "恭喜", "去体验")
# ---- 2026-10(新版任务页)：闲鱼币游戏棋盘任务页特征(实测截图：顶部『前进
# 获得闲鱼币』标题+『提醒签到收益+10%』开关+右上『签到』橙色按钮+任务行
# 列表[倒计时1h获得3步/点闪购商品领量加红包/去消了还想消玩1关/去蚂蚁庄园
# 逛一逛/去逛一逛芭芭农场/看视频奖励100币/次/点击指定频道好物])。旧游戏页
# (.242 圈数挑战)可能共享同款标题 -> 标题不单独作判据，须叠加任务行/签到
# 开关特征(见 at_task_list BOARD 组合判据)。
BOARD_TITLE_MARKER = "前进获得闲鱼币"
BOARD_SIGNIN_MARKER = "提醒签到收益"
BOARD_SIGNIN_BTN = "签到"
BOARD_GAIN_MARKER = "收益+10%"
BOARD_SIGNED_MARKER = "已签到"
SIGNIN_PER_ROUND = 1                # 每轮最多签到次数(主循环轮首归零)
# ---- 2026-10(任务未完成就想退出)：任务视频倒计时/完成标记/挽留弹窗 ----
# 实测 17:37:24 R-CLOSE-X 合并体拆分点击后页面已变化被当成功 -> 走退出 ->
# 挽留弹窗(『确定退出吗? 再看1秒可得奖励』+红按钮『继续观看』+『坚持退出』)
# 不识别 -> EXIT 探测未命中 -> 非杀恢复迷路 -> FINAL no_task 退出。三组标记：
#   DWELL：任务视频页倒计时提示(『再逛N秒后可领奖』/『看完…可得…奖励』/
#          2026-10 实测新增『再看Ns可领取奖励』族——再看/可领取奖励、无『后』
#          字、数字后可为 s，_DWELL_RES 正则归一匹配，本组宽松标记仅作预筛)；
#          命中=任务还没做完，关闭/返回点击一律缓行(CLOSE-SKIP-DWELL，交回
#          R7 dwell 等待)，R-STAY 触发条件同步扩展(见 _dwell_hit 注释)；
#   DONE： 任务完成字眼(任一出现=已完成，闸/R-STAY 反而不拦，允许退出/领奖)；
#   EXIT_CONFIRM：挽留弹窗特征(R-STAY 规则/exit 链 5c 用)。
TASK_VIDEO_DWELL_MARKERS = ("后可领奖", "再看", "可得奖励")
TASK_DONE_MARKERS = ("任务完成", "奖励已成功获取", "已成功获取", "奖励到账",
                     "已发放", "任务已完成", "奖励已领取")
EXIT_CONFIRM_KEYS = ("确定退出吗", "确定放弃吗", "再看看", "继续观看", "坚持退出")
EXIT_STAY_TOKENS = ("继续观看", "再看看", "继续逛")   # 挽留红按钮(归一后恰等)
EXIT_QUIT_TOKEN = "坚持退出"                          # 退出意图确认按钮(归一精确)
R_STAY_PER_ROUND = 3          # R-STAY 每轮最多点『继续观看』次数(轮首归零)
# ---- 2026-10(系统授权弹窗)：R6-PERM 规则 + R6 springboard 护栏 ----
# 实测 14:05-14:06：视频广告页(28s|跳过)弹系统授权弹窗『"闲鱼"想要打开
# "支付宝"』(取消/打开)。iOS 系统弹窗由 SpringBoard 进程呈现 ->
# frontmost()=com.apple.springboard，旧 R6 判定只排除 fleamarket 未排除
# springboard -> 把桌面当外部 App 杀(kill_app springboard=respring 重启
# 桌面，弹窗由 SpringBoard 重绘后依旧，前台仍是 springboard)，约 22s 一次
# 连杀 3 次无效。正确行为：点『取消』留在当前应用；绝不点『打开』(跳出
# 闲鱼任务即断)。
PERM_OPEN_KEY = "想要打开"      # 授权弹窗文案(归一子串)
PERM_CANCEL_TOKEN = "取消"      # 取消按钮(归一精确，弹窗上唯一可点按钮)
PERM_WANT_HALF = "想要"         # OCR 拆字形态前半(『想要』/『打开』拆两 token)
PERM_OPEN_HALF = "打开"         # OCR 拆字形态后半
R6_PERM_PER_ROUND = 3           # R6-PERM 每轮最多点『取消』次数(轮首归零)
R6_SB_KILL_MAX = 2              # 连续 N 次 R6 杀 springboard 前台仍非闲鱼 -> 第 3 次改走恢复链
# ---- 2026-10(体验领奖)：R-EXP 引导弹窗 + 预期跳转窗口 + 外部体验停留 ----
# 实测：视频广告结束后弹『温馨提示』弹窗(正文『体验几秒就能领奖～』+红按钮
# 『去领取奖励』+『坚持退出』，上方伴广告横幅『去体验15秒可立即领奖|跳过』)，
# 旧规则全不识别致卡死。链路：R-EXP 点『去领取奖励』-> 系统授权弹窗『想要打开』
# -> 预期窗口内 R6-PERM-OPEN 点『打开』-> 支付宝停留体验(R6-DWELL-EXTERNAL)
# -> 到期杀回闲鱼，由既有 claim/规则链接手领奖。
EXP_GUIDE_KEY = "温馨提示"          # 引导弹窗标题(归一子串)
EXP_AWARD_RES = re.compile(r"体验.{0,4}就能领奖")   # 正文形态(归一 search+拼接补漏)
EXP_AWARD_TOKEN = "去领取奖励"      # 红按钮(归一精确，R-EXP 唯一点击目标)
EXP_OPEN_TOKEN = "打开"             # 系统授权弹窗『打开』(归一精确，预期窗口内放行；
                                    # 与 PERM_OPEN_HALF 同值，语义为授权弹窗按钮)
R_EXP_PER_ROUND = 2                 # R-EXP 每轮最多点『去领取奖励』次数(轮首归零)
EXP_EXPECT_OPEN_SECS = 25           # 预期跳转窗口：R-EXP 点击后允许点『打开』的时长
EXP_EXTERNAL_DWELL_SECS = 6         # 外部 App 体验停留：R6 跳过杀/切回的时长
EXP_WINDOW_HARD_CAP = 60            # 两窗口硬过期上限(防状态残留/异常时间戳)
# 倒计时提示正则形态(归一化后 search；整屏拼接串补漏 OCR 拆词)。
# 2026-10(NAV-RESCUE)：实测 11:47 视频广告页白色弹窗『再看21s可领取奖励』
# (蓝按钮『继续观看』+『坚持退出』)——旧两形态均不命中 -> nav 阶段判
# 『页型无法识别』3 轮耗尽误退出(任务明明进行中)。新增第三形态：
# 再看N(s|秒)[≤6字]可领取奖励；预筛 TASK_VIDEO_DWELL_MARKERS 已含『再看』。
_DWELL_RES = (re.compile(r"再逛\d+秒后可领奖"),
              re.compile(r"看完.{0,6}可得.{0,6}奖励"),
              re.compile(r"再看\d+s?[^，。]{0,6}可领取奖励"))
# ---- 闲鱼首页特征（Bug2：非杀恢复后落在首页时 R10 上滑只会空转）----
# 命中 >=2 个视为首页（首页=搜索框+底部标签栏「会玩/消息」+推荐流文字；
# 任务列表 H5 页与广告页通常不同时含两个及以上此类特征）
HOME_PAGE_MARKERS = ("搜索", "会玩", "鱼塘", "消息", "推荐")
# ---- R11 系统弹层特征（用户指示）：『无法连接 iTunes Store』白屏弹层 ----
ITUNES_ERROR_CN = "无法连接"                        # 中文特征（子串）
ITUNES_ERROR_EN = ("itunes store", "itunesstore")   # 英文特征（lower 后比对，兼容 OCR 丢空格）
# ---- R-TRAP 陷阱页特征（第七次实测修复）：只用于识别陷阱并逃离 ----
# 单特征词：任一子串命中即判陷阱页（商家转账/转账页类 H5 陷阱）
TRAP_PAGE_KEYS = ("商家转账-来自拼多多", "转账商家")
# 组合特征：两词同时命中才判陷阱页（红包诱导且带倒计时）
TRAP_PAGE_COMBO = ("恭喜获得红包", "限时领取")
# 左上角关闭标记 OCR 文字（精确相等匹配，仅陷阱页内使用，防误中普通文字）
TRAP_X_TEXTS = ("<X", "〈X", "X", "x", "✕", "×")
TRAP_TOP_Y_RATIO = 0.15              # 关闭标记判定：y < 0.15*屏幕高(顶部)
TRAP_LEFT_X_RATIO = 0.25             # 关闭标记判定：x < 0.25*屏幕宽(左侧)
# ---- Task#21 修复(B1)：广告/弹层页 OCR 关闭标记集合（strip 后精确相等、
#      大小写不敏感）。仅当整屏含广告/弹层特征(_ad_evidence_in)时才启用，
#      且符号/单字类标记另受 CLOSE_MARK_MAX_LEN(2) 长度约束——防止把商品
#      标题里的『X』误当关闭按钮。命中多项取 y 最小(最靠上)。
#      2026-10 增补：补齐 X 形状变体(全角 ＜x/＞x、半角 >x、圈叉 ⓧ、⊗、
#      ❌、✗、✘，╳ 已有)——实测『带圆圈 X』OCR 常出成这些形状；匹配判定
#      收口到公共 _is_ad_close_mark：含汉字的候选一律判噪声(如行合并 token
#      『以x』)，中文语义关闭标记(关闭)单独精确放行(AD_CLOSE_TEXT_CN)。
#      close 沿旧例受 CLOSE_MARK_MAX_LEN(2) 长度约束实际不命中，保留
#      供文档/未来放宽。----
AD_CLOSE_MARK_TEXTS = ("x", "×", "✕", "<x", "〈x", "＜x", "＞x", ">x",
                       "ⓧ", "⊗", "❌", "✗", "✘", "╳", "close")
AD_CLOSE_TEXT_CN = ("关闭",)         # 含汉字但语义明确的关闭按钮文字(精确相等放行)
CLOSE_MARK_MAX_LEN = 2               # 防误伤：关闭标记文字长度上限(strip 后)
# ---- 2026-10 右上角关闭 X：优先窗口/局部复扫/最后兜底比例 ----
# 实测『带圆圈 X』恒在右上角(x≈0.91W, y≈0.093-0.097H，393x852 与 375x812 一致)；
# 整屏 OCR(min_confidence=0.3、行合并)常漏识该孤立小 X，故三段增强：
TOPRIGHT_WIN_X_RATIO = 0.85          # _find_ad_close 右上角优先窗口：x > 0.85W
TOPRIGHT_WIN_Y_RATIO = 0.15          #   且 y < 0.15H(命中即取，多候选 y 最小)
TOPRIGHT_RESCAN_XY = (0.78, 0.03)    # _rescan_topright_close region 左上角(比例*W/H)
TOPRIGHT_RESCAN_WH = (0.20, 0.13)    # _rescan_topright_close region 宽高(比例*W/H)
TOPRIGHT_RESCAN_MIN_CONF = 0.1       # 复扫置信度下限(整屏 0.3 漏识小 X 才需要复扫)
TOPRIGHT_FALLBACK_RATIO = (0.915, 0.095)  # exit_ad_page 最后一次性兜底点击比例(受控例外，
                                          # A-右上改造后由 _probe_topright_close 承接)
# ---- 2026-10 A-右上：右上角图形关闭 ✕ 定点探测(与左上箭头探测同构) ----
# 真机实测『恭喜获得奖励』小游戏推广插页右上角深色圆底 ✕ 为纯图形，整屏 OCR
# 零 token(R-CLOSE-X/R10 无从匹配)；两个实测形态圆心：(0.884W, 0.072H) 与
# (0.91-0.92W, 0.093-0.097H)。第 1 次取两形态折中，第 2 次对准历史实测形态。
TOPRIGHT_PROBE_X1 = 0.90    # 第 1 次探测点 x(0.884 与 0.91-0.92 的折中)
TOPRIGHT_PROBE_Y1 = 0.085   # 第 1 次探测点 y(0.072 与 0.093-0.097 的折中)
TOPRIGHT_PROBE_X2 = 0.915   # 第 2 次探测点 x(历史实测，同 TOPRIGHT_FALLBACK_RATIO)
TOPRIGHT_PROBE_Y2 = 0.095   # 第 2 次探测点 y(同上)
TOPRIGHT_PROBE_MAX = 2      # 每次 exit/恢复流程最多探测 N 次
TOPRIGHT_PROBE_WIN_X = 0.82 # 右上窗口门槛：x > 0.82W(y 上限复用 TOPRIGHT_WIN_Y_RATIO)
# ---- 2026-10 A：左上角图形返回箭头定点探测(受控例外，与右上比例兜底同级) ----
# 真机实测：蚂蚁保等陷阱页左上角深色圆底 ‹ 返回箭头为纯图形，整屏 OCR 无任何
# 对应 token(OCR 漏识图标)，现有文字规则全空转 R10 连续盲滑。圆底直径约
# 44pt，圆心实测 x≈0.08W、y≈0.10-0.12H，固定取 (0.075W, 0.10H) 为探测点。
TOPLEFT_BACK_X = 0.075       # 探测点 x 比例(实测 ‹ 圆底圆心 x≈0.08W)
TOPLEFT_BACK_Y = 0.10        # 探测点 y 比例(实测圆心 y≈0.10-0.12H)
TOPLEFT_BACK_PROBE_MAX = 2   # 每次 exit/恢复流程最多探测 N 次(第 2 次 y 微调)
TOPLEFT_PROBE_Y_STEP = 0.02  # 第 2 次探测的 y 微调量(+0.02H)
# ---- 2026-10 左上角箭头退出（RC1+RC2）：广告/落地页左上角『＜』『<X』类 ----
# 背景(真机日志 /private/tmp/xianyu_qa_verify.log 佐证)：
#   RC1  整屏 OCR 把左上角『＜』+『✕』合并成『<X』(rect≈{12,56,50,22})，其
#        运行时 tap 点是几何中心 (37,67)，落在两个图形之间的空隙，连点 30 次
#        全部无效；一旦复扫拆出独立『×』@(53,67) 一击即中。
#   RC2  单独箭头『＜ ＞ < > ‹ ›』不在任何识别集合；『＜返回』『<返回』因含
#        汉字被 _is_ad_close_mark 判噪声拒绝，退出链全灭。
TOPLEFT_WIN_X_RATIO = 0.18           # 左上角窗口：x < 0.18W
TOPLEFT_WIN_Y_RATIO = 0.12           #   且 y < 0.12H
TOPLEFT_RESCAN_XY = (0.0, 0.03)      # 左上局部复扫 region 左上角(比例*W/H)
TOPLEFT_RESCAN_WH = (0.22, 0.12)     # 左上局部复扫 region 宽高(比例*W/H)
TOPLEFT_RESCAN_MIN_CONF = 0.1        # 复扫置信度下限(同右上角复扫)
TOPLEFT_MERGED_MIN_W = 32            # 合并体判定：rect 宽 >32pt 视为箭头+X 合并(须拆分点击)
# 单独箭头 token（strip 后精确相等；全角/半角/尖单双角号形）
ARROW_SINGLE_TEXTS = ("＜", "＞", "<", ">", "‹", "›")
# 箭头+X 合并体 token（strip+lower 后精确相等）——宽框(>32pt)须拆分点击
ARROW_X_COMBO_TEXTS = ("<x", "＜✕", "＜x", "x<", "＞x")
# 箭头+汉字组合 token（strip 后精确相等，≤3 字符；整 token 即按钮，点其中心）
ARROW_CN_COMBO_TEXTS = ("＜返回", "<返回", "＜关闭", "<关闭")
# C4：陷阱页对关闭标记/拆分点击无效几次后加速脱困(swipe_ios_back→home)
TRAP_ESCAPE_INEFF_LIMIT = 2

# ---- 2026-10(缺口1)：领奖后跳转淘宝中转/下载页 ----
# 真机复现：CLAIM 点『领奖』后屏幕跳“正在跳转｜万能的淘宝｜打开淘宝｜
# 下载淘宝”，原版不识别以 no_task 退出。特征 4 词同屏命中 >=2 即判
# (单词不判防误伤闲鱼页)。处置只点返回/手势，绝不点『打开/下载淘宝』。
TAOBAO_JUMP_KEYS = ("万能的淘宝", "正在跳转", "打开淘宝", "下载淘宝")
TAOBAO_JUMP_MIN_HITS = 2            # 同屏命中词数下限

# ---- 2026-10(缺口2)：任务行在首屏折叠线下扫不到 ----
TASK_SCROLL_MAX = 2                 # pick_video_task 上滑重扫次数上限
SETTLE_CHECK_MAX = 2                # 2026-10(滚动停稳)：连续两次 OCR 文本一致才认为停稳(确认轮数上限)
PAGE_CONFIRM_SCANS = 2              # 2026-10(整页确认)：no_task 终判前再向下扫描屏数(中途滚过行不构成判死依据)
VIDEO_ROW_FAIL_MAX = 2              # 2026-10(行级兜底)：同任务行点击后页面无变化次数上限(达上限跳过该行往下扫)
# 2026-10(行级兜底)视频任务行关键词：匹配方式=『去完成』按钮锚定+同行 token
# 归一拼接串子串匹配——拆词形态(『观看视频』+『领取奖励』两 token)也能命中；
# 与 VIDEO_TASK_KEYS 区别：多『看视频得奖励』变体。进度『(1/3)』是剩余次数
# 不是完成标记(完成行是 (n/n) 或『已领取』文案)，不拦。
VIDEO_ROW_KEYS = ("观看视频领取奖励", "看视频领奖励", "看视频得奖励", "看15秒视频")
VIDEO_ROW_RES = (re.compile(r"看视频奖励\d+币"),)  # 正则形态(『看视频奖励100币/次』)

# ---- 2026-10(缺口3)：R3 红按钮点击后页面无变化复核 ----
R3_NOCHANGE_LIMIT = 2               # 连续 N 次点击后页面无变化 -> 本轮禁用 R3

# ---- 2026-10 广告落地页/H5 特征（RC1 门控 + C5 R3 防重复钻坑共用）----
AD_LANDING_KEYS = ("立即下载", "百亿补贴", "应用权限")   # 单特征词任一命中即判
AD_LANDING_COMBO = ("开发者：", "有限公司")              # 组合特征：两词同屏命中才判

# ---- 2026-10 R-RESUME（RC6）：『继续播放/继续逛』类视频打断弹窗恢复按钮 ----
# 按用户最新指示：匹配只按文字(子串)，位置(y)只记日志不作硬门槛；点击用该
# token 自带 OCR 运行时 tap 坐标，不做任何固定/比例坐标推算。
RESUME_TOKENS = ("继续播放", "继续观看", "继续看视频", "继续视频",
                 "继续逛", "继续去逛", "继续体验", "继续任务")  # 子串(前缀)匹配
RESUME_EXCLUDE_WORDS = ("下载", "支付", "转账", "红包")         # token 文本含任一即排除
RESUME_CLICK_LIMIT = 2       # 同一 token 最多点 2 次，第 3 次出现判无效升级退出链

# ---- 2026-10 同坐标连点上限（RC1 配套）----
# 同一次 exit/恢复流程内对同一 tap 坐标(±TAP_REPEAT_TOLERANCE pt 容差)的点击
# 不超过 TAP_REPEAT_LIMIT 次，超限记日志并升级下一级手段(修 <X 中心点连点 30 次)
TAP_REPEAT_LIMIT = 2
TAP_REPEAT_TOLERANCE = 10    # pt
# ---- Task#21 修复(B2)：非杀恢复假成功防护——RECOVER-HOME(wake_and_home+
#      launch)后页面与恢复前相同(launch 只是把同一 WebView 切回前台)判该级
#      失败；完整降级链连续 N 次仍无变化 -> recover_to_xianyu 返回 False，
#      上层记 round_timeout/nav_failed，不再无限循环。----
RECOVER_NOCHANGE_LIMIT = 2
XY_KILL_AFTER_LOOP = 5   # 用户规则(v15)：闲鱼/淘宝反复拉扉或恢复循环达 N 次(含卡在淘宝广告 webview 找不到关闭 X、或漂到桌面/设置页拉不回闲鱼) -> 破例 kill 闲鱼进程后重新 launch 冷启动脱困(『禁杀闲鱼』唯一例外，不能无限循环)
EARN_MORE_TEXT = "赚更多"
# 判定「同一行」的 y 像素容差
ROW_Y_TOLERANCE = 40

# ---- 运行期全局状态 ----
_MCP_URL = None            # 由 main() 依据 --host/--port 设置
_RPC_ID = [100]            # JSON-RPC 自增 id
_SCREEN_W = None           # 当前截图宽(点)
_SCREEN_H = None           # 当前截图高(点)
_GLOBAL_START = None       # 整体运行起始时间戳
_DRY_RUN = False           # 只识别不点击
_OCR_PLAIN = False         # ocr_screen 降级标志：True=设备端不识别带参，后续直接无参调用
_PICK_ROW_KEY = None       # Bug1: PICK 时命中的任务标题关键词（回列表后比对进度用）
_PICK_PROG_BEFORE = None   # Bug1: PICK 前该行进度 (n,m)（回列表后比对进度用）
_LLM_ENABLED = False       # LLM 兜底总开关：--llm-fallback 开启且配置有效才为 True
_LLM_CFG = None            # LLM 配置 {'api_base','api_key','model'}，load_llm_config 写入
_LLM_LAST_ASK_TEXTS = None # 节流基线：上次问 LLM 时的 OCR 文字列表（同一页面最多问一次）
_LLM_NOEFFECT_TEXTS = None # BugT1：LLM 动作被复核判无效的页面文字(该页后续直接升级退出)
_RECOVER_FAIL_STREAK = 0   # Task#21(B2)：recover_to_xianyu 完整降级链连续无变化次数
_XY_NOT_FOREGROUND_STREAK = 0  # 用户规则：非杀恢复连续『闲鱼不在前台』次数
_RECOVER_STUCK_STREAK = 0      # 用户规则(v15)：单轮/单次导航内 recover_to_xianyu 调用累计次数；达 XY_KILL_AFTER_LOOP 破例杀闲鱼重进(每轮/每次导航入口归零)
_RECOVER_LLM_BUSY = False  # 重入保护：LLM 恢复咨询内部触发的 recover 不再嵌套咨询
_R12_KEEPS = 0             # R12：『抓住奖励机会』停留计数(导航/广告轮共用，各自入口归零)
_TAP_COORD_COUNTS = {}     # 2026-10(C3)：同坐标连点计数 {(x,y):次数}，exit/恢复流程入口归零
_RESUME_CLICKS = {}        # 2026-10(R-RESUME)：同一『继续』token 已点次数(每轮入口归零)
_R6_PERM_USED = 0          # 2026-10(R6-PERM)：本轮授权弹窗『取消』已点次数(run_ad_round 轮首归零)
_R6_SB_KILL_STREAK = 0     # 2026-10(R6 护栏)：连续 R6 杀 springboard 且前台仍非闲鱼次数
                           # (闲鱼回前台/杀非 springboard 外部 App 时归零；跨轮累计，轮首不归零)
_R_EXP_USED = 0            # 2026-10(R-EXP)：本轮体验引导『去领取奖励』已点次数(轮首归零)
_EXPECT_OPEN_UNTIL = 0.0   # 2026-10(体验领奖)：预期跳转窗口截止时间戳(0=无；60s 硬过期)
_EXTERNAL_DWELL_UNTIL = 0.0  # 2026-10(体验领奖)：外部 App 体验停留截止时间戳(0=无；60s 硬过期)
_NAV_RESCUE_USED = 0       # 2026-10(NAV-RESCUE)：导航耗尽挽救已触发次数(上限 NAV_RESCUE_MAX；
                           # 点后页面变化/恢复链回任务列表/60s 窗口过期归零)
_NAV_RESCUE_LAST = 0.0     # 上次 NAV-RESCUE 动作时间戳(NAV_RESCUE_WINDOW 窗口判定用)
_VIDEO_ROW_FAILS = {}      # 2026-10(行级兜底)：视频任务行点击后无变化次数 {关键词:次数}(达 VIDEO_ROW_FAIL_MAX 跳过该行；点击生效归零。跨 pick 调用保留防同轮反复点同一行)
_LLM_V_ROUND_USED = 0      # 2026-10 v2：本轮 LLM 视觉决策已用次数(run_ad_round 轮首归零)
_LLM_V_TARGET_COUNTS = {}  # 2026-10 v2：同 target_text 已点次数 {target:次数}(轮首归零)
_LLM_V_NOEFFECT = 0        # 2026-10 v2：连续决策后页面无变化次数(达上限本轮禁用)
_LLM_V_DISABLED = False    # 2026-10 v2：本轮 LLM 视觉兜底禁用标志(轮首复位)
_LLM_V_LAST_TEXTS = None   # 2026-10 v2：同页节流基线(与旧通道分开，互不干扰)
_LLM_V_SKIP_REASON = None  # 2026-10(小修2)：本轮未询问/没问成原因(None=已询问)；NAV-RETRY 文案区分用
_LLM_FAIL_STREAK = 0           # 2026-10(LLM 熔断)：连续失败计数(跨轮累计，不轮首归零)
_LLM_CIRCUIT_OPEN_UNTIL = 0.0  # 熔断开启截止时间戳(0=关闭)；到期本拍放行探活一次
_LLM_V_GRAPHIC_USED = 0    # 2026-10 B：本轮 tap_graphic 已用次数(独立预算，轮首归零)
_LLM_WARNED_ROUND = False  # 2026-10 C：本轮 LLM 未参与/失败黄牌已发标志(每轮首次即可)
_TOPLEFT_PROBE_USED = 0    # 2026-10 A：左上图形箭头定点探测已用次数(每流程最多2次)
_TOPRIGHT_PROBE_USED = 0   # 2026-10 A-右上：右上图形关闭X定点探测已用次数(每流程最多2次)
_EXITING = False           # 2026-10(任务未完成就想退出)：exit_ad_page 链内置位(finally 复位)；
                           # R-STAY 据此改点『坚持退出』、关闭闸 _dwell_hold 放行退出意图


# ============================================================
# 二、日志
# ============================================================
def setup_logging(log_path):
    """同时输出到文件与 stdout，每条含时间戳。

    2026-11(控制台不显示日志)：文件必须「每次启动覆盖 + 运行中限大小轮转」——
    HUD 控制台经 MCP read_file 读日志，单次最多 512KB；旧版 FileHandler 追加
    模式让日志涨到 700KB+ 后控制台只能读到文件开头的旧内容，运行中新日志
    永远不可见(表现为『跑的时候控制台没日志』)。mode='w' 启动清空(控制台
    检测到文件变短会自动归零偏移)，maxBytes=400KB 中途轮转，全文恒在读限内。
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.handlers.RotatingFileHandler(
                log_path, mode="w", maxBytes=400 * 1024,
                backupCount=1, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


# ============================================================
# 决策透明事件流（2026-10 任务1）：log_decision 同步向事件文件 append 一行
# JSON(utf-8)，桌面控制台(ios-mcp-desktop) tail 该文件实时展示每步决策。
# 默认自动(/var/mobile/xianyu/events.jsonl 或 /tmp/xianyu_events.jsonl，
# --events 可改/传空串关闭)；写入全程
# try/except，失败静默(仅第一次打日志)，绝不影响主流程。
# ============================================================
_EVENTS_PATH = None          # 事件文件路径(main() 按 --events 设置)；None=不写
_EVENTS_FAIL_LOGGED = False  # 写失败只报一次标志
_CUR_ROUND = None            # 当前轮次(main() 主循环设置；导航/恢复阶段为 None)
_SIGNIN_USED = 0             # 2026-10(新版任务页)：本轮已签到次数(主循环轮首归零)
_CUR_WH = None               # 最近一次 OCR 的屏幕尺寸 (w,h)（ocr_texts 成功后更新）
_LAST_TAP = None             # 最近一次点击坐标 (x,y)（_tap 更新；事件 tap 字段来源）

# ---- 任务2(人工接管)：指令文件通道 + 状态文件 + 学习素材 ----
# 桌面控制台(ios-mcp-desktop)经主进程 IPC 原子写指令文件(单条 JSON，tmp+rename)，
# 脚本在主循环每拍开头与恢复链/exit 各步间检查：读到即执行并立即删除文件；
# 脚本每拍(含 pause 空转拍)覆写状态文件供控制台轮询展示；用户每次接管点击
# append 到 USER_TAPS_PATH 作回填规则的学习素材。全部 try/except 静默，
# 绝不影响主流程。
_CMD_PATH = None            # 指令文件路径(main() 按 --cmd-path 设置)；None=关闭
_STATE_PATH = None          # 状态文件路径(main() 按 --state-path 设置)；None=关闭
USER_TAPS_PATH = "/tmp/xianyu_user_taps.jsonl"   # 接管点击学习素材(固定路径)
_USER_PAUSE = False         # 用户接管暂停态：主循环每拍只 OCR+写状态+等指令
_USER_STOP = False          # 用户停止态：完成当前流程后优雅退出(退出码 0)
_LAST_USER_TAP = None       # 最近一次接管点击记录(状态文件 last_user_tap 字段)
_LAST_RULE = None           # 最近一次决策规则名(_emit_event 更新，状态文件展示用)
_LAST_ACTION = None         # 最近一次决策动作摘要
_LAST_SEEN = []             # 最近一次决策时的 OCR 全量 token(状态 last_texts 回退源)
_LAST_PHASE = None          # 最近一次决策所在阶段(状态文件 phase 回退源)
USER_PAUSE_IDLE = 2.0       # pause 空转拍轮询间隔(秒)
USER_CMD_STALE_SECONDS = 60  # H3-1：指令时间戳过期窗口(秒)；桌面端 sendCmd 注入 ts
LEARNED_PATH = "/tmp/xianyu_learned.jsonl"   # N2：坐标->文字学习素材(固定路径)
_USER_INTERRUPT = False     # H1：用户接管中断标志(_check_user_pause 置位、
                            # _poll_user_cmd 收到 resume 复位)；布尔返回值的恢复
                            # 链函数靠它区分「用户中断」与「真实恢复失败」
_PAUSED_AT = None           # M1：暂停冻结计时器——pause 空转进入时刻，resume 后
                            # 对 start/leaving_until/r7_dwell_since/_GLOBAL_START
                            # 统一补偿 delta=now-_PAUSED_AT(基准不存在则跳过)


def _event_phase(rule, source):
    """从规则名/坐标来源推断事件阶段(nav/ad/recover/main/user)，零侵入不改调用点。"""
    if source == "user":    # 任务2：用户接管类决策(USER-*)单独归 user 阶段
        return "user"
    r = rule or ""
    if (source == "recover" or r.startswith("RECOVER") or r == "FORCE-EXIT"
            or r == "TAOBAO-JUMP" or r.startswith("AWAKE")):
        return "recover"
    if r.startswith("NAV"):
        return "nav"
    if r in ("ROUND", "CLAIM", "CLAIM-ON-LIST", "PICK", "TASK-SCROLL", "FINAL"):
        return "main"
    return "ad"


def _emit_event(etype, rule, action, seen, source, tap=None):
    """任务1(决策透明)：向事件文件 append 一行 JSON。

    字段：{"type","ts","time","round","phase","rule","action","tap",
    "seen"(当时屏幕 OCR 全量 token，不截断),"screen","reason"(坐标来源/理由)}。
    tap 优先用显式入参，否则取最近一次点击(_LAST_TAP)。写失败静默：
    文件不可写/磁盘满只在第一次打一条 warning，此后完全静默。
    """
    global _EVENTS_FAIL_LOGGED, _LAST_RULE, _LAST_ACTION, _LAST_SEEN, _LAST_PHASE
    # 任务2：最近决策四要素(状态文件 last_rule/last_action/last_texts/phase 数据
    # 源)。用户接管类决策(source=user)不改写——last_* 恒反映最近一次【自动】决策，
    # 连续接管点击互不污染，学习素材 last_rule 捕获的也是点击前最近的自动决策；
    # 接管动作本身经事件流(USER-*)与状态文件 last_user_tap/paused 展示。即使事件
    # 流关闭也要更新，保证状态文件始终可展示
    if source != "user":
        _LAST_RULE = rule
        _LAST_ACTION = action
        _LAST_SEEN = [str(s) for s in (seen or [])]
        _LAST_PHASE = _event_phase(rule, source)
    if not _EVENTS_PATH:
        return
    tp = tap or _LAST_TAP
    try:
        rec = {
            "type": etype,
            "ts": time.time(),
            "time": time.strftime("%H:%M:%S"),
            "round": _CUR_ROUND,
            "phase": _event_phase(rule, source),
            "rule": rule,
            "action": action,
            "tap": ({"x": tp[0], "y": tp[1]} if tp else None),
            "seen": [str(s) for s in (seen or [])],
            "screen": ({"w": _CUR_WH[0], "h": _CUR_WH[1]} if _CUR_WH else None),
            "reason": source,
        }
        with open(_EVENTS_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
    except Exception as e:
        if not _EVENTS_FAIL_LOGGED:
            _EVENTS_FAIL_LOGGED = True
            try:
                logging.warning("事件流(%s)写入失败(仅报一次): %s", _EVENTS_PATH, e)
            except Exception:
                pass


def log_warning(rule, action, source="warning"):
    """任务1(决策透明)：关键告警事件写事件流(type=warning)，不写决策日志。"""
    _emit_event("warning", rule, action, [], source)


def log_decision(rule, seen, action, source):
    """记录一次决策：规则、屏幕关键文字、动作、来源(ocr/ax/ratio-swipe/recover)。

    任务1(决策透明)：同步向事件文件 append 一行 JSON(type=decision)，
    seen 为当时屏幕 OCR 全量 token 列表(不截断)，写失败静默不影响本日志。
    """
    seen_txt = " | ".join(seen[:8]) if seen else "(空)"
    logging.info("决策[%s] 屏幕文字=%s => 动作=%s [坐标来源:%s]",
                 rule, seen_txt, action, source)
    _emit_event("decision", rule, action, seen, source)


# ============================================================
# 二·五、人工接管（任务2）：指令文件通道 + 状态文件 + 学习素材
#     桌面控制台写指令文件(单条 JSON，tmp+rename 原子写)，脚本在主循环每拍
#     开头与恢复链/exit 各步间检查(读到即执行并立即删除)：
#       {"cmd":"pause"}            暂停自动决策(主循环只 OCR+写状态+等指令)；
#                                   恢复链/R-TRAP/exit 各步间检查点命中即中断；
#       {"cmd":"resume"}           恢复自动决策；
#       {"cmd":"tap","x":..,"y":..} 或 {"cmd":"tap","text":"OCR文字"}
#                                   无论是否 pause 均优先执行(用户意志优先)：
#                                   坐标直发；文字按 精确->前缀->包含 三级匹配
#                                   OCR token 后点其运行时 tap 坐标；绕过同
#                                   坐标连点守卫；点击后复核并记录学习素材；
#       {"cmd":"stop"}             完成当前流程后优雅退出(退出码 0)。
#     非法 JSON/未知 cmd：删除文件+记 USER-CMD-INVALID。
#     H3-1：脚本端读指令改为原子认领(rename 到 .claiming 后缀)，认领失败
#     (桌面端已抢先)不执行；桌面端 sendCmd 注入 ts，过期(>60s)指令忽略
#     (USER-CMD-STALE)，防旧指令重放。
#     状态文件每拍(含 pause 空转拍)覆写：{ts,time,round,phase,paused,
#     last_rule,last_action,last_texts[<=20],foreground,last_user_tap}。
#     学习素材：接管点击 append USER_TAPS_PATH(一拍一行 JSON)；坐标->文字
#     学习素材 append LEARNED_PATH(N2)。
# ============================================================
def _poll_user_cmd(items=None, texts=None):
    """检查指令文件：原子认领(rename 到 .claiming)后读并执行，执行完删除。

    H3-1 原子认领协议：os.rename(_CMD_PATH, _CMD_PATH+".claiming") 借 rename
    原子性保证单认领者——认领失败(桌面端已抢先 rename/清理)直接返回不执行；
    认领后删除的是 .claiming，执行期间桌面端写入的新指令文件不会被误删。
    过期防护(H3-1)：桌面端 sendCmd 注入 ts(秒)；ts 距今超 USER_CMD_STALE_
    SECONDS(60) 的指令记 USER-CMD-STALE 并忽略(防旧 stop/pause/tap 重放)；
    无 ts 的旧格式指令按即时指令处理(向后兼容)。
    非法 JSON/未知指令记 USER-CMD-INVALID(认领文件已删，不再删 _CMD_PATH)。
    轻量(存在性+rename+读+删，try/except 全包)；items/texts 为调用方现成
    OCR 结果(tap 指令有则免重复识别)。
    """
    global _USER_PAUSE, _USER_STOP, _USER_INTERRUPT
    if not _CMD_PATH:
        return
    try:
        if not os.path.exists(_CMD_PATH):
            return
        claim_path = _CMD_PATH + ".claiming"
        try:
            os.rename(_CMD_PATH, claim_path)   # H3-1：原子认领
        except OSError:
            return      # 桌面端已抢先认领/清理：本拍不执行
        try:
            with open(claim_path, "r", encoding="utf-8") as f:
                raw = f.read()
        except Exception:
            raw = None
        try:
            os.remove(claim_path)
        except OSError:
            pass
    except Exception:
        return
    if raw is None:
        return
    try:
        cmd = json.loads(raw)
        if not (isinstance(cmd, dict) and cmd.get("cmd")):
            raise ValueError("指令必须是含 cmd 字段的 JSON 对象")
        cmd_ts = cmd.get("ts")
        if isinstance(cmd_ts, (int, float)) and cmd_ts > 0 \
                and (time.time() - cmd_ts) > USER_CMD_STALE_SECONDS:
            log_decision("USER-CMD-STALE", [],
                         "指令 %r 距今 %.0f 秒(>%d)已过期，忽略"
                         % (cmd.get("cmd"), time.time() - cmd_ts,
                            USER_CMD_STALE_SECONDS), "user")
            return
        c = str(cmd.get("cmd")).lower()
        if c == "pause":
            _USER_PAUSE = True
            log_decision("USER-PAUSE", [],
                         "用户接管：暂停自动决策(每拍只 OCR+写状态+等指令)", "user")
        elif c == "resume":
            _USER_PAUSE = False
            _USER_INTERRUPT = False   # H1：resume 清除中断标志(此后恢复失败=真实失败)
            log_decision("USER-RESUME", [], "用户接管结束：恢复自动决策", "user")
        elif c == "stop":
            _USER_STOP = True
            log_decision("USER-STOP", [],
                         "用户要求停止：完成当前流程后优雅退出(退出码 0)", "user")
        elif c == "tap":
            _exec_user_tap(cmd, items=items, texts=texts)
        else:
            log_decision("USER-CMD-INVALID", [],
                         "未知指令 %r，已忽略" % cmd.get("cmd"), "user")
    except Exception as e:
        log_decision("USER-CMD-INVALID", [], "非法指令已忽略: %s" % e, "user")


def _check_user_pause():
    """恢复链/exit 各步间检查点(轻量)：处理指令文件，返回 True=处于
    pause/stop，调用方应中断当前流程；命中时置位 _USER_INTERRUPT(H1)，
    布尔返回值的调用方经该标志区分「用户中断」与「真实恢复失败」。"""
    global _USER_INTERRUPT
    _poll_user_cmd()
    if _USER_PAUSE or _USER_STOP:
        _USER_INTERRUPT = True
        return True
    return False


def _append_user_tap_rec(rec):
    """接管点击学习素材：append 一行 JSON 到 USER_TAPS_PATH(try/except 静默)。"""
    try:
        with open(USER_TAPS_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
    except Exception:
        pass


def _append_learned_rec(rec):
    """N2：坐标->文字学习素材 append 一行 JSON 到 LEARNED_PATH(try/except 静默)。

    与 USER_TAPS_PATH(全量接管记录)分开：本文件只记可回填为规则的
    「坐标 -> 附近文字」映射(坐标点击 + 文字命中点击)，供离线归纳。
    """
    try:
        with open(LEARNED_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
    except Exception:
        pass


def _nearest_token_text(items, x, y, radius=30):
    """N2：找 tap 点 ±radius pt 内、离其最近的 OCR token 文本(无则 None)。

    OCR item 自带运行时 tap 点(x,y)，以其近似 rect 中心；命中参考用于
    「坐标 -> 文字」学习(learned.jsonl 的 hit_text)与桌面面板展示。
    """
    best, best_d = None, None
    for it in items or []:
        tx, ty = it.get("x"), it.get("y")
        if tx is None or ty is None:
            continue
        if abs(tx - x) <= radius and abs(ty - y) <= radius:
            d = (tx - x) ** 2 + (ty - y) ** 2
            if best_d is None or d < best_d:
                best, best_d = (it.get("text") or "").strip(), d
    return best or None


def _pause_idle_tick(phase):
    """任务2/H1/M1/N1：pause 空转一拍(主循环/广告轮/初始导航等待共用)。

    顺序：首次进入记 _PAUSED_AT(M1 暂停冻结计时器) -> OCR+写状态 ->
    sleep(USER_PAUSE_IDLE) -> 再 _poll_user_cmd 一次。末尾再 poll 保证空转
    期间到达的 tap/stop/resume 指令在一个空转拍内被执行(N1：接管暂停下
    「点它」立即生效，不必等外层下一拍)，stop/resume 亦即时响应。
    """
    global _PAUSED_AT
    if _PAUSED_AT is None:
        _PAUSED_AT = time.time()
    items_p, _ = ocr_texts()
    _write_state_file(text_list(items_p), phase=phase)
    time.sleep(USER_PAUSE_IDLE)
    _poll_user_cmd()


def _exec_user_tap(cmd, items=None, texts=None):
    """执行用户接管点击(cmd="tap")：坐标直发；文字按 精确->前缀->包含 三级
    匹配 OCR token(复用 _llm_vision_find_item_candidates)后点其运行时 tap 坐标。

    直接走 _tap 绕过同坐标连点守卫(用户意志优先)；点击后 sleep+OCR 复核
    (_strip_dynamic_noise+_texts_similar)并把结果写状态文件 last_user_tap；
    同时 append 学习素材(seen=当时全量 OCR，last_rule=点击前最近规则)。
    N2：坐标点击以 ±30pt 内最近 token 记 hit_text 并 append LEARNED_PATH
    (坐标->文字映射)；文字点击命中也 append(用命中 token 坐标)；文字未命中
    不点击，last_user_tap 记 error="text_not_found:<文字>"(命中写 hit_text)。
    记 USER-TAP 日志+事件流(source="user")。返回点击记录 dict。
    """
    global _LAST_USER_TAP
    ts0 = time.time()
    # 捕获点击前最近决策(供学习素材 last_rule/phase；自身 USER-TAP 日志不改写它)
    last_rule0, phase0 = _LAST_RULE, _LAST_PHASE
    if items is None:
        items, _wh = ocr_texts()   # 坐标点击也要 OCR：作复核基线+学习素材 seen
    if texts is None:
        texts = text_list(items)
    x = y = None
    text = str(cmd.get("text") or "").strip()
    hit = None
    hit_text = None      # N2：命中文字(坐标±30pt 最近 token / 文字匹配命中 token)
    candidates = []      # N2：文字匹配同级候选 token(供学习/面板展示)
    err = None           # N2：未命中原因(命中为 None)
    if cmd.get("x") is not None and cmd.get("y") is not None:
        x, y = int(cmd["x"]), int(cmd["y"])
        hit_text = _nearest_token_text(items, x, y)
        log_decision("USER-TAP", texts,
                     "用户接管点击坐标(%d,%d)，绕过连点守卫%s"
                     % (x, y, ("，附近最近 token『%s』" % hit_text) if hit_text else ""),
                     "user")
    elif text:
        hit, candidates = _llm_vision_find_item_candidates(items, text)
        if hit:
            x, y = hit.get("x"), hit.get("y")
            hit_text = hit.get("text")
            log_decision("USER-TAP", texts,
                         "用户接管点击文字『%s』三级匹配命中 OCR『%s』@(%s,%s)"
                         "(候选=%s)" % (text, hit_text, x, y, candidates[:3]), "user")
        else:
            err = "text_not_found:%s" % text
            log_decision("USER-TAP", texts,
                         "用户接管点击文字『%s』未命中任何 OCR token，不点击" % text,
                         "user")
    else:
        err = "missing_x_y_text"
        log_decision("USER-TAP", texts, "接管 tap 指令缺 x/y/text，不点击", "user")
    page_changed = None
    if x is not None and y is not None:
        if _tap(x, y):
            time.sleep(SLEEP_EXIT)
            items_chk, _ = ocr_texts()
            texts_chk = text_list(items_chk)
            page_changed = not _texts_similar(
                _strip_dynamic_noise(texts), _strip_dynamic_noise(texts_chk))
            log_decision("USER-TAP", texts_chk,
                         "接管点击后复核：页面%s"
                         % ("已变化" if page_changed else "无变化"), "user")
    rec = {
        "ts": ts0,
        "time": time.strftime("%H:%M:%S", time.localtime(ts0)),
        "round": _CUR_ROUND,
        "phase": phase0,
        "cmd": "tap",
        "x": x,
        "y": y,
        "text": text or None,
        "hit": (hit.get("text") if hit else None),
        "hit_text": hit_text,        # N2：命中文字(±30pt 最近/文字匹配 token)
        "candidates": candidates,    # N2：文字匹配同级候选(坐标直点为空)
        "error": err,                # N2：未命中原因(命中为 None)
        "page_changed": page_changed,
        "seen": texts,
        "last_rule": last_rule0,
    }
    _LAST_USER_TAP = rec
    _append_user_tap_rec(rec)
    # N2：坐标->文字学习素材 append LEARNED_PATH(坐标点击必记；文字命中记
    # 命中 token 坐标；文字未命中无可学坐标不记)
    if x is not None and y is not None:
        _append_learned_rec({
            "ts": ts0,
            "time": time.strftime("%H:%M:%S", time.localtime(ts0)),
            "x": x, "y": y,
            "hit_text": hit_text,
            "seen": texts,
            "last_rule": last_rule0,
        })
    return rec


def _write_state_file(texts=None, phase=None, foreground=None):
    """任务2：每拍(含 pause 空转拍)覆写状态文件，供桌面控制台轮询展示。

    原子写(tmp+os.replace，控制台不会读到半截 JSON)；写失败静默。
    texts 缺省回退最近一次决策的 OCR token(_LAST_SEEN，截前 20 条)；
    foreground 缺省现查前台 App；phase 缺省回退最近决策阶段(_LAST_PHASE)。
    """
    if not _STATE_PATH:
        return
    if foreground is None:
        try:
            b, n = frontmost()
            foreground = (n or b) or None
        except Exception:
            foreground = None
    try:
        rec = {
            "ts": time.time(),
            "time": time.strftime("%H:%M:%S"),
            "round": _CUR_ROUND,
            "phase": phase or _LAST_PHASE or "main",
            "paused": bool(_USER_PAUSE),
            "last_rule": _LAST_RULE,
            "last_action": _LAST_ACTION,
            "last_texts": [str(t) for t in
                           (texts if texts is not None else _LAST_SEEN)][:20],
            "foreground": foreground,
            "last_user_tap": _LAST_USER_TAP,
        }
        tmp = _STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.replace(tmp, _STATE_PATH)
    except Exception:
        pass


# ============================================================
# 三、MCP 客户端（JSON-RPC 2.0 over HTTP，协议照抄 mcp_cli.py）
# ============================================================
def mcp_call(name, args=None, timeout=None):
    """调用一个 MCP 工具，返回 {'texts':[...], 'images':[...], 'structured':...}。

    - text 项：item['text'] 若能 json.loads 则解析为对象，否则保留字符串
      （ocr_screen 的 text 是 JSON 字符串，解析后为含 'texts' 的 dict）。
    - image 项：base64 字符串收集到 'images'。
    - timeout 覆盖默认 MCP_TIMEOUT（OCR vision 等需要短超时的调用使用）。
    - 出错返回 {'__error__': ...}。
    """
    _RPC_ID[0] += 1
    payload = {
        "jsonrpc": "2.0",
        "id": _RPC_ID[0],
        "method": MCP_METHOD,
        "params": {"name": name, "arguments": args or {}},
    }
    req = urllib.request.Request(
        _MCP_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout or MCP_TIMEOUT) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception as e:  # 网络/解析异常
        return {"__error__": "request_failed: %s" % e}
    if "error" in d:
        return {"__error__": d["error"]}
    out = {"texts": [], "images": [],
           "structured": d.get("result", {}).get("structuredContent")}
    for item in d.get("result", {}).get("content", []):
        if item.get("type") == "text":
            try:
                out["texts"].append(json.loads(item["text"]))
            except Exception:
                out["texts"].append(item.get("text", ""))
        elif item.get("type") == "image":
            out["images"].append(item.get("data", ""))
    return out


# ============================================================
# 四、屏幕尺寸（解析 PNG IHDR / JPEG SOF，不引 PIL）
# ============================================================
def parse_image_size(data):
    """从图片二进制解析像素宽高，返回 (w,h) 或 None。

    优先按 PNG IHDR 解析（struct 大端两 unsigned int）；
    若实际是 JPEG（screenshot 服务返回 image/jpeg），回退解析 SOF 段。
    """
    if not data:
        return None
    # PNG: 8 字节魔数 + IHDR，宽高位于偏移 16 起的 8 字节
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return (w, h)
    # JPEG: SOF0~SOF15（排除 DHT/JPG/DAC）内含 高、宽
    if data[:2] == b"\xff\xd8":
        i, n = 2, len(data)
        while i < n - 9:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                          0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return (w, h)
            if marker == 0xD8 or marker == 0x01 or 0xD0 <= marker <= 0xD7:
                i += 2
            else:
                seglen = struct.unpack(">H", data[i + 2:i + 4])[0]
                i += 2 + seglen
    return None


def get_screen_size():
    """截图 -> 保存本地 PNG -> 解析 IHDR 得到当前截图像素尺寸 (W,H)。

    截图为「点尺寸」，可直接用于 tap_screen 的比例坐标计算。
    失败时回退到 OCR 的 screen.width/height，再回退 DEFAULT_SCREEN。
    """
    res = mcp_call("screenshot")
    imgs = res.get("images") or []
    if imgs:
        try:
            data = base64.b64decode(imgs[0])
        except Exception:
            data = b""
        if data:
            try:
                with open(SCREENSHOT_PATH, "wb") as f:
                    f.write(data)
            except Exception:
                pass
            wh = parse_image_size(data)
            if wh:
                logging.info("屏幕尺寸(截图 IHDR/SOF)= %dx%d", wh[0], wh[1])
                return wh
    # 回退：OCR screen 尺寸
    _items, wh = ocr_texts(retries=1)
    if wh:
        logging.info("屏幕尺寸(OCR screen)= %dx%d", wh[0], wh[1])
        return wh
    logging.warning("无法获取屏幕尺寸，使用兜底 %dx%d", *DEFAULT_SCREEN)
    return DEFAULT_SCREEN


def refresh_screen_size():
    """刷新全局 _SCREEN_W/_SCREEN_H。"""
    global _SCREEN_W, _SCREEN_H
    w, h = get_screen_size()
    _SCREEN_W, _SCREEN_H = w, h
    return (w, h)


def screen_wh():
    """返回当前屏幕尺寸，未初始化时自动获取。"""
    global _SCREEN_W, _SCREEN_H
    if not _SCREEN_W or not _SCREEN_H:
        refresh_screen_size()
    return (_SCREEN_W, _SCREEN_H)


# ============================================================
# 五、OCR 与文字定位
# ============================================================
def _parse_ocr_payload(res):
    """从 mcp_call 结果提取并解析 OCR payload dict，失败返回 None。"""
    payload = res["texts"][0] if res.get("texts") else res.get("structured")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            payload = None
    return payload if isinstance(payload, dict) else None


def ocr_texts(retries=OCR_RETRY):
    """执行 ocr_screen，返回 (items, wh)。

    items 每项：{'text','x','y','tap','confidence'}；wh 为 OCR screen 尺寸或 None。
    失败自动重试 retries 次，全失败返回 ([], None)。

    兼容降级：优先带 {"engine":"vision","languages":["zh","en"]} 调用
    （Apple Vision 引擎，比默认 PaddleOCR 快 3~5 倍）；若带参调用返回
    JSON-RPC error 或结果解析失败（老设备端固件不认识该参数），自动改为
    无参 ocr_screen 重试一次，并置模块级 _OCR_PLAIN=True，后续所有 OCR
    直接走无参，避免在老固件上反复失败。

    BugT2 超时保护：vision 带参调用单独 OCR_VISION_TIMEOUT(20s)、无参
    调用 OCR_PLAIN_TIMEOUT(30s)——均短于 MCP_TIMEOUT，vision 引擎卡死
    时快速降级无参模式，不让单次 OCR 卡 60s+ 拖死整轮。
    """
    global _OCR_PLAIN, _CUR_WH
    last_err = None
    for _ in range(retries + 1):
        if _OCR_PLAIN:
            # 历史已降级：设备端不支持带参，直接无参调用
            res = mcp_call("ocr_screen", timeout=OCR_PLAIN_TIMEOUT)
        else:
            res = mcp_call("ocr_screen", {"engine": "vision",
                                          "languages": ["zh", "en"]},
                           timeout=OCR_VISION_TIMEOUT)
            if "__error__" in res or _parse_ocr_payload(res) is None:
                logging.warning("ocr_screen 带参(engine=vision)失败(%s)，"
                                "降级为无参重试一次并记住",
                                res.get("__error__") or "结果解析失败")
                _OCR_PLAIN = True
                res = mcp_call("ocr_screen")
        if "__error__" in res:
            last_err = res["__error__"]
            time.sleep(SLEEP_RETRY)
            continue
        payload = _parse_ocr_payload(res)
        if payload is None:
            last_err = "OCR 结果结构异常"
            time.sleep(SLEEP_RETRY)
            continue
        items = []
        for t in payload.get("texts", []):
            tap = t.get("tap", {}) or {}
            items.append({
                "text": (t.get("text", "") or "").replace("\n", " ").strip(),
                "x": tap.get("x"),
                "y": tap.get("y"),
                "tap": tap,
                "confidence": t.get("confidence"),
                # 2026-10：补记 rect{x,y,width,height}(设备端 OCR payload 自带)——
                # 合并体『<X』拆分点击(A5)需要框宽，无则拆分逻辑自动放弃
                "rect": t.get("rect") or {},
            })
        scr = payload.get("screen", {}) or {}
        wh = (scr.get("width"), scr.get("height")) if scr.get("width") else None
        _CUR_WH = wh    # 任务1：事件流 screen 字段数据源
        return items, wh
    logging.warning("OCR 连续失败(重试 %d 次): %s", retries, last_err)
    return [], None


def _norm_ws(s):
    """2026-10(小修1)：剥离全部空白——OCR 断字『看视 领奖励』/『领取 奖励』
    归一成连续串再比对；命中后点击仍用原 token 的运行时 tap 坐标。"""
    return re.sub(r"\s+", "", s or "")


def _task_done_in(texts):
    """2026-10(任务未完成就想退出)：屏幕含任一任务完成标记(TASK_DONE_MARKERS)。

    任一 token 命中即视为任务已完成——关闭闸/R-STAY 反而不拦，放行退出/领奖。
    """
    return any(m in t for t in texts for m in TASK_DONE_MARKERS)


def _dwell_hit(texts):
    """屏幕含任务视频倒计时提示：宽松标记预筛 + 正则形态确认(归一化匹配)。

    『再逛N秒后可领奖』/『看完…可得…奖励』(_DWELL_RES)逐 token search，
    再以整屏拼接串补漏(提示被 OCR 拆成多个相邻 token 的情形)。
    """
    nt = [_norm_ws(t) for t in texts if t]
    if not nt or not any(m in t for t in nt for m in TASK_VIDEO_DWELL_MARKERS):
        return False
    if any(rx.search(t) for t in nt for rx in _DWELL_RES):
        return True
    joined = "".join(nt)
    return any(rx.search(joined) for rx in _DWELL_RES)


_TASK_ALIVE_TOKENS = set(EXIT_STAY_TOKENS) | {EXIT_QUIT_TOKEN}


def _task_alive_in(texts):
    """2026-10(NAV-RESCUE)：屏幕是否含『任务进行中』特征(任一命中)。

      a) dwell 倒计时弹窗(_dwell_hit，含 2026-10 扩充『再看Ns可领取奖励』)；
      b) 归一精确 token『继续观看』(挽留红按钮，EXIT_STAY_TOKENS)；
      c) 归一精确 token『坚持退出』(EXIT_QUIT_TOKEN)。
    用途：goto_task_list 页型分派——任务进行中弹窗不算『页型无法识别』
    (避免无谓重试/浪费 LLM 兜底)；NAV-RESCUE 耗尽挽救判定。
    """
    if _dwell_hit(texts):
        return True
    return any(_norm_ws(t) in _TASK_ALIVE_TOKENS for t in texts if t)


def _dwell_hold(texts):
    """2026-10(任务未完成就想退出)：关闭/返回误点闸(R-CLOSE-X/左上箭头/合并体拆分)。

    True=倒计时提示命中(_dwell_hit)且无完成标记(_task_done_in)且不在
    exit_ad_page 链内(_EXITING)——调用方跳过本次关闭点击(日志 CLOSE-SKIP-DWELL)，
    交回 R7 dwell 等待；False=无倒计时特征/已完成/退出意图明确 -> 行为不变。
    """
    if _EXITING or not _dwell_hit(texts):
        return False
    return not _task_done_in(texts)


def _exit_confirm_in(texts):
    """挽留弹窗特征：屏幕含『确定退出吗』/『确定放弃吗』之一(EXIT_CONFIRM_KEYS 前两项)。"""
    return any(k in t for t in texts for k in EXIT_CONFIRM_KEYS[:2])


def _find_norm_token(items, *tokens):
    """在 OCR items 中找归一(_norm_ws)后恰等于任一 token 的项(挽留弹窗按钮级精确)。

    返回第一个命中的原 item(点击用其运行时坐标)；找不到返回 None。
    """
    wanted = {_norm_ws(t) for t in tokens}
    for it in items:
        if _norm_ws(it.get("text") or "") in wanted and it.get("x") is not None:
            return it
    return None


def _perm_dialog_in(texts):
    """2026-10(R6-PERM)：屏幕是否为系统授权弹窗『"闲鱼"想要打开"支付宝"』。

    判定(双条件缺一不可，防普通页面误伤)：
      a) 存在归一(_norm_ws)后精确 token『取消』；
      b) 『想要打开』命中——token 内子串，或 OCR 拆字补漏(『想要』『打开』
         拆成两个 token 时：含『想要』的 token 后 1-2 个 token 内出现『打开』)。
    只识别不定位；定位『取消』按钮用 _find_perm_cancel(点击用其运行时坐标)。
    """
    nt = [_norm_ws(t) for t in texts if t]
    if not any(t == PERM_CANCEL_TOKEN for t in nt):
        return False
    if any(PERM_OPEN_KEY in t for t in nt):
        return True
    for i, t in enumerate(nt):
        if PERM_WANT_HALF in t and PERM_OPEN_KEY not in t:
            if any(i + k < len(nt) and PERM_OPEN_HALF in nt[i + k]
                   for k in (1, 2)):
                return True
    return False


def _find_perm_cancel(items):
    """2026-10(R6-PERM)：找授权弹窗『取消』按钮(归一精确，运行时坐标)。"""
    return _find_norm_token(items, PERM_CANCEL_TOKEN)


def _exp_guide_in(texts):
    """2026-10(R-EXP)：屏幕是否为『温馨提示』体验领奖引导弹窗。

    特征(任一命中)：归一(_norm_ws)后 token 含『温馨提示』子串，或
    『体验.{0,4}就能领奖』正则命中——逐 token search + 整屏拼接串补漏
    (仿 _dwell_hit 模式，OCR 可把『体验几秒就能领奖』拆成多个 token)。
    只识别不定位；定位红按钮用 _find_norm_token(items, EXP_AWARD_TOKEN)。
    """
    nt = [_norm_ws(t) for t in texts if t]
    if any(EXP_GUIDE_KEY in t for t in nt):
        return True
    if any(EXP_AWARD_RES.search(t) for t in nt):
        return True
    return bool(EXP_AWARD_RES.search("".join(nt)))


def _expect_open_active():
    """2026-10(体验领奖)：预期跳转窗口是否生效(R-EXP 点引导后 25s 内)。

    硬过期：窗口剩余 > EXP_WINDOW_HARD_CAP(60s) 视为状态残留/异常时间戳
    判无效，防永久放行『打开』。
    """
    delta = _EXPECT_OPEN_UNTIL - time.time()
    return 0 < delta <= EXP_WINDOW_HARD_CAP


def _external_dwell_active():
    """2026-10(体验领奖)：外部 App 体验停留窗是否生效(R-EXP 点引导后 6s 内)。

    同 _expect_open_active 的 60s 硬过期防护。
    """
    delta = _EXTERNAL_DWELL_UNTIL - time.time()
    return 0 < delta <= EXP_WINDOW_HARD_CAP


def find_text(items, *keywords, **kwargs):
    """在 OCR items 中查找文字，返回第一个命中的 item，找不到返回 None。

    exact=True 时要求文字完全相等；否则子串包含即命中。
    2026-10(小修1)：比对前 token 与关键词都做空白归一(_norm_ws)——OCR 断字
    (『看视 领奖励』类)也能命中；返回值仍是原 item(点击用其运行时坐标，
    归一只影响比对不影响坐标)。
    keywords 按顺序优先：先命中靠前的关键词。
    """
    exact = kwargs.get("exact", False)
    for kw in keywords:
        kw_n = _norm_ws(kw)
        for it in items:
            t_n = _norm_ws(it.get("text"))
            if not t_n:
                continue
            if exact:
                if t_n == kw_n:
                    return it
            elif kw_n and kw_n in t_n:
                return it
    return None


def find_skip(items):
    """优先精确匹配「跳过」按钮，避免命中『...|跳过』这类整条横幅文字。"""
    return find_text(items, "跳过", exact=True) or find_text(items, "跳过")


def text_list(items):
    return [it.get("text", "") for it in items]


def has_rating(texts):
    """App Store 弹层特征：含『评分』或形如 4.8 的小数评分（不用 re，手动扫描）。"""
    for t in texts:
        if "评分" in t:
            return True
        for i in range(1, len(t) - 1):
            if t[i] == "." and t[i - 1].isdigit() and t[i + 1].isdigit():
                return True
    return False


def _is_xianyu_home(texts):
    """Bug2：屏幕文字是否呈现闲鱼首页特征（搜索框/底部标签栏/推荐流文字）。

    命中 >=2 个 HOME_PAGE_MARKERS 视为首页；任务列表(H5 活动页)与广告页
    通常不同时含两个及以上此类特征，误判风险低。
    """
    hits = sum(1 for k in HOME_PAGE_MARKERS if any(k in t for t in texts))
    return hits >= 2


def _game_page_in(texts):
    """第六次实测：屏幕是否为闲鱼币游戏页(棋盘/圈数挑战，无底部标签栏)。

    特征任一命中即为真：
      a) 含『圈数挑战』子串(如『圈数挑战：第6天』)；
      b) 含形如『第N圈』的文字(如『第4圈』；手动扫描不用 re，同
         has_rating/extract_progress 风格：先定位『圈』，向左跳过连续数字
         再看前一字是否为『第』，『4圈』这类无『第』前缀不误判)。
    OCR 可能在字符间插空格，比对前先去空格。
    """
    for t in texts:
        s = (t or "").replace(" ", "")
        if any(k in s for k in GAME_PAGE_KEYS):
            return True
        for i in range(1, len(s)):
            if s[i] == "圈" and s[i - 1].isdigit():
                j = i - 1
                while j > 0 and s[j - 1].isdigit():
                    j -= 1
                if j > 0 and s[j - 1] == "第":
                    return True
    return False


def _is_task_detail_page(texts):
    """第六次实测：屏幕是否为任务详情/广告页(点弹窗/赚更多后误入的商品流页)。

    特征任一命中即为真：
      a) 任一行同时含『闲鱼币奖励』(如『浏览20秒获得100闲鱼币奖励』)；
      b) 任一行同时含『浏览』『秒』『闲鱼币』(浏览任务文案)；
      c) 含『搜索』且含『闲鱼币』(商品流搜索框+闲鱼币文案；闲鱼首页虽有
         搜索框但无『闲鱼币』文字，不会误判为详情页)。
    """
    for t in texts:
        if "闲鱼币奖励" in t:
            return True
        if "浏览" in t and "秒" in t and "闲鱼币" in t:
            return True
    return (any("搜索" in t for t in texts)
            and any("闲鱼币" in t for t in texts))


def _itunes_error_in(texts):
    """R11（用户指示）：屏幕是否为『无法连接 iTunes Store』系统错误弹层。"""
    for t in texts:
        if ITUNES_ERROR_CN in t:
            return True
        tl = (t or "").lower()
        if any(k in tl for k in ITUNES_ERROR_EN):
            return True
    return False


def _trap_page_in(texts):
    """R-TRAP：OCR 文字是否命中陷阱页特征（第七次实测修复）。

    特征二选一：单特征词(商家转账-来自拼多多/转账商家)子串命中即判；
    组合特征(恭喜获得红包 且 限时领取)两词同时命中才判。
    只用于「识别陷阱并逃离」——与黑名单语义(绝不点击陷阱按钮)严格区分。
    """
    if any(k in t for t in texts for k in TRAP_PAGE_KEYS):
        return True
    return all(any(k in t for t in texts) for k in TRAP_PAGE_COMBO)


def _taobao_jump_page_in(texts):
    """2026-10(缺口1)：屏幕是否为领奖后跳转的淘宝中转/下载页。

    TAOBAO_JUMP_KEYS 4 词按“词”计数(每词同屏任一 token 命中即计 1，
    同一 token 含多词逐词累计)，命中 >= TAOBAO_JUMP_MIN_HITS(2) 即判；
    单词命中不判(防闲鱼页文案误伤)。只用于识别后逃离——绝不点击
    『打开淘宝/下载淘宝』(跳转陷阱，点了就出闲鱼)。
    """
    hits = 0
    for k in TAOBAO_JUMP_KEYS:
        if any(k in (t or "").replace(" ", "") for t in texts):
            hits += 1
    return hits >= TAOBAO_JUMP_MIN_HITS


def _handle_taobao_jump(texts):
    """2026-10(缺口1)：淘宝中转/下载页处置(记 TAOBAO-JUMP)。

    顺序：1) AX 左上返回控件(EXIT_AX_BACK_KEYS，『返回』类) -> 中心点点击；
          2) 无控件 -> iOS 左边缘右滑返回手势(back_gesture)；
    复核：sleep -> OCR 仍命中淘宝特征(未回闲鱼) -> exit_ad_page 降级
    (下滑退出链，内含 recover_to_xianyu 非杀恢复兜底)。
    绝不点击『打开淘宝/下载淘宝』。返回 True=已执行处置动作；
    False=exit_ad_page 降级被用户接管中断(H2，调用方经 _USER_INTERRUPT 区分)。
    """
    log_decision("TAOBAO-JUMP", texts,
                 "命中淘宝中转/下载页特征 -> 处置(返回优先，绝不点『打开/下载淘宝』)",
                 "ocr")
    el, matched = ax_find(EXIT_AX_BACK_KEYS)
    if el:
        tap_ax_center(el)
        log_decision("TAOBAO-JUMP", texts,
                     "AX 返回控件『%s』中心点点击" % matched, "ax")
    else:
        swipe_ios_back()
        log_decision("TAOBAO-JUMP", texts,
                     "AX 无返回控件 -> iOS 左边缘右滑返回手势(back_gesture)", "gesture")
    time.sleep(SLEEP_EXIT)
    items2, _ = ocr_texts()
    texts2 = text_list(items2)
    if _taobao_jump_page_in(texts2):
        log_decision("TAOBAO-JUMP", texts2,
                     "返回后仍命中淘宝页特征(未回闲鱼) -> exit_ad_page 降级", "ocr")
        if exit_ad_page(items2, prefer_close=False) == "user_interrupted":
            # H2：退出链被用户接管中断 -> 向上传播 False(调用方经
            # _USER_INTERRUPT 区分，遵守 stop->user_stop 语义)
            return False
        time.sleep(SLEEP_EXIT)
    return True


def _find_trap_close(items):
    """R-TRAP：找陷阱页左上角(y<0.15H 且 x<0.25W)的 X/✕ 类 OCR 文字项。

    只认 OCR 运行时 tap 点位(文字语义定位合规，禁硬编码/比例点击)；
    文字精确相等匹配 TRAP_X_TEXTS 防误中普通文字。找不到返回 None。
    """
    w, h = screen_wh()
    for it in items:
        t = (it.get("text") or "").strip()
        if t not in TRAP_X_TEXTS:
            continue
        if it.get("x") is None or it.get("y") is None:
            continue
        if it.get("y") < TRAP_TOP_Y_RATIO * h and it.get("x") < TRAP_LEFT_X_RATIO * w:
            return it
    return None


def _landing_page_in(texts):
    """2026-10(A1)：整屏是否含广告落地页/H5 特征。

    特征二选一：单特征词(立即下载/百亿补贴/应用权限)任一子串命中即判；
    组合特征(开发者：+有限公司，应用信息栏)两词同屏命中才判。
    供 _ad_page_context 门控扩展与 R3 防重复钻坑(C5)判定共用；
    只做特征识别，不涉及任何点击。
    """
    if any(k in t for t in texts for k in AD_LANDING_KEYS):
        return True
    return all(any(k in t for t in texts) for k in AD_LANDING_COMBO)


def _ad_page_context(texts):
    """Task#21(B1)：整屏是否含广告/弹层特征（_ad_evidence_in 同款判定）。

    另补弹层特征词(奖励将于/更快拿奖)——v5 实测支付宝浏览页倒计时文案
    不含 AD_SEEN_MARKERS 也常无『秒』字。仅用于门控单字符关闭标记匹配。
    2026-10(A1) 再补落地页特征(_landing_page_in：立即下载/百亿补贴/
    应用权限/开发者：+有限公司)——拼多多广告落地页左上角箭头退出(甲)
    的门控复用此处；TRAP 陷阱页仍走 R-TRAP 分支，不混淆。
    """
    if _ad_evidence_in(texts):
        return True
    if _landing_page_in(texts):
        return True
    return any(("奖励将于" in t or "更快拿奖" in t) for t in texts)


def _scan_seconds(text):
    """从单行文字扫描『N秒』，返回首个 1~120 的整数秒，无则 None(不用 re，手动扫描)。"""
    i, n = 0, len(text or "")
    while i < n:
        if text[i].isdigit():
            j = i
            while j < n and text[j].isdigit():
                j += 1
            k = j
            while k < n and text[k] in " \u3000":
                k += 1
            if k < n and text[k] == "秒":
                try:
                    v = int(text[i:j])
                except ValueError:
                    v = None
                if v is not None and 1 <= v <= 120:
                    return v
            i = j
        else:
            i += 1
    return None


def _parse_browse_seconds(texts, default=R7_DWELL_EXIT):
    """用户规则：浏览/广告详情停留时长须按屏幕提示词动态解析——
    『浏览广告详情10秒即可获得奖励』->10；『浏览广告详情15秒』->15。
    优先取同时含浏览上下文关键词(浏览/广告/详情/逛/奖励/观看/视频)且带
    『N秒』的行；无则取任意带『N秒』的行；再无则回退 default。返回 int 秒。"""
    fallback = None
    for t in texts or []:
        if "秒" not in t:
            continue
        v = _scan_seconds(t)
        if v is None:
            continue
        if any(k in t for k in ("浏览", "广告", "详情", "再逛", "逛", "奖励", "观看", "视频")):
            return v
        if fallback is None:
            fallback = v
    return fallback if fallback is not None else default


def _is_ad_close_mark(t):
    """Task#21(B1) 公共判定：单条文字是否为广告页关闭标记（strip+lower 后比较）。

    供 _find_ad_close/_rescan_topright_close/R10 has_close 统一使用，消除
    多处判定集合不一致(R10 旧判定漏 "x"，OCR 明明见 X 仍判无控件直接恢复)。
    两类放行：
      1) 中文语义类(关闭)：含汉字但语义明确，strip 后精确相等才放行；
      2) X 形状类(AD_CLOSE_MARK_TEXTS)：strip+lower 后精确相等，且长度
         <= CLOSE_MARK_MAX_LEN(2)。
    其余一律 False；含汉字的候选一律判噪声——如整屏 OCR 行合并出的『以x』
    (左边贴着『反馈』，不是关闭按钮)，绝不作为 X 候选。
    """
    s = (t or "").strip().lower()
    if not s:
        return False
    if s in AD_CLOSE_TEXT_CN:
        return True
    for ch in s:                    # 含汉字 -> 噪声(手动扫描，不用 re，同脚本风格)
        if "\u4e00" <= ch <= "\u9fff":
            return False
    if len(s) > CLOSE_MARK_MAX_LEN:
        return False
    return s in AD_CLOSE_MARK_TEXTS


def _find_ad_close(items, texts=None, wh=None):
    """Task#21(B1)：找广告/弹层页的 OCR 关闭标记项，返回 item 或 None。

    v5 实测缺陷：支付宝广告页 OCR 明确含单独『X』，但 exit_ad_page/
    _find_trap_close 只认左上角陷阱页坐标窗，判「OCR/AX 均无退出控件」。
    匹配规则：
      1) 先走 _find_trap_close(陷阱页左上角严格窗口，原语义不变)；
      2) 未命中且整屏含广告/弹层特征(_ad_page_context) -> 放宽匹配，
         文字判定统一走公共 _is_ad_close_mark(X 形状变体全集，含汉字
         token 一律判噪声)；
      3) 2026-10 增强：右上角优先窗口(x>0.85W 且 y<0.15H)内先找候选
         (命中即返回，多候选取 y 最小)——实测『带圆圈 X』恒在右上角
         (x≈0.91W,y≈0.095H)，旧的全屏 min-y 曾被屏中 X 误点；
      4) 窗口内无候选再回退既有全屏 min-y 逻辑。
    wh 为 OCR 返回的 screen (width,height)(ocr_texts 第二返回值)，缺省
    回退 screen_wh()。只认 OCR 运行时 tap 点位(禁硬编码/比例点击)。
    """
    it = _find_trap_close(items)
    if it:
        return it
    if texts is None:
        texts = text_list(items)
    if not _ad_page_context(texts):
        return None
    if wh and wh[0] and wh[1]:
        w, h = wh
    else:
        w, h = screen_wh()
    win_best = None      # 右上角优先窗口内 y 最小的候选(优先返回)
    all_best = None      # 全屏 y 最小的候选(窗口无候选时回退)
    for cand in items:
        if not _is_ad_close_mark(cand.get("text")):
            continue
        if cand.get("x") is None or cand.get("y") is None:
            continue
        if all_best is None or cand.get("y") < all_best.get("y"):
            all_best = cand
        if (cand.get("x") > TOPRIGHT_WIN_X_RATIO * w
                and cand.get("y") < TOPRIGHT_WIN_Y_RATIO * h):
            if win_best is None or cand.get("y") < win_best.get("y"):
                win_best = cand
    return win_best if win_best is not None else all_best


def _is_topleft_arrow_mark(t):
    """2026-10(A2/RC2)：单条文字是否为左上角箭头类退出标记（strip 后白名单精确匹配）。

    两类放行：
      1) 单独箭头(ARROW_SINGLE_TEXTS)：全角『＜＞』半角『<>』尖单双角号『‹›』；
      2) 组合体：箭头+X(ARROW_X_COMBO_TEXTS，strip+lower 后精确相等)与
         箭头+返回/关闭(ARROW_CN_COMBO_TEXTS，strip 后精确相等，≤3 字符)。
    白名单之外一律 False——含汉字 token(除组合体白名单)仍拒绝，如『以x』
    『29s|跳过』『继续逛15秒』及裸『返回』，与 _is_ad_close_mark 防误点原则一致。
    """
    s = (t or "").strip()
    if not s:
        return False
    if s in ARROW_SINGLE_TEXTS:
        return True
    if s in ARROW_CN_COMBO_TEXTS:
        return True
    return s.lower() in ARROW_X_COMBO_TEXTS


def _is_arrow_x_combo(t):
    """2026-10(A5)：该 token 是否为箭头+X 合并体(如『<X』『＜✕』)。

    合并体的运行时 tap 是几何中心，常落在两图形之间的空隙(RC1)，
    须走 _tap_merged_arrow_split 拆分点击，不点中心。
    """
    return ((t or "").strip().lower()) in ARROW_X_COMBO_TEXTS


def _in_topleft_window(x, y, w, h):
    """2026-10(A3)：坐标是否落在左上角窗口(x < 0.18W 且 y < 0.12H)。"""
    return (x is not None and y is not None
            and x < TOPLEFT_WIN_X_RATIO * w and y < TOPLEFT_WIN_Y_RATIO * h)


def _find_topleft_arrow_close(items, texts=None, wh=None, require_ad_context=True):
    """2026-10(A2/A3)：找左上角窗口内的箭头类退出标记，返回 (item, kind)。

    kind: "merged"(箭头+X 合并体且 rect 宽>32pt，须走 _tap_merged_arrow_split
    拆分点击) / "single"(单独箭头/『＜返回』类，可点其运行时 tap 点)。
    匹配优先级：合并体优先于单独箭头(合并体是 RC1 实锤形态)；同类内取 y 最小。
    门控：require_ad_context=True 时整屏须含广告/弹层/落地页特征
    (_ad_page_context，含 2026-10 新增落地页特征词)，防止把普通页面左上角
    装饰性箭头当退出；陷阱页调用方(R-TRAP)自带 _trap_page_in 门控，
    传 require_ad_context=False。
    wh 语义同 _find_ad_close(OCR screen 尺寸，缺省回退 screen_wh())。
    只认 OCR 运行时 tap 点位/rect(禁硬编码坐标)。找不到返回 (None, None)。
    """
    if require_ad_context:
        if texts is None:
            texts = text_list(items)
        if not _ad_page_context(texts):
            return None, None
    if wh and wh[0] and wh[1]:
        w, h = wh
    else:
        w, h = screen_wh()
    merged_best = single_best = None
    for cand in items:
        t = (cand.get("text") or "").strip()
        if not t or not _is_topleft_arrow_mark(t):
            continue
        if not _in_topleft_window(cand.get("x"), cand.get("y"), w, h):
            continue
        r = cand.get("rect") or {}
        is_merged = (_is_arrow_x_combo(t)
                     and (r.get("width") or 0) > TOPLEFT_MERGED_MIN_W)
        if is_merged:
            if merged_best is None or (cand.get("y") or 0) < (merged_best.get("y") or 0):
                merged_best = cand
        else:
            if single_best is None or (cand.get("y") or 0) < (single_best.get("y") or 0):
                single_best = cand
    if merged_best is not None:
        return merged_best, "merged"
    if single_best is not None:
        return single_best, "single"
    return None, None


def _ax_point_probe(fx, fy):
    """2026-10(A-AX)：图形定点探测盲点前 AX 查证(get_element_at_point)。

    比例坐标命中系统控件时返回其运行时 tap 坐标 (x,y)——坐标来源仍是
    设备运行时回报(合规，非硬编码)；以下情形一律返回 None，调用方静默
    落回原比例盲点(行为不变)：
      - 无元素/服务端未命中(structured 为 {ok:false,...} 无坐标字段)；
      - 网络失败/超时/结构异常(mcp_call 出错带 __error__ 或抛异常)。
    超时沿用 mcp_call 默认 MCP_TIMEOUT(服务端 hit_test 信号量 10s)。
    坐标解析优先级：tap -> center_point -> rect|frame 中心。
    """
    try:
        res = mcp_call("get_element_at_point", {"x": int(fx), "y": int(fy)})
        if not isinstance(res, dict) or res.get("__error__"):
            return None
        el = res.get("structured")
        if not isinstance(el, dict):
            txts = res.get("texts") or []
            el = txts[0] if txts and isinstance(txts[0], dict) else None
        if not isinstance(el, dict):
            return None
        p = el.get("tap")
        if (isinstance(p, dict) and p.get("x") is not None
                and p.get("y") is not None):
            return int(p["x"]), int(p["y"])
        p = el.get("center_point")
        if (isinstance(p, dict) and p.get("x") is not None
                and p.get("y") is not None):
            return int(p["x"]), int(p["y"])
        r = el.get("rect") or el.get("frame")
        if (isinstance(r, dict) and r.get("x") is not None
                and r.get("y") is not None and r.get("width") is not None
                and r.get("height") is not None):
            return (int(r["x"] + r["width"] / 2.0),
                    int(r["y"] + r["height"] / 2.0))
        return None
    except Exception:
        return None


def _probe_topleft_back(items, texts, wh=None):
    """2026-10(A)：左上角图形返回箭头定点探测（确定性兜底，与右上比例兜底同级）。

    背景：真机广告/陷阱页的图形化返回箭头(蚂蚁保陷阱页左上角深色圆底 ‹、
    视频页中部 ⊗ 圆圈X)是图标不是文字，整屏 OCR(min_confidence=0.3)对它
    无任何 token，文字规则链全空转(R10 连续上滑卡死在陷阱页)。本函数在
    "整屏确实没有任何可用退出控件"时按实测比例定点点击左上返回箭头
    (0.075W, 0.10H)——与 TOPRIGHT_FALLBACK_RATIO 同级的受控例外(点击类
    本禁比例坐标)。

    四重门控(cheap 优先，任一不满足直接返回 False 不点击)：
      1) 次数：本流程(每次 exit/恢复流程)已探测 TOPLEFT_BACK_PROBE_MAX(2)
         次不再点；第 2 次 y 下移 TOPLEFT_PROBE_Y_STEP(0.02H) 微调覆盖
         箭头实际略低的情况(实测圆心 y≈0.10-0.12H、直径约 44pt)；
      2) 上下文：整屏须含广告/陷阱上下文(_ad_page_context 或 _trap_page_in
         或 限时领取/恭喜获得奖励/立即下载 特征之一)，防普通页面左上角
         装饰元素被误点；
      3) 左上窗口无 token：x<0.18W 且 y<0.12H 内有任何 OCR token 即放弃
         (真机实测该区域对图形箭头零 token；有 token 说明左上有可识别
         内容，盲点有误点风险，交回文字规则链处理)；
      4) AX 无控件：ax_find 返回类与关闭类均无控件(语义定位优先，AX
         有返回/关闭控件时不盲点)。

    动作：盲点前 _ax_point_probe AX 查证(get_element_at_point)：比例点命中
    系统控件则改点其运行时 tap 坐标(日志 rule 加 -AX 后缀)，无元素/调用
    失败静默落回原比例点。-> _tap_coord_allowed 连点守卫(同坐标±10pt
    至多 2 次) -> _tap -> sleep(SLEEP_EXIT) -> OCR 复核(_strip_dynamic_noise
    +_texts_similar 滤噪，与接管点击复核一致)，页面变化即成功。
    全程 try/except 绝不拖死调用方。
    返回 True=已点击且页面变化(退出成功)；False=门控未过/无变化。
    """
    global _TOPLEFT_PROBE_USED
    try:
        if _TOPLEFT_PROBE_USED >= TOPLEFT_BACK_PROBE_MAX:
            return False
        if not (_ad_page_context(texts) or _trap_page_in(texts)
                or any(("限时领取" in t) or ("恭喜获得奖励" in t) or ("立即下载" in t)
                       for t in texts)):
            return False
        if wh and wh[0] and wh[1]:
            w, h = wh
        else:
            w, h = screen_wh()
        if not (w and h):
            return False
        for it in items or []:
            tx, ty = it.get("x"), it.get("y")
            if tx is None or ty is None:
                continue
            if tx < 0.18 * w and ty < 0.12 * h:
                return False   # 左上窗口有 token：交回文字规则链，不盲点
        el_back, _mb = ax_find(EXIT_AX_BACK_KEYS)
        el_close, _mc = ax_find(EXIT_AX_CLOSE_KEYS)
        if el_back or el_close:
            return False
        used = _TOPLEFT_PROBE_USED
        _TOPLEFT_PROBE_USED += 1
        fy_ratio = TOPLEFT_BACK_Y + (TOPLEFT_PROBE_Y_STEP if used >= 1 else 0.0)
        rx, ry = int(TOPLEFT_BACK_X * w), int(fy_ratio * h)
        # 2026-10(A-AX)：盲点前 get_element_at_point 查证——比例点命中系统
        # 控件则改点其运行时 tap 坐标(坐标来源仍是设备运行时回报)；无元素/
        # 调用失败静默落回原比例盲点(行为不变)。
        ax_pt = _ax_point_probe(rx, ry)
        rule = "TOPLEFT-BACK-PROBE"
        if ax_pt:
            fx, fy = ax_pt
            rule = "TOPLEFT-BACK-PROBE-AX"
            log_decision(rule, texts,
                         "比例盲点(%d,%d)前AX查证命中系统控件 -> 改点运行时"
                         "tap(%d,%d)(第 %d/%d 次)"
                         % (rx, ry, fx, fy, used + 1, TOPLEFT_BACK_PROBE_MAX),
                         "ratio-tap")
        else:
            fx, fy = rx, ry
        allowed, cnt = _tap_coord_allowed(fx, fy)
        if not allowed:
            log_decision(rule, texts,
                         "探测点(%d,%d) 同坐标连点达上限(%d次)，放弃" % (fx, fy, cnt),
                         "ratio-tap")
            return False
        _tap_coord_record(fx, fy)
        _tap(fx, fy)
        log_decision(rule, texts,
                     "OCR 无退出控件且左上窗口零 token -> 左上图形返回箭头定点探测"
                     "点击(%d,%d)(第 %d/%d 次，受控例外同级 ratio-tap)"
                     % (fx, fy, used + 1, TOPLEFT_BACK_PROBE_MAX), "ratio-tap")
        time.sleep(SLEEP_EXIT)
        items_chk, _ = ocr_texts()
        texts_chk = text_list(items_chk)
        if not _texts_similar(_strip_dynamic_noise(texts),
                              _strip_dynamic_noise(texts_chk)):
            log_decision(rule, texts_chk,
                         "探测点击后页面已变化，图形箭头退出成功", "ratio-tap")
            return True
        log_decision(rule, texts_chk,
                     "探测点击后页面无变化(%d/%d)，交回调用方继续降级"
                     % (used + 1, TOPLEFT_BACK_PROBE_MAX), "ratio-tap")
        return False
    except Exception as e:
        try:
            logging.warning("左上图形箭头探测异常(忽略): %s", e)
        except Exception:
            pass
        return False


def _probe_topright_close(items, texts, wh=None):
    """2026-10(A-右上)：右上角图形关闭 ✕ 定点探测（与 _probe_topleft_back 完全对称）。

    背景：真机『恭喜获得奖励』小游戏推广插页右上角深色圆底 ✕ 为纯图形，
    整屏 OCR(min_confidence=0.3) 无任何对应 token，R-CLOSE-X/R10 文字规则
    全空转；该页也常走不到 exit_ad_page 右上比例兜底(部分入口不经过 exit 链)。
    实测两个形态圆心：(0.884W, 0.072H) 与历史 (0.91-0.92W, 0.093-0.097H)，
    第 1 次取折中 (0.90W, 0.085H)，第 2 次对准历史实测 (0.915W, 0.095H)
    (与 TOPRIGHT_FALLBACK_RATIO 同值，等价覆盖原单一兜底坐标)。

    四重门控(与左上探测同构，cheap 优先，任一不满足直接返回 False 不点击)：
      1) 次数：本流程(每次 exit/恢复流程)已探测 TOPRIGHT_PROBE_MAX(2) 次；
      2) 上下文：整屏须含广告/陷阱上下文(_ad_page_context 或 _trap_page_in
         或 限时领取/恭喜获得奖励/立即下载 特征之一)，防普通页面右上角
         装饰元素被误点；
      3) 右上窗口无 token：x>0.82W 且 y<0.15H 内有任何 OCR token 即放弃
         (有 token 说明右上角有可识别内容，盲点有误点风险，交回文字规则链)；
      4) AX 无控件：ax_find 返回类与关闭类均无控件(语义定位优先，AX
         有返回/关闭控件时不盲点)。

    动作：盲点前 _ax_point_probe AX 查证(get_element_at_point)：比例点命中
    系统控件则改点其运行时 tap 坐标(日志 rule 加 -AX 后缀)，无元素/调用
    失败静默落回原比例点。-> _tap_coord_allowed 连点守卫(同坐标±10pt
    至多 2 次) -> _tap -> sleep(SLEEP_EXIT) -> OCR 复核(_strip_dynamic_noise
    +_texts_similar 滤噪，与左上探测/接管点击复核一致)，页面变化即成功。
    全程 try/except 绝不拖死调用方。返回 True=已点击且页面变化(退出成功)；
    False=门控未过/无变化。
    """
    global _TOPRIGHT_PROBE_USED
    try:
        if _TOPRIGHT_PROBE_USED >= TOPRIGHT_PROBE_MAX:
            return False
        if not (_ad_page_context(texts) or _trap_page_in(texts)
                or any(("限时领取" in t) or ("恭喜获得奖励" in t) or ("立即下载" in t)
                       for t in texts)):
            return False
        if wh and wh[0] and wh[1]:
            w, h = wh
        else:
            w, h = screen_wh()
        if not (w and h):
            return False
        for it in items or []:
            tx, ty = it.get("x"), it.get("y")
            if tx is None or ty is None:
                continue
            if tx > TOPRIGHT_PROBE_WIN_X * w and ty < TOPRIGHT_WIN_Y_RATIO * h:
                return False   # 右上窗口有 token：交回文字规则链，不盲点
        el_back, _mb = ax_find(EXIT_AX_BACK_KEYS)
        el_close, _mc = ax_find(EXIT_AX_CLOSE_KEYS)
        if el_back or el_close:
            return False
        used = _TOPRIGHT_PROBE_USED
        _TOPRIGHT_PROBE_USED += 1
        fx_ratio = TOPRIGHT_PROBE_X2 if used >= 1 else TOPRIGHT_PROBE_X1
        fy_ratio = TOPRIGHT_PROBE_Y2 if used >= 1 else TOPRIGHT_PROBE_Y1
        rx, ry = int(fx_ratio * w), int(fy_ratio * h)
        # 2026-10(A-AX)：盲点前 get_element_at_point 查证——比例点命中系统
        # 控件则改点其运行时 tap 坐标(坐标来源仍是设备运行时回报)；无元素/
        # 调用失败静默落回原比例盲点(行为不变)。
        ax_pt = _ax_point_probe(rx, ry)
        rule = "TOPRIGHT-CLOSE-PROBE"
        if ax_pt:
            fx, fy = ax_pt
            rule = "TOPRIGHT-CLOSE-PROBE-AX"
            log_decision(rule, texts,
                         "比例盲点(%d,%d)前AX查证命中系统控件 -> 改点运行时"
                         "tap(%d,%d)(第 %d/%d 次)"
                         % (rx, ry, fx, fy, used + 1, TOPRIGHT_PROBE_MAX),
                         "ratio-tap")
        else:
            fx, fy = rx, ry
        allowed, cnt = _tap_coord_allowed(fx, fy)
        if not allowed:
            log_decision(rule, texts,
                         "探测点(%d,%d) 同坐标连点达上限(%d次)，放弃" % (fx, fy, cnt),
                         "ratio-tap")
            return False
        _tap_coord_record(fx, fy)
        _tap(fx, fy)
        log_decision(rule, texts,
                     "OCR 无退出控件且右上窗口零 token -> 右上图形关闭X定点探测"
                     "点击(%d,%d)(第 %d/%d 次，受控例外同级 ratio-tap)"
                     % (fx, fy, used + 1, TOPRIGHT_PROBE_MAX), "ratio-tap")
        time.sleep(SLEEP_EXIT)
        items_chk, _ = ocr_texts()
        texts_chk = text_list(items_chk)
        if not _texts_similar(_strip_dynamic_noise(texts),
                              _strip_dynamic_noise(texts_chk)):
            log_decision(rule, texts_chk,
                         "探测点击后页面已变化，图形关闭X退出成功", "ratio-tap")
            return True
        log_decision(rule, texts_chk,
                     "探测点击后页面无变化(%d/%d)，交回调用方继续降级"
                     % (used + 1, TOPRIGHT_PROBE_MAX), "ratio-tap")
        return False
    except Exception as e:
        try:
            logging.warning("右上图形关闭X探测异常(忽略): %s", e)
        except Exception:
            pass
        return False


def _rescan_topright_close(texts):
    """右上角局部复扫（2026-10 新增）：整屏 _find_ad_close 未命中时的二次机会。

    背景：整屏 OCR(min_confidence=0.3、行合并)经常漏识右上角孤立小 X 字形，
    或把 X 合并进相邻 token。此处用 ocr_screen 的 region+min_confidence 参数
    只扫右上角(0.78W,0.03H,0.20W,0.13H)、置信度降到 0.1，把小 X 抓回来。
    服务端 region 模式返回的 tap 仍是全屏绝对坐标(vision/paddleocr 两引擎
    一致)，命中可直接 _tap，无需换算。
    门控与防误点：
      - 整屏须含广告/弹层特征(_ad_page_context)，否则不扫；
      - token 排除『跳过』『秒』『反馈』及任何含字母 s 的文字(单独 s 或
        29s|跳过 药丸类)，避免误点倒计时药丸与反馈入口；
      - 对剩余 token 用与 _find_ad_close 一致的 _is_ad_close_mark 判定，
        多候选取 y 最小。
    engine 沿用脚本现有选择逻辑：_OCR_PLAIN=True 时不带 engine/languages；
    带参调用失败(老固件不识别)降级一次(去掉 engine/languages，保留
    region/min_confidence)并置 _OCR_PLAIN，仍失败则放弃返回 None，
    绝不抛异常拖死调用方。
    """
    if not _ad_page_context(texts):
        return None
    w, h = screen_wh()
    if not w or not h:
        return None
    region = {"x": int(TOPRIGHT_RESCAN_XY[0] * w),
              "y": int(TOPRIGHT_RESCAN_XY[1] * h),
              "width": int(TOPRIGHT_RESCAN_WH[0] * w),
              "height": int(TOPRIGHT_RESCAN_WH[1] * h)}
    global _OCR_PLAIN
    payload = None
    for plain in ((False, True) if not _OCR_PLAIN else (True,)):
        args = {"region": region,
                "min_confidence": TOPRIGHT_RESCAN_MIN_CONF}
        timeout = OCR_PLAIN_TIMEOUT
        if not plain:
            args["engine"] = "vision"
            args["languages"] = ["zh", "en"]
            timeout = OCR_VISION_TIMEOUT
        res = mcp_call("ocr_screen", args, timeout=timeout)
        if "__error__" not in res:
            payload = _parse_ocr_payload(res)
            if payload is not None:
                break
        if plain:
            break
        _OCR_PLAIN = True
        logging.warning("右上角复扫带参(engine=vision)失败(%s)，降级"
                        "(仅 region+min_confidence)重试一次",
                        res.get("__error__") or "结果解析失败")
    if payload is None:
        logging.warning("右上角局部复扫不可用(region 调用失败)，放弃复扫")
        return None
    best = None
    for t in payload.get("texts", []):
        raw = (t.get("text", "") or "").replace("\n", " ").strip()
        if not raw:
            continue
        tl = raw.lower()
        if any(k in raw for k in ("跳过", "秒", "反馈")) or "s" in tl:
            continue    # 倒计时药丸(29s|跳过)/反馈入口，绝不误点
        if not _is_ad_close_mark(raw):
            continue
        tap = t.get("tap", {}) or {}
        if tap.get("x") is None or tap.get("y") is None:
            continue
        cand = {"text": raw, "x": tap.get("x"), "y": tap.get("y"),
                "tap": tap, "confidence": t.get("confidence"),
                "rect": t.get("rect") or {}}
        if best is None or cand["y"] < best["y"]:
            best = cand
    return best


def _rescan_topleft_close(texts, x_shapes_only=False):
    """左上角局部复扫（2026-10 新增，仿 _rescan_topright_close）：拆分合并体/抓漏识箭头。

    背景(RC1)：整屏 OCR 把左上角『＜』+『✕』合并成『<X』，其 tap 是几何中心
    落在两图形空隙；且整屏行合并常吞掉左上角小图形。此处用 region+低置信度
    只扫左上角(0, 0.03H, 0.22W, 0.12H)、min_confidence=0.1，尝试拆出独立
    『×』/『X』或单独箭头。服务端 region 模式返回的 tap/rect 均为全屏绝对
    坐标(vision/paddleocr 两引擎一致)，命中可直接 _tap，无需换算。
    门控与防误点同右上角复扫：整屏含广告/弹层/落地页特征(_ad_page_context)；
    token 排除『跳过』『秒』『反馈』及任何含字母 s 的文字(倒计时药丸)；
    判定收口 _is_ad_close_mark + _is_topleft_arrow_mark(箭头白名单)，
    多候选取 y 最小。x_shapes_only=True 时只认独立 X 形(供合并体拆分用，
    复扫再回『<X』合并体无意义)。
    engine 降级逻辑同 _rescan_topright_close(_OCR_PLAIN 记忆)，失败返回 None。
    """
    if not _ad_page_context(texts):
        return None
    w, h = screen_wh()
    if not w or not h:
        return None
    region = {"x": int(TOPLEFT_RESCAN_XY[0] * w),
              "y": int(TOPLEFT_RESCAN_XY[1] * h),
              "width": int(TOPLEFT_RESCAN_WH[0] * w),
              "height": int(TOPLEFT_RESCAN_WH[1] * h)}
    global _OCR_PLAIN
    payload = None
    for plain in ((False, True) if not _OCR_PLAIN else (True,)):
        args = {"region": region,
                "min_confidence": TOPLEFT_RESCAN_MIN_CONF}
        timeout = OCR_PLAIN_TIMEOUT
        if not plain:
            args["engine"] = "vision"
            args["languages"] = ["zh", "en"]
            timeout = OCR_VISION_TIMEOUT
        res = mcp_call("ocr_screen", args, timeout=timeout)
        if "__error__" not in res:
            payload = _parse_ocr_payload(res)
            if payload is not None:
                break
        if plain:
            break
        _OCR_PLAIN = True
        logging.warning("左上角复扫带参(engine=vision)失败(%s)，降级"
                        "(仅 region+min_confidence)重试一次",
                        res.get("__error__") or "结果解析失败")
    if payload is None:
        logging.warning("左上角局部复扫不可用(region 调用失败)，放弃复扫")
        return None
    best = None
    for t in payload.get("texts", []):
        raw = (t.get("text", "") or "").replace("\n", " ").strip()
        if not raw:
            continue
        tl = raw.lower()
        if any(k in raw for k in ("跳过", "秒", "反馈")) or "s" in tl:
            continue    # 倒计时药丸(29s|跳过)/反馈入口，绝不误点
        if x_shapes_only:
            # 拆分用：只认独立 X 形，合并体/箭头一概不要
            if not _is_ad_close_mark(raw) or _is_arrow_x_combo(raw):
                continue
        elif not (_is_ad_close_mark(raw) or _is_topleft_arrow_mark(raw)):
            continue
        tap = t.get("tap", {}) or {}
        if tap.get("x") is None or tap.get("y") is None:
            continue
        cand = {"text": raw, "x": tap.get("x"), "y": tap.get("y"),
                "tap": tap, "confidence": t.get("confidence"),
                "rect": t.get("rect") or {}}
        if best is None or cand["y"] < best["y"]:
            best = cand
    return best


def _is_dynamic_noise_token(t):
    """2026-10(C3/RC3)：单条文字是否为页面变化复核应忽略的动态噪声 token。

    三类(手动扫描，不用 re，同脚本风格)：
      1) 跑马灯：落地页滚动横幅『XX获得YY』(阿伟获得茶吧机/美好人生获得
         置物架)每 2-3 秒变化，曾致 _texts_similar 误判『页面已变化』，
         对无效关闭标记反复重试拖满 150s——含『获得』的 token 一律剔除
         (『恭喜获得奖励』同含获得，剔除只影响复核比对，不影响规则匹配)；
      2) 纯倒计时：形如『29s』『15S』『9s』(数字+s 组合)的 token；
      3) 时间戳样式：『14:32』『14:32:45』(冒号分隔的纯数字段)。
      4) 2026-10(缺口3)：浏览任务倒计时『再逛45秒』『浏览20秒』型(再逛/浏览
         前缀+纯数字+秒结尾)——数字每秒变化致 R3 复核/退出链/R7-DWELL 误判
         『页面已变化』；同理滤『再逛20秒后可得奖励』类(再逛/浏览前缀+数字+秒
         +固定后缀)，剩余文字不变仍可比对。
    """
    s = (t or "").strip()
    if not s:
        return True
    if "获得" in s:
        return True
    sl = s.lower().replace(" ", "")
    if sl and any(ch.isdigit() for ch in sl) \
            and all(ch.isdigit() or ch == "s" for ch in sl):
        return True
    if ":" in sl:
        parts = [p for p in sl.split(":") if p]
        if parts and all(p.isdigit() for p in parts):
            return True
    # 4) 浏览任务倒计时(2026-10 缺口3)：前缀 再逛/浏览 + 纯数字 + 秒
    #    (秒后可带任意固定后缀，如『再逛45秒』『浏览20秒后可得奖励』)，
    #    数字逐秒递增，比对时必须忽略；『浏览20秒获得…』已含获得先行滤除
    for pre in ("再逛", "浏览"):
        if sl.startswith(pre):
            rest = sl[len(pre):]
            if "秒" in rest and rest.split("秒", 1)[0].isdigit():
                return True
    return False


def _strip_dynamic_noise(texts):
    """2026-10(C3/RC3)：剔除动态噪声 token 后返回新列表(_texts_similar 专用)。"""
    return [t for t in (texts or []) if not _is_dynamic_noise_token(t)]


def _texts_similar(a, b, threshold=0.7):
    """Bug3：判断两次 OCR 文字是否基本相同（重合度>=threshold 视为页面未变化）。

    双方均空 => 未变化；仅一方空 => 视为变化（OCR 失败时从宽，不误杀）。
    2026-10(C3/RC3)：比对前先剔除动态噪声 token(_strip_dynamic_noise：
    跑马灯『XX获得YY』/纯倒计时 Ns/时间戳)——落地页横幅每 2-3 秒变化曾致
    误判『页面已变化』，对无效关闭标记反复重试拖满 150s。
    """
    sa = set(t.strip() for t in _strip_dynamic_noise(a) if t and t.strip())
    sb = set(t.strip() for t in _strip_dynamic_noise(b) if t and t.strip())
    if not sa and not sb:
        return True
    if not sa or not sb:
        return False
    return len(sa & sb) / float(len(sa | sb)) >= threshold


def extract_progress(text):
    """从文字中提取形如 (n/m) / （n/m） 的进度，返回 (n,m) 或 None（不用 re）。"""
    if not text:
        return None
    opens = "(（"
    closes = ")）"
    for i, ch in enumerate(text):
        if ch in opens:
            for j in range(i + 1, len(text)):
                if text[j] in closes:
                    inner = text[i + 1:j]
                    if "/" in inner:
                        a, b = inner.split("/", 1)
                        a, b = a.strip(), b.strip()
                        if a.isdigit() and b.isdigit():
                            return (int(a), int(b))
                    break
    return None


# ============================================================
# 六、动作原语（点击/滑动/元素匹配），全部受 --dry-run 约束
# ============================================================
def _tap(x, y):
    """实际执行 tap_screen（dry-run 时仅记录，不点击）。"""
    global _LAST_TAP
    if x is None or y is None:
        logging.warning("坐标为空，跳过点击")
        return False
    x, y = int(x), int(y)
    _LAST_TAP = (x, y)    # 任务1：事件流 tap 字段数据源(决策行可回看最近点击)
    if _DRY_RUN:
        logging.info("[DRY-RUN] 本应 tap_screen(%d,%d)", x, y)
        return True
    mcp_call("tap_screen", {"x": x, "y": y})
    return True


def _tap_coord_reset():
    """2026-10(C3)：归零同坐标连点计数(exit_ad_page/_recover_chain_once 入口、
    run_ad_round 轮首及页面变化后调用)。"""
    global _TAP_COORD_COUNTS
    _TAP_COORD_COUNTS = {}


def _tap_coord_allowed(x, y):
    """2026-10(C3)：该坐标(±TAP_REPEAT_TOLERANCE pt 容差)是否还允许点击。

    同一次 exit/恢复流程内同一坐标至多点 TAP_REPEAT_LIMIT(2) 次——修 RC1
    实测『<X』几何中心 (37,67) 连点 30 次全部无效仍反复重试。
    返回 (allowed, 已点次数)。坐标为 None 时放行(无坐标无从计数)。
    """
    if x is None or y is None:
        return True, 0
    for (rx, ry), cnt in _TAP_COORD_COUNTS.items():
        if (abs(rx - x) <= TAP_REPEAT_TOLERANCE
                and abs(ry - y) <= TAP_REPEAT_TOLERANCE):
            return cnt < TAP_REPEAT_LIMIT, cnt
    return True, 0


def _tap_coord_record(x, y):
    """2026-10(C3)：记录一次坐标点击(±容差内视为同一坐标)。"""
    if x is None or y is None:
        return
    for (rx, ry) in list(_TAP_COORD_COUNTS.keys()):
        if (abs(rx - x) <= TAP_REPEAT_TOLERANCE
                and abs(ry - y) <= TAP_REPEAT_TOLERANCE):
            _TAP_COORD_COUNTS[(rx, ry)] += 1
            return
    _TAP_COORD_COUNTS[(int(x), int(y))] = 1


def _tap_merged_arrow_split(item, rule, texts0, wh=None):
    """2026-10(A5/RC1)：合并 token(箭头+X，rect 宽>32pt)拆分点击，返回页面是否已变化。

    背景：整屏 OCR 把左上角『＜』+『✕』合并成『<X』(rect≈{12,56,50,22})，其
    几何中心 tap(37,67) 落在两图形之间的空隙，连点 30 次全部无效。处理顺序：
      1) 左上局部复扫(_rescan_topleft_close，x_shapes_only)尝试拆出独立
         『×』/『X』——命中且在左上窗口内则直接点其运行时 tap 点；
      2) 拆不开 -> 先点框右端(X 侧，x=rect.x+rect.w*0.85，与实测拆出的
         『×』@(53,67) 位置吻合)；
      3) 复核页面无变化再点框左端(箭头侧，x=rect.x+rect.w*0.15)。
    每次点击间隔 SLEEP_EXIT 并重新 OCR 复核(页面变化立即返回 True)；右端/
    左端坐标由 OCR 运行时 rect 推算(运行时回报衍生，非硬编码/比例坐标，
    受控例外同右上角比例兜底级别)，y 取框纵向中心；每次点击均过同坐标
    连点守卫(C3)。全部无效返回 False，调用方升级下一级手段。
    """
    w, h = (wh if (wh and wh[0] and wh[1]) else screen_wh())
    r = item.get("rect") or {}
    # 1) 左上局部复扫拆分
    split_it = _rescan_topleft_close(texts0, x_shapes_only=True)
    if split_it and not _is_arrow_x_combo(split_it.get("text")) \
            and _in_topleft_window(split_it.get("x"), split_it.get("y"), w, h):
        allowed, _cnt = _tap_coord_allowed(split_it.get("x"), split_it.get("y"))
        if allowed:
            _tap_coord_record(split_it.get("x"), split_it.get("y"))
            _tap(split_it.get("x"), split_it.get("y"))
            log_decision(rule, texts0,
                         "合并体『%s』左上复扫拆出独立『%s』@(%s,%s)，点击"
                         % (item.get("text"), split_it.get("text"),
                            split_it.get("x"), split_it.get("y")), "ocr")
            time.sleep(SLEEP_EXIT)
            if _check_user_pause():   # 任务2：接管暂停则中断拆分流程(不再复核升级)
                return False
            items_chk, _ = ocr_texts()
            if not _texts_similar(texts0, text_list(items_chk)):
                return True
    # 2) 复扫拆不开：点框右端(X 侧) -> 3) 复核无变化再点左端(箭头侧)
    if r.get("x") is None or not (r.get("width") or 0) > TOPLEFT_MERGED_MIN_W:
        log_decision(rule, texts0,
                     "合并体『%s』无可用 rect(宽<=%dpt 或缺失)，放弃拆分"
                     % (item.get("text"), TOPLEFT_MERGED_MIN_W), "ocr")
        return False
    ry = int(r.get("y", 0) + (r.get("height") or 0) / 2.0)
    rx = int(r["x"] + r["width"] * 0.85)
    allowed, cnt = _tap_coord_allowed(rx, ry)
    if not allowed:
        log_decision(rule, texts0,
                     "合并体『%s』右端坐标连点达上限(%d次)，跳过拆分点击"
                     % (item.get("text"), cnt), "见上")
        return False
    _tap_coord_record(rx, ry)
    _tap(rx, ry)
    log_decision(rule, texts0,
                 "合并体『%s』复扫未拆出独立 X，点框右端(X 侧)(%d,%d)"
                 % (item.get("text"), rx, ry), "ocr-rect")
    time.sleep(SLEEP_EXIT)
    if _check_user_pause():   # 任务2：接管暂停则中断拆分流程
        return False
    items_chk, _ = ocr_texts()
    texts_chk = text_list(items_chk)
    if not _texts_similar(texts0, texts_chk):
        return True
    lx = int(r["x"] + r["width"] * 0.15)
    allowed2, _cnt2 = _tap_coord_allowed(lx, ry)
    if not allowed2:
        log_decision(rule, texts0,
                     "合并体『%s』左端坐标连点达上限，放弃左端点击"
                     % item.get("text"), "见上")
        return False
    _tap_coord_record(lx, ry)
    _tap(lx, ry)
    log_decision(rule, texts0,
                 "右端点击后页面无变化，改点框左端(箭头侧)(%d,%d)" % (lx, ry),
                 "ocr-rect")
    time.sleep(SLEEP_EXIT)
    if _check_user_pause():   # 任务2：接管暂停则中断拆分流程
        return False
    items_chk2, _ = ocr_texts()
    return not _texts_similar(texts0, text_list(items_chk2))


def tap_text(items, keyword, exact=False):
    """按 OCR 文字坐标点击。返回 (成功?, item)。坐标来源=ocr。"""
    it = find_text(items, keyword, exact=exact)
    if not it:
        return False, None
    _tap(it.get("x"), it.get("y"))
    return True, it


def swipe_up():
    """上滑浏览手势（按截图尺寸比例计算起止点；手势不是点击，允许比例）。返回 True。"""
    w, h = screen_wh()
    fx, fy = int(RATIO_SWIPE_FROM[0] * w), int(RATIO_SWIPE_FROM[1] * h)
    tx, ty = int(RATIO_SWIPE_TO[0] * w), int(RATIO_SWIPE_TO[1] * h)
    if _DRY_RUN:
        logging.info("[DRY-RUN] 本应 swipe_screen(%d,%d)->(%d,%d)", fx, fy, tx, ty)
        return True
    mcp_call("swipe_screen", {"fromX": fx, "fromY": fy,
                              "toX": tx, "toY": ty, "duration": SWIPE_DURATION})
    return True


def swipe_down_close():
    """R11：下滑手势关闭系统弹层（起点屏上 1/4 -> 终点屏下 3/4，按截图尺寸
    比例计算；手势不是点击，允许比例）。返回 True。"""
    w, h = screen_wh()
    fx, fy = int(RATIO_SWIPE_DOWN_FROM[0] * w), int(RATIO_SWIPE_DOWN_FROM[1] * h)
    tx, ty = int(RATIO_SWIPE_DOWN_TO[0] * w), int(RATIO_SWIPE_DOWN_TO[1] * h)
    if _DRY_RUN:
        logging.info("[DRY-RUN] 本应 swipe_screen(%d,%d)->(%d,%d) 下滑关闭弹层",
                     fx, fy, tx, ty)
        return True
    mcp_call("swipe_screen", {"fromX": fx, "fromY": fy,
                              "toX": tx, "toY": ty, "duration": SWIPE_DURATION})
    return True


def swipe_up_small():
    """Task#22：小幅上滑手势(位移小，露出『赚更多』类入口用，不滑过入口)。

    起止点按截图尺寸比例计算(手势不是点击，允许比例)。返回 True。"""
    w, h = screen_wh()
    fx, fy = int(RATIO_SWIPE_UP_SMALL_FROM[0] * w), int(RATIO_SWIPE_UP_SMALL_FROM[1] * h)
    tx, ty = int(RATIO_SWIPE_UP_SMALL_TO[0] * w), int(RATIO_SWIPE_UP_SMALL_TO[1] * h)
    if _DRY_RUN:
        logging.info("[DRY-RUN] 本应 swipe_screen(%d,%d)->(%d,%d) 小幅上滑",
                     fx, fy, tx, ty)
        return True
    mcp_call("swipe_screen", {"fromX": fx, "fromY": fy,
                              "toX": tx, "toY": ty, "duration": SWIPE_DURATION})
    return True


def swipe_up_half():
    """2026-10(滚动停稳)：半屏上滑手势(滚动扫描步进用；全屏步进 0.47H 会跳过
    两屏间的任务行，且动量滚动易截半行文字)。返回 True。"""
    w, h = screen_wh()
    fx, fy = int(RATIO_SWIPE_HALF_FROM[0] * w), int(RATIO_SWIPE_HALF_FROM[1] * h)
    tx, ty = int(RATIO_SWIPE_HALF_TO[0] * w), int(RATIO_SWIPE_HALF_TO[1] * h)
    if _DRY_RUN:
        logging.info("[DRY-RUN] 本应 swipe_screen(%d,%d)->(%d,%d) 半屏上滑",
                     fx, fy, tx, ty)
        return True
    mcp_call("swipe_screen", {"fromX": fx, "fromY": fy,
                              "toX": tx, "toY": ty, "duration": SWIPE_DURATION})
    return True


def swipe_down_half():
    """2026-10(滚动停稳)：半屏下滑手势(no_task 回滚收尾用，与半屏上滑对称——
    全屏回滚会冲过头越过列表顶部致标题不在屏)。返回 True。"""
    w, h = screen_wh()
    fx, fy = int(RATIO_SWIPE_HALF_DOWN_FROM[0] * w), int(RATIO_SWIPE_HALF_DOWN_FROM[1] * h)
    tx, ty = int(RATIO_SWIPE_HALF_DOWN_TO[0] * w), int(RATIO_SWIPE_HALF_DOWN_TO[1] * h)
    if _DRY_RUN:
        logging.info("[DRY-RUN] 本应 swipe_screen(%d,%d)->(%d,%d) 半屏下滑回滚",
                     fx, fy, tx, ty)
        return True
    mcp_call("swipe_screen", {"fromX": fx, "fromY": fy,
                              "toX": tx, "toY": ty, "duration": SWIPE_DURATION})
    return True


def swipe_ios_back():
    """iOS 系统左边缘右滑返回手势(原生导航栈与 H5 webview 通用逃生手段；
    手势不是点击，允许比例)。v7 实测：拼多多转账陷阱 webview 上 OCR-X/AX/
    下滑全部无效，仅系统返回手势可 pop。返回 True。"""
    w, h = screen_wh()
    fx, fy = int(RATIO_IOS_BACK_FROM[0] * w), int(RATIO_IOS_BACK_FROM[1] * h)
    tx, ty = int(RATIO_IOS_BACK_TO[0] * w), int(RATIO_IOS_BACK_TO[1] * h)
    if _DRY_RUN:
        logging.info("[DRY-RUN] 本应 swipe_screen(%d,%d)->(%d,%d) iOS 左边缘返回",
                     fx, fy, tx, ty)
        return True
    mcp_call("swipe_screen", {"fromX": fx, "fromY": fy,
                              "toX": tx, "toY": ty, "duration": SWIPE_DURATION})
    return True


def tap_element_ax(text, exact=False, index=None):
    """用 tap_element 文字匹配点击（AX 树）。返回 tapped 布尔。坐标来源=ax。

    注意：领取奖励必须 exact=True，否则子串会误中标题『观看视频领取奖励』。
    """
    args = {"text": text}
    if exact:
        args["match"] = "exact"
    if index is not None:
        args["index"] = index
    if _DRY_RUN:
        logging.info("[DRY-RUN] 本应 tap_element(%s, exact=%s, index=%s)",
                     text, exact, index)
        return True
    res = mcp_call("tap_element", args)
    obj = res["texts"][0] if res.get("texts") else res.get("structured")
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except Exception:
            obj = None
    if isinstance(obj, dict):
        return bool(obj.get("tapped"))
    return "__error__" not in res


def ax_elements():
    """get_ui_elements -> AX 元素列表（accessibility 实时快照）。

    按设备端真实响应结构解析（MCPServer.m sanitizeUIElement 白名单字段）：
      payload 含 screen/count/bundleId/elements 等；每元素含
      index / type / text / aliases / clickable / rect / visible_rect / tap，
      其中 type: "control"(有文本可交互) | "element"(无文本)，
      rect/visible_rect 为 {x,y,width,height} 屏幕点坐标，
      tap 为服务端计算的元素中心点 {x,y}（MCPCenterTapPointForElement）。
    返回 [{text, aliases, type, clickable, rect, center, texts_all}]；
    center 取设备回报的 tap 点（缺失时由 visible_rect/rect 中心补算），
    可直接用于 tap_screen —— 属于 AX 语义定位（运行时回报），非硬编码坐标。
    失败/超时返回 []。
    """
    res = mcp_call("get_ui_elements", {"visible_only": True})
    obj = res["texts"][0] if res.get("texts") else res.get("structured")
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except Exception:
            obj = None
    if not isinstance(obj, dict) or obj.get("ok") is False:
        err = obj.get("error") if isinstance(obj, dict) \
            else (res.get("__error__") or "无有效响应")
        logging.warning("get_ui_elements 失败: %s", err)
        return []
    out = []
    for el in obj.get("elements") or []:
        if not isinstance(el, dict):
            continue
        tap = el.get("tap") or {}
        cx, cy = tap.get("x"), tap.get("y")
        if cx is None or cy is None:
            r = el.get("visible_rect") or el.get("rect") or {}
            if r.get("width") and r.get("height"):
                cx = r.get("x", 0) + r["width"] / 2.0
                cy = r.get("y", 0) + r["height"] / 2.0
        aliases = [a for a in (el.get("aliases") or [])
                   if isinstance(a, str) and a]
        main_text = (el.get("text") or "").strip()
        texts_all = ([main_text] + aliases) if main_text else list(aliases)
        out.append({
            "text": main_text,
            "aliases": aliases,
            "type": el.get("type") or "",
            "clickable": bool(el.get("clickable")),
            "rect": el.get("rect") or {},
            "center": (cx, cy),
            "texts_all": texts_all,
        })
    return out


def ax_find(keywords):
    """在 AX 树里按控件名找按钮（返回/关闭类图标按钮），返回 (element, matched)。

    element 为 ax_elements() 项，matched 为命中的显示文本；找不到返回 (None, None)。
    匹配优先级：对每个关键词，先文本精确相等（忽略大小写），再子串包含。
    只匹配设备 AX 树运行时回报的文本（text/aliases），无任何坐标逻辑。
    2026-10(C4/RC4 修)：单字符关键词只允许精确匹配、禁止子串匹配——
    EXIT_AX_CLOSE_KEYS 里的 "X" 曾以子串命中商品标题『iPhone17 ProMax
    只要活动价！』被反复误点，还触发过跳转 App Store 的危险副作用；
    多字符关键词保持原有先精确后子串行为。
    """
    els = ax_elements()
    if not els:
        return None, None
    lowered = [k.lower() for k in keywords]
    for exact in (True, False):
        for kw in lowered:
            if not exact and len(kw) <= 1:
                continue    # 单字符禁止子串匹配(RC4："X" 不得命中 ProMax 标题)
            for el in els:
                for t in el["texts_all"]:
                    tl = t.lower()
                    if (tl == kw) if exact else (kw in tl):
                        return el, t
    return None, None


def tap_ax_center(el):
    """点击 AX 元素的运行时中心点（设备回报，坐标来源=ax）。返回是否点击。"""
    if not el:
        return False
    cx, cy = el.get("center") or (None, None)
    if cx is None or cy is None:
        logging.warning("AX 元素『%s』无可点击中心点，跳过", el.get("text") or "?")
        return False
    _tap(cx, cy)
    return True


def frontmost():
    """get_frontmost_app -> (bundleId, name)。texts[0] 含 bundleId,name。"""
    res = mcp_call("get_frontmost_app")
    obj = res["texts"][0] if res.get("texts") else res.get("structured")
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except Exception:
            obj = None
    if isinstance(obj, dict):
        return obj.get("bundleId", "") or "", obj.get("name", "") or ""
    return "", ""


def nav_tap(text):
    """导航点击：优先 tap_element(ax)，失败回退 OCR 坐标。"""
    if tap_element_ax(text):
        log_decision("NAV", [text], "tap_element '%s'" % text, "ax")
        time.sleep(SLEEP_NAV)
        return True
    items, _ = ocr_texts()
    ok, it = tap_text(items, text)
    if ok:
        log_decision("NAV", text_list(items), "OCR 点 '%s' @(%s,%s)"
                     % (text, it["x"], it["y"]), "ocr")
        time.sleep(SLEEP_NAV)
        return True
    logging.warning("导航未找到 '%s'", text)
    return False


# ============================================================
# 七、导航与任务列表
# ============================================================
def ensure_awake():
    """检测设备屏幕是否可读；若锁屏/熄屏则唤醒重试。

    不可读判定：frontmost() 的 bundleId 为 springboard，或首帧 OCR 文字为空。
    唤醒方式（Bug5 修复，两级）：
      1) wake_and_home(sequence=auto) 点亮屏幕——熄屏时 launch_app 无法亮屏，
         必须先用服务端唤醒类工具（MCPServer.m L2630-2640 定义，参数
         sequence=auto/power_then_home/home_twice 默认 auto；锁屏守卫白名单
         L594-628 允许锁屏调用）；
      2) launch_app 闲鱼把目标 App 拉到前台。
    每次重试均写 log_decision（动作=唤醒重试）；dry-run 下仅记录不执行。
    返回 (awake, items)：awake=True 表示屏幕可读；items 为最后一次 OCR 结果。
    """
    items = []
    for attempt in range(WAKE_MAX_RETRY + 1):
        bundle, name = frontmost()
        items, _ = ocr_texts()
        texts = text_list(items)
        locked = (bundle == BUNDLE_SPRINGBOARD) or (not texts)
        if not locked:
            log_decision("AWAKE", texts,
                         "屏幕可读(前台=%s)，无需唤醒" % (name or bundle or "?"), "ax")
            return True, items
        if attempt >= WAKE_MAX_RETRY:
            log_decision("AWAKE", texts,
                         "唤醒重试耗尽(前台=%s,文字=%s)，屏幕仍不可读"
                         % (name or bundle or "?", "空" if not texts else "有"), "ax")
            return False, items
        log_decision("WAKE-RETRY", texts,
                     "动作=唤醒重试(第%d/%d次)：前台=%s,文字=%s => wake_and_home(auto) 点亮屏幕"
                     " + launch_app %s，等 %d 秒后重新截图+OCR"
                     % (attempt + 1, WAKE_MAX_RETRY, name or bundle or "?",
                        "空" if not texts else "有", BUNDLE_XIANYU, SLEEP_WAKE), "ax")
        if not _DRY_RUN:
            wake_res = mcp_call("wake_and_home", {"sequence": "auto"})
            if "__error__" in wake_res:
                logging.warning("wake_and_home 失败(%s)，退回仅 launch_app 唤醒",
                                wake_res["__error__"])
            mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
        time.sleep(SLEEP_WAKE)
    return False, items


def ensure_xianyu():
    """启动闲鱼到前台；先检测屏幕是否可读(锁屏/熄屏则唤醒重试)。

    Bug#1 修复：launch 后必须校验 frontmost 确含 fleamarket——前台可能是
    微信等其他 App，仅「屏幕可读」不代表闲鱼在前台。
    Task#20 修复(A2)：校验失败后的 launch+复核放宽为最多 LAUNCH_VERIFY_MAX(3)
    次、每次等 SLEEP_LAUNCH_VERIFY(6) 秒(原 3 秒×2 次——v4 实测前台=
    App Store 时闲鱼冷启动约 8 秒，被过早判 not_foreground 致单次
    nav_failed exit 2)；耗尽仍非闲鱼才返回 'not_foreground'，由
    goto_task_list 的 NAV_RETRY_ROUNDS 下一轮恢复重试，不再单次判死。
    每轮复核均记 NAV-LAUNCH-RETRY 决策日志(A3)。

    返回三态：
      'ok'                —— 前台已确认为闲鱼
      'screen_unreadable' —— 屏幕不可读(锁屏/熄屏且唤醒失败)
      'not_foreground'    —— 屏幕可读但闲鱼未被拉到前台(复核已耗尽)
    """
    awake, _ = ensure_awake()
    if not awake:
        return "screen_unreadable"
    logging.info("launch_app 闲鱼 (%s)", BUNDLE_XIANYU)
    if not _DRY_RUN:
        mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
    time.sleep(SLEEP_LAUNCH)
    bundle, name = frontmost()
    if not bundle or "fleamarket" in bundle:
        return "ok"
    # Task#20(A2/A3)：最多 LAUNCH_VERIFY_MAX 次 launch+等待复核
    for retry in range(1, LAUNCH_VERIFY_MAX + 1):
        log_decision("NAV-LAUNCH-RETRY", [bundle, name],
                     "前台非闲鱼(%s=%s)，第%d/%d次 launch 闲鱼并等 %d 秒复核"
                     % (bundle, name or "?", retry, LAUNCH_VERIFY_MAX,
                        SLEEP_LAUNCH_VERIFY), "ax")
        if not _DRY_RUN:
            mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
        time.sleep(SLEEP_LAUNCH_VERIFY)
        bundle, name = frontmost()
        if not bundle or "fleamarket" in bundle:
            log_decision("NAV-LAUNCH-RETRY", [bundle, name],
                         "第%d/%d次复核通过：前台已为闲鱼(%s)"
                         % (retry, LAUNCH_VERIFY_MAX, bundle or "?"), "ax")
            return "ok"
    log_decision("NAV-LAUNCH-RETRY", [bundle, name],
                 "复核 %d 次耗尽：前台仍非闲鱼(%s=%s) -> not_foreground，"
                 "交由 goto_task_list 下一轮重试(不单次判 nav_failed)"
                 % (LAUNCH_VERIFY_MAX, bundle, name or "?"), "ax")
    return "not_foreground"


def at_task_list(items):
    """判定是否已在任务列表（Bug1 加严，修 LIST 误报）。

    1) 屏幕含广告反证标记(跳过/限时领取/再逛/恭喜/去体验) => 一定不是任务列表
       （修 14:32:46 实测『29s|跳过 恭喜获得奖励』广告页被误判回列表）；
    2) 否则需含『累积任务奖励』或命中 >=2 个视频任务标题关键词；
    3) .242 型游戏页内嵌任务：游戏页特征 + 可见任务按钮(去完成/领取奖励)
       => 该页本身就是可操作任务页，直接认定。"""
    texts = text_list(items)
    if any(b in t for t in texts for b in AD_LIST_BLOCKERS):
        return False
    if any(LIST_MARKER in t for t in texts):
        return True
    hits = sum(1 for k in VIDEO_TASK_KEYS if any(k in t for t in texts))
    if hits >= 2:
        return True
    # 2026-10(新版任务页)：闲鱼币游戏棋盘任务页判据。与旧游戏页区分：旧
    # .242 游戏页(圈数挑战)可能共享『前进获得闲鱼币』标题但无任务行按钮，
    # 故标题不单独判(否则游戏页被误当任务页终点)；BLOCKERS 反证仍最优先，
    # 广告页混入棋盘 token 也不会误判。三组合：
    #   a) 棋盘标题 + 同屏任一独立『去完成』token(任务行存在)；
    #   b) 『提醒签到收益』开关与独立 token『签到』同屏(开关棋盘页独有)；
    #   c) 同屏 >=3 个『去完成』token 且含『闲鱼币』/『收益+10%』之一。
    ntexts = [_norm_ws(t) for t in texts]
    go_cnt = sum(1 for t in ntexts if t == "去完成")
    if go_cnt >= 1 and any(BOARD_TITLE_MARKER in t for t in ntexts):
        return True
    if (any(BOARD_SIGNIN_MARKER in t for t in ntexts)
            and any(t == BOARD_SIGNIN_BTN for t in ntexts)):
        return True
    if go_cnt >= 3 and any(("闲鱼币" in t) or (BOARD_GAIN_MARKER in t)
                           for t in ntexts):
        return True
    # 2026-10(滚动停稳修复)：d) 同屏 >=2 个『去完成』token——棋盘页滚到下方
    #    标题不在屏时，凭任务行按钮也认定为任务页(修 no_task 回滚后 FINAL
    #    终态校验 at_task_list=False 误 exit)。BLOCKERS 广告反证已在最前
    #    拦截，广告页混入『去完成』不会误判。
    if go_cnt >= 2:
        return True
    # e) 存在视频任务行(『去完成』按钮锚+同行 token 拼接串含视频关键词)——
    #    拆词形态下逐 token 判据 hits>=2 落空时的兜底。
    if _video_row_in(items):
        return True
    # .242 型：游戏页内嵌任务按钮（无独立『赚更多』列表页）
    if _game_page_in(texts):
        has_btn = any(t.strip() in GO_BUTTON_TEXTS for t in texts) or \
                  any(t.strip() == CLAIM_BUTTON_TEXT for t in texts)
        if has_btn and hits >= 1:
            return True
    return False


_NAV_RECOVER_NOCHANGE = 0  # 2026-10(缺口1)：AX 点击后页面无变化累计(跨调用，NAV 入口归零)


def _recover_from_subpage(texts):
    """『我的』导航失败时的子页降级（Bug3 修复）。

    起点是闲鱼币棋盘页等无底栏子页时点不到『我的』，按序降级：
      1) AX 树找返回/关闭类控件 -> 其运行时中心点点击(前接连点守卫)；
      2) 点击后用 _texts_similar+_strip_dynamic_noise 复核页面是否变化：
         同一路径"页面无变化"累计 NAV_RECOVER_NOCHANGE_LIMIT(2) 次 ->
         升级走 exit_ad_page(左上拆分/R-RESUME/右上左上复扫链参与，
         记 NAV-RECOVER-ESCALATE；修 2026-10 真机实测拼多多『温馨提示』
         弹窗『｜跳过』连点 9 次无效、三轮 NAV 全灭 nav_failed)；
      3) 同坐标第 3 次点击被连点守卫拒绝(_tap_coord_allowed，goto_
         task_list 入口 _tap_coord_reset 归零) -> 同样升级 exit_ad_page；
      4) 无控件 -> exit_ad_page() 降级（兜底 recover_to_xianyu 非杀恢复）。
    每步均 log_decision；降级后由调用方重试『我的』导航。
    Task#22(要求3)：当前屏为游戏页/任务列表特征时不走 exit_ad_page
    (那是给广告/详情页的，v6 实测在游戏页上乱滑)，直接返回交重试
    循环按页型分派。
    返回 True=已执行恢复动作；False=未执行(页型不符)或 Task#21(B2)
    非杀恢复失败(页面连续无变化)。
    """
    global _NAV_RECOVER_NOCHANGE
    # ---- Task#22(要求3)：游戏页/任务列表不得走 exit_ad_page 下滑恢复 ----
    if _game_page_in(texts) or any(LIST_MARKER in t for t in texts):
        log_decision("NAV-RECOVER", texts,
                     "当前屏为游戏页/任务列表特征 -> 不走 exit_ad_page 下滑恢复"
                     "(仅适用广告/详情页)，交重试循环按页型分派", "ocr")
        return False

    def _escalate(items_now, why):
        """2026-10(缺口1)：升级走 exit_ad_page(记 NAV-RECOVER-ESCALATE)。"""
        global _NAV_RECOVER_NOCHANGE
        _NAV_RECOVER_NOCHANGE = 0
        log_decision("NAV-RECOVER-ESCALATE", texts,
                     "%s -> 升级走 exit_ad_page(左上拆分/R-RESUME/右上左上复扫链参与)"
                     % why, "recover")
        r = exit_ad_page(items_now, prefer_close=False)
        time.sleep(SLEEP_NAV)
        if r == "user_interrupted":
            return False   # H1：用户接管中断(调用方经 _USER_INTERRUPT 区分)
        return r != "recover:failed"

    el, matched = ax_find(EXIT_AX_BACK_KEYS)
    if el:
        cx, cy = el.get("center") or (None, None)
        allowed, cnt = _tap_coord_allowed(cx, cy)
        if not allowed:
            # 2026-10(缺口1)：同坐标已点满 TAP_REPEAT_LIMIT(2) 次仍要求点击
            # -> 连点守卫拒绝，升级 exit_ad_page
            items, _ = ocr_texts()
            return _escalate(items, "AX 控件『%s』同坐标第 %d 次点击被守卫拒绝"
                             % (matched, cnt + 1))
        tap_ax_center(el)
        _tap_coord_record(cx, cy)
        log_decision("NAV-RECOVER", texts,
                     "AX 控件『%s』(type=%s) 中心点点击，退出子页后重试『我的』导航"
                     % (matched, el.get("type")), "ax")
        time.sleep(SLEEP_NAV)
        # 2026-10(缺口1)：点击后复核页面是否变化(先 _strip_dynamic_noise
        # 滤跑马灯/倒计时噪声再 _texts_similar)；同一路径无变化累计 2 次
        # -> 升级 exit_ad_page，防 AX 命中无效控件(如『｜跳过』)死循环
        items2, _ = ocr_texts()
        texts2 = text_list(items2)
        if _texts_similar(_strip_dynamic_noise(texts), _strip_dynamic_noise(texts2)):
            _NAV_RECOVER_NOCHANGE += 1
            if _NAV_RECOVER_NOCHANGE >= NAV_RECOVER_NOCHANGE_LIMIT:
                return _escalate(items2, "AX 控件『%s』连续 %d 次点击后页面均无变化"
                                 % (matched, _NAV_RECOVER_NOCHANGE))
            log_decision("NAV-RECOVER", texts,
                         "AX 点击后页面无变化(第 %d/%d 次) -> 继续重试『我的』导航"
                         % (_NAV_RECOVER_NOCHANGE, NAV_RECOVER_NOCHANGE_LIMIT), "ocr")
            return True
        _NAV_RECOVER_NOCHANGE = 0      # 页面已变化：无变化计数归零
        return True
    log_decision("NAV-RECOVER", texts,
                 "AX 无返回/关闭控件 -> exit_ad_page 降级(含非杀恢复)", "见上")
    items, _ = ocr_texts()
    r = exit_ad_page(items, prefer_close=False)
    time.sleep(SLEEP_NAV)
    # Task#21(B2)：恢复失败(页面连续无变化)时返回 False，调用方停止重试；
    # H1：用户接管中断也返回 False(调用方经 _USER_INTERRUPT 区分)
    if r == "user_interrupted":
        return False
    return r != "recover:failed"


def _goto_mine_tab():
    """点底部『我的』标签并校验落点（Bug#1 修复：导航每步都要验证）。

    点击来源（去坐标化）：
      (a) tap_element exact『我的』（AX 树）；
      (b) 失败则 OCR 找『我的』，但限定底部标签栏 y > NAV_TAB_BAR_MIN_Y_RATIO*H。
    点完校验落点出现 MINE_PAGE_MARKERS 任一；失败重试，共 NAV_MAX_RETRY 次。
    Bug3 修复：每次失败（点不到或落点不对）先走 _recover_from_subpage 降级
    （AX 返回/关闭 -> exit_ad_page 含非杀恢复）再重试，修 14:26 实测
    棋盘页起点 3 次重试全败 -> nav_failed。
    Task#22 修复：返回值改为四态字符串——'ok'(已进『我的』页) /
    'list'(已在任务列表) / 'game_page'(当前为游戏页，无底栏，应交回上层
    直连『赚更多』) / 'failed'(重试耗尽)。每轮先判页型：游戏页/列表页
    绝不走 _recover_from_subpage——其下滑动作会把游戏页棋盘滚走，导致
    『赚更多』入口移出屏幕(v6 实测 23:26:29-48 三次下滑后找不到入口
    -> nav_failed exit 2)。
    """
    for attempt in range(NAV_MAX_RETRY + 1):
        # Task#22：每轮先判页型——已在列表/游戏页时不该在此找『我的』
        pre_items, _ = ocr_texts()
        pre_texts = text_list(pre_items)
        if at_task_list(pre_items):
            log_decision("NAV-MINE", pre_texts,
                         "已在任务列表，无需『我的』导航", "ocr")
            return "list"
        if _game_page_in(pre_texts):
            log_decision("NAV-MINE", pre_texts,
                         "当前为游戏页(无底栏)，交回上层直连『赚更多』(第%d次)"
                         % (attempt + 1), "ocr")
            return "game_page"
        clicked = False
        if tap_element_ax("我的", exact=True):
            clicked = True
            log_decision("NAV", ["我的"], "tap_element exact『我的』", "ax")
        else:
            items, wh = ocr_texts()
            h = wh[1] if (wh and wh[1]) else screen_wh()[1]
            hit = None
            for it in items:
                y = it.get("y")
                if "我的" in (it.get("text") or "") and h and y is not None \
                        and y > NAV_TAB_BAR_MIN_Y_RATIO * h:
                    hit = it
                    break
            if hit:
                _tap(hit.get("x"), hit.get("y"))
                clicked = True
                log_decision("NAV", text_list(items),
                             "OCR 底部标签栏(y>%.2fH)点『我的』@(%s,%s)"
                             % (NAV_TAB_BAR_MIN_Y_RATIO, hit.get("x"), hit.get("y")), "ocr")
            else:
                log_decision("NAV", text_list(items),
                             "『我的』未命中(tap_element+底部OCR 均失败, 第%d次)"
                             % (attempt + 1), "ax")
        if not clicked:
            # Bug3：无底栏子页点不到『我的』，先降级退出子页再重试，避免 3 次空转全败
            # (v6 实测：恢复决策屏幕文字为空无法判断页型，改为带当前 OCR 文字)
            rec_items, _ = ocr_texts()
            rec_texts = text_list(rec_items)
            # Task#22：恢复动作可能已把页面带到游戏页/列表——立即交回上层，
            # 不再在游戏页上做子页恢复(下滑会滚走『赚更多』入口)
            if at_task_list(rec_items):
                log_decision("NAV-MINE", rec_texts,
                             "『我的』未命中但已在任务列表，交回上层确认", "ocr")
                return "list"
            if _game_page_in(rec_texts):
                log_decision("NAV-MINE", rec_texts,
                             "『我的』未命中且当前为游戏页 -> 不做子页恢复，"
                             "交回上层直连『赚更多』", "ocr")
                return "game_page"
            _recover_from_subpage(rec_texts)
            continue
        time.sleep(SLEEP_NAV)
        items, _ = ocr_texts()
        texts = text_list(items)
        if not texts:
            log_decision("NAV", [], "点『我的』后 OCR 为空(屏幕不可读, 第%d次)"
                         % (attempt + 1), "ocr")
            continue
        marker = next((m for m in MINE_PAGE_MARKERS
                       if any(m in t for t in texts)), None)
        if marker:
            log_decision("NAV", texts, "『我的』落点校验通过(命中『%s』)" % marker, "ocr")
            return "ok"
        log_decision("NAV", texts, "点『我的』后落点校验失败(第%d次)" % (attempt + 1), "ocr")
        # Task#22：落点若已是列表/游戏页，交回上层分派而非子页恢复
        if at_task_list(items):
            return "list"
        if _game_page_in(texts):
            return "game_page"
        # Bug3：落点不对（停在其他子页/弹窗），降级退出后再重试
        _recover_from_subpage(texts)
    log_decision("NAV", [], "『我的』导航重试耗尽", "ocr")
    return "failed"


def dismiss_nav_popup(items=None):
    """导航途中干扰弹窗处理（Bug2 修复）。

    遇『限时惊喜/每日首次登录/立刻前进』类弹窗（其 ✕ 常无 AX label）：
      1) OCR 找关闭控件(✕/×/关闭/跳过/我知道了，另支持 exact『X』) -> 运行时点位点击；
      2) AX 树找关闭类控件 -> 中心点点击；
      3) 均无 -> exit_ad_page() 降级（含非杀恢复）。
    返回 'no_popup'(无弹窗特征) / 'dismissed'(已执行关闭动作)。
    """
    if items is None:
        items, _ = ocr_texts()
    texts = text_list(items)
    popup = next((k for k in NAV_POPUP_KEYS if any(k in t for t in texts)), None)
    if not popup:
        return "no_popup"
    close = find_text(items, *NAV_POPUP_CLOSE_TEXTS) or find_text(items, "X", exact=True)
    if close:
        _tap(close.get("x"), close.get("y"))
        log_decision("NAV-POPUP", texts,
                     "弹窗『%s』-> 点 OCR 关闭控件『%s』@(%s,%s)"
                     % (popup, close.get("text"), close.get("x"), close.get("y")), "ocr")
        time.sleep(SLEEP_EXIT)
        return "dismissed"
    el, matched = ax_find(EXIT_AX_CLOSE_KEYS)
    if el:
        tap_ax_center(el)
        log_decision("NAV-POPUP", texts,
                     "弹窗『%s』-> AX 控件『%s』中心点点击" % (popup, matched), "ax")
        time.sleep(SLEEP_EXIT)
        return "dismissed"
    r = exit_ad_page(items, prefer_close=True)
    if r == "recover:failed":
        # Task#21(B2)：非杀恢复失败(页面连续无变化)，不再假报已关闭
        log_decision("NAV-POPUP", texts,
                     "弹窗『%s』OCR/AX 均无关闭控件且 exit_ad_page 非杀恢复失败" % popup,
                     "recover")
        return "no_popup"
    log_decision("NAV-POPUP", texts,
                 "弹窗『%s』OCR/AX 均无关闭控件 -> exit_ad_page 降级" % popup, "见上")
    time.sleep(SLEEP_EXIT)
    return "dismissed"


def _verify_task_list():
    """第六次实测修复3：NAV-VERIFY 落点校验（弹窗/赚更多点击后的统一出口）。

    点活动弹窗『做任务领奖励』或『赚更多』后必须校验落点：落在非列表页
    (如任务详情页)不当作终点，返回 'nav_failed' 交由 goto_task_list 重试
    循环恢复（退出详情页后重点『赚更多』），不得把详情页当终点。
    返回 'confirmed' / 'nav_failed' / 'screen_unreadable'。
    """
    items, _ = ocr_texts()
    # Bug2：进入后若仍有干扰弹窗，先关闭再校验任务列表
    if dismiss_nav_popup(items) == "dismissed":
        time.sleep(SLEEP_NAV)
        items, _ = ocr_texts()
    if not items:
        log_decision("NAV-VERIFY", [], "验证时 OCR 为空，屏幕不可读", "ocr")
        return "screen_unreadable"
    texts = text_list(items)
    confirmed = at_task_list(items)
    log_decision("NAV-VERIFY", texts,
                 "任务列表校验=%s" % ("通过" if confirmed else "未确认"), "ocr")
    if confirmed:
        return "confirmed"
    log_decision("NAV-VERIFY", texts,
                 "落在非列表页(%s)，不作终点交重试循环恢复"
                 % ("任务详情/广告页" if _is_task_detail_page(texts) else "其他页面"),
                 "ocr")
    return "nav_failed"


def _earn_more_direct(items, texts, attempt, where):
    """Task#22(要求2)：游戏页/闲鱼币页直连『赚更多』，带点击复核+重试。

    v6 实测缺陷：点『赚更多』后页面未变(H5 点击未生效)仍直接 VERIFY 判
    失败；下一轮页面滑动后 OCR 丢失『赚更多』-> nav_failed exit 2。流程：
      1) nav_tap 点『赚更多』(tap_element 文字匹配 -> OCR 运行时点位，合规)；
         未命中 -> swipe_up_small 小幅上滑(手势按比例合规)露出入口后重找，
         最多 EARN_MORE_SWIPE_MAX(2) 次(决策 NAV-EARN-SWIPE)；
      2) 点击后等 EARN_MORE_VERIFY_SLEEP(2) 秒重新 OCR 复核：
         含 LIST_MARKER(累积任务奖励) 或 at_task_list -> confirmed
         (决策 NAV-EARN-OK)；屏文与点击前相似(_texts_similar 0.7，点击
         未生效) -> 再点一次，最多 EARN_MORE_CLICK_MAX(2) 次
         (决策 NAV-EARN-RETRY)；页面已变化但未确认列表 -> nav_failed
         交重试循环按页型分派；复核 OCR 为空 -> screen_unreadable。
    返回 'confirmed' / 'nav_failed' / 'screen_unreadable'。where 仅用于日志。
    """
    clicks = 0
    cur_items, cur_texts = items, texts
    while True:
        # ---- 找『赚更多』：找不到则小幅上滑露出后重找(最多 2 次) ----
        swipes = 0
        while not nav_tap(EARN_MORE_TEXT):
            if swipes >= EARN_MORE_SWIPE_MAX:
                log_decision("NAV-EARN-SWIPE", cur_texts,
                             "『赚更多』未命中且已上滑露出 %d 次仍未找到(%s, 第%d次尝试)"
                             " -> nav_failed" % (swipes, where, attempt), "ocr")
                return "nav_failed"
            swipes += 1
            swipe_up_small()
            log_decision("NAV-EARN-SWIPE", cur_texts,
                         "『赚更多』未命中 -> 小幅上滑露出入口后重找(第%d/%d次, %s)"
                         % (swipes, EARN_MORE_SWIPE_MAX, where), "ratio-swipe")
            time.sleep(SLEEP_NAV)
            cur_items, _ = ocr_texts()
            cur_texts = text_list(cur_items)
        clicks += 1
        # ---- 点击复核：等 2 秒重新 OCR 判落点/点击是否生效 ----
        time.sleep(EARN_MORE_VERIFY_SLEEP)
        chk_items, _ = ocr_texts()
        chk_texts = text_list(chk_items)
        if not chk_items:
            log_decision("NAV-EARN-RETRY", [],
                         "点『赚更多』后 OCR 为空，屏幕不可读(%s)" % where, "ocr")
            return "screen_unreadable"
        if any(LIST_MARKER in t for t in chk_texts) or at_task_list(chk_items):
            log_decision("NAV-EARN-OK", chk_texts,
                         "『赚更多』点击后已见任务列表特征(第%d次点击, %s)"
                         " -> confirmed" % (clicks, where), "ocr")
            return "confirmed"
        if _texts_similar(cur_texts, chk_texts):
            if clicks < EARN_MORE_CLICK_MAX:
                log_decision("NAV-EARN-RETRY", chk_texts,
                             "『赚更多』点击未生效(页面与点击前相似) -> 再点一次"
                             "(第%d/%d次, %s)" % (clicks + 1, EARN_MORE_CLICK_MAX,
                                                    where), "ocr")
                cur_texts = chk_texts
                continue
            log_decision("NAV-EARN-RETRY", chk_texts,
                         "『赚更多』连续 %d 次点击均未生效(%s, 第%d次尝试)"
                         " -> nav_failed 交重试循环" % (clicks, where, attempt), "ocr")
            return "nav_failed"
        # 页面已变化但未确认列表 -> 交 _verify_task_list 统一校验落点
        log_decision("NAV-EARN-RETRY", chk_texts,
                     "『赚更多』点击后页面已变化但未确认列表(%s) -> 走 NAV-VERIFY"
                     " 统一校验落点" % where, "ocr")
        return _verify_task_list()


def _leave_confirm_in(texts):
    """R12：检测离开确认弹窗『确认要离开吗？/放弃奖励离开+抓住奖励机会』。"""
    return any(LEAVE_CONFIRM_MARK in t for t in texts) or (
        any(LEAVE_CONFIRM_KEEP in t for t in texts)
        and any(LEAVE_CONFIRM_ABANDON in t for t in texts))


def _is_banner_speedup_text(text):
    """『N秒更快拿奖』(如 15秒更快拿奖/10秒更快拿奖)是顶部横幅描述文案，
    不是红按钮——红按钮文本为『我要更快拿奖』。判定：『更快拿奖』紧邻前一
    字符是『秒』或数字(去空格后；横幅 OCR 形如 15秒更快拿奖/15 秒更快拿奖)。"""
    t = (text or "").replace(" ", "").replace("　", "")
    idx = t.find("更快拿奖")
    if idx <= 0:
        return False
    prev = t[idx - 1]
    return prev == "秒" or prev.isdigit()


def _pick_redbtn_token(items):
    """R3/R12 红按钮 token 选择(2026-10 实测修复)：浏览广告页同时存在顶部
    横幅『15秒更快拿奖』(描述文案，点了无反应)与底部红按钮『我要更快拿奖』
    (真按钮)。旧 find_text 子串顺序匹配恒先命中横幅 -> 点横幅无变化 ->
    r3_nochange 误计 2 次整轮禁用 R3 -> R7 干等 30 秒(实测 12:18 轮日志)。
    选择优先级：
      1) 去空格后文本恰为『我要更快拿奖』(真按钮)；
      2) 含『我要』且非横幅形态的变体(OCR 断字容错)；
      3) 非横幅形态候选中选 y 最大者(红按钮在页面底部；同时覆盖历史
         『10秒更快拿奖』按钮 OCR 形态——横幅在顶部 y 小不会抢中)；
      4) 候选全为横幅形态(屏上无真按钮)时退回 y 最大者(保持旧行为，
         由 R3-GUARD nochange 守卫兜底)。
    找不到任何含『更快拿奖』的 token 返回 None。"""
    cands = []
    for it in items or []:
        t = (it.get("text") or "").replace(" ", "").replace("　", "")
        if t and "更快拿奖" in t:
            cands.append(it)
    if not cands:
        return None

    def _norm(it):
        return (it.get("text") or "").replace(" ", "").replace("　", "")

    exact = [it for it in cands if _norm(it) == "我要更快拿奖"]
    if exact:
        return exact[0]
    mine = [it for it in cands
            if "我要" in _norm(it) and not _is_banner_speedup_text(it.get("text"))]
    if mine:
        return mine[0]
    nobanner = [it for it in cands if not _is_banner_speedup_text(it.get("text"))]
    pool = nobanner if nobanner else cands
    return max(pool, key=lambda it: (it.get("y") or 0))


def _r12_click_speedup(context):
    """R12 用户规则：点『抓住奖励机会』留下后，奖励倒计时并未启动，须再点
    红按钮『我要更快拿奖』倒计时才走(token 选择见 _pick_redbtn_token：
    同屏顶部横幅『15秒更快拿奖』是描述文案，不得误点——2026-10 实测修复)。
    重新 OCR 一次，命中则点击；未命中不阻塞(后续广告轮 R3/R7 兜底)。"""
    try:
        items_s, _ = ocr_texts()
    except Exception as exc:
        logging.warning("[R12] 加速按钮复核 OCR 异常: %s", exc)
        return False
    texts_s = text_list(items_s)
    # 2026-10 实测修复：按钮优先(_pick_redbtn_token)——旧 find_text(exact)
    # 失败后子串 next() 会点顶部横幅『15秒更快拿奖』而非红按钮
    sp_it = _pick_redbtn_token(items_s)
    if sp_it:
        _tap(sp_it.get("x"), sp_it.get("y"))
        log_decision("R12", texts_s,
                     "[%s] 抓住奖励机会后 -> 点『%s』启动奖励倒计时"
                     % (context, sp_it.get("text")), "ocr")
        time.sleep(SLEEP_EXIT)
        return True
    log_decision("R12", texts_s,
                 "[%s] 抓住奖励机会后未见『%s』加速按钮(交给广告轮兜底)"
                 % (context, LEAVE_CONFIRM_SPEEDUP), "ocr")
    return False


def _handle_leave_confirm(items, texts, context):
    """R12(用户规则，导航/广告轮共用)：离开确认弹窗 -> 点『抓住奖励机会』
    留下等奖励发放(停留 <= LEAVE_CONFIRM_MAX 次)；超出点『放弃奖励离开』
    安全离开(无按钮则 iOS 左边缘返回)。返回 'kept'/'abandoned'/None(无弹窗)。
    计数用全局 _R12_KEEPS(调用方入口归零)。"""
    global _R12_KEEPS
    if not _leave_confirm_in(texts):
        return None
    if _R12_KEEPS < LEAVE_CONFIRM_MAX:
        keep_it = find_text(items, LEAVE_CONFIRM_KEEP)
        if keep_it is None:
            keep_it = next((it for it in items
                            if LEAVE_CONFIRM_KEEP in (it.get("text") or "")), None)
        if keep_it:
            _R12_KEEPS += 1
            _tap(keep_it.get("x"), keep_it.get("y"))
            log_decision("R12", texts,
                         "[%s] 离开确认弹窗 -> 点『%s』留下等奖励发放(第%d/%d次停留)"
                         % (context, LEAVE_CONFIRM_KEEP, _R12_KEEPS,
                            LEAVE_CONFIRM_MAX), "ocr")
            time.sleep(SLEEP_EXIT)
            # ---- 用户规则：点『抓住奖励机会』后奖励倒计时并未启动，须再点
            #      『我要更快拿奖』倒计时才走 ----
            _r12_click_speedup(context)
            return "kept"
    ab_it = find_text(items, LEAVE_CONFIRM_ABANDON)
    if ab_it is None:
        ab_it = next((it for it in items
                      if LEAVE_CONFIRM_ABANDON in (it.get("text") or "")), None)
    if ab_it:
        _tap(ab_it.get("x"), ab_it.get("y"))
        log_decision("R12", texts,
                     "[%s] 停留%d次仍弹离开确认(奖励未发放) -> 点『%s』安全离开"
                     % (context, _R12_KEEPS, LEAVE_CONFIRM_ABANDON), "ocr")
    else:
        swipe_ios_back()
        log_decision("R12", texts,
                     "[%s] 停留%d次仍弹离开确认且无『%s』 -> iOS 左边缘返回脱困"
                     % (context, _R12_KEEPS, LEAVE_CONFIRM_ABANDON), "ratio-swipe")
    time.sleep(SLEEP_EXIT)
    return "abandoned"


def _nav_consume_reward_page(items, texts, context="NAV"):
    """用户规则(v12 实测)：导航入口若停在奖励/浏览广告页(屏幕含
    『更快拿奖』按钮或『浏览…N秒…奖励』提示)，正确做法是点『更快
    拿奖』启动倒计时，再按屏幕提示 N 秒真实上滑浏览(浏览类任务须滑动
    才算完成)等发放；而不是点 X(会触发离开确认弹窗陷入恢复死循环)。
    最多处理一轮，返回最新 (items, texts)。异常不阻断导航。"""
    try:
        has_speed = find_text(items, LEAVE_CONFIRM_SPEEDUP) is not None
        browse_ctx = (any("浏览" in t for t in texts)
                      or any("再逛" in t for t in texts)) \
            and any("秒" in t for t in texts)
        if not (has_speed or browse_ctx):
            return items, texts
        need = _parse_browse_seconds(texts)
        if has_speed:
            _r12_click_speedup(context)      # 点『更快拿奖』启动倒计时(内部重 OCR+tap)
            items, _ = ocr_texts()
            texts = text_list(items)
        log_decision("NAV-REWARD", texts,
                     "导航入口停在奖励/浏览广告页 -> 按屏幕提示真实上滑浏览 %d 秒等发放"
                     % need, "ocr")
        wait_left = need + R7_DWELL_BUFFER
        while wait_left > 0:
            step = min(SLEEP_BROWSE, wait_left)
            swipe_up()
            time.sleep(step)
            wait_left -= step
            items, _ = ocr_texts()
            texts = text_list(items)
            if _leave_confirm_in(texts) or at_task_list(items):
                break
            if not (any("秒" in t for t in texts)
                    or find_text(items, LEAVE_CONFIRM_SPEEDUP)):
                break
        # 浏览后若弹出离开确认弹窗，按 R12 用户规则(抓住奖励机会->更快拿奖)处理
        if _leave_confirm_in(texts):
            _handle_leave_confirm(items, texts, context)
            items, _ = ocr_texts()
            texts = text_list(items)
        return items, texts
    except Exception as exc:
        logging.warning("[NAV-REWARD] 奖励页处理异常(不阻断导航): %s", exc)
        return items, texts


def _goto_task_list_once(attempt, skip_mine=False):
    """单次导航尝试(第六次实测修复1/3)：游戏页直连 或 我的→闲鱼币→赚更多。

    attempt 为 goto_task_list 重试轮次(1 起)，仅用于日志区分；
    skip_mine=True(Task#22 要求4)时跳过入口页型判定直接走游戏页直连
    『赚更多』(『我的』连续失败且屏文含游戏页特征时由重试循环切入)。
    返回 'confirmed' / 'nav_failed' / 'screen_unreadable'。
    修复1：开始时先 OCR 判定——已在任务列表直接 confirmed；游戏页(圈数
    挑战/第N圈)跳过『我的』(无底栏点不到，v6 实测曾触发 kill+relaunch 绕
    远路)直连活动弹窗『做任务领奖励』或『赚更多』进列表；否则走常规链。
    修复3：弹窗/『赚更多』点击后一律经 _verify_task_list 校验落点。
    Task#20 修复(A1)：入口先查 frontmost——前台为外部 App(非闲鱼非
    springboard)时先 recover_to_xianyu('nav_entry_external_app')(其 a 分支
    已实现：等 10 秒→杀外部 App(仅外部 App 可杀)→launch 闲鱼)再继续导航。
    """
    # ---- Task#20(A1)：导航入口前台外部 App 先非杀恢复切回闲鱼 ----
    bundle, name = frontmost()
    if bundle and "fleamarket" not in bundle and bundle != BUNDLE_SPRINGBOARD:
        log_decision("NAV-ENTRY", [bundle, name],
                     "导航入口前台=外部 App(%s=%s) -> recover_to_xianyu"
                     "(等%d秒杀外部App后切回闲鱼)再继续(第%d次尝试)"
                     % (name or "?", bundle, SLEEP_CROSS_APP, attempt), "ax")
        recover_to_xianyu("nav_entry_external_app")
        time.sleep(SLEEP_NAV)
    items, _ = ocr_texts()
    texts = text_list(items)
    # ---- R12 导航阶段(v10 实测)：离开确认弹窗会挡住全部导航(『我的』点不
    #      到、弹窗后的 X 也点不到) -> 先按用户规则处理：点『抓住奖励机会』
    #      停留等一个发放周期(或停留耗尽放弃离开)，再重新 OCR 走正常判页 ----
    if _leave_confirm_in(texts):
        act = _handle_leave_confirm(items, texts, "NAV")
        if act == "kept":
            time.sleep(R7_DWELL_EXIT + 2)   # 等一个奖励发放周期再尝试离开广告页
        items, _ = ocr_texts()
        texts = text_list(items)
    # ---- 用户规则(v12)：导航入口若停在奖励/浏览广告页(含『更快拿奖』/
    #      『浏览…秒…奖励』)，先按屏幕提示点『更快拿奖』+真实上滑浏览等发放，
    #      避免点 X 触发离开确认弹窗陷入恢复死循环 ----
    items, texts = _nav_consume_reward_page(items, texts, "NAV")
    if not skip_mine and at_task_list(items):
        log_decision("NAV-VERIFY", texts,
                     "已在任务列表，直接确认(第%d次尝试)" % attempt, "ocr")
        return "confirmed"
    # 修复1 + Task#22(要求1)：游戏页优先直连(圈数挑战/第N圈)——完全不尝试
    # 『我的』(无底栏点不到，v6 实测第 1 轮在广告页/游戏页上盲试『我的』
    # 3 次+exit_ad_page 下滑乱滑，耗尽全部导航预算)；
    # skip_mine=True(要求4：『我的』连续失败切直连)时无条件走本分支
    if skip_mine or _game_page_in(texts):
        log_decision("NAV-GAME-FIRST", texts,
                     "%s，本轮优先直连『赚更多』，不尝试『我的』(第%d次尝试)"
                     % ("『我的』连续失败切直连(skip_mine)" if skip_mine
                        else "游戏页特征(圈数挑战/第N圈)", attempt), "ocr")
        if dismiss_nav_popup(items) == "dismissed":
            time.sleep(SLEEP_NAV)
            items, _ = ocr_texts()
            texts = text_list(items)
        # .242 型：游戏页内嵌任务按钮 => 本页即任务页，无需再找入口
        has_btn = any(t.strip() in GO_BUTTON_TEXTS for t in texts) or \
                  any(t.strip() == CLAIM_BUTTON_TEXT for t in texts)
        if has_btn:
            log_decision("NAV-GAME-INLINE", texts,
                         "游戏页已内嵌任务按钮(去完成/领取奖励) -> 本页即任务页"
                         "，直接确认(第%d次尝试)" % attempt, "ocr")
            return "confirmed"
        popup = find_text(items, POPUP_MARKER)
        if popup:
            # 游戏页活动弹窗：点『做任务领奖励』直达列表(修复3：后经 VERIFY 校验)
            _tap(popup.get("x"), popup.get("y"))
            log_decision("NAV-POPUP", texts,
                         "游戏页直连：点活动弹窗『%s』" % POPUP_MARKER, "ocr")
            time.sleep(SLEEP_NAV)
            return _verify_task_list()
        # Task#22(要求2)：直连『赚更多』带点击复核+重试+上滑露出
        res = _earn_more_direct(items, texts, attempt, "游戏页直连")
        if res == "confirmed":
            return "confirmed"
        if res == "screen_unreadable":
            return "screen_unreadable"
        return _verify_task_list()
    # 常规链：我的 -> 闲鱼币 -> (活动弹窗 or 赚更多) -> 校验
    # Task#22：_goto_mine_tab 返回四态('ok'/'list'/'game_page'/'failed')——
    # 游戏页/列表页必须立即改走对应分支，不得浪费重试预算或在游戏页乱滑
    mine = _goto_mine_tab()
    if mine == "list":
        log_decision("NAV-VERIFY", [],
                     "『我的』导航中发现已在任务列表，直接确认", "ocr")
        return "confirmed"
    if mine == "game_page":
        g_items, _ = ocr_texts()
        g_texts = text_list(g_items)
        log_decision("NAV-GAME-FIRST", g_texts,
                     "『我的』阶段识别为游戏页 -> 本轮改走直连『赚更多』"
                     "(第%d次尝试)" % attempt, "ocr")
        if dismiss_nav_popup(g_items) == "dismissed":
            time.sleep(SLEEP_NAV)
            g_items, _ = ocr_texts()
            g_texts = text_list(g_items)
        g_popup = find_text(g_items, POPUP_MARKER)
        if g_popup:
            _tap(g_popup.get("x"), g_popup.get("y"))
            log_decision("NAV-POPUP", g_texts,
                         "游戏页直连：点活动弹窗『%s』" % POPUP_MARKER, "ocr")
            time.sleep(SLEEP_NAV)
            return _verify_task_list()
        g_res = _earn_more_direct(g_items, g_texts, attempt, "游戏页直连(mine阶段转入)")
        if g_res == "confirmed":
            return "confirmed"
        if g_res == "screen_unreadable":
            return "screen_unreadable"
        return _verify_task_list()
    if mine != "ok":
        return "nav_failed"
    # Bug2：『我的』页可能有干扰弹窗，先处理再进『闲鱼币』
    if dismiss_nav_popup() == "dismissed":
        time.sleep(SLEEP_NAV)
    nav_tap("闲鱼币")
    time.sleep(SLEEP_NAV)

    items, _ = ocr_texts()
    # Bug2：闲鱼币页先关干扰弹窗，再找活动入口
    if dismiss_nav_popup(items) == "dismissed":
        time.sleep(SLEEP_NAV)
        items, _ = ocr_texts()
    popup = find_text(items, POPUP_MARKER)
    if popup:
        # 活动弹窗：点『做任务领奖励』(修复3：点击后必须经 VERIFY 校验落点)
        _tap(popup.get("x"), popup.get("y"))
        log_decision("NAV-POPUP", text_list(items),
                     "点活动弹窗『%s』" % POPUP_MARKER, "ocr")
    else:
        # Task#22(要求2)：常规链『赚更多』也带点击复核+重试+上滑露出
        res = _earn_more_direct(items, text_list(items), attempt, "闲鱼币页常规链")
        if res == "confirmed":
            return "confirmed"
        if res != "nav_failed":
            return res          # _verify_task_list 的 screen_unreadable 透传
        log_decision("NAV", text_list(items),
                     "『赚更多』直连未成功(第%d次尝试) -> nav_failed" % attempt, "ocr")
        return "nav_failed"
    time.sleep(SLEEP_NAV)
    return _verify_task_list()


def goto_task_list():
    """导航：闲鱼 -> (游戏页直连 | 我的 -> 闲鱼币 -> 活动弹窗/赚更多) -> 任务列表。

    Bug#2/Bug#3：返回三态（不再返回布尔）——
      'confirmed'         —— at_task_list 判定成功
      'nav_failed'        —— 重试耗尽仍未达任务列表(屏幕可读)
      'screen_unreadable' —— 屏幕不可读(锁屏/熄屏且唤醒失败，或验证时 OCR 为空)
      'user_pause'        —— H2：重试循环/恢复链被用户接管中断(暂停/停止)，
                             交主循环 pause 等待分支处理(不计 nav_failed)
    Bug2 修复：每步导航后若见干扰弹窗(限时惊喜/每日首次登录/立刻前进)，
    先经 dismiss_nav_popup 关闭（OCR/AX 关闭控件 -> exit_ad_page 降级）再继续。
    第六次实测修复2：整体重试最多 NAV_RETRY_ROUNDS(3) 次，单次尝试
    (_goto_task_list_once)失败不再立即放弃——每次失败后判当前页型恢复：
      - 任务详情/广告页(浏览X秒/闲鱼币奖励/搜索+闲鱼币) ->
        _recover_from_subpage(AX 返回/关闭控件点击，无则 exit_ad_page 降级)；
      - 其他闲鱼页 -> 下轮重走导航链(我的→闲鱼币→赚更多，若落在游戏页
        则自动走直连)；
      - 复核已在任务列表(校验竞态) -> 直接 confirmed。
    Task#22(要求4) 页型分派表(每轮失败后)：列表→confirmed；游戏页→下轮
    NAV-GAME-FIRST 直连赚更多(不走『我的』)；广告/详情页→_recover_from_
    subpage 恢复；其他闲鱼页→常规『我的』链(含 LLM 兜底)。另跟踪
    mine_fail_streak：『我的』链连续 2 次失败且屏文含游戏页特征 ->
    下轮 skip_mine=True 立即切直连，不让单一路径耗尽全部轮次。
    新增决策均走 log_decision(NAV-GAME-FIRST/NAV-EARN-*/NAV-RETRY 等)；
    3 次耗尽才返回 'nav_failed'。
    """
    global _R12_KEEPS, _RECOVER_STUCK_STREAK
    global _NAV_RESCUE_USED, _NAV_RESCUE_LAST   # 2026-10(NAV-RESCUE)
    _R12_KEEPS = 0    # R12：导航阶段停留计数归零
    _RECOVER_STUCK_STREAK = 0   # 用户规则(v15)：本次导航恢复循环计数归零
    # 2026-10(缺口2)：NAV 阶段 v2 频控独立预算(重置上一轮广告轮残留的
    # 次数/同 target/禁用/节流基线，防其拦住 NAV 触发点 b)
    _llm_vision_round_reset()
    # 2026-10(缺口1)：NAV 恢复 AX 连点守卫计数归零(NAV 恢复期间跨调用
    # 累计：同坐标至点 2 次，第 3 次拒绝并升级 exit_ad_page)
    _tap_coord_reset()
    state = ensure_xianyu()
    if state == "screen_unreadable":
        log_decision("NAV", [], "屏幕不可读且唤醒失败，放弃导航到任务列表", "ax")
        return "screen_unreadable"
    if state == "not_foreground":
        # Task#20(A2)：launch 复核耗尽不再单次 nav_failed——交由下方
        # NAV_RETRY_ROUNDS 重试循环，每轮入口(A1)会自动查前台并恢复
        log_decision("NAV-LAUNCH-RETRY", [],
                     "launch 复核 %d 次后前台仍非闲鱼 -> 不单次判 nav_failed，"
                     "进入导航重试循环(每轮入口先恢复前台)" % LAUNCH_VERIFY_MAX, "ax")
    mine_fail_streak = 0    # Task#22(要求4)：『我的』链连续失败计数
    skip_mine_next = False  # Task#22(要求4)：下轮是否跳过『我的』直接直连
    # 2026-10(NAV-RESCUE)：for 改手动 while——耗尽挽救成功后需重置 attempt
    # 计数继续本轮(Python for 迭代器不可重置)。
    attempt = 0
    while attempt < NAV_RETRY_ROUNDS:
        attempt += 1
        _write_state_file(phase="nav")   # 2026-10(小修3)：每轮重试开头刷新面板状态(消陈旧盲区)
        if _check_user_pause():   # H2：每轮重试开头检查接管暂停/停止
            log_decision("NAV-RETRY", [],
                         "导航重试被用户接管中断 -> 返回 user_pause 交主循环等待",
                         "user")
            return "user_pause"
        if global_expired():
            log_decision("NAV-RETRY", [], "整体运行超时，停止导航重试", "ax")
            return "nav_failed"
        res = _goto_task_list_once(attempt, skip_mine=skip_mine_next)
        skip_mine_next = False
        if res != "nav_failed":
            return res          # confirmed / screen_unreadable
        # nav_failed：判当前页型，恢复后进入下一轮重试(Task#22 要求4 分派表)
        items, _ = ocr_texts()
        texts = text_list(items)
        if at_task_list(items):
            log_decision("NAV-RETRY", texts,
                         "第%d次导航失败后复核：已在任务列表，确认" % attempt, "ocr")
            return "confirmed"
        if _game_page_in(texts):
            mine_fail_streak += 1
            log_decision("NAV-RETRY", texts,
                         "第%d次导航失败，当前为游戏页 -> 下轮直连『赚更多』"
                         "(不走『我的』，连续%d次)" % (attempt, mine_fail_streak), "ocr")
            if mine_fail_streak >= 2:
                # 要求4：『我的』/直连路径连续 2 次失败且屏文含游戏页特征
                # -> 下轮立即切 skip_mine 直连，不再重走常规链
                skip_mine_next = True
                log_decision("NAV-GAME-FIRST", texts,
                             "『我的』链连续 %d 次失败且屏文含游戏页特征 ->"
                             "下轮 skip_mine 立即切直连『赚更多』" % mine_fail_streak,
                             "ocr")
        elif _is_task_detail_page(texts):
            mine_fail_streak = 0
            log_decision("NAV-RETRY", texts,
                         "第%d次导航失败，当前为任务详情/广告页 -> 退出详情页后重试"
                         % attempt, "ocr")
            # AX 返回/关闭控件 -> exit_ad_page 降级；Task#21(B2)：恢复失败
            # (页面连续无变化)时不再原地循环重试，直接 nav_failed
            if not _recover_from_subpage(texts):
                if _USER_INTERRUPT:
                    # H1：恢复被用户接管中断(非真实失败) -> user_pause 交主循环
                    log_decision("NAV-RETRY", texts,
                                 "非杀恢复被用户接管中断 -> 停止导航重试，user_pause",
                                 "user")
                    return "user_pause"
                log_decision("NAV-RETRY", texts,
                             "非杀恢复失败(页面连续无变化) -> 停止导航重试，nav_failed",
                             "recover")
                return "nav_failed"
        elif _taobao_jump_page_in(texts):
            # 2026-10(缺口1)：淘宝中转/下载页(领奖后跳转) -> 处置后下轮重试
            mine_fail_streak = 0
            log_decision("NAV-RETRY", texts,
                         "第%d次导航失败，当前为淘宝中转/下载页 -> TAOBAO-JUMP 处置后重试"
                         % attempt, "ocr")
            if not _handle_taobao_jump(texts):
                if _USER_INTERRUPT:   # H2：淘宝页处置被接管中断 -> 向上传播
                    return "user_pause"
        elif _task_alive_in(texts):
            # 2026-10(NAV-RESCUE 第3项)：屏幕含任务进行中特征(dwell 倒计时/
            # 继续观看/坚持退出) -> 视为“识别到任务进行中”而非未知页：优先点
            # 『继续观看』让任务继续(坐标守卫防反复点同一弹窗)，随后下轮重走
            # 导航链；不落 LLM 兜底(实测 11:47 该弹窗不被识别致重试/兜底空转)。
            mine_fail_streak = 0
            stay_it = _find_norm_token(items, *EXIT_STAY_TOKENS)
            if stay_it:
                allowed, _cnt = _tap_coord_allowed(stay_it.get("x"),
                                                   stay_it.get("y"))
                if allowed:
                    _tap_coord_record(stay_it.get("x"), stay_it.get("y"))
                    _tap(stay_it.get("x"), stay_it.get("y"))
                    log_decision("NAV-RETRY", texts,
                                 "第%d次导航失败但屏幕含任务进行中弹窗 -> 点『%s』"
                                 "继续观看后下轮重试"
                                 % (attempt, (stay_it.get("text") or "").strip()),
                                 "ocr")
                else:
                    log_decision("NAV-RETRY", texts,
                                 "第%d次导航失败但屏幕含任务进行中弹窗，『继续观看』"
                                 "同坐标连点已达上限 -> 缓行下轮重试" % attempt, "ocr")
            else:
                log_decision("NAV-RETRY", texts,
                             "第%d次导航失败但屏幕含任务进行中特征(dwell/坚持退出)"
                             " -> 缓行下轮重试(不判未知页)" % attempt, "ocr")
        elif _LLM_ENABLED:
            # ---- NAV-LLM（触发点 b，2026-10 缺口2 切 v2）：本次导航尝试
            #      失败且页型无法识别（非任务列表/游戏页/任务详情页）-> 调
            #      v2 视觉兜底 llm_vision_decide_and_act 看图决策(协议
            #      tap_text/swipe_up/swipe_down/back_gesture/wait/give_up；
            #      频控三道与 run_ad_round 共用，NAV 入口已重置)。
            #      give_up 时函数内部已走非杀恢复 -> nav_failed；
            #      其余动作已执行后下轮重试。----
            mine_fail_streak = 0
            sig, eff = llm_vision_decide_and_act(items, texts, context="NAV")
            if sig == "give_up":
                log_decision("LLM-V", texts,
                             "[NAV] v2 视觉兜底 give_up -> 放弃导航(返回 nav_failed)",
                             "llm-vision")
                return "nav_failed"
            # 2026-10(小修2)：区分“真没问”(节流/频控/禁用)与“问了但没问成”
            # (请求失败/503/解析失败)，原因由 llm_vision_decide_and_act 写入
            # _LLM_V_SKIP_REASON(向后兼容：sig/eff 协议不变)
            if sig:
                sig_desc = sig
            elif eff:
                sig_desc = "动作已执行"
            else:
                sig_desc = _LLM_V_SKIP_REASON or "已询问但未产生有效动作"
            log_decision("NAV-RETRY", texts,
                         "第%d次导航失败(页型无法识别)，LLM v2 视觉兜底流程完成(%s)"
                         " -> 下轮重试" % (attempt, sig_desc), "llm-vision")
        else:
            mine_fail_streak = 0
            log_decision("NAV-RETRY", texts,
                         "第%d次导航失败，当前为其他闲鱼页 -> 下轮重走导航链"
                         "(我的→闲鱼币→赚更多)" % attempt, "ocr")
        # ---- NAV-RESCUE（2026-10 新增）：重试耗尽后先恢复再判死——实测
        #      11:47 视频广告页弹『再看21s可领取奖励』(任务进行中，dwell 旧
        #      标记不识别) -> 3 轮 NAV-RETRY 全灭直接 nav_failed 退出，任务
        #      明明进行中。三段：
        #        a) 屏幕含任务进行中特征(_task_alive_in)且未达上限 -> 点
        #           『继续观看』让任务继续，重置导航重试计数继续本轮；
        #        b) 无特征/达上限 -> recover_to_xianyu("nav_retry_exhausted")
        #           恢复链，成功回到任务列表 -> 重置计数继续；
        #        c) 均失败 -> 落到下方 nav_failed 终判(FINAL 终态校验保持)。
        #      防死循环：_NAV_RESCUE_USED 每次点『继续观看』+1，上限
        #      NAV_RESCUE_MAX(2)；点后页面变化/恢复链回列表归零；两次动作
        #      间隔超 NAV_RESCUE_WINDOW(60s) 视为新问题归零。----
        if attempt >= NAV_RETRY_ROUNDS:
            rescued = False
            now_ts = time.time()
            if now_ts - _NAV_RESCUE_LAST > NAV_RESCUE_WINDOW:
                _NAV_RESCUE_USED = 0    # 间隔过久 -> 视为新问题，计数归零
            items_rs, _ = ocr_texts()
            texts_rs = text_list(items_rs)
            stay_rs = _find_norm_token(items_rs, *EXIT_STAY_TOKENS)
            if (_task_alive_in(texts_rs) and stay_rs is not None
                    and _NAV_RESCUE_USED < NAV_RESCUE_MAX):
                _NAV_RESCUE_USED += 1
                _NAV_RESCUE_LAST = now_ts
                _tap(stay_rs.get("x"), stay_rs.get("y"))
                log_decision("NAV-RESCUE", texts_rs,
                             "导航重试耗尽但检测到任务进行中弹窗 -> 点『%s』继续观看"
                             "，重置导航重试计数继续本轮"
                             % (stay_rs.get("text") or "").strip(), "ocr")
                time.sleep(SLEEP_EXIT)
                items_chk, _ = ocr_texts()
                texts_chk = text_list(items_chk)
                if not _texts_similar(texts_rs, texts_chk):
                    _NAV_RESCUE_USED = 0   # 页面已变化=任务恢复推进 -> 计数归零
                    log_decision("NAV-RESCUE", texts_chk,
                                 "点后页面已变化，任务恢复推进(计数归零)，继续导航",
                                 "ocr")
                rescued = True
            elif _task_alive_in(texts_rs) and _NAV_RESCUE_USED >= NAV_RESCUE_MAX:
                log_decision("NAV-RESCUE", texts_rs,
                             "任务进行中特征在场但 NAV-RESCUE 已达上限 %d 次 -> 不再"
                             "点击，交恢复链/判死" % NAV_RESCUE_MAX, "ocr")
            if not rescued:
                if recover_to_xianyu("nav_retry_exhausted"):
                    items_rv, _ = ocr_texts()
                    if at_task_list(items_rv):
                        _NAV_RESCUE_USED = 0
                        rescued = True
                        log_decision("NAV-RESCUE", [],
                                     "恢复链成功且回到任务列表 -> 重置导航重试计数继续",
                                     "recover")
                    else:
                        log_decision("NAV-RESCUE", [],
                                     "恢复链执行完成但未回到任务列表 -> 维持 nav_failed",
                                     "recover")
                else:
                    log_decision("NAV-RESCUE", [],
                                 "恢复链失败 -> 维持 nav_failed(交 FINAL 终态校验)",
                                 "recover")
            if rescued:
                attempt = 0    # 重置导航重试计数，重新获得 NAV_RETRY_ROUNDS 次机会
                continue
            break              # 挽救失败 -> 跳出判死
    log_decision("NAV-RETRY", [],
                 "导航整体重试 %d 次耗尽 -> nav_failed" % NAV_RETRY_ROUNDS, "ocr")
    log_warning("NAV-FAILED", "导航重试 %d 次耗尽 -> nav_failed" % NAV_RETRY_ROUNDS)
    return "nav_failed"


# ============================================================
# 八、视频任务行识别
# ============================================================
def nearest_go_button(items, row_y):
    """找 y 最接近 row_y 的『去完成』按钮，返回 (item, dy)。

    2026-10(小修1)：匹配前 token 空白归一(OCR 断字不影响按钮识别；
    GO_BUTTON_TEXTS 本身无空白，归一只作用于 token)。"""
    btn, best = None, 10 ** 9
    keys_n = set(_norm_ws(k) for k in GO_BUTTON_TEXTS)
    for it in items:
        if _norm_ws(it.get("text")) in keys_n:
            if it.get("y") is None:
                continue
            d = abs(it["y"] - row_y)
            if d < best:
                best, btn = d, it
    return btn, best


def nearest_claim_button(items, row_y):
    """BUG-A：找 y 最接近 row_y 的『领取奖励』按钮，返回 (item, dy)。

    必须整字相等(exact)：子串会误中任务标题『观看视频领取奖励』；
    y 差阈值逻辑同 nearest_go_button。
    2026-10(小修1)：exact 比对前 token 空白归一——『领取 奖励』断字也能中
    (归一后仍整串相等，不会误中标题)。"""
    btn, best = None, 10 ** 9
    key_n = _norm_ws(CLAIM_BUTTON_TEXT)
    for it in items:
        if _norm_ws(it.get("text")) == key_n:
            if it.get("y") is None:
                continue
            d = abs(it["y"] - row_y)
            if d < best:
                best, btn = d, it
    return btn, best


def _video_rows(items):
    """2026-10(行级兜底)：收集当前屏全部视频任务行，返回 [(row_y, go_btn, joined)]。

    锚定：每个『去完成』类按钮 token(短词 OCR 稳定)以自身 y 为行锚，收集
    同行(y 差<ROW_Y_TOLERANCE)token 按行内 y 序归一拼接成行文本，拼接串
    含视频关键词(VIDEO_ROW_KEYS 子串 / VIDEO_ROW_RES 正则)才收录——
    『观看视频领取奖励』被 OCR 拆成『观看视频』+『领取奖励』两 token 时逐
    token 匹配落空，拼接补漏(仿 _dwell_hit 整屏拼接模式，按按钮行锚定防
    跨行误拼)。同行 y 差 <ROW_Y_TOLERANCE 的多个按钮只取一行防重复。"""
    rows = []
    go_norms = set(_norm_ws(k) for k in GO_BUTTON_TEXTS)
    for it in items:
        if _norm_ws(it.get("text")) not in go_norms or it.get("y") is None:
            continue
        row_y = it["y"]
        if any(abs(ry - row_y) < ROW_Y_TOLERANCE for ry, _, _ in rows):
            continue
        toks = sorted((t2 for t2 in items
                       if t2.get("y") is not None
                       and abs(t2["y"] - row_y) < ROW_Y_TOLERANCE),
                      key=lambda t2: t2["y"])
        joined = "".join(_norm_ws(t2.get("text", "")) for t2 in toks)
        if not joined:
            continue
        if any(k in joined for k in VIDEO_ROW_KEYS) \
                or any(rx.search(joined) for rx in VIDEO_ROW_RES):
            rows.append((row_y, it, joined))
    return rows


def _video_row_in(items):
    """2026-10(行级兜底)：当前屏是否存在视频任务行(判据见 _video_rows)。

    进度『(1/3)』『(1/4)』是剩余次数不是完成标记，不拦(完成行是 (n/n) 或
    『已领取』文案)——修 13:50:59 实测未完成视频行在屏却误判 no_task。"""
    return bool(_video_rows(items))


def _classify_row(items, row_y, row_text):
    """BUG-A/BUG-C 共用行级判定（pick_video_task 与 summarize 同根逻辑去重）。

    返回 (cls, prog, btn, dy)：
      'claim'  —— 行内 dy<ROW_Y_TOLERANCE 有 exact『领取奖励』按钮，奖励待领
      'done'   —— 进度 (n/n) 已满，无可做
      'doable' —— 行内 dy<ROW_Y_TOLERANCE 有『去完成』类按钮，可做
      'skip'   —— 不可做(无按钮/按钮过远)
    prog/btn/dy 为对应辅助信息(btn/dy 可能为 None)，供日志与统计使用。
    """
    prog = row_progress(items, row_y, row_text)
    claim_btn, cdy = nearest_claim_button(items, row_y)
    if claim_btn and cdy < ROW_Y_TOLERANCE:
        return ("claim", prog, claim_btn, cdy)
    if prog and prog[0] == prog[1]:
        return ("done", prog, None, None)
    btn, dy = nearest_go_button(items, row_y)
    if btn and dy < ROW_Y_TOLERANCE:
        return ("doable", prog, btn, dy)
    return ("skip", prog, btn, dy)


def row_progress(items, row_y, row_text):
    """取同行/邻近(y 差<40)文字里的 (n/m) 进度，返回 (n,m) 或 None。"""
    candidates = [row_text]
    for it in items:
        if it.get("y") is not None and abs(it["y"] - row_y) < ROW_Y_TOLERANCE:
            candidates.append(it.get("text", ""))
    for t in candidates:
        p = extract_progress(t)
        if p:
            return p
    return None


def _try_sign_in(items, texts):
    """2026-10(新版任务页)：棋盘任务页『签到』按钮签到(优先于任务行扫描)。

    门控(任一不满足直接返回不点击)：
      1) --dry-run(只识别不点击)；2) 本轮未签过(_SIGNIN_USED<SIGNIN_PER_ROUND)；
      3) 当前在任务页(at_task_list)；4) 屏幕无『已签到』字样；
      5) 有独立 token『签到』(归一后整 token 相等——『提醒签到收益+10%』含
         签到子串但非独立按钮 token 不会误中；OCR 断字『签 到』归一后可中)。
    动作：点其运行时 tap 坐标(SIGN-IN) -> 复核：出现『已签到』或页面变化
    即成功；之后重 OCR 返回 (items, texts) 供调用方继续任务行扫描
    (复核 OCR 为空时返回空列表，调用方按屏幕不可读处理)。
    """
    global _SIGNIN_USED
    if _DRY_RUN or _SIGNIN_USED >= SIGNIN_PER_ROUND or not at_task_list(items):
        return items, texts
    texts = text_list(items)
    if any(BOARD_SIGNED_MARKER in t for t in texts):
        return items, texts
    btn = None
    for it in items:
        if _norm_ws(it.get("text")) == BOARD_SIGNIN_BTN \
                and it.get("x") is not None:
            btn = it
            break
    if btn is None:
        return items, texts
    _SIGNIN_USED += 1
    _tap(btn.get("x"), btn.get("y"))
    log_decision("SIGN-IN", texts,
                 "任务页『签到』按钮@(%.0f,%.0f) -> 点击签到(本轮第%d/%d次)"
                 % (btn.get("x", -1), btn.get("y", -1), _SIGNIN_USED,
                    SIGNIN_PER_ROUND), "ocr")
    time.sleep(SLEEP_AFTER_GO)
    items2, _ = ocr_texts()
    if not items2:
        log_decision("SIGN-IN", [], "签到点击后 OCR 为空，屏幕不可读", "ocr")
        return [], []
    texts2 = text_list(items2)
    if any(BOARD_SIGNED_MARKER in t for t in texts2) \
            or not _texts_similar(texts, texts2):
        log_decision("SIGN-IN", texts2, "签到完成(出现已签到字样/页面已变化)", "ocr")
    else:
        log_decision("SIGN-IN", texts2,
                     "签到点击后页面无变化(可能已签过/未生效)，继续任务行扫描", "ocr")
    return items2, texts2


def _scroll_scan_step():
    """2026-10(滚动停稳)：半屏上滑一步并等待页面停稳，返回停稳后的 OCR items。

    根因(13:50:59 实测)：原逻辑 swipe_up() 后仅 sleep(SLEEP_SWIPE=2) 即
    OCR——动量滚动未停稳行文字被截半(『观看视频领取奖励』只剩『观看视频』)，
    VIDEO_TASK_KEYS 匹配落空 -> 误判 no_task 提前退出。
    停稳判据：sleep(SLEEP_SCROLL_SETTLE) 后连续两次 OCR 归一拼接串一致
    (SETTLE_CHECK_MAX 轮上限；到上限仍不一致也返回最后一帧——宁可多试
    不可漏行)。OCR 异常返回空列表，调用方按屏幕不可读处理。"""
    swipe_up_half()
    time.sleep(SLEEP_SCROLL_SETTLE)
    items, _ = ocr_texts()
    norm = "".join(_norm_ws(t) for t in text_list(items) if t)
    for _ in range(SETTLE_CHECK_MAX):
        time.sleep(SLEEP_SETTLE_GAP)
        items2, _ = ocr_texts()
        norm2 = "".join(_norm_ws(t) for t in text_list(items2) if t)
        if norm2 and norm2 == norm:
            return items2
        items, norm = items2, norm2
    return items


def _video_row_rescue(items, tag):
    """2026-10(行级兜底)：no_task 判定/回滚前对当前屏做视频任务行检测，命中即点。

    背景(13:50:59 实测)：棋盘任务页『观看视频领取奖励 +100 脚印+3(1/3) 去完成』
    未完成行在屏，OCR 拆词致 _scan_once 逐 token 匹配落空 -> 误报 no_task
    提前退出。动作：_video_rows 行锚检测 -> 行级判定(内联精简版：进度满
    跳过；『去完成』按钮在行内才点——不走 _classify_row，拆词形态下独立
    『领取奖励』token 会被 nearest_claim_button exact 误中造成 claim 误报)
    -> 频控检查(_VIDEO_ROW_FAILS) -> 点『去完成』-> sleep 后 OCR 复核：
    页面变化即成功返回 'found'(频控归零)；页面未变化计 1 次失败继续扫，
    同行累计 VIDEO_ROW_FAIL_MAX(2) 次未变化跳过该行往下扫。
    注意：进度『(1/3)』是剩余次数不是完成标记不拦；点后复核进入广告页
    才算成功(用户要求)。命中返回 'found'，无命中/全跳过返回 None。"""
    global _VIDEO_ROW_FAILS, _PICK_ROW_KEY, _PICK_PROG_BEFORE
    for row_y, _btn, joined in _video_rows(items):
        key = None
        for k in VIDEO_ROW_KEYS:
            if k in joined:
                key = k
                break
        if key is None:
            for rx in VIDEO_ROW_RES:
                m = rx.search(joined)
                if m:
                    key = m.group(0)
                    break
        if key is None:
            key = "视频任务行"
        prog = row_progress(items, row_y, joined)
        if prog and prog[0] == prog[1]:
            log_decision("TASK-SCROLL", text_list(items),
                         "[%s] FOUND-ROW 视频行『%s』进度 %d/%d 已完成，跳过"
                         % (tag, key, prog[0], prog[1]), "ocr")
            continue
        go_btn, dy = nearest_go_button(items, row_y)
        if not go_btn or dy >= ROW_Y_TOLERANCE:
            log_decision("TASK-SCROLL", text_list(items),
                         "[%s] FOUND-ROW 视频行『%s』但行内无『去完成』按钮(dy=%s)，不点击"
                         % (tag, key, dy), "ocr")
            continue
        fails = _VIDEO_ROW_FAILS.get(key, 0)
        if fails >= VIDEO_ROW_FAIL_MAX:
            log_decision("TASK-SCROLL", [],
                         "[%s] 行级兜底：『%s』连续 %d 次点击后页面无变化，跳过该行继续扫描"
                         % (tag, key, fails), "ocr")
            continue
        log_decision("TASK-SCROLL", text_list(items),
                     "[%s] FOUND-ROW 视频任务行『%s』(同行拼接匹配，进度数字非完成标记) -> 点『%s』@(%.0f,%.0f)"
                     % (tag, key, go_btn.get("text"), go_btn.get("x", -1),
                        go_btn.get("y", -1)), "ocr")
        _PICK_ROW_KEY = key          # Bug1：与 _scan_once 同款记录，供回列表后比对进度
        _PICK_PROG_BEFORE = prog
        _tap(go_btn.get("x"), go_btn.get("y"))
        time.sleep(SLEEP_AFTER_GO)
        items2, _ = ocr_texts()
        texts2 = text_list(items2) if items2 else []
        if _texts_similar(text_list(items), texts2):
            _VIDEO_ROW_FAILS[key] = fails + 1
            log_decision("TASK-SCROLL", texts2,
                         "[%s] 行级兜底：点击后页面无变化(第 %d/%d 次)，继续扫描"
                         % (tag, _VIDEO_ROW_FAILS[key], VIDEO_ROW_FAIL_MAX), "ocr")
            continue
        _VIDEO_ROW_FAILS.pop(key, None)
        return "found"
    return None


def pick_video_task():
    """识别一个可做的视频任务行并点其『去完成』；或识别可领奖行直接领奖。

    已完成判定：同行/邻近含 (n/n) 且 n==m，或该行 40px 内无『去完成』按钮。
    BUG-A：行级判定改用 _classify_row（与 summarize 共享）——行内 40px 有
    exact『领取奖励』按钮时直接 claim_rewards() 领取并返回 'claimed'，
    不进入广告轮；修实测回列表后 2 个『领取奖励』无人认领 -> 币 +0。
    Bug1：点击前记录命中关键词与该行进度到全局 _PICK_ROW_KEY/_PICK_PROG_BEFORE，
    供 run_ad_round 回列表后比对进度增长（完成证据之二）。
    2026-10(缺口1)：任务行检测之前先拦截淘宝中转/下载页(TAOBAO-JUMP
    处置后重扫；处置一次仍未脱困返回 'taobao_stuck' 交主循环重导航)。
    2026-10(缺口2)：首屏未发现可做任务行 -> 半屏上滑重新 OCR 再找，最多
    滚 TASK_SCROLL_MAX(2) 次(记 TASK-SCROLL n)；每步等待页面停稳(连续两次
    OCR 文本一致)再识别，滚动后用新 OCR 坐标点击。
    2026-10(滚动停稳修复)：每屏 _scan_once 落空后再做行级兜底检测
    (_video_row_rescue FOUND-ROW：『去完成』按钮锚+同行 token 拼接串匹配，
    拆词形态可命中，进度数字不拦)；no_task 终判前整页确认再向下扫
    PAGE_CONFIRM_SCANS(2) 屏，确认整页无任何可做任务行才报 no_task
    (修 13:50:59 实测滚动过快漏看未完成视频行误报 no_task 提前退出)。
    返回值：
      'found'      —— 找到并已点击(或 dry-run 已识别)一个可做任务
      'claimed'    —— BUG-A：命中可领奖行，已调用 claim_rewards()（未进广告轮）
      'no_task'    —— 任务列表可读但既无可领奖行也无可做的视频任务
      'unreadable' —— OCR 首帧文字为空(屏幕不可读)，不能据此判定无任务
      'taobao_stuck' —— 2026-10(缺口1)：淘宝页处置一次仍未离开，交主循环重导航
    """
    global _PICK_ROW_KEY, _PICK_PROG_BEFORE

    def _scan_once(items, tag):
        """单屏扫描：命中可领奖/可做任务行即处置并返回结果，无则 None。"""
        global _PICK_ROW_KEY, _PICK_PROG_BEFORE
        for key in VIDEO_TASK_KEYS:
            row = find_text(items, key)
            if not row or row.get("y") is None:
                continue
            cls, prog, btn, dy = _classify_row(items, row["y"], row.get("text", ""))

            if cls == "claim":
                # BUG-A：该行奖励可领 -> 直接领奖（不进广告轮），主循环继续识别
                log_decision("CLAIM-ON-LIST", text_list(items),
                             "[%s] 任务『%s』行内(%dpx)有『领取奖励』按钮，直接领奖不进广告轮"
                             % (tag, key, dy), "ax")
                claim_rewards()
                return "claimed"
            if cls == "done":
                log_decision("PICK", text_list(items),
                             "[%s] 任务『%s』进度 %d/%d 已完成，跳过"
                             % (tag, key, prog[0], prog[1]), "ocr")
                continue
            if cls == "skip":
                log_decision("PICK", text_list(items),
                             "[%s] 任务『%s』附近无『去完成』(dy=%s)，跳过"
                             % (tag, key, dy), "ocr")
                continue

            # cls == 'doable'：找到可做任务 -> 点『去完成』
            # （Bug1：记录 PICK 前关键词与进度供回列表后比对；2026-10 缺口2：
            #   滚动后命中的行用滚动后新 OCR 的运行时坐标）
            _PICK_ROW_KEY = key
            _PICK_PROG_BEFORE = prog
            _tap(btn.get("x"), btn.get("y"))
            log_decision("PICK", text_list(items),
                         "[%s] 任务『%s』(进度=%s) 点『%s』@(%.0f,%.0f) dy=%.0f"
                         % (tag, key, prog, btn.get("text"),
                            btn.get("x", -1), btn.get("y", -1), dy), "ocr")
            time.sleep(SLEEP_AFTER_GO)
            return "found"
        return None

    if _check_user_pause():   # H2：首拍前检查接管暂停 -> 主循环 pause 空转分支接管
        return "user_pause"
    items, _ = ocr_texts()
    if not items:
        # 防护：OCR 空时不得得出“无任务/剩余≈0”结论
        log_decision("PICK", [],
                     "OCR 文字为空，屏幕不可读，无法判定任务(不误报无任务)", "ocr")
        return "unreadable"
    # ---- 2026-10(缺口1)：领奖后跳转淘宝中转/下载页拦截(任务行检测之前) ----
    if _taobao_jump_page_in(text_list(items)):
        log_decision("TAOBAO-JUMP", text_list(items),
                     "PICK 前命中淘宝中转/下载页 -> 处置后重扫任务行", "ocr")
        if not _handle_taobao_jump(text_list(items)):
            if _USER_INTERRUPT:   # H2：处置被接管中断 -> 向上传播
                return "user_pause"
        items, _ = ocr_texts()
        if not items:
            log_decision("PICK", [], "淘宝页处置后 OCR 为空，屏幕不可读", "ocr")
            return "unreadable"
        if _taobao_jump_page_in(text_list(items)):
            log_decision("TAOBAO-JUMP", text_list(items),
                         "处置一次仍未离开淘宝页 -> 返回 taobao_stuck 交主循环重导航",
                         "ocr")
            return "taobao_stuck"
    # ---- 2026-10(小修4)：任务扫描前置校验——不在任务列表页先重导航一次再
    #      扫描(复用 at_task_list 同款判据；修不在列表页却 TASK-SCROLL
    #      滑两下误报 no_task) ----
    if not at_task_list(items):
        log_decision("PICK", text_list(items),
                     "首拍不在任务列表页 -> 先 goto_task_list 重导航一次再扫描", "ocr")
        nav = goto_task_list()
        if nav == "user_pause":
            return "user_pause"
        if nav == "screen_unreadable":
            return "unreadable"
        items, _ = ocr_texts()
        if not items:
            log_decision("PICK", [], "重导航后 OCR 为空，屏幕不可读", "ocr")
            return "unreadable"
    # ---- 2026-10(新版任务页)：任务页签到优先于任务行扫描(每轮 1 次；
    #      点击/复核后返回刷新的 items；复核 OCR 空则按屏幕不可读处理) ----
    items, _texts_now = _try_sign_in(items, text_list(items))
    if not items:
        return "unreadable"
    r = _scan_once(items, "首屏")
    if r:
        return r
    # ---- 2026-10(行级兜底)：拆词形态下 _scan_once 逐 token 匹配落空 -> 对
    #      当前屏做视频任务行检测，命中即点(不回滚不退出) ----
    r = _video_row_rescue(items, "首屏")
    if r:
        return r
    # ---- 2026-10(缺口2/滚动停稳)：任务行在首屏折叠线下 -> 半屏上滑重扫，
    #      每步等待页面停稳(连续两次 OCR 一致)再识别；全屏步进+立即 OCR 会
    #      截半行文字/跳行 -> 误判 no_task 提前退出(13:50:59 实测) ----
    scrolled = 0   # M3：实际滚动步数(no_task 返回前半屏反向滚回顶部)
    for scroll in range(1, TASK_SCROLL_MAX + 1):
        log_decision("TASK-SCROLL", [],
                     "首屏未发现可做的视频任务行 -> 半屏上滑重扫(第 %d/%d 次，等待停稳再识别)"
                     % (scroll, TASK_SCROLL_MAX), "ocr")
        items = _scroll_scan_step()
        scrolled += 1
        if not items:
            log_decision("TASK-SCROLL", [],
                         "第 %d 次滚动后 OCR 为空(屏幕不可读)，继续" % scroll, "ocr")
            continue
        r = _scan_once(items, "滚%d" % scroll)
        if r:
            return r
        r = _video_row_rescue(items, "滚%d" % scroll)
        if r:
            return r
    # ---- 2026-10(整页确认)：no_task 终判前从当前屏继续向下再扫
    #      PAGE_CONFIRM_SCANS 屏收集全部任务行——中途滚过/停稳截半等单屏
    #      漏检不构成判死依据；反向回滚顶部只是收尾动作，不是判死依据 ----
    for ci in range(1, PAGE_CONFIRM_SCANS + 1):
        log_decision("TASK-SCROLL", [],
                     "整页确认：主扫耗尽，向下再扫第 %d/%d 屏收集任务行"
                     % (ci, PAGE_CONFIRM_SCANS), "ocr")
        items = _scroll_scan_step()
        scrolled += 1
        if not items:
            continue
        r = _scan_once(items, "确认%d" % ci)
        if r:
            return r
        r = _video_row_rescue(items, "确认%d" % ci)
        if r:
            return r
    # M3：no_task 前半屏回滚到列表顶部——滚动后停在中部，主循环终态校验
    # at_task_list 可能因看不到列表特征而失败 -> 误 exit 2。半屏对称回滚
    # (全屏回滚会冲过头越过顶部；已放宽 at_task_list 判据 d/e 兜底)。
    if scrolled:
        log_decision("TASK-SCROLL", [],
                     "no_task：整页确认(主扫 %d+确认 %d 屏)无任何可做任务行 -> 半屏反向滑动 %d 次回滚到列表顶部(保证终态校验/exit 0)"
                     % (TASK_SCROLL_MAX, PAGE_CONFIRM_SCANS, scrolled), "ocr")
        for _ in range(scrolled):
            swipe_down_half()
            time.sleep(SLEEP_SWIPE)
    logging.info("未发现可做的视频任务行(整页确认)")
    return "no_task"


# ============================================================
# 九、退出路径与非杀恢复（R2/R8-trap/R-TRAP 共用）
# ============================================================
def _mark_recover(ok):
    """Task#21(B2)：更新非杀恢复连续无变化计数。

    ok=True  -> 归零(本次恢复动作后页面确已变化/切回成功)；
    ok=False -> +1(完整降级链走完页面仍与恢复前相同，假成功)。
    """
    global _RECOVER_FAIL_STREAK
    _RECOVER_FAIL_STREAK = 0 if ok else _RECOVER_FAIL_STREAK + 1
    return _RECOVER_FAIL_STREAK


def recover_to_xianyu(reason):
    """非杀恢复原语（用户指示，最高优先级）：常规绝不 kill 闲鱼进程。

    唯一例外(用户规则 v15)：闲鱼/淘宝恢复循环达 XY_KILL_AFTER_LOOP(5) 次仍
    脱不了困 -> 破例 kill 闲鱼进程后重新 launch 冷启动脱困(见函数开头
    RECOVER-KILL-XY 分支)。

    reason 仅用于日志标识触发场景。降级链见 _recover_chain_once。

    Task#21(B2) 假成功修复：v5 实测 RECOVER-HOME(wake_and_home+launch)后
    屏幕仍是同一广告页(launch 只是把同一 WebView 切回前台)，旧逻辑只判
    「屏幕可读」即报非杀恢复完成 -> 3 轮导航重试原地循环 exit 2。现在：
      - 每级动作后用 _texts_similar(阈值0.7)复核页面是否变化；
      - RECOVER-HOME 后页面与恢复前相同 -> 判该级失败，立即回到 b 分支
        重试一整轮(此时 B1 的 _find_ad_close OCR-X 应命中)；
      - 完整降级链连续 RECOVER_NOCHANGE_LIMIT(2) 次仍无变化 -> 返回 False，
        上层记 round_timeout/nav_failed，不再无限循环。
    返回 True=恢复动作已生效(页面已变化/已切回)；False=连续无变化耗尽。
    坐标来源仍仅限 OCR 运行时点位/AX 中心点(合规)。
    """
    # ---- 用户规则(v15)：闲鱼/淘宝反复拉扉、恢复循环达 XY_KILL_AFTER_LOOP(5)
    #      次仍脱不了困(含卡在淘宝广告 webview 找不到关闭 X、或漂到桌面/设置
    #      页拉不回闲鱼) -> 破例 kill 闲鱼进程后重新 launch 冷启动脱困。这是
    #      『禁止杀闲鱼后台』的唯一例外，绝不无限循环。两种计数任一达上限即触发：
    #        _RECOVER_STUCK_STREAK  单轮/单导航内 recover 调用累计(卡广告 webview
    #                               时闲鱼仍在前台，故必须独立于前台判定计数)；
    #        _XY_NOT_FOREGROUND_STREAK 连续『闲鱼不在前台』(漂到桌面/外部 App)。----
    global _XY_NOT_FOREGROUND_STREAK, _RECOVER_STUCK_STREAK
    _RECOVER_STUCK_STREAK += 1
    bundle_fg, _name_fg = frontmost()
    if bundle_fg and "fleamarket" in bundle_fg:
        _XY_NOT_FOREGROUND_STREAK = 0
    else:
        _XY_NOT_FOREGROUND_STREAK += 1
    if (_RECOVER_STUCK_STREAK >= XY_KILL_AFTER_LOOP
            or _XY_NOT_FOREGROUND_STREAK >= XY_KILL_AFTER_LOOP):
        if _check_user_pause():   # 任务2：接管中绝不杀闲鱼，中断恢复交上层处理
            return False
        log_decision("RECOVER-KILL-XY", [],
                     "恢复(%s)：闲鱼/淘宝恢复循环已达上限(累计recover=%d, 闲鱼不在前台=%d, "
                     "上限%d) -> 破例 kill 闲鱼进程后重新 launch 冷启动脱困(不再无限循环)"
                     % (reason, _RECOVER_STUCK_STREAK, _XY_NOT_FOREGROUND_STREAK,
                        XY_KILL_AFTER_LOOP), "ax")
        log_warning("RECOVER-KILL-XY",
                    "恢复循环达上限(%d)，破例 kill 闲鱼后冷启动脱困" % XY_KILL_AFTER_LOOP,
                    "recover")
        if not _DRY_RUN:
            mcp_call("kill_app", {"bundle_id": BUNDLE_XIANYU})
            time.sleep(SLEEP_EXIT)
            mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
        else:
            logging.info("[DRY-RUN] 本应 kill_app(%s)+launch 闲鱼(恢复循环超上限破例)",
                         BUNDLE_XIANYU)
        time.sleep(SLEEP_LAUNCH)
        _RECOVER_STUCK_STREAK = 0
        _XY_NOT_FOREGROUND_STREAK = 0
        _mark_recover(True)
        return True
    if _RECOVER_FAIL_STREAK >= RECOVER_NOCHANGE_LIMIT:
        log_decision("RECOVER-FAIL", [],
                     "恢复(%s)：完整降级链已连续 %d 次页面无变化(>=上限%d) -> 判失败"
                     "(不再无限循环，交由上层记 round_timeout/nav_failed)"
                     % (reason, _RECOVER_FAIL_STREAK, RECOVER_NOCHANGE_LIMIT), "见上")
        log_warning("RECOVER-FAIL",
                    "非杀恢复失败(完整降级链连续 %d 次无变化)，上层将记 round_timeout/nav_failed"
                    % _RECOVER_FAIL_STREAK, "recover")
        return False
    if _recover_chain_once(reason):
        return True
    # ---- 用户要求：卡住时自动发截图给云端多模态模型识别逃路 ----
    if _check_user_pause():   # 任务2：接管中不问 LLM 不重试，直接返回失败
        return False
    # 第一遍完整降级链无变化 -> 强制问 LLM(force 绕过节流，重入保护防嵌套)，
    # 模型动作过双闸后执行，复核页面变化即恢复成功
    global _RECOVER_LLM_BUSY
    if _LLM_ENABLED and not _RECOVER_LLM_BUSY:
        _RECOVER_LLM_BUSY = True
        try:
            items_r, _ = ocr_texts()
            texts_r = text_list(items_r)
            log_decision("RECOVER-LLM", texts_r,
                         "恢复(%s)：完整降级链一遍无效 -> 截图发云端多模态模型识别逃路"
                         % reason, "llm")
            sig, _eff = llm_fallback_decide_and_act(items_r, texts_r, "RECOVER",
                                                    force=True)
            if sig != "restart":
                time.sleep(SLEEP_EXIT)
                items_r2, _ = ocr_texts()
                texts_r2 = text_list(items_r2)
                if not _texts_similar(texts_r, texts_r2):
                    log_decision("RECOVER-LLM", texts_r2,
                                 "恢复(%s)：LLM 逃路动作后页面已变化，恢复成功"
                                 % reason, "llm")
                    _mark_recover(True)
                    return True
        except Exception as exc:   # LLM 异常不得中断恢复主链
            logging.warning("[LLM] 恢复咨询异常: %s", exc)
        finally:
            _RECOVER_LLM_BUSY = False
    # 重试前归零计数，避免同一次调用内自锁死
    _mark_recover(True)
    log_decision("RECOVER-RETRY", [],
                 "恢复(%s)：本遍完整降级链页面均无变化 -> 立即重试一遍降级链"
                 "(B1 OCR 关闭标记应命中)" % reason, "见上")
    if _recover_chain_once(reason):
        return True
    if _RECOVER_FAIL_STREAK >= RECOVER_NOCHANGE_LIMIT:
        log_decision("RECOVER-FAIL", [],
                     "恢复(%s)：完整降级链连续 %d 次页面无变化 -> 返回失败，"
                     "上层记 round_timeout/nav_failed，不再无限循环"
                     % (reason, _RECOVER_FAIL_STREAK), "见上")
        log_warning("RECOVER-FAIL",
                    "非杀恢复失败(连续 %d 次无变化)，上层将记 round_timeout/nav_failed"
                    % _RECOVER_FAIL_STREAK, "recover")
        return False
    return True


def _recover_chain_once(reason):
    """完整降级链一遍（每步 log_decision RECOVER-*，每级动作后复核页面变化）：
      a. 前台是外部 App -> 等 SLEEP_CROSS_APP(10) 秒 -> kill 外部 App
         (kill_app 仅允许用于外部 App，闲鱼绝不杀) -> launch_app 闲鱼切回前台；
      b. 前台是闲鱼但卡住 -> b1 OCR 关闭标记点位(_find_ad_close，Task#21 B1
         接入；2026-10：合并体『<X』走拆分点击，另接入左上箭头规则与左上
         局部复扫，RC1/RC2) -> b2 AX 返回/关闭控件中心点 -> b3 下滑关弹层
         (swipe_down_close) -> b4 iOS 左边缘右滑系统返回手势(webview 通用)，
         每步后 _texts_similar 复核，页面变化即成功；
      c. UI 恢复全部无效 -> wake_and_home(auto) 回桌面 -> launch_app 闲鱼
         (前台唤起后台存活进程，不杀进程) -> 复核：屏幕可读且页面与恢复前
         不同才算成功(B2)；页面未变化判该级失败(假成功拦截)。2026-10(C4)：
         c 级抽为 _recover_home_phase 共用(陷阱页加速脱困直接调用)。
    返回 True=某级复核到页面变化/切回成功；False=走完 c 级页面仍无变化
    (_RECOVER_FAIL_STREAK 已 +1)。
    """
    _write_state_file(phase="recover")   # 2026-10(小修3)：恢复链入口刷新面板状态
    # ---- a. 外部 App 前台：等 10 秒杀外部 App(仅此可杀)，切回闲鱼 ----
    bundle, name = frontmost()
    if bundle and "fleamarket" not in bundle and bundle != BUNDLE_SPRINGBOARD:
        if _check_user_pause():   # 任务2：接管暂停则不杀外部 App，中断恢复流程
            return False
        log_decision("RECOVER-EXT", [],
                     "恢复(%s)：前台=外部 App %s(%s)，等 %d 秒后杀外部 App(仅外部 App 可杀)"
                     "并切回闲鱼" % (reason, name or "?", bundle, SLEEP_CROSS_APP), "ax")
        time.sleep(SLEEP_CROSS_APP)
        if not _DRY_RUN:
            mcp_call("kill_app", {"bundle_id": bundle})
            time.sleep(SLEEP_EXIT)
            mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
        else:
            logging.info("[DRY-RUN] 本应 kill_app(%s)+launch 闲鱼", bundle)
        time.sleep(SLEEP_LAUNCH)
        _mark_recover(True)
        return True

    # ---- b. 前台是闲鱼(或屏幕不可读)：UI 恢复三级降级，每步复核 ----
    _write_state_file(phase="recover")   # 2026-10(小修3)：b 级步进刷新面板状态
    items0, wh0 = ocr_texts()
    texts0 = text_list(items0)
    _tap_coord_reset()   # 2026-10(C3)：恢复流程级同坐标连点计数归零
    if _check_user_pause():   # 任务2：接管中不执行 UI 级恢复点击，中断恢复流程
        return False
    # b1: OCR 关闭标记点位（Task#21 B1：_find_ad_close 先陷阱页左上角严格
    # 窗口，未命中且整屏含广告/弹层特征时放宽匹配(X 形状变体全集+右上角
    # 优先窗口)；再未命中则右上角局部复扫(region 低置信度抓漏识小 X)。）
    # 2026-10(RC1/RC2)：命中为箭头+X 合并体时改走拆分点击(不点几何中心)；
    # 另接入左上角箭头规则(_find_topleft_arrow_close)与左上局部复扫
    # (_rescan_topleft_close)；所有点击过同坐标连点守卫(C3)
    close_it = _find_ad_close(items0, texts0, wh0)
    if close_it and _is_arrow_x_combo(close_it.get("text")):
        log_decision("RECOVER-UI", texts0,
                     "恢复(%s)：关闭标记为箭头+X 合并体『%s』，走拆分点击(不点几何中心)"
                     % (reason, close_it.get("text")), "见下")
        if _tap_merged_arrow_split(close_it, "RECOVER-UI", texts0, wh0):
            log_decision("RECOVER-UI", texts0,
                         "恢复(%s)：合并体拆分点击后页面已变化，UI 恢复成功" % reason, "ocr")
            _mark_recover(True)
            return True
        close_it = None        # 拆不开，继续降级链
    if close_it is None:
        arrow_it, arrow_kind = _find_topleft_arrow_close(items0, texts0, wh0)
        if arrow_it and arrow_kind == "merged":
            if _tap_merged_arrow_split(arrow_it, "RECOVER-UI", texts0, wh0):
                log_decision("RECOVER-UI", texts0,
                             "恢复(%s)：左上合并体拆分点击后页面已变化，UI 恢复成功"
                             % reason, "ocr")
                _mark_recover(True)
                return True
        elif arrow_it:
            close_it = arrow_it    # 单独箭头/『＜返回』类：走下方统一点击
    if close_it is None:
        close_it = _rescan_topright_close(texts0)
        if close_it:
            log_decision("RECOVER-UI", texts0,
                         "恢复(%s)：整屏未命中关闭标记，右上角局部复扫命中『%s』"
                         "@(%s,%s)" % (reason, close_it.get("text"),
                                       close_it.get("x"), close_it.get("y")),
                         "ocr")
    if close_it is None:
        # 2026-10(A4)：左上局部复扫——拆合并体/抓漏识箭头(RC1/RC2)
        close_it = _rescan_topleft_close(texts0)
        if close_it:
            log_decision("RECOVER-UI", texts0,
                         "恢复(%s)：整屏未命中，左上角局部复扫命中『%s』@(%s,%s)"
                         % (reason, close_it.get("text"), close_it.get("x"),
                            close_it.get("y")), "ocr")
    if close_it is None:
        close_it = find_text(items0, "返回", exact=True) \
            or find_text(items0, "关闭", exact=True)
    if close_it:
        allowed, cnt = _tap_coord_allowed(close_it.get("x"), close_it.get("y"))
        if not allowed:
            log_decision("RECOVER-UI", texts0,
                         "恢复(%s)：『%s』@(%s,%s) 同坐标已点 %d 次达上限，降下一级"
                         % (reason, close_it.get("text"), close_it.get("x"),
                            close_it.get("y"), cnt), "见下")
        else:
            _tap_coord_record(close_it.get("x"), close_it.get("y"))
            _tap(close_it.get("x"), close_it.get("y"))
            log_decision("RECOVER-UI", texts0,
                         "恢复(%s)：点 OCR『%s』@(%s,%s)，复核页面变化"
                         % (reason, close_it.get("text"), close_it.get("x"),
                            close_it.get("y")), "ocr")
            time.sleep(SLEEP_EXIT)
            if _check_user_pause():   # 任务2：接管暂停则中断，不再复核升级
                return False
            _items1, _wh1 = ocr_texts()
            texts1 = text_list(_items1)
            if not _texts_similar(texts0, texts1):
                log_decision("RECOVER-UI", texts1,
                             "恢复(%s)：OCR 点击后页面已变化，UI 恢复成功" % reason, "ocr")
                _mark_recover(True)
                return True
    # b2: AX 返回/关闭控件中心点
    el, matched = ax_find(EXIT_AX_CLOSE_KEYS)
    if el:
        tap_ax_center(el)
        log_decision("RECOVER-UI", texts0,
                     "恢复(%s)：AX 控件『%s』中心点点击，复核页面变化"
                     % (reason, matched), "ax")
        time.sleep(SLEEP_EXIT)
        if _check_user_pause():   # 任务2：接管暂停则中断，不再复核升级
            return False
        _items2, _wh2 = ocr_texts()
        texts2 = text_list(_items2)
        if not _texts_similar(texts0, texts2):
            log_decision("RECOVER-UI", texts2,
                         "恢复(%s)：AX 点击后页面已变化，UI 恢复成功" % reason, "ax")
            _mark_recover(True)
            return True
    # b3: 下滑关闭弹层（手势，按比例合规）——用户规则(v15)：先用下滑，尽量少用
    #     iOS 左边缘返回手势(它容易把 App 退到桌面/其它 App 反而更难恢复)
    swipe_down_close()
    log_decision("RECOVER-UI", texts0,
                 "恢复(%s)：下滑关闭弹层，复核页面变化" % reason, "ratio-swipe")
    time.sleep(SLEEP_EXIT)
    if _check_user_pause():   # 任务2：接管暂停则中断，不再复核升级
        return False
    _items3, _wh3 = ocr_texts()
    texts3 = text_list(_items3)
    if not _texts_similar(texts0, texts3):
        log_decision("RECOVER-UI", texts3,
                     "恢复(%s)：下滑后页面已变化，UI 恢复成功" % reason, "ratio-swipe")
        _mark_recover(True)
        return True
    # b4: iOS 左边缘右滑系统返回手势(最后手段，尽量少用；H5 webview/原生导航
    #     栈通用逃生，v7 实测拼多多转账陷阱 webview 上仅系统手势可 pop)
    swipe_ios_back()
    log_decision("RECOVER-BACK", texts0,
                 "恢复(%s)：iOS 左边缘右滑系统返回手势(最后手段)，复核页面变化" % reason,
                 "ratio-swipe")
    time.sleep(SLEEP_EXIT)
    if _check_user_pause():   # 任务2：接管暂停则中断，不再复核升级
        return False
    _items4, _wh4 = ocr_texts()
    texts4 = text_list(_items4)
    if not _texts_similar(texts0, texts4):
        log_decision("RECOVER-BACK", texts4,
                     "恢复(%s)：左边缘返回后页面已变化，UI 恢复成功" % reason,
                     "ratio-swipe")
        _mark_recover(True)
        return True

    # ---- c. UI 恢复全部无效：回桌面 + launch_app 前台唤起(不杀进程) ----
    # 2026-10(C4)：c 级抽为 _recover_home_phase 共用(陷阱页加速脱困直接调用，
    # 不再重走 b1~b4 中间步骤)
    if _check_user_pause():   # 任务2：接管中不执行回桌面+launch 级恢复
        return False
    return _recover_home_phase(reason, texts0)


def _recover_home_phase(reason, texts0):
    """恢复链 c 级（2026-10(C4) 从 _recover_chain_once 抽出共用）：UI 恢复全部
    无效 -> wake_and_home(auto) 回桌面 + launch_app 闲鱼(前台唤起，不杀进程)
    -> 复核页面确已变化(Task#21 B2：与恢复前相同判假成功该级失败)。
    供 _recover_chain_once c 级与陷阱页加速脱困(_trap_fast_escape)直接调用。
    返回 True=页面已变化/屏幕不可读(交 ensure_awake)；False=假成功。
    """
    _write_state_file(phase="recover")   # 2026-10(小修3)：c 级入口刷新面板状态
    if _check_user_pause():   # 任务2：接管中不执行 wake/launch 级恢复
        return False
    log_decision("RECOVER-HOME", texts0,
                 "恢复(%s)：UI 恢复全部无效 -> wake_and_home(auto) 回桌面 +"
                 " launch_app 闲鱼(前台唤起，不杀进程)" % reason, "ax")
    if not _DRY_RUN:
        wake_res = mcp_call("wake_and_home", {"sequence": "auto"})
        if "__error__" in wake_res:
            logging.warning("wake_and_home 失败(%s)，退回仅 launch_app 唤起",
                            wake_res["__error__"])
        time.sleep(SLEEP_WAKE)
        mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
    else:
        logging.info("[DRY-RUN] 本应 wake_and_home(auto)+launch_app(%s)", BUNDLE_XIANYU)
    time.sleep(SLEEP_LAUNCH)
    if _check_user_pause():   # 任务2：接管暂停则中断，不再复核
        return False
    items4, _ = ocr_texts()
    texts4 = text_list(items4)
    # Task#21(B2)：唤起后必须复核页面确已变化——launch 可能只是把同一
    # WebView 广告页切回前台(假成功)；仅「屏幕可读」不再判恢复完成
    if not texts4:
        log_decision("RECOVER-HOME", texts4,
                     "恢复(%s)：唤起后屏幕仍不可读，交由 ensure_awake 唤醒重试逻辑"
                     % reason, "ax")
        _mark_recover(True)
        return True
    if _texts_similar(texts0, texts4):
        streak = _mark_recover(False)
        log_decision("RECOVER-HOME", texts4,
                     "恢复(%s)：唤起后页面与恢复前相同(launch 只是把同一页面切回"
                     "前台，假成功拦截) -> 判该级失败(连续%d/%d次无变化)"
                     % (reason, streak, RECOVER_NOCHANGE_LIMIT), "ax")
        return False
    log_decision("RECOVER-HOME", texts4,
                 "恢复(%s)：唤起后屏幕可读且页面已变化，非杀恢复完成" % reason, "ax")
    _mark_recover(True)
    return True


def _trap_fast_escape(texts0):
    """2026-10(C4)：陷阱页加速脱困——对 <X/拆分点击无效 TRAP_ESCAPE_INEFF_LIMIT(2)
    次后跳过 UI 级恢复中间步骤(b1~b4)：先 swipe_ios_back 左边缘右滑返回，
    仍失败直接走恢复链 c 级(_recover_home_phase：wake_and_home+launch)，
    不再耗满 150s 才 FORCE-EXIT。
    返回 True=陷阱已脱(页面变化/唤起成功)；False=两步均失败(上层记超时)。"""
    log_decision("R-TRAP", texts0,
                 "陷阱加速脱困：iOS 左边缘右滑返回手势(跳过 UI 级恢复中间步骤)",
                 "ratio-swipe")
    swipe_ios_back()
    time.sleep(SLEEP_EXIT)
    if _check_user_pause():   # 任务2：接管暂停则中断加速脱困
        return False
    items_bk, _ = ocr_texts()
    texts_bk = text_list(items_bk)
    if not _trap_page_in(texts_bk):
        log_decision("R-TRAP", texts_bk,
                     "陷阱加速脱困：左边缘返回后陷阱特征消失，交回规则循环", "ratio-swipe")
        _mark_recover(True)
        return True
    log_decision("R-TRAP", texts_bk,
                 "陷阱加速脱困：左边缘返回仍陷阱 -> 直接走恢复链 c 级"
                 "(wake_and_home+launch)", "recover")
    if _check_user_pause():   # 任务2：接管暂停则中断加速脱困
        return False
    return _recover_home_phase("R-TRAP 陷阱加速脱困", texts_bk)


def exit_ad_page(items, prefer_close=False):
    """广告/倒计时页退出——2026-10(任务未完成就想退出)包装层：置位全局
    _EXITING(退出意图标记)后委托 _exit_ad_page_inner 执行完整降级链，
    finally 复位。规则链据此识别"当前处于退出流程内"：R-STAY 挽留弹窗
    改点『坚持退出』(EXIT-CONFIRM)、关闭闸 _dwell_hold 直接放行(退出意图
    不拦)。行为与旧版完全一致。
    """
    global _EXITING
    _EXITING = True
    try:
        return _exit_ad_page_inner(items, prefer_close=prefer_close)
    finally:
        _EXITING = False


def _exit_ad_page_inner(items, prefer_close=False):
    """广告/倒计时页退出（零硬坐标多级降级）：
    1) Task#21(B1)：OCR 关闭标记(_find_ad_close，X 形状变体全集+右上角
       优先窗口，广告/弹层特征门控) -> 其运行时 tap 点，优先于 AX；
       2026-10(A5/RC1)：命中为箭头+X 合并体(rect 宽>32pt)时不点几何中心，
       改走 _tap_merged_arrow_split 拆分点击(复扫拆独立 ×/X -> 右端 -> 左端)；
    2) 2026-10(A6/RC2)：左上角箭头规则(_find_topleft_arrow_close，单独箭头/
       箭头+返回/关闭组合体，广告/落地页特征门控)——合并体走拆分点击，
       其余点其运行时 tap 点；
    3) 2026-10：右上角局部复扫(_rescan_topright_close，region 低置信度
       抓整屏 OCR 漏识的小 X) -> 其运行时 tap 点；
    3b) 2026-10(A4)：左上角局部复扫(_rescan_topleft_close，拆合并体/抓漏
       识箭头) -> 其运行时 tap 点；
    4) OCR『跳过』tap 点；
    5) AX 树 ax_find 关闭/返回类控件 -> 其运行时中心点 tap_screen（AX 语义定位）；
       prefer_close=False 先找返回类(如导航页)，True 先找关闭类(如广告弹窗)；
       2026-10(C4)：单字符关键词只精确匹配(ax_find 内部)，不再误中商品标题；
    5b) 2026-10(A)：左上角图形返回箭头定点探测(_probe_topleft_back，OCR/AX
       均无退出控件+左上窗口零 OCR token+广告/陷阱上下文时按实测比例点图形 ‹)；
    6) 2026-10 最后手段：右上角定点兜底——仅当复扫/AX 均失败且整屏含
       广告/弹层特征时，_probe_topright_close 两次定点探测(0.90W,0.085H)
       →(0.915W,0.095H)(probe 自身 2 次上限+连点守卫+滤噪复核，A-右上
       改造前为一次性 tap(0.915W,0.095H))。这是与滑动手势比例坐标同级的
       受控例外(点击类本禁比例坐标)：失败不再重试，直接走恢复；
    7) 均无 -> recover_to_xianyu 非杀恢复脱困：成功返回 'recover:xianyu'；
       Task#21(B2)：恢复失败(完整降级链连续无变化)返回 'recover:failed'，
       调用方据此结束本轮/本次导航，不再原地循环。
    2026-10(C3)：1)~4) 的每次点击均过同坐标连点守卫(_tap_coord_allowed，
    同一坐标本流程至多 2 次)，超限记日志直接降下一级。
    Bug4：本函数内部为独立二次查询（AX 树不稳定，可能与调用方预检结论不同），
    复查 OCR/AX 均无控件时直接 recover_to_xianyu，不摇摆；R10 升级路径已改为
    调用方在同一份 AX/OCR 快照上自行决策，不再经过本函数。
    """
    global _TOPLEFT_PROBE_USED, _TOPRIGHT_PROBE_USED
    texts = text_list(items)
    ratio_fallback_used = False   # 最后手段一次性兜底标记(本函数本次调用至多进一次)
    _tap_coord_reset()   # C3：同坐标连点计数按本流程归零
    _TOPLEFT_PROBE_USED = 0   # 2026-10(A)：左上图形箭头探测计数按本流程归零
    _TOPRIGHT_PROBE_USED = 0  # 2026-10(A-右上)：右上图形关闭X探测计数按本流程归零
    # 第一级：_find_ad_close（合并体『<X』走拆分点击，RC1）
    close_it = _find_ad_close(items, texts)
    if close_it and _is_arrow_x_combo(close_it.get("text")):
        log_decision("EXIT", texts,
                     "关闭标记为箭头+X 合并体『%s』@(%s,%s)，走拆分点击(不点几何中心)"
                     % (close_it.get("text"), close_it.get("x"),
                        close_it.get("y")), "见下")
        if _tap_merged_arrow_split(close_it, "EXIT", texts):
            return "ocr:合并体拆分"
        close_it = None        # 拆不开，继续降级链
    if close_it:
        allowed, cnt = _tap_coord_allowed(close_it.get("x"), close_it.get("y"))
        if not allowed:
            log_decision("EXIT", texts,
                         "关闭标记『%s』@(%s,%s) 同坐标已点 %d 次达上限(±%dpt)，降下一级"
                         % (close_it.get("text"), close_it.get("x"),
                            close_it.get("y"), cnt, TAP_REPEAT_TOLERANCE), "见下")
        else:
            _tap_coord_record(close_it.get("x"), close_it.get("y"))
            _tap(close_it.get("x"), close_it.get("y"))
            log_decision("EXIT", texts,
                         "点 OCR 关闭标记『%s』@(%s,%s)(B1，优先于 AX)"
                         % (close_it.get("text"), close_it.get("x"),
                            close_it.get("y")), "ocr")
            return "ocr:%s" % (close_it.get("text") or "").strip()
    # 第二级(A6/RC2)：左上角箭头规则——合并体拆分，单独箭头/『＜返回』类点其 tap 点
    arrow_it, arrow_kind = _find_topleft_arrow_close(items, texts)
    if arrow_it:
        if arrow_kind == "merged":
            if _tap_merged_arrow_split(arrow_it, "EXIT", texts):
                return "ocr:箭头合并体拆分"
        else:
            allowed, cnt = _tap_coord_allowed(arrow_it.get("x"), arrow_it.get("y"))
            if not allowed:
                log_decision("EXIT", texts,
                             "左上箭头『%s』@(%s,%s) 同坐标已点 %d 次达上限，降下一级"
                             % (arrow_it.get("text"), arrow_it.get("x"),
                                arrow_it.get("y"), cnt), "见下")
            else:
                _tap_coord_record(arrow_it.get("x"), arrow_it.get("y"))
                _tap(arrow_it.get("x"), arrow_it.get("y"))
                log_decision("EXIT", texts,
                             "左上角箭头规则命中『%s』@(%s,%s)，点击"
                             % (arrow_it.get("text"), arrow_it.get("x"),
                                arrow_it.get("y")), "ocr")
                return "ocr:%s" % (arrow_it.get("text") or "").strip()
    # 第三级：右上角局部复扫（整屏 OCR 漏识小 X 的二次机会）
    close_it = _rescan_topright_close(texts)
    if close_it:
        allowed, cnt = _tap_coord_allowed(close_it.get("x"), close_it.get("y"))
        if allowed:
            _tap_coord_record(close_it.get("x"), close_it.get("y"))
            _tap(close_it.get("x"), close_it.get("y"))
            log_decision("EXIT", texts,
                         "整屏未命中关闭标记，右上角局部复扫命中『%s』@(%s,%s)，点击"
                         % (close_it.get("text"), close_it.get("x"),
                            close_it.get("y")), "ocr")
            return "ocr:%s" % (close_it.get("text") or "").strip()
        log_decision("EXIT", texts,
                     "右上角复扫命中『%s』但同坐标连点达上限(%d次)，降下一级"
                     % (close_it.get("text"), cnt), "见下")
    # 第三级补(A4/RC1)：左上角局部复扫——拆合并体/抓漏识箭头
    close_it = _rescan_topleft_close(texts)
    if close_it:
        allowed, cnt = _tap_coord_allowed(close_it.get("x"), close_it.get("y"))
        if allowed:
            _tap_coord_record(close_it.get("x"), close_it.get("y"))
            _tap(close_it.get("x"), close_it.get("y"))
            log_decision("EXIT", texts,
                         "整屏未命中，左上角局部复扫命中『%s』@(%s,%s)，点击"
                         % (close_it.get("text"), close_it.get("x"),
                            close_it.get("y")), "ocr")
            return "ocr:%s" % (close_it.get("text") or "").strip()
        log_decision("EXIT", texts,
                     "左上角复扫命中『%s』但同坐标连点达上限(%d次)，降下一级"
                     % (close_it.get("text"), cnt), "见下")
    skip = find_skip(items)
    if skip:
        allowed, cnt = _tap_coord_allowed(skip.get("x"), skip.get("y"))
        if allowed:
            _tap_coord_record(skip.get("x"), skip.get("y"))
            _tap(skip.get("x"), skip.get("y"))
            log_decision("EXIT", texts,
                         "点 OCR『跳过』@(%s,%s)" % (skip.get("x"), skip.get("y")), "ocr")
            return "ocr:跳过"
        log_decision("EXIT", texts,
                     "『跳过』@(%s,%s) 同坐标连点达上限(%d次)，降下一级"
                     % (skip.get("x"), skip.get("y"), cnt), "见下")
    keys = EXIT_AX_CLOSE_KEYS if prefer_close else EXIT_AX_BACK_KEYS
    el, matched = ax_find(keys)
    if el:
        cx, cy = el.get("center") or (None, None)
        allowed, cnt = _tap_coord_allowed(cx, cy)
        if allowed:
            _tap_coord_record(cx, cy)
            tap_ax_center(el)
            log_decision("EXIT", texts,
                         "AX 控件『%s』(type=%s, clickable=%s) 中心点点击"
                         % (matched, el.get("type"), el.get("clickable")), "ax")
            return "ax:%s" % matched
        log_decision("EXIT", texts,
                     "AX 控件『%s』中心点同坐标连点达上限(%d次)，降下一级"
                     % (matched, cnt), "见下")
    # 5c) 2026-10(任务未完成就想退出)：链内挽留弹窗——退出意图明确(_EXITING)时，
    #     遇『确定退出吗』/『确定放弃吗』+『坚持退出』组合直接点『坚持退出』后
    #     复核(页面变化即成功返回)；无该 token 不点，继续降级链(5b/6/7)。
    #     防链内弹窗卡死：弹窗盖住底层页面时 OCR 找不到关闭标记/箭头，旧链
    #     会一路空转到底层非杀恢复(实测 17:45 迷路根因之一)。
    if _exit_confirm_in(texts):
        quit_it = _find_norm_token(items, EXIT_QUIT_TOKEN)
        if quit_it:
            allowed, cnt = _tap_coord_allowed(quit_it.get("x"), quit_it.get("y"))
            if allowed:
                _tap_coord_record(quit_it.get("x"), quit_it.get("y"))
                _tap(quit_it.get("x"), quit_it.get("y"))
                log_decision("EXIT-CONFIRM", texts,
                             "链内挽留弹窗：点『坚持退出』@(%s,%s)完成退出"
                             % (quit_it.get("x"), quit_it.get("y")), "ocr")
                time.sleep(SLEEP_EXIT)
                if _check_user_pause():   # H1：接管中不继续复核，交上层处理
                    return "user_interrupted"
                items_chk, _ = ocr_texts()
                if not _texts_similar(texts, text_list(items_chk)):
                    return "ocr:坚持退出"
    # 5b) 2026-10(A)：左上角图形返回箭头定点探测——OCR/复扫/AX 均无退出控件
    #     时，若整屏含广告/陷阱上下文且左上窗口零 token，按实测比例点图形 ‹
    #     (受控例外同级右上比例兜底；成功即退出，失败继续走下方兜底/恢复)
    if _probe_topleft_back(items, texts):
        return "topleft:graphic_probe"
    # 2026-10：最后手段兜底（严格受控：右上角复扫/AX 均失败+广告特征门控+
    # 本函数本次调用尚未用过；A-右上改造：原一次性 (0.915W,0.095H) 裸点击
    # 升级为 _probe_topright_close 两次定点探测(0.90W,0.085H)→(0.915W,0.095H)，
    # probe 自身 2 次上限+连点守卫+滤噪复核，等价覆盖原坐标；失败不重试
    # 直接走恢复）
    if _ad_page_context(texts) and not ratio_fallback_used:
        ratio_fallback_used = True
        if _check_user_pause():   # H1：接管暂停/停止则中断，交上层按用户中断处理
            return "user_interrupted"
        # 两次定点机会：第 1 次折中点；无变化第 2 次对准历史实测坐标
        if _probe_topright_close(items, texts) or _probe_topright_close(items, texts):
            return "ratio:右上角兜底"
        log_decision("EXIT", texts,
                     "右上角图形X定点探测(2次)均未命中，不再重试，直接走非杀恢复",
                     "recover")
    if _check_user_pause():   # H1：接管中不执行非杀恢复，交上层按用户中断处理
        return "user_interrupted"
    ok = recover_to_xianyu("exit_ad_page OCR/AX 均无退出控件")
    if not ok:
        if _USER_INTERRUPT:
            # H1：recover_to_xianyu 被 pause/stop 中断(非真实恢复失败)
            return "user_interrupted"
        log_decision("EXIT", texts,
                     "OCR/AX 均无退出控件且非杀恢复失败(页面连续无变化)，"
                     "返回 recover:failed 交由上层结束本轮/导航", "recover")
        return "recover:failed"
    log_decision("EXIT", texts,
                 "OCR/AX 均无退出控件，非杀恢复(recover_to_xianyu，见上)", "recover")
    return "recover:xianyu"


def force_exit():
    """单轮超时强制退出：recover_to_xianyu 非杀恢复脱困，再重导航回任务列表。

    Task#21(B2)：非杀恢复失败(页面连续无变化)时不再盲目重导航，由调用方
    记 round_timeout 后重新识别。
    """
    logging.warning("强制退出：非杀恢复(recover_to_xianyu，绝不杀闲鱼)")
    log_decision("FORCE-EXIT", [], "单轮超时，非杀恢复脱困(recover_to_xianyu)", "recover")
    if not recover_to_xianyu("FORCE-EXIT 单轮超时"):
        log_decision("FORCE-EXIT", [],
                     "非杀恢复失败(页面连续无变化)，跳过重导航，交由上层记 round_timeout",
                     "recover")
        return
    goto_task_list()


# ============================================================
# 十、云端多模态 LLM 兜底决策层（--llm-fallback，默认关）
#     规则(R1~R10/导航链)连续无命中或页型无法识别时，截图问云端多模态
#     模型要一个动作决策；tap_text 执行前过双闸(存在性+黑名单)；
#     任何 LLM 异常都安全降级(recover_to_xianyu/exit_ad_page)，绝不中断主流程。
#     详见文件头专章与 llm_config.json 模板。
# ============================================================
def load_llm_config():
    """读取并校验 LLM 兜底配置（仅启动时调用一次，WARNING 至多一次）。

    读取顺序：环境变量 XIANYU_LLM_CONFIG 指定的路径 -> 脚本同目录
    llm_config.json。字段 api_base/api_key/model 任一缺失，或 api_key
    仍为模板占位符 -> 配置无效，WARNING 一次并返回 False（LLM 兜底禁用）；
    有效则写入全局 _LLM_CFG 并返回 True。
    """
    global _LLM_CFG
    path = os.environ.get(LLM_CONFIG_ENV) or ""
    if path:
        logging.info("[LLM] 配置来源: 环境变量 %s=%s", LLM_CONFIG_ENV, path)
    else:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            LLM_CONFIG_FILENAME)
        logging.info("[LLM] 配置来源: 脚本同目录 %s", path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        logging.warning("[LLM] 配置文件不存在(%s) -> LLM 兜底禁用", path)
        return False
    except Exception as e:
        logging.warning("[LLM] 配置文件读取/解析失败(%s): %s -> LLM 兜底禁用", path, e)
        return False
    if not isinstance(cfg, dict):
        logging.warning("[LLM] 配置文件顶层必须是 JSON 对象 -> LLM 兜底禁用")
        return False
    api_base = (cfg.get("api_base") or "").strip()
    api_key = (cfg.get("api_key") or "").strip()
    model = (cfg.get("model") or "").strip()
    if not api_base or not api_key or not model:
        logging.warning("[LLM] 配置字段缺失(api_base/api_key/model 需齐全) -> LLM 兜底禁用")
        return False
    if api_key == LLM_KEY_PLACEHOLDER:
        logging.warning("[LLM] api_key 仍为模板占位符，未填真实 KEY -> LLM 兜底禁用")
        return False
    _LLM_CFG = {"api_base": api_base, "api_key": api_key, "model": model}
    return True


def _llm_parse_json(raw):
    """从模型返回文本解析严格 JSON（容忍 ```json 围栏）。非 dict 返回 None。"""
    s = (raw or "").strip()
    if s.startswith("```"):
        nl = s.find("\n")
        if nl != -1:
            s = s[nl + 1:]
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3]
        s = s.strip()
    try:
        obj = json.loads(s)
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def llm_decide(image_b64, texts):
    """调用 OpenAI 兼容多模态接口决策。返回 (raw_text, parsed_obj)。

    - 请求：POST {api_base}/chat/completions，model 取配置，messages=
      [system(中文约束 prompt), user(截图 data URL + 含 OCR 文字的问题)]，
      temperature=0，timeout=LLM_TIMEOUT(30s)，Bearer api_key 鉴权。
    - 网络失败/HTTP 异常/返回体缺 choices -> (None, None)；
      正文不是合法 JSON -> (raw, None)。
    - 任何异常都不抛出——LLM 兜底绝不能中断主流程。
    """
    url = _LLM_CFG["api_base"].rstrip("/") + "/chat/completions"
    # data URL mime：按 base64 前缀区分 PNG/JPEG（截图服务两者都可能返回）
    mime = "image/png" if image_b64.startswith("iVBORw0KGgo") else "image/jpeg"
    payload = {
        "model": _LLM_CFG["model"],
        "messages": [
            {"role": "system", "content": LLM_SYSTEM_PROMPT},
            {"role": "user", "content": [
                {"type": "image_url",
                 "image_url": {"url": "data:%s;base64,%s" % (mime, image_b64)}},
                {"type": "text", "text": LLM_USER_QUESTION % "；".join(texts[:20])},
            ]},
        ],
        "temperature": 0,
    }
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + _LLM_CFG["api_key"]})
    try:
        with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        logging.warning("[LLM] 请求失败: %s", e)
        return None, None
    try:
        raw = d["choices"][0]["message"]["content"]
    except Exception:
        logging.warning("[LLM] 响应结构异常(缺 choices/content): %s", str(d)[:300])
        return None, None
    return raw, _llm_parse_json(raw)


def _llm_find_ocr_item(items, text):
    """闸1（存在性）：在当前 OCR items 中找 LLM 建议点击的文字。

    先 exact（去空白全等）后子串包含；返回命中的 OCR item 或 None。
    只认设备实时 OCR 回报的文字与运行时 tap 坐标——LLM 给出的文字必须
    能落回运行时点位，杜绝任何凭空坐标。
    """
    t = (text or "").strip()
    if not t:
        return None
    for it in items:
        if (it.get("text") or "").strip() == t:
            return it
    for it in items:
        if t in (it.get("text") or ""):
            return it
    return None


def _llm_hit_blacklist(text, texts):
    """闸2（黑名单）：LLM 建议的 text 或整屏上下文命中黑名单词。

    命中返回该黑名单词，否则 None。黑名单拦截下载/安装/支付/转账/
    领取红包/开抢类按钮——这是不信任模型输出的最后一道防线。
    """
    for w in LLM_BLACKLIST_WORDS:
        if w in (text or ""):
            return w
    for t in texts or []:
        for w in LLM_BLACKLIST_SCREEN_WORDS:
            if w in (t or ""):
                return w
    return None


def _llm_post_action_verify(old_texts, context):
    """LLM 动作执行后复核（第七次实测修复）：sleep 3 -> 重新 OCR -> 比对。

    返回 (changed, restart)：
      (True, False)   页面已变化 -> 动作有效，交回规则循环；
      (False, False)  动作无效 -> 已记 LLM-ACT-NOEFFECT 且走 exit_ad_page，
                      升级退出点击后页面已变化；
      (False, True)   动作无效且升级退出无效(已 recover_to_xianyu 非杀
                      恢复) -> 调用方应结束本轮(返回 stuck_restart)，绝不让
                      脚本带着「已知无效」状态回规则循环干滑。
    """
    global _LLM_NOEFFECT_TEXTS
    time.sleep(LLM_VERIFY_SLEEP)
    items2, _ = ocr_texts()
    texts2 = text_list(items2)
    if not _texts_similar(old_texts, texts2):
        _LLM_NOEFFECT_TEXTS = None          # 页面已变，清除无效页标记
        return True, False
    _LLM_NOEFFECT_TEXTS = list(old_texts)   # 记录无效页（节流修正判定基线）
    log_decision("LLM-ACT-NOEFFECT", texts2,
                 "[%s] LLM 动作执行后页面未变化 -> 直接 exit_ad_page 升级退出"
                 % context, "见下")
    r = exit_ad_page(items2, prefer_close=True)
    if r.startswith("recover:"):
        log_decision("LLM-ACT-NOEFFECT", texts2,
                     "[%s] 升级退出无控件(已非杀恢复) -> 结束本轮，"
                     "不带无效状态回规则循环" % context, "recover")
        return False, True
    time.sleep(SLEEP_EXIT)
    items3, _ = ocr_texts()
    texts3 = text_list(items3)
    if _texts_similar(texts2, texts3):
        log_decision("LLM-ACT-NOEFFECT", texts3,
                     "[%s] 升级退出点击后页面仍未变化 -> 非杀恢复并结束本轮"
                     % context, "recover")
        recover_to_xianyu("LLM-ACT-NOEFFECT 升级退出无效")
        return False, True
    _LLM_NOEFFECT_TEXTS = None
    return False, False


def llm_fallback_decide_and_act(items, texts, context, force=False):
    """LLM 兜底决策入口：节流 -> 截图 -> 问模型 -> 双闸 -> 执行动作。

    参数 items/texts 为触发方当拍 OCR 快照（闸1/闸2 与点击都基于同一份
    快照，避免预检/执行摇摆）；context 仅用于日志区分（"R10"/"NAV"/
    "RECOVER"）；force=True 绕过节流（恢复链卡死场景：同一页也必须再问）。

    节流：同一页面（_texts_similar 判定与上次询问时相似）最多问一次 LLM，
    防止静止页面上反复烧钱；仅真正发起请求前更新节流基线。

    返回 (sig, effective)：
      sig       None=已执行常规动作/未询问(节流或截图失败)；'abort'=模型
                建议放弃本轮；'restart'=已非杀恢复 recover_to_xianyu(LLM
                失败/非法 action/闸1失败/动作复核无效且升级退出失败)，
                调用方应结束本轮；
      effective True=执行了会改变页面状态的动作(tap/close/skip/back/
                swipe)，调用方可据此重置无命中计数；wait/未询问为 False。

    安全设计：网络/解析失败、非法 action、校验拒绝一律记 [LLM] 日志并
    安全降级（recover_to_xianyu 或 exit_ad_page），绝不让 LLM 异常中断主流程。
    """
    global _LLM_LAST_ASK_TEXTS, _LLM_NOEFFECT_TEXTS
    # ---- 节流：同一页面最多问一次（防刷钱）；force 绕过（恢复卡死场景）----
    if not force and _LLM_LAST_ASK_TEXTS is not None and _texts_similar(_LLM_LAST_ASK_TEXTS, texts):
        if _LLM_NOEFFECT_TEXTS is not None and _texts_similar(_LLM_NOEFFECT_TEXTS, texts):
            # 第七次实测修复：该页面 LLM 已回答过且动作被复核判定无效
            # -> 后续直接走升级退出路径，不再回规则循环滑等
            log_decision("LLM", texts,
                         "[%s] 同一页面 LLM 已问过且动作复核无效 -> 直接升级退出(不再滑等)"
                         % context, "见下")
            r = exit_ad_page(items, prefer_close=True)
            if r.startswith("recover:"):
                log_decision("LLM", texts,
                             "[%s] 升级退出无控件(已非杀恢复) -> 结束本轮"
                             % context, "recover")
                return "restart", False
            time.sleep(SLEEP_EXIT)
            items_chk, _ = ocr_texts()
            chk_texts = text_list(items_chk)
            if _texts_similar(texts, chk_texts):
                log_decision("LLM", chk_texts,
                             "[%s] 升级退出点击后页面仍未变化 -> 非杀恢复并结束本轮"
                             % context, "recover")
                recover_to_xianyu("LLM 节流页面升级退出无效")
                return "restart", False
            _LLM_NOEFFECT_TEXTS = None
            return None, True
        log_decision("LLM", texts,
                     "[%s] 同一页面已问过 LLM(节流)，本次不再询问" % context, "llm")
        return None, False
    # ---- 截图 -> base64（截图失败放弃本次兜底，交回现有规则逻辑）----
    res = mcp_call("screenshot")
    imgs = res.get("images") or []
    if not imgs:
        logging.warning("[LLM] 截图失败，放弃本次 LLM 兜底询问(%s)", context)
        return None, False
    img_b64 = imgs[0]
    _LLM_LAST_ASK_TEXTS = list(texts)      # 发起询问前记录节流基线
    raw, obj = llm_decide(img_b64, texts)
    raw_show = raw if raw else "(无返回/请求失败)"
    if len(raw_show) > 500:
        raw_show = raw_show[:500] + "…(截断)"
    log_decision("LLM", texts, "[%s] 模型原始返回=%s" % (context, raw_show), "llm")
    if obj is None:
        # 网络/解析失败 -> 安全降级非杀恢复（绝不让 LLM 异常中断主流程）
        recover_to_xianyu("LLM 请求/解析失败")
        log_decision("LLM", texts,
                     "[%s] LLM 请求/解析失败 -> 安全降级非杀恢复(失败则结束本轮)"
                     % context, "recover")
        return "restart", False
    action = (obj.get("action") or "").strip()
    text = (obj.get("text") or "").strip()
    reason = (obj.get("reason") or "").strip()
    if action not in LLM_VALID_ACTIONS:
        recover_to_xianyu("LLM 非法 action")
        log_decision("LLM", texts,
                     "[%s] 非法 action=%r(text=%r reason=%r) -> 拒绝执行，"
                     "安全降级非杀恢复(失败则结束本轮)" % (context, action, text, reason),
                     "recover")
        return "restart", False
    log_decision("LLM", texts, "[%s] LLM 决策 action=%s text=%r reason=%s"
                 % (context, action, text, reason), "llm")
    if action == "abort":
        log_decision("LLM", texts, "[%s] abort -> 结束本轮(不计完成数)" % context, "llm")
        return "abort", False
    if action == "wait":
        log_decision("LLM", texts, "[%s] wait -> 等 %d 秒" % (context, LLM_WAIT_SECONDS), "llm")
        time.sleep(LLM_WAIT_SECONDS)
        return None, False
    if action == "swipe_browse":
        swipe_up()
        log_decision("LLM", texts, "[%s] swipe_browse -> 上滑浏览" % context, "ratio-swipe")
        return None, True
    if action in ("close", "skip"):
        # 走现有关闭/跳过原语：skip 优先 OCR『跳过』tap 点，无则 exit_ad_page
        if action == "skip":
            skip_it = find_skip(items)
            if skip_it:
                _tap(skip_it.get("x"), skip_it.get("y"))
                log_decision("LLM", texts, "[%s] skip -> 点 OCR『跳过』@(%s,%s)"
                             % (context, skip_it.get("x"), skip_it.get("y")), "ocr")
                _changed, restart = _llm_post_action_verify(texts, context)
                if restart:
                    return "restart", False
                return None, True
        r = exit_ad_page(items, prefer_close=True)
        log_decision("LLM", texts, "[%s] %s -> 走 exit_ad_page 关闭/跳过原语(见上)"
                     % (context, action), "见上")
        if r == "recover:failed":
            # 用户要求：快速领奖不拖——非杀恢复整链跑完页面仍无变化(真卡死)，
            # 立即结束本轮交主循环重导航，绝不回 R10 反复盲滑/重问模型空转
            log_decision("LLM", texts,
                         "[%s] %s -> exit_ad_page 非杀恢复失败(页面连续无变化) -> 立即结束本轮(不拖)"
                         % (context, action), "recover")
            return "restart", False
        if not r.startswith("recover:"):
            # recover:xianyu 已非杀恢复页面必变，无需复核；其余路径复核动作效果
            _changed, restart = _llm_post_action_verify(texts, context)
            if restart:
                return "restart", False
        return None, True
    if action == "back":
        # back -> AX 返回控件中心点；无控件非杀恢复脱困
        el, matched = ax_find(EXIT_AX_BACK_KEYS)
        if el:
            tap_ax_center(el)
            log_decision("LLM", texts, "[%s] back -> AX 控件『%s』中心点点击"
                         % (context, matched), "ax")
            _changed, restart = _llm_post_action_verify(texts, context)
            if restart:
                return "restart", False
            return None, True
        recover_to_xianyu("LLM back 无 AX 返回控件")
        log_decision("LLM", texts, "[%s] back -> AX 无返回控件，安全降级非杀恢复"
                     % context, "recover")
        return None, True
    # ---- action == "tap_text"：执行前双闸校验 ----
    hit = _llm_find_ocr_item(items, text)          # 闸1（存在性）
    if hit is None:
        recover_to_xianyu("LLM 闸1 存在性失败")
        log_decision("LLM", texts,
                     "[%s] 闸1(存在性)失败：当前 OCR 找不到『%s』-> 放弃点击，"
                     "安全降级非杀恢复" % (context, text), "recover")
        return "restart", False
    banned = _llm_hit_blacklist(text, texts)       # 闸2（黑名单）
    if banned:
        exit_ad_page(items, prefer_close=True)
        log_decision("LLM", texts,
                     "[%s] 闸2(黑名单)拒绝：『%s』/整屏上下文命中黑名单词『%s』"
                     "-> 拒绝点击，走 exit_ad_page(见上)" % (context, text, banned), "见上")
        return None, True
    # 双闸通过：点该 OCR 项的运行时 tap 点（坐标来源=ocr，非硬编码）
    _tap(hit.get("x"), hit.get("y"))
    log_decision("LLM", texts, "[%s] tap_text -> 双闸通过，点 OCR『%s』@(%s,%s)"
                 % (context, hit.get("text"), hit.get("x"), hit.get("y")), "ocr")
    _changed, restart = _llm_post_action_verify(texts, context)
    if restart:
        return "restart", False
    return None, True


# ============================================================
# 十·五、LLM 视觉兜底 v2（2026-10：提前触发+看图决策协议）
# ============================================================
def _llm_vision_pos_desc(x, y, w, h):
    """token 位置描述（九宫格词，仅用于给模型看，不作任何点击依据）。"""
    if x is None or y is None or not w or not h:
        return "位置未知"
    col = "左" if x < w / 3.0 else ("右" if x > w * 2 / 3.0 else "中")
    row = "上" if y < h / 3.0 else ("下" if y > h * 2 / 3.0 else "中")
    if col == "中" and row == "中":
        return "居中"
    return col + row


def _llm_vision_token_lines(items, wh):
    """OCR items -> 模型输入 token 列表文本：序号|文字|tap坐标|位置。

    超出 LLM_VISION_TOKENS_MAX 条截断；无坐标 token 仍列出(tap 标 ?)，
    模型若选它执行端会因无坐标放弃点击。
    """
    w, h = (wh or (None, None))[0], (wh or (None, None))[1]
    lines = []
    for it in items[:LLM_VISION_TOKENS_MAX]:
        t = (it.get("text") or "").strip()
        if not t:
            continue
        x, y = it.get("x"), it.get("y")
        xy = "tap(%s,%s)" % (x, y) if x is not None and y is not None else "tap(?)"
        lines.append("%d|%s|%s|%s" % (len(lines) + 1, t, xy,
                                      _llm_vision_pos_desc(x, y, w, h)))
    return "\n".join(lines)


def _llm_vision_find_item_candidates(items, target):
    """N2/L4：三级匹配并返回 (命中 item, 同级候选 token 列表)。

    包含级多候选排序(审查 L4 改进)：优先 token 更短(标题更聚焦)，同长
    y 更大优先(下半屏按钮区)；精确/前缀级多候选罕见，保持原序取首个。
    """
    t = (target or "").strip()
    if not t:
        return None, []
    exact = [it for it in items if (it.get("text") or "").strip() == t]
    if exact:                              # 1) 精确(去空白全等)
        return exact[0], [(it.get("text") or "").strip() for it in exact]
    prefix = [it for it in items if (it.get("text") or "").strip().startswith(t)]
    if prefix:                             # 2) 前缀
        return prefix[0], [(it.get("text") or "").strip() for it in prefix]
    contains = [it for it in items if t in (it.get("text") or "")]
    if contains:                           # 3) 包含(L4：短 token 优先 -> y 大优先)
        contains.sort(key=lambda it: (len((it.get("text") or "").strip()),
                                      -(it.get("y") or 0)))
        return contains[0], [(it.get("text") or "").strip() for it in contains]
    return None, []


def _llm_vision_find_item(items, target):
    """闸1(存在性) v2：target 按 精确->前缀->包含 三级匹配 OCR token 原文。

    返回命中的 OCR item(点击用其自带运行时 tap 坐标，无任何坐标推算)
    或 None。
    """
    hit, _cands = _llm_vision_find_item_candidates(items, target)
    return hit


def _llm_vision_hit_block(target, hit):
    """闸2(黑名单) v2：target 文本或命中的 token 文本含黑名单词 -> 拒绝执行。

    只查按钮本身(target 与命中 token 双方)，不查整屏(旧闸2 整屏级曾误拦
    广告正文致任何 tap 都被拒，v2 按用户要求不做整屏级)。
    返回命中的黑名单词或 None。
    """
    for w in LLM_VISION_BLOCK_WORDS:
        if w in (target or ""):
            return w
    if hit is not None:
        for w in LLM_VISION_BLOCK_WORDS:
            if w in (hit.get("text") or ""):
                return w
    return None


def _warn_llm_v_once(rule, texts, detail):
    """2026-10(C)：LLM 视觉兜底未参与/参与失败时向事件流落黄牌(每轮首次即可)。

    三种形态：LLM-V-MISS(R10 触发条件满足但 --llm-fallback 未开启/配置无效，
    run_ad_round 触发块调用)、LLM-V-FAIL(已开启但截图失败/请求无返回/响应
    解析失败，llm_vision_decide_and_act 调用)。_LLM_WARNED_ROUND 在轮首
    (_llm_vision_round_reset)复位：用户每轮都能看到一次告警而不被重复刷屏。
    """
    global _LLM_WARNED_ROUND
    if _LLM_WARNED_ROUND:
        return
    _LLM_WARNED_ROUND = True
    log_warning(rule, "LLM 视觉兜底未参与：%s" % detail, "llm-vision")


def _llm_vision_round_reset():
    """run_ad_round 轮首调用：v2 频控/禁用/节流状态全部归零。"""
    global _LLM_V_ROUND_USED, _LLM_V_TARGET_COUNTS, _LLM_V_NOEFFECT
    global _LLM_V_DISABLED, _LLM_V_LAST_TEXTS, _LLM_V_GRAPHIC_USED
    global _LLM_WARNED_ROUND
    _LLM_V_ROUND_USED = 0
    _LLM_V_TARGET_COUNTS = {}
    _LLM_V_NOEFFECT = 0
    _LLM_V_DISABLED = False
    _LLM_V_LAST_TEXTS = None
    _LLM_V_GRAPHIC_USED = 0    # 2026-10 B：tap_graphic 每轮独立预算归零
    _LLM_WARNED_ROUND = False  # 2026-10 C：每轮 LLM 未参与黄牌只发一次


def _llm_v_verify(texts, ctx):
    """v2 动作执行后复核：sleep -> OCR -> _texts_similar(自带噪声过滤)比对。

    连续 LLM_VISION_NOEFFECT_LIMIT(2) 次决策后页面无变化 -> 置本轮禁用
    标志(记 LLM-V-DISABLE 日志一次)。返回 (changed, disabled)。
    """
    global _LLM_V_NOEFFECT, _LLM_V_DISABLED
    time.sleep(LLM_VERIFY_SLEEP)
    items2, _ = ocr_texts()
    texts2 = text_list(items2)
    if not _texts_similar(texts, texts2):
        _LLM_V_NOEFFECT = 0
        return True, False
    _LLM_V_NOEFFECT += 1
    if _LLM_V_NOEFFECT >= LLM_VISION_NOEFFECT_LIMIT and not _LLM_V_DISABLED:
        _LLM_V_DISABLED = True
        log_decision("LLM-V-DISABLE", texts2,
                     "[%s] 连续 %d 次 LLM 决策后页面无变化 -> 本轮禁用 LLM 视觉兜底"
                     % (ctx, _LLM_V_NOEFFECT), "llm-vision")
        log_warning("LLM-V-DISABLE",
                    "连续 %d 次 LLM 决策后页面无变化 -> 本轮禁用 LLM 视觉兜底"
                    % _LLM_V_NOEFFECT, "llm-vision")
    return False, _LLM_V_DISABLED


def llm_vision_decide(image_b64, items, texts, wh):
    """v2 请求：截图+OCR token 列表 -> OpenAI 兼容多模态接口。返回 (raw, obj)。

    system=LLM_VISION_SYSTEM_PROMPT(用户经验版)，user=截图+token 列表
    (序号|文字|tap坐标|位置，模型只能引用 token 原文作 target，不许输出
    坐标)。网络/解析失败返回 (None, None)，绝不抛异常中断主流程。
    """
    url = _LLM_CFG["api_base"].rstrip("/") + "/chat/completions"
    # data URL mime：按 base64 前缀区分 PNG/JPEG（同旧通道 llm_decide）
    mime = "image/png" if image_b64.startswith("iVBORw0KGgo") else "image/jpeg"
    payload = {
        "model": _LLM_CFG["model"],
        "messages": [
            {"role": "system", "content": LLM_VISION_SYSTEM_PROMPT},
            {"role": "user", "content": [
                {"type": "image_url",
                 "image_url": {"url": "data:%s;base64,%s" % (mime, image_b64)}},
                {"type": "text",
                 "text": LLM_VISION_USER_TMPL % _llm_vision_token_lines(items, wh)},
            ]},
        ],
        "temperature": 0,
    }
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + _LLM_CFG["api_key"]})
    try:
        with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        logging.warning("[LLM-V] 请求失败: %s", e)
        return None, None
    try:
        raw = d["choices"][0]["message"]["content"]
    except Exception:
        logging.warning("[LLM-V] 响应结构异常(缺 choices/content): %s", str(d)[:300])
        return None, None
    return raw, _llm_parse_json(raw)


def llm_vision_decide_and_act(items, texts, wh=None, context="R10",
                              miss_streak=None):
    """LLM 视觉兜底 v2 主函数(2026-10)：看图决策 -> 协议校验 -> 执行。

    context 仅用于日志区分调用方(L3：默认 "R10"，NAV 调用点传 "NAV")。
    miss_streak(2026-10 B)：调用方当前 miss streak——仅 R10 触发点传入
    r10_miss，tap_graphic 动作要求其达 LLM_VISION_MISS_STREAK(2) 才执行
    (复用现有提前触发状态)；NAV 调用点不传(None)则 tap_graphic 天然拒绝，
    NAV 内不盲点图形。

    触发方：run_ad_round R10 提前触发点(规则链连续 LLM_VISION_MISS_STREAK
    拍无规则命中)与 goto_task_list NAV 触发点 b(2026-10 缺口2 起；NAV 入口
    _llm_vision_round_reset 重置频控，与广告轮共用同一套三道频控)。
    旧"最后手段"通道(llm_fallback_decide_and_act)仅保留给 RECOVER 层，
    本函数不复用其节流基线与降级策略(失败静默回规则链，不做激进恢复)。

    返回 (sig, effective)：
      sig        None=常规动作已执行/未询问(节流/频控/禁用/失败)；
                 'give_up'=模型建议放弃，已走非杀恢复，调用方应结束本轮；
      effective  True=执行了会改变页面状态的动作(tap/swipe/back)，调用方
                 可重置无命中计数；wait/未询问为 False。
      2026-10(小修2)：sig=None 且 effective=False 时，未询问/没问成原因见
      _LLM_V_SKIP_REASON("未询问(节流|每轮次数上限|本轮已禁用)" /
      "询问失败(...)"；None=已询问但无有效动作)。sig/eff 协议不变。

    频控(四道，轮首 _llm_vision_round_reset 归零)：
      1) 每轮 LLM_DECISIONS_PER_ROUND(8) 次上限；
      2) 同一 target_text 最多点 LLM_VISION_TARGET_LIMIT(2) 次，且点击前
         过连点守卫 _tap_coord_allowed(同坐标±10pt 至多 2 次)；
      3) 连续 LLM_VISION_NOEFFECT_LIMIT(2) 次决策后页面无变化 -> 本轮禁用；
      4) tap_graphic 每轮 LLM_VISION_GRAPHIC_MAX(2) 次(2026-10 B，独立预算)。

    熔断(2026-10)：跨轮累计连续失败 LLM_CB_THRESHOLD(5) 次(503 是服务级故
    障，不轮首归零) -> 开熔断 LLM_CB_COOLDOWN(1800s)，期间入口直接跳过(零
    开销，不发请求不截图)；到期本拍放行一次探活，成功关闭熔断、失败顺延
    一个冷却期；任何一次成功 streak 归零；熔断期间失败不再落 LLM-V-FAIL
    黄牌防刷屏。

    安全：tap_text 执行前按钮级黑名单(target 与命中 token 双方) ->
    LLM-BLOCK 拒绝；未命中/黑名单/频控拒绝一律不点击不计数(未命中清节流
    基线允许下一拍重试一次)；请求/解析/非法 action 静默降级返回
    (None, False) 交回规则链，绝不中断主流程。
    """
    global _LLM_V_ROUND_USED, _LLM_V_TARGET_COUNTS, _LLM_V_LAST_TEXTS
    global _LLM_V_GRAPHIC_USED, _LLM_V_SKIP_REASON
    global _LLM_FAIL_STREAK, _LLM_CIRCUIT_OPEN_UNTIL   # 2026-10(LLM 熔断)
    _LLM_V_SKIP_REASON = None   # 2026-10(小修2)：默认已询问，仅“真没问/没问成”分支覆写
    if not _LLM_ENABLED or not _LLM_CFG:
        _LLM_V_SKIP_REASON = "未开启(--llm-fallback)"
        return None, False                  # 无配置/未开启：静默关闭(现状行为)
    # 2026-10(LLM 熔断)：服务级故障(503 等)期间彻底停用——未到 OPEN_UNTIL
    # 直接跳过，不发请求不截图零开销；已到期则本拍放行一次真实请求作探活
    # (成功关熔断/失败顺延，见下方成功与失败分支)
    if _LLM_CIRCUIT_OPEN_UNTIL > time.time():
        _LLM_V_SKIP_REASON = ("未询问(LLM 熔断中,%s 前不再尝试)" % time.strftime(
            "%H:%M", time.localtime(_LLM_CIRCUIT_OPEN_UNTIL)))
        return None, False
    if _LLM_V_DISABLED:
        _LLM_V_SKIP_REASON = "未询问(本轮已禁用)"
        return None, False                  # 频控3：本轮已禁用
    if _LLM_V_ROUND_USED >= LLM_DECISIONS_PER_ROUND:
        _LLM_V_SKIP_REASON = "未询问(每轮次数上限)"
        return None, False                  # 频控1：每轮次数上限
    # 同页节流(v2 独立基线)
    if _LLM_V_LAST_TEXTS is not None and _texts_similar(_LLM_V_LAST_TEXTS, texts):
        _LLM_V_SKIP_REASON = "未询问(节流)"
        return None, False
    res = mcp_call("screenshot")
    imgs = res.get("images") or []
    if not imgs:
        logging.warning("[LLM-V] 截图失败，放弃本次询问")
        _warn_llm_v_once("LLM-V-FAIL", texts, "截图失败，放弃本次询问")
        _LLM_V_SKIP_REASON = "询问失败(截图失败)"
        return None, False
    _LLM_V_LAST_TEXTS = list(texts)         # 发起询问前更新节流基线
    _LLM_V_ROUND_USED += 1
    raw, obj = llm_vision_decide(imgs[0], items, texts, wh)
    raw_show = raw if raw else "(无返回/请求失败)"
    if len(raw_show) > 500:
        raw_show = raw_show[:500] + "…(截断)"
    log_decision("LLM-V", texts, "模型原始返回=%s" % raw_show, "llm-vision")
    if obj is None:
        # 请求/解析失败：降级回规则链(提前触发点不做激进恢复，R10 继续)；
        # 2026-10(LLM 熔断)：失败跨轮累计，达阈值开熔断/已开则顺延
        _LLM_FAIL_STREAK += 1
        detail = "请求失败(无返回)" if not raw else "响应解析失败"
        log_decision("LLM-V", texts, "请求/解析失败 -> 降级回规则链", "llm-vision")
        if _LLM_CIRCUIT_OPEN_UNTIL > 0:
            # 熔断期间探活失败：OPEN_UNTIL 顺延一个冷却期；不落黄牌防刷屏
            _LLM_CIRCUIT_OPEN_UNTIL = time.time() + LLM_CB_COOLDOWN
            log_decision("LLM-V", texts,
                         "熔断探活失败 -> 顺延至 %s 前不再尝试(连续失败 %d 次)"
                         % (time.strftime("%H:%M", time.localtime(
                             _LLM_CIRCUIT_OPEN_UNTIL)), _LLM_FAIL_STREAK),
                         "llm-vision")
        elif _LLM_FAIL_STREAK >= LLM_CB_THRESHOLD:
            # 达阈值开熔断：事件流 warning；此后失败只累计顺延不再发黄牌
            _LLM_CIRCUIT_OPEN_UNTIL = time.time() + LLM_CB_COOLDOWN
            log_warning("LLM-CIRCUIT-OPEN",
                        "连续 %d 次失败，暂停 LLM %d 分钟，期间决策走规则链"
                        % (_LLM_FAIL_STREAK, LLM_CB_COOLDOWN // 60), "llm-vision")
        else:
            # 熔断未开：每轮首次向事件流落黄牌(LLM-V-FAIL)，用户可见 LLM 参与
            _warn_llm_v_once("LLM-V-FAIL", texts, detail)
        _LLM_V_SKIP_REASON = ("询问失败(LLM 请求无响应/503)" if not raw
                              else "询问失败(响应解析失败)")
        return None, False
    # 2026-10(LLM 熔断)：请求/解析成功——探活成功则关熔断(事件流 info)；
    # 任何一次成功都把 streak 归零
    if _LLM_CIRCUIT_OPEN_UNTIL > 0:
        _LLM_CIRCUIT_OPEN_UNTIL = 0
        log_decision("LLM-CIRCUIT-CLOSE", texts, "LLM 已恢复，重新接入兜底",
                     "llm-vision")
    _LLM_FAIL_STREAK = 0
    action = (obj.get("action") or "").strip()
    target = (obj.get("target") or "").strip()
    reason = (obj.get("reason") or "").strip()
    if action not in LLM_VISION_VALID_ACTIONS:
        log_decision("LLM-V", texts,
                     "非法 action=%r(target=%r reason=%r) -> 拒绝执行，回规则链"
                     % (action, target, reason), "llm-vision")
        return None, False
    log_decision("LLM-V", texts, "决策 action=%s target=%r reason=%s"
                 % (action, target, reason), "llm-vision")
    # ---- 2026-10(R6-PERM 联动)：系统授权弹窗在场时拒绝一切 LLM 点击类动作
    #      (tap_text/tap_graphic)——LLM_VISION_BLOCK_WORDS 不含『打开』(普通
    #      页面合法文案，不能全局拉黑)，授权弹窗上点『打开』会跳出闲鱼任务
    #      即断；弹窗处置只归 R6-PERM(点『取消』)。give_up/wait/手势类不受限。
    #      2026-10(体验领奖)：预期跳转窗口内(_expect_open_active)不拦——
    #      此窗口由 R-EXP 设立，弹窗『打开』由 R6-PERM-OPEN 处置，LLM 保持
    #      原有频控/黑名单体系正常运作即可。----
    if (_perm_dialog_in(texts) and not _expect_open_active()
            and action in ("tap_text", "tap_graphic")):
        log_decision("LLM-BLOCK", texts,
                     "授权弹窗在场且 action=%s target=%r -> 拒绝执行"
                     "(防误点『打开』跳出闲鱼，弹窗处置归 R6-PERM)" % (action, target),
                     "llm-vision")
        return None, False
    # ---- 无点击类动作 ----
    if action == "give_up":
        log_decision("LLM-V", texts, "give_up -> 本轮放弃，走非杀恢复", "llm-vision")
        recover_to_xianyu("LLM-V give_up")
        return "give_up", False
    if action == "wait":
        try:
            secs = int(obj.get("seconds") or LLM_WAIT_SECONDS)
        except Exception:
            secs = LLM_WAIT_SECONDS
        secs = max(1, min(LLM_VISION_WAIT_MAX, secs))   # 钳制 1..5
        log_decision("LLM-V", texts, "wait -> 等 %d 秒" % secs, "llm-vision")
        time.sleep(secs)
        _llm_v_verify(texts, context)         # wait 后无变化也计入频控3
        return None, False
    if action in ("swipe_up", "swipe_down", "back_gesture"):
        if action == "swipe_up":
            swipe_up()
            desc = "swipe_up -> 上滑"
        elif action == "swipe_down":
            swipe_down_close()
            desc = "swipe_down -> 下滑关弹层"
        else:
            swipe_ios_back()
            desc = "back_gesture -> 左边缘右滑返回"
        log_decision("LLM-V", texts, desc, "ratio-swipe")
        _llm_v_verify(texts, context)
        return None, True
    # ---- action == "tap_graphic"（2026-10 B）：图形返回箭头/关闭 ⊗ 归一化
    #      坐标直点(OCR 无对应文字 token 的图标)。四重门控(任一不过不点击)：
    #      ① miss_streak 达标(仅 R10 触发点传入；NAV 不传天然拒绝)；
    #      ② x/y 数值且在 (0,1) 开区间，拒绝中心区(0.25<x<0.75 且 0.3<y<0.85
    #        ——图形退出按钮只在屏幕边缘)；
    #      ③ 每轮独立预算 LLM_VISION_GRAPHIC_MAX(2) 次(不占 tap_text 预算)；
    #      ④ reason 黑名单(下载/支付/转账)：图形无文字可审，只审模型理由，
    #        拒绝记 LLM-BLOCK+事件流黄牌。
    #      执行：归一化坐标 -> 屏幕点 -> 连点守卫 -> _tap -> _llm_v_verify
    #      复核(连续无变化仍走频控3 LLM-V-DISABLE 本轮禁用)。
    if action == "tap_graphic":
        gx, gy = obj.get("x"), obj.get("y")
        if miss_streak is None or miss_streak < LLM_VISION_MISS_STREAK:
            log_decision("LLM-V", texts,
                         "tap_graphic 拒绝：miss_streak=%r 不足 %d(仅 R10 触发点可用)"
                         % (miss_streak, LLM_VISION_MISS_STREAK), "llm-vision")
            return None, False
        if _LLM_V_GRAPHIC_USED >= LLM_VISION_GRAPHIC_MAX:
            log_decision("LLM-V", texts,
                         "tap_graphic 拒绝：本轮已用 %d 次(上限 %d)"
                         % (_LLM_V_GRAPHIC_USED, LLM_VISION_GRAPHIC_MAX), "llm-vision")
            return None, False
        if not (isinstance(gx, (int, float)) and isinstance(gy, (int, float))
                and not isinstance(gx, bool) and not isinstance(gy, bool)):
            log_decision("LLM-V", texts,
                         "tap_graphic 拒绝：x/y 非数值(%r,%r)" % (gx, gy), "llm-vision")
            return None, False
        if not (0 < gx < 1 and 0 < gy < 1):
            log_decision("LLM-V", texts,
                         "tap_graphic 拒绝：x/y 须在 (0,1) 开区间(%s,%s)"
                         % (gx, gy), "llm-vision")
            return None, False
        if 0.25 < gx < 0.75 and 0.3 < gy < 0.85:
            log_decision("LLM-V", texts,
                         "tap_graphic 拒绝：(%s,%s) 落在中心区(图形退出按钮只在屏幕边缘)"
                         % (gx, gy), "llm-vision")
            return None, False
        banned_g = next((wd for wd in GRAPHIC_REASON_BLOCK_WORDS if wd in reason), None)
        if banned_g:
            log_decision("LLM-BLOCK", texts,
                         "tap_graphic reason=%r 含黑名单词『%s』-> 拒绝执行"
                         % (reason, banned_g), "llm-vision")
            log_warning("LLM-BLOCK",
                        "tap_graphic reason=%r 含黑名单词『%s』-> 拒绝执行"
                        % (reason, banned_g), "llm-vision")
            return None, False
        if wh and wh[0] and wh[1]:
            w_g, h_g = wh
        else:
            w_g, h_g = screen_wh()
        fx_g, fy_g = int(gx * w_g), int(gy * h_g)
        allowed_g, cnt_g = _tap_coord_allowed(fx_g, fy_g)
        if not allowed_g:
            log_decision("LLM-V", texts,
                         "tap_graphic (%d,%d) 连点守卫拒绝(已点 %d 次) -> 放弃"
                         % (fx_g, fy_g, cnt_g), "llm-vision")
            return None, False
        _LLM_V_GRAPHIC_USED += 1
        _tap(fx_g, fy_g)
        _tap_coord_record(fx_g, fy_g)
        log_decision("LLM-V", texts,
                     "tap_graphic -> 点图形按钮(%d,%d)(归一化 %s,%s，第 %d/%d 次) reason=%s"
                     % (fx_g, fy_g, gx, gy, _LLM_V_GRAPHIC_USED,
                        LLM_VISION_GRAPHIC_MAX, reason or "(无)"), "ratio-tap")
        _llm_v_verify(texts, context)
        return None, True
    # ---- action == "tap_text"：三级匹配 -> 黑名单 -> 频控 -> 点击 ----
    hit = _llm_vision_find_item(items, target)
    if hit is None:
        # 未命中：记日志不点击；不计入无变化频控；清节流基线允许下一拍重试一次
        _LLM_V_LAST_TEXTS = None
        log_decision("LLM-V", texts,
                     "tap_text 未命中：当前 OCR 找不到『%s』-> 不点击，下拍允许重试"
                     % target, "llm-vision")
        return None, False
    banned = _llm_vision_hit_block(target, hit)
    if banned:
        log_decision("LLM-BLOCK", texts,
                     "tap_text『%s』/命中 token『%s』含黑名单词『%s』-> 拒绝执行"
                     % (target, hit.get("text"), banned), "llm-vision")
        log_warning("LLM-BLOCK",
                    "tap_text『%s』含黑名单词『%s』-> 拒绝执行" % (target, banned),
                    "llm-vision")
        return None, False
    tx, ty = hit.get("x"), hit.get("y")
    if tx is None or ty is None:
        log_decision("LLM-V", texts,
                     "token『%s』无运行时坐标 -> 放弃点击" % hit.get("text"),
                     "llm-vision")
        return None, False
    tok = (hit.get("text") or "").strip()
    if _LLM_V_TARGET_COUNTS.get(tok, 0) >= LLM_VISION_TARGET_LIMIT:
        log_decision("LLM-V", texts,
                     "同 target『%s』已点 %d 次(上限 %d) -> 拒绝再点"
                     % (tok, _LLM_V_TARGET_COUNTS.get(tok, 0),
                        LLM_VISION_TARGET_LIMIT), "llm-vision")
        return None, False
    allowed, cnt = _tap_coord_allowed(tx, ty)
    if not allowed:
        log_decision("LLM-V", texts,
                     "坐标(%s,%s)连点守卫拒绝(已点 %d 次) -> 放弃" % (tx, ty, cnt),
                     "llm-vision")
        return None, False
    _tap(tx, ty)
    _tap_coord_record(tx, ty)
    _LLM_V_TARGET_COUNTS[tok] = _LLM_V_TARGET_COUNTS.get(tok, 0) + 1
    log_decision("LLM-V", texts,
                 "tap_text -> 点 OCR『%s』@(%s,%s)(第 %d 次)"
                 % (tok, tx, ty, _LLM_V_TARGET_COUNTS[tok]), "ocr")
    _llm_v_verify(texts, context)
    return None, True


# ============================================================
# 十一、广告轮状态机（R1~R10）
# ============================================================
def global_expired():
    return _GLOBAL_START is not None and (time.time() - _GLOBAL_START) > GLOBAL_TIMEOUT


def _ad_evidence_in(texts):
    """屏幕文字是否含广告特征（Bug1：判 done 的完成证据之一）。"""
    if any(m in t for t in texts for m in AD_SEEN_MARKERS):
        return True
    # 「浏览X秒」组合特征（R7 同款判定）
    return any(("浏览" in t and "秒" in t) for t in texts)


def _find_resume_button(items, texts):
    """2026-10(R-RESUME/RC6)：按 OCR 文字找『继续播放/继续逛』类恢复按钮。

    命中返回该 OCR item(点击用其自带运行时 tap 坐标，无任何坐标推算)；
    无则返回 None。
    匹配：token 含 RESUME_TOKENS 之一(子串/前缀，『继续逛15秒』『继续播放
    视频内容』『继续体验15秒』等实测形态均命中；『继续去逛』不含『继续逛』
    连续子串，单独列出)。
    防护(按用户最新指示仅两条硬门控)：
      a) token 文本含『下载/支付/转账/红包』任一 -> 排除(绝不借『继续』点下载)；
      b) 整屏有 TRAP 特征词(_trap_page_in) -> 一律不点(陷阱页『继续』多为诱导)。
    位置(y)只作日志信息，不作为命中门槛(用户指示：闲鱼套路每次不一样，
    宁可宽松靠文字本身防误点)。"""
    if _trap_page_in(texts):
        return None
    for it in items:
        t = (it.get("text") or "").strip()
        if not t or not any(k in t for k in RESUME_TOKENS):
            continue
        if any(w in t for w in RESUME_EXCLUDE_WORDS):
            continue
        return it
    return None


def _progress_increased(items):
    """回列表后检查 PICK 行进度是否比 PICK 前增大（Bug1：完成证据之二）。

    PICK 前进度未知(None)时，只要该行出现 n>0 的 (n/m) 即视为有进展。
    """
    if not _PICK_ROW_KEY:
        return False
    row = find_text(items, _PICK_ROW_KEY)
    if not row or row.get("y") is None:
        return False
    prog = row_progress(items, row["y"], row.get("text", ""))
    if not prog:
        return False
    if _PICK_PROG_BEFORE is None:
        return prog[0] > 0
    return prog[0] > _PICK_PROG_BEFORE[0]


def run_ad_round():
    """点『去完成』后进入的广告/浏览/弹窗处理循环。

    Bug1 轮次状态机（防假轮次，修 14:32:45 sleep 6 秒即误判回列表）：
      - 点『去完成』后先进入 leaving 宽限期(LEAVING_GRACE=20 秒)，期间禁止判回列表；
      - 宽限后 at_task_list 为真时还须有完成证据之一才算 done：
          a) 本轮至少见过一个广告特征(AD_SEEN_MARKERS 或『浏览X秒』)；
          b) PICK 行任务进度 (n/m) 比 PICK 前增大；
        两者皆无 -> 返回 'invalid'，调用方不计入完成数。

    返回 'done'(有证据回到任务列表) / 'invalid'(回列表但无完成证据) /
          'round_timeout'(单轮超时) / 'global_timeout'(整体超时) /
          'home_detected'(Bug2：闲鱼首页空转拦截，已重导航任务列表) /
          'stuck_restart'(Bug3：R10 升级点击连续无效，已 recover_to_xianyu
          非杀恢复) /
          'user_stop'(任务2：用户接管 stop 指令中断本轮，主循环收尾退出) /
          'user_pause'(H1：用户接管 pause 中断本轮，主循环等待分支接管，
          不计 timeout_rounds)。
    每 3~5 秒 OCR 一次，按优先级 R-TRAP>R-STAY>R12>R1>R2>...>R9>R-HOME(Bug2)>R11>R10
    命中第一条即执行。
    """
    start = time.time()
    leaving_until = start + LEAVING_GRACE
    seen_ad = False
    r2_count = 0
    r10_miss = 0
    global _R12_KEEPS, _RECOVER_STUCK_STREAK, _RESUME_CLICKS, _GLOBAL_START, _PAUSED_AT
    global _TOPLEFT_PROBE_USED, _R_STAY_USED, _R6_PERM_USED, _R6_SB_KILL_STREAK
    global _R_EXP_USED, _EXPECT_OPEN_UNTIL, _EXTERNAL_DWELL_UNTIL
    _R12_KEEPS = 0       # R12：本轮『抓住奖励机会』停留计数归零(上限防弹窗死循环)
    _RECOVER_STUCK_STREAK = 0   # 用户规则(v15)：本轮恢复循环计数归零
    _RESUME_CLICKS = {}  # 2026-10(R-RESUME)：本轮同一『继续』token 点击计数归零
    _R_STAY_USED = 0     # 2026-10(R-STAY)：本轮挽留弹窗『继续观看』点击计数归零
    _R6_PERM_USED = 0    # 2026-10(R6-PERM)：本轮授权弹窗『取消』点击计数归零
                         # (_R6_SB_KILL_STREAK 跨轮累计不在此归零，见变量注释)
    _R_EXP_USED = 0      # 2026-10(R-EXP)：本轮体验引导『去领取奖励』点击计数归零
                         # (_EXPECT_OPEN_UNTIL/_EXTERNAL_DWELL_UNTIL 为时间戳自过期
                         #  +60s 硬过期兜底，不轮首归零)
    _tap_coord_reset()   # 2026-10(C3)：本轮同坐标连点计数归零
    _TOPLEFT_PROBE_USED = 0   # 2026-10(A)：本轮左上图形箭头探测计数归零(每流程至多 2 次)
    r10_click_ineff = 0    # Bug3：R10 升级点击后页面连续无变化的次数
    r7_last_texts = None   # BUG-B：R7 同页面判定基线（上一次 OCR 文字集合）
    r7_dwell_since = None  # BUG-B：R7 同页面持续停留起始时间戳
    trap_ineff = 0         # 2026-10(C4)：R-TRAP 关闭标记/拆分点击无效次数(加速脱困用)
    r3_bad = 0             # 2026-10(C5)：R3 红按钮点击后落入陷阱/落地页次数(同轮防重复)
    r3_armed = False       # 2026-10(C5)：R3 已点击，下一拍检查落点
    r3_nochange = 0        # 2026-10(缺口3)：R3 点击后页面无变化次数(与 r3_bad 并行)
    r3_pre_texts = None    # 2026-10(缺口3)：R3 点击前屏文基线(复核页面变化用)
    _llm_vision_round_reset()   # 2026-10 v2：LLM 视觉兜底频控/禁用/节流状态归零
    while True:
        # ---- 任务2(人工接管)：拍开头检查指令；pause 空转(只 OCR+写状态，
        #      不执行任何规则/LLM/点击)；stop 中断本轮返回 user_stop ----
        _poll_user_cmd()
        if _USER_STOP:
            log_decision("ROUND", [], "用户停止：中断本轮广告处理，回主循环收尾", "user")
            return "user_stop"
        if _USER_PAUSE:
            _pause_idle_tick("ad")   # N1：tick 末尾再 poll，空转期间 tap/stop/resume 即时执行
            continue

        # ---- M1：暂停冻结计时器——resume 后第一拍把暂停时长补偿到本轮各
        #      计时基准，防长时间接管后 ROUND_TIMEOUT/leaving/R7 停留误触发 ----
        if _PAUSED_AT is not None:
            _paused_delta = time.time() - _PAUSED_AT
            _PAUSED_AT = None
            start += _paused_delta
            leaving_until += _paused_delta
            if r7_dwell_since is not None:
                r7_dwell_since += _paused_delta
            if _GLOBAL_START is not None:   # 全局超时基准同构补偿(广告轮内部收到 resume 时防 global_timeout 误触发)
                _GLOBAL_START += _paused_delta

        # ---- 超时保护 ----
        if global_expired():
            logging.warning("整体运行超过 %d 秒，安全退出广告轮", GLOBAL_TIMEOUT)
            return "global_timeout"
        if time.time() - start > ROUND_TIMEOUT:
            logging.warning("单轮超过 %d 秒未回列表，非杀恢复强制脱困", ROUND_TIMEOUT)
            log_warning("ROUND-TIMEOUT",
                        "单轮超过 %d 秒未回列表，非杀恢复强制脱困" % ROUND_TIMEOUT)
            force_exit()
            return "round_timeout"

        items, _round_wh = ocr_texts()
        texts = text_list(items)
        seen_ad = seen_ad or _ad_evidence_in(texts)
        # Bug2：每轮统一取一次前台 App，供 R6 与首页拦截共用
        bundle, name = frontmost()
        if _R6_SB_KILL_STREAK and bundle and "fleamarket" in bundle:
            _R6_SB_KILL_STREAK = 0   # 2026-10(R6 护栏)：闲鱼已回前台，连杀保险计数归零
        _write_state_file(texts, phase="ad", foreground=name or bundle)   # M2①：广告轮每拍写状态

        # ---- 2026-10(C5) R3 防重复钻坑：上一拍 R3 红按钮点击后的落点检查——
        #      落入陷阱页/落地页则计数，同轮内第 2 次起不再点 R3(改走关闭/
        #      滑动路径)，防止像实测日志那样反复点红按钮钻进 App Store/转账页。
        if r3_armed:
            r3_armed = False
            if _trap_page_in(texts) or _landing_page_in(texts):
                r3_bad += 1
                r3_nochange = 0    # 落入新页属页面变化，无变化计数归零
                log_decision("R3-GUARD", texts,
                             "R3 红按钮点击后落入陷阱/落地页(第%d次)，同轮第 2 次起不再点 R3"
                             % r3_bad, "ocr")
            elif (r3_pre_texts is not None
                  and _texts_similar(_strip_dynamic_noise(r3_pre_texts),
                                     _strip_dynamic_noise(texts))):
                # 2026-10(缺口3)：页面变化复核——倒计时数字(如 再逛45秒->再逛44秒)
                # 属动态噪声已滤除，滤后相似=点击无效。与 r3_bad 并行，任一达标禁用。
                r3_nochange += 1
                log_decision("R3-GUARD-NOCHANGE", texts,
                             "R3 红按钮点击后页面无变化(第%d/%d次)"
                             % (r3_nochange, R3_NOCHANGE_LIMIT), "ocr")
            else:
                r3_nochange = 0    # 页面已变化：无变化计数归零
            r3_pre_texts = None

        # ---- 已回到任务列表？（leaving 宽限期内禁止判定，Bug1）----
        if time.time() >= leaving_until and at_task_list(items):
            if seen_ad:
                log_decision("LIST", texts, "已回到任务列表(证据=本轮见过广告特征)", "ocr")
                return "done"
            if _progress_increased(items):
                log_decision("LIST", texts, "已回到任务列表(证据=任务进度比 PICK 前增大)", "ocr")
                return "done"
            log_decision("LIST", texts,
                         "回列表但无广告特征且进度未增大 -> invalid 不计完成数", "ocr")
            return "invalid"

        # ---- 2026-10(缺口1)：淘宝中转/下载页(领奖后/浏览中跳转)拦截，
        #      放在任务/广告规则之前处置(TAOBAO-JUMP)；绝不点『打开/下载淘宝』----
        if _taobao_jump_page_in(texts):
            if not _handle_taobao_jump(texts):
                if _USER_INTERRUPT:   # H2：处置被接管中断 -> 本轮返回 user_pause
                    return "user_pause"
            r10_miss = 0
            continue

        # ---- R-TRAP（第七次实测修复，优先级最高，在 R11/R10 之前）：陷阱页
        #      快速退出。特征：商家转账-来自拼多多/转账商家/恭喜获得红包+限
        #      时领取。这是「识别陷阱并逃离」——只点左上角关闭标记(X/✕，
        #      OCR 运行时点位，文字语义定位合规)或走退出原语/非杀恢复，
        #      绝不点击页面上任何陷阱按钮，与下载/支付黑名单语义严格区分。
        #      修 192.168.1.242 实测：同页 LLM 节流后 R10 干滑 24 次约
        #      2.5 分钟才脱困。----
        #      2026-10(A6/C4)：识别顺序改为 独立 X/× 优先 -> 合并体『<X』
        #      拆分点击(A5，不点几何中心) -> 纯箭头/『＜返回』类(左上窗口)；
        #      对关闭标记/拆分点击无效 TRAP_ESCAPE_INEFF_LIMIT(2) 次后跳过
        #      UI 级恢复中间步骤，直接 swipe_ios_back -> 仍失败直接走恢复链
        #      c 级(_recover_home_phase)，不再耗满 150s 才 FORCE-EXIT。
        if _trap_page_in(texts):
            trap_close = _find_trap_close(items)
            trap_merged = None
            if trap_close and _is_arrow_x_combo(trap_close.get("text")):
                # TRAP_X_TEXTS 命中的是合并体『<X』——按拆分点击处理，不当独立 X
                trap_merged = trap_close
                trap_close = None
            if trap_close is None and trap_merged is None:
                # 2026-10(RC2)：独立 X/合并体均无 -> 找纯箭头/『＜返回』类
                # (左上窗口；陷阱页调用自带 _trap_page_in 门控，不再要求广告特征)
                arrow_it, arrow_kind = _find_topleft_arrow_close(
                    items, texts, require_ad_context=False)
                if arrow_it and arrow_kind == "merged":
                    trap_merged = arrow_it
                elif arrow_it:
                    trap_close = arrow_it
            if (trap_close or trap_merged) and _dwell_hold(texts):
                # 2026-10(任务未完成就想退出)：任务视频倒计时中跳过关闭点击
                # (陷阱页特征与倒计时特征通常互斥，此处为防御一致性保留)
                log_decision("CLOSE-SKIP-DWELL", texts,
                             "任务视频倒计时中，暂不退出，交回 R7 dwell 等待", "ocr")
                r10_miss = 0
                time.sleep(SLEEP_EXIT)
                continue
            if trap_close:
                if trap_ineff >= TRAP_ESCAPE_INEFF_LIMIT:
                    # C4：已达无效次数上限，不再重试点击，直接加速脱困
                    trap_ineff = 0
                    if _trap_fast_escape(texts):
                        r10_miss = 0
                        time.sleep(SLEEP_EXIT)
                        continue
                    if _USER_INTERRUPT:   # H1：加速脱困被接管中断(非真实失败)
                        return "user_pause"
                    return "round_timeout"
                _tap(trap_close.get("x"), trap_close.get("y"))
                log_decision("R-TRAP", texts,
                             "陷阱页特征命中，点左上角 OCR 关闭标记『%s』@(%s,%s)，复核是否消失"
                             % (trap_close.get("text"), trap_close.get("x"),
                                trap_close.get("y")), "ocr")
                time.sleep(SLEEP_EXIT)
                items_chk, _ = ocr_texts()
                texts_chk = text_list(items_chk)
                if not _trap_page_in(texts_chk):
                    log_decision("R-TRAP", texts_chk,
                                 "陷阱特征已消失，交回规则循环处理新页面", "ocr")
                    r10_miss = 0
                    trap_ineff = 0
                    time.sleep(SLEEP_EXIT)
                    continue
                trap_ineff += 1
                if trap_ineff >= TRAP_ESCAPE_INEFF_LIMIT:
                    log_decision("R-TRAP", texts_chk,
                                 "OCR 关闭标记点击后陷阱特征未消失(已%d次达上限) "
                                 "-> 加速脱困(跳过 UI 级恢复中间步骤)"
                                 % trap_ineff, "见下")
                    trap_ineff = 0
                    if _trap_fast_escape(texts_chk):
                        r10_miss = 0
                        time.sleep(SLEEP_EXIT)
                        continue
                    if _USER_INTERRUPT:   # H1：加速脱困被接管中断(非真实失败)
                        return "user_pause"
                    return "round_timeout"
                log_decision("R-TRAP", texts_chk,
                             "OCR 关闭标记点击后陷阱特征未消失(第%d/%d次) -> 再试/升级"
                             % (trap_ineff, TRAP_ESCAPE_INEFF_LIMIT), "见下")
                r10_miss = 0
                time.sleep(SLEEP_EXIT)
                continue
            if trap_merged:
                # 2026-10(RC1)：合并体『<X』拆分点击(复扫拆独立 ×/X -> 右端 -> 左端)
                log_decision("R-TRAP", texts,
                             "陷阱页关闭标记为合并体『%s』，走拆分点击(不点几何中心)"
                             % trap_merged.get("text"), "见下")
                if _tap_merged_arrow_split(trap_merged, "R-TRAP", texts):
                    log_decision("R-TRAP", texts,
                                 "合并体拆分点击后页面已变化，交回规则循环处理新页面", "ocr")
                    r10_miss = 0
                    trap_ineff = 0
                    time.sleep(SLEEP_EXIT)
                    continue
                log_decision("R-TRAP", texts,
                             "合并体拆分点击全部无效 -> 加速脱困(跳过 UI 级恢复中间步骤)", "见下")
                if _trap_fast_escape(texts):
                    r10_miss = 0
                    time.sleep(SLEEP_EXIT)
                    continue
                if _USER_INTERRUPT:   # H1：加速脱困被接管中断(非真实失败)
                    return "user_pause"
                return "round_timeout"
            log_decision("R-TRAP", texts,
                         "陷阱页特征命中且无左上角 OCR 关闭标记 -> 立即 exit_ad_page", "见下")
            exit_ad_page(items, prefer_close=True)
            r10_miss = 0
            time.sleep(SLEEP_EXIT)
            continue

        # ---- R-STAY（2026-10 新增）：挽留弹窗『确定退出吗? 再看N秒可得奖励』
        #      +红按钮『继续观看』/『再看看』/『继续逛』+底部『坚持退出』——
        #      任务没做完就触发退出时弹的挽留窗(实测 17:45 迷路根因)。优先级：
        #      R-TRAP 之后、R12/R1 之前(弹窗盖住底层页面，晚处理会被当成广告页
        #      乱点/被 R-RESUME 抢先且无独立计数)。动作：
        #        常规(_EXITING=False)：点红按钮继续观看，把任务做完(每轮限
        #          R_STAY_PER_ROUND 次，轮首归零)；点后复核页面变化；
        #        退出意图(_EXITING=True，exit_ad_page 链内)：改点『坚持退出』
        #          (日志 EXIT-CONFIRM)；无该 token 不点，交回后续步骤；
        #        屏幕已有任务完成标记(_task_done_in)：不拦，放行 CLAIM/退出
        #          流程——任务完成了就痛快回。----
        # 2026-10(NAV-RESCUE 关联)：触发条件扩为 _exit_confirm_in 或
        # _dwell_hit——实测 11:47『再看21s可领取奖励』形态无『确定退出吗』，
        # 旧条件不触发致『继续观看』无人点；dwell 命中+挽留红按钮(归一精确)
        # 在场时同样应点继续观看。普通任务视频页无挽留 token，stay_it 为
        # None 自然落空，无副作用；点后复核/R_STAY_PER_ROUND/坐标守卫不变。
        if ((_exit_confirm_in(texts) or _dwell_hit(texts))
                and not _task_done_in(texts)):
            if _EXITING:
                quit_it = _find_norm_token(items, EXIT_QUIT_TOKEN)
                if quit_it:
                    allowed, _cnt = _tap_coord_allowed(quit_it.get("x"), quit_it.get("y"))
                    if allowed:
                        _tap_coord_record(quit_it.get("x"), quit_it.get("y"))
                        _tap(quit_it.get("x"), quit_it.get("y"))
                        log_decision("EXIT-CONFIRM", texts,
                                     "挽留弹窗+退出意图：点『坚持退出』完成退出", "ocr")
                        time.sleep(SLEEP_EXIT)
                        continue
                # 无『坚持退出』token -> 不点，落入后续规则处理
            else:
                stay_it = _find_norm_token(items, *EXIT_STAY_TOKENS)
                if stay_it and _R_STAY_USED < R_STAY_PER_ROUND:
                    allowed, _cnt = _tap_coord_allowed(stay_it.get("x"), stay_it.get("y"))
                    if allowed:
                        _R_STAY_USED += 1
                        _tap_coord_record(stay_it.get("x"), stay_it.get("y"))
                        _tap(stay_it.get("x"), stay_it.get("y"))
                        log_decision("R-STAY", texts,
                                     "挽留弹窗：点『%s』继续观看以完成任务(第%d/%d次)"
                                     % ((stay_it.get("text") or "").strip(),
                                        _R_STAY_USED, R_STAY_PER_ROUND), "ocr")
                        time.sleep(SLEEP_EXIT)
                        items_chk, _ = ocr_texts()
                        texts_chk = text_list(items_chk)
                        if not _texts_similar(texts, texts_chk):
                            log_decision("R-STAY", texts_chk,
                                         "点后页面已变化，交回规则循环处理新页面", "ocr")
                            _tap_coord_reset()   # 页面已变化，连点计数归零
                        r10_miss = 0
                        continue
                # 达上限/无红按钮/坐标连点达上限 -> 落入后续规则处理

        # ---- R12(v9 用户规则，与导航阶段共用 _handle_leave_confirm)：离开
        #      确认弹窗『确认要离开吗？放弃奖励离开/抓住奖励机会』-> 点
        #      『抓住奖励机会』留下等奖励发放；停留耗尽才放弃离开。停留后
        #      重置 R7 浏览基线再等一个发放周期。----
        if _leave_confirm_in(texts):
            act = _handle_leave_confirm(items, texts, "AD")
            if act:
                r7_last_texts = list(texts)
                r7_dwell_since = time.time()
                r10_miss = 0
                continue

        # ---- R1：同时含『奖励已领取』和『跳过』-> 点跳过(不点广告右上角 X) ----
        if any("奖励已领取" in t for t in texts) and find_skip(items):
            skip = find_skip(items)
            _tap(skip.get("x"), skip.get("y"))
            log_decision("R1", texts, "点『跳过』@(%s,%s)" % (skip.get("x"), skip.get("y")), "ocr")
            r10_miss = 0
            time.sleep(SLEEP_EXIT)
            continue

        # ---- R2：含『限时领取』(倒计时页) -> 不等待不浏览，直接退出 ----
        if any("限时领取" in t for t in texts):
            r_exit = exit_ad_page(items, prefer_close=(r2_count >= 2))
            r2_count += 1
            if r_exit == "user_interrupted":
                # H1：退出被用户接管中断 -> 本轮返回 user_pause(不计 timeout)
                log_decision("R2", texts,
                             "退出被用户接管中断 -> 本轮返回 user_pause", "user")
                return "user_pause"
            if r_exit == "recover:failed":
                # Task#21(B2)：非杀恢复失败(页面连续无变化) -> 记 round_timeout，不循环
                log_decision("R2", texts,
                             "退出且非杀恢复失败(页面连续无变化) -> 本轮记 round_timeout",
                             "recover")
                return "round_timeout"
            log_decision("R2", texts, "限时领取倒计时页，立即退出(第%d次)" % r2_count, "见上")
            r10_miss = 0
            time.sleep(SLEEP_EXIT)
            continue

        # ---- R3：弹窗红按钮 -> 直接点 ----
        #      2026-10(C5)：同轮内 R3 点击曾落入陷阱/落地页(r3_bad>=1)时
        #      第 2 次起不再点红按钮，不 continue 落入后续规则(R-RESUME/
        #      R-CLOSE-X/R10)处理，防反复点红按钮钻进 App Store/转账页。
        #      2026-10 实测修复：『更快拿奖』族改走 _pick_redbtn_token 按钮
        #      优先选择——旧 find_text 子串顺序匹配会先命中顶部横幅
        #      『15秒更快拿奖』而非底部红按钮『我要更快拿奖』-> 点横幅无变化
        #      -> r3_nochange 误计 2 次整轮禁用 R3 -> R7 干等满 30 秒。
        r3 = (_pick_redbtn_token(items)
              or find_text(items, "我要减广告时长", "我要加速", "我要立即领奖"))
        if r3:
            if r3_bad >= 1 or r3_nochange >= R3_NOCHANGE_LIMIT:
                log_decision("R3", texts,
                             "R3 守卫触发(陷阱/落地页=%d次+页面无变化=%d次) -> 本轮禁用红按钮，"
                             "改走 R10/关闭/滑动路径" % (r3_bad, r3_nochange), "见下")
            else:
                r3_armed = True   # 下一拍检查落点+页面变化复核(R3-GUARD)
                r3_pre_texts = list(texts)   # 2026-10(缺口3)：复核基线
                _tap(r3.get("x"), r3.get("y"))
                log_decision("R3", texts, "点红按钮『%s』" % r3.get("text"), "ocr")
                r10_miss = 0
                time.sleep(SLEEP_EXIT)
                continue

        # ---- R4：『返回继续体验』/『返回刚才页面』-> 点 ----
        r4 = find_text(items, "返回继续体验", "返回刚才页面")
        if r4:
            _tap(r4.get("x"), r4.get("y"))
            log_decision("R4", texts, "点『%s』" % r4.get("text"), "ocr")
            r10_miss = 0
            time.sleep(SLEEP_EXIT)
            continue

        # ---- R5：App Store 弹层(含『完成』且有评分/App名) -> 等10秒再点完成 ----
        done_btn = find_text(items, "完成", exact=True)
        if done_btn and has_rating(texts):
            logging.info("R5 命中 App Store 弹层，先等 %d 秒", SLEEP_APPSTORE)
            time.sleep(SLEEP_APPSTORE)
            items2, _ = ocr_texts()
            done2 = find_text(items2, "完成", exact=True)
            if done2:
                _tap(done2.get("x"), done2.get("y"))
                log_decision("R5", text_list(items2), "点『完成』OCR 坐标", "ocr")
            else:
                # App Store 是原生页，AX 树可靠：tap_element exact『完成』
                ok = tap_element_ax("完成", exact=True)
                log_decision("R5", texts,
                             "OCR 找不到『完成』，tap_element exact『完成』(%s)"
                             % ("已点击" if ok else "未命中"), "ax")
            r10_miss = 0
            time.sleep(SLEEP_EXIT)
            continue

        # ---- R-EXP（2026-10 新增，R6-PERM 同层之前）：『温馨提示』体验领奖
        #      引导弹窗——实测视频广告结束后弹出：标题『温馨提示』+正文『体验几秒
        #      就能领奖～』+红色大按钮『去领取奖励』+文字按钮『坚持退出』，上方常伴
        #      广告横幅(『去体验15秒可立即领奖|跳过』)，背景支付宝红包广告。旧规则
        #      全不识别 -> 卡死不动。链路：点『去领取奖励』-> 设预期跳转窗口
        #      (EXPECT_OPEN 25s)+外部体验停留窗(EXTERNAL_DWELL 6s) -> 系统授权
        #      弹窗『想要打开』(窗口内 R6-PERM-OPEN 点『打开』) -> R6-DWELL-EXTERNAL
        #      停留体验 -> 到期 R6 杀回闲鱼，由既有 claim/规则链接手领奖。
        #      『坚持退出』不在此处理(留给 exit 链 5c/R-STAY _EXITING 分支，
        #      token=EXIT_QUIT_TOKEN 已存在)。每轮限 R_EXP_PER_ROUND(2) 次。----
        if _exp_guide_in(texts):
            exp_btn = _find_norm_token(items, EXP_AWARD_TOKEN)
            if exp_btn is None:
                log_decision("R-EXP", texts,
                             "体验领奖引导特征命中但无精确『去领取奖励』token -> 不点击，交后续规则", "见下")
            elif _R_EXP_USED >= R_EXP_PER_ROUND:
                log_decision("R-EXP", texts,
                             "体验引导本轮已点 %d 次达上限 -> 不再点，交后续规则" % _R_EXP_USED, "见下")
            else:
                _R_EXP_USED += 1
                _tap(exp_btn.get("x"), exp_btn.get("y"))
                _EXPECT_OPEN_UNTIL = time.time() + EXP_EXPECT_OPEN_SECS
                _EXTERNAL_DWELL_UNTIL = time.time() + EXP_EXTERNAL_DWELL_SECS
                log_decision("R-EXP", texts,
                             "体验领奖引导：去完成体验(点『去领取奖励』第%d/%d次，"
                             "预期跳转窗口%ds/外部停留%ds)"
                             % (_R_EXP_USED, R_EXP_PER_ROUND, EXP_EXPECT_OPEN_SECS,
                                EXP_EXTERNAL_DWELL_SECS), "ocr")
                r10_miss = 0
                time.sleep(SLEEP_EXIT)
                items_chk, _ = ocr_texts()
                texts_chk = text_list(items_chk)
                if _perm_dialog_in(texts_chk):
                    log_decision("R-EXP", texts_chk,
                                 "点后系统授权弹窗已出现，预期跳转窗口内将点『打开』", "ocr")
                elif _texts_similar(texts, texts_chk):
                    log_decision("R-EXP", texts_chk,
                                 "点后页面无变化(已点%d次)，弹窗仍在将重试/达上限交后续规则"
                                 % _R_EXP_USED, "ocr")
                else:
                    log_decision("R-EXP", texts_chk,
                                 "点后页面已变化，交回规则循环处理新页面", "ocr")
                continue

        # ---- R6-PERM（2026-10 新增，插在 R6 之前）：系统授权弹窗
        #      『"闲鱼"想要打开"支付宝"』(取消/打开)——弹窗由 SpringBoard 呈现，
        #      frontmost()=springboard，无本规则时落进 R6 杀 SpringBoard
        #      (=respring 重启桌面，弹窗依旧，实测 14:05-14:06 连杀 3 次)。
        #      处置：点『取消』OCR 运行时坐标，留在当前应用继续看视频；绝不点
        #      『打开』(跳出闲鱼任务即断)。每轮限 R6_PERM_PER_ROUND(3) 次
        #      (轮首归零)为唯一上限——不接 C3 同坐标连点守卫：系统弹窗按钮
        #      位置固定，坐标守卫(同坐标限 2 次)会让 3 次上限形同虚设；点后
        #      复核弹窗消失；达上限/无『取消』
        #      token -> 不点击落入 R6 护栏(R6-SKIP-DIALOG)与
        #      R10 升级路径。----
        if _perm_dialog_in(texts):
            # 2026-10(体验领奖)：R-EXP 引导点击后的预期跳转窗口内 -> 点『打开』
            # 放行跳转(体验须真实进入支付宝完成)；点后清窗口(停留窗保留)；
            # 无『打开』token 回落点『取消』保底。窗口外维持原『取消』逻辑。----
            if _expect_open_active():
                open_it = _find_norm_token(items, EXP_OPEN_TOKEN)
                if open_it is not None:
                    _tap(open_it.get("x"), open_it.get("y"))
                    log_decision("R6-PERM-OPEN", texts,
                                 "预期跳转：允许打开外部应用(点『打开』@(%s,%s))"
                                 % (open_it.get("x"), open_it.get("y")), "ocr")
                    _EXPECT_OPEN_UNTIL = 0.0   # 窗口已消费(停留窗 _EXTERNAL_DWELL_UNTIL 保留)
                    r10_miss = 0
                    time.sleep(SLEEP_LAUNCH)
                    continue
                log_decision("R6-PERM", texts,
                             "预期跳转窗口内但无精确『打开』token -> 回落点『取消』", "见下")
            perm_cancel = _find_perm_cancel(items)
            if perm_cancel is None:
                log_decision("R6-PERM", texts,
                             "系统授权弹窗在场但 OCR 无精确『取消』token -> 不点击，交后续规则", "见下")
            elif _R6_PERM_USED >= R6_PERM_PER_ROUND:
                log_decision("R6-PERM", texts,
                             "授权弹窗仍在，本轮『取消』已点 %d 次达上限 -> 不再点，"
                             "交 R6 护栏/R10 升级处理" % _R6_PERM_USED, "见下")
            else:
                _R6_PERM_USED += 1
                _tap(perm_cancel.get("x"), perm_cancel.get("y"))
                log_decision("R6-PERM", texts,
                             "系统授权弹窗：取消跳转，留在当前应用(点『取消』第%d/%d次)"
                             % (_R6_PERM_USED, R6_PERM_PER_ROUND), "ocr")
                r10_miss = 0
                time.sleep(SLEEP_EXIT)
                items_chk, _ = ocr_texts()
                texts_chk = text_list(items_chk)
                if _perm_dialog_in(texts_chk):
                    log_decision("R6-PERM", texts_chk,
                                 "点后弹窗仍在(第%d次)，达上限后交 R6 护栏/R10 升级"
                                 % _R6_PERM_USED, "ocr")
                else:
                    log_decision("R6-PERM", texts_chk,
                                 "点后弹窗已消失，留在当前应用继续任务", "ocr")
                continue

        # ---- R6：前台非闲鱼(跳外部 App) -> 等10秒 -> 杀该 App -> 切回闲鱼 ----
        #      2026-10 护栏(R6-SKIP-DIALOG)：系统授权弹窗在场(R6-PERM 同判定)
        #      时前台必为 SpringBoard，杀 SpringBoard=respring 且弹窗依旧
        #      (实测 14:05 连杀 3 次无效) -> 跳过杀/切回动作，交 R10 等后续
        #      规则升级处理。
        #      2026-10 体验领奖(R6-DWELL-EXTERNAL)：前台为真实外部 App(非
        #      springboard)且体验停留窗生效(_EXTERNAL_DWELL_UNTIL，R-EXP 点击
        #      后 6s) -> 跳过杀/切回，等体验完成后到期自动走原杀回逻辑。
        #      2026-10 springboard 连杀保险(R6-SB-GUARD)：无论弹窗检测与否，
        #      连续 R6_SB_KILL_MAX(2) 次 R6 杀 springboard 且前台仍非闲鱼
        #      -> 不再第三次 respring，改走 recover_to_xianyu 恢复链(防无限
        #      respring 循环)；闲鱼回前台/杀非 springboard 外部 App 时归零。----
        if bundle and "fleamarket" not in bundle:
            if _perm_dialog_in(texts):
                log_decision("R6-SKIP-DIALOG", texts,
                             "系统授权弹窗在场(前台=%s)，跳过杀 springboard/切回动作，"
                             "交后续规则(R10/LLM/恢复链)处理" % bundle, "见下")
                # 弹窗文字不含 R7-R9 特征，落空到 R10 计 miss 后升级退出/恢复
            elif (bundle != BUNDLE_SPRINGBOARD and _external_dwell_active()):
                # 体验停留期 continue 跳过本拍闲鱼规则——在支付宝里执行
                # R7 上滑/R-CLOSE-X 点 X 是错误动作；到期后走 R6 原杀回逻辑。
                log_decision("R6-DWELL-EXTERNAL", texts,
                             "体验停留中(前台=%s)，跳过杀/切回，等 %d 秒体验窗到期后切回闲鱼"
                             % (bundle, EXP_EXTERNAL_DWELL_SECS), "见下")
                r10_miss = 0
                time.sleep(1)
                continue
            elif (bundle == BUNDLE_SPRINGBOARD
                  and _R6_SB_KILL_STREAK >= R6_SB_KILL_MAX):
                log_decision("R6-SB-GUARD", texts,
                             "连续 %d 次 R6 杀 springboard 前台仍非闲鱼 -> 不再 respring，"
                             "改走 recover_to_xianyu 恢复链" % _R6_SB_KILL_STREAK, "recover")
                _R6_SB_KILL_STREAK = 0
                if not recover_to_xianyu("r6_springboard_loop"):
                    if _USER_INTERRUPT:   # H1：被接管中断(非真实失败)
                        return "user_pause"
                    # Task#21(B2)：恢复失败 -> 记 round_timeout，不循环
                    log_decision("R6-SB-GUARD", texts,
                                 "非杀恢复失败(页面连续无变化) -> 本轮记 round_timeout", "recover")
                    return "round_timeout"
                r10_miss = 0
                time.sleep(SLEEP_LAUNCH)
                continue
            else:
                logging.info("R6 前台为外部 App %s(%s)，等 %d 秒后杀掉并切回闲鱼",
                             name, bundle, SLEEP_CROSS_APP)
                time.sleep(SLEEP_CROSS_APP)
                if not _DRY_RUN:
                    mcp_call("kill_app", {"bundle_id": bundle})
                    time.sleep(SLEEP_EXIT)
                    mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
                else:
                    logging.info("[DRY-RUN] 本应 kill_app(%s)+launch 闲鱼", bundle)
                if bundle == BUNDLE_SPRINGBOARD:
                    _R6_SB_KILL_STREAK += 1   # 保险计数：连续杀桌面场景
                else:
                    _R6_SB_KILL_STREAK = 0    # 杀的是真实外部 App：场景已变，归零
                log_decision("R6", texts, "杀外部 App %s 并切回闲鱼" % bundle, "ax")
                r10_miss = 0
                time.sleep(SLEEP_LAUNCH)
                continue

        # ---- R7：浏览页(含『再逛』或『浏览』且含『秒』) -> 真实上滑并停留 ----
        # BUG-B：红果短剧『直投点击并浏览广告详情15秒』页文字静止，服务端
        # 15 秒后已发放奖励，但仅靠上滑永远等不到页面变化 -> 耗尽
        # ROUND_TIMEOUT 被记为超时轮。增加同页面停留跟踪：OCR 文字集合
        # 重合度(_texts_similar)判定同一页面持续 >=R7_DWELL_EXIT 秒 -> 视为
        # 奖励已在服务端发放，主动 exit_ad_page 退出回列表领奖
        # (R7-DWELL-EXIT)，不再滑动干等超时。
        if (any("再逛" in t for t in texts) or any("浏览" in t for t in texts)) \
                and any("秒" in t for t in texts):
            # 用户规则：停留时长按屏幕提示词动态解析(『浏览广告详情10秒即可
            # 获得奖励』->10，『…15秒』->15)，再加缓冲确保服务端已发放。
            need = _parse_browse_seconds(texts)
            threshold = need + R7_DWELL_BUFFER
            now = time.time()
            if r7_last_texts is not None and r7_dwell_since is not None \
                    and _texts_similar(r7_last_texts, texts):
                dwell = now - r7_dwell_since
            else:
                r7_last_texts = texts
                r7_dwell_since = now
                dwell = 0.0
            if dwell >= threshold:
                r7_last_texts, r7_dwell_since = None, None
                log_decision("R7-DWELL-EXIT", texts,
                             "浏览页同页面持续 %d 秒(>=屏幕提示%d秒+缓冲%d)，视为奖励已在服务端发放，"
                             "退出回列表领奖" % (int(dwell), need, R7_DWELL_BUFFER), "见下")
                r_exit = exit_ad_page(items, prefer_close=False)
                if r_exit == "user_interrupted":
                    # H1：退出被用户接管中断 -> 本轮返回 user_pause
                    log_decision("R7-DWELL-EXIT", texts,
                                 "退出被用户接管中断 -> 本轮返回 user_pause", "user")
                    return "user_pause"
                if r_exit == "recover:failed":
                    # Task#21(B2)：非杀恢复失败(页面连续无变化) -> 记 round_timeout，不循环
                    log_decision("R7-DWELL-EXIT", texts,
                                 "退出且非杀恢复失败(页面连续无变化) -> 本轮记 round_timeout",
                                 "recover")
                    return "round_timeout"
                r10_miss = 0
                time.sleep(SLEEP_EXIT)
                continue
            swipe_up()
            log_decision("R7", texts,
                         "浏览页真实上滑，停留 %d 秒(同页面已停留 %d 秒/屏幕提示需 %d 秒)"
                         % (SLEEP_BROWSE, int(dwell), need), "ratio-swipe")
            r10_miss = 0
            time.sleep(SLEEP_BROWSE)
            continue

        # ---- R8：『恭喜获得奖励』弹窗 ----
        if any("恭喜获得奖励" in t for t in texts):
            trap_word = next((t for t in texts if t.strip() in
                              ("立即下载领取", "下载试试", "立即下载")), None)
            trap_page = any("立享优惠" in t for t in texts)
            exact_btn = find_text(items, "立即领取", exact=True)
            if trap_word or trap_page:
                # 下载/优惠陷阱：绝不点，走 R2 退出路径
                r_exit = exit_ad_page(items, prefer_close=(r2_count >= 2))
                r2_count += 1
                if r_exit == "user_interrupted":
                    # H1：退出被用户接管中断 -> 本轮返回 user_pause
                    log_decision("R8-TRAP", texts,
                                 "退出被用户接管中断 -> 本轮返回 user_pause", "user")
                    return "user_pause"
                if r_exit == "recover:failed":
                    # Task#21(B2)：非杀恢复失败(页面连续无变化) -> 记 round_timeout，不循环
                    log_decision("R8-TRAP", texts,
                                 "退出且非杀恢复失败(页面连续无变化) -> 本轮记 round_timeout",
                                 "recover")
                    return "round_timeout"
                log_decision("R8-TRAP", texts,
                             "检测到陷阱(%s/立享优惠=%s)，不点，退出"
                             % (trap_word, trap_page), "见上")
                r10_miss = 0
                time.sleep(SLEEP_EXIT)
                continue
            if exact_btn:
                _tap(exact_btn.get("x"), exact_btn.get("y"))
                log_decision("R8", texts, "点按钮『立即领取』", "ocr")
                r10_miss = 0
                time.sleep(SLEEP_EXIT)
                continue

        # ---- R9：『上滑或点击领取』-> 上滑一次 ----
        if any("上滑或点击领取" in t for t in texts):
            swipe_up()
            log_decision("R9", texts, "上滑一次以计时", "ratio-swipe")
            r10_miss = 0
            time.sleep(SLEEP_SWIPE)
            continue

        # ---- R-HOME（Bug2 修复）：前台=闲鱼但屏幕既非任务列表也无广告标记，
        #      且命中首页特征(搜索框/底部标签栏/推荐流文字)。exit_ad_page 的
        #      kill+relaunch 后常落在闲鱼首页，R10 上滑只会空转直到 150s 超时
        #      (16:02-16:04 实测 3 轮各浪费 150s)。立即结束本轮并重导航回任务
        #      列表；本轮不计完成数(main 中与 invalid 同等处理)。----
        if (bundle and "fleamarket" in bundle) and not at_task_list(items) \
                and not _ad_evidence_in(texts) and _is_xianyu_home(texts):
            log_decision("R-HOME", texts,
                         "前台=闲鱼且屏幕为首页特征(非任务列表/无广告标记)，结束本轮并重导航任务列表",
                         "ax")
            if goto_task_list() == "user_pause":
                return "user_pause"   # H2：重导航被接管中断 -> 向上传播
            return "home_detected"

        # ---- R11（用户指示）：系统弹层『无法连接 iTunes Store』白屏 -> 下滑关闭。
        #      优先级在 R10 升级之前；下滑为手势(比例合规)；复核弹层未消失再滑一次。----
        if _itunes_error_in(texts):
            swipe_down_close()
            log_decision("R11", texts,
                         "系统弹层『无法连接 iTunes Store』下滑关闭，复核弹层是否消失", "ratio-swipe")
            time.sleep(SLEEP_EXIT)
            items_chk, _ = ocr_texts()
            if _itunes_error_in(text_list(items_chk)):
                swipe_down_close()
                log_decision("R11", text_list(items_chk),
                             "iTunes 错误弹层未消失，再下滑关闭一次", "ratio-swipe")
                time.sleep(SLEEP_EXIT)
            continue

        # ---- R-RESUME（2026-10 新增，RC6）：『继续播放/继续逛/继续体验』类
        #      视频打断弹窗恢复按钮 -> 直接点它恢复播放。优先级：高于 R10 盲滑
        #      与 R-CLOSE-X(弹窗出现时先恢复播放、不退出)，低于 R-TRAP；置于
        #      R11 之后、R-CLOSE-X 之前(最小侵入位置)。按用户指示：匹配只按
        #      OCR 文字(_find_resume_button)，位置(y)只记日志不作硬门槛；点击
        #      用该 token 自带 OCR 运行时 tap 坐标；防护仅两条(token 含下载/
        #      支付/转账/红包排除、整屏 TRAP 特征词绝不点)；防死循环：同一
        #      token 最多点 RESUME_CLICK_LIMIT(2) 次，第 3 次出现判无效升级退出链。----
        resume_it = _find_resume_button(items, texts)
        if resume_it:
            resume_tok = (resume_it.get("text") or "").strip()
            resume_cnt = _RESUME_CLICKS.get(resume_tok, 0)
            log_decision("R-RESUME", texts,
                         "『继续』类恢复按钮『%s』@(%s,%s) 命中(位置仅日志不作门槛)"
                         % (resume_tok, resume_it.get("x"), resume_it.get("y")), "ocr")
            if resume_cnt >= RESUME_CLICK_LIMIT:
                log_decision("R-RESUME", texts,
                             "『%s』已点 %d 次无效，第 3 次出现判无效 -> 升级退出链"
                             % (resume_tok, resume_cnt), "见下")
                r_exit = exit_ad_page(items, prefer_close=True)
                if r_exit == "user_interrupted":
                    # H1：升级退出被用户接管中断 -> 本轮返回 user_pause
                    log_decision("R-RESUME", texts,
                                 "升级退出被用户接管中断 -> 本轮返回 user_pause", "user")
                    return "user_pause"
                if r_exit == "recover:failed":
                    log_decision("R-RESUME", texts,
                                 "升级退出非杀恢复失败(页面连续无变化) -> 本轮记 round_timeout",
                                 "recover")
                    return "round_timeout"
                r10_miss = 0
                time.sleep(SLEEP_EXIT)
                continue
            _RESUME_CLICKS[resume_tok] = resume_cnt + 1
            _tap(resume_it.get("x"), resume_it.get("y"))
            log_decision("R-RESUME", texts,
                         "点『%s』@(%s,%s) 恢复视频播放(第%d/%d次，坐标=token 自带运行时 tap 点)"
                         % (resume_tok, resume_it.get("x"), resume_it.get("y"),
                            resume_cnt + 1, RESUME_CLICK_LIMIT), "ocr")
            time.sleep(SLEEP_EXIT)
            items_chk, _ = ocr_texts()
            texts_chk = text_list(items_chk)
            if _texts_similar(texts, texts_chk):
                log_decision("R-RESUME", texts_chk,
                             "点『继续』后页面无变化(已点%d次)，再次出现将判无效"
                             % _RESUME_CLICKS[resume_tok], "ocr")
            else:
                log_decision("R-RESUME", texts_chk,
                             "点『继续』后页面已变化，交回规则循环", "ocr")
            r10_miss = 0
            time.sleep(SLEEP_EXIT)
            continue

        # ---- R-CLOSE-X（用户规则，v13 实测）：广告/弹层页只要 OCR 见到关闭
        #      标记(X/×/✕/关闭)就直接点它，优先于 R10 盲滑——避免见到 X 却上滑
        #      空转、进而陷入 exit_ad_page→非杀恢复死循环拖延。R3(更快拿奖)/
        #      R7(浏览秒数)/R12(抓住奖励机会)均已在此之前 continue，故奖励页与
        #      离开确认弹窗不受影响；_find_ad_close 自带门控(整屏含广告特征且
        #      标记长度<=2，防把商品标题里的 X 当按钮)。----
        #      2026-10(RC1)：命中箭头+X 合并体『<X』时改走拆分点击
        #      (_tap_merged_arrow_split，不点几何中心)；独立标记点击过同坐标
        #      连点守卫(C3，同坐标至多 2 次)，页面变化后计数归零。----
        x_close = _find_ad_close(items, texts)
        if x_close and _dwell_hold(texts):
            # 2026-10(任务未完成就想退出)：任务视频倒计时中跳过关闭点击——
            # 修复 17:37:24 实测「合并体拆分点击后页面已变化(倒计时数字变)被当
            # 成功 -> 走退出 -> 挽留弹窗迷路」。交回 R7 dwell 等待(倒计时走完/
            # 完成标记出现后再退出)；页面无倒计时特征时行为不变。
            log_decision("CLOSE-SKIP-DWELL", texts,
                         "任务视频倒计时中，暂不退出，交回 R7 dwell 等待", "ocr")
            r10_miss = 0
            time.sleep(SLEEP_EXIT)
            continue
        if x_close:
            if _is_arrow_x_combo(x_close.get("text")):
                log_decision("R-CLOSE-X", texts,
                             "关闭标记为箭头+X 合并体『%s』@(%s,%s)，走拆分点击(不点几何中心)"
                             % (x_close.get("text"), x_close.get("x"),
                                x_close.get("y")), "见下")
                if _tap_merged_arrow_split(x_close, "R-CLOSE-X", texts):
                    log_decision("R-CLOSE-X", texts,
                                 "合并体拆分点击后页面已变化，交回规则循环", "ocr")
                    r10_miss = 0
                    _tap_coord_reset()   # 页面已变化，连点计数归零
                    time.sleep(SLEEP_EXIT)
                    continue
                log_decision("R-CLOSE-X", texts,
                             "合并体拆分点击无效 -> 落入 R10 升级/LLM 处理", "见下")
            else:
                allowed, cnt = _tap_coord_allowed(x_close.get("x"), x_close.get("y"))
                if not allowed:
                    log_decision("R-CLOSE-X", texts,
                                 "关闭标记『%s』@(%s,%s) 同坐标已点 %d 次达上限(±%dpt)，"
                                 "不再重试，落入 R10 升级"
                                 % (x_close.get("text"), x_close.get("x"),
                                    x_close.get("y"), cnt, TAP_REPEAT_TOLERANCE), "见下")
                else:
                    _tap_coord_record(x_close.get("x"), x_close.get("y"))
                    _tap(x_close.get("x"), x_close.get("y"))
                    log_decision("R-CLOSE-X", texts,
                                 "广告/弹层页见关闭标记『%s』@(%s,%s) -> 直接点 X，复核页面变化"
                                 % (x_close.get("text"), x_close.get("x"),
                                    x_close.get("y")), "ocr")
                    time.sleep(SLEEP_EXIT)
                    items_chk, _ = ocr_texts()
                    texts_chk = text_list(items_chk)
                    if not _texts_similar(texts, texts_chk):
                        log_decision("R-CLOSE-X", texts_chk,
                                     "点 X 后页面已变化，交回规则循环处理新页面", "ocr")
                        r10_miss = 0
                        _tap_coord_reset()   # 页面已变化，连点计数归零
                        time.sleep(SLEEP_EXIT)
                        continue
                    log_decision("R-CLOSE-X", texts_chk,
                                 "点 X 后页面无变化 -> 落入 R10 升级/LLM 处理", "见下")

        # ---- R10：都不命中 -> 上滑推进 + 等待（观察项A：连续无命中且见关闭控件则升级退出）----
        r10_miss += 1
        # ---- R10-LLM v2（2026-10 提前触发，用户要求）：规则链连续
        #      LLM_VISION_MISS_STREAK(2) 拍无任何规则命中 -> 由多模态模型看
        #      截图+OCR token 列表决策(在 R10 盲滑之前介入：第一拍仍盲滑，
        #      第二拍起由模型看图处理，新套路第一次出现即处理而非拖到超时)。
        #      旧“最后手段”通道(llm_fallback_decide_and_act)原样保留给
        #      NAV/RECOVER 层；r10_miss 达 R10_STUCK_LIMIT 后仍走下方原
        #      升级退出路径(安全优先，不被 LLM 抢占)。give_up 终止本轮；
        #      频控(每轮 8 次/同 target 2 次/无变化 2 次禁用/tap_graphic
        #      每轮 2 次)见 v2 函数。----
        # ---- R10-A(2026-10)：左上/右上图形按钮定点探测——整屏无任何可用退出
        #      控件(AX 无返回/关闭控件+对应窗口零 OCR token)时，在 LLM 之前
        #      按实测比例定点点图形(左上 ‹ /右上 ✕；确定性兜底：不花钱不依赖
        #      模型，LLM 未开启时也生效；左上没点成功再试右上，各自每流程 2 次)----
        if (LLM_VISION_MISS_STREAK <= r10_miss < R10_STUCK_LIMIT
                and (_probe_topleft_back(items, texts, _round_wh)
                     or _probe_topright_close(items, texts, _round_wh))):
            r10_miss = 0
            r10_click_ineff = 0
            time.sleep(SLEEP_EXIT)
            continue
        if _LLM_ENABLED and LLM_VISION_MISS_STREAK <= r10_miss < R10_STUCK_LIMIT:
            sig, effective = llm_vision_decide_and_act(items, texts, _round_wh,
                                                       miss_streak=r10_miss)
            if sig == "give_up":
                log_decision("LLM-V", texts,
                             "[R10] LLM 视觉兜底 give_up -> 结束本轮，不计完成数，"
                             "交回主循环重新识别", "llm-vision")
                log_warning("STUCK-RESTART",
                            "R10 LLM 视觉兜底 give_up，结束本轮(不计完成数)", "llm-vision")
                return "stuck_restart"
            if effective:
                # 执行了改变页面状态的动作：重置无命中计数（wait 不重置，
                # 页面未变时连续 miss 仍会走到再次触发/升级退出判定）
                r10_miss = 0
                r10_click_ineff = 0
                time.sleep(SLEEP_EXIT)
            else:
                time.sleep(SLEEP_R10)
            continue
        elif LLM_VISION_MISS_STREAK <= r10_miss < R10_STUCK_LIMIT:
            # 2026-10(C)：走到这里=触发区间满足但 LLM 未参与(--llm-fallback
            # 未开启或配置无效)。每轮首次向事件流落黄牌(LLM-V-MISS)，用户
            # 在控制台可见 LLM 是否参与；不改变原有盲滑推进行为
            _warn_llm_v_once("LLM-V-MISS", texts,
                             "规则连续 %d 拍无命中，--llm-fallback 未开启或配置无效"
                             % r10_miss)
        if r10_miss >= R10_STUCK_LIMIT:
            # Bug4：has_close 判定与退出决策基于同一份 AX/OCR 快照，
            # 不再调用 exit_ad_page 二次查询，消除预检/执行结论摇摆
            close_el, close_m = ax_find(EXIT_AX_CLOSE_KEYS)
            skip_it = find_skip(items)
            # 2026-10：has_close 判定统一走 _is_ad_close_mark(与 _find_ad_close
            # 同一标记集合，补 x/X 形状变体)——旧判定 ("✕","×","关闭") 漏 "x"，
            # OCR 明明有 X 却判无控件直接走恢复；2026-10(RC2) 再补左上箭头
            # 白名单(_is_topleft_arrow_mark)，落地页只有『＜返回』类标记时也判
            # 有退出控件，升级 exit_ad_page(内部已接入左上箭头规则)而非直接恢复
            has_close = bool(close_el) or bool(skip_it) or any(
                _is_ad_close_mark(t) or _is_topleft_arrow_mark(t) for t in texts)
            if has_close:
                log_decision("R10", texts,
                             "连续 %d 次无命中且见关闭类控件/×标记，立即退出广告页(不再干等 %d 秒超时)"
                             % (r10_miss, ROUND_TIMEOUT), "见下")
                if close_el:
                    tap_ax_center(close_el)
                    log_decision("R10", texts,
                                 "AX 控件『%s』(type=%s) 中心点点击(同份快照决策)"
                                 % (close_m, close_el.get("type")), "ax")
                elif skip_it:
                    _tap(skip_it.get("x"), skip_it.get("y"))
                    log_decision("R10", texts,
                                 "点 OCR『跳过』@(%s,%s)(同份快照决策)"
                                 % (skip_it.get("x"), skip_it.get("y")), "ocr")
                else:
                    # 仅 OCR 文字见关闭标记而同份快照无控件：直接非杀恢复，不摇摆
                    if not recover_to_xianyu("R10 升级同份快照无控件"):
                        if _USER_INTERRUPT:   # H1：被接管中断(非真实失败)
                            return "user_pause"
                        # Task#21(B2)：恢复失败 -> 记 round_timeout，不循环
                        log_decision("R10", texts,
                                     "非杀恢复失败(页面连续无变化) -> 本轮记 round_timeout",
                                     "recover")
                        return "round_timeout"
                    log_decision("R10", texts,
                                 "OCR 文字见关闭标记但同份 AX/OCR 快照均无控件，直接非杀恢复", "recover")
                    r10_miss = 0
                    r10_click_ineff = 0
                    time.sleep(SLEEP_EXIT)
                    continue
                # Bug3：升级点击效果复核——截图/OCR 对比页面是否变化，
                # 连续 2 次点击无效 -> 非杀恢复并结束本轮(不计完成数)
                time.sleep(SLEEP_EXIT)
                items_chk, _ = ocr_texts()
                chk_texts = text_list(items_chk)
                if _texts_similar(texts, chk_texts):
                    r10_click_ineff += 1
                    if r10_click_ineff >= R10_CLICK_INEFF_LIMIT:
                        log_decision("R10", chk_texts,
                                     "升级点击连续 %d 次页面未变化，非杀恢复并结束本轮(不计完成数)"
                                     % r10_click_ineff, "recover")
                        if not recover_to_xianyu("R10 升级点击连续无效"):
                            if _USER_INTERRUPT:   # H1：被接管中断(非真实失败)
                                return "user_pause"
                            # Task#21(B2)：恢复也失败 -> 记 round_timeout，不循环
                            log_decision("R10", chk_texts,
                                         "非杀恢复失败(页面连续无变化) -> 本轮记 round_timeout",
                                         "recover")
                            return "round_timeout"
                        log_warning("STUCK-RESTART",
                                    "R10 升级点击连续无效，非杀恢复后结束本轮", "recover")
                        return "stuck_restart"
                    log_decision("R10", chk_texts,
                                 "升级点击后页面未变化(%d/%d)，下次升级点击仍无效将非杀恢复"
                                 % (r10_click_ineff, R10_CLICK_INEFF_LIMIT), "ocr")
                else:
                    r10_click_ineff = 0
                    log_decision("R10", chk_texts, "升级点击后页面已变化，继续观察", "ocr")
                r10_miss = 0
                continue
        swipe_up()
        log_decision("R10", texts, "无规则命中，上滑推进广告/浏览页(连续第%d次无命中)"
                     % r10_miss, "ratio-swipe")
        time.sleep(SLEEP_R10)


# ============================================================
# 十二、领奖
# ============================================================
def claim_rewards():
    """回列表后循环领取奖励，match='exact' 防误中标题，最多 MAX_CLAIM 次。"""
    claimed = 0
    for i in range(MAX_CLAIM):
        if global_expired():
            break
        ok = tap_element_ax("领取奖励", exact=True, index=0)
        if not ok:
            logging.info("领奖结束：第 %d 次 no_match（无可领取）", i + 1)
            break
        claimed += 1
        log_decision("CLAIM", ["领取奖励"], "tap_element exact 领奖 第%d次" % claimed, "ax")
        time.sleep(SLEEP_CLAIM)
    logging.info("本轮共领取 %d 次奖励", claimed)
    return claimed


# ============================================================
# 十三、主流程
# ============================================================
def summarize(confirmed=True):
    """统计剩余可做视频任务数。

    BUG-C：复用 pick 的行级判定 _classify_row(含领奖行)——有『领取奖励』
    按钮的行说明该次观看已完成待领奖，同样计入剩余，修同根误判 0。
    confirmed=False(任务列表未确认/屏幕不可读)或 OCR 空时返回 None，
    调用方应显示『未知(屏幕不可读)』而非 0，避免假成功。
    """
    if not confirmed:
        return None
    items, _ = ocr_texts()
    if not items:
        return None
    remaining = 0
    for key in VIDEO_TASK_KEYS:
        row = find_text(items, key)
        if not row or row.get("y") is None:
            continue
        cls, _prog, _btn, _dy = _classify_row(items, row["y"], row.get("text", ""))
        if cls in ("claim", "doable"):
            remaining += 1
    return remaining


def _fmt_remaining(remaining):
    """格式化剩余数：None 表示未知(屏幕不可读)。"""
    return "未知(屏幕不可读)" if remaining is None else str(remaining)


def save_final_screenshot():
    """观察项B：脚本结束前强制落盘一张终态截图供人工确认。

    与启动首帧 SCREENSHOT_PATH(/tmp/mcp_img.png) 区分，终态固定写
    FINAL_SCREENSHOT_PATH(/tmp/xianyu_final.png)；截图为只读操作，
    dry-run 下也执行；dry-run 仅针对点击/滑动类动作。
    """
    res = mcp_call("screenshot")
    imgs = res.get("images") or []
    if not imgs:
        logging.warning("终态截图获取失败(无图像数据)，路径=%s", FINAL_SCREENSHOT_PATH)
        return False
    try:
        data = base64.b64decode(imgs[0])
        with open(FINAL_SCREENSHOT_PATH, "wb") as f:
            f.write(data)
        logging.info("终态截图已保存: %s", FINAL_SCREENSHOT_PATH)
        return True
    except Exception as e:
        logging.warning("终态截图保存失败: %s", e)
        return False


def main():
    global _MCP_URL, _GLOBAL_START, _DRY_RUN, _LLM_ENABLED, _EVENTS_PATH, _CUR_ROUND
    global _CMD_PATH, _STATE_PATH, _USER_INTERRUPT, _PAUSED_AT, _SIGNIN_USED

    parser = argparse.ArgumentParser(
        description="闲鱼每日视频任务全自动脚本（零 token 消耗，仅标准库；"
                    "可选 --llm-fallback 开启云端多模态 LLM 兜底）")
    parser.add_argument("--host", default="192.168.2.107", help="MCP 主机(默认 192.168.2.107)")
    parser.add_argument("--port", type=int, default=8090, help="MCP 端口(默认 8090)")
    parser.add_argument("--rounds", type=int, default=0,
                        help="视频任务轮数，0=做到没有为止(默认 0)")
    parser.add_argument("--dry-run", action="store_true", help="只识别不点击")
    parser.add_argument("--log", default="/tmp/xianyu_auto.log", help="日志文件路径")
    parser.add_argument("--events", default=None,
                        help="决策事件流 JSONL 文件(控制台实时 tail 用)；"
                             "默认自动：/var/mobile/xianyu 存在(手机/HUD)用 "
                             "/var/mobile/xianyu/events.jsonl，否则 /tmp/xianyu_events.jsonl；"
                             "传空串关闭")
    parser.add_argument("--cmd-path", default=None,
                        help="人工接管指令文件(HUD/控制台写入，脚本读到即执行并删除)；"
                             "默认自动选 /var/mobile/xianyu/cmd.json(存在该目录时)否则 "
                             "/tmp/xianyu_cmd.json；传空串关闭")
    parser.add_argument("--state-path", default=None,
                        help="脚本状态文件(每拍覆写，控制台轮询展示)；"
                             "默认自动选 /var/mobile/xianyu/state.json(存在该目录时)否则 "
                             "/tmp/xianyu_state.json；传空串关闭")
    parser.add_argument("--llm-fallback", action="store_true",
                        help="开启云端多模态 LLM 兜底决策层(默认关；配置读环境变量 "
                             "XIANYU_LLM_CONFIG 或脚本同目录 llm_config.json)")
    args = parser.parse_args()

    setup_logging(args.log)
    # 2026-11(HUD 控制台联调)：events/cmd/state 三个人机协作文件默认路径
    # 智能化——/var/mobile/xianyu 是 PY脚本助手(HUD) 的固定目录(events.jsonl/
    # cmd.json 都在这里读写)，存在即在手机上跑，必须与其对齐；桌面跑保持 /tmp。
    # 传空串仍然=显式关闭。HUD 传来的 --log 已由任务配置指定，无需动。
    _XY_DIR = "/var/mobile/xianyu"
    _xy_mode = os.path.isdir(_XY_DIR)
    if args.events is None:
        args.events = os.path.join(_XY_DIR, "events.jsonl") if _xy_mode \
            else "/tmp/xianyu_events.jsonl"
    if args.cmd_path is None:
        args.cmd_path = os.path.join(_XY_DIR, "cmd.json") if _xy_mode \
            else "/tmp/xianyu_cmd.json"
    if args.state_path is None:
        args.state_path = os.path.join(_XY_DIR, "state.json") if _xy_mode \
            else "/tmp/xianyu_state.json"
    _EVENTS_PATH = args.events or None   # 任务1：--events "" 关闭事件流
    _CMD_PATH = args.cmd_path or None     # 任务2：--cmd-path "" 关闭指令通道
    _STATE_PATH = args.state_path or None  # 任务2：--state-path "" 关闭状态文件
    _MCP_URL = "http://%s:%d/mcp" % (args.host, args.port)
    # H3-2：启动清理残留指令文件(.claiming 认领残留一并清)——上次运行残留的
    # stop/pause/tap 若被新运行重放(stop 直接退出/tap 乱点)，必须先清
    if _CMD_PATH:
        for _p in (_CMD_PATH, _CMD_PATH + ".claiming"):
            try:
                if os.path.exists(_p):
                    os.remove(_p)
                    logging.warning("已清理残留指令文件: %s", _p)
            except OSError:
                pass
    # L5：事件文件 >5MB 先轮转(rename 加 .1 后缀)再新建，防无限膨胀
    if _EVENTS_PATH:
        try:
            if os.path.exists(_EVENTS_PATH) \
                    and os.path.getsize(_EVENTS_PATH) > 5 * 1024 * 1024:
                os.replace(_EVENTS_PATH, _EVENTS_PATH + ".1")
                logging.info("事件文件超过 5MB，已轮转为 %s.1", _EVENTS_PATH)
        except OSError:
            pass
    _DRY_RUN = args.dry_run
    _GLOBAL_START = time.time()

    # ---- LLM 兜底开关（默认关；不开时行为与纯规则版本完全一致）----
    if args.llm_fallback:
        if load_llm_config():
            _LLM_ENABLED = True
            logging.info("[LLM] 云端兜底决策层已启用  model=%s  api_base=%s",
                         _LLM_CFG["model"], _LLM_CFG["api_base"])
        else:
            logging.warning("[LLM] --llm-fallback 已开启但配置无效，LLM 兜底保持禁用"
                            "(配置读取顺序: 环境变量 %s -> 脚本同目录 %s)",
                            LLM_CONFIG_ENV, LLM_CONFIG_FILENAME)
    else:
        logging.info("LLM 兜底未开启(--llm-fallback)，全程纯规则决策")

    logging.info("=" * 60)
    logging.info("闲鱼视频任务自动化启动  MCP=%s  rounds=%s  dry_run=%s",
                 _MCP_URL, args.rounds or "无限", _DRY_RUN)
    logging.info("决策事件流 -> %s", _EVENTS_PATH or "(已关闭)")
    logging.info("人工接管指令 <- %s   状态文件 -> %s",
                 _CMD_PATH or "(已关闭)", _STATE_PATH or "(已关闭)")
    logging.info("=" * 60)

    # 初始化屏幕尺寸（仅用于滑动手势比例计算；点击已无任何比例坐标）
    refresh_screen_size()

    # 导航到任务列表；返回：confirmed / nav_failed / screen_unreadable /
    # user_pause(H2/H1：被用户接管中断 -> 等待 resume 后重导航)
    task_list_state = goto_task_list()
    if task_list_state == "user_pause":
        log_decision("NAV", [], "初始导航被用户接管中断 -> 等待 resume 后重导航", "user")
        while True:
            while _USER_PAUSE and not _USER_STOP:
                _pause_idle_tick("nav")
            if _USER_STOP:
                break   # 终态校验前 _USER_STOP 覆盖 stop_reason=user_stop(退出码 0)
            task_list_state = goto_task_list()
            if task_list_state != "user_pause":
                break
    task_list_confirmed = (task_list_state == "confirmed")

    rounds_done = 0
    timeout_rounds = 0    # Bug1：超时未完成轮数单独统计（与完成轮数分开，防虚报）
    stop_reason = "no_task"

    if _DRY_RUN:
        # dry-run：只做一次识别，不进入广告轮
        pick = pick_video_task()
        if task_list_state == "confirmed":
            stop_reason = "dry_run_confirmed"
        elif task_list_state == "screen_unreadable":
            # Bug#3：dry-run 下只有屏幕不可读才是失败态
            stop_reason = "screen_unreadable"
        else:
            # Bug#3：dry-run 屏幕可读但不在任务列表 -> 不算失败，跳过导航类验证
            stop_reason = "dry_run_skip_nav"
        logging.info("[DRY-RUN] 识别结果=%s 任务列表状态=%s 停止原因=%s（未实际执行广告轮）",
                     pick, task_list_state, stop_reason)
        # Bug4：仅在确认在任务列表时统计剩余，否则显示未知(禁止误报 0)
        if task_list_confirmed:
            rem_txt = _fmt_remaining(summarize(True))
        else:
            rem_txt = "未知(未在任务列表)"
        save_final_screenshot()
        logging.info("=" * 60)
        logging.info("[DRY-RUN] 结束  剩余可做视频任务=%s", rem_txt)
        print("\n==== DRY-RUN 结束：识别结果=%s，任务列表状态=%s，剩余可做视频任务=%s ===="
              % (pick, task_list_state, rem_txt))
        # dry-run 退出码：屏幕可读=0(无论是否在任务列表)；屏幕不可读=2
        sys.exit(2 if task_list_state == "screen_unreadable" else 0)

    if task_list_state == "screen_unreadable":
        # 唤醒重试耗尽仍未确认任务列表：不再执行 pick_video_task，避免假成功
        stop_reason = "screen_unreadable"
        logging.warning("任务列表未确认(屏幕不可读)，本次不执行任何视频任务")
    elif not task_list_confirmed:
        # Bug#2：屏幕可读但导航未达任务列表 -> nav_failed，明确提示手动处理
        stop_reason = "nav_failed"
        logging.warning("导航未达任务列表，请手动打开闲鱼币任务页后重跑")
    else:
        claim_reloop = 0    # BUG-A：连续『只领奖未做任务』轮数(防领奖死循环)
        while True:
            # ---- 任务2(人工接管)：每拍开头检查指令文件 ----
            _poll_user_cmd()
            if _USER_STOP:
                stop_reason = "user_stop"
                logging.info("用户停止(接管指令)：主循环收尾退出")
                break
            if _USER_PAUSE:
                # pause 空转拍：只 OCR+写状态+等指令，不执行任何规则/LLM/点击
                # (N1：tick 末尾再 poll，空转期间 tap/stop/resume 即时执行)
                _pause_idle_tick("main")
                continue
            # M1：resume 后第一拍补偿全局超时基准(长时间接管不误触 global_timeout)
            if _PAUSED_AT is not None:
                _GLOBAL_START += time.time() - _PAUSED_AT
                _PAUSED_AT = None
            _write_state_file(phase="main")
            if global_expired():
                stop_reason = "global_timeout"
                logging.warning("整体超时，结束主循环")
                break
            if args.rounds > 0 and rounds_done >= args.rounds:
                stop_reason = "rounds_limit"
                logging.info("已达指定轮数 %d，结束", args.rounds)
                break

            # BUG-A：每次回列表确认后先无条件领一次奖。claim_rewards 为循环
            # exact『领取奖励』点击(无匹配立即返回)，安全；修实测终态 2 个
            # 『领取奖励』整条链路无人认领 -> 币 +0 的漏领缺陷
            _CUR_ROUND = rounds_done + 1    # L2：上移到 claim_rewards 前(领奖事件轮次正确)
            _SIGNIN_USED = 0   # 2026-10(新版任务页)：每轮签到预算归零
            claim_rewards()

            logging.info("---- 第 %d 轮：识别视频任务行 ----", rounds_done + 1)
            pick = pick_video_task()
            if pick == "user_pause":
                # H2：pick 首拍前/淘宝处置命中接管暂停 -> 下一拍 pause 空转分支等待
                continue
            if pick == "taobao_stuck":
                # 2026-10(缺口1)：淘宝中转/下载页处置一次未脱困 -> 重导航后重试
                log_decision("ROUND", [],
                             "淘宝页处置未脱困 -> 重新导航后重试本轮识别", "ocr")
                nav_r = goto_task_list()
                if nav_r == "user_pause":
                    continue   # H1/H2：导航被接管中断 -> 下一拍 pause 空转分支等待
                if nav_r != "confirmed":
                    if _USER_STOP:
                        stop_reason = "user_stop"   # 导航中收到 stop：退出码 0
                        logging.info("用户停止(接管指令)：主循环收尾退出")
                    else:
                        stop_reason = "nav_failed"
                        logging.warning("淘宝页处置后重新导航未达任务列表，结束主循环")
                    break
                continue
            if pick == "unreadable":
                # 运行中屏幕变不可读：不得当作无任务，标记后退出循环
                stop_reason = "screen_unreadable"
                logging.warning("运行中屏幕不可读(OCR 空)，停止主循环")
                break
            if pick == "claimed":
                # BUG-A：本轮命中领奖行已领取(未进广告轮) -> 继续识别，列表
                # 可能还有可做任务；连续多轮只领奖无可做任务判 no_task 防死循环
                claim_reloop += 1
                if claim_reloop >= MAX_CLAIM:
                    stop_reason = "no_task"
                    log_decision("ROUND", [],
                                 "连续 %d 轮只领奖无可做视频任务，判 no_task 结束"
                                 % claim_reloop, "ocr")
                    break
                continue
            if pick != "found":
                # BUG-A：pick_video_task 已含领奖行判定，此处 no_task =
                # 既无可领奖行又无可做视频行
                stop_reason = "no_task"
                break
            claim_reloop = 0

            result = run_ad_round()
            if result == "user_stop":
                # 任务2：run_ad_round 内收到 stop 指令中断本轮 -> 主循环收尾退出
                stop_reason = "user_stop"
                break
            if result == "user_pause":
                # H1：用户接管 pause 中断本轮 -> 不计 timeout_rounds，进入等待
                # (轮询指令+写状态)；resume 后补偿全局基准(M1)，_USER_STOP 则
                # 收尾退出，否则不在任务列表先重导航再继续
                _USER_INTERRUPT = False
                while _USER_PAUSE and not _USER_STOP:
                    _pause_idle_tick("main")
                if _PAUSED_AT is not None:   # M1：暂停补偿全局超时基准
                    _GLOBAL_START += time.time() - _PAUSED_AT
                    _PAUSED_AT = None
                if _USER_STOP:
                    stop_reason = "user_stop"
                    logging.info("用户停止(接管指令)：主循环收尾退出")
                    break
                items, _ = ocr_texts()
                if not at_task_list(items):
                    logging.info("resume 后不在任务列表，重新导航")
                    nav_r = goto_task_list()
                    if nav_r == "user_pause":
                        continue   # 又被接管中断：下一拍 pause 空转分支等待
                    if nav_r != "confirmed":
                        if _USER_STOP:
                            stop_reason = "user_stop"   # 导航中收到 stop：退出码 0
                            logging.info("用户停止(接管指令)：主循环收尾退出")
                        else:
                            stop_reason = "nav_failed"
                            logging.warning("resume 后重导航未达任务列表，结束主循环")
                        break
                continue
            if result == "global_timeout":
                stop_reason = "global_timeout"
                break
            if result == "round_timeout":
                # Bug1：round_timeout 与 invalid 同等对待——不计完成数、不领奖、
                # 重新识别(run_ad_round 内 force_exit 已非杀恢复并重导航)；
                # 摘要单独统计 timeout_rounds，杜绝「完成轮数」虚报
                timeout_rounds += 1
                log_decision("ROUND", [],
                             "本轮记为 round_timeout(累计%d次)，不计完成数不领奖，重新识别"
                             % timeout_rounds, "recover")
                continue
            if result in ("invalid", "home_detected", "stuck_restart"):
                # invalid：回列表但无完成证据(Bug1)；home_detected：Bug2 闲鱼首页
                # 空转拦截(已重导航)；stuck_restart：Bug3 R10 升级点击连续无效
                # (已非杀恢复)。均不计完成数、不领奖，重新识别
                log_decision("ROUND", [],
                             "本轮记为 %s，不计完成数不领奖，重新识别" % result, "ocr")
                continue
            # 有完成证据的轮次：回列表后领奖并计入完成数
            claim_rewards()
            rounds_done += 1
            logging.info("==== 已完成 %d 轮 ====", rounds_done)

            # 领完奖重新校验是否仍在列表，否则重导航（Bug#2：失败映射 nav_failed）
            items, _ = ocr_texts()
            if not at_task_list(items):
                logging.info("当前不在任务列表，重新导航")
                nav_r = goto_task_list()
                if nav_r == "user_pause":
                    continue   # H1/H2：导航被接管中断 -> 下一拍 pause 空转分支等待
                if nav_r != "confirmed":
                    if _USER_STOP:
                        stop_reason = "user_stop"   # 导航中收到 stop：退出码 0
                        logging.info("用户停止(接管指令)：主循环收尾退出")
                    else:
                        stop_reason = "nav_failed"
                        logging.warning("重新导航未达任务列表，结束主循环")
                    break

    # ---- H1：用户 stop 优先级最高——任何路径走出主循环后，只要收到过 stop
    #      指令，停止原因一律改判 user_stop(退出码 0 契约；含 taobao_stuck/
    #      nav_failed/global_timeout/rounds_limit 等路径中途收到 stop 的场景) ----
    if _USER_STOP and stop_reason != "user_stop":
        stop_reason = "user_stop"

    # ---- Bug4：终态校验决定剩余统计与退出码（防假成功，修 14:49:52 误报）----
    # 运行中途页面可能漂移（停在广告页/活动页），不能沿用初始 task_list_confirmed：
    # 剩余统计必须基于“当前真实在任务列表”，否则显示未知，禁止在广告页上误算为 0
    final_items, _ = ocr_texts()
    final_on_list = bool(final_items) and at_task_list(final_items)
    log_decision("FINAL", text_list(final_items),
                 "终态校验：在任务列表=%s 停止原因=%s" % (final_on_list, stop_reason), "ocr")

    # 观察项B：脚本结束前强制终态截图（区别于首帧 /tmp/mcp_img.png）
    save_final_screenshot()

    if final_on_list:
        rem_txt = _fmt_remaining(summarize(True))
    else:
        rem_txt = "未知(未在任务列表)"
    logging.info("=" * 60)
    logging.info("最终摘要：完成轮数=%d  超时未完成轮数=%d  停止原因=%s  剩余可做视频任务=%s",
                 rounds_done, timeout_rounds, stop_reason, rem_txt)
    if stop_reason == "screen_unreadable":
        logging.error("设备可能锁屏/熄屏或闲鱼未能启动，本次未执行任何任务；"
                      "请解锁设备并在设置中关闭自动锁定后重跑")
    elif stop_reason == "nav_failed":
        logging.error("导航未达任务列表，请手动打开闲鱼币任务页后重跑")
    if stop_reason == "user_stop":
        logging.info("本次由用户在桌面控制台接管后停止(退出码 0)")
    logging.info("=" * 60)
    print("\n==== 执行完毕：完成 %d 轮，超时未完成 %d 轮，停止原因=%s，剩余可做视频任务=%s ===="
          % (rounds_done, timeout_rounds, stop_reason, rem_txt))
    if stop_reason == "screen_unreadable":
        print("设备可能锁屏/熄屏或闲鱼未能启动，本次未执行任何任务；"
              "请解锁设备并在设置中关闭自动锁定后重跑")
    elif stop_reason == "nav_failed":
        print("导航未达任务列表，请手动打开闲鱼币任务页后重跑")
    # 退出码语义（Bug4 修复）：exit 0 仅当最终状态为任务列表已确认(或本轮确无
    # 任务且终态仍在列表)；stop_reason=nav_failed / screen_unreadable 一律 exit 2；
    # 终态不在任务列表也 exit 2，防假成功
    if stop_reason in ("nav_failed", "screen_unreadable"):
        exit_code = 2
    elif stop_reason == "user_stop":
        exit_code = 0   # 任务2：用户主动停止一律退出码 0(用户意志优先，非异常)
    else:
        exit_code = 0 if final_on_list else 2
    logging.info("退出码=%d（终态在任务列表=%s）", exit_code, final_on_list)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
