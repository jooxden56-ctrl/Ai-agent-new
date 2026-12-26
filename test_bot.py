"""python -m unittest · ไม่ต่อเน็ต ไม่ส่ง Telegram จริง (requests/feedparser เป็นตัวจำลอง)"""
import contextlib, io, json, os, pathlib, runpy, sys, tempfile, time, types, unittest
import botlib as B

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = {"S1": {"id": "a", "title": "Nvidia gains 3% on new chip", "summary": "Shares rose 3%", "link": "https://www.cnbc.com/x?a=1&b=2", "at": 100},
       "W1": {"id": "b", "title": "Oil <up>", "summary": "", "link": "javascript:alert(1)", "at": None}}
ANS = {"items": [{"n": "W1", "lv": "green", "th": "น้ำมัน <ขึ้น>", "s": "สรุป", "k": ["XOM"]},
                 {"n": "s1", "lv": "red", "th": "Nvidia บวก 3%", "s": "ขึ้น 3% & ไป", "k": ["nvda", "CPI", "ไทย", "TOOLONG", "NVDA"], "dir": "up"},
                 {"n": "S9", "th": "แต่งเอง", "s": "ไม่มีจริง"}, {"n": "S1", "th": "ซ้ำ", "s": "ซ้ำ"}, "x"], "watch": ["CPI", 5], "view": "ผสม"}


class Lib(unittest.TestCase):
    def test_holidays(self):
        self.assertEqual(sorted(B.us_holidays(2026)), ["2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25"])
        self.assertEqual(sorted(B.us_holidays(2027)), ["2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"])
        self.assertNotIn("2027-12-31", B.us_holidays(2028))

    def test_seen_drops_oldest(self):
        s = B.trim_seen(dict.fromkeys(str(i) for i in range(B.SEEN_MAX + 10)))
        self.assertEqual((s[0], len(s)), ("10", B.SEEN_MAX))

    def test_parse(self):
        self.assertEqual(B.parse_json('```json\n{"items":[]}\n```'), {"items": []})
        for bad in ("", "ข่าว", '{"items":1}', '{"items":[', None):
            self.assertIsNone(B.parse_json(bad))

    def test_pick(self):
        r = B.pick(ANS, SRC)
        self.assertEqual([x["id"] for x in r], ["a", "b"])
        self.assertEqual((r[0]["k"], r[0]["dir"], r[0]["src"], r[0]["lv"]), (["NVDA"], "up", "CNBC", 3))
        self.assertEqual(r[1]["u"], "")

    def test_numbers(self):
        src = "Capital One to buy Cars.com for about $993 million, up 12.5% in 2026"
        for ok in ("993 ล้านดอลลาร์", "0.99 พันล้านดอลลาร์", "เกือบ 1 พันล้าน", "12.5% ปี 2026", "2 บริษัท"):
            self.assertEqual(B.bad_numbers(ok, src), [], ok)
        for bad in ("9.93 พันล้านดอลลาร์", "9.93 แบillion", "993 พันล้าน", "13%", "ปี 2027", "5 ล้าน"):
            self.assertTrue(B.bad_numbers(bad, src), bad)
        self.assertEqual(B.values("$1.2B, 5bn, 1,500 barrels")[2], (1500.0, False))
        self.assertTrue(B.garbled("9 แบillion")); self.assertFalse(B.garbled("ซื้อ Cars.com ของNVIDIA"))

    def test_bad_item_dropped(self):
        s = {"S1": {"id": "a", "title": "Deal for $993 million", "link": "", "at": None}}
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(B.pick({"items": [{"n": "S1", "th": "ซื้อ 9.93 พันล้าน", "s": "x"}]}, s), [])
        x = B.check_extra({"view": "มูลค่า 9.93 พันล้าน", "watch": ["CPI", "งบ 50 ล้าน", 3]}, s)
        self.assertEqual((x["view"], x["watch"]), ("", ["CPI"]))

    def test_fresh(self):
        self.assertTrue(B.fresh(None, 1e9)); self.assertTrue(B.fresh(1e9 - 86400, 1e9)); self.assertFalse(B.fresh(1e9 - 5 * 86400, 1e9))

    def test_message(self):
        m = B.message("A&B", "t", B.pick(ANS, SRC), ANS)
        self.assertIn('<a href="https://www.cnbc.com/x?a=1&amp;b=2">Nvidia บวก 3%</a> (NVDA)', m)
        self.assertIn("น้ำมัน &lt;ขึ้น&gt;", m)
        self.assertNotIn("💰", m)

    def test_buttons(self):
        k = B.buttons([{"k": list("ABCDEFGH")}])["inline_keyboard"]
        self.assertEqual([len(x) for x in k], [3, 3, 1])
        self.assertTrue(k[0][0]["url"].endswith("/?stx=A"))
        self.assertEqual(len(B.buttons([{"k": []}])["inline_keyboard"]), 1)

    def test_rounds(self):
        f = B.add_round({"rounds": [{"at": 1, "items": []}]}, 10 ** 9, "h", [{"id": 1}], {})
        self.assertEqual(len(f["rounds"]), 1)
        for i in range(400):
            f = B.add_round(f, 10 ** 9 + i, "h", [{"id": i}], {})
        self.assertEqual(sum(len(r["items"]) for r in f["rounds"]), B.FEED_MAX)
        self.assertEqual(f["rounds"][0]["items"][0]["id"], 399)


