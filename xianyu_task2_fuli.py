#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
xianyu_task2_fuli.py —— 闲鱼任务『去浏览福利好物』独立脚本
================================================================

任务机制（2026-10-22 真机实测确认，15 Pro + 13 mini）：
  - 该任务在闲鱼币游戏棋盘任务页里，标题「去浏览福利好物」，按钮「去完成」，奖励 +80。
  - 点「去完成」进入福利好物商品流，顶部横幅「浏览15秒获得80闲鱼币奖励」。
  - 页面右下角「滑动浏览15s」是**实时倒计时**：只有持续滑动才会递减
    15→…→1→「我浏览过」。倒计时归零 = 本轮完成。
  - 时长下限（2026-10-27 调整）：闲鱼把「去浏览全新好物」等页面抬到 20s，
    脚本固定按 BROWSE_MIN_SECONDS=20s 起滑（OCR 读到更大值则用更大值）；
    没滑够时**原地续滑、不点左上角返回**——早退会导致回列表后没有「领取奖励」。
  - 完成回任务列表后，任务行按钮从「去完成」变「领取奖励」，点上移顶部的
    「领取奖励」即完成（实测 +88：+80 浏览 + 步数）。
  - 这是「浏览」类任务，不是「点击」类——只需要持续滑动，不需要点商品。
  - **连锁变身（重要）**：完成「去浏览福利好物」后，同一位会自动变成
    「浏览推荐的国补商品」等下一个浏览任务，不是做完就消失。故标题关键词
    列了多个变体（TASK_TITLE_KEYS），机制都是「滑动浏览 N 秒」。

核心原则（换机不改坐标）：
  - 交互走「元素」：tap_element(AX) 优先，OCR 运行时 tap 点兜底；滑动手势按比例。
  - 每一步决策写 log_decision，--shots 逐帧截图留档。
  - 架构与 xianyu_task1_channel.py 完全一致（mcp_call/ocr_texts/导航/页型/领取），
    核心循环是「持续滑动直到倒计时归零」。

用法：
  python3 xianyu_task2_fuli.py --host 192.168.2.74 --port 8090
  python3 xianyu_task2_fuli.py --host 192.168.2.74 --inspect   # 只看任务行，不点
  python3 xianyu_task2_fuli.py --host 192.168.2.74 --shots ./shots/15pro_fuli
