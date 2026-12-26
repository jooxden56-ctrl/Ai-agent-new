import calendar, os, re, requests, feedparser, json, hashlib, time
from datetime import datetime, timezone, timedelta, date
import botlib

# feedparser บาง feed ต้องมี User-Agent ไม่งั้นโดนบล็อก
UA = "Mozilla/5.0 (compatible; AiNewsBot/1.0; +https://telegram.org)"

def clean_html(raw):
    """ตัดแท็ก HTML และช่องว่างเกิน เหลือข้อความล้วน"""
    if not raw:
        return ""
    txt = re.sub(r"<[^>]+>", " ", raw)          # ตัดแท็ก
    txt = re.sub(r"&[a-zA-Z#0-9]+;", " ", txt)  # ตัด &nbsp; &amp; ฯลฯ
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt

RSS_STOCK = [
    "https://feeds.content.dowjones.io/public/rss/mw_topstories",     # MarketWatch top
    "https://feeds.content.dowjones.io/public/rss/mw_marketpulse",    # MarketWatch pulse
    "https://www.cnbc.com/id/100003114/device/rss/rss.html",          # CNBC top
    "https://www.cnbc.com/id/10000664/device/rss/rss.html",           # CNBC markets
    "https://www.cnbc.com/id/15839135/device/rss/rss.html",           # CNBC finance
    "https://finance.yahoo.com/news/rssindex",                        # Yahoo Finance
    "https://feeds.a.dj.com/rss/RSSMarketsMain.xml",                  # WSJ Markets
    "https://www.investing.com/rss/news_25.rss",                      # Investing.com stock
    "https://seekingalpha.com/market_currents.xml",                   # Seeking Alpha
]
RSS_ECON = [
    "https://www.cnbc.com/id/20910258/device/rss/rss.html",           # CNBC Economy
    "https://feeds.content.dowjones.io/public/rss/RSSWorldNews",      # WSJ/DJ World
    "https://www.investing.com/rss/news_14.rss",                      # Investing economy
    "https://feeds.a.dj.com/rss/RSSEconomy.xml",                      # WSJ Economy
]
RSS_WORLD = [
    "https://feeds.bbci.co.uk/news/business/rss.xml",                 # BBC Business
    "https://feeds.bbci.co.uk/news/world/rss.xml",                    # BBC World
    "https://www.aljazeera.com/xml/rss/all.xml",                      # Al Jazeera
    "http://rss.cnn.com/rss/money_news_international.rss",             # CNN Money Intl
    "https://feeds.content.dowjones.io/public/rss/RSSWSJD",           # WSJ Tech
]

SEEN_FILE = "sent_news.json"
FEED_FILE = "news_feed.json"      # เว็บ StockCal อ่านไฟล์นี้
SITE = os.environ.get("SITE_URL") or botlib.SITE

def load_seen():
    try:
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return dict.fromkeys(json.load(f))   # dict = จำลำดับ (set เคยทำให้ตัดข่าวแบบสุ่ม ข่าวเก่าจึงถูกส่งซ้ำ)
    except Exception:
        return {}

def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(botlib.trim_seen(seen), f, ensure_ascii=False)

def title_id(title):
    return hashlib.md5(title.strip().lower().encode()).hexdigest()

seen = load_seen()

