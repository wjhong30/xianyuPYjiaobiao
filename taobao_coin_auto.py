#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
taobao_coin_auto.py —— 淘宝「领淘金币」每日任务全自动脚本
====================================================================
通过 iOS MCP（越狱 iPhone 上的 HTTP JSON-RPC 服务）远程操控淘宝 App：
  启动淘宝 -> 首页点「领淘金币」-> 金币页签到（若未签到）-> 关弹窗
  -> 点「赚更多金币」开任务面板 -> 快速赚四连（到访/搜一搜/答题/蚂蚁庄园）
  -> 展开「更多金币等你赚」-> 逐条做浏览/到访/抽奖类任务 -> 汇总日志。

设计参考 xianyu_video_auto.py 的交互原语（MCP 客户端/OCR 定位/非杀恢复），
但为淘宝全新编写，状态机与页面判定完全独立。

实测沉淀（2026-11-16 @192.168.2.74 iPhone15Pro）：
  * 首页是原生页：tap_element(AX)「领淘金币」可靠。
  * 金币页/任务面板是 H5：AX 坐标与屏幕错位，点击一律用 OCR 运行时 tap 点
    （「赚更多金币」「展开」「+N」「去完成」）。AX 仅用于弹窗「关闭」。
  * 签到已完成时「今天」卡显示 ✓，面板入口即「赚更多金币」。
  * 快速赚做完显示「今日快速赚奖励已拿完」，额外 +60 自动到账。
  * 「更多金币等你赚」任务池循环刷新：做完一条补一条，故设 --max-tasks 上限。
  * 浏览类任务落地页右下控件变「任务已完成」/顶部悬浮条变「已得N」即完成；
    浏览期间必须滑动（仅干等不计时）。
  * 搜一搜落地是搜索中间页，需先点历史词/搜索发现词进结果页再计时。
  * 蚂蚁庄园/神奇海洋/芝麻信用/金豆夺宝/抽奖 会跳支付宝：等 8~10 秒让
    到访登记/自动领取，然后 kill 支付宝（外部 App 可杀）+ launch 淘宝切回。
    绝不 kill 淘宝进程。
  * 诱导控件一律不点：0.1元开通省钱卡、一键领取红包、提现、施肥、分享、连抽。
  * 风控滑块验证（亲，请拖动下方滑块）：按人类方式拖一次(200ms按住+1.2s拖动)；
    未通过则 CAPTCHA-MANUAL 整轮终止(exit 3)，滑块留在屏上交人工，不反复撞验证。
  * 图形关闭钮（弹窗底部圆 X / 模态右上 X）OCR 常漏：先 OCR 区域候选，
    再按页面上下文用受控比例探针（仅限关闭动作，与参考脚本同精神）。

点击坐标三来源（去坐标化）：
  (a) tap_element AX 文字匹配（仅原生首页/弹窗关闭）；
  (b) OCR 运行时 tap 点（H5 页面全部按钮）；
  (c) 手势按屏幕比例（swipe 非点击，允许比例）+ 受控关闭探针例外。

用法：
  python3 taobao_coin_auto.py [--host IP --port 8090] [--max-tasks 12] [--no-llm]
  桌面跑：默认 http://192.168.2.74:8090/mcp，可用环境变量 TB_MCP_URL 覆盖。
  手机跑（PY脚本助手/XianyuHUD）：把本文件放进 /var/mobile/xianyu/，App 自动列出，
  以 `python3 taobao_coin_auto.py --host 127.0.0.1 --port 8090` 启动（检测到
  /var/mobile/xianyu 存在时默认 host 即 127.0.0.1）；启停走系统信号
  SIGSTOP/SIGCONT/SIGKILL；日志覆盖式写 /var/mobile/xianyu/taobao_auto.log 并
  400KB 轮转（HUD 控制台 read_file 512KB 上限内实时可见）。
答题兜底：内置题库 -> 可选 LLM（脚本同目录 llm_config.json，OpenAI 兼容）-> 跳过。
日志：桌面 logs/taobao_coin_<时间戳>.log；手机 taobao_auto.log。
截图：日志同目录 taobao_auto(_shots)_<时间戳>/。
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

# ---------------- 配置 ----------------
PHONE_DIR = "/var/mobile/xianyu"   # PY脚本助手固定目录：存在即在手机上跑
PHONE_MODE = os.path.isdir(PHONE_DIR)
DEFAULT_HOST = "127.0.0.1" if PHONE_MODE else "192.168.2.74"
DEFAULT_URL = os.environ.get("TB_MCP_URL", "http://%s:8090/mcp" % DEFAULT_HOST)
TAOBAO = "com.taobao.taobao4iphone"
ALIPAY = "com.alipay.iphoneclient"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MCP_TIMEOUT = 60
OCR_TIMEOUT = 25
SLEEP_LAUNCH = 5
SLEEP_PAGE = 3
SLEEP_TAP = 1.5
EXTERNAL_WAIT = 9          # 跳支付宝后停留秒数（到访登记/6s自动领取）
MAX_TASKS_DEFAULT = 12     # 更多福利区任务上限（任务池循环刷新）
PER_TITLE_LIMIT = 3        # 同标题多轮任务(0/3)最多做几次
FOCUS = ""                 # --focus：本轮只做标题含该子串的任务（做满计数/避开热点用）
BROWSE_EXTRA = 3           # 浏览秒数余量
SWIPE_DURATION = 500       # swipe_screen duration 单位是毫秒；<10ms 会被 H5 当瞬移、不产生滚动

# 诱导/危险控件黑名单：任何情况下不点
BLACKLIST = ("开通", "支付", "提现", "一键领取", "立即领取", "领取并使用",
             "施肥", "兑换", "分享", "连抽", "去保护", "签到", "提醒我来领")
# 注：「签到」在金币页签到分支单独放行（见 try_sign_in），其余场景一律不点。

QUIZ_BANK = {
    "以下哪个成语典故和音乐有关": "高山流水",
}

LOG = logging.getLogger("tbcoin")


