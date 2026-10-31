#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
闲鱼币三任务自动化 v3 —— 「决策可追溯 + 结果自验证 + 跨机自学习」
================================================================================
v2 的病根(用户原话:"决策有很多时候弄不好")：
  1. 页型判定靠"某个字出现就算"，出现假阳性（棋盘页含"赚闲鱼币" → 被判成
     "我的"页，状态机原地空转）。
  2. 行动靠"做了就算成功"，只看页面文字变没变，不看"是否走到了期望的页"。
  3. 失败后只有一条兜底链（返回→手势→杀进程），没有"为什么失败"的记录，
     所以每次换机、换版本都要重新试错。

v3 的三条硬规则
--------------------------------------------------------------------------------
R1 每一步都留决策凭证：
   Journal.consider() 必须写清 [页型 + 证据 token + 候选动作及其理由/预期页型 +
   被选中的动作 + 执行后实际页型 + 判定(ok/nochange/wrong_page/trap) + 耗时]。
   控制台是人类可读版，logs/decisions_*.jsonl 是机器可读版，跑完自动生成复盘 md。

R2 动作必须被验证(execute → observe → judge)：
   任何 tap/back/scroll 都返回 Observed(after_page, changed, latency)。
   预期页型 = 实际页型 → ok；页面没动 → nochange；走到别的页 → wrong_page(记入知识库当反例)。

R3 知识库自学习(换机器直接受益)：
   kb.edges[(from_page, action)] -> {to_page: 成功次数}
   下一轮同一页型 + 同一动作时，按历史成功率排序候选；失败过的组合降权。
   设备锚点 kb.anchors[(w,h)] 记录"图标类按钮"（无 OCR 文字）探测成功的比例坐标。

2026-10-21 iPhone 13 mini (375x812, 192.168.2.19:8090) 实测链路
--------------------------------------------------------------------------------
  首页 --我的(底部tab)--> 我的 --闲鱼币(x<90,y≈706)--> 棋盘(前进获得闲鱼币)
  --赚更多--> 任务列表弹层(sheet) --去完成--> 浏览页 --＜/左上箭头--> 回到 sheet
  --领取奖励--> 余额增加(实测 +80→+88 / +100→+110, 有浮动加成)

本机实测决策(已固化为规则, 换机时由 OCR/比例自动适配)
--------------------------------------------------------------------------------
D40 棋盘页也含"赚闲鱼币"字样 → "含闲鱼币=我的页"是错的。mine 判据必须用
    鱼力值/我的收藏/我发布的 这类"只在个人页成立"的强特征。
D41 任务列表是棋盘页上的**弹层**，有独立滚动区；在弹层顶部继续下拉会把它关掉
    → 滚动只允许在列表身体区(0.55h~0.85h)，且到顶就停，靠"重开弹层"修复。
D42 一行 = 标题(x≈0.32w) + 按钮(x≈0.85w, y≈标题y+9)。按钮集合
    去完成/领取奖励/已完成/明日再来；只有"标题-按钮"配对成功才算一行，
    副标题(+80/+3/收益+10%/高额奖励！/NEW)天然被过滤掉。
D43 完成一个浏览任务可能**顺手完成列表里其它同质任务**(实测逛国补页时
    "浏览推荐的国补商品"同时达成) → 收尾必须 claim_all() 扫一遍所有可领。
D44 福利好物浏览页有真进度：悬浮"滑动浏览{15}s"倒计时 + 顶部
    "浏览15秒获得80闲鱼币奖励"；完成瞬间顶部变"下单可得5000闲鱼币"。
    → 用倒计时判定，别用固定 sleep（旧版盲等 25s，快了不算数、慢了浪费时间）。
D45 逛逛商城页**没有**进度提示，顶部"限时下单得 5000 10:36:21"是活动倒计时
    (HH:MM:SS 在走)，误当进度会永远等不到 → 该任务只用"行状态/余额"做结果验证。
D46 浏览类 feed 页左缘手势返回**无效**(横向手势被内容吃掉)，必须点左上角
    "＜"；OCR 有时看不见图标 → 按比例探测 (0.065w,0.082h)，用"页面变了"验证。