================================================================
"""
import json, os, re, sys, time, argparse, base64, urllib.request, struct, logging

BUNDLE_XIANYU = "com.taobao.fleamarket"
# 国补/福利类浏览任务点「去完成」会**跳转到淘宝 App**，页面其实在淘宝里，
# 此时在闲鱼那套返回手势完全无效（2026-10-24 15 Pro 实测证实）。
BUNDLE_TAOBAO = "com.taobao.taobao4iphone"
BUNDLE_SPRINGBOARD = "com.apple.springboard"

# 任务标题关键词（子串命中即可）——「浏览/逛」类任务是连锁变身的：
# 完成「去浏览福利好物」会变成「浏览推荐的国补商品」等，所以这里列出多个变体。
TASK_TITLE_KEYS = ("去浏览福利好物", "浏览福利好物", "福利好物",
                   "浏览推荐的国补商品", "国补商品", "浏览推荐",
                   # 任务3（2026-10-24 15 Pro 实测）：同为闲鱼内浏览型，
                   # 横幅「浏览20秒获得100闲鱼币奖励」，不跳淘宝，+88 到账
                   "逛逛商城领超值优惠券", "领超值优惠券", "超值优惠券",
                   # 「去浏览全新好物」：OCR 常把它读成乱码（如"用闲鱼相机发宝贝"），
                   # 只有 AX 元素树能读准（2026-10-24 15 Pro 实测踩坑）
                   "浏览全新好物", "全新好物")
# 标题排除词：命中则说明不是「滑动浏览」能完成的任务
BROWSE_TITLE_BLOCKERS = ("下单",)
# 任务行「去完成」类按钮
GO_BUTTON_TEXTS = ("去完成", "去逛逛", "去参加")
CLAIM_BUTTON_TEXT = "领取奖励"
DONE_BUTTON_TEXTS = ("已完成", "明日再来", "已领取")
# 任务列表页特征
LIST_MARKER = "累积任务奖励"
POPUP_MARKER = "做任务领奖励"
BOARD_TITLE_MARKER = "前进获得闲鱼币"
BOARD_SIGNIN_MARKER = "提醒签到收益"
BOARD_GAIN_MARKER = "收益+10%"
# 广告反证（含任一 => 一定不是任务列表）
AD_LIST_BLOCKERS = ("跳过", "限时领取", "再逛", "恭喜", "去体验")

# 浏览横幅：浏览15秒获得80闲鱼币奖励（OCR 可能漏「闲」字 → 「80鱼币」）
# 用宽松匹配：浏览N秒 ... M ... 币（「闲鱼币/鱼币/币」三种读法都要能命中）
BROWSE_BANNER_RE = re.compile(r"浏览\s*(\d+)\s*秒.{0,10}?(\d+)\s*(?:闲)?(?:鱼)?币")
# 页面右下角浮标：滑动浏览15s —— 注意这是**静态标签**（一直显示15s）！
BROWSE_HINT_RE = re.compile(r"滑动浏览\s*(\d+)\s*[sS秒]")
# 真正的动态倒计时是旁边的「N秒钟」（15→…→1→消失），完成判定以它为准
# （2026-10-22 15 Pro 国补页 AX 实测：'41秒钟' 与 '滑动浏览15s' 是两个独立元素）
COUNTDOWN_RE = re.compile(r"(\d+)\s*秒钟")
# 浏览完成标记（15 Pro 国补页实测：归零后右下角浮标变成「任务完成」气泡）
BROWSE_DONE_MARKERS = ("我浏览过", "浏览完成", "任务完成")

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

# 浏览缓冲：按提示 N 秒后再多等这几秒，确保服务端已发放
BROWSE_BUFFER = 3
# 滑动浏览：每 BROWSE_INTERVAL 秒滑一次，模拟真实浏览
BROWSE_INTERVAL = 4
# 浏览时长下限（2026-10-27 用户要求）：闲鱼把「全新好物」等页面抬到 20s，
# OCR 读到「浏览15秒」也按 20s 滑；读到更大值时用更大值，绝不按旧值提前收工。
BROWSE_MIN_SECONDS = 20
# 单次时间预算 = 目标秒数 × 系数。实测倒计时在两次滑动之间会暂停，
# 15s 页真实耗时约 36s（2.4x），故系数取 3 留足余量。
BROWSE_TIME_FACTOR = 3.0
# 预算用尽但没滑够 → 原地续滑次数（全程不点左上角返回、不退出浏览页）
BROWSE_RETRY_IN_PLACE = 3
# 倒计时末次读数必须降到该值以内，才允许认「读数消失」为真归零
# （2026-10-26 实测：20→18→…→9 后 OCR 漏读「消失」被误判完成 → 回列表无「领取奖励」）
CD_DONE_MAX = 3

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
_TASK_TAG = "task2"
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
      - logs/task2_YYYYMMDD.jsonl：长期留档（原有行为不变）；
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
        fname = os.path.join(LOG_DIR, "task2_%s.jsonl" % time.strftime("%Y%m%d"))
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
        _SCREEN_W, _SCREEN_H = 393, 852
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
    """找「去浏览福利好物」任务行。返回 dict 或 None。"""
    title = None
    for it in items:
        t = _norm_ws(it.get("text"))
        # 排除「下单」类任务：如「浏览国补商品下单 +5000」要真下单才能完成，
        # 做不了，别当成浏览类任务去刷（2026-10-24 13 mini 实测踩坑）
        if any(b in t for b in BROWSE_TITLE_BLOCKERS):
            continue
        if any(_norm_ws(k) in t for k in TASK_TITLE_KEYS):
            title = it
            break
    if not title or title.get("y") is None:
        return None
    # 找同行「去完成」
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
    # 找同行「领取奖励」
    claim = None
    cbest = 10 ** 9
    for it in items:
        if it.get("y") is None:
            continue
        if _norm_ws(it.get("text")) == _norm_ws(CLAIM_BUTTON_TEXT):
            d = abs(it["y"] - title["y"])
            if d < cbest:
                cbest, claim = d, it
    # 同行「已完成/明日再来」
    done_btn = None
    dbest = 10 ** 9
    for it in items:
        if it.get("y") is None:
            continue
        if _norm_ws(it.get("text")) in DONE_BUTTON_TEXTS:
            d = abs(it["y"] - title["y"])
            if d < dbest:
                dbest, done_btn = d, it
    if done_btn and dbest < ROW_Y_TOLERANCE:
        return {"title": title, "go": None, "claim": None,
                "go_dy": 10 ** 9, "claim_dy": 10 ** 9, "done": done_btn}
    return {"title": title, "go": btn, "claim": claim,
            "go_dy": best, "claim_dy": cbest}


def locate_task_row(max_scroll=10):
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
    """返回上一层。已在任务列表页则不动（防误点顶部入口）；
    浏览页/详情页等子页面要正常返回。"""
    cur, _ = ocr_texts()
    if at_task_list(cur):
        log_decision("BACK", [], "已在任务列表，无需返回 (%s)" % reason, "ocr")
        return False
    w, h = screen_wh()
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
    if not _DRY_RUN:
        _tap(0.067 * w, 0.082 * h)
        log_decision("BACK", [], "左上角比例兜底返回 (%s)" % reason, "ocr")
        time.sleep(2.5)
        return True
    log_decision("BACK", [], "左缘手势返回 (%s)" % reason, "ocr")
    swipe_ios_back()
    time.sleep(2.5)
    return True


# ---------------- 浏览横幅 ----------------
def _find_banner(timeout=8):
    """识别进入浏览页。两种形态（2026-10-22 实测）：
    1) 福利好物页：顶部横幅「浏览15秒获得80闲鱼币奖励」→ 返回 banner match。
    2) 国补商品页：顶部横幅是「限时下单得5000闲鱼币(倒计时)」，**不是**浏览横幅，
       但右下角同样有「滑动浏览15s」浮标 → 返回 hint match。
    两者都算「已进入浏览页」，浏览机制相同（滑到倒计时归零）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        cur, _ = ocr_texts()
        joined = " ".join(text_list(cur))
        m = BROWSE_BANNER_RE.search(joined)
        if m:
            return m
        h = BROWSE_HINT_RE.search(joined)
        if h:
            return h
        time.sleep(1.5)
    return None