# ---------------- MCP 客户端 ----------------
_RPC_ID = [0]
_URL = DEFAULT_URL


def mcp_call(name, args=None, timeout=None):
    _RPC_ID[0] += 1
    payload = {"jsonrpc": "2.0", "id": _RPC_ID[0], "method": "tools/call",
               "params": {"name": name, "arguments": args or {}}}
    req = urllib.request.Request(
        _URL, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout or MCP_TIMEOUT) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return {"__error__": "request_failed: %s" % e}
    if "error" in d:
        return {"__error__": d["error"]}
    out = {"texts": [], "images": []}
    for item in d.get("result", {}).get("content", []):
        if item.get("type") == "text":
            try:
                out["texts"].append(json.loads(item["text"]))
            except Exception:
                out["texts"].append(item.get("text", ""))
        elif item.get("type") == "image":
            out["images"].append(item.get("data", ""))
    return out


def _first_obj(res):
    obj = res["texts"][0] if res.get("texts") else None
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except Exception:
            obj = None
    return obj if isinstance(obj, dict) else None


# ---------------- 屏幕 / OCR ----------------
_WH = [0, 0]
_SHOT_DIR = None
_OCR_PLAIN = [False]


def screen_wh():
    if not _WH[0]:
        obj = _first_obj(mcp_call("get_screen_info"))
        if obj and obj.get("width"):
            _WH[0], _WH[1] = int(obj["width"]), int(obj["height"])
        else:
            _WH[0], _WH[1] = 393, 852
    return _WH[0], _WH[1]


def shot(tag):
    if not _SHOT_DIR:
        return None
    res = mcp_call("screenshot")
    if res.get("images"):
        fn = os.path.join(_SHOT_DIR, "%s_%s.png" % (tag, time.strftime("%H%M%S")))
        try:
            with open(fn, "wb") as f:
                f.write(base64.b64decode(res["images"][0]))
            return fn
        except Exception:
            return None
    return None


def ocr():
    if _OCR_PLAIN[0]:
        res = mcp_call("ocr_screen", timeout=OCR_TIMEOUT + 10)
    else:
        res = mcp_call("ocr_screen", {"engine": "vision", "languages": ["zh", "en"]},
                       timeout=OCR_TIMEOUT)
        if "__error__" in res or _first_obj(res) is None:
            _OCR_PLAIN[0] = True
            res = mcp_call("ocr_screen", timeout=OCR_TIMEOUT + 10)
    payload = _first_obj(res)
    if not payload:
        return []
    items = []
    for t in payload.get("texts", []):
        tap = t.get("tap", {}) or {}
        items.append({"text": (t.get("text") or "").replace("\n", " ").strip(),
                      "x": tap.get("x"), "y": tap.get("y"),
                      "conf": t.get("confidence"), "rect": t.get("rect") or {}})
    return items


def find(items, *kws, exact=False):
    """精确匹配优先于子串（防横幅误点，参考脚本教训）。"""
    norm = lambda s: s.replace(" ", "")
    hits, exact_hits = [], []
    for it in items:
        t = norm(it["text"])
        for kw in kws:
            k = norm(kw)
            if t == k:
                exact_hits.append(it)
                hits.append(it)
                break
            if not exact and k in t:
                hits.append(it)
                break
    return exact_hits or hits


def has(items, *kws):
    return bool(find(items, *kws))


def tap_it(it):
    if it.get("synthetic"):
        return tap_xy(it["x"], it["y"], "已知任务行右列按钮兜底")
    LOG.info("TAP-OCR %r @(%s,%s)", it["text"], it["x"], it["y"])
    return mcp_call("tap_screen", {"x": it["x"], "y": it["y"]})


def tap_xy(x, y, why):
    LOG.info("TAP-PROBE (%s,%s) %s", x, y, why)
    return mcp_call("tap_screen", {"x": x, "y": y})


def ax_tap(text, exact=False):
    args = {"text": text}
    if exact:
        args["match"] = "exact"
    obj = _first_obj(mcp_call("tap_element", args))
    ok = bool(obj.get("tapped")) if obj else False
    LOG.info("TAP-AX %r exact=%s -> %s", text, exact, ok)
    return ok


def safe_tap(items, kw, exact=False):
    """黑名单过滤后的 OCR 文字点击。"""
    for it in find(items, kw, exact=exact):
        if any(b in it["text"] for b in BLACKLIST):
            LOG.info("SKIP-BLACKLIST %r", it["text"])
            continue
        tap_it(it)
        return True
    return False


# ---------------- 手势（比例，非点击） ----------------
def swipe(fx, fy, tx, ty):
    w, h = screen_wh()
    return mcp_call("swipe_screen", {"fromX": int(fx * w), "fromY": int(fy * h),
                                     "toX": int(tx * w), "toY": int(ty * h),
                                     "duration": SWIPE_DURATION})


def swipe_up(frac=0.45):
    return swipe(0.5, 0.75, 0.5, 0.75 - frac)


def swipe_down(frac=0.45):
    return swipe(0.5, 0.3, 0.5, 0.3 + frac)


def ios_back():
    return swipe(0.01, 0.5, 0.5, 0.5)


# ---------------- 前台 / 恢复 ----------------
def front():
    obj = _first_obj(mcp_call("get_frontmost_app"))
    return obj.get("bundleId", "?") if obj else "?"


def launch_taobao():
    for i in range(3):
        mcp_call("launch_app", {"bundle_id": TAOBAO})
        time.sleep(SLEEP_LAUNCH)
        f = front()
        if f == TAOBAO:
            return True
        LOG.warning("LAUNCH-RETRY %d 前台=%s", i + 1, f)
        if f == "com.apple.springboard":
            mcp_call("wake_and_home", {})
            time.sleep(2)
    return False


