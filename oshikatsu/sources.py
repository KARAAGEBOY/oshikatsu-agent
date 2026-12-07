"""情報源ごとの取り方。新しい種類を足すときは、関数を書いて ADAPTERS に登録する。

どの関数も (source設定, 全体設定) を受け取り、Item のリストを返す。
"""
from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

from .core import (CALENDAR_CATEGORY_MAP, JST, Item, classify, fetch, now_jst,
                   strip_html, to_jst_iso)


# 本文は分類・締切の読み取り・AIまとめにだけ使う（保存も公開もしない）
BODY_LIMIT = 1500


# ---------- RSS（WordPress の公式サイトなど） ----------
def rss(src: dict, cfg: dict) -> list[Item]:
    return _parse_rss(fetch(src["url"]), src)


def _parse_rss(xml: str, src: dict, use_link_as_id: bool = False, hint: str | None = None) -> list[Item]:
    root = ET.fromstring(xml)
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        body = it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or it.findtext("description")
        desc = strip_html(body, BODY_LIMIT)
        guid = link if use_link_as_id else (it.findtext("guid") or link).strip()
        cat = classify(title, desc)
        if cat == "other" and hint:
            cat = hint
        items.append(Item(
            id=f"{src['id']}:{guid}", kind="news", title=title, url=link, source=src["id"],
            published=to_jst_iso(it.findtext("pubDate")), category=cat, excerpt=desc,
        ))
    return items


# ---------- ツアー専用サイト（公式サイトの /tour/<名前>/ 。お知らせが本体のRSSに流れない） ----------
def tour_sites(src: dict, cfg: dict) -> list[Item]:
    """公式サイトのトップから /tour/○○/ へのリンクを探し、それぞれの /feed/ を読む。
    新しいツアーのサイトができても、設定を書き足さずに拾える。"""
    base = src["url"].rstrip("/") + "/"
    html = fetch(base)
    sites = list(dict.fromkeys(re.findall(re.escape(base) + r"tour/[A-Za-z0-9_\-]+/", html)))
    sites = sites[: int(src.get("max_sites", 5))]
    if not sites:
        raise RuntimeError("トップページにツアーサイトへのリンクが見つかりません")
    items: list[Item] = []
    for site in sites:
        try:
            items += _parse_rss(fetch(site + "feed/"), src, use_link_as_id=True, hint="live")
        except Exception as e:  # 終わったツアーのサイトが消えていても、ほかは続ける
            print(f"  {site} は読めませんでした: {str(e)[:80]}")
    return items


# ---------- WordPress REST API（RSS が空のサイト用） ----------
def wp_rest(src: dict, cfg: dict) -> list[Item]:
    url = src["url"] + ("&" if "?" in src["url"] else "?") + "per_page=20&_fields=id,date,link,title,content"
    items = []
    for p in json.loads(fetch(url)):
        title = strip_html(p["title"]["rendered"], 200)
        desc = strip_html(p.get("content", {}).get("rendered"), BODY_LIMIT)
        # URL の /news/<カテゴリ>/<id>/ をヒントにする（live / media / goods など）
        path_cat = urlparse(p["link"]).path.strip("/").split("/")
        hint = {"live": "live", "goods": "goods", "release": "release", "ticket": "ticket"}.get(
            path_cat[1] if len(path_cat) > 2 else "", None)
        cat = classify(title, desc)
        if cat == "other" and hint:
            cat = hint
        items.append(Item(
            id=f"{src['id']}:{p['id']}", kind="news", title=title, url=p["link"], source=src["id"],
            published=to_jst_iso(p["date"]), category=cat, excerpt=desc,
        ))
    return items


# ---------- YouTube チャンネル（公式RSS、APIキー不要） ----------
YT_NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}


def youtube(src: dict, cfg: dict) -> list[Item]:
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={src['channel_id']}"
    root = ET.fromstring(fetch(url))
    items = []
    for e in root.findall("a:entry", YT_NS):
        vid = e.findtext("yt:videoId", namespaces=YT_NS)
        title = e.findtext("a:title", namespaces=YT_NS) or ""
        items.append(Item(
            id=f"{src['id']}:{vid}", kind="video", title=title,
            url=f"https://www.youtube.com/watch?v={vid}", source=src["id"],
            published=to_jst_iso(e.findtext("a:published", namespaces=YT_NS)),
            category="video",
        ))
    return items


# ---------- BMSG 公式カレンダー（出演予定） ----------
def _month_starts(n_ahead: int) -> list[date]:
    """取りに行く月の1日の一覧。公式カレンダーは今月より前の月を出さないので、今月から。"""
    d = now_jst().date().replace(day=1)
    out = [d]
    for _ in range(n_ahead):
        d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
        out.append(d)
    return out


def _extract_events(html: str) -> list[dict]:
    """ページに埋め込まれた予定データ（JSON）を取り出す。"""
    dec = json.JSONDecoder()
    found = {}
    for text in (html, html.replace('\\"', '"')):  # エスケープされている場合にも対応
        for m in re.finditer(r'\{"__typename":"events_with_month"', text):
            try:
                obj, _ = dec.raw_decode(text, m.start())
            except json.JSONDecodeError:
                continue
            found[obj["id"]] = obj
        if found:
            break
    return list(found.values())