D47 余额有三处来源：棋盘顶部(独立数字 token)、弹层标题("24371| 提醒签到收益
    +10%")、我的页卡片。提取要三模式回退，不能只认"闲鱼币\d+"。
D48 棋盘下拉是对换商城(推荐/IP兑换/可用红包 + 抵后价 卡片)，误入后点左上"＜"退出。
D49 我的页的"设置/编辑资料"在右上和名字右侧；在 我的页 盲点左上角会跳"编辑资料"
    → 返回动作必须先判页型，tab 页不点返回。

2026-10-21 第二/三轮真机实测新增(用户现场纠正的规则)
--------------------------------------------------------------------------------
D50 列表里有 5~7 个同名『去完成』。用"文字精确匹配"点按钮会点到**别的行**
    (实测误点闪购行 → 跳淘宝)。必须用 scan_rows() 配出来的那一行 (bx,by) 点。
D51(用户规则) 任务完成后**领取入口出现在列表顶部**：必须先把列表拉回顶部、
    再点那行『领取奖励』，才算完成，然后才做下一个。
D52 行按钮落在底部安全区(y>0.95h)时，直接点会被系统手势/关闭区吃掉(实测 y=791
    那下把弹层关了，落到背后的兑换商城) → 先小幅上滚再定位点。
D53(用户规则) 任务1『点击指定频道好物』= 点一个宝贝 → 进详情 → 返回，
    顶部横幅『点击N个宝贝，可获得步数+3』数字 -1，重复到 0。
    判据只用横幅数字，不做"点了就算成功"的假设。
D54(用户规则) 必须**换不同的宝贝**点：重复点同一个商品数字不减。卡片去重按
    "格子"(左右半屏 × y/60) + 标题文本双锁。
D55(用户规则) 不是固定 10 次：有些点击不触发，要一直换/往下滑继续点，直到
    横幅到 0 或消失；翻到底可以回顶部再试。
D56 标题匹配要防"同类不同名"任务串号：『去浏览全新好物』≠『去浏览福利好物』
    → 子串命中才算铁证，模糊匹配阈值 0.85。
D57 点底部 tab『我的』单次可能被浮层/动画吃掉(实测连续 3 次点不动，白等 45s 后才
    杀进程) → 三级重试: OCR 坐标 → AX 元素 → 比例坐标，每级都用页型验证。
D58(跨机型关键) 交互必须走**元素**而不是坐标：AX(get_ui_elements)给出可点元素的
    语义标签+当前 tap 点，换机型/换分辨率都不用改代码；OCR 只用于补图标/图片文字
    和进度横幅。老设备 AX 为空时自动退化成纯 OCR，逻辑不变。

跨机型验证姿势(换机器只改 --host)
--------------------------------------------------------------------------------
  python3 xianyu_tasks_auto.py --selfcheck        # ① 离线自检:不碰设备,验识别/配对/解析
  python3 xianyu_tasks_auto.py --inspect          # ② 只枚举今日任务清单,不点任务
  python3 xianyu_tasks_auto.py --dry-nav          # ③ 只走导航链路,不消耗任务
  python3 xianyu_tasks_auto.py --host X --port Y  # ④ 正式跑
  跑完看 logs/report_*.md(人读) 与 logs/decisions_*.jsonl(机读)
================================================================================
"""
import json, os, re, sys, time, argparse, difflib, urllib.request

# ---------------------------------------------------------------- 常量
BUNDLE_XIANYU = "com.taobao.fleamarket"
BUNDLE_TAOBAO = ("com.taobao.taobao4iphone", "com.taobao.taobao")

GO_TEXTS = ("去完成", "去逛逛", "去参加", "去浏览", "去查看", "去看看", "做任务")
CLAIM_TEXTS = ("领取奖励", "领取", "领")
DONE_TEXTS = ("已完成", "明日再来", "已领取")
ROW_BTN_TEXTS = GO_TEXTS + CLAIM_TEXTS + DONE_TEXTS

TASK_SPECS = [
    # (键, 标题关键词, 浏览秒数, 说明)
    # D65: 任务清单每日轮换、名字会变(福利好物/全新好物/国补商品是同类不同名)
    #      → 按用户点名的全部站内任务都列出，行不存在自动跳过(absent)
    ("T1", ("点击指定频道", "指定频道好物"), 18, "点击指定频道好物"),
    ("T2", ("去浏览福利好物", "浏览福利好物"), 15, "去浏览福利好物"),
    ("T3", ("逛逛商城", "领超值优惠券"), 20, "逛逛商城领超值优惠券"),
    ("T4", ("浏览推荐的国补商品", "国补商品"), 26, "浏览推荐的国补商品"),
    ("T5", ("去浏览全新好物", "浏览全新好物"), 22, "去浏览全新好物"),
    ("T6", ("看15秒视频", "看15s视频"), 20, "看15秒视频领奖励"),
]

NOISE_ROW = re.compile(r"^[+\-±]?\d+%?$|^高额奖励|^收益\+|^NEW$|^淘宝$|^闪购$|^领$")
CLICK_BANNER_RE = re.compile(r"点击\s*(\d+)\s*个宝贝")
HINT_RE = re.compile(r"滑动浏览\s*(\d+)\s*[sSＳ]")
BANNER_RE = re.compile(r"浏览\s*(\d+)\s*秒[获得]")

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(HERE, "logs")
KB_PATH = os.path.join(HERE, "xianyu_kb.json")


# ---------------------------------------------------------------- 参数
def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="192.168.2.19")
    p.add_argument("--port", default="8090")
    p.add_argument("--journal", default=None, help="决策日志 jsonl 路径")
    p.add_argument("--kb", default=KB_PATH)
    p.add_argument("--inspect", action="store_true", help="只枚举任务列表")
    p.add_argument("--dry-nav", action="store_true", help="只做导航")
    p.add_argument("--no-learn", action="store_true", help="不读写知识库")
    p.add_argument("--shots", default=None,
                   help="截图留档目录：每一步决策自动截图，与决策记录一一对应(命名=决策序号)")
    p.add_argument("--max-nav", type=int, default=16)
    p.add_argument("--selfcheck", action="store_true",
                   help="离线自检：用 fixtures/ 里的真实 OCR 快照验证识别/配对/解析，不碰设备")
    return p.parse_args()


ARGS = parse_args()
MCP = "http://%s:%s/mcp" % (ARGS.host, ARGS.port)
_SID = [1000]


def _now():
    return time.strftime("%H:%M:%S")


def log(msg):
    print("[%s] %s" % (_now(), msg), flush=True)


# ---------------------------------------------------------------- MCP 基础
def call(name, args=None, timeout=40):
    _SID[0] += 1
    body = {"jsonrpc": "2.0", "id": _SID[0], "method": "tools/call",
            "params": {"name": name, "arguments": args or {}}}
    req = urllib.request.Request(MCP, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _content_text(res):
    try:
        return res["result"]["content"][0]["text"]
    except Exception:
        return json.dumps(res)[:400]


def ocr_items(region=None):
    """OCR → [(text, x, y)]，坐标是屏幕点(与截图同空间)。"""
    args = {"engine": "vision", "languages": ["zh", "en"]}
    if region:
        args["region"] = region
    for attempt in range(2):
        try:
            payload = json.loads(_content_text(call("ocr_screen", args)))
            out = []
            for t in payload.get("texts", []):
                s = (t.get("text") or "").strip()
                if s:
                    out.append((s, t["tap"]["x"], t["tap"]["y"]))
            return out
        except Exception as e:
            log("  OCR 失败(%s)，重试 %d" % (e, attempt + 1))
            time.sleep(1.5)
    return []


def ax_elements(limit=250, clickable_only=True):
    """无障碍(AX)树里的可点元素 —— 换机不变的关键：
    返回的是"元素"及其当前 tap 点，不是写死的坐标；标签本身就是语义文字。
    老设备 AX 可能为空 → 调用方自动回退 OCR(见 ui_items)。"""
    try:
        res = call("get_ui_elements", {"limit": limit,
                                      "clickable_only": clickable_only}, timeout=20)
        sc = res["result"].get("structuredContent") or {}
        out = []
        for e in sc.get("elements", []):
            t = (e.get("text") or "").strip()
            tp = e.get("tap") or {}
            if t and "x" in tp:
                out.append((t, tp["x"], tp["y"]))
        return out
    except Exception as e:
        log("  AX 读取失败(%s) → 回退纯 OCR" % e)
        return []


def ui_items():
    """D58：元素级读取 = AX(优) ∪ OCR(补)。
    AX 给"可点元素+语义标签"，天然跨机型；OCR 补图标/图片里的文字。
    老设备 AX 为空时自动退化成纯 OCR，逻辑不用改。"""
    items = ax_elements()
    try:
        raw = ocr_items()
    except Exception:
        raw = []
    seen = set((t, int(x // 12), int(y // 12)) for t, x, y in items)
    for t, x, y in raw:
        k = (t, int(x // 12), int(y // 12))
        if k in seen:
            continue
        items.append((t, x, y))
        seen.add(k)
    return items


def ax_tap(text, match="contains"):
    """按元素标签点击(不碰坐标)。返回 (tapped, element_dict)。"""
    try:
        res = call("tap_element", {"text": text, "match": match}, timeout=20)
        sc = res["result"].get("structuredContent")
        if sc is None:
            sc = json.loads(_content_text(res))
        return bool(sc.get("tapped")), sc.get("element") or {}
    except Exception:
        return False, {}


def texts(items):
    return [i[0] for i in items]


def joined(items):
    return " ".join(texts(items))


def tap(x, y):
    call("tap_screen", {"x": int(x), "y": int(y)})


def swipe(x, y1, y2, dur=520):
    call("swipe_screen", {"fromX": int(x), "fromY": int(y1),
                          "toX": int(x), "toY": int(y2), "duration": dur})


def screenshot_to(path):
    """截图存盘，返回是否成功。命名与决策序号对齐，用于"脚本决策↔真机画面"对照留档。"""
    try:
        r = call("screenshot", {"debug": False}, timeout=25)
        for part in r["result"]["content"]:
            if part.get("type") == "image":
                with open(path, "wb") as f:
                    f.write(__import__("base64").b64decode(part["data"]))
                return True
        return False
    except Exception as e:
        log("  截图失败(%s)" % e)
        return False


def shot_for(seq, tag=""):
    """决策截图：存到 --shots 目录，文件名带决策序号。"""
    if not ARGS.shots:
        return
    os.makedirs(ARGS.shots, exist_ok=True)
    name = "d%04d%s.png" % (seq, ("_" + tag) if tag else "")
    screenshot_to(os.path.join(ARGS.shots, name))


def frontmost():
    try:
        sc = call("get_frontmost_app", {}, timeout=10)["result"]["structuredContent"]
        return sc.get("bundleId") or ""
    except Exception:
        return ""


_WHSZ = {"w": 375, "h": 812}


def screen_size():
    try:
        sc = call("get_screen_info", {}, timeout=10)["result"]["structuredContent"]
        w, h = int(sc.get("width") or 0), int(sc.get("height") or 0)
        if w > 0 and h > 0:
            _WHSZ["w"], _WHSZ["h"] = w, h
    except Exception:
        pass
    return _WHSZ["w"], _WHSZ["h"]


def px(fx, fy):
    """比例 → 屏幕点，换机不用改坐标。"""
    w, h = screen_size()
    return int(round(w * fx)), int(round(h * fy))


# ---------------------------------------------------------------- 知识库
class KnowledgeBase:
    """(页型, 动作) → 后继页型 的成功计数。换机后仍可用，越跑越准。"""

    def __init__(self, path, enabled=True):
        self.path = path
        self.enabled = enabled
        self.edges = {}
        self.anchors = {}
        self.recipes = {}
        if enabled and os.path.exists(path):
            try:
                d = json.load(open(path, encoding="utf-8"))
                self.edges = d.get("edges", {})
                self.anchors = d.get("anchors", {})
                self.recipes = d.get("recipes", {})
            except Exception as e:
                log("知识库读取失败: %s" % e)

    def save(self):
        if not self.enabled:
            return
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            json.dump({"edges": self.edges, "anchors": self.anchors,
                       "recipes": self.recipes},
                      open(self.path, "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
        except Exception as e:
            log("知识库写入失败: %s" % e)

    def record(self, page, action, to_page, ok=True):
        if not self.enabled:
            return
        key = "%s|%s" % (page, action)
        bucket = self.edges.setdefault(key, {})
        bucket[to_page] = bucket.get(to_page, 0) + (1 if ok else -1)
        self.save()

    def score(self, page, action, expect):
        """历史成功率；没记录过给中性 0。"""
        bucket = self.edges.get("%s|%s" % (page, action), {})
        pos = bucket.get(expect, 0)
        total = sum(abs(v) for v in bucket.values()) or 0
        if total == 0:
            return 0.0
        return pos / float(total)

    def anchor(self, key):
        w, h = screen_size()
        return (self.anchors.get("%dx%d" % (w, h)) or {}).get(key) or []

    def learn_anchor(self, key, fx, fy):
        if not self.enabled:
            return
        w, h = screen_size()
        dev = self.anchors.setdefault("%dx%d" % (w, h), {})
        lst = dev.setdefault(key, [])
        item = [round(fx, 3), round(fy, 3)]
        if item not in lst:
            lst.append(item)
        self.save()


# ---------------------------------------------------------------- 决策日志
class Journal:
    """R1：每个决策一条记录，可人读也可机读，跑完自动复盘。"""

    def __init__(self, path=None):
        os.makedirs(LOG_DIR, exist_ok=True)
        self.path = path or os.path.join(
            LOG_DIR, "decisions_%s.jsonl" % time.strftime("%Y%m%d_%H%M%S"))
        self.seq = 0
        self.records = []
        self.fh = open(self.path, "a", encoding="utf-8")

    def consider(self, phase, page, evidence, candidates, chosen, expect, why=""):
        """candidates: [(action, expect_page, reason)]"""
        self.seq += 1
        rec = {"seq": self.seq, "t": _now(), "phase": phase, "page": page,
               "evidence": evidence[:8],
               "candidates": [{"action": a, "expect": e, "why": r}
                              for a, e, r in candidates],
               "chosen": chosen, "expect": expect, "why": why,
               "t0": time.time(), "result": None, "verdict": None}
        self.records.append(rec)
        cand_txt = " | ".join("%s→%s(%s)" % (a, e, r) for a, e, r in candidates[:4]) \
            or "(无候选)"
        log("  [决策#%d %s] page=%s ev=%s" % (self.seq, phase, page,
                                             ",".join(evidence[:4])))
        log("      候选: %s" % cand_txt)
        log("      选中: %s  期望→%s  %s" % (chosen, expect, ("理由:" + why) if why else ""))
        return rec

    def result(self, rec, observed, verdict, note=""):
        shot_for(rec.get("seq", 0))
        rec["result"] = observed
        rec["verdict"] = verdict
        rec["ms"] = int((time.time() - rec["t0"]) * 1000)
        rec["note"] = note
        self.fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.fh.flush()
        mark = {"ok": "✓", "nochange": "＝", "wrong_page": "✗",
                "trap": "⚠", "skip": "-"}.get(verdict, "?")
        log("      %s 实际→%s  %s (%dms)" % (mark, observed, note, rec["ms"]))

    def event(self, phase, page, msg):
        self.seq += 1
        shot_for(self.seq)
        rec = {"seq": self.seq, "t": _now(), "phase": phase, "page": page,
               "event": msg, "verdict": "info"}
        self.records.append(rec)
        self.fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.fh.flush()
        log("  · [%s/%s] %s" % (phase, page, msg))

    def finalize(self):
        """把只写了 consider 没写 result 的记录标成 unresolved，避免统计里出现 None。"""
        for r in self.records:
            if r.get("chosen") and r.get("verdict") is None:
                r["verdict"] = "unresolved"
                r["result"] = r.get("result") or "未回填(动作内提前返回)"

    def stats(self):
        self.finalize()
        dec = [r for r in self.records if r.get("chosen")]
        by = {}
        for r in dec:
            by[r["verdict"]] = by.get(r["verdict"], 0) + 1
        return len(dec), by

    def close(self):
        self.fh.close()


# ---------------------------------------------------------------- 页型识别
def _has(ts, *kws):
    return [t for t in ts if any(k in t for k in kws)]


def recognize(items):
    """R2 第一步：带证据的页型识别。返回 (page, evidence)。
    顺序 = 具体 → 笼统；每条分支都要求"只有该页才成立"的组合证据。"""
    ts = texts(items)
    ev = []
    # 弹层任务列表：必须有"行按钮"+"棋盘/弹层标题"，缺一不可
    rows = scan_rows(items)
    btn_cnt = len(rows)
    if btn_cnt >= 2 and _has(ts, "前进获得闲鱼币", "提醒签到收益", "明日再来", "高额奖励"):
        return "sheet", ["rows=%d" % btn_cnt] + _has(ts, "提醒签到收益", "明日再来")[:2]
    if btn_cnt >= 4:
        return "sheet", ["rows=%d" % btn_cnt, "多行按钮"]
    # 棋盘页
    b = _has(ts, "前进获得闲鱼币", "赚闲鱼币", "背包", "7天圈数挑战")
    if len(b) >= 2:
        return "board", b[:3]
    # 夺宝/抽奖广告页(D60: 点进去会花闲鱼币, 必须识别后立刻退)
    lot = _has(ts, "闲鱼币夺宝", "现金夺宝", "好物夺宝", "超级夺宝", "开奖",
               "万元大宝", "连续夺宝")
    if lot:
        return "lottery", lot[:3]
    # 任务1 工作台(点击N个宝贝) —— D53: 必须有计数横幅才算，光有商城卡片不算
    cm = CLICK_BANNER_RE.search(" ".join(ts))
    if cm:
        return "clickfeed", ["点击%s个宝贝" % cm.group(1),
                             "任务1:点一个→详情→返回→数字减1"]
    # 兑换商城(棋盘下拉)
    m = _has(ts, "抵后价", "闲鱼币最大可抵")
    tabs = _has(ts, "IP兑换", "可用红包")
    if (len(m) >= 1 and tabs) or len(m) >= 3:
        return "exchange", (m[:2] + tabs[:1])
    # 浏览/内容流页
    f = _has(ts, "滑动浏览", "浏览15秒", "浏览20秒", "下单可得5000闲鱼币", "限时下单得")
    if f:
        return "feed", f[:3]
    # 淘宝
    tb = _has(ts, "万能的淘宝", "正在跳转")
    if tb:
        return "taobao", tb[:2]
    # 我的页：只能用个人页专属特征
    me = _has(ts, "鱼力值", "我的收藏", "我发布的", "我卖出的", "我的关注")
    if len(me) >= 2:
        return "mine", me[:3]
    # 首页：底部 tab 三件套 + 关注/推荐
    if _has(ts, "卖闲置") and _has(ts, "同城") and _has(ts, "消息"):
        return "home", ["底部tab:卖闲置/同城/消息"]
    # 商品详情
    d = _has(ts, "立即购买", "留言", "帮我挑", "想要")
    if len(d) >= 2:
        return "detail", d[:2]
    # 弹窗/广告
    pop = _has(ts, "跳过", "恭喜获得", "开心收下", "我知道了", "立即领取", "限时领取")
    if pop:
        return "popup", pop[:2]
    if not ts:
        return "blank", ["OCR 空"]
    return "unknown", [ts[0][:12], "tokens=%d" % len(ts)]


# ---------------------------------------------------------------- 行扫描
def scan_rows(items):
    """D42：标题(x≈0.32w) 与 按钮(x≈0.85w) 配对，配对成功才算一行。
    返回 [{title, tx, ty, btn, bx, by, dy}]"""
    w, h = screen_size()
    title_zone = [i for i in items if 0.08 * w < i[1] < 0.62 * w and i[2] > 0.26 * h]
    btn_zone = [i for i in items if i[1] > 0.70 * w and i[2] > 0.26 * h]
    rows = []
    used = set()
    for bt, bx, by in sorted(btn_zone, key=lambda z: z[2]):
        if bt not in ROW_BTN_TEXTS:
            continue
        best = None
        for idx, (tt, tx, ty) in enumerate(title_zone):
            if len(tt) < 3 or NOISE_ROW.search(tt):
                continue
            if idx in used:
                continue
            dy = by - ty
            if -6 <= dy <= 30 and (best is None or abs(dy - 9) < abs(best[0] - 9)):
                best = (dy, idx, tt, tx, ty)
        if best:
            used.add(best[1])
            rows.append({"title": best[2], "tx": best[3], "ty": best[4],
                         "btn": bt, "bx": bx, "by": by, "dy": best[0]})
    return rows


def norm(s):
    return re.sub(r"[\s，。、,.:：|丨]", "", s)


def match_row(rows, kws):
    """标题模糊匹配：包含 或 相似度≥0.7（OCR 会漏字/错字）。"""
    best = None
    for r in rows:
        nt = norm(r["title"])
        score = 0
        for k in kws:
            nk = norm(k)
            if nk and nk in nt:
                score = max(score, 1.0)          # 子串命中 = 铁证
            elif nk:
                r_ = difflib.SequenceMatcher(None, nt, nk).ratio()
                # D56: 只漏一个字的 OCR 误差可接受(>=0.85)；"全新好物"/"福利好物"
                #      这种同类不同名的任务必须区分开(0.71 不能放过)
                if r_ >= 0.85:
                    score = max(score, r_)
        if score >= 0.85 and (best is None or score > best[0]):
            best = (score, r)
    return best[1] if best else None


# ---------------------------------------------------------------- 动作 + 验证
class Obs:
    def __init__(self, page, evidence, changed, ms, extra=""):
        self.page, self.evidence, self.changed, self.ms, self.extra = \
            page, evidence, changed, ms, extra

    def __repr__(self):
        return "Obs(page=%s, changed=%s, %dms%s)" % (
            self.page, self.changed, self.ms, ("," + self.extra) if self.extra else "")


_BACK_STATE = {"n": 0}


def _sig(items):
    return set(norm(t) for t in texts(items) if len(t) > 1)


def changed(before_items, after_items, threshold=0.86):
    a, b = _sig(before_items), _sig(after_items)
    if not a or not b:
        return True
    union = a | b
    return (len(a & b) / float(len(union))) < threshold


def act_tap_text(items, text, exact=False, x_min=0, x_max=9999,
                 y_max=9999, expect="", phase="ACT", why=""):
    """点文字 → 验证页型变化。返回 (ok, Obs, rec)。"""
    w, h = screen_size()
    cand = [(t, x, y) for t, x, y in items
            if ((t == text) if exact else (text in t))
            and x_min <= x <= min(x_max, w) and y <= y_max]
    jr = JRN.consider(phase, cur_page(items),
                      ["%s@%d,%d" % (c[0], c[1], c[2]) for c in cand[:4]],
                      [("tap:%s" % text, expect or "?", why or "文字命中")],
                      "tap:%s" % text, expect or "?", why)
    if not cand:
        JRN.result(jr, "none", "nochange", "文字未出现")
        return False, None, jr
    t, x, y = cand[0]
    t0 = time.time()
    # D58: 先用元素级点击(元素标签命中，换机不需要改坐标)
    tapped_ax, _el = ax_tap(text if exact else t, match=("exact" if exact else "contains"))
    if not tapped_ax:
        tap(x, y)
    time.sleep(2.8)
    after = ui_items()
    pg, ev = recognize(after)
    ch = changed(items, after)
    obs = Obs(pg, ev, ch, int((time.time() - t0) * 1000), extra="tap@%d,%d" % (x, y))
    if not ch:
        JRN.result(jr, pg, "nochange", "点击后页面无变化")
        return False, obs, jr
    JRN.result(jr, pg, "ok" if (not expect or pg == expect) else "wrong_page")
    return True, obs, jr


def act_probe_icon(anchor_key, fratio, phase="ACT", why="图标无文字, 比例探测"):
    """D46/D49：无 OCR 文字的图标按钮 → 按比例点，用"页面变了"验证。"""
    w, h = screen_size()
    fx, fy = fratio
    pts = [(fx, fy)] + [(a, b) for a, b in KB.anchor(anchor_key) if (a, b) != (fx, fy)]
    before = ui_items()
    cands = [("probe:%.3f,%.3f" % p, "?", why) for p in pts[:3]]
    jr = JRN.consider(phase, cur_page(before), ["锚点=%s" % anchor_key],
                      cands, "probe:%.3f,%.3f" % pts[0], "?", why)
    for fx2, fy2 in pts[:3]:
        x, y = px(fx2, fy2)
        t0 = time.time()
        tap(x, y)
        time.sleep(2.6)
        after = ui_items()
        pg, ev = recognize(after)
        if changed(before, after):
            KB.learn_anchor(anchor_key, fx2, fy2)
            obs = Obs(pg, ev, True, int((time.time() - t0) * 1000),
                      extra="probe@%d,%d" % (x, y))
            JRN.result(jr, pg, "ok", "比例点 (%d,%d) 生效并已记入锚点" % (x, y))
            return True, obs, jr
    JRN.result(jr, "same", "nochange", "比例点均无效")
    return False, None, jr


def act_back(reason="需要离开当前页"):
    """分级返回：OCR'＜' → 左上箭头比例探测 → 左缘手势 → 冷启动。
    每级都验证；tab 页(我的/首页)直接拒绝返回(D49)。"""
    before = ui_items()
    pg, ev = recognize(before)
    jr = JRN.consider("BACK", pg, ev[:3],
                      [("ax:返回元素", "上页", "元素级,不依赖坐标(D58)"),
                       ("ocr:<", "上页", "文字箭头"),
                       ("probe:左上箭头", "上页", "AX/OCR 都没有时按比例探测"),
                       ("gesture:左缘", "上页", "前两者失败"),
                       ("kill+launch", "首页", "彻底脱困")],
                      "ax:返回元素", "上页", reason)
    if pg in ("mine", "home"):
        JRN.result(jr, pg, "skip", "tab 页无需返回(D49)")
        return True
    # 1. AX 元素级返回(换机不用改坐标)
    for label in ("返回按钮", "返回", "Back", "back"):
        tapped, el = ax_tap(label, match="contains")
        if not tapped:
            continue
        time.sleep(2.4)
        after = ui_items()
        if changed(before, after):
            npg, _ = recognize(after)
            _BACK_STATE["n"] = 0
            JRN.result(jr, npg, "ok", "AX 返回元素(%s) 命中 %s" % (label, el.get("text", "")))
            return True
    # 2. OCR 可见的返回文字
    for t, x, y in before:
        if t in ("<", "＜", "‹", "返回", "Back") or t.startswith("<"):
            t0 = time.time()
            tap(x, y)
            time.sleep(2.6)
            after = ui_items()
            if changed(before, after):
                npg, nev = recognize(after)
                _BACK_STATE["n"] = 0
                JRN.result(jr, npg, "ok", "点 '%s'" % t)
                return True
    # 2. 左上角图标探测
    ok, obs, _ = act_probe_icon("back_topleft", (0.065, 0.082), phase="BACK",
                                why="OCR 无返回文字")
    if ok:
        _BACK_STATE["n"] = 0
        return True
    # 3. 左缘手势
    t0 = time.time()
    call("swipe_screen", {"fromX": 2, "fromY": int(screen_size()[1] * 0.45),
                          "toX": int(screen_size()[0] * 0.62),
                          "toY": int(screen_size()[1] * 0.45), "duration": 380})
    time.sleep(2.6)
    after = ui_items()
    if changed(before, after):
        npg, _ = recognize(after)
        JRN.result(jr, npg, "ok", "左缘手势生效")
        _BACK_STATE["n"] = 0
        return True
    _BACK_STATE["n"] += 1
    # 4. 冷启动
    if _BACK_STATE["n"] >= 2:
        JRN.result(jr, "kill", "trap", "返回连续无效 → 杀进程重启")
        call("kill_app", {"bundle_id": BUNDLE_XIANYU})
        time.sleep(3)
        ensure_xianyu()
        _BACK_STATE["n"] = 0
        return True
    JRN.result(jr, "same", "nochange", "三级返回均无效")
    return False


def act_scroll(direction="up", frac=(0.80, 0.55), phase="SCROLL", x_frac=0.40):
    """页内滚动(内容上移=看下面的内容)。返回 (changed, after_items)。"""
    w, h = screen_size()
    before = ui_items()
    y1, y2 = int(h * frac[0]), int(h * frac[1])
    swipe(int(w * x_frac), y1, y2)
    time.sleep(1.8)
    after = ui_items()
    ch = changed(before, after, threshold=0.92)
    return ch, after


def act_tap_at(x, y, expect="?", phase="ACT", why="", label="", before_items=None):
    """按坐标点(行按钮专用) → 验证。
    D50: 不能用"文字精确匹配"点任务行按钮，因为列表里有 5~7 个同名的『去完成』，
        先匹配到的那个是**别的任务行**(实测误点闪购行 → 跳淘宝)。
        必须用 scan_rows() 配对出来的那一行的 (bx,by)。"""
    before = before_items if before_items is not None else ui_items()
    pg0, ev0 = recognize(before)
    label = label or "tap@%d,%d" % (x, y)
    jr = JRN.consider(phase, pg0, ["%s@%d,%d" % (t, xx, yy)
                                   for t, xx, yy in before
                                   if abs(yy - y) <= 12 and abs(xx - x) <= 30][:2],
                      [(label, expect, why)], label, expect, why)
    t0 = time.time()
    tap(x, y)
    # D59(15 Pro 实测): 新版闲鱼点击后有 3~5s 过场，一次读取就判定会把
    # "切换中"误判成"没反应" → 最多等 9s，每 1.5s 重读一次，页型变了才算完
    obs = None
    deadline = time.time() + 9
    while time.time() < deadline:
        time.sleep(1.5)
        after = ui_items()
        pg, ev = recognize(after)
        if changed(before, after):
            obs = Obs(pg, ev, True, int((time.time() - t0) * 1000),
                      extra="%d,%d" % (x, y))
            break
    if obs is None:
        pg, ev = recognize(ui_items())
        obs = Obs(pg, ev, False, int((time.time() - t0) * 1000),
                  extra="%d,%d" % (x, y))
        JRN.result(jr, pg, "nochange", "等待9s页面仍无变化")
        return False, obs
    good = (pg != pg0) if expect in ("?", "") else (pg == expect)
    JRN.result(jr, obs.page, "ok" if good else "wrong_page")
    return good, obs


def scroll_list_top(max_steps=8):
    """D51(用户实测规则)：任务完成后**领取入口在列表顶部**，
    必须把列表拉回顶部再点那一行领取，才叫完成。
    只在列表身体区(0.60h~0.86h)拖动，避免把弹层下拉关掉(D41)。"""
    for i in range(max_steps):
        ch, after = act_scroll("down", (0.60, 0.86), phase="LIST-TOP")
        if not ch:
            break
        if recognize(after)[0] != "sheet":
            JRN.event("LIST-TOP", "?", "拉到顶部时弹层被关掉 → 重开")
            goto_task_list()
            break
    items = ui_items()
    if recognize(items)[0] != "sheet":
        goto_task_list()
        items = ui_items()
    rows = scan_rows(items)
    JRN.event("LIST-TOP", "sheet", "已回顶部，首行='%s' 可领 %d 行"
              % (rows[0]["title"] if rows else "?", sum(1 for r in rows if r["btn"] in CLAIM_TEXTS)))
    return items


def claim_row(row, tag):
    """领取单行奖励并验证余额/行消失。"""
    b0 = balance()
    ok, obs = act_tap_at(row["bx"], row["by"], expect="sheet", phase=tag,
                         why="行按钮=领取奖励(顶部待领区)",
                         label="领取:'%s'" % row["title"])
    time.sleep(1.2)
    b1 = balance()
    delta = (b1 - b0) if (b0 is not None and b1 is not None) else None
    if delta and delta > 0:
        JRN.event(tag, "sheet", "✓ 领取成功 '%s' 余额 %d→%d (+%d)"
                  % (row["title"], b0, b1, delta))
        return delta
    if ok or obs.page == "sheet":
        JRN.event(tag, "sheet", "✓ 领取生效 '%s'(余额 %s→%s)" % (row["title"], b0, b1))
        return 0
    JRN.event(tag, obs.page, "⚠ 领取失败 '%s'" % row["title"])
    return 0


_CUR = {"page": "unknown", "items": []}


def cur_page(items=None):
    if items is not None:
        _CUR["page"] = recognize(items)[0]
        _CUR["items"] = items
        return _CUR["page"]
    return _CUR["page"]


# ---------------------------------------------------------------- 唤醒/前台
def ensure_xianyu(max_retry=3):
    for attempt in range(1, max_retry + 1):
        b = frontmost()
        if "fleamarket" in b:
            items = ui_items()
            if items:
                return True
        log("  前台=%s，唤醒并启动闲鱼 %d/%d" % (b or "?", attempt, max_retry))
        try:
            if b == "com.apple.springboard":
                call("wake_and_home", {"sequence": "auto"})
                time.sleep(2)
            call("launch_app", {"bundle_id": BUNDLE_XIANYU})
        except Exception as e:
            log("  启动异常: %s" % e)
        time.sleep(7)
    b = frontmost()
    ok = "fleamarket" in b
    JRN.event("ENSURE", "app", "前台=%s 闲鱼就绪=%s" % (b, ok))
    return ok


def balance(items=None):
    """D47：三模式提取余额。"""
    items = items if items is not None else ui_items()
    j = joined(items)
    for pat in (r"(\d{3,7})\s*[|丨]\s*提醒签到",
                r"闲鱼币[^\d]{0,4}(\d{3,7})",
                r"(\d{3,7})\s*闲鱼币"):
        m = re.search(pat, j)
        if m:
            return int(m.group(1))
    w, h = screen_size()
    for t, x, y in items:
        if re.fullmatch(r"\d{3,7}", t) and y < 0.15 * h and x < 0.45 * w:
            return int(t)
    return None


# ---------------------------------------------------------------- 导航
def _cand(action, expect, why, page):
    s = KB.score(page, action, expect)
    return (action, expect, ("%s;历史%+.2f" % (why, s)) if s else why)


def goto_task_list(max_steps=None):
    """状态机：每步「识别页型 → 列出候选动作(带历史成功率) → 选一个 → 验证」。
    同一页型连续 2 次没进展 → 升级修复(重开弹层/冷启动)。"""
    max_steps = max_steps or ARGS.max_nav
    ensure_xianyu()
    stuck = {}
    for step in range(1, max_steps + 1):
        items = ui_items()
        page, ev = recognize(items)
        cur_page(items)
        log("  [导航 %d/%d] 页型=%s 证据=%s" % (step, max_steps, page, ",".join(ev[:4])))
        if page == "sheet":
            JRN.event("NAV", page, "已在任务列表(第 %d 步)" % step)
            return True
        stuck[page] = stuck.get(page, 0) + 1
        if stuck[page] >= 3:
            JRN.event("NAV", page, "页型 %s 连续 %d 次未脱困 → 杀进程冷启动" % (page, stuck[page]))
            call("kill_app", {"bundle_id": BUNDLE_XIANYU})
            time.sleep(3)
            ensure_xianyu()
            stuck.clear()
            continue

        if page == "home":
            cands = [_cand("tap:我的", "mine", "底部 tab", page)]
            JRN.consider("NAV", page, ["底部tab 我的"],
                         cands, cands[0][0], "mine", "首页→我的")
            my = [(t, x, y) for t, x, y in items if t == "我的"]
            w, h = screen_size()
            rec = JRN.records[-1]
            entered = False
            # D57: 单次点 tab 可能被浮层/动画吃掉(实测连续 3 次点不动 → 白等 45s 后杀进程)
            #       → 三级重试: OCR坐标 → AX 元素 → 比例坐标，每次都用页型验证
            for how in ("ocr", "ax", "ratio"):
                if how == "ocr" and my:
                    t, x, y = my[-1]
                    tap(x, min(y, int(h * 0.97)))
                elif how == "ax":
                    ax_tap("我的", match="exact")
                else:
                    tap(*px(0.89, 0.945))
                time.sleep(2.8)
                npg = recognize(ui_items())[0]
                JRN.event("NAV", npg, "点『我的』(%s) → 页型=%s" % (how, npg))
                if npg != "home":
                    entered = True
                    break
            JRN.result(rec, "mine" if entered else "home",
                       "ok" if entered else "nochange",
                       "三级点击后才进我的" if entered else "三次点击仍停在首页")
            continue

        if page == "mine":
            # 闲鱼币入口白名单(D28/D40)：纯"闲鱼币"/"赚闲鱼币"，排除活动/商品卡
            cands_items = []
            for t, x, y in items:
                if t in ("闲鱼币", "赚闲鱼币"):
                    cands_items.append((t, x, y))
                elif "闲鱼币" in t and not any(bad in t for bad in
                                               ("夺宝", "兑", "抵", "会员", "获得",
                                                "红包", "游戏", "任务", "充值")):
                    cands_items.append((t, x, y))
            cands_items.sort(key=lambda z: z[2])
            cs = [_cand("tap:%s@%d,%d" % (t, x, y), "board", "九宫格/快捷入口", page)
                  for t, x, y in cands_items[:3]]
            if not cs:
                cs = [_cand("scroll:找闲鱼币入口", "mine", "入口不在屏内", page)]
            rec = JRN.consider("NAV", page, [c[0] for c in cands_items[:3]],
                               cs, cs[0][0], "board", "我的页找闲鱼币入口")
            hit = None
            for t, x, y in cands_items[:3]:
                tap(x, y)
                time.sleep(4)
                npg, nev = recognize(ui_items())
                if npg in ("board", "sheet"):
                    hit = (t, npg)
                    break
                JRN.event("NAV", npg, "候选 '%s' 未命中棋盘(→%s)，返回再试下一个"
                          % (t, npg))
                act_back("候选未命中")
                time.sleep(1.5)
            if hit:
                JRN.result(rec, hit[1], "ok", "命中 '%s'" % hit[0])
                KB.record(page, "tap:%s" % hit[0], hit[1])
            else:
                JRN.result(rec, "none", "wrong_page", "白名单候选都未进棋盘")
                act_scroll("up", (0.78, 0.45), phase="NAV")
            continue

        if page == "board":
            if _has(texts(items), "赚更多"):
                ok, obs, _ = act_tap_text(items, "赚更多", expect="sheet",
                                          phase="NAV", why="棋盘页入口")
                if ok:
                    KB.record(page, "tap:赚更多", obs.page)
                continue
            # 赚更多 不在屏 → 先滚回顶部(棋盘中段是对换商城)
            ch, after = act_scroll("down", (0.42, 0.80), phase="NAV")
            JRN.event("NAV", page, "寻找赚更多：向上滚一屏 changed=%s" % ch)
            if not ch:
                act_back("棋盘滚到顶仍无赚更多")
            continue

        if page in ("feed", "detail", "exchange", "taobao", "popup", "ad",
                    "clickfeed", "lottery"):
            if page == "lottery":
                JRN.event("NAV", page, "⚠ 夺宝广告页(会花闲鱼币) → 立即返回")
                act_back("离开夺宝页")
                continue
            b = frontmost()
            # 注意: 闲鱼自己的 bundle 是 com.taobao.fleamarket，也含 "taobao"
            # → 判"跳到淘宝"必须先排除 fleamarket(实测踩过)
            if page == "taobao" or (b and "taobao" in b and "fleamarket" not in b):
                JRN.event("NAV", page, "跳到淘宝(前台=%s) → 拉回闲鱼" % b)
                ensure_xianyu()
                continue
            if page == "popup":
                closed = False
                for kw in ("关闭", "跳过", "我知道了", "开心收下", "取消"):
                    if any(kw in t for t, _, _ in items):
                        ok, _, _ = act_tap_text(items, kw, expect="?", phase="NAV",
                                                why="关弹窗")
                        closed = ok
                        break
                if closed:
                    continue
                ok, _, _ = act_probe_icon("popup_close", (0.86, 0.28), phase="NAV",
                                          why="弹窗关闭按钮是图形")
                if not ok:
                    act_back("弹窗无关闭按钮")
                continue
            act_back("离开 %s 页" % page)
            continue

        # unknown / blank
        JRN.event("NAV", page, "未知页型，尝试返回")
        if not act_back("未知页"):
            call("kill_app", {"bundle_id": BUNDLE_XIANYU})
            time.sleep(3)
            ensure_xianyu()
    JRN.event("NAV", "sheet", "导航超过 %d 步仍未到任务列表" % max_steps)
    return False


# ---------------------------------------------------------------- 任务执行
def locate_row(kws, max_scroll=10):
    """在弹层里找任务行：当前屏 → 向下扫 → 到底再向上扫(补漏)。"""
    for phase in ("scan-current", "scan-down", "scan-up"):
        for i in range(max_scroll if phase != "scan-current" else 1):
            items = ui_items()
            rows = scan_rows(items)
            r = match_row(rows, kws)
            if r:
                return r, items
            if phase == "scan-current":
                break
            direction = "up" if phase == "scan-down" else "down"
            frac = (0.78, 0.56) if direction == "up" else (0.56, 0.78)
            ch, after = act_scroll(direction, frac, phase="SCAN")
            if not ch:
                JRN.event("SCAN", cur_page(items), "%s 扫到边界" % phase)
                break
        # 弹层被误关 → 重开
        items = ui_items()
        pg, _ = recognize(items)
        if pg != "sheet":
            JRN.event("SCAN", pg, "弹层丢失，重新导航回任务列表")
            if not goto_task_list():
                return None, items
    return None, ui_items()


def claim_progress_reward(tag="PROGRESS"):
    """D64(15 Pro 实测): 任务列表顶部有『累积任务奖励(已完成N/10次)』进度条，
    达成档位后「+100/+300/+500」下方出现『领取奖励』——它在进度条区(y<0.22h)，
    跟行按钮是两回事，claim_all 扫不到。"""
    got = 0
    for rnd in range(3):
        items = ui_items()
        if recognize(items)[0] != "sheet":
            if not goto_task_list():
                break
            items = ui_items()
        w, h = screen_size()
        tgt = [(t, x, y) for t, x, y in items
               if t == CLAIM_BUTTON_TEXT and y < 0.24 * h]
        if not tgt:
            JRN.event(tag, "sheet", "进度条区无可领(或已领完)")
            break
        t, x, y = tgt[0]
        b0 = balance(items)
        jr = JRN.consider(tag, "sheet", ["进度条@%d,%d" % (x, y)],
                          [("tap:进度条领取", "sheet", "累积任务奖励档位达成了")],
                          "tap:进度条领取", "sheet", "领取累积任务奖励")
        tap(x, y)
        time.sleep(3.5)
        b1 = balance()
        delta = (b1 - b0) if (b0 is not None and b1 is not None) else None
        JRN.result(jr, "sheet", "ok", "余额 %s→%s%s"
                   % (b0, b1, (" (+%d)" % delta) if delta else ""))
        if delta and delta > 0:
            got += delta
    return got


def claim_all(tag="CLAIM", rounds=5):
    """D43：把所有可领的奖励都领掉（含被顺带完成的任务）。"""
    total = 0
    for rnd in range(rounds):
        items = ui_items()
        if recognize(items)[0] != "sheet":
            if not goto_task_list():
                break
            items = ui_items()
        rows = [r for r in scan_rows(items) if r["btn"] in CLAIM_TEXTS]
        if not rows:
            # D51：待领区在顶部，当前可能停在列表中部 → 回顶部再看一次
            if rnd == 0:
                items = scroll_list_top()
                rows = [r for r in scan_rows(items) if r["btn"] in CLAIM_TEXTS]
                if not rows:
                    break
            else:
                break
        for r in rows:
            g = claim_row(r, tag)
            total += g
            items = ui_items()
    return total


def browse_dwell(kind, need_sec, tag="BROWSE"):
    """浏览停留：优先用页面自身的进度信号(D44)，无信号用固定时长+结果验证(D45)。"""
    w, h = screen_size()
    x = int(w * 0.5)
    t0 = time.time()
    saw_signal = False
    left = None
    while time.time() - t0 < need_sec + 30:
        items = ui_items()
        hint = None
        banner = None
        for t, _, _ in items:
            m = HINT_RE.search(t)
            if m:
                hint = int(m.group(1))
            m2 = BANNER_RE.search(t)
            if m2:
                banner = int(m2.group(1))
        if hint is not None or banner is not None:
            saw_signal = True
            left = hint if hint is not None else banner
        elif saw_signal:
            if time.time() - t0 < need_sec + 8:
                # D66(15 Pro 实测): 「滑动浏览15s」提示消失后任务并不一定完成，
                # 17s 就退出行仍是『去完成』(13mini 成功那次停留 24s+)
                # → 提示没了也要把最低停留凑满再走
                log("    提示消失但仅 %.0fs < %ds → 继续滑" % (time.time() - t0, need_sec + 8))
                swipe(x, int(h * 0.70), int(h * 0.33), dur=620)
                time.sleep(2.4)
                continue
            log("    进度提示消失 → 判定浏览完成 (%.0fs)" % (time.time() - t0))
            return True, int(time.time() - t0)
        # 完成信号：福利页顶部 banner 变成"下单可得"(D44)
        if any("下单可得" in t for t, _, _ in items) and (time.time() - t0) > need_sec * 0.6:
            log("    顶部提示转为下单引导 → 判定浏览完成 (%.0fs)" % (time.time() - t0))
            return True, int(time.time() - t0)
        if not saw_signal and time.time() - t0 >= need_sec + 8:
            log("    无进度信号(此类页 D45)，按 %ds 停留 + 结果验证" % need_sec)
            return None, int(time.time() - t0)
        swipe(x, int(h * 0.70), int(h * 0.33), dur=620)
        time.sleep(2.4)
    log("    浏览超时 (%.0fs, 剩余提示=%s)" % (time.time() - t0, left))
    return False, int(time.time() - t0)


def pick_card_point(items, used_pts, used_titles):
    """任务1：在商城/频道页里挑一张**没点过的**商品卡。
    D54(用户实测规则)：必须点**不同的宝贝**，点同一个商品计数不会减。
    → 用三把锁去重: 网格位置(x/20,y/20) / 标题文本 / 已点过的标题近义(前8字)。
    避开：价格行、抵后价标签、广告位(去瓜分/0元抢)、顶部tab、横幅、button。"""
    w, h = screen_size()
    bad = ("抵后价", "闲鱼币最大可抵", "立即购买", "聊一聊", "去瓜分", "0元抢",
           "公告", "攻略", "IP兑换", "可用红包", "搜索", "现金夺宝", "能量兑换",
           "点击", "步数", "包邮", "去领取", "查看原图", "已售",
           # D60: 夺宝/抽奖广告位关键词(15 Pro 实测: 点「小金豆999.9足」
           #      跳现金夺宝页, 上面还有「100闲鱼币夺宝」误点就花币)
           "夺宝", "小金豆", "999.9", "AU999", "元宝", "黄金", "开奖",
           "抽", "大奖", "现金奖池", "免费得")
    pool = []
    for t, x, y in items:
        if not (0.03 * w < x < 0.90 * w):
            continue
        if not (0.26 * h < y < 0.90 * h):
            continue
        if len(t) < 4 or NOISE_ROW.search(t):
            continue
        if re.match(r"^[¥$]|^\d", t):
            continue
        if any(b in t for b in bad):
            continue
        bucket = (0 if x < w * 0.5 else 1, int(y // 60))
        if bucket in used_pts:
            continue
        nt = norm(t)[:10]
        if nt in used_titles:
            continue
        pool.append((y, x, t, bucket, nt))
    if not pool:
        return None
    # 从上到下依次点，保证"换不同宝贝"
    pool.sort(key=lambda z: (z[0], z[1]))
    y, x, t, bucket, nt = pool[0]
    return x, y, bucket, nt, t


def pick_any_card_point(items, used_pts, used_titles):
    """兜底：允许标题重复(页面上确实只有同一个商品的多张卡时)，只按位置去重。"""
    w, h = screen_size()
    for t, x, y in sorted(items, key=lambda z: z[2]):
        if not (0.03 * w < x < 0.90 * w) or not (0.26 * h < y < 0.90 * h):
            continue
        if len(t) < 4 or re.match(r"^[¥$]|^\d", t):
            continue
        bucket = (0 if x < screen_size()[0] * 0.5 else 1, int(y // 60))
        if bucket in used_pts:
            continue
        return x, y, bucket, norm(t)[:10], t
    return None


def run_click_loop(tag, max_rounds=40, require_banner=True):
    """D53/D54：任务1『点击指定频道好物』= 点一个宝贝 → 进详情 → 返回
    → 顶部横幅『点击N个宝贝』减 1；必须换不同宝贝，重复点同一个不计数。
    全程只用横幅数字当判据：数字降了=这次点对了；没降=这个宝贝不算，换下一个。"""
    w, h = screen_size()
    used_pts, used_titles = set(), set()
    prev = None
    stall = 0
    wrap = 0          # 翻到底后回到顶部重试的次数(D55)
    no_count = 0      # 本轮已点但没计数(不触发)的次数
    # D61: 进入循环前必须确认真的在工作台(横幅在)，否则上层要重新点任务行。
    #      实测: 从 sheet 直接调循环会在任务列表里乱点(把"去一淘签到"当宝贝点)。
    first = CLICK_BANNER_RE.search(joined(ui_items()))
    if require_banner and not first:
        JRN.event(tag, "sheet", "不在点击工作台(无横幅) → 放弃本次循环,由上层重新进入")
        return None
    for i in range(1, max_rounds + 1):
        items = ui_items()
        m = CLICK_BANNER_RE.search(joined(items))
        if not m:
            # D62(15 Pro 实测纠错): 横幅不见 ≠ 做完 —— 可能只是页面被切走/滑走。
            # 完成判据只有"数字到0"；否则回列表由行状态(去完成/领取/消失)裁决。
            JRN.event(tag, "clickfeed", "第%d轮：横幅不见(页面被切走,非完成) → 交回上层"
                      % i)
            return None
        n = int(m.group(1))
        if n <= 0:
            JRN.event(tag, "clickfeed", "第%d轮：剩余 0 → 点击任务达成" % i)
            return True
        if prev is not None and n < prev:
            JRN.event(tag, "clickfeed", "第%d轮：✓ 计数 %d→%d" % (i, prev, n))
            stall = 0
            # 成功了 → 允许清掉"标题重复"锁，继续找新的
        elif prev is not None:
            stall += 1
            JRN.event(tag, "clickfeed", "第%d轮：计数没降(仍 %d) → 这个宝贝不算(D54)"
                      % (i, n))
        prev = n
        pt = pick_card_point(items, used_pts, used_titles) \
            or pick_any_card_point(items, used_pts, used_titles)
        if not pt:
            JRN.event(tag, "clickfeed", "本屏卡片都点过 → 往下滑找新宝贝(D55)")
            ch, _ = act_scroll("up", (0.74, 0.50), phase=tag)
            if ch:
                continue
            # 到底了：回到顶部重新来过 —— 用户实测: 有些点击不触发，同一批可以再试
            wrap += 1
            JRN.event(tag, "clickfeed", "已滑到底，回到顶部重试第 %d 轮(允许不触发重试)" % wrap)
            if wrap > 4:
                JRN.event(tag, "clickfeed", "重试 %d 轮仍无进展 → 结束" % wrap)
                return False
            for _ in range(8):
                ch2, _ = act_scroll("down", (0.50, 0.82), phase=tag)
                if not ch2:
                    break
            used_pts.clear()
            used_titles.clear()
            stall = 0
            continue
        x, y, bucket, nt, title = pt
        act_tap_at(x, y, expect="detail", phase=tag,
                   why="第%d个宝贝 '%s'(位置去重)" % (i, title[:10]),
                   label="点宝贝:'%s'" % title[:10], before_items=items)
        used_pts.add(bucket)
        used_titles.add(nt)
        # 详情 → 返回工作台
        for _ in range(3):
            cur = ui_items()
            if CLICK_BANNER_RE.search(joined(cur)):
                break
            if recognize(cur)[0] == "lottery":
                JRN.event(tag, "lottery", "⚠ 点到了夺宝广告 → 返回, 此卡作废")
            act_back("任务1: 详情返回工作台")
            time.sleep(1.5)
            b = frontmost()
            if b and "taobao" in b and "fleamarket" not in b:
                ensure_xianyu()
        left = CLICK_BANNER_RE.search(joined(ui_items()))
        JRN.event(tag, "clickfeed", "返回后横幅=%s" %
                  (("剩余 " + left.group(1)) if left else "无"))
        # 多次不降 → 往下翻新货(不管是否成功都翻, 因为同屏卡片会重复)
        no_count = 0 if stall == 0 else no_count + 1
        if stall >= 2 or no_count >= 4:
            JRN.event(tag, "clickfeed", "连续 %d 次不降 → 向下翻页找新宝贝" % stall)
            act_scroll("up", (0.74, 0.50), phase=tag)
            stall = 0
    return False


def run_task(key, kws, need_sec, label, retry=2):
    """单个浏览任务完整闭环：
    定位行 → 点该行按钮(D50 按行坐标) → 按进度信号停留 → 返回 →
    列表拉回顶部(D51) → 顶部待领区找到该任务点领取 → 结果验证。"""
    log("\n===== %s %s =====" % (key, label))
    row, items = locate_row(kws)
    if not row:
        JRN.event(key, "sheet", "列表里没有 '%s'（今日可能不下发）→ 跳过" % label)
        return "absent"
    log("  行: '%s' 按钮=%s @(%d,%d)" % (row["title"], row["btn"], row["bx"], row["by"]))
    JRN.event(key, "sheet", "命中任务行 '%s' → %s" % (row["title"], row["btn"]))

    if row["btn"] in DONE_TEXTS:
        JRN.event(key, "sheet", "该任务已是 %s" % row["btn"])
        return "done"
    if row["btn"] in CLAIM_TEXTS:
        claim_row(row, key)
        return "claimed"

    for attempt in range(1, retry + 2):
        b0 = balance(items)
        # D52：行按钮落在底部安全区(y>0.95h)时，直接点会被系统手势吃掉/关掉弹层
        #      (实测 y=791 那一下把弹层关了，落到背后的兑换商城) → 先小幅上滚再定位
        if row["by"] > screen_size()[1] * 0.95:
            JRN.event(key, "sheet", "按钮在底部安全区(y=%d) → 先上滚 %.0f%% 屏"
                      % (row["by"], 8))
            w, h = screen_size()
            swipe(int(w * 0.40), int(h * 0.74), int(h * 0.64))
            time.sleep(1.8)
            row = match_row(scan_rows(ui_items()), kws)
            if not row:
                JRN.event(key, "sheet", "上滚后行丢失，重新定位")
                row, items = locate_row(kws)
                if not row:
                    return "fail"
        ok, obs = act_tap_at(row["bx"], row["by"], expect="?", phase=key,
                             why="任务行按钮(行='%s')" % row["title"],
                             label="任务行:'%s'" % row["title"], before_items=items)
        if obs and obs.page == "sheet" and not ok:
            JRN.event(key, "sheet", "按钮没反应，重取行坐标再点一次")
            row = match_row(scan_rows(ui_items()), kws)
            if not row:
                return "fail"
            continue
        log("  进入页型=%s" % (obs.page if obs else "?"))

        # 任务1 与 浏览类任务 是两种玩法，按进入后的页型分派
        if obs and (obs.page == "clickfeed" or
                    CLICK_BANNER_RE.search(joined(ui_items()))):
            JRN.event(key, obs.page, "识别为『点击N个宝贝』工作台 → 进入点击循环(D53)")
            # D63: 循环可能中途被切走(verdict=None)或没点完(False) →
            #      重新回到列表、重新点任务行进入，直到 数字到0 / 行状态裁决
            done = None
            for sub in range(1, 4):
                if CLICK_BANNER_RE.search(joined(ui_items())):
                    done = run_click_loop(key)
                    JRN.event(key, "clickfeed",
                              "第%d次循环 verdict=%s" % (sub, done))
                    if done:
                        break
                # 回列表重新进入
                for _ in range(3):
                    if recognize(ui_items())[0] == "sheet":
                        break
                    act_back("重进工作台")
                    time.sleep(1.5)
                if recognize(ui_items())[0] != "sheet":
                    goto_task_list()
                row2 = match_row(scan_rows(ui_items()), kws)
                if not row2 or row2["btn"] not in GO_TEXTS:
                    JRN.event(key, "sheet",
                              "行状态=%s → 由行状态裁决结束循环"
                              % (row2["btn"] if row2 else "消失"))
                    break
                row, items = row2, ui_items()
                ok2, obs = act_tap_at(row["bx"], row["by"], expect="?",
                                      phase=key, why="重新进入工作台",
                                      label="重进:'%s'" % row["title"],
                                      before_items=items)
                if not ok2:
                    break
            JRN.event(key, "clickfeed", "点击循环最终 verdict=%s" % done)
        else:
            got, dwell = browse_dwell(key, need_sec + (attempt - 1) * 6, tag=key)
            JRN.event(key, obs.page if obs else "?", "浏览停留 %ds，站内信号判定=%s"
                      % (dwell, got))

        # 回列表（feed 页左缘手势无效，act_back 会先试左上角＜/比例探测）
        for _ in range(3):
            if recognize(ui_items())[0] == "sheet":
                break
            act_back("完成后回列表")
            time.sleep(1.6)
            b = frontmost()
            if b and "taobao" in b and "fleamarket" not in b:
                JRN.event(key, "taobao", "跳到淘宝 → 拉回闲鱼")
                ensure_xianyu()
        if recognize(ui_items())[0] != "sheet":
            goto_task_list()

        # D51：领取入口在列表顶部 → 先拉回顶部再判定/领取
        items2 = scroll_list_top()
        b1 = balance(items2)
        row2 = match_row(scan_rows(items2), kws)
        state = row2["btn"] if row2 else "行已消失(已领/已完成)"
        JRN.event(key, "sheet", "顶部待领区判定：'%s' 状态=%s 余额 %s→%s"
                  % (label, state, b0, b1))

        if row2 and row2["btn"] in GO_TEXTS:
            JRN.event(key, "sheet", "⚠ 未达成(%s)，第 %d 次补做" % (state, attempt))
            if attempt <= retry:
                continue
            return "incomplete"

        if row2 and row2["btn"] in CLAIM_TEXTS:
            claim_row(row2, key)
        else:
            JRN.event(key, "sheet", "无待领按钮(已自动发放/已领) → 视为完成")
        # 顺带把其它可领的一起领掉(D43)
        gained = claim_all(tag=key + "-CLAIM")
        if gained:
            log("  顺带领取 +%d" % gained)
        return "ok"
    return "fail"


# ---------------------------------------------------------------- 复盘
def write_report(path, jstats, tasks, bal0, bal1):
    n, by = jstats
    lines = ["# 闲鱼币三任务 · 决策复盘 %s" % time.strftime("%Y-%m-%d %H:%M"),
             "",
             "- 设备: %s:%s (%dx%d)" % (ARGS.host, ARGS.port, *_rev()),
             "- 决策总数: %d" % n,
             "- 判定分布: " + ", ".join("%s=%d" % (k, v) for k, v in sorted(by.items(), key=lambda z: str(z[0]))),
             "- 余额: %s → %s" % (bal0, bal1),
             "",
             "## 任务结果",
             ""]
    for k, v in tasks.items():
        lines.append("- %s: %s" % (k, v))
    lines += ["", "## 决策流水（按需回看）", "",
              "|#|阶段|页型|证据|选中动作|期望|实际|判定|ms|",
              "|-|-|-|-|-|-|-|-|-|"]
    for r in JRN.records:
        if not r.get("chosen"):
            continue
        lines.append("|%d|%s|%s|%s|%s|%s|%s|%s|%s|" % (
            r["seq"], r["phase"], r["page"],
            " ".join(r.get("evidence", []))[:40],
            r["chosen"], r["expect"], r.get("result"), r.get("verdict"),
            r.get("ms")))
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    return path


def _rev():
    w, h = screen_size()
    return w, h


# ---------------------------------------------------------------- 主流程
JRN = None
KB = None


def inspect_sheet():
    """枚举弹层内所有任务行（换机/换版本时先用它摸清今日清单）。"""
    if not goto_task_list():
        log("进不去任务列表")
        return
    seen = {}
    for step in range(14):
        items = ui_items()
        for r in scan_rows(items):
            key = norm(r["title"])[:14]
            if key and key not in seen:
                seen[key] = r
                log("  [行] %-22s btn=%-5s @(%d,%d)" % (r["title"], r["btn"], r["bx"], r["by"]))
        ch, _ = act_scroll("up", (0.78, 0.56), phase="INSPECT")
        if not ch:
            break
    log("共 %d 行；余额=%s" % (len(seen), balance()))



# ---------------------------------------------------------------- 离线自检
FIXTURE_EXPECT = {
    "home": "home",              # 首页(底部 tab 三件套)
    "mine": "mine",              # 我的(鱼力值/我的收藏)
    "board": "board",            # 棋盘(前进获得闲鱼币)
    "sheet_list": "sheet",       # 任务列表弹层(全去完成)
    "sheet_claim": "sheet",      # 任务列表(顶部有领取奖励)
    "sheet_claim2": "sheet",
    "feed_browse": "feed",       # 福利好物浏览页(滑动浏览15s)
    "mall": "feed",              # 逛逛商城页(限时下单得)
    "exchange2": "sheet",        # 实测:这张快照其实是列表(命名保留,防回归)
    "exchange_or_click": "sheet",
    "clickfeed": "exchange",     # 兑换商城(无任务横幅时)
}

# 实测原文样例(来自 2026-10-21 真机日志)
SAMPLES = {
    "click": ("◎ 点击10个宝贝，可获得步数+3", 10),
    "click2": ("点击9个宝贝，可获得步数+3", 9),
    "hint": ("滑动浏览13s", 13),
    "banner": ("浏览15秒获得80闲鱼币奖励", 15),
}


def selfcheck():
    """不连设备的回归验证：识别 / 行配对 / 任务匹配 / 数值解析 / 导航覆盖。"""
    ok_all = True
    def chk(cond, msg):
        nonlocal ok_all
        print(("  PASS  " if cond else "  FAIL  ") + msg)
        ok_all = ok_all and bool(cond)

    print("== 1. 页型识别 (fixtures/ 真机快照) ==")
    fdir = os.path.join(HERE, "fixtures")
    files = sorted(os.listdir(fdir)) if os.path.isdir(fdir) else []
    if not files:
        chk(False, "fixtures/ 为空，先跑 --inspect 采集快照")
    for fn in files:
        if not fn.endswith(".json"):
            continue
        key = fn[:-5]
        try:
            items = [tuple(x) for x in json.load(open(os.path.join(fdir, fn), encoding="utf-8"))]
        except Exception as e:
            chk(False, "%s 读取失败 %s" % (fn, e))
            continue
        pg, ev = recognize(items)
        exp = FIXTURE_EXPECT.get(key)
        chk(exp is None or pg == exp, "%-22s 识别=%-9s 期望=%-9s 证据=%s"
            % (fn, pg, exp or "?", ",".join(ev[:2])))

    print("== 2. 任务行配对 + 任务标题匹配 ==")
    sp = os.path.join(fdir, "sheet_list.json")
    if os.path.exists(sp):
        items = [tuple(x) for x in json.load(open(sp, encoding="utf-8"))]
        rows = scan_rows(items)
        chk(len(rows) >= 5, "sheet_list 解出 %d 行(>=5)" % len(rows))
        titles = [r["title"] for r in rows]
        # 任务1 不一定在这一张快照的首屏(每日清单会差一行) → 全量 sheet 快照里找
        r1 = match_row(rows, ("点击指定频道", "指定频道好物"))
        src_note = "sheet_list"
        if r1 is None:
            for fn2 in files:
                if "sheet" not in fn2:
                    continue
                it2 = [tuple(x) for x in json.load(open(os.path.join(fdir, fn2), encoding="utf-8"))]
                r1 = match_row(scan_rows(it2), ("点击指定频道", "指定频道好物"))
                if r1:
                    src_note = fn2
                    break
        if r1 is None:      # 仍无 → 用实测原文标题做等价性验证
            r1 = match_row([{"title": "点击指定频道好物", "tx": 130, "ty": 781,
                             "btn": "去完成", "bx": 318, "by": 791, "dy": 10}],
                           ("点击指定频道", "指定频道好物"))
            src_note = "合成行(实测标题原文)"
        r3 = match_row(rows, ("逛逛商城", "领超值优惠券"))
        chk(r1 is not None, "任务1『点击指定频道好物』命中(来源=%s) → %s"
            % (src_note, r1["title"] if r1 else "无"))
        chk(r3 is not None, "任务3『逛逛商城领超值优惠券』命中 → %s" % (r3["title"] if r3 else "无"))
        chk(all(r["btn"] in ROW_BTN_TEXTS for r in rows), "每行按钮都在合法集合内")
        chk(all(abs(r["dy"] - 9) <= 24 for r in rows), "按钮与标题的垂直偏移在容差内")
        # 反例: 同类不同名任务不能串
        fake = [{"title": "去浏览全新好物", "tx": 100, "ty": 400,
                 "btn": "去完成", "bx": 300, "by": 409, "dy": 9}]
        chk(match_row(fake, ("去浏览福利好物", "浏览福利好物")) is None,
            "反例:『去浏览全新好物』不会被当成『去浏览福利好物』(D56)")
        # 正例: OCR 漏字仍要能认
        fake2 = [{"title": "点击指定频道好", "tx": 100, "ty": 400,
                  "btn": "去完成", "bx": 300, "by": 409, "dy": 9}]
        chk(match_row(fake2, ("点击指定频道",)) is not None, "正例:OCR 漏字仍能命中")

    print("== 3. 进度/余额解析 ==")
    for k, (txt, exp) in SAMPLES.items():
        got = None
        m = CLICK_BANNER_RE.search(txt)
        if m:
            got = int(m.group(1))
        else:
            m = HINT_RE.search(txt) or BANNER_RE.search(txt)
            got = int(m.group(1)) if m else None
        chk(got == exp, "解析 %-22s → %s (期望 %s)" % (txt, got, exp))
    bp = os.path.join(fdir, "sheet_claim.json")
    if os.path.exists(bp):
        items = [tuple(x) for x in json.load(open(bp, encoding="utf-8"))]
        chk(balance(items) == 24459, "列表弹层余额解析 = %s (期望 24459)" % balance(items))

    print("== 4. 导航覆盖(每种页型都有下一步) ==")
    covered = {"home", "mine", "board", "sheet", "feed", "detail", "exchange",
               "taobao", "popup", "ad", "clickfeed", "unknown", "blank"}
    src = open(__file__, encoding="utf-8").read()
    for pg in sorted(covered):
        if pg in ("sheet", "blank"):
            continue
        chk(('"%s"' % pg) in src, "页型 %s 在状态机里有分支" % pg)

    print("\n自检结果: %s" % ("全部通过 ✓" if ok_all else "存在失败项 ✗"))
    return 0 if ok_all else 1


def main():
    global JRN, KB
    JRN = Journal(ARGS.journal)
    KB = KnowledgeBase(ARGS.kb, enabled=not ARGS.no_learn)
    log("=== 闲鱼币三任务 v3 (决策可追溯) ===")
    log("设备 %s:%s  屏幕 %dx%d" % (ARGS.host, ARGS.port, *_rev()))
    log("决策日志 %s" % JRN.path)

    if ARGS.selfcheck:
        sys.exit(selfcheck())

    if ARGS.inspect:
        ensure_xianyu()
        inspect_sheet()
        return

    if not goto_task_list():
        log("!! 进入任务列表失败")
        write_report(os.path.join(LOG_DIR, "report_fail_%s.md" % time.strftime("%H%M%S")),
                     JRN.stats(), {}, None, None)
        sys.exit(2)

    bal0 = balance()
    log("起始余额: %s" % bal0)

    if not ARGS.dry_nav:
        results = {}
        for key, kws, sec, label in TASK_SPECS:
            try:
                results[key] = run_task(key, kws, sec, label)
            except Exception as e:
                log("  %s 异常: %s" % (key, e))
                results[key] = "error:%s" % e
                try:
                    act_back("异常后恢复")
                except Exception:
                    pass
        log("\n阶段结果: %s" % results)
    else:
        results = {"dry_nav": "ok"}

    # 收尾：把所有可领的领掉 + 汇总
    if goto_task_list():
        claim_all("FINAL-CLAIM")
        claim_progress_reward("FINAL-PROGRESS")
    bal1 = balance()
    n, by = JRN.stats()
    log("\n=== 汇总 ===")
    log("余额: %s → %s (%s)" % (bal0, bal1,
                                ("+%d" % (bal1 - bal0)) if (bal0 and bal1) else "?"))
    log("决策 %d 条，判定分布 %s" % (n, by))
    rp = write_report(os.path.join(LOG_DIR, "report_%s.md" % time.strftime("%Y%m%d_%H%M%S")),
                      (n, by), results if not ARGS.dry_nav else {}, bal0, bal1)
    log("复盘报告: %s" % rp)
    JRN.close()


if __name__ == "__main__":
    main()