def leave_external():
    """前台是支付宝等外部 App：等待后杀外部进程，launch 淘宝切回（不杀淘宝）。"""
    f = front()
    if f not in (TAOBAO, "com.apple.springboard", "?"):
        LOG.info("EXTERNAL-LEAVE 前台=%s 等%ds后kill", f, EXTERNAL_WAIT)
        time.sleep(EXTERNAL_WAIT)
        mcp_call("kill_app", {"bundle_id": f})
        time.sleep(2)
    return launch_taobao()


class CaptchaManual(Exception):
    """滑块一次未过：整轮终止交人工（exit 3），不关弹窗、不撞下一条任务。"""


def handle_captcha(items):
    """风控滑块验证：本人设备/账号，按人类方式拖一次；不过则抛 CaptchaManual。"""
    tr = find(items, "向右滑动验证", "拖动下方滑块")
    if not tr:
        return True
    LOG.warning("CAPTCHA 触发滑块验证")
    shot("captcha_before")
    track = next((it for it in items
                  if "向右滑动验证" in it["text"] or "拖动下方滑块" in it["text"]), None)
    w, _ = screen_wh()
    y = int(track["y"]) if track else int(0.58 * screen_wh()[1])
    mcp_call("drag_and_drop", {"fromX": int(0.16 * w), "fromY": y,
                               "toX": int(0.90 * w), "toY": y,
                               "hold_duration": 200, "move_duration": 1200})
    time.sleep(5)
    # 成功动画/落地跳转可能慢于5s：复查仍在则再等一轮，仍一次只拖一遍
    for _ in range(2):
        items = ocr()
        if not find(items, "向右滑动验证", "拖动下方滑块"):
            LOG.info("CAPTCHA 验证通过")
            shot("captcha_after")
            return True
        time.sleep(4)
    shot("captcha_after")
    LOG.error("CAPTCHA-MANUAL 滑块验证未通过，整轮终止；请人工在设备上完成滑块后重跑")
    raise CaptchaManual()


def is_game_page(items):
    return (has(items, "再玩", "点击交换盒子", "斗地主")
            or any(re.search(r"第\d+关", it["text"]) for it in items))


def is_miniprogram(items):
    """小程序容器右上胶囊「•••⊙」连体：••• 在 ⊙ 左侧(x<0.90W)。
    商品详情/沉浸看落地页右上菜单也是单独「•••」但贴右缘(x≈0.94W)，曾误判致误_skip/误点菜单。"""
    w, _ = screen_wh()
    for it in items:
        if it["text"] != "•••" or it["y"] >= 100:
            continue
        if has(items, "加入购物车", "立即购买", "已得", "继续逛逛"):
            return False   # 详情/沉浸看落地页的菜单钮，不是胶囊
        if it["x"] < 0.90 * w:
            return True
        if any(o["text"] in ("⊙", "◎", "○", "◉") and abs(o["y"] - it["y"]) < 15
               and 0 < o["x"] - it["x"] < 50 for o in items):
            return True
    return False


def back_to_panel(max_tries=4):
    """回到金币页任务面板：OCR 箭头 -> 合并token左缘 -> iOS 左滑 -> AX -> 受控探针。
    H5 页 AX「返回」常假成功，故手势优先于 AX。"""
    for i in range(max_tries):
        if front() != TAOBAO:
            leave_external()
        items = ocr()
        handle_captcha(items)
        if handle_interrupt(items):
            continue   # 模态遮罩会吸收返回箭头/探针点击，先关模态再导航
        if is_panel(items) or is_coin_page(items):
            return items
        w, h = screen_wh()
        if is_game_page(items) or is_miniprogram(items):
            # 小程序容器（游戏等）吞掉左滑/左箭头，只有右上胶囊⊙能退
            tap_xy(int(0.94 * w), int(0.096 * h), "小程序胶囊关闭")
            time.sleep(SLEEP_PAGE)
            items = ocr()
            if is_panel(items) or is_coin_page(items):
                return items
            continue
        arrows = [it for it in items
                  if it["text"] in ("＜", "<", "←", "‹") and it["x"] < 60 and it["y"] < 130]
        merged = [it for it in items
                  if it["text"].startswith(("＜", "<", "←", "‹"))
                  and (it["rect"].get("x", 999) < 60) and it["y"] < 130]
        if arrows:
            tap_it(arrows[0])
        elif merged:
            r = merged[0]["rect"]
            tap_xy(int(r["x"] + 12), int(r["y"] + r.get("height", 20) / 2), "合并token左缘箭头")
        else:
            ios_back()
        time.sleep(SLEEP_PAGE)
        items = ocr()
        if is_panel(items) or is_coin_page(items):
            return items
        #  feed/店铺/游戏页动态文案会干扰相似度，探针扫掠全档不打断
        if i >= 1 and not arrows and not merged:
            heights = (0.115,) if has(items, "好友林", "立即施肥", "再升") \
                else (0.078, 0.10, 0.115)  # 店铺/标题/农场三种导航栏高度
            for hy in heights:
                tap_xy(int(0.06 * w), int(hy * h), "左上返回受控探针")
                time.sleep(SLEEP_PAGE)
                items = ocr()
                if is_panel(items) or is_coin_page(items):
                    return items
    return ocr()


# ---------------- 页面判定 ----------------
def is_home(items):
    return has(items, "我的淘宝") and has(items, "购物车")


def is_coin_page(items):
    # 精确匹配标题「淘金币」，防「领淘金币」图标/「今天发布」等子串误判
    return (any(it["text"] == "淘金币" for it in items)
            or has(items, "提醒我来领淘金币", "赚更多金币"))


def is_panel(items):
    return has(items, "今日速赚", "完成下方任务得额外金币", "更多金币等你赚",
               "更多专享福利", "收起更多任务")


def balance(items):
    for it in items:
        m = re.search(r"(\d{3,6})\s*抵", it["text"])
        if m:
            return int(m.group(1))
    # 面板头部余额为纯数字（无「抵」后缀），限定头部区域防误读电量等
    for it in items:
        if re.fullmatch(r"\d{3,6}", it["text"].strip()) \
                and 60 < it["y"] < 100 and it["x"] < 250:
            return int(it["text"])
    return None


