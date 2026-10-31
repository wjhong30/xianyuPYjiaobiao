#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
xianyu_task1_channel.py —— 闲鱼任务『点击指定频道好物』独立脚本
================================================================

任务机制（2026-10-21/22 真机实测确认，13 mini 完整跑通到 10/10）：
  - 该任务在闲鱼币游戏棋盘任务页里，标题含「点击指定频道好物」，按钮「去完成」。
  - 点「去完成」进入工作台，顶部横幅「点击N个宝贝，可获得步数+3」。
  - 点一个宝贝 → 进详情 → 点「返回按钮」回工作台，横幅 N 减 1。
    有些点击不触发（不计数），有些宝贝会落进聊天页/发布页等非详情页，需退回重试。
  - 必须换不同宝贝（同一宝贝重复点不计数）；一直换/下滑，直到 N 归 0。
  - **任务是 10 轮制**：每轮 N(10) 归 0 发一轮 +3，进度 +1（列表行显示 +3(N/10)）；
    要做满 10/10 才算完成，中间每轮回列表顶部「领取奖励」。
  - 页面里混着「现金夺宝/小金豆/0元抢」等广告位，点进去会花闲鱼币，必须识别后
    立刻退回，绝不能当商品卡点。
  - 完成后任务行按钮变「已完成」、进度 10/10。

核心原则（换机不改坐标）：
  - 交互走「元素」：tap_element(AX) 优先，OCR 运行时 tap 点兜底。标签即语义，
    换机型/分辨率不用改代码；滑动手势按截图尺寸比例计算（手势不是点击，允许比例）。
  - 每一步决策都写 log_decision，--shots 开启时逐帧截图留档，与决策序号对齐。

用法：
  python3 xianyu_task1_channel.py --host 192.168.2.19 --port 8090
  python3 xianyu_task1_channel.py --host 192.168.2.19 --inspect   # 只找任务行，不点
  python3 xianyu_task1_channel.py --host 192.168.2.19 --shots ./shots/13mini_task1