def fetch(urls, n=6, max_chars=600):
    """ดึงข่าวใหม่ พร้อมเนื้อข่าว (summary) ไม่ใช่แค่หัวข้อ"""
    out = []
    for url in urls:
        try:
            feed = feedparser.parse(url, request_headers={"User-Agent": UA})
            for e in feed.entries[:n]:
                title = getattr(e, "title", "").strip()
                if not title:
                    continue
                tid = title_id(title)
                if tid in seen:
                    continue
                seen[tid] = None
                tp = getattr(e, "published_parsed", None) or getattr(e, "updated_parsed", None)
                at = calendar.timegm(tp) if tp else None
                if not botlib.fresh(at, time.time()):
                    print("ข้ามข่าวเก่า:", title[:80])
                    continue
                link = getattr(e, "link", "")

                # ดึงเนื้อข่าวจากหลายฟิลด์ที่ feed อาจใช้
                summary = ""
                if getattr(e, "content", None):
                    summary = e.content[0].get("value", "")
                if not summary:
                    summary = getattr(e, "summary", "") or getattr(e, "description", "")
                summary = clean_html(summary)

                # ตัดไม่ให้ยาวเกิน (กันเปลือง token) แต่ตัดที่ท้ายประโยค
                if len(summary) > max_chars:
                    summary = summary[:max_chars].rsplit(" ", 1)[0] + "…"

                out.append({"id": tid, "title": title, "link": link, "summary": summary, "at": at})
        except Exception as ex:
            print("RSS error:", url, ex)
    return out

stock_items = fetch(RSS_STOCK, n=6)
econ_items = fetch(RSS_ECON, n=5)
world_items = fetch(RSS_WORLD, n=5)