# ---------------- 弹窗 / 诱导处理 ----------------
def close_popup(items=None):
    """金币页奖励弹窗等：AX 关闭优先；OCR X 区域候选；受控探针兜底。
    绝不点面板右上 X(≈0.93W,0.155H)——那会关掉任务面板。"""
    if ax_tap("关闭"):
        time.sleep(SLEEP_TAP)
        return True
    items = items or ocr()
    w, h = screen_wh()
    xs = [it for it in items if it["text"].strip().lower() in ("x", "×", "✕")]
    bottom = [it for it in xs if it["y"] > 0.6 * h and 0.3 * w < it["x"] < 0.7 * w]
    if bottom:
        tap_it(bottom[0])
        time.sleep(SLEEP_TAP)
        return True
    # 模态右上 X：仅在确认为推销/分享模态时（避开面板 X）
    modal_ctx = has(items, "开通淘宝省钱卡", "分享给好友", "恭喜抽中", "恭喜获得奖励")
    topright = [it for it in xs if it["x"] > 0.8 * w and 0.15 * h < it["y"] < 0.3 * h]
    if modal_ctx and topright:
        tap_it(topright[0])
        time.sleep(SLEEP_TAP)
        return True
    # 受控探针：农场全屏遮罩 / 抽奖结果 / 红包模态（图形 X，OCR 常漏）
    if has(items, "你的购物红包", "你有红包未使用"):
        tap_xy(int(0.5 * w), int(0.742 * h), "红包模态X探针")
        time.sleep(SLEEP_TAP)
        return True
    if has(items, "再升", "立即施肥"):
        tap_xy(int(0.5 * w), int(0.84 * h), "农场遮罩X探针")
        time.sleep(SLEEP_TAP)
        return True
    if has(items, "恭喜抽中"):
        tap_xy(int(0.5 * w), int(0.93 * h), "抽奖结果X探针")
        time.sleep(SLEEP_TAP)
        return True
    return False


def handle_interrupt(items):
    """浏览落地页上的分享面板/开卡模态/农场遮罩，返回是否处理过。"""
    if has(items, "分享给好友") or has(items, "0.1元开通", "开通淘宝省钱卡") \
            or has(items, "再升", "立即施肥") or has(items, "恭喜抽中") \
            or has(items, "你的购物红包", "你有红包未使用"):
        LOG.info("INTERRUPT 处理诱导/遮罩弹窗")
        # 省钱卡等整页落地页正文也含「0.1元开通」：真关得掉才算处理，
        # 否则返回 False 让浏览完成标记/返回导航继续，防整页误判死循环
        return close_popup(items)
    return False


# ---------------- 导航 ----------------
def ensure_coin_page():
    if not launch_taobao():
        LOG.error("NAV 淘宝无法切前台")
        return False
    items = ocr()
    if is_home(items):
        xs = [it for it in items if it["text"].strip().lower() in ("x", "×") and it["y"] > 0.8 * screen_wh()[1]]
        if xs:
            tap_it(xs[0])
            time.sleep(SLEEP_TAP)
            items = ocr()
        if not ax_tap("领淘金币"):
            if not safe_tap(items, "领淘金币"):
                LOG.error("NAV 首页找不到领淘金币入口")
                return False
        time.sleep(SLEEP_PAGE + 1)
        items = ocr()
    if is_panel(items):
        LOG.info("NAV 启动即恢复在任务面板")
        shot("coin_page")
        return True
    if not is_coin_page(items):
        items = back_to_panel(4)
    if not (is_coin_page(items) or is_panel(items)):
        LOG.error("NAV 无法到达金币页")
        return False
    close_popup(items)
    try_sign_in()
    shot("coin_page")
    return True


def try_sign_in():
    """未签到时「今天」卡为签到按钮；已签到显示 ✓ 则跳过。"""
    items = ocr()
    btn = [it for it in items if it["text"].replace(" ", "") in ("签到", "签到领金币")]
    if btn:
        LOG.info("SIGN-IN 点击签到 @(%s,%s)", btn[0]["x"], btn[0]["y"])
        tap_it(btn[0])
        time.sleep(SLEEP_PAGE)
        close_popup()
    else:
        LOG.info("SIGN-IN 今日已签到（今天卡✓），走赚更多金币")


def open_panel():
    for attempt in range(2):
        items = ocr()
        if is_panel(items):
            return items
        hit = find(items, "赚更多金币", exact=True)
        if not hit:
            LOG.warning("PANEL 无赚更多金币入口 attempt=%d", attempt)
            return None
        tap_it(hit[0])
        time.sleep(SLEEP_PAGE + 1)
        items = ocr()
        if is_panel(items):
            shot("panel")
            return items
        LOG.warning("PANEL 误落地页（H5 AX错位防护）回退重试")
        back_to_panel(2)
    return None


# ---------------- 任务行解析 ----------------
BTN_WORDS = ("去完成", "去逛逛", "去开启")

# 已知任务标题表（用户确认可做）：优先于通用关键词分类，防刷新变体漏判
KNOWN_TASKS = (
    ("看视频逛心仪好物", "browse"),
    ("好物沉浸看", "browse"),
    ("搜一搜你心仪的宝贝", "search"),
    ("逛好店", "browse"),
    ("蚂蚁森林", "external"),
    ("支付宝农场", "browse"),
    ("芭芭农场", "browse"),
    ("发现精选好物", "browse"),
    ("点击商品领优惠红包", "clicks"),
    ("天天签到免费拿IP周边", "browse"),
    ("逛逛金币加抵好货", "browse"),
    ("淘金币趣味课堂", "quiz"),
    ("看看你关注的新品动态", "browse"),
    ("任务到访得金币", "claim"),
    ("蚂蚁庄园", "external"),
    ("神奇海洋", "external"),
    ("芝麻信用", "external"),
    ("金豆夺宝", "external"),
    ("省钱卡", "browse"),
    ("淘宝闪购", "browse"),
    ("充话费", "browse"),
    ("订阅签到", "subscribe"),
    ("抽最高8888", "lottery"),
    ("发评价", "manual"),
    ("修仙小游戏", "game"),
    ("玩趣味游戏", "game"),
    ("斗地主", "game"),
)


