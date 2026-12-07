"""ネットにつながずに動く確認。 python -m unittest で実行する。"""
from __future__ import annotations

import sys
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oshikatsu import config, notify, render  # noqa: E402
from oshikatsu.core import JST, classify, extract_ticket_window, match_artists  # noqa: E402

ARTISTS = [{"name": "BE:FIRST", "aliases": ["BE:FIRST", "SOTA"]}, {"name": "HANA", "aliases": ["HANA"]}]
NOW = datetime(2026, 12, 6, 9, 30, tzinfo=JST)


class Classify(unittest.TestCase):
    def test_order(self):
        self.assertEqual(classify("「BE:FIRST LIVE」チケット先行受付のお知らせ"), "ticket")
        self.assertEqual(classify("文化放送「レコメン！」出演決定"), "radio")
        self.assertEqual(classify("「ViVi」2月号 掲載"), "magazine")
        self.assertEqual(classify("New Single 先行配信スタート"), "release")
        self.assertEqual(classify("映画『タイトル』RUI 出演決定"), "release")
        self.assertEqual(classify("お知らせ", "全国ツアーの開催が決定"), "live")
        # ツアーサイトのチケット告知（「チケット」の語が無くても拾う）
        for t in ("SS席アップグレード抽選受付のご案内", "CD封入先行 受付スタート",
                  "BESTY会員／B-Town会員 2次先行（※全公演対象）受付スタート"):
            self.assertEqual(classify(t), "ticket", t)
        self.assertEqual(classify("New Single 先行配信スタート"), "release")

    def test_artists(self):
        self.assertEqual(match_artists("SOTA がラジオに出演", ARTISTS), ["BE:FIRST"])
        self.assertEqual(match_artists("HANABI 大会", ARTISTS), [])
        self.assertEqual(match_artists("HANA 新曲", ARTISTS), ["HANA"])

    def test_tag_reads_only_the_head(self):
        from oshikatsu import store
        from oshikatsu.core import Item
        art = [{"name": "BE:FIRST", "aliases": ["BE:FIRST"]}, {"name": "HANA", "aliases": ["HANA"]}]
        it = Item(id="r", kind="news", title="REIKOがフェスへ出演", url="u", source="bmsg",
                  excerpt="REIKOが出演。" + "あ" * 400 + "これまでにもBE:FIRSTが…また、HANAも")
        self.assertEqual(store.tag_artists(it, {"id": "bmsg"}, art), [])  # 後半で触れただけの名前は拾わない
        it.excerpt = "Team Cのメンバーは、SHUNTO（BE:FIRST）、REIKO。" + "あ" * 400
        self.assertEqual(store.tag_artists(it, {"id": "bmsg"}, art), ["BE:FIRST"])


class Ticket(unittest.TestCase):
    def test_window(self):
        o, c = extract_ticket_window("受付期間：12月1日(月)12:00〜12月8日(月)23:59", NOW)
        self.assertEqual((o, c), ("2026-12-01T12:00+09:00", "2026-12-08T23:59+09:00"))

    def test_words(self):
        o, c = extract_ticket_window("12月10日(木)15:00より受付開始、12月14日(月)23:59まで", NOW)
        self.assertEqual(o, "2026-12-10T15:00+09:00")
        self.assertEqual(c, "2026-12-14T23:59+09:00")

    def test_show_dates_ignored(self):
        self.assertEqual(extract_ticket_window("2027年1月16日(土) OPEN 17:00 / START 18:00", NOW), (None, None))

    def test_next_year(self):
        _, c = extract_ticket_window("1月5日(火)23:59まで", NOW)
        self.assertTrue(c.startswith("2027-01-05"))


def good_cfg():
    return {"artists": [{"name": "BE:FIRST", "color": "#1f6feb"}],
            "sources": [{"id": "a", "type": "rss", "url": "https://example.com/feed/", "artist": "BE:FIRST"},
                        {"id": "b", "type": "youtube", "channel_id": "UChNkqst-cjAoIbXb-ukn_tQ"}]}