================================================================
"""
import json, os, re, sys, time, argparse, base64, urllib.request, struct, logging

BUNDLE_XIANYU = "com.taobao.fleamarket"
# 部分浏览/国补类任务点「去完成」会**跳转到淘宝 App**，页面实际在淘宝里，
# 此时闲鱼那套返回手势完全无效（2026-10-24 15 Pro 实测证实）。
BUNDLE_TAOBAO = "com.taobao.taobao4iphone"
BUNDLE_SPRINGBOARD = "com.apple.springboard"

# 任务标题关键词（子串命中即可）
TASK_TITLE_KEYS = ("点击指定频道", "指定频道好物", "点击10个宝贝")
# 任务行「去完成」类按钮
GO_BUTTON_TEXTS = ("去完成", "去逛逛", "去参加")
CLAIM_BUTTON_TEXT = "领取奖励"
# 任务列表页特征
LIST_MARKER = "累积任务奖励"
POPUP_MARKER = "做任务领奖励"
BOARD_TITLE_MARKER = "前进获得闲鱼币"
BOARD_SIGNIN_MARKER = "提醒签到收益"
BOARD_GAIN_MARKER = "收益+10%"
# 广告反证（含任一 => 一定不是任务列表）
AD_LIST_BLOCKERS = ("跳过", "限时领取", "再逛", "恭喜", "去体验")

# 点击计数横幅：点击N个宝贝
CLICK_BANNER_RE = re.compile(r"点击\s*(\d+)\s*个宝贝")

# 游戏页特征（无底栏，点不到「我的」，需直连）
GAME_PAGE_KEYS = ("圈数挑战", "7天圈数挑战")

# ---- 常量 ----
MCP_TIMEOUT = 60
OCR_VISION_TIMEOUT = 20
OCR_PLAIN_TIMEOUT = 30
SLEEP_LAUNCH = 4
SLEEP_NAV = 3
SLEEP_RETRY = 1
SLEEP_WAKE = 3
SLEEP_AFTER_GO = 4
LAUNCH_VERIFY_MAX = 3
SLEEP_LAUNCH_VERIFY = 6
WAKE_MAX_RETRY = 3
ROW_Y_TOLERANCE = 40
SWIPE_DURATION = 500
RATIO_SWIPE_FROM = (0.5, 0.73)
RATIO_SWIPE_TO = (0.5, 0.26)
RATIO_SWIPE_HALF_FROM = (0.5, 0.70)
RATIO_SWIPE_HALF_TO = (0.5, 0.42)
RATIO_SWIPE_HALF_DOWN_FROM = (0.5, 0.42)
RATIO_SWIPE_HALF_DOWN_TO = (0.5, 0.70)
RATIO_IOS_BACK_FROM = (0.02, 0.5)
RATIO_IOS_BACK_TO = (0.45, 0.5)

# 广告/陷阱页特征（点进去要立刻退回）
AD_MARKERS = ("现金夺宝", "小金豆", "0元抢", "闲鱼币夺宝", "好物夺宝",
              "超级夺宝", "万元大宝", "连续夺宝", "999.9", "AU999", "开奖")
# 商品卡黑词（点击循环里要排除的，避免点进广告）
CARD_BAD_WORDS = ("抵后价", "闲鱼币最大可抵", "立即购买", "聊一聊", "去瓜分",
                  "0元抢", "公告", "攻略", "IP兑换", "可用红包", "搜索",
                  "现金夺宝", "能量兑换", "包邮", "去领取", "查看原图", "已售",
                  "夺宝", "小金豆", "999.9", "AU999", "元宝", "黄金", "开奖",
                  "抽", "大奖", "现金奖池", "免费得", "步数", "点击", "收益",
                  "去完成", "领取奖励", "闲鱼币",
                  # 游戏入口卡片（2026-10-24 13 mini 实测踩坑：点「完成3次主线任务」
                  # 跳小游戏页+隐私协议弹窗，返回链全卡死）
                  "任务", "主线", "玩游戏", "小游戏", "入口", "赚闲鱼币", "合成")

_HERE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(_HERE, "logs")

_RPC_ID = [0]
_SCREEN_W, _SCREEN_H = 0, 0
_OCR_PLAIN = False
_DRY_RUN = False
_ARGS = None
_SHOT_SEQ = [0]

# ---- 桌面控制台接入（2026-10-24）----
# 「iOS MCP 控制台」的任务启动命令固定为：
#   cd <脚本目录> && python3 <脚本> --host <ip> --port <p> [args] --log /tmp/<name>.log
# 所以 --log 必须存在（否则 argparse 直接 unrecognized arguments 退出）。
# 决策面板 tail /tmp/xianyu_events.jsonl（主进程白名单只放行 /tmp/xianyu_ 前缀），
# 每条决策同步写一份 events JSONL 就能在控制台决策流里实时上屏。
_TASK_TAG = "task1"
_LOG_PATH = [None]          # --log 文本文件（控制台传 /tmp/xxx.log）
_EVENTS_PATH = [""]         # --events 决策流 JSONL
CONSOLE_CMD_PATH = "/tmp/xianyu_cmd.json"     # 控制台人工接管指令文件
CONSOLE_CMD_STALE = 60                        # >60s 的指令视为过期，忽略（防重放）
_EVENT_TAP_RE = re.compile(r"@\((\d+)\s*,\s*(\d+)\)")
_WARN_RULES = {"FAIL", "WARN", "ERR", "ERROR", "ESCAPE", "TIMEOUT",
               "TAOBAO-JUMP", "RELAUNCH", "STUCK"}
_WARN_WORDS = ("失败", "超时", "卡住", "异常", "错误", "未找到", "回不了")


def log_decision(rule, seen, action, source="ocr"):
    """写一条决策：控制台 + logs/*.jsonl + --log 文本 + 决策流 events JSONL。

    四路输出分工：
      - stdout：终端实时看；
      - logs/task1_YYYYMMDD.jsonl：长期留档（原有行为不变）；
      - --log 文件：控制台/用户 tail /tmp/<name>.log；
      - events JSONL：控制台「决策流」面板实时渲染
        （字段 time/rule/action/seen/tap/reason/type 对齐渲染器）。
    """
    now = time.time()
    hms = time.strftime("%H:%M:%S")
    line = "[%s] %s | %s | %s" % (hms, rule, action, (source or ""))
    print(line, flush=True)
    seen_out = seen if isinstance(seen, (list, str)) else str(seen)
    ev = {"ts": now, "time": hms, "rule": rule, "action": action,
          "seen": seen_out, "source": source or "", "task": _TASK_TAG}
    m = _EVENT_TAP_RE.search(action or "")
    if m:
        ev["tap"] = {"x": int(m.group(1)), "y": int(m.group(2))}
    if (rule or "") in _WARN_RULES or any(k in (action or "") for k in _WARN_WORDS):
        ev["type"] = "warning"
    # 1) 本地长期留档（行为不变）
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        fname = os.path.join(LOG_DIR, "task1_%s.jsonl" % time.strftime("%Y%m%d"))
        with open(fname, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": now, "rule": rule,
                                "seen": seen_out, "action": action,
                                "source": source}, ensure_ascii=False) + "\n")
    except Exception:
        pass
    # 2) --log 文本文件
    if _LOG_PATH[0]:
        try:
            with open(_LOG_PATH[0], "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
    # 3) 决策流 events JSONL
    if _EVENTS_PATH[0]:
        try:
            with open(_EVENTS_PATH[0], "a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        except Exception:
            pass


def _poll_cmd():
    """读控制台人工接管指令（/tmp/xianyu_cmd.json），读到即原子摘走。

    返回 'stop' | 'pause' | 'resume' | None；ts 距今 >60s 的过期指令忽略。
    """
    try:
        if not os.path.exists(CONSOLE_CMD_PATH):
            return None
        raw = ""
        try:
            with open(CONSOLE_CMD_PATH, "r", encoding="utf-8") as f:
                raw = f.read()
        except Exception:
            return None
        try:
            os.replace(CONSOLE_CMD_PATH, CONSOLE_CMD_PATH + ".done")
        except Exception:
            pass
        obj = json.loads(raw) if raw else None
        if not isinstance(obj, dict):
            return None
        ts = obj.get("ts") or 0
        try:
            if float(ts) and (time.time() - float(ts)) > CONSOLE_CMD_STALE:
                return None
        except Exception:
            pass
        c = obj.get("cmd")
        return c if c in ("stop", "pause", "resume") else None
    except Exception:
        return None


def console_heartbeat(context=""):
    """循环节点调一次：兑现控制台的「暂停/继续/停止脚本」。

    返回 True=继续跑；False=立即优雅退出。
    暂停期间每秒重读指令文件，最长等 900s 后自动恢复。
    """
    c = _poll_cmd()
    if c == "stop":
        log_decision("USER-STOP", [], "收到控制台「停止脚本」%s → 优雅退出"
                     % (("（%s）" % context) if context else ""), "sys")
        return False
    if c == "pause":
        log_decision("USER-PAUSE", [], "收到控制台「人工接管」→ 暂停自动决策，等「继续」", "sys")
        waited = 0
        while waited < 900:
            time.sleep(1)
            waited += 1
            c2 = _poll_cmd()
            if c2 == "stop":
                log_decision("USER-STOP", [], "接管期间收到停止指令 → 退出", "sys")
                return False
            if c2 == "resume":
                log_decision("USER-RESUME", [], "收到「继续」→ 恢复自动决策", "sys")
                return True
        log_decision("USER-PAUSE", [], "接管等待超时(900s) → 自动恢复", "sys")
    return True


def mcp_call(name, args=None, timeout=None):
    _RPC_ID[0] += 1
    payload = {"jsonrpc": "2.0", "id": _RPC_ID[0], "method": "tools/call",
               "params": {"name": name, "arguments": args or {}}}
    req = urllib.request.Request(
        "http://%s:%s/mcp" % (_ARGS.host, _ARGS.port),
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout or MCP_TIMEOUT) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception as e:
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


def _parse_ocr_payload(res):
    payload = res["texts"][0] if res.get("texts") else res.get("structured")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            payload = None
    return payload if isinstance(payload, dict) else None


def ocr_texts(retries=1):
    """执行 ocr_screen，返回 (items, wh)。item={'text','x','y','tap','rect'}。"""
    global _OCR_PLAIN
    for _ in range(retries + 1):
        if _OCR_PLAIN:
            res = mcp_call("ocr_screen", timeout=OCR_PLAIN_TIMEOUT)
        else:
            res = mcp_call("ocr_screen", {"engine": "vision",
                                          "languages": ["zh", "en"]},
                           timeout=OCR_VISION_TIMEOUT)
            if "__error__" in res or _parse_ocr_payload(res) is None:
                _OCR_PLAIN = True
                res = mcp_call("ocr_screen", timeout=OCR_PLAIN_TIMEOUT)
        if "__error__" in res:
            time.sleep(SLEEP_RETRY)
            continue
        payload = _parse_ocr_payload(res)
        if payload is None:
            time.sleep(SLEEP_RETRY)
            continue
        items = []
        for t in payload.get("texts", []):
            tap = t.get("tap", {}) or {}
            items.append({
                "text": (t.get("text", "") or "").replace("\n", " ").strip(),
                "x": tap.get("x"), "y": tap.get("y"), "tap": tap,
                "rect": t.get("rect") or {},
            })
        scr = payload.get("screen", {}) or {}
        wh = (scr.get("width"), scr.get("height")) if scr.get("width") else None
        return items, wh
    log_decision("OCR-FAIL", [], "OCR 连续失败：屏幕不可读（设备掉线/服务未起？）", "ocr")
    return [], None


def _norm_ws(s):
    return re.sub(r"\s+", "", s or "")


def text_list(items):
    return [it.get("text", "") for it in items]


def find_text(items, *keywords, **kwargs):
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


def _tap(x, y):
    if x is None or y is None:
        return False
    x, y = int(x), int(y)
    if _DRY_RUN:
        logging.info("[DRY-RUN] tap_screen(%d,%d)", x, y)
        return True
    mcp_call("tap_screen", {"x": x, "y": y})
    return True


def tap_element_ax(text, exact=False, index=None):
    args = {"text": text}
    if exact:
        args["match"] = "exact"
    if index is not None:
        args["index"] = index
    if _DRY_RUN:
        logging.info("[DRY-RUN] tap_element(%s)", text)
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


def frontmost():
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


def _refresh_screen_size():
    global _SCREEN_W, _SCREEN_H
    res = mcp_call("screenshot")
    imgs = res.get("images") or []
    if imgs:
        try:
            data = base64.b64decode(imgs[0])
        except Exception:
            data = b""
        if data:
            if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
                _SCREEN_W, _SCREEN_H = struct.unpack(">II", data[16:24])
            elif data[:2] == b"\xff\xd8":
                i, n = 2, len(data)
                while i < n - 9:
                    if data[i] != 0xFF:
                        i += 1
                        continue
                    m = data[i + 1]
                    if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                             0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                        _SCREEN_H, _SCREEN_W = struct.unpack(">HH", data[i + 5:i + 9])
                        break
                    if m == 0xD8 or m == 0x01 or 0xD0 <= m <= 0xD7:
                        i += 2
                    else:
                        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    if not _SCREEN_W:
        items, wh = ocr_texts()
        if wh:
            _SCREEN_W, _SCREEN_H = wh
    if not _SCREEN_W:
        _SCREEN_W, _SCREEN_H = 375, 812
    return _SCREEN_W, _SCREEN_H


def screen_wh():
    if not _SCREEN_W or not _SCREEN_H:
        _refresh_screen_size()
    return _SCREEN_W, _SCREEN_H


def _swipe(fx, fy, tx, ty):
    if _DRY_RUN:
        logging.info("[DRY-RUN] swipe(%d,%d)->(%d,%d)", fx, fy, tx, ty)
        return
    mcp_call("swipe_screen", {"fromX": fx, "fromY": fy,
                              "toX": tx, "toY": ty, "duration": SWIPE_DURATION})


def swipe_up():
    w, h = screen_wh()
    _swipe(int(RATIO_SWIPE_FROM[0] * w), int(RATIO_SWIPE_FROM[1] * h),
           int(RATIO_SWIPE_TO[0] * w), int(RATIO_SWIPE_TO[1] * h))


def swipe_up_half():
    w, h = screen_wh()
    _swipe(int(RATIO_SWIPE_HALF_FROM[0] * w), int(RATIO_SWIPE_HALF_FROM[1] * h),
           int(RATIO_SWIPE_HALF_TO[0] * w), int(RATIO_SWIPE_HALF_TO[1] * h))


def swipe_down_half():
    w, h = screen_wh()
    _swipe(int(RATIO_SWIPE_HALF_DOWN_FROM[0] * w), int(RATIO_SWIPE_HALF_DOWN_FROM[1] * h),
           int(RATIO_SWIPE_HALF_DOWN_TO[0] * w), int(RATIO_SWIPE_HALF_DOWN_TO[1] * h))


def swipe_ios_back():
    w, h = screen_wh()
    _swipe(int(RATIO_IOS_BACK_FROM[0] * w), int(RATIO_IOS_BACK_FROM[1] * h),
           int(RATIO_IOS_BACK_TO[0] * w), int(RATIO_IOS_BACK_TO[1] * h))


def shot(tag=""):
    if not getattr(_ARGS, "shots", None):
        return
    os.makedirs(_ARGS.shots, exist_ok=True)
    _SHOT_SEQ[0] += 1
    try:
        res = mcp_call("screenshot", timeout=25)
        for img in res.get("images", []):
            data = base64.b64decode(img)
            with open(os.path.join(_ARGS.shots, "d%04d%s.png" % (_SHOT_SEQ[0], tag)),
                      "wb") as f:
                f.write(data)
            return
    except Exception as e:
        logging.warning("截图失败: %s", e)


# ---------------- 页型判定 ----------------
def _game_page_in(texts):
    for t in texts:
        s = (t or "").replace(" ", "")
        if any(k in s for k in GAME_PAGE_KEYS):
            return True
    return False


def _ad_page_in(texts):
    return any(b in t for t in texts for b in AD_MARKERS)


def at_task_list(items):
    texts = text_list(items)
    if any(b in t for t in texts for b in AD_LIST_BLOCKERS):
        return False
    if any(LIST_MARKER in t for t in texts):
        return True
    ntexts = [_norm_ws(t) for t in texts]
    go_norms = {_norm_ws(k) for k in GO_BUTTON_TEXTS}
    go_cnt = sum(1 for t in ntexts if t in go_norms)
    claim_cnt = sum(1 for t in ntexts if t == _norm_ws(CLAIM_BUTTON_TEXT))
    if go_cnt >= 1 and any(BOARD_TITLE_MARKER in t for t in ntexts):
        return True
    if any(BOARD_SIGNIN_MARKER in t for t in ntexts) and any(t == "签到" for t in ntexts):
        return True
    if go_cnt >= 3 and any(("闲鱼币" in t) or (BOARD_GAIN_MARKER in t) for t in ntexts):
        return True
    if go_cnt >= 2 or claim_cnt >= 1:
        return True
    return False


# ---------------- 唤醒 / 前台 ----------------
def ensure_awake():
    for attempt in range(WAKE_MAX_RETRY + 1):
        bundle, name = frontmost()
        items, _ = ocr_texts()
        texts = text_list(items)
        if bundle != BUNDLE_SPRINGBOARD and texts:
            return True
        if attempt >= WAKE_MAX_RETRY:
            return False
        log_decision("WAKE-RETRY", texts, "唤醒(第%d/%d次)" % (attempt + 1, WAKE_MAX_RETRY))
        if not _DRY_RUN:
            mcp_call("wake_and_home", {"sequence": "auto"})
            mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
        time.sleep(SLEEP_WAKE)
    return False


def ensure_xianyu():
    if not ensure_awake():
        return "screen_unreadable"
    if not _DRY_RUN:
        mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
    time.sleep(SLEEP_LAUNCH)
    bundle, name = frontmost()
    if not bundle or "fleamarket" in bundle:
        return "ok"
    for retry in range(1, LAUNCH_VERIFY_MAX + 1):
        log_decision("NAV-LAUNCH-RETRY", [bundle, name],
                     "前台非闲鱼，第%d/%d次 launch" % (retry, LAUNCH_VERIFY_MAX))
        if not _DRY_RUN:
            mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
        time.sleep(SLEEP_LAUNCH_VERIFY)
        bundle, name = frontmost()
        if not bundle or "fleamarket" in bundle:
            return "ok"
    return "not_foreground"


# ---------------- 导航 ----------------
def nav_tap(text, exact=False):
    """点击：优先 tap_element(AX)，回退 OCR 坐标。返回是否点击成功。"""
    if tap_element_ax(text, exact=exact):
        log_decision("NAV", [text], "tap_element '%s'" % text, "ax")
        time.sleep(SLEEP_NAV)
        return True
    items, _ = ocr_texts()
    it = find_text(items, text, exact=exact)
    if it:
        _tap(it.get("x"), it.get("y"))
        log_decision("NAV", text_list(items), "OCR 点 '%s' @(%s,%s)"
                     % (text, it.get("x"), it.get("y")), "ocr")
        time.sleep(SLEEP_NAV)
        return True
    log_decision("NAV", text_list(items), "未找到 '%s'" % text, "ocr")
    return False


def _goto_mine_tab():
    """点底部「我的」tab。返回 'ok' / 'list' / 'game_page' / 'failed'。"""
    items, _ = ocr_texts()
    if at_task_list(items):
        return "list"
    if _game_page_in(text_list(items)):
        return "game_page"
    w, h = screen_wh()
    for it in items:
        t = _norm_ws(it.get("text"))
        if t == "我的" and it.get("x") and it.get("y") \
                and it["x"] > 0.7 * w and it["y"] > 0.9 * h:
            _tap(it["x"], it["y"])
            time.sleep(SLEEP_NAV)
            return "ok"
    if nav_tap("我的"):
        return "ok"
    return "failed"


def dismiss_nav_popup(items=None):
    """关掉导航途中的干扰弹窗（返回 'dismissed' / 'none'）。"""
    if items is None:
        items, _ = ocr_texts()
    for it in items:
        t = _norm_ws(it.get("text"))
        if t in ("x", "×", "✕", "╳", "关闭", "close") and len(t) <= 2:
            _tap(it.get("x"), it.get("y"))
            time.sleep(SLEEP_NAV)
            return "dismissed"
    return "none"


def _earn_more_direct(items, texts):
    """点「赚更多」进任务列表。带重试 + 上滑露出。返回 'confirmed'/'failed'。"""
    for attempt in range(3):
        if nav_tap("赚更多"):
            time.sleep(SLEEP_NAV)
            items2, _ = ocr_texts()
            if at_task_list(items2):
                return "confirmed"
        swipe_up_half()
        time.sleep(SLEEP_NAV)
    return "failed"


def _goto_task_list_once(attempt):
    """单次导航尝试。返回 'confirmed' / 'nav_failed' / 'screen_unreadable'。"""
    bundle, name = frontmost()
    if bundle and "fleamarket" not in bundle and bundle != BUNDLE_SPRINGBOARD:
        log_decision("NAV-ENTRY", [bundle, name], "前台外部App，先切回闲鱼", "ax")
        if not _DRY_RUN:
            mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
        time.sleep(SLEEP_NAV)
    items, _ = ocr_texts()
    texts = text_list(items)
    if at_task_list(items):
        log_decision("NAV-VERIFY", texts, "已在任务列表，直接确认", "ocr")
        return "confirmed"
    if _game_page_in(texts):
        log_decision("NAV-GAME-FIRST", texts, "游戏页直连「赚更多」", "ocr")
        dismiss_nav_popup(items)
        if _earn_more_direct(items, texts) == "confirmed":
            return "confirmed"
        popup = find_text(items, POPUP_MARKER)
        if popup:
            _tap(popup.get("x"), popup.get("y"))
            log_decision("NAV-POPUP", texts, "点活动弹窗", "ocr")
            time.sleep(SLEEP_NAV)
            items2, _ = ocr_texts()
            if at_task_list(items2):
                return "confirmed"
        return "nav_failed"
    mine = _goto_mine_tab()
    if mine == "list":
        return "confirmed"
    if mine == "game_page":
        items, _ = ocr_texts()
        if _earn_more_direct(items, text_list(items)) == "confirmed":
            return "confirmed"
        popup = find_text(items, POPUP_MARKER)
        if popup:
            _tap(popup.get("x"), popup.get("y"))
            time.sleep(SLEEP_NAV)
            items2, _ = ocr_texts()
            if at_task_list(items2):
                return "confirmed"
        return "nav_failed"
    if mine != "ok":
        # 子页面（详情/广告/工作台等）没有底栏「我的」→ 先退一层再重试一次
        log_decision("NAV", texts, "无底栏『我的』(子页面) → act_back 退一层重试", "ocr")
        act_back("退出子页面")
        time.sleep(SLEEP_NAV)
        mine = _goto_mine_tab()
        if mine == "list":
            return "confirmed"
        if mine != "ok":
            return "nav_failed"
    dismiss_nav_popup()
    nav_tap("闲鱼币")
    time.sleep(SLEEP_NAV)
    items, _ = ocr_texts()
    dismiss_nav_popup(items)
    popup = find_text(items, POPUP_MARKER)
    if popup:
        _tap(popup.get("x"), popup.get("y"))
        log_decision("NAV-POPUP", text_list(items), "点活动弹窗", "ocr")
    else:
        if _earn_more_direct(items, text_list(items)) != "confirmed":
            return "nav_failed"
    time.sleep(SLEEP_NAV)
    items2, _ = ocr_texts()
    if at_task_list(items2):
        return "confirmed"
    return "nav_failed"


def goto_task_list():
    """导航到任务列表，最多重试 3 轮。返回 bool。"""
    st = ensure_xianyu()
    if st == "screen_unreadable":
        log_decision("NAV", [], "屏幕不可读", "ax")
        return False
    for attempt in range(1, 4):
        r = _goto_task_list_once(attempt)
        if r == "confirmed":
            return True
        if r == "screen_unreadable":
            return False
        log_decision("NAV-RETRY", [], "导航第%d次失败，重试" % attempt, "ocr")
        time.sleep(SLEEP_NAV)
    return False


# ---------------- 任务行配对 ----------------
def _task_row(items):
    """在 OCR items 里找「点击指定频道好物」任务行，返回 dict 或 None。"""
    title = None
    for it in items:
        t = _norm_ws(it.get("text"))
        if any(_norm_ws(k) in t for k in TASK_TITLE_KEYS):
            title = it
            break
    if not title or title.get("y") is None:
        return None
    btn = None
    best = 10 ** 9
    keys_n = {_norm_ws(k) for k in GO_BUTTON_TEXTS}
    for it in items:
        if it.get("y") is None:
            continue
        if _norm_ws(it.get("text")) in keys_n:
            d = abs(it["y"] - title["y"])
            if d < best:
                best, btn = d, it
    claim = None
    cbest = 10 ** 9
    for it in items:
        if it.get("y") is None:
            continue
        if _norm_ws(it.get("text")) == _norm_ws(CLAIM_BUTTON_TEXT):
            d = abs(it["y"] - title["y"])
            if d < cbest:
                cbest, claim = d, it
    # 同行「已完成/明日再来」——按钮必须真在同一行(y差<40)，否则会把
    # 其他任务行的「去完成」误配给已完成行（10/10 实测教训）
    done_btn = None
    dbest = 10 ** 9
    for it in items:
        if it.get("y") is None:
            continue
        if _norm_ws(it.get("text")) in ("已完成", "明日再来"):
            d = abs(it["y"] - title["y"])
            if d < dbest:
                dbest, done_btn = d, it
    if done_btn and dbest < ROW_Y_TOLERANCE:
        return {"title": title, "go": None, "claim": None,
                "go_dy": 10 ** 9, "claim_dy": 10 ** 9, "done": done_btn}
    return {"title": title, "go": btn, "claim": claim,
            "go_dy": best, "claim_dy": cbest}


def locate_task_row(max_scroll=10):
    """滚动找「点击指定频道好物」任务行。返回 (row, items) 或 (None, items)。"""
    for i in range(max_scroll):
        items, _ = ocr_texts()
        row = _task_row(items)
        if row:
            return row, items
        swipe_up_half()
        time.sleep(SLEEP_NAV)
    items, _ = ocr_texts()
    return None, items


# ---------------- 返回 ----------------
def act_back(reason=""):
    """从详情/广告页返回上一层。按可靠性排序：
    0) 已在任务列表/工作台 → 返回 False，不动（防止在列表页误点顶部「发闲置」）；
    1) AX 控件「返回按钮」（详情页实测存在，最可靠）；
    2) OCR 左上角 '<'/'＜' token（实测 y=69,x=23）；
    2.5) 左上角比例兜底（聊天页等无返回控件的子页）；
    3) iOS 左缘返回手势兜底。
    点击后由调用方复核（横幅/页型）。返回 True=已执行返回动作，False=无需返回。"""
    # 0) 安全护栏：已经在任务列表或工作台，别再返回
    cur, _ = ocr_texts()
    if at_task_list(cur) or CLICK_BANNER_RE.search(" ".join(text_list(cur))):
        log_decision("BACK", [], "已在列表/工作台，无需返回 (%s)" % reason, "ocr")
        return False
    w, h = screen_wh()
    # 1) AX「返回按钮」
    if not _DRY_RUN:
        try:
            res = mcp_call("tap_element", {"text": "返回按钮", "match": "exact"})
            obj = res["texts"][0] if res.get("texts") else res.get("structured")
            if isinstance(obj, str):
                try:
                    obj = json.loads(obj)
                except Exception:
                    obj = None
            if isinstance(obj, dict) and obj.get("tapped"):
                log_decision("BACK", [], "AX 点『返回按钮』(%s)" % reason, "ax")
                time.sleep(2.5)
                return True
        except Exception:
            pass
    # 2) OCR 左上角 '<'
    items, _ = ocr_texts()
    for it in items:
        t = (it.get("text") or "").strip()
        if t in ("<", "＜", "‹") and it.get("x") is not None \
                and it["x"] < 0.12 * w and it.get("y") is not None \
                and it["y"] < 0.15 * h:
            _tap(it["x"], it["y"])
            log_decision("BACK", [], "OCR 点左上『%s』@(%s,%s) (%s)"
                         % (t, it["x"], it["y"], reason), "ocr")
            time.sleep(2.5)
            return True
    # 2.5) 左上角比例兜底（受控例外）：聊天页等 AX 无「返回按钮」、OCR 也
    #      读不到 '<' 的子页，左上角返回箭头实测位于 (0.067w, 0.082h)。
    #      点击后由调用方复核；若本就在顶层页面，多退一层由上层恢复逻辑兜住。
    if not _DRY_RUN:
        _tap(0.067 * w, 0.082 * h)
        log_decision("BACK", [], "左上角比例兜底返回 (%s)" % reason, "ocr")
        time.sleep(2.5)
        return True
    # 3) 左缘手势兜底
    log_decision("BACK", [], "左缘手势返回 (%s)" % reason, "ocr")
    swipe_ios_back()
    time.sleep(2.5)
    return True


# ---------------- 点击循环 ----------------
def _pick_card(items, used_buckets, used_titles):
    """选一个可点的商品卡（避开广告/黑词/已点过的）。返回 (x,y,bucket,short) 或 None。"""
    w, h = screen_wh()
    pool = []
    for it in items:
        x, y, t = it.get("x"), it.get("y"), it.get("text")
        if x is None or y is None:
            continue
        if not (0.05 * w < x < 0.90 * w) or not (0.25 * h < y < 0.88 * h):
            continue
        nt = _norm_ws(t)
        if len(nt) < 3:
            continue
        if any(b in t for b in CARD_BAD_WORDS):
            continue
        if re.match(r"^[¥$]|^\d+%?$", t):
            continue
        bucket = (0 if x < w * 0.5 else 1, int(y // 60))
        if bucket in used_buckets:
            continue
        short = nt[:12]
        if short in used_titles:
            continue
        pool.append((y, x, t, bucket, short))
    if not pool:
        return None
    pool.sort(key=lambda z: (z[0], z[1]))
    y, x, t, bucket, short = pool[0]
    return x, y, bucket, short


def _find_banner(timeout=8):
    """在工作台页面等横幅出现（页面过场 3~5s，OCR 也要时间）。返回 match 或 None。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        cur, _ = ocr_texts()
        joined = " ".join(text_list(cur))
        m = CLICK_BANNER_RE.search(joined)
        if m:
            return m
        time.sleep(1.5)
    return None


def _wait_banner_back(max_wait=14):
    """点宝贝返回工作台后等横幅回来（过场动画+OCR 时序，前几秒识别不到是正常的）。
    返回 match 或 None。"""
    deadline = time.time() + max_wait
    while time.time() < deadline:
        m = _find_banner(timeout=4)
        if m:
            return m
        # 横幅还没识别到，可能还在过场；不做任何操作再等
        time.sleep(1.5)
    return None


def run_click_loop(max_click=50):
    """进入工作台后，点不同宝贝直到横幅 N 归 0。返回 True/False/None。"""
    used_buckets, used_titles = set(), set()
    prev = None
    stall = 0
    for i in range(1, max_click + 1):
        # 控制台心跳：兑现「暂停/继续/停止脚本」（每点一个宝贝前检查一次）
        if not console_heartbeat("点击第%d个宝贝前" % i):
            return None
        m = _find_banner(timeout=8)
        if not m:
            log_decision("CLICK", [], "第%d轮横幅不见，交上层判定" % i, "ocr")
            return None
        n = int(m.group(1))
        if n <= 0:
            log_decision("CLICK", [], "计数到 0，任务达成", "ocr")
            shot("_done")
            return True
        if prev is not None and n < prev:
            stall = 0
            log_decision("CLICK", [n], "第%d轮 ✓ %d→%d" % (i, prev, n), "ocr")
        elif prev is not None:
            stall += 1
            log_decision("CLICK", [n], "第%d轮 计数没降(仍%d)，此宝贝不算" % (i, n), "ocr")
        prev = n
        items, _ = ocr_texts()
        pt = _pick_card(items, used_buckets, used_titles)
        if not pt:
            log_decision("CLICK", [], "本屏卡片点完，下滑找新宝贝", "ocr")
            swipe_up_half()
            time.sleep(2)
            continue
        x, y, bucket, short = pt
        log_decision("CLICK-TAP", [short], "点第%d个宝贝 '%s' @(%s,%s)"
                     % (i, short, x, y), "ocr")
        used_buckets.add(bucket)
        used_titles.add(short)
        shot("_tap")
        _tap(x, y)
        time.sleep(4)
        after, _ = ocr_texts()
        after_texts = text_list(after)
        if _ad_page_in(after_texts):
            log_decision("CLICK-AD", after_texts, "点到夺宝广告，立即退回", "ocr")
            act_back("离开夺宝")
            time.sleep(2)
            continue
        # 详情页 → 返回工作台：左缘手势一次，然后耐心等横幅回来（过场 3~5s）。
        # 绝不连发手势——上一版连发 3 次把工作台也退出去了。
        act_back("详情返回工作台")
        m_back = _wait_banner_back(max_wait=16)
        shot()
        log_decision("CLICK-BACK", [], "返回后横幅=%s"
                     % (("剩余" + m_back.group(1)) if m_back else "无"), "ocr")
        if m_back is None:
            # 横幅真不在了（可能返回过头退出工作台），交上层重新进入
            log_decision("CLICK", [], "等 %ds 横幅仍不见 → 交上层判定" % 16, "ocr")
            return None
        if stall >= 2:
            log_decision("CLICK", [], "连续2次不降，下滑", "ocr")
            swipe_up_half()
            time.sleep(2)
            stall = 0
    return False


# ---------------- 领取 ----------------
def _claim_row(items):
    rows = []
    for it in items:
        if _norm_ws(it.get("text")) == _norm_ws(CLAIM_BUTTON_TEXT) \
                and it.get("y") is not None:
            rows.append(it)
    if not rows:
        return None
    rows.sort(key=lambda z: z["y"])
    return rows[0]


def claim_top():
    """回列表顶部点「领取奖励」。返回是否领到。"""
    for _ in range(5):
        items, _ = ocr_texts()
        if not at_task_list(items):
            if not goto_task_list():
                break
            items, _ = ocr_texts()
        for _ in range(6):
            items, _ = ocr_texts()
            if any(_norm_ws(it.get("text")) == _norm_ws(CLAIM_BUTTON_TEXT)
                   and it.get("y") and it["y"] < 0.6 * screen_wh()[1] for it in items):
                break
            swipe_down_half()
            time.sleep(1.5)
        # 顶部找不到再向下翻几屏找（领取按钮也可能在列表下方）
        tries = 0
        while tries < 5 and not any(
                _norm_ws(it.get("text")) == _norm_ws(CLAIM_BUTTON_TEXT)
                for it in items):
            swipe_up_half()
            time.sleep(1.5)
            items, _ = ocr_texts()
            tries += 1
        if tries:
            log_decision("CLAIM", [], "顶部未见「领取奖励」，向下翻 %d 屏再找" % tries, "ocr")
        btn = _claim_row(items)
        if not btn:
            log_decision("CLAIM", [], "列表无「领取奖励」按钮", "ocr")
            return False
        log_decision("CLAIM", text_list(items), "点领取 @(%s,%s)"
                     % (btn.get("x"), btn.get("y")), "ocr")
        _tap(btn.get("x"), btn.get("y"))
        time.sleep(4)
        shot("_claim")
        items2, _ = ocr_texts()
        if not any(_norm_ws(it.get("text")) == _norm_ws(CLAIM_BUTTON_TEXT)
                   for it in items2):
            log_decision("CLAIM", [], "领取成功（按钮消失）", "ocr")
            return True
    return False


# ---------------- 主流程 ----------------
def _balance(items):
    joined = " ".join(text_list(items))
    m = re.search(r"(\d{3,7})\s*[|丨]\s*提醒签到", joined)
    if m:
        return int(m.group(1))
    m = re.search(r"闲鱼币[^\d]{0,4}(\d{3,7})", joined)
    if m:
        return int(m.group(1))
    return None


def _escape_relaunch():
    """终极逃生：游戏页/WebView 弹层会吞「<」点击、左缘手势甚至 Home 上滑
    （2026-10-24 13 mini 实测：误点游戏入口卡片后被隐私协议弹窗困死）。
    只有 wake_and_home（home 键序列）能出去。回桌面 → 重拉闲鱼 → 重新导航。"""
    log_decision("BACK", [], "常规返回全失败 → kill 淘宝+闲鱼后冷启动", "ocr")
    try:
        # 顺序很重要：先杀真凶淘宝，再杀闲鱼，最后冷启动闲鱼回首页
        for bid in (BUNDLE_TAOBAO, BUNDLE_XIANYU):
            try:
                mcp_call("kill_app", {"bundle_id": bid})
                time.sleep(2)
            except Exception:
                pass
        mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
        time.sleep(6)
        return True
    except Exception as e:
        log_decision("BACK", [], "逃生失败: %s" % e, "sys")
        return False


def ensure_in_xianyu(reason=""):
    """确保前台是闲鱼。浏览/国补任务点「去完成」会跳到**淘宝 App**，
    此时必须先**杀掉淘宝**（让它 flush 浏览完成事件），再拉起闲鱼。

    单纯 launch 切回不行——淘宝进程还活着，任务完成事件可能压根没上报。
    返回 True=做了 kill+切换动作，False=本就在闲鱼。"""
    bid, name = frontmost()
    if bid == BUNDLE_XIANYU or bid == "":
        return False
    log_decision("NAV", [bid, name],
                 "前台是『%s』→ kill 掉它再回闲鱼 (%s)" % (name or bid, reason), "sys")
    try:
        mcp_call("kill_app", {"bundle_id": bid})   # 杀掉淘宝，让事件上报
        time.sleep(2)
    except Exception:
        pass
    mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
    time.sleep(4)
    return True


def back_to_task_list():
    """从任意页面回到任务列表（横幅在则先退出工作台）。返回 bool。"""
    # 0) 先确认人在闲鱼，不在就切回来
    for _ in range(3):
        if not ensure_in_xianyu("回列表前置检查"):
            break
        items, _ = ocr_texts()
        if at_task_list(items):
            return True
    for i in range(6):
        items, _ = ocr_texts()
        if at_task_list(items):
            return True
        # 第4次起先试逃生（游戏页/WebView 弹层吞手势，点返回没用）
        if i >= 3 and not _escape_relaunch():
            return False
        act_back("回列表")
        time.sleep(2)
    if at_task_list(ocr_texts()[0]):
        return True
    if _escape_relaunch():
        time.sleep(3)
    return goto_task_list()


def run_rounds(max_rounds=12):
    """任务1 是 10 轮制：每轮横幅点击N个宝贝→N归0发+3→进度+1。
    循环：进工作台点完一轮 → 回列表领取 → 检查进度 → 下一轮。
    返回完成的轮数。"""
    done_rounds = 0
    for rnd in range(1, max_rounds + 1):
        # 控制台心跳：兑现「暂停/继续/停止脚本」（每轮开始前检查一次）
        if not console_heartbeat("第%d轮开始前" % rnd):
            break
        # 1) 确保在任务列表，找任务行
        if not back_to_task_list():
            log_decision("ROUND", [], "第%d轮：回不了列表，结束" % rnd, "ocr")
            break
        row = _task_row(ocr_texts()[0])
        if not row:
            # 滚动找
            row, _ = locate_task_row(max_scroll=6)
        if not row:
            log_decision("ROUND", [], "第%d轮：任务行消失（可能已全部完成）" % rnd, "ocr")
            break
        if not row["go"]:
            log_decision("ROUND", [], "第%d轮：行按钮=%s（无去完成，任务结束）"
                         % (rnd, "有claim" if row["claim"] else "无"), "ocr")
            if row["claim"] and row["claim_dy"] < ROW_Y_TOLERANCE:
                claim_top()
            break
        # 2) 进工作台
        log_decision("ROUND", [], "第%d轮：点「去完成」进工作台" % rnd, "ocr")
        _tap(row["go"]["x"], row["go"]["y"])
        m = _find_banner(timeout=14)
        if not m:
            log_decision("ROUND", [], "第%d轮：进工作台失败" % rnd, "ocr")
            continue
        # 3) 点击循环到 N=0
        r = run_click_loop(_ARGS.max_click)
        log_decision("ROUND", [], "第%d轮点击循环 verdict=%s" % (rnd, r), "ocr")
        if r is not True:
            # 横幅丢了但可能本轮已完成（N 异步归0），不 break，回列表看行状态
            pass
        # 4) 回列表领取
        if not back_to_task_list():
            log_decision("ROUND", [], "第%d轮：点击后回不了列表" % rnd, "ocr")
            break
        claim_top()
        done_rounds += 1
        shot("_round%d" % rnd)
        log_decision("ROUND", [], "第%d轮完成（累计%d轮）" % (rnd, done_rounds), "ocr")
    return done_rounds


def _init_console_outputs():
    """按 --log / --events 初始化控制台输出（main 解析完参数后调一次）。"""
    global _ARGS
    if _ARGS and getattr(_ARGS, "log", None):
        try:
            with open(_ARGS.log, "w", encoding="utf-8") as f:
                f.write("")          # 每次启动覆盖重写，避免与上一次运行串台
            _LOG_PATH[0] = _ARGS.log
        except Exception:
            _LOG_PATH[0] = None
    p = (_ARGS.events if (_ARGS and getattr(_ARGS, "events", None)) else "")
    if p:
        # 主进程 watch-events 白名单只放行 /tmp/xianyu_ 前缀，否则控制台拒watch
        if not p.startswith("/tmp/xianyu_"):
            log_decision("EVENTS", [], "events 路径 %s 不在控制台白名单"
                                       "（/tmp/xianyu_ 前缀），决策面板收不到" % p, "sys")
        try:
            with open(p, "a", encoding="utf-8") as f:
                pass               # 先建空文件，控制台 watch 才能立刻接上
            _EVENTS_PATH[0] = p
        except Exception:
            _EVENTS_PATH[0] = ""


def main():
    global _ARGS, _DRY_RUN
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="192.168.2.19")
    p.add_argument("--port", default="8090")
    p.add_argument("--shots", default=None)
    p.add_argument("--inspect", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--max-click", type=int, default=50)
    # 桌面控制台接入：--log 由控制台固定追加（必须接受，否则 argparse 报错退出）；
    # --events 是决策流 JSONL（控制台默认 tail /tmp/xianyu_events.jsonl）
    p.add_argument("--log", default=None,
                   help="日志文本文件（控制台传 /tmp/<name>.log，每次启动覆盖重写）")
    p.add_argument("--events", default="/tmp/xianyu_events.jsonl",
                   help="决策流 JSONL（控制台决策面板 tail 此文件）")
    _ARGS = p.parse_args()
    _DRY_RUN = _ARGS.dry_run
    _init_console_outputs()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    log_decision("START", [], "任务1 点击指定频道好物 @%s:%s"
                 % (_ARGS.host, _ARGS.port), "sys")
    w, h = screen_wh()
    log_decision("START", [], "屏幕 %dx%d" % (w, h), "sys")

    if _ARGS.inspect:
        if not goto_task_list():
            log_decision("INSPECT", [], "进入任务列表失败", "ocr")
            sys.exit(2)
        row, _ = locate_task_row()
        if row:
            log_decision("INSPECT", [],
                         "任务行: '%s' go=%s claim=%s"
                         % (row["title"].get("text"),
                            ("@(%s,%s)" % (row["go"]["x"], row["go"]["y"])) if row["go"] else "无",
                            ("@(%s,%s)" % (row["claim"]["x"], row["claim"]["y"])) if row["claim"] else "无"), "ocr")
        else:
            log_decision("INSPECT", [], "未找到「点击指定频道好物」任务行（今日可能未下发）", "ocr")
        return

    # 已经在工作台（横幅在）→ 先把当前这轮点完领掉，再进入轮循环
    m0 = _find_banner(timeout=6)
    if m0:
        log_decision("MAIN", [], "检测到工作台横幅(剩余%s) → 先完成本轮" % m0.group(1), "ocr")
        r = run_click_loop(_ARGS.max_click)
        log_decision("MAIN", [], "续跑本轮 verdict=%s" % r, "ocr")
        if not back_to_task_list():
            log_decision("MAIN", [], "回不了列表，结束", "ocr")
            return
        claim_top()

    if not goto_task_list():
        # 导航途中可能已退回工作台（横幅出现）→ 先完成本轮再继续
        if _find_banner(timeout=6):
            log_decision("MAIN", [], "导航失败但检测到工作台横幅 → 完成本轮", "ocr")
            run_click_loop(_ARGS.max_click)
            back_to_task_list()
            claim_top()
        else:
            log_decision("MAIN", [], "进入任务列表失败", "ocr")
            sys.exit(2)

    row, items = locate_task_row()
    if not row:
        log_decision("MAIN", [], "列表无「点击指定频道好物」任务（今日可能未下发或已完成）", "ocr")
        return
    log_decision("MAIN", [],
                 "任务行: '%s' go=%s claim=%s"
                 % (row["title"].get("text"),
                    ("@(%s,%s)" % (row["go"]["x"], row["go"]["y"])) if row["go"] else "无",
                    ("@(%s,%s)" % (row["claim"]["x"], row["claim"]["y"])) if row["claim"] else "无"), "ocr")
    shot("_row")

    if not row["go"]:
        if row["claim"] and row["claim_dy"] < ROW_Y_TOLERANCE:
            log_decision("MAIN", [], "任务待领取 → 领取", "ocr")
            claim_top()
        else:
            log_decision("MAIN", [], "任务行无「去完成」按钮，无法执行", "ocr")
        return

    b0 = _balance(items)
    n = run_rounds()
    b1 = _balance(ocr_texts()[0])
    if b0 and b1:
        delta = "+%d" % (b1 - b0) if b1 >= b0 else "%d" % (b1 - b0)
        log_decision("DONE", [], "余额 %s → %s (%s)" % (b0, b1, delta), "ocr")
    log_decision("DONE", [], "=== 完成，共完成 %d 轮 ===" % n, "sys")


if __name__ == "__main__":
    main()