def collect_rows(items):
    rows = []
    btns = [it for it in items if re.fullmatch(r"\+\d+", it["text"].strip())
            and it["x"] > 300]   # 快速赚黄钮右对齐；专享福利的 +N 是行内徽标(x<300)不作按钮
    btns += [it for it in items if it["text"] in BTN_WORDS]
    for b in sorted(btns, key=lambda it: it["y"]):
        if b["y"] < 240:      # 面板头部 +60 额外得徽标，不是任务按钮
            continue
        titles = [it for it in items
                  if it["x"] < 300 and b["y"] - 45 <= it["y"] <= b["y"] + 25
                  and it["text"] not in BTN_WORDS
                  and not re.fullmatch(r"\+\d+", it["text"].strip())]
        title = norm_title(max(titles, key=lambda it: len(it["text"]))["text"]) if titles else "?"
        sub = " ".join(t["text"] for t in titles)
        done_near = [it for it in items if it["text"] == "已完成"
                     and it["x"] > 300 and abs(it["y"] - b["y"]) < 25]
        if done_near:
            continue
        rows.append({"btn": b, "title": title, "sub": sub})
    # 已知任务行 OCR 漏读右列按钮时兜底：按钮恒在右列 x≈342、标题 y+11（8行实测）
    have = [r["btn"]["y"] for r in rows]
    for it in items:
        t = it["text"]
        if it["x"] < 300 and it["y"] >= 240 and re.search(r"（\d+/\d+）", t) \
                and any(kw in norm_title(t) for kw, _ in KNOWN_TASKS) \
                and not any(abs(it["y"] + 11 - y) < 25 for y in have) \
                and not any(d["text"] == "已完成" and d["x"] > 300
                            and abs(d["y"] - it["y"]) < 25 for d in items):
            rows.append({"btn": {"text": "去完成", "x": 342, "y": it["y"] + 11,
                                 "synthetic": True},
                         "title": norm_title(t), "sub": norm_title(t)})
    for r in rows:
        r["kind"] = classify(r["title"] + " " + r["sub"])
        m = re.search(r"浏览(\d+)秒", r["sub"]) or re.search(r"玩(\d+)秒", r["sub"])
        r["seconds"] = int(m.group(1)) if m else 15
    return rows


def norm_title(t):
    """搜一搜轮换展示标题「看看＃关键词（N/M）」：归一后分类/限流键/--focus 才能稳定命中。"""
    return re.sub(r"^看看[#＃][^（]*", "搜一搜你心仪的宝贝", t)


def base_title(t):
    """限流/去重键：去掉（N/M）计数；计数推进或池重置都会换文案，带计数会使上限失效。"""
    return re.sub(r"（\d+/\d+）", "", norm_title(t)).strip()


def classify(text):
    for kw, kind in KNOWN_TASKS:
        if kw in text:
            return kind
    if "答题" in text or "趣味课堂" in text:
        return "quiz"
    if "抽" in text and "8888" in text:
        return "lottery"
    if any(k in text for k in ("庄园", "海洋", "芝麻", "金豆", "森林", "支付宝")):
        return "external"
    if "评价" in text:
        return "manual"      # 带图评价需本人发布，不代写
    if ("买" in text or "下单" in text) and ("得奖励" in text or "得金币" in text):
        return "manual"      # 下单门槛任务（落地横幅「当前页下单得+N」），花钱决策交本人
    if "订阅" in text:
        return "subscribe"
    if "点击" in text and "商品" in text:
        return "clicks"
    if "搜一搜" in text:
        return "search"
    if "到访" in text:
        return "claim"
    if any(k in text for k in ("游戏", "玩一玩", "玩趣味", "斗地主", "闯关", "消消")):
        return "game"
    if any(k in text for k in ("浏览", "逛一逛", "看看", "足迹", "农场", "省钱卡",
                               "视频", "沉浸", "关注", "新品", "好物",
                               "补贴", "闪购", "话费")):
        return "browse"
    return "unknown"


# ---------------- 各类任务执行 ----------------
def tap_row_btn(row):
    """点任务行按钮；面板异步平移会点偏：落地仍在面板则按标题重取坐标补点一次。"""
    tap_it(row["btn"])
    time.sleep(SLEEP_PAGE + 1)
    if front() != TAOBAO:
        return
    items = ocr()
    if not is_panel(items):
        return
    r2 = next((r for r in collect_rows(items)
               if base_title(r["title"]) == base_title(row["title"])), None)
    if r2:
        LOG.info("TAP 补点（面板平移点偏）%r", base_title(row["title"]))
        tap_it(r2["btn"])
        time.sleep(SLEEP_PAGE + 1)


def do_claim(row):
    tap_it(row["btn"])
    time.sleep(SLEEP_PAGE)
    return True


def browse_loop(seconds):
    """滑动浏览 seconds+BROWSE_EXTRA 秒，期间处理诱导弹窗，见完成标记提前结束。"""
    t0 = time.time()
    total = seconds + BROWSE_EXTRA
    up = True
    while time.time() - t0 < total:
        items = ocr()
        handle_captcha(items)
        if is_game_page(items) or is_miniprogram(items):
            LOG.info("SKIP 浏览落地为游戏/小程序页，退出（不做游戏类）")
            return False
        if has(items, "任务已完成") or find(items, "已得"):
            LOG.info("BROWSE 完成标记出现，提前结束")
            return True
        if handle_interrupt(items):
            t0 += 3  # 弹窗占用时间不计入浏览
            continue
        (swipe_up if up else swipe_down)(0.4)
        up = not up
        time.sleep(3)
    return True