class Config(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(config.validate(good_cfg()), [])

    def test_mistakes(self):
        c = good_cfg()
        c["sources"][0]["artist"] = "BEFIRST"
        c["sources"][1]["channel_id"] = "@befirst"
        c["sources"].append({"id": "a", "type": "rsss", "url": "x"})
        c["artists"][0]["color"] = "blue"
        errs = "\n".join(config.validate(c))
        for word in ("BEFIRST", "channel_id", "2回", "type", "色コード"):
            self.assertIn(word, errs)

    def test_real_config(self):
        cfg = config.load(ROOT / "config.yaml")
        self.assertTrue(cfg["site"]["title"])


def item(i, **kw):
    d = {"id": i, "kind": "news", "title": f"title {i}", "url": f"https://example.com/{i}", "source": "s",
         "artists": ["BE:FIRST"], "published": NOW.isoformat(), "category": "ticket"}
    d.update(kw)
    return d


class Notify(unittest.TestCase):
    def test_new_deadline_morning_and_dedupe(self):
        db = {"items": {
            "t1": item("t1", ticket_close=(NOW + timedelta(hours=10)).isoformat()),
            "n1": item("n1", category="other"),
            "e1": item("e1", kind="event", category="tv", start=NOW.replace(hour=20).isoformat()),
            "h1": item("h1", artists=["HANA"]),
        }}
        cfg = {"notify": {"artists": ["BE:FIRST"]}, "site": {"url": "https://example.com/"}}
        msgs = notify.collect(db, cfg, ["t1", "n1", "h1"], NOW)
        titles = [m["title"] for m in msgs]
        self.assertEqual(len(msgs), 3, titles)          # 新着チケット・締切・今日の予定（その他とHANAは送らない）
        self.assertTrue(any("締切" in t for t in titles))
        self.assertTrue(any("今日の予定" in t for t in titles))
        self.assertEqual(notify.collect(db, cfg, ["t1"], NOW), [])  # 2回目は送らない

    def test_cap(self):
        db = {"items": {f"t{i}": item(f"t{i}") for i in range(9)}}
        msgs = notify.collect(db, {"notify": {"morning_hour": None}}, list(db["items"]), NOW)
        self.assertEqual(len(msgs), 5)
        self.assertIn("ほかに 5 件", msgs[-1]["title"])


class Output(unittest.TestCase):
    def test_atom_is_xml(self):
        xml = render.build_atom([item("a&b", title="<A & B>", first_seen=NOW.isoformat())], "T & T", "https://e.com/")
        root = ET.fromstring(xml.encode("utf-8"))
        self.assertEqual(len(root.findall("{http://www.w3.org/2005/Atom}entry")), 1)

    def test_ics_lines_are_short(self):
        ev = item("e", kind="event", start=NOW.isoformat(), title="と" * 80, category="tv")
        for line in render.build_ics([ev], "cal").split("\r\n"):
            self.assertLessEqual(len(line.encode("utf-8")), 75)



class Weekly(unittest.TestCase):
    def test_late_night_and_dedupe(self):
        from oshikatsu import sources, store
        src = {"id": "mb", "type": "weekly", "title": "番組", "artist": "BE:FIRST", "weekday": "土", "time": 1440,
               "minutes": 60, "url": "https://example.com/", "skip": []}
        cfg = {"site": {"past_days": 14, "upcoming_days": 14}}
        items = sources.weekly(src, cfg)
        self.assertTrue(items)
        for it in items:
            self.assertEqual(datetime.fromisoformat(it.start).weekday(), 6)  # 土曜24:00 = 日曜0:00
            self.assertTrue(it.start.endswith("T00:00+09:00"))
        db = {"items": {it.id: dict(it.to_dict(), first_seen=it.start) for it in items}}
        first = items[0]
        db["items"]["cal:1"] = {"id": "cal:1", "kind": "event", "source": "cal", "artists": ["BE:FIRST"],
                                "category": "radio", "start": first.start, "title": "公式の回", "url": "u"}
        store.drop_weekly_duplicates(db, {"mb"})
        self.assertNotIn(first.id, db["items"])
        self.assertEqual(len(db["items"]), len(items))  # 1件消えて、公式の回が残る


class Monthly(unittest.TestCase):
    def test_second_friday_and_name_match(self):
        from oshikatsu import sources, store
        src = {"id": "ann", "type": "weekly", "title": "番組X（局）", "artist": "STARGLOW", "weekday": "金",
               "nth": 2, "time": "24:00", "minutes": 60, "url": "https://example.com/", "match": "番組X"}
        items = sources.weekly(src, {"site": {"past_days": 40, "upcoming_days": 40}})
        for it in items:
            listing = datetime.fromisoformat(it.start) - timedelta(days=1)  # 金曜24:00 = 土曜0:00
            self.assertEqual(listing.weekday(), 4)
            self.assertEqual((listing.day - 1) // 7 + 1, 2)
        # 公式カレンダーが1日ずれた日付で載せていても、番組名が同じなら設定から作った方を消す
        it = items[0]
        db = {"items": {it.id: dict(it.to_dict(), first_seen=it.start),
                        "cal:x": {"id": "cal:x", "kind": "event", "source": "cal", "artists": ["STARGLOW"],
                                  "category": "radio", "title": "番組X（局）",
                                  "start": (datetime.fromisoformat(it.start) - timedelta(days=1)).isoformat()}}}
        store.drop_weekly_duplicates(db, {"ann"}, {"ann": "番組X"})
        self.assertEqual(list(db["items"]), ["cal:x"])


class Manual(unittest.TestCase):
    def test_events_and_check(self):
        from oshikatsu import sources
        src = {"id": "m", "type": "manual", "events": [
            {"date": "2026-11-30", "time": "19:00", "title": "番組（TBS）", "artist": "BE:FIRST", "category": "tv"},
            {"date": "2027-03-20", "end_date": "2027-03-22", "title": "公演", "category": "live"}]}
        a, b = sources.manual(src, {})
        self.assertEqual((a.start, a.all_day, a.artists), ("2026-11-30T19:00+09:00", False, ["BE:FIRST"]))
        self.assertEqual((b.start, b.end, b.all_day), ("2027-03-20T00:00+09:00", "2027-03-22T23:59+09:00", True))
        c = good_cfg()
        c["sources"].append({"id": "m", "type": "manual", "events": [{"title": "日付なし"}, {"date": "2026-11-30", "title": "t", "artist": "X"}]})
        errs = "\n".join(config.validate(c))
        self.assertIn("1 件目", errs)
        self.assertIn("「X」", errs)


class AirEvents(unittest.TestCase):
    def test_read_air_time(self):
        from oshikatsu.core import extract_air_time
        ref = datetime(2026, 12, 4, 10, 0, tzinfo=JST)
        self.assertEqual(extract_air_time("12/9(水) 9:00-11:10 日本テレビ「DayDay.」", ref),
                         ("2026-12-09T09:00+09:00", "2026-12-09T11:10+09:00", False))
        self.assertEqual(extract_air_time("12月14日(日)18:30- TBS系", ref)[:2], ("2026-12-14T18:30+09:00", None))
        self.assertEqual(extract_air_time("1/2(土)25:00-25:30 OA", ref)[:2],
                         ("2027-01-03T01:00+09:00", "2027-01-03T01:30+09:00"))
        self.assertEqual(extract_air_time("開催日：2026年12月21日(月) 会場", ref), ("2026-12-21T00:00+09:00", None, True))
        self.assertIsNone(extract_air_time("【12/2(火)】番組A 19:00 【12/3(水)】番組B 15:00", ref))  # 月まとめは読まない
        self.assertIsNone(extract_air_time("11月29日に出演", ref))

    def test_make_and_drop(self):
        from oshikatsu import store
        from oshikatsu.core import Item
        news = Item(id="n:1", kind="news", title="12/25(金) テレビ朝日系「ミュージックステーション SUPER LIVE 2026」出演",
                    url="u", source="n", artists=["HANA"], published="2026-11-28T10:00+09:00", category="tv",
                    excerpt="12月25日(金)16:30- テレビ朝日系「ミュージックステーション SUPER LIVE 2026」 HANA出演")
        ev = store.news_to_event(news)
        self.assertEqual((ev.id, ev.start, ev.title[:3]), ("n:1#air", "2026-12-25T16:30+09:00", "テレビ"))
        self.assertIsNone(store.news_to_event(Item(id="x", kind="news", title="新曲", url="u", source="n",
                                                   artists=["HANA"], category="release", excerpt="12/9(水) 0:00 配信")))
        sorry = Item(id="s", kind="news", title="2026/11/06 BE:FIRSTを応援してくださる皆様へ", url="u", source="n",
                     artists=["HANA"], category="radio", excerpt="11/7(土)放送 J-WAVE「RADIO DONUTS」")
        self.assertIsNone(store.news_to_event(sorry))  # 番組名の無いお知らせからは作らない
        lead = Item(id="b", kind="news", title="2026/011/09(月)- 『BE:4U』全国 ラジオコメント出演情報", url="u",
                    source="n", artists=["HANA"], category="radio", excerpt="11/9(月) 12:00-16:00 番組")
        self.assertTrue(store.news_to_event(lead).title.startswith("『BE:4U』"))
        db = {"items": {ev.id: ev.to_dict()}}
        store.drop_covered_air_events(db)
        self.assertIn(ev.id, db["items"])  # カレンダーに無ければ残る
        db["items"]["cal:1"] = {"id": "cal:1", "kind": "event", "artists": ["HANA", "BE:FIRST"], "category": "tv",
                                "title": "ミュージックステーションSUPERLIVE2026", "start": "2026-12-25T16:00+09:00"}
        store.drop_covered_air_events(db)
        self.assertEqual(list(db["items"]), ["cal:1"])  # 番組名が同じなので消える


if __name__ == "__main__":
    unittest.main()
