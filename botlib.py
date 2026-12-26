"""ส่วนที่ไม่ต่อเน็ตของบอทข่าว: ปฏิทินตลาด · อ่านผล AI · จัดข้อความ Telegram · ไฟล์ข่าวให้เว็บ StockCal
แยกออกจาก main.py เพื่อให้ทดสอบได้ (python -m unittest)"""
import html, json, re, time
from datetime import date, timedelta
from urllib.parse import quote, urlparse

SITE = "https://stockpro-0-1.pages.dev"
FEED_MAX = 300          # จำนวนข่าวที่เก็บให้เว็บอ่าน
FEED_DAYS = 2
SEEN_MAX = 1500
LV = {"red": 3, "yellow": 2, "green": 1}
DOT = {3: "🔴", 2: "🟡", 1: "🟢"}
# คำย่อที่ AI มักใส่ผิดเป็น ticker
NOT_TICKER = set("AI CPI PPI PCE GDP FOMC FED ECB SEC ETF IPO CEO CFO USD EUR US USA UK EU UN NATO OPEC NYSE EV PMI ISM YOY API IT TV".split())
SEC = {"S": "stock", "E": "econ", "W": "world"}
HEAD = [("stock", "📈 หุ้น"), ("econ", "💰 เศรษฐกิจ"), ("world", "🌍 สถานการณ์โลก")]