def bmsg_calendar(src: dict, cfg: dict) -> list[Item]:
    items = []
    for month in _month_starts(int(src.get("months_ahead", 1))):
        html = fetch(f"{src['url'].rstrip('/')}/?date={month.isoformat()}")
        for ev in _extract_events(html):
            if ev.get("status") != "published":
                continue
            names = [a["artist"]["name"] for a in ev.get("event_artists", []) if a.get("artist")]
            start = to_jst_iso(ev.get("start_at"))
            end = to_jst_iso(ev.get("end_at"))
            # 0:00 開始で終了時刻が日付の終わりなら「終日」（雑誌の発売日など）
            all_day = bool(start and start[11:16] == "00:00" and (not end or end[11:16] in ("23:59", "00:00")))
            cat_name = (ev.get("event_category") or {}).get("title", "")
            title = ev.get("title") or ""
            if ev.get("sub_title"):
                title = f"{title} {ev['sub_title']}"
            if cat_name == "BIRTHDAY" and "誕生日" not in title:
                title = f"{title} 誕生日"
            excerpt = strip_html(ev.get("content"))
            if ev.get("location"):
                excerpt = f"会場: {ev['location']} / {excerpt}"
            items.append(Item(
                id=f"{src['id']}:{ev['id']}", kind="event", title=title,
                url=ev.get("link_url") or src["url"], source=src["id"], artists=names,
                start=start, end=end, all_day=all_day,
                category=CALENDAR_CATEGORY_MAP.get(cat_name, classify(title, excerpt)),
                excerpt=excerpt,
            ))
    return items


WEEKDAYS = "月火水木金土日"


def weekly(src: dict, cfg: dict) -> list[Item]:
    """公式カレンダーに載らない毎週のレギュラー番組を、設定から予定にする（どこにも取りに行かない）。

    時刻はラジオ欄の書き方どおり 24:00〜29:59 も書ける（土曜 24:00 = 日曜 0:00）。
    """
    from datetime import datetime
    from .core import JST
    wd = WEEKDAYS.index(str(src["weekday"])[0])
    t = src["time"]
    hh, mm = divmod(t, 60) if isinstance(t, int) else (int(x) for x in str(t).split(":"))
    minutes = int(src.get("minutes", 60))
    site = cfg.get("site") or {}
    today = now_jst().date()
    first = today - timedelta(days=int(site.get("past_days", 14)))
    last = today + timedelta(days=int(site.get("upcoming_days", 14)))
    until = date.fromisoformat(str(src["until"])) if src.get("until") else None
    skip = {str(d) for d in src.get("skip") or []}
    nth = int(src["nth"]) if src.get("nth") else None  # 2 なら「毎月第2○曜」だけ
    items = []
    day = first + timedelta(days=(wd - first.weekday()) % 7)
    while day <= last:
        if not (until and day > until) and day.isoformat() not in skip                 and not (nth and (day.day - 1) // 7 + 1 != nth):
            start = datetime(day.year, day.month, day.day, tzinfo=JST) + timedelta(hours=hh, minutes=mm)
            items.append(Item(
                id=f"{src['id']}:{day.isoformat()}", kind="event", title=src["title"],
                url=src.get("url", ""), source=src["id"], artists=[src["artist"]] if src.get("artist") else [],
                start=start.isoformat(timespec="minutes"),
                end=(start + timedelta(minutes=minutes)).isoformat(timespec="minutes"),
                category=src.get("category", "radio"), excerpt="毎週のレギュラー番組",
            ))
        day += timedelta(days=7)
    return items



def _as_list(v) -> list[str]:
    return [] if not v else [str(x) for x in v] if isinstance(v, list) else [str(v)]


# ---------- 日付を決めて自分で書く予定（取り逃した回・公式サイトに載らない発表など） ----------
def manual(src: dict, cfg: dict) -> list[Item]:
    items = []
    for ev in src.get("events") or []:
        day = date.fromisoformat(str(ev["date"]))
        t = ev.get("time")
        if t is None:
            start, all_day = f"{day.isoformat()}T00:00+09:00", True
        else:
            hh, mm = divmod(t, 60) if isinstance(t, int) else map(int, str(t).split(":"))
            start, all_day = (datetime(day.year, day.month, day.day, tzinfo=JST) + timedelta(hours=hh, minutes=mm)
                              ).isoformat(timespec="minutes"), False
        end = None
        if ev.get("end_date"):
            end = f"{date.fromisoformat(str(ev['end_date'])).isoformat()}T23:59+09:00"
        key = hashlib.sha1(f"{ev['date']}{ev['title']}".encode()).hexdigest()[:8]
        items.append(Item(
            id=f"{src['id']}:{day.isoformat()}:{key}", kind="event", title=ev["title"],
            url=ev.get("url") or src.get("url") or "", source=src["id"],
            artists=_as_list(ev.get("artist")),
            start=start, end=end, all_day=all_day,
            category=ev.get("category") or classify(ev["title"]), excerpt=ev.get("note", ""),
        ))
    return items


# ---------- RSS の無いページ（中身が変わったら「更新」として出す） ----------
def page_watch(src: dict, cfg: dict) -> list[Item]:
    html = fetch(src["url"])
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    page_title = strip_html(m.group(1), 120) if m else ""
    html = re.sub(r"<(script|style|noscript).*?</>", " ", html, flags=re.S | re.I)
    text = strip_html(html, 20000)
    key = hashlib.sha1(text.encode()).hexdigest()[:10]
    return [Item(
        id=f"{src['id']}:{key}", kind="news", title="：".join(x for x in (src.get("title"), page_title) if x) or f"{src['url']} が更新されました",
        url=src["url"], source=src["id"], published=None,
        category=src.get("category") or classify(text[:300]), excerpt=text[:BODY_LIMIT],
    )]

ADAPTERS = {"rss": rss, "tour_sites": tour_sites, "wp_rest": wp_rest, "youtube": youtube, "bmsg_calendar": bmsg_calendar, "weekly": weekly,
            "manual": manual, "page_watch": page_watch}