# ---------------- 浏览循环 ----------------
def run_browse_loop():
    """在浏览页持续滑动浏览，直到右下角倒计时**真正**归零（或出现「我浏览过」）。

    两种页型实测：福利好物页（横幅「浏览N秒…M鱼币」）与国补商品页
    （横幅「限时下单得5000」，但右下角同样「滑动浏览Ns」）。
    完成判定（三条必须同时满足，2026-10-27 按用户要求收紧）：
      1) 已浏览够 BROWSE_MIN_SECONDS(=20s) 下限；
      2) 有完成信号：出现「我浏览过/浏览完成/任务完成」，或倒计时读数消失；
      3) 有真实浏览证据：倒计时至少递降 3 次；走「读数消失」这条还要求末次读数
         已降到 CD_DONE_MAX 以内（否则当 OCR 漏读，继续滑，不返回）。
    时间预算用尽仍未完成 → 原地续滑（BROWSE_RETRY_IN_PLACE 次），不点左上角返回。
    返回 True=完成，None=原地续滑耗尽/横幅确实已不在。"""
    m = _find_banner(timeout=10)
    if not m:
        log_decision("BROWSE", [], "未识别到浏览横幅/倒计时浮标", "ocr")
        return None
    # 时长：下限 BROWSE_MIN_SECONDS，横幅「浏览N秒」与浮标「滑动浏览Ns」取更大值
    n = BROWSE_MIN_SECONDS
    reward = 0
    joined0 = " ".join(text_list(ocr_texts()[0]))
    mb = BROWSE_BANNER_RE.search(joined0)
    mh = BROWSE_HINT_RE.search(joined0)
    if mb:
        reward = int(mb.group(2))
    for tag, mm in (("横幅", mb), ("浮标", mh)):
        if mm and int(mm.group(1)) > n:
            n = int(mm.group(1))
    if reward:
        log_decision("BROWSE", [n, reward], "目标浏览时长=%ds（横幅%d秒%d鱼币，下限%ds）"
                     % (n, int(mb.group(1)), reward, BROWSE_MIN_SECONDS), "ocr")
    else:
        log_decision("BROWSE", [n], "目标浏览时长=%ds（国补型页面，下限%ds）"
                     % (n, BROWSE_MIN_SECONDS), "ocr")
    shot("_enter")

    seen_hint = bool(mh)
    seen_cd = bool(COUNTDOWN_RE.search(joined0))
    last_cd = None
    descents = 0            # 倒计时「递降次数」= 真实在浏览的证据
    CD_DESCENT_MIN = 3      # 至少递降 3 次才认「消失/我浏览过」为真完成
    log_decision("BROWSE", [n], "入场：浮标=%s 真倒计时=%s"
                 % ("有" if seen_hint else "无", "有" if seen_cd else "无"), "ocr")

    t0 = time.time()
    marker_runs = 0         # 「我浏览过」连续出现次数（完成证据的第二条腿）
    budget = int(n * BROWSE_TIME_FACTOR) + BROWSE_BUFFER
    deadline = t0 + budget
    attempt = 1
    i = 0
    while True:
        i += 1
        # 控制台心跳：兑现「暂停/继续/停止脚本」（每次滑动前检查一次）
        if not console_heartbeat("浏览第%d次滑动前" % i):
            return None
        # ★预算用尽≠失败：没滑够就原地续滑，绝不点左上角退出浏览页
        if time.time() >= deadline:
            if attempt >= BROWSE_RETRY_IN_PLACE:
                log_decision("BROWSE", [n], "原地续滑%d次、共滑%d次(浏览%.0fs)仍未见倒计时归零 → 交上层回列表裁决"
                             % (attempt, i - 1, time.time() - t0), "ocr")
                return None
            if _find_banner(timeout=6) is None:
                log_decision("BROWSE", [attempt], "预算用尽且横幅/浮标已不在（可能已归零）→ 交上层回列表裁决")
                return None
            attempt += 1
            deadline = time.time() + budget
            log_decision("BROWSE", [attempt, i], "没滑够(目标%ds，已浏览%.0fs) → 原地第%d次续滑，不返回"
                         % (n, time.time() - t0, attempt), "ocr")
        # ★跳 App 检测：浏览中途会被弹到淘宝，此时所有操作都无效。
        #   正确做法（用户实测流程）：杀掉淘宝 → 回闲鱼 → **继续浏览**，不是返回。
        bid, bname = frontmost()
        if bid and bid != BUNDLE_XIANYU:
            log_decision("BROWSE", [bid, bname],
                         "第%d次滑动前检测到跳到『%s』→ 杀掉它回闲鱼继续浏览" % (i, bname or bid), "sys")
            try:
                mcp_call("kill_app", {"bundle_id": bid})
                time.sleep(2)
            except Exception:
                pass
            mcp_call("launch_app", {"bundle_id": BUNDLE_XIANYU})
            time.sleep(5)
            # 回到闲鱼后继续浏览，倒计时重新开始，重置递降计数
            last_cd = None
            descents = 0
            shot("_back_xy")
            continue
        items, _ = ocr_texts()
        joined = " ".join(text_list(items))
        hint = BROWSE_HINT_RE.search(joined)
        cd = COUNTDOWN_RE.search(joined)
        if hint:
            seen_hint = True
        if cd:
            seen_cd = True
        # 递降计数必须挂在「滑动浏览Ns」浮标上：它才是实时倒计时
        # （15→13→11→…→1）。「N秒钟」多数页面根本没有，只做辅助。
        live = hint or cd
        if live:
            v = int(live.group(1))
            if last_cd is None or v < last_cd:
                descents += 1
            last_cd = v
        cd_show = live.group(1) if live else "消失"
        elapsed = time.time() - t0
        enough = elapsed >= n
        # 「我浏览过」类标记连续出现次数：连续两次读到即可作为完成证据，
        # 不必再凑倒计时递降次数（页面已完成时浮标本就不再变了）
        marker_hit = any(k in joined for k in BROWSE_DONE_MARKERS)
        marker_runs = marker_runs + 1 if marker_hit else 0
        mark_ready = marker_hit and (descents >= CD_DESCENT_MIN or marker_runs >= 2)

        # 完成判定：明确「我浏览过」类标记 + 完成证据 + 时长达标
        if enough and mark_ready:
            log_decision("BROWSE", [], "第%d次滑动后出现「我浏览过」(递降%d次/连续%d次, 浏览%.0fs≥%ds) → 本轮完成"
                         % (i, descents, marker_runs, elapsed, n), "ocr")
            shot("_done")
            return True
        if mark_ready:
            log_decision("BROWSE", [n], "已出现完成标记但只浏览%.0fs(<下限%ds) → 继续轻滑补足"
                         % (elapsed, n), "ocr")
        # 见过倒计时、现在读数消失（归零）：需时长达标 + 末次读数确实接近 0
        if (seen_hint or seen_cd) and live is None and descents >= CD_DESCENT_MIN:
            if not enough:
                log_decision("BROWSE", [last_cd], "倒计时读数消失但只浏览%.0fs(<下限%ds)，末次读数=%s → 继续滑"
                             % (elapsed, n, last_cd), "ocr")
            elif last_cd is not None and last_cd > CD_DONE_MAX:
                # 末次还停在 9、13 这种高位 → 是 OCR 漏读，不是真归零（16:04 实测踩坑）
                log_decision("BROWSE", [last_cd], "读数消失但末次=%s>%d 未真归零 → 判定OCR漏读，继续滑不返回"
                             % (last_cd, CD_DONE_MAX), "ocr")
            else:
                time.sleep(2)
                joined2 = " ".join(text_list(ocr_texts()[0]))
                if COUNTDOWN_RE.search(joined2) is None and BROWSE_HINT_RE.search(joined2) is None:
                    log_decision("BROWSE", [], "第%d次滑动后倒计时归零消失 递降%d次(双确认, 浏览%.0fs) → 本轮完成"
                                 % (i, descents, elapsed), "ocr")
                    shot("_done")
                    return True
                log_decision("BROWSE", [], "倒计时消失是 OCR 漏读，复查还在 → 继续滑", "ocr")
        log_decision("BROWSE", [cd_show], "第%d次滑动，倒计时=%s (递降%d/%d, 已浏览%.0f/%ds, 续滑%d/%d)"
                     % (i, cd_show, descents, CD_DESCENT_MIN, elapsed, n, attempt, BROWSE_RETRY_IN_PLACE), "ocr")
        swipe_up_half()
        time.sleep(2.5)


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
    """领取奖励。优先领「去浏览福利好物」行自己的「领取奖励」（同 y 行配对），
    找不到该行时才退而领列表顶部第一个「领取奖励」。"""
    for _ in range(5):
        items, _ = ocr_texts()
        if not at_task_list(items):
            if not goto_task_list():
                break
            items, _ = ocr_texts()
        # 拉回顶部（完成的任务行会上移到顶部）
        for _ in range(6):
            items, _ = ocr_texts()
            if any(_norm_ws(it.get("text")) == _norm_ws(CLAIM_BUTTON_TEXT)
                   and it.get("y") and it["y"] < 0.6 * screen_wh()[1] for it in items):
                break
            swipe_down_half()
            time.sleep(1.5)
        items, _ = ocr_texts()
        # 当前屏找不到时，向下翻几屏再找（领取按钮也可能在列表下方，
        # 方向按用户实测：往上拉不到就往下 capability）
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
        # 1) 优先：福利好物行同 y 的「领取奖励」
        row = _task_row(items)
        btn = None
        if row and row.get("claim") and row["claim_dy"] < ROW_Y_TOLERANCE:
            btn = row["claim"]
            log_decision("CLAIM", [], "命中目标行「领取奖励」@(%s,%s)"
                         % (btn.get("x"), btn.get("y")), "ocr")
        if not btn:
            # 2) 兜底：列表顶部第一个「领取奖励」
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