# ---------- วันหยุดตลาดสหรัฐ คำนวณเองทุกปี ----------
def easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    p = h + l - 7 * m + 114
    return date(y, p // 31, p % 31 + 1)


def nth(y, m, wd, n):
    d = date(y, m, 1)
    return d + timedelta(days=(wd - d.weekday()) % 7 + 7 * (n - 1))


def us_holidays(y):
    """วันหยุดเต็มวันของ NYSE: ตรงเสาร์ = หยุดศุกร์ก่อน · ตรงอาทิตย์ = หยุดจันทร์ถัดไป · ปีใหม่ตรงเสาร์ = ไม่มีวันชดเชย"""
    last_may = date(y, 5, 31)
    out = [nth(y, 1, 0, 3), nth(y, 2, 0, 3), easter(y) - timedelta(days=2),
           last_may - timedelta(days=last_may.weekday()), nth(y, 9, 0, 1), nth(y, 11, 3, 4)]
    for m, d in ((1, 1), (6, 19), (7, 4), (12, 25)):
        x = date(y, m, d)
        if x.weekday() == 5:
            if m == 1:
                continue
            x -= timedelta(days=1)
        elif x.weekday() == 6:
            x += timedelta(days=1)
        out.append(x)
    return {x.isoformat() for x in out}


# ---------- รายการข่าวที่ส่งแล้ว (เรียงตามเวลา ตัดตัวเก่าสุดก่อน) ----------
def trim_seen(seen):
    return list(seen)[-SEEN_MAX:]


# ---------- อ่านผลจาก AI ----------
def parse_json(txt):
    """ดึง JSON ก้อนนอกสุดจากคำตอบ (บางครั้งมี ``` หรือคำนำติดมา) · ใช้ไม่ได้ = None"""
    a, z = (txt or "").find("{"), (txt or "").rfind("}")
    if a < 0 or z <= a:
        return None
    try:
        j = json.loads(txt[a:z + 1])
        return j if isinstance(j, dict) and isinstance(j.get("items"), list) else None
    except ValueError:
        return None


def clip(v, n):
    s = re.sub(r"\s+", " ", v).strip() if isinstance(v, str) else ""
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


# ---------- ตรวจตัวเลข: ทุกตัวเลขในสรุปต้องมีที่มาในข่าวต้นฉบับ (รวมหน่วย ล้าน/พันล้าน) ----------
UNIT = {"ล้านล้าน": 1e12, "แสนล้าน": 1e11, "หมื่นล้าน": 1e10, "พันล้าน": 1e9, "ร้อยล้าน": 1e8, "ล้าน": 1e6, "แสน": 1e5, "หมื่น": 1e4, "พัน": 1e3,
        "trillion": 1e12, "tn": 1e12, "t": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mn": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}
NUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)[\s-]*(ล้านล้าน|แสนล้าน|หมื่นล้าน|พันล้าน|ร้อยล้าน|ล้าน|แสน|หมื่น|พัน|(?:trillion|billion|million|thousand|tn|bn|mn|t|b|m|k)(?![a-z]))?", re.I)


def values(s):
    """[(ค่าจริงหลังคูณหน่วย, มีหน่วยไหม)] เช่น $993 million → 993000000"""
    return [(float(n.replace(",", "")) * UNIT.get(u.lower(), 1), bool(u)) for n, u in NUM.findall(s or "")]


def bad_numbers(out, source):
    """ตัวเลขในผล AI ที่หาที่มาไม่ได้ (มีหน่วย = ยอมปัดเศษ 1%) · เลขนับไม่เกิน 12 ที่ไม่มีหน่วยยอมได้ เพราะต้นฉบับอาจเขียนเป็นคำ"""
    have = [v for v, _ in values(source)]
    raw = [float(n.replace(",", "")) for n, _ in NUM.findall(source or "")]
    out_bad = []
    for v, unit in values(out):
        if unit:
            ok = any(abs(v - h) <= 0.01 * max(v, h) for h in have)
        elif v == int(v):
            ok = v <= 12 or v in raw or v in have
        else:
            ok = any(abs(v - h) <= 0.005 * max(v, h) for h in raw)
        if not ok:
            out_bad.append(v)
    return out_bad


def garbled(s):
    """คำไทยติดอังกฤษแบบแปลค้าง เช่น แบillion"""
    return bool(re.search(r"[\u0e00-\u0e7f][a-z]{3,}", s))


def fresh(at, now, days=3):
    """RSS บางแห่งค้างข่าวเก่าเป็นปี · ไม่รู้เวลา = ไม่ตัด"""
    return at is None or now - at <= days * 86400


def pick(ans, src):
    """จับคู่ผล AI กับข่าวต้นฉบับด้วยรหัส (S1, E2, W3) · ลิงก์/ที่มา/เวลาใช้ของต้นฉบับเสมอ AI แต่งไม่ได้"""
    out, used = [], set()
    for it in ans.get("items", []):
        if not isinstance(it, dict):
            continue
        n = str(it.get("n", "")).strip().upper()
        th, s = clip(it.get("th"), 160), clip(it.get("s"), 900)
        if n not in src or n in used or not th or not s:
            continue
        used.add(n)
        o = src[n]
        ks = it.get("k") if isinstance(it.get("k"), list) else []
        ks = [k.strip().upper() for k in ks if isinstance(k, str)]
        ks = list(dict.fromkeys(k for k in ks if re.fullmatch(r"[A-Z]{1,5}([.-][A-Z]{1,2})?", k) and k not in NOT_TICKER))[:5]
        d = it.get("dir") if it.get("dir") in ("up", "down") else ""
        bad = bad_numbers(th + " " + s, o["title"] + " " + o.get("summary", ""))
        if bad or garbled(th + " " + s):
            print(f"ตัดข่าว {n}: " + (f"ตัวเลขไม่ตรงต้นฉบับ {bad}" if bad else "แปลค้างเป็นอังกฤษ"))
            continue
        r = {"id": o["id"], "sec": SEC[n[0]], "lv": LV.get(it.get("lv"), 1), "th": th, "s": s, "en": clip(o["title"], 200),
             "k": ks, "u": o["link"] if re.match(r"https?://", o.get("link") or "") else "", "src": source_name(o.get("link")), "at": o.get("at")}
        if d:
            r["dir"] = d
        out.append(r)
    out.sort(key=lambda r: -r["lv"])
    return out


NAMES = {"cnbc.com": "CNBC", "marketwatch.com": "MarketWatch", "wsj.com": "WSJ", "yahoo.com": "Yahoo Finance", "investing.com": "Investing.com",
         "seekingalpha.com": "Seeking Alpha", "bbc.com": "BBC", "bbc.co.uk": "BBC", "aljazeera.com": "Al Jazeera", "cnn.com": "CNN"}


def source_name(link):
    h = (urlparse(link or "").hostname or "").lower()
    for k, v in NAMES.items():
        if h == k or h.endswith("." + k):
            return v
    return re.sub(r"^www\.", "", h)


def check_extra(ans, src):
    """ภาพรวม/สิ่งที่ต้องจับตา: มีตัวเลขที่หาที่มาไม่ได้ หรือแปลค้าง = ไม่ใช้"""
    allsrc = " ".join(o["title"] + " " + o.get("summary", "") for o in src.values())
    ok = lambda t: isinstance(t, str) and not bad_numbers(t, allsrc) and not garbled(t)
    w = ans.get("watch") if isinstance(ans.get("watch"), list) else []
    return {**ans, "view": ans.get("view") if ok(ans.get("view")) else "", "watch": [x for x in w if ok(x)]}


# ---------- ข้อความ Telegram (HTML) ----------
def message(head, stamp, items, ans):
    e = lambda s: html.escape(s, quote=False)
    L = [f"<b>{e(head)}</b>", e(stamp)]
    for sec, title in HEAD:
        got = [x for x in items if x["sec"] == sec]
        if not got:
            continue
        L += ["", f"<b>{title}</b>"]
        for x in got:
            t = f'<a href="{html.escape(x["u"])}">{e(x["th"])}</a>' if x["u"] else e(x["th"])
            L += [f'{DOT[x["lv"]]} {t}' + (f' ({", ".join(x["k"])})' if x["k"] else ""), e(x["s"]), ""]
        L.pop()
    watch = [clip(w, 160) for w in ans.get("watch", []) if isinstance(w, str) and w.strip()][:6] if isinstance(ans.get("watch"), list) else []
    if watch:
        L += ["", "<b>👀 ปัจจัยต้องจับตา</b>"] + ["• " + e(w) for w in watch]
    view = clip(ans.get("view"), 500)
    if view:
        L += ["", "<b>🎯 ภาพรวม</b>", e(view)]
    return "\n".join(L)


def buttons(items, site=SITE):
    """ปุ่มใต้ข่าว: เปิดกราฟของหุ้นที่ถูกพูดถึง (ข่าวแรงก่อน ≤ 6 ตัว) + เปิดหน้าข่าวในเว็บ"""
    ks = list(dict.fromkeys(k for x in items for k in x["k"]))[:6]
    b = [{"text": "📈 " + k, "url": f"{site}/?stx={quote(k)}"} for k in ks]
    return {"inline_keyboard": [b[i:i + 3] for i in range(0, len(b), 3)] + [[{"text": "🌐 อ่านในเว็บ", "url": site + "/?news=bot"}]]}


# ---------- ไฟล์ข่าวให้เว็บ ----------
def add_round(feed, now, head, items, ans):
    """รอบใหม่อยู่บนสุด · ตัดของเก่ากว่า FEED_DAYS วันหรือเกิน FEED_MAX ข่าว"""
    R = feed.get("rounds") if isinstance(feed, dict) and isinstance(feed.get("rounds"), list) else []
    R = [{"at": now, "head": head, "view": clip(ans.get("view"), 500),
          "watch": [clip(w, 160) for w in ans.get("watch", []) if isinstance(w, str)][:6] if isinstance(ans.get("watch"), list) else [], "items": items}] + R
    out, n = [], 0
    for r in R:
        if now - r.get("at", 0) > FEED_DAYS * 86400 or n >= FEED_MAX:
            break
        r["items"] = r.get("items", [])[:FEED_MAX - n]
        n += len(r["items"])
        out.append(r)
    return {"v": 1, "at": now, "rounds": out}