def send_telegram(msg, is_html=False, markup=None, silent=False):
    body = {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": msg, "disable_web_page_preview": True}
    if is_html:
        body["parse_mode"] = "HTML"
    if markup:
        body["reply_markup"] = markup
    if silent:
        body["disable_notification"] = True
    try:
        resp = requests.post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage", json=body, timeout=30)
    except requests.RequestException as ex:
        print("Telegram error:", type(ex).__name__)      # ไม่พิมพ์ข้อความเต็ม เพราะมี URL ที่มี token
        return False
    if not resp.ok:
        print("Telegram error:", resp.text)
    return resp.ok

def quiet(why):
    """รอบที่ไม่มีอะไรจะส่ง: บอกบรรทัดเดียวแบบไม่มีเสียง จะได้รู้ว่าบอทยังทำงาน (ส่งไม่ได้ก็ไม่เป็นไร)
    รอบสำรองของ GitHub (schedule) ไม่ต้องบอก เพราะรอบหลักของชั่วโมงนั้นบอกแล้ว"""
    save_seen(seen)
    print(why, "ไม่ส่งข่าว")
    if os.environ.get("GITHUB_EVENT_NAME") != "schedule":
        th = datetime.now(timezone.utc) + timedelta(hours=7)
        send_telegram(f"{th:%H:%M} {why}", silent=True)
    raise SystemExit(0)

total_new = len(stock_items) + len(econ_items) + len(world_items)
print(f"ข่าวใหม่ที่เจอ: {total_new}")

if total_new == 0:
    quiet("ไม่มีข่าวใหม่")

# ---- คำนวณ DST อัตโนมัติ (US Eastern) ----
# DST สหรัฐ: อาทิตย์ที่ 2 ของ มี.ค. ถึง อาทิตย์ที่ 1 ของ พ.ย.
def is_us_dst(dt_utc):
    year = dt_utc.year
    # อาทิตย์ที่ 2 ของมีนาคม
    march = date(year, 3, 8)
    dst_start = march + timedelta(days=(6 - march.weekday()) % 7)  # อาทิตย์แรก >= 8 มี.ค.
    # อาทิตย์ที่ 1 ของพฤศจิกายน
    nov = date(year, 11, 1)
    dst_end = nov + timedelta(days=(6 - nov.weekday()) % 7)
    today = dt_utc.date()
    return dst_start <= today < dst_end

now_utc = datetime.now(timezone.utc)
et_offset = -4 if is_us_dst(now_utc) else -5   # EDT=-4 (ร้อน), EST=-5 (หนาว)
now_et = now_utc + timedelta(hours=et_offset)
now_th = now_utc + timedelta(hours=7)

date_str = now_th.strftime("%d/%m/%Y %H:%M")
et_time = now_et.strftime("%H:%M")
et_hour, et_min = now_et.hour, now_et.minute
et_weekday = now_et.weekday()
mins = et_hour * 60 + et_min
market_open, market_close = 9*60+30, 16*60

# ---- วันหยุดตลาดสหรัฐ (NYSE) ----
et_date_str = now_et.strftime("%Y-%m-%d")
is_holiday = et_date_str in botlib.us_holidays(now_et.year)

if is_holiday:
    mode_header = "🏖️ ตลาดสหรัฐหยุดวันนี้"
    mode_instruction = "โหมดวันหยุดตลาด (ตลาดหุ้นสหรัฐปิดวันนี้): สรุปข่าวสำคัญ, ประเด็นที่อาจกระทบตลาดเมื่อกลับมาเปิด, ไม่ต้องรายงานราคาเรียลไทม์"
elif et_weekday >= 5:
    mode_header = "🛌 ตลาดสหรัฐปิดทำการ (สุดสัปดาห์)"
    mode_instruction = "โหมดสุดสัปดาห์ (ตลาดหุ้นสหรัฐปิด เสาร์-อาทิตย์): สรุปข่าวสำคัญช่วงสุดสัปดาห์, ประเด็นที่อาจกระทบตลาดเมื่อเปิดวันจันทร์, ไม่ต้องรายงานราคาเรียลไทม์"
elif mins < market_open:
    mode_header = "☀️ ก่อนตลาดสหรัฐเปิด (Pre-market)"
    mode_instruction = "โหมดก่อนตลาดเปิด: เน้นสิ่งที่ต้องจับตาก่อนตลาดเปิด, ทิศทาง futures, ตัวเลขเศรษฐกิจที่จะประกาศ"
elif mins < market_close:
    mode_header = "🔔 ระหว่างตลาดสหรัฐเปิด (Live)"
    mode_instruction = "โหมดระหว่างเทรด: เน้นความเคลื่อนไหวตลาดตอนนี้, หุ้นที่วิ่งแรง, ปัจจัยขับเคลื่อน"
else:
    mode_header = "🌙 ตลาดสหรัฐปิดแล้ว (Closing)"
    mode_instruction = "โหมดปิดตลาด: เน้นสรุปตลาดปิดยังไง, หุ้นเด่นวันนี้, after-hours"

def fmt(items):
    if not items:
        return "(ไม่มีข่าวใหม่)"
    lines = []
    for it in items:
        lines.append(f"- หัวข้อ: {it['title']}")
        if it.get("summary"):
            lines.append(f"  เนื้อหา: {it['summary']}")
    return "\n".join(lines)

prompt = f"""คุณเป็นนักวิเคราะห์การเงินมืออาชีพ เขียนรายงานสรุปข่าวเป็นภาษาไทย โดยยึด "กฎการเขียนรายงาน" อย่างเคร่งครัด ห้ามละเมิด

=== กฎการเขียนรายงาน (ห้ามละเมิด) ===

1. ห้ามแต่งหรือคาดเดาข้อมูล
- สรุปเฉพาะสิ่งที่อยู่ในข่าวจริงเท่านั้น
- หากไม่มีข้อมูล ให้เขียนว่า "ไม่มีข้อมูลสำคัญ"
- ห้ามใส่ตัวเลข % หรือราคา ที่ไม่ได้ปรากฏในข่าวจริง

2. ข่าวหุ้น
- เลือกเฉพาะข่าวที่มีผลต่อราคาหุ้น (เลือกมาให้ครบทุกข่าวที่สำคัญ ไม่ตัดทิ้ง)
- แต่ละข่าวเขียน 2-4 ประโยค ครอบคลุม 3 ส่วนนี้จากข้อมูลในข่าวจริง:
  (1) เกิดอะไรขึ้น — สรุปเหตุการณ์จากเนื้อข่าว ระบุรายละเอียดที่มี เช่น ตัวเลข ดีล บุคคล เหตุการณ์
  (2) ทำไมถึงกระทบ — อธิบายกลไกว่าเหตุการณ์นี้เชื่อมโยงกับผลประกอบการ/ต้นทุน/รายได้/ความเชื่อมั่นอย่างไร
  (3) ทิศทางที่คาด — มีแนวโน้มบวกหรือลบต่อหุ้นตัวนั้น (ระบุเฉพาะเมื่อมีเหตุผลรองรับในข่าว ถ้าไม่ชัดให้บอกว่า "ทิศทางยังไม่ชัด")
- ห้ามเขียนลอยๆ ว่า "มีข่าวที่อาจส่งผลต่อราคาหุ้น" โดยไม่บอกว่าข่าวคืออะไรและกระทบอย่างไร — ถ้าเนื้อข่าวไม่มีรายละเอียดพอ ให้ข้ามข่าวนั้นไป
- ห้ามใช้คำว่า "หุ้นที่ดีที่สุด" หรือ "น่าซื้อ" เว้นแต่เป็นคำพูดของนักวิเคราะห์ และต้องระบุว่า "นักวิเคราะห์มองว่า..."

3. ข่าวเศรษฐกิจ
- รายงานเฉพาะตัวเลขเศรษฐกิจที่ประกาศ หรือมีกำหนดประกาศ
- หากไม่มี ให้เขียนว่า "วันนี้ไม่มีตัวเลขเศรษฐกิจสำคัญ"

4. ข่าวโลก
- เฉพาะข่าวที่อาจส่งผลต่อตลาดการเงิน เช่น สงคราม นโยบายการค้า ธนาคารกลาง ราคาน้ำมัน ภัยธรรมชาติขนาดใหญ่
- แต่ละข่าวเขียน 2-3 ประโยค: สรุปเหตุการณ์จากเนื้อข่าว + อธิบายว่าเชื่อมโยงกับตลาดการเงิน/สินทรัพย์ใด (หุ้น พันธบัตร น้ำมัน ทอง ค่าเงิน) อย่างไร
- ห้ามเขียนลอยๆ ว่า "อาจส่งผลต่อตลาดการเงิน" โดยไม่ระบุช่องทางที่กระทบ

5. Sector วันนี้
- วิเคราะห์จากภาพรวมข่าวทั้งหมด
- ห้ามสรุปว่า Sector ใดร้อนแรงเพียงเพราะมีข่าวหุ้น 1-2 ตัว
- หากข้อมูลไม่พอ ให้เขียนว่า "ยังไม่มี Sector เด่นชัด"

6. Market Sentiment
- ห้ามใช้คำว่า Risk-on หรือ Risk-off หากไม่มีข้อมูลสนับสนุน (เช่น S&P 500 Futures, Nasdaq Futures, VIX, US Treasury Yield, Dollar Index)
- ข้อมูลข่าว RSS ที่ให้มามักไม่มีตัวเลขเหล่านี้ ดังนั้นโดยปกติให้ใช้คำว่า "Sentiment ยังเป็นกลาง" เว้นแต่ในข่าวระบุตัวเลขเหล่านี้ชัดเจน

7. ปัจจัยต้องจับตา
- ระบุเฉพาะเหตุการณ์ที่จะเกิดขึ้นจริงและมีชื่อชัดเจน เช่น CPI, PPI, FOMC, Earnings, GDP, Jobless Claims
- ห้ามเขียนข้อความทั่วไปลอยๆ เช่น "จับตาเศรษฐกิจ" หรือ "ติดตามตลาด"
- หากในข่าวไม่ได้ระบุเหตุการณ์ที่กำหนดไว้ ให้เขียนว่า "ไม่มีปัจจัยที่ระบุชัดในวันนี้"

8. ตรวจสอบก่อนส่ง
- ไม่มีข้อความขัดแย้งกันเอง
- ไม่มีตัวอักษรแปลกหรือภาษาต่างชาติปน (จีน ญี่ปุ่น เกาหลี เวียดนาม) — แปลเป็นไทยให้หมด ยกเว้นชื่อบริษัท/ticker อังกฤษ
- ชื่อบริษัทและตัวย่อหุ้น (ticker) ต้องถูกต้อง
- หากข้อมูลไม่แน่ชัด ให้ระบุว่า "ยังไม่มีข้อมูลยืนยัน"

เป้าหมาย: รายงานที่ถูกต้อง มีสาระ ลงรายละเอียดได้เท่าที่ข่าวมี ไม่สรุปเกินหลักฐานในข่าว
หมายเหตุ: ด้านล่างมีทั้ง "หัวข้อ" และ "เนื้อหา" ของแต่ละข่าว ให้ใช้เนื้อหาในการวิเคราะห์ อย่าดูแค่หัวข้อ

=== รูปแบบการเขียน ===
- ห้ามใช้ Markdown (###, **, __) ใช้อีโมจีและข้อความล้วน
- ทุกบริษัท/หุ้นใส่ ticker เช่น Nvidia (NVDA); ทุกดัชนีใส่ชื่อย่อ เช่น S&P 500 (SPX)
- ระดับความสำคัญนำหน้าข่าวเด่น: 🔴 กระทบแรง, 🟡 ปานกลาง, 🟢 ทั่วไป

=== โครงสร้างข้อความ ===

บรรทัดแรก: "{mode_header}"
บรรทัดสอง: "🇹🇭 {date_str} น. | 🇺🇸 {et_time} ET"
{mode_instruction}

📈 หุ้น
(ตามกฎข้อ 2)

💰 เศรษฐกิจ
(ตามกฎข้อ 3)

🌍 สถานการณ์โลก
(ตามกฎข้อ 4)

🔥 Sector วันนี้
(ตามกฎข้อ 5)

👀 ปัจจัยต้องจับตา
(ตามกฎข้อ 7)

🎯 มุมมองการลงทุน / Market Sentiment
(ตามกฎข้อ 6 — ระบุ Sentiment, หุ้น/sector น่าจับตาถ้ามีในข่าว, ความเสี่ยง, สรุป 1-2 ประโยค)

=== ข่าวหุ้น ===
{fmt(stock_items)}

=== ข่าวเศรษฐกิจ ===
{fmt(econ_items)}

=== ข่าวสถานการณ์โลก ===
{fmt(world_items)}
"""

# ---- แบบหลัก: ให้ AI ตอบเป็น JSON อ้างรหัสข่าว แล้วโค้ดประกอบข้อความเอง (ลิงก์/ที่มาไม่ผ่าน AI) ----
src = {}
for pre, group in (("S", stock_items), ("E", econ_items), ("W", world_items)):
    for i, it in enumerate(group, 1):
        src[f"{pre}{i}"] = it

def fmt_src():
    return "\n".join(f"[{k}] {it['title']}" + (f"\n  {it['summary']}" if it.get("summary") else "") for k, it in src.items())

prompt_json = f"""คุณเป็นนักวิเคราะห์การเงิน คัดและสรุปข่าวเป็นภาษาไทยสำหรับนักลงทุน
{mode_instruction}

กฎ (ห้ามละเมิด)
1. ใช้เฉพาะสิ่งที่อยู่ในข่าว ห้ามเดา ห้ามใส่ตัวเลขที่ไม่มีในข่าว จำนวนเงินคงตัวเลขเดิมแล้วแปลเฉพาะหน่วย เช่น $993 million = 993 ล้านดอลลาร์, $1.2 billion = 1.2 พันล้านดอลลาร์
2. เลือกเฉพาะข่าวที่มีช่องทางกระทบตลาดชัดเจน (หุ้น พันธบัตร ดอกเบี้ย ค่าเงิน น้ำมัน ทอง) ข่าวที่ไม่กระทบตลาดให้ตัดทิ้ง ไม่ต้องใส่ใน items และห้ามเขียนว่า "ไม่มีผลต่อตลาด"
3. ข่าวเรื่องเดียวกันจากหลายแหล่ง เลือกชิ้นที่มีรายละเอียดมากสุดชิ้นเดียว
4. s = 2-4 ประโยค: เกิดอะไรขึ้น แล้วกระทบอะไรผ่านกลไกไหน ถ้าทิศทางไม่ชัดให้บอกว่ายังไม่ชัด
5. แปลเป็นไทยทั้งหมด ยกเว้นชื่อบริษัทและ ticker ชื่อประเทศ คน และเชื้อชาติต้องแปลถูก เช่น Somali = ชาวโซมาเลีย, Swiss = สวิตเซอร์แลนด์ ถ้าไม่แน่ใจให้คงภาษาอังกฤษไว้ ห้ามมีอักษรจีน ญี่ปุ่น เกาหลี
6. ห้ามแนะนำซื้อหรือขาย ห้ามใช้คำว่าน่าซื้อ
7. k = ticker สหรัฐของบริษัทที่ข่าวพูดถึงโดยตรงเท่านั้น ไม่แน่ใจให้เว้นว่าง
8. lv: red = กระทบตลาดแรง, yellow = ปานกลาง, green = เฉพาะตัวหรือเล็กน้อย
9. watch = เหตุการณ์ที่ยังไม่เกิดและข่าวบอกกำหนดไว้เท่านั้น เช่น วันประกาศ CPI, ประชุม FOMC, วันประกาศงบ เขียนเป็นไทย เรื่องที่เกิดไปแล้วห้ามใส่ ไม่มีให้เป็น []
10. view = ภาพรวม 1-2 ประโยคจากข่าวชุดนี้

ตอบเป็น JSON อย่างเดียว ไม่มีข้อความอื่น:
{{"items":[{{"n":"S1","lv":"yellow","th":"พาดหัวไทยสั้น","s":"สรุป","k":["NVDA"],"dir":"up หรือ down หรือ unclear"}}],"watch":[],"view":""}}

=== ข่าว (S = หุ้น, E = เศรษฐกิจ, W = โลก) ===
{fmt_src()}
"""

# ระบบหลายผู้ให้บริการ: ลองไล่ Groq ก่อน (เร็ว) ถ้าหมดโควตาค่อยไป Cerebras (token เยอะ)
# เรียงจากคุณภาพดีสุดก่อน ตัวใหญ่เขียนได้ลึกกว่า ถ้าหมดโควตาค่อยลดลง
PROVIDERS = [
    {
        # ตัวหลัก: Cerebras limit สูงกว่า Groq มาก ตอบข่าวยาวได้เต็มที่
        "name": "Cerebras-120b",
        "url": "https://api.cerebras.ai/v1/chat/completions",
        "key_env": "CEREBRAS_API_KEY",
        "model": "gpt-oss-120b",
        "max_tokens": 6000,
    },
    {
        # สำรอง: Groq gpt-oss จำกัด 8K tokens/นาที (input+output รวมกัน)
        # prompt ยาว ~4-5K แล้ว จึงเหลือ output ได้แค่ ~2500 กัน 413 rate_limit
        "name": "Groq-gpt-oss-120b",
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "key_env": "GROQ_API_KEY",
        "model": "openai/gpt-oss-120b",
        "max_tokens": 2500,
    },
    {
        "name": "Groq-gpt-oss-20b",
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "key_env": "GROQ_API_KEY",
        "model": "openai/gpt-oss-20b",
        "max_tokens": 2500,
    },
]

def ask(prompt, good):
    """ไล่ผู้ให้บริการทีละเจ้า · good(ข้อความ) คืนผลที่ใช้ได้ หรือ None = ลองใหม่/ไปเจ้าถัดไป"""
    for p in PROVIDERS:
        key = os.environ.get(p["key_env"])
        if not key:
            print(f"ข้าม {p['name']}: ไม่มี {p['key_env']}")
            continue
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        payload = {"model": p["model"], "messages": [{"role": "user", "content": prompt}],
                   "temperature": 0.3, "max_tokens": p.get("max_tokens", 4000)}
        # ลองซ้ำ 3 ครั้ง: timeout/rate-limit ชั่วคราว รอแล้วลองใหม่ได้
        for attempt in range(3):
            try:
                r = requests.post(p["url"], headers=headers, json=payload, timeout=120)
                status, data = r.status_code, r.json()
            except Exception as ex:
                print(f"{p['name']} error (attempt {attempt+1}):", ex)
                time.sleep(3)
                continue
            if data.get("choices"):
                res = good((data["choices"][0]["message"].get("content") or "").strip())
                if res:
                    print(f"ใช้ {p['name']} ({p['model']}) | {mode_header} | {et_time} ET (offset {et_offset})")
                    return res
                print(f"{p['name']} ตอบไม่ตรงรูปแบบ (attempt {attempt+1})")
                if attempt:
                    break
                continue
            # 413/429 = ติด rate limit ต่อนาที รอแล้วลองใหม่กับ provider เดิม
            if status in (413, 429):
                wait = 20 * (attempt + 1)
                print(f"{p['name']} rate limit ({status}) attempt {attempt+1} รอ {wait}s แล้วลองใหม่")
                time.sleep(wait)
                continue
            # error อื่น (เช่น permission/โควตาหมด) ลองซ้ำไม่ช่วย ข้ามไป provider ถัดไป
            print(f"{p['name']} ใช้ไม่ได้ ({status}):", data.get("error", data))
            break
    return None

def split_message(msg, limit=4000):
    """แบ่งข้อความยาวโดยพยายามตัดที่ท้ายบรรทัด ไม่ตัดกลางประโยค"""
    parts, cur = [], ""
    for line in msg.split("\n"):
        # ถ้าบรรทัดเดียวยาวเกินลิมิต (เกิดยาก) ตัดแบบดิบ
        while len(line) > limit:
            parts.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            if cur:
                parts.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        parts.append(cur)
    return parts

def good_json(t):
    j = botlib.parse_json(t)
    return j if j and (not j["items"] or any(isinstance(x, dict) and str(x.get("n", "")).strip().upper() in src for x in j["items"])) else None     # จับคู่กับต้นฉบับไม่ได้เลย = คำตอบใช้ไม่ได้

ans = ask(prompt_json, good_json)
items = botlib.pick(ans, src) if ans else []
ans = botlib.check_extra(ans, src) if ans else None
sent = False
if ans is not None:
    if not items:
        quiet("ไม่มีข่าวกระทบตลาด")
    parts = split_message(botlib.message(mode_header, f"🇹🇭 {date_str} น. | 🇺🇸 {et_time} ET", items, ans))
    for i, part in enumerate(parts):
        sent = send_telegram(part, True, botlib.buttons(items, SITE) if i == len(parts) - 1 else None) or sent
    if sent:
        try:
            with open(FEED_FILE, "r", encoding="utf-8") as f:
                feed = json.load(f)
        except Exception:
            feed = {}
        with open(FEED_FILE, "w", encoding="utf-8") as f:
            json.dump(botlib.add_round(feed, int(now_utc.timestamp()), mode_header, items, ans), f, ensure_ascii=False, separators=(",", ":"))
else:
    # แบบสำรอง: ทุกเจ้าตอบ JSON ไม่ได้ → ใช้ข้อความแบบเดิม (รอบนี้ไม่มีข่าวเข้าเว็บ)
    text = ask(prompt, lambda t: t or None)
    if text is None:
        raise SystemExit("ลองทุก provider แล้วใช้ไม่ได้เลย")
    for part in split_message(text):
        sent = send_telegram(part) or sent

if not sent:
    raise SystemExit("ส่ง Telegram ไม่สำเร็จ ไม่บันทึกว่าส่งแล้ว รอบหน้าจะลองใหม่")
save_seen(seen)
print("Done")