def _escape_relaunch():
    """终极逃生：浏览任务跳转到淘宝后，返回 gesture/SoC 全失效。
    杀掉淘宝（真凶）+ 闲鱼，再冷启动闲鱼回首页。"""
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


def back_to_task_list():
    """回到任务列表。第一步必须是「跨 App 检测」：
    浏览任务会跳到淘宝，此时任何返回手势都无效，只能 launch 切回闲鱼。"""
    # 0) 先确认人在闲鱼，不在就切回来（这一步往往就把问题解决）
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
        # 第4次起先试逃生（WebView 弹层吞手势的页面点返回没用）
        if i >= 3 and not _escape_relaunch():
            return False
        act_back("回列表")
        time.sleep(2)
    if at_task_list(ocr_texts()[0]):
        return True
    if _escape_relaunch():
        time.sleep(3)
    return goto_task_list()


# ---------------- 余额 ----------------
def _balance(items):
    joined = " ".join(text_list(items))
    m = re.search(r"(\d{3,7})\s*[|丨]\s*提醒签到", joined)
    if m:
        return int(m.group(1))
    m = re.search(r"闲鱼币[^\d]{0,4}(\d{3,7})", joined)
    if m:
        return int(m.group(1))
    return None


# ---------------- 主流程 ----------------
def do_one_browse_task():
    """做一轮「浏览类」任务（含连锁变体标题）。返回 'done' / 'none' / 'failed'。

    流程：找任务行 → 点去完成 → 滑动浏览到倒计时归零 → 回列表领取。
    返回 'done'=本轮完成；'none'=当前列表无可做的浏览类任务；'failed'=出错。"""
    if not goto_task_list():
        log_decision("TASK", [], "进入任务列表失败", "ocr")
        return "failed"
    row, items = locate_task_row()
    if not row:
        log_decision("TASK", [], "列表无可做的「浏览/逛」类任务", "ocr")
        return "none"
    log_decision("TASK", [],
                 "任务行: '%s' go=%s claim=%s done=%s"
                 % (row["title"].get("text"),
                    ("@(%s,%s)" % (row["go"]["x"], row["go"]["y"])) if row["go"] else "无",
                    ("@(%s,%s)" % (row["claim"]["x"], row["claim"]["y"])) if row["claim"] else "无",
                    ("有" if row.get("done") else "无")), "ocr")
    shot("_row")

    if row.get("done"):
        log_decision("TASK", [], "任务已完成，无需再做", "ocr")
        return "none"
    if not row["go"]:
        if row["claim"] and row["claim_dy"] < ROW_Y_TOLERANCE:
            log_decision("TASK", [], "任务待领取 → 领取", "ocr")
            claim_top()
            return "done"
        log_decision("TASK", [], "任务行无「去完成」按钮，跳过", "ocr")
        return "none"

    b0 = _balance(items)
    log_decision("TASK", [], "点「去完成」进浏览页", "ocr")
    _tap(row["go"]["x"], row["go"]["y"])
    m_banner = _find_banner(timeout=14)
    if m_banner is None:
        log_decision("TASK", [], "无浏览横幅/倒计时（可能已完成待领）→ 回列表裁决", "ocr")
        time.sleep(3)
        if _find_banner(timeout=6) is None:
            if not back_to_task_list():
                return "failed"
            items2 = ocr_texts()[0]
            row2 = _task_row(items2)
            # 严格判定：只有该任务行真的变成「领取奖励」才算有得领
            if row2 and row2.get("claim") and row2["claim_dy"] < ROW_Y_TOLERANCE:
                log_decision("TASK", [], "该行已变「领取奖励」→ 领取", "ocr")
                claim_top()
                b1 = _balance(ocr_texts()[0])
                if b0 and b1:
                    delta = "+%d" % (b1 - b0) if b1 >= b0 else "%d" % (b1 - b0)
                    log_decision("TASK", [], "余额 %s → %s (%s)" % (b0, b1, delta), "ocr")
                return "done"
            log_decision("TASK", [], "回列表后该行无可领奖励 → 本轮未真正完成，安全退出", "ocr")
            return "none"
    shot("_enter")

    r = run_browse_loop()
    if r:
        log_decision("TASK", [], "浏览循环 verdict=True → 回列表领取", "ocr")
    else:
        # 原地续滑耗尽才算未完成；此时仍未点过左上角，回列表只做裁决
        log_decision("TASK", [], "浏览循环 verdict=None（原地续滑已耗尽）→ 回列表确认该行是否变「领取奖励」，"
                                 "未变则下轮重做该浏览任务", "ocr")

    if not back_to_task_list():
        log_decision("TASK", [], "回不了列表", "ocr")
        return "failed"
    claim_top()

    b1 = _balance(ocr_texts()[0])
    if b0 and b1:
        delta = "+%d" % (b1 - b0) if b1 >= b0 else "%d" % (b1 - b0)
        log_decision("TASK", [], "余额 %s → %s (%s)" % (b0, b1, delta), "ocr")
    return "done"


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
    p.add_argument("--host", default="192.168.2.74")
    p.add_argument("--port", default="8090")
    p.add_argument("--shots", default=None)
    p.add_argument("--inspect", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--max-rounds", type=int, default=6,
                   help="最多做几轮（浏览类任务是连锁的，一轮一个任务）")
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
    log_decision("START", [], "任务2 浏览类任务（福利好物/国补商品等） @%s:%s"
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
                         "任务行: '%s' go=%s claim=%s done=%s"
                         % (row["title"].get("text"),
                            ("@(%s,%s)" % (row["go"]["x"], row["go"]["y"])) if row["go"] else "无",
                            ("@(%s,%s)" % (row["claim"]["x"], row["claim"]["y"])) if row["claim"] else "无",
                            ("有" if row.get("done") else "无")), "ocr")
        else:
            log_decision("INSPECT", [], "未找到「浏览/逛」类任务行（今日可能未下发）", "ocr")
        return

    # 已经在浏览页（横幅在）→ 先把这轮做完
    if _find_banner(timeout=5):
        log_decision("MAIN", [], "检测到浏览横幅 → 先完成本轮", "ocr")
        run_browse_loop()
        back_to_task_list()
        claim_top()

    b_start = _balance(ocr_texts()[0])

    # 连锁循环：做完一个浏览类任务，领取后重新扫列表，直到没有可做的
    total = 0
    for rnd in range(1, _ARGS.max_rounds + 1):
        # 控制台心跳：兑现「暂停/继续/停止脚本」（每轮开始前检查一次）
        if not console_heartbeat("第%d轮开始前" % rnd):
            break
        r = do_one_browse_task()
        if r == "none":
            log_decision("MAIN", [], "第%d轮：无可做的浏览类任务，结束" % rnd, "ocr")
            break
        if r == "failed":
            log_decision("MAIN", [], "第%d轮：执行失败，结束" % rnd, "ocr")
            break
        total += 1
        log_decision("MAIN", [], "第%d轮完成（累计%d轮）" % (rnd, total), "ocr")
        time.sleep(2)

    b_end = _balance(ocr_texts()[0])
    if b_start and b_end:
        delta = "+%d" % (b_end - b_start) if b_end >= b_start else "%d" % (b_end - b_start)
        log_decision("DONE", [], "余额 %s → %s (%s)" % (b_start, b_end, delta), "ocr")
    log_decision("DONE", [], "=== 完成，共做 %d 轮 ===" % total, "sys")


if __name__ == "__main__":
    main()