class Run(unittest.TestCase):
    """รัน main.py ทั้งไฟล์ในโฟลเดอร์ชั่วคราว"""
    def go(self, reply, tg_ok=True, seen=None, event="repository_dispatch"):
        sent = []

        class R:
            def __init__(s, j, ok=True): s.j, s.ok, s.status_code, s.text, s.content = j, ok, 200 if ok else 400, "err", b""
            def json(s): return s.j

        def post(url, **k):
            if "telegram" in url:
                sent.append(k["json"])
                return R({}, tg_ok)
            return R({"choices": [{"message": {"content": reply(k["json"]["messages"][0]["content"])}}]})
        ent = types.SimpleNamespace(title="Nvidia gains 3%", link="https://www.cnbc.com/a", summary="Shares rose 3%", published_parsed=time.gmtime(), get=lambda k, d="": {"title": "Nvidia gains 3%", "link": "https://www.cnbc.com/a", "summary": "Shares rose 3%"}.get(k, d))
        rq = types.SimpleNamespace(post=post, get=lambda *a, **k: R({}), RequestException=OSError)
        fp = types.SimpleNamespace(parse=lambda *a, **k: types.SimpleNamespace(entries=[ent], bozo=0))
        old, cwd, env = dict(sys.modules), os.getcwd(), dict(os.environ)
        d = tempfile.mkdtemp()
        out, code = io.StringIO(), 0
        try:
            sys.modules.update(requests=rq, feedparser=fp)
            os.environ.update(CEREBRAS_API_KEY="k", GROQ_API_KEY="k", TELEGRAM_BOT_TOKEN="SECRETTOKEN", TELEGRAM_CHAT_ID="1", GITHUB_EVENT_NAME=event)
            os.chdir(d)
            if seen:
                pathlib.Path("sent_news.json").write_text(json.dumps(seen))
            with contextlib.redirect_stdout(out):
                try:
                    runpy.run_path(os.path.join(HERE, "main.py"), run_name="__main__")
                except SystemExit as e:
                    code = e.code or 0
            rd = lambda f: json.loads(pathlib.Path(f).read_text("utf-8")) if os.path.exists(f) else None
            return sent, rd("news_feed.json"), rd("sent_news.json"), code, out.getvalue()
        finally:
            os.chdir(cwd); sys.modules.clear(); sys.modules.update(old); os.environ.clear(); os.environ.update(env)

    OK = staticmethod(lambda p: json.dumps({"items": [{"n": "S1", "lv": "red", "th": "หัว", "s": "ขึ้น 3%", "k": ["NVDA"]}], "watch": [], "view": "v"}))

    def test_ok(self):
        sent, feed, seen, code, _ = self.go(self.OK)
        self.assertEqual((len(sent), code, len(seen)), (1, 0, 1))
        self.assertEqual(sent[0]["parse_mode"], "HTML")
        self.assertIn("inline_keyboard", sent[0]["reply_markup"])
        self.assertEqual(feed["rounds"][0]["items"][0]["k"], ["NVDA"])

    def line(self, sent, why):
        self.assertEqual(len(sent), 1)
        self.assertRegex(sent[0]["text"], r"^\d\d:\d\d " + why + "$")
        self.assertTrue(sent[0]["disable_notification"])

    def test_nothing_matters(self):
        sent, feed, seen, code, _ = self.go(lambda p: '{"items":[]}')
        self.line(sent, "ไม่มีข่าวกระทบตลาด")
        self.assertEqual((feed, len(seen), code), (None, 1, 0))

    def test_no_new(self):
        _, _, seen, _, _ = self.go(self.OK)
        sent, feed, _, code, _ = self.go(self.OK, seen=seen)
        self.line(sent, "ไม่มีข่าวใหม่")
        self.assertEqual((feed, code), (None, 0))

    def test_quiet_backup_round(self):
        sent, _, seen, code, _ = self.go(lambda p: '{"items":[]}', event="schedule")
        self.assertEqual((sent, len(seen), code), ([], 1, 0))

    def test_quiet_line_fails(self):
        sent, _, seen, code, out = self.go(lambda p: '{"items":[]}', tg_ok=False)
        self.assertEqual((len(sent), len(seen), code), (1, 1, 0))
        self.assertNotIn("SECRETTOKEN", out)

    def test_news_has_sound(self):
        self.assertNotIn("disable_notification", self.go(self.OK)[0][0])

    def test_fallback_text(self):
        sent, feed, seen, code, _ = self.go(lambda p: "ข้อความธรรมดา")
        self.assertEqual((sent[0]["text"], "parse_mode" in sent[0], feed, len(seen)), ("ข้อความธรรมดา", False, None, 1))

    def test_telegram_down(self):
        sent, feed, seen, code, out = self.go(self.OK, tg_ok=False)
        self.assertTrue(code)
        self.assertEqual((feed, seen), (None, None))
        self.assertNotIn("SECRETTOKEN", out)


if __name__ == "__main__":
    unittest.main()