def enter_search_results(items):
    """搜索中间页 -> 结果页：历史词优先，其次搜索发现，兜底输入。"""
    hist = find(items, "历史搜索")
    if hist:
        hy = hist[0]["y"]
        kws = [it for it in items if hy + 10 < it["y"] < hy + 70 and it["x"] < 200
               and it["text"] not in ("搜索", "历史搜索")]
        if kws:
            tap_it(kws[0])
            time.sleep(SLEEP_PAGE)
            return True
    disc = find(items, "搜索发现")
    if disc:
        dy = disc[0]["y"]
        kws = [it for it in items if it["y"] > dy + 10 and it["x"] < 200]
        if kws:
            tap_it(kws[0])
            time.sleep(SLEEP_PAGE)
            return True
    box = find(items, "搜索宝贝")
    if box:
        tap_it(box[0])
        time.sleep(1)
        mcp_call("input_text", {"text": "纸巾"})
        time.sleep(1)
        if safe_tap(ocr(), "搜索", exact=True):
            time.sleep(SLEEP_PAGE)
            return True
    return False


def do_browse(row):
    tap_row_btn(row)
    if front() != TAOBAO:
        return wait_return_external()
    items = ocr()
    if is_panel(items):
        LOG.warning("BROWSE 补点后仍在面板（点偏），记失败")
        return False
    if is_game_page(items) or is_miniprogram(items):
        LOG.info("SKIP 落地为游戏/小程序页，立即退出（不做游戏类）")
        back_to_panel()
        return False
    if has(items, "历史搜索", "搜索有福利"):
        enter_search_results(items)
        items = ocr()
    browse_loop(row["seconds"])
    shot("browse_done")
    items = back_to_panel()
    return is_panel(items) or is_coin_page(items)


def wait_return_external():
    """已在外部 App：等到访登记/自动领取后杀外部进程，launch 淘宝切回。"""
    t0 = time.time()
    while time.time() - t0 < 10 and front() == TAOBAO:
        time.sleep(1)
    f = front()
    LOG.info("EXTERNAL 落地前台=%s", f)
    if f != TAOBAO:
        time.sleep(EXTERNAL_WAIT)
        mcp_call("kill_app", {"bundle_id": f})
        time.sleep(2)
    launch_taobao()
    time.sleep(SLEEP_PAGE)
    items = ocr()
    return is_panel(items) or is_coin_page(items)


def do_external(row):
    tap_row_btn(row)
    if front() == TAOBAO and is_panel(ocr()):
        LOG.warning("EXTERNAL 补点后仍在面板（点偏），记失败")
        return False
    return wait_return_external()


def do_subscribe(row):
    tap_row_btn(row)
    items = ocr()
    if is_panel(items):
        LOG.warning("SUBSCRIBE 补点后仍在面板（点偏），记失败")
        return False
    for kw in ("确认订阅", "立即订阅", "确认开启", "允许"):
        if safe_tap(items, kw, exact=True):
            LOG.info("SUBSCRIBE 确认 %r", kw)
            break
    time.sleep(2)
    shot("subscribe")
    items = back_to_panel()
    return is_panel(items) or is_coin_page(items)


def do_clicks(row):
    """点击3个商品类任务：领补贴页每行红钮「点我得淘金币」，逐行点3次。"""
    tap_row_btn(row)
    if front() != TAOBAO:
        return wait_return_external()
    items = ocr()
    if is_panel(items):
        LOG.warning("CLICKS 补点后仍在面板（点偏），记失败")
        return False
    if is_game_page(items) or is_miniprogram(items):
        LOG.info("SKIP 落地为游戏/小程序页，立即退出（不做游戏类）")
        back_to_panel()
        return False
    tapped = 0
    completed = False
    for _ in range(6):
        items = ocr()
        handle_captcha(items)
        if has(items, "任务已完成") or has(items, "3/3"):
            LOG.info("CLICKS 完成标记出现")
            completed = True
            break
        bs = find(items, "点我得淘金币")
        if not bs:
            if is_panel(items):
                break
            time.sleep(2)  # 领补贴页加载 patience
            continue
        tap_it(bs[tapped] if tapped < len(bs) else bs[0])
        tapped += 1
        time.sleep(SLEEP_PAGE)
        if front() != TAOBAO:
            return wait_return_external()
        if not has(ocr(), "领补贴", "点我得淘金币"):
            ios_back()
            time.sleep(2)
    shot("clicks_done")
    items = back_to_panel()
    return (is_panel(items) or is_coin_page(items)) and (completed or tapped >= 3)


def llm_answer(question, options):
    cfg_path = os.path.join(BASE_DIR, "llm_config.json")
    try:
        with open(cfg_path) as f:
            cfg = json.load(f)
        body = {"model": cfg["model"], "temperature": 0, "max_tokens": 300,
                "messages": [
                    {"role": "system", "content": "你是答题助手，只输出正确选项的字母。"},
                    {"role": "user", "content": question + "\n选项：\n" + "\n".join(options)}]}
        req = urllib.request.Request(
            cfg["api_base"].rstrip("/") + "/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + cfg["api_key"]})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read().decode())
        msg = d["choices"][0]["message"]
        raw = (msg.get("content") or "").strip()
        if raw:
            m = re.search(r"[A-D]", raw)
            return m.group(0) if m else None
        # 推理模型思考占满预算时答案在 reasoning 里：取结论句式或末位字母
        think = msg.get("reasoning_content") or ""
        m = re.search(r"(?:答案|正确选项|故选|选)\s*[是为]?\s*([A-D])", think)
        if not m:
            ms = list(re.finditer(r"[A-D]", think))
            m = ms[-1] if ms else None
        return m.group(1) if m and m.lastindex else (m.group(0) if m else None)
    except Exception as e:
        LOG.warning("LLM 答题失败降级: %s", e)
        return None


def do_quiz(row, use_llm):
    tap_row_btn(row)
    items = ocr()
    if is_panel(items):
        LOG.warning("QUIZ 补点后仍在面板（点偏），记失败")
        return False
    shot("quiz_page")
    q = [it for it in items if it["y"] > 150
         and ("单选题" in it["text"] or re.match(r"^\d+[\.、]", it["text"]))]
    # 选项形如「A箸」(无分隔)或字母与文字被 OCR 拆成两个 token；二/四选项均支持
    opts = []
    for it in items:
        t = it["text"].strip()
        m = re.match(r"^([A-D])(?![A-Za-z0-9])", t)
        if not m or it["y"] < 200 or it["x"] > 100:
            continue
        rest, target = t[1:].strip(), it
        if not rest:
            comp = next((o for o in items if o is not it
                         and abs(o["y"] - it["y"]) < 12
                         and it["x"] < o["x"] < it["x"] + 160
                         and not re.match(r"^[A-D](?![A-Za-z0-9])", o["text"].strip())), None)
            if comp:
                rest, target = comp["text"].strip(), comp
        opts.append({"letter": m.group(1), "text": m.group(1) + " " + rest, "tap": target})
    if not q or not opts:
        LOG.warning("QUIZ 题目/选项识别失败，跳过")
        back_to_panel()
        return False
    question = q[0]["text"]
    answer_text = None
    for key, val in QUIZ_BANK.items():
        if key in question:
            answer_text = val
    letter = None
    if not answer_text and use_llm:
        letter = llm_answer(question, [o["text"] for o in opts])
    target = None
    if answer_text:
        target = next((o for o in opts if answer_text in o["text"]), None)
    elif letter:
        target = next((o for o in opts if o["letter"] == letter), None)
    if not target:
        LOG.warning("QUIZ 无可用答案，跳过")
        back_to_panel()
        return False
    LOG.info("QUIZ 答 %r", target["text"])
    tap_it(target["tap"])
    time.sleep(1)
    safe_tap(ocr(), "我选好了", exact=True)
    time.sleep(SLEEP_PAGE)
    items = ocr()
    shot("quiz_result")
    back = find(items, "回到主页")
    if back:
        tap_it(back[0])
        time.sleep(SLEEP_PAGE)
    items = back_to_panel()
    return is_panel(items) or is_coin_page(items)


def do_lottery(row):
    tap_row_btn(row)
    items = ocr()
    if is_panel(items):
        LOG.warning("LOTTERY 补点后仍在面板（点偏），记失败")
        return False
    go = find(items, "去抽奖", exact=True)
    if go:
        tap_it(go[0])
        time.sleep(SLEEP_PAGE)
        close_popup()
    items = back_to_panel()
    if front() != TAOBAO:
        leave_external()
        items = ocr()
    return is_panel(items) or is_coin_page(items)


# ---------------- 主流程 ----------------
def run(max_tasks, use_llm):
    b0 = None
    if not ensure_coin_page():
        return 2
    items = ocr()
    b0 = balance(items)
    LOG.info("START 余额=%s", b0)
    items = open_panel()
    if items is None:
        LOG.error("PANEL 打开失败")
        return 2
    done, failed = {}, set()
    completed = 0
    spins = 0

    def pick(rows, fresh_only=True):
        for r in rows:
            key = base_title(r["title"])
            if FOCUS and FOCUS not in key:
                continue
            if key in failed or r["kind"] == "unknown":
                continue
            if r["kind"] == "manual":
                LOG.info("SKIP 人工任务 %r（需本人操作）", key)
                failed.add(key)
                continue
            if r["kind"] == "game":
                LOG.info("SKIP 游戏任务 %r（不做游戏类）", key)
                failed.add(key)
                continue
            if done.get(key, 0) >= PER_TITLE_LIMIT:
                continue
            if fresh_only and done.get(key, 0) > 0:
                continue
            return r
        return None

    # 快速赚区（+N 黄钮）优先；每做完一条重新 OCR 取行（行会平移/刷新）
    while completed < max_tasks:
        items = ocr()
        quick = [r for r in collect_rows(items)
                 if re.fullmatch(r"\+\d+", r["btn"]["text"].strip())
                 and r["kind"] not in ("unknown", "game", "manual")
                 and (not FOCUS or FOCUS in base_title(r["title"]))
                 and base_title(r["title"]) not in failed
                 and done.get(base_title(r["title"]), 0) < PER_TITLE_LIMIT]
        if not quick:
            break
        r = quick[0]
        # 任务池异步刷新会平移行：点前按标题重取坐标，取不到就下轮再收
        fresh = next((x for x in collect_rows(ocr()) if x["title"] == r["title"]), None)
        if not fresh:
            spins += 1
            if spins > 4:
                break
            continue
        spins = 0
        r = fresh
        LOG.info("TASK[%d] 快速赚 %r kind=%s", completed + 1, r["title"], r["kind"])
        ok = dispatch(r, use_llm)
        key = base_title(r["title"])
        done[key] = done.get(key, 0) + 1
        if not ok:
            failed.add(key)
        completed += 1
    # 更多福利区（含面板下滚后的「更多专享福利」列表）
    items = ocr()
    exp = find(items, "展开")   # OCR 变体「展开～」：子串匹配，exact 会漏
    if exp:
        tap_it(exp[0])
        time.sleep(SLEEP_PAGE)
        items = ocr()
    scrolled = False
    while completed < max_tasks:
        if scrolled:   # 回到列表顶，避免漏掉上方的行
            for _ in range(4):
                swipe_down(0.5)
                time.sleep(0.8)
            scrolled = False
        items = ocr()   # 每轮重取：回面板后列表可能重置为折叠，旧 items 会掩盖
        rows = collect_rows(items)
        if not rows:   # 列表可能被折叠（快速赚空态后重开面板默认收起）：展开再收
            exp = find(items, "展开")
            if exp:
                tap_it(exp[0])
                time.sleep(SLEEP_PAGE)
                items = ocr()
            rows = collect_rows(items)
        r = pick(rows)   # 首遍优先没做过的标题，顶部做完自然扫到折叠区
        if not r:      # 当前屏无新标题：下滚扫掠折叠区
            for _ in range(4):
                if has(items, "收起更多任务"):
                    break   # 列表尾已在屏内，不过滚
                swipe(0.5, 0.88, 0.5, 0.45)
                time.sleep(1.2)
                items = ocr()
                scrolled = True
                r = pick(collect_rows(items))
                if r:
                    break
        if not r:      # 全列表做过一遍：回顶+扫掠允许重复（多轮任务第二轮）
            for _ in range(4):
                swipe_down(0.5)
                time.sleep(0.8)
            items = ocr()
            if has(items, "收起更多任务"):   # 回顶手势被 sheet 吸收：收起→展开强制回顶
                tap_it(find(items, "收起更多任务")[0])
                time.sleep(SLEEP_PAGE)
                exp = find(ocr(), "展开")
                if exp:
                    tap_it(exp[0])
                    time.sleep(SLEEP_PAGE)
                items = ocr()
            scrolled = False
            r = pick(collect_rows(items), fresh_only=False)
            if not r:   # 快速赚拿完后空态占屏、顶屏仅剩已完成/未知行：重复遍也要扫掠
                for _ in range(4):
                    if has(items, "收起更多任务"):
                        break
                    swipe(0.5, 0.88, 0.5, 0.45)
                    time.sleep(1.2)
                    items = ocr()
                    scrolled = True
                    r = pick(collect_rows(items), fresh_only=False)
                    if r:
                        break
        if not r:
            LOG.info("LOOP 无可做任务，结束")
            break
        fresh = next((x for x in collect_rows(ocr()) if x["title"] == r["title"]), None)
        if not fresh:
            spins += 1
            if spins > 4:
                break
            continue
        spins = 0
        r = fresh
        LOG.info("TASK[%d] %r kind=%s btn=%s", completed + 1, r["title"], r["kind"], r["btn"]["text"])
        ok = dispatch(r, use_llm)
        key = base_title(r["title"])
        done[key] = done.get(key, 0) + 1
        if not ok:
            failed.add(key)
        completed += 1
        shot("task_%02d" % completed)
        items = back_to_panel()
        if is_coin_page(items) and not is_panel(items):
            items = open_panel() or items
        if not (is_panel(items) or is_coin_page(items)):
            LOG.warning("LOOP 任务后不在面板，尝试恢复")
            if not ensure_coin_page():
                break
            items = open_panel() or ocr()
    b1 = balance(ocr())
    if b1 is None:   # 面板下滚后头部余额不在屏内，回顶再读
        for _ in range(4):
            swipe_down(0.5)
            time.sleep(0.8)
        b1 = balance(ocr())
    LOG.info("SUMMARY 完成任务=%d 余额 %s -> %s ( +%s )",
             completed, b0, b1, (b1 - b0) if b0 is not None and b1 is not None else "?")
    shot("final")
    return 0


def dispatch(r, use_llm):
    try:
        if r["kind"] == "claim":
            return do_claim(r)
        if r["kind"] in ("browse", "search"):
            return do_browse(r)
        if r["kind"] == "external":
            return do_external(r)
        if r["kind"] == "quiz":
            return do_quiz(r, use_llm)
        if r["kind"] == "lottery":
            return do_lottery(r)
        if r["kind"] == "subscribe":
            return do_subscribe(r)
        if r["kind"] == "clicks":
            return do_clicks(r)
    except CaptchaManual:
        raise
    except Exception as e:
        LOG.exception("TASK 异常: %s", e)
    return False


def main():
    global _URL, _SHOT_DIR, PER_TITLE_LIMIT, FOCUS
    ap = argparse.ArgumentParser(description="淘宝领淘金币每日任务")
    ap.add_argument("--url", default=None, help="完整 MCP URL；不传则由 --host/--port 组合")
    ap.add_argument("--host", default=DEFAULT_HOST,
                    help="MCP 主机（手机本机回环用 127.0.0.1；默认手机模式 127.0.0.1、桌面 192.168.2.74）")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--log", default="", help="日志文件路径（手机默认 /var/mobile/xianyu/taobao_auto.log）")
    ap.add_argument("--max-tasks", type=int, default=MAX_TASKS_DEFAULT)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--per-title", type=int, default=PER_TITLE_LIMIT,
                    help="同标题多轮任务单轮上限（做满计数用，如 --per-title 12）")
    ap.add_argument("--focus", default="",
                    help="本轮只做标题含该子串的任务（如 --focus 搜一搜）")
    args = ap.parse_args()
    _URL = args.url or os.environ.get("TB_MCP_URL") or \
        "http://%s:%d/mcp" % (args.host, args.port)
    PER_TITLE_LIMIT = args.per_title
    FOCUS = args.focus
    ts = time.strftime("%Y%m%d_%H%M%S")
    if PHONE_MODE:
        log_path = args.log or os.path.join(PHONE_DIR, "taobao_auto.log")
        log_dir = os.path.dirname(log_path) or PHONE_DIR
        os.makedirs(log_dir, exist_ok=True)
        _SHOT_DIR = os.path.join(log_dir, "taobao_shots_" + ts)
        os.makedirs(_SHOT_DIR, exist_ok=True)
        # HUD 控制台经 read_file 读日志（单次 512KB 上限）：覆盖式 + 400KB 轮转
        file_h = logging.handlers.RotatingFileHandler(
            log_path, mode="w", maxBytes=400 * 1024, backupCount=1, encoding="utf-8")
    else:
        log_dir = os.path.join(BASE_DIR, "logs")
        os.makedirs(log_dir, exist_ok=True)
        _SHOT_DIR = os.path.join(log_dir, "taobao_auto_" + ts)
        os.makedirs(_SHOT_DIR, exist_ok=True)
        file_h = logging.FileHandler(
            args.log or os.path.join(log_dir, "taobao_coin_%s.log" % ts),
            encoding="utf-8")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout), file_h])
    LOG.info("CONFIG url=%s max_tasks=%d per_title=%d llm=%s phone=%s",
             _URL, args.max_tasks, args.per_title, not args.no_llm, PHONE_MODE)
    try:
        code = run(args.max_tasks, not args.no_llm)
    except CaptchaManual:
        code = 3   # 滑块留在屏上，人工完成后重跑
    sys.exit(code)


if __name__ == "__main__":
    main()