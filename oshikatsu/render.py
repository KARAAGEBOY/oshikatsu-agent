"""貯めた項目から、見る用のページ（docs/）を作る。

- docs/index.html        スマホで見るダッシュボード
- docs/calendar/*.ics    スマホのカレンダーに「購読」で追加できる予定表
- docs/items.json        ほかのツールから使える一覧データ
- docs/feed/*.xml        フィードリーダー用（Atom）
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from .core import CATEGORY_LABELS, now_jst

WEEK = "月火水木金土日"


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "artist"


def _fmt(iso: str | None, all_day: bool = False) -> str:
    if not iso:
        return ""
    dt = datetime.fromisoformat(iso)
    s = f"{dt.month}/{dt.day}({WEEK[dt.weekday()]})"
    return s if all_day else f"{s} {dt:%H:%M}"


def _md_to_html(md: str) -> str:
    out, in_list = [], False
    for line in md.splitlines():
        line = line.rstrip()
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>"); in_list = True
            out.append(f"<li>{html.escape(line[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>"); in_list = False
        if line.startswith("#"):
            out.append(f"<h3>{html.escape(line.lstrip('#').strip())}</h3>")
        elif line:
            out.append(f"<p>{html.escape(line)}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def _deadline_badge(d: dict, now: datetime) -> tuple[str, int]:
    """チケットの受付状況のバッジと、並べ替え用の順位（小さいほど急ぎ）。"""
    o = datetime.fromisoformat(d["ticket_open"]) if d.get("ticket_open") else None
    c = datetime.fromisoformat(d["ticket_close"]) if d.get("ticket_close") else None
    if c and c >= now:
        left = (c.date() - now.date()).days
        when = "今日" if left == 0 else "明日" if left == 1 else f"あと{left}日"
        urgent = " urgent" if left <= 2 else ""
        return f'<span class="dl{urgent}">締切 {_fmt(c.isoformat())}（{when}）</span>', 0
    if o and o > now:
        return f'<span class="dl soon">受付開始 {_fmt(o.isoformat())}</span>', 1
    if c and c < now:
        return '<span class="dl over">受付終了</span>', 3
    return "", 2


def _row(d: dict, colors: dict, now: datetime, new_hours: int = 24, time_only: bool = False) -> str:
    if d["kind"] == "event":
        if time_only:
            when = "終日" if d.get("all_day") else datetime.fromisoformat(d["start"]).strftime("%H:%M")
        else:
            when = _fmt(d.get("start"), d.get("all_day"))
    else:
        when = _fmt(d.get("published"))
    artists = d.get("artists") or []
    chips = "".join(f'<span class="who" style="--c:{colors.get(a, "#888")}">{html.escape(a)}</span>' for a in artists)
    cat = CATEGORY_LABELS.get(d.get("category"), "その他")
    is_new = d.get("first_seen") and now - datetime.fromisoformat(d["first_seen"]) < timedelta(hours=new_hours)
    if d["kind"] == "event" and d.get("start") and datetime.fromisoformat(d["start"]) < now:
        is_new = False  # 終わった予定に NEW は付けない
    new = '<span class="new">NEW</span>' if is_new else ""
    badge = _deadline_badge(d, now)[0] if d.get("category") == "ticket" else ""
    return (f'<li data-artists="{html.escape("|".join(artists))}" class="k-{d.get("category")}">'
            f'<div class="meta"><time>{when}</time><span class="cat c-{d.get("category")}">{cat}</span>{chips}{new}{badge}</div>'
            f'<a href="{html.escape(d["url"])}" target="_blank" rel="noopener">{html.escape(d["title"])}</a></li>')


def _by_day(events: list[dict], colors: dict, now: datetime) -> list[str]:
    rows, cur = [], None
    for d in events:
        day = datetime.fromisoformat(d["start"]).date()
        if day != cur:
            cur = day
            label = "今日" if day == now.date() else "明日" if day == now.date() + timedelta(days=1) else ""
            wd = WEEK[day.weekday()]
            cls = " sat" if wd == "土" else " sun" if wd == "日" else ""
            rows.append(f'<li class="day{cls}">{day.month}/{day.day}({wd}){" " + label if label else ""}</li>')
        rows.append(_row(d, colors, now, time_only=True))
    return rows


def _section(title: str, rows: list[str], empty: str, sid: str) -> str:
    body = "\n".join(rows) if rows else f'<li class="empty">{empty}</li>'
    return f'<section id="{sid}"><h2>{title} <span class="n"></span></h2><ul class="list">{body}</ul></section>'


def build_html(db: dict, cfg: dict) -> str:
    site = cfg["site"]
    now = now_jst()
    artists = sorted(cfg["artists"], key=lambda a: not a.get("focus"))
    colors = {a["name"]: a.get("color", "#888") for a in artists}
    items = list(db["items"].values())

    today_end = now.replace(hour=23, minute=59)
    tomorrow_end = today_end + timedelta(days=1)
    horizon = now + timedelta(days=int(site.get("upcoming_days", 14)))
    new_from = now - timedelta(days=int(site.get("new_days", 7)))

    def t(d, key):
        return datetime.fromisoformat(d[key]) if d.get(key) else None

    events = sorted((d for d in items if d["kind"] == "event"), key=lambda d: d.get("start") or "")
    # 今日・明日: まだ終わっていない予定（終日の予定は日付で判定）
    soon = [d for d in events if t(d, "start") and t(d, "start") <= tomorrow_end
            and (t(d, "end") or t(d, "start") + timedelta(hours=2)) >= now]
    later = [d for d in events if t(d, "start") and tomorrow_end < t(d, "start") <= horizon]
    # 最近の活動: もう終わった予定を、新しい日から順に
    past_from = (now - timedelta(days=int(site.get("past_days", 14)))).replace(hour=0, minute=0)
    past = [d for d in events if t(d, "start") and past_from <= t(d, "start")
            and (t(d, "end") or t(d, "start") + timedelta(hours=2)) < now
            and d.get("category") != "birthday"]
    past.sort(key=lambda d: (-t(d, "start").toordinal(), d["start"]))
    tickets = [d for d in items if d.get("category") == "ticket" and d["kind"] == "news"
               and ((t(d, "published") and t(d, "published") >= now - timedelta(days=30))
                    or (t(d, "ticket_close") and t(d, "ticket_close") >= now))]
    tickets.sort(key=lambda d: (_deadline_badge(d, now)[1], d.get("ticket_close") or "",
                                "" if d.get("ticket_close") else d.get("published", "")))
    birthdays = [d for d in soon if d.get("category") == "birthday" and t(d, "start").date() == now.date()]
    news = sorted((d for d in items if d["kind"] == "news" and d.get("category") != "ticket"
                   and t(d, "published") and t(d, "published") >= new_from),
                  key=lambda d: d["published"], reverse=True)
    videos = sorted((d for d in items if d["kind"] == "video" and t(d, "published") and t(d, "published") >= new_from),
                    key=lambda d: d["published"], reverse=True)

    digest = db.get("digest")
    digest_html = ""
    if digest and digest.get("text"):
        digest_html = (f'<section id="digest" class="digest"><h2>AIまとめ</h2>{_md_to_html(digest["text"])}'
                       f'<p class="note">{_fmt(digest["generated_at"])} 時点 / 公式情報のみから自動生成。必ずリンク先で確認してください。</p></section>')

    filters = '<button class="f on" data-f="">すべて</button>' + "".join(
        f'<button class="f" data-f="{html.escape(a["name"])}" style="--c:{a.get("color", "#888")}">{html.escape(a["name"])}</button>'
        for a in artists)
    cal_rows = [("全員", "all")] + [(a["name"], slug(a["name"])) for a in artists]
    cal_links = "".join(
        f'<li class="cal" data-ics="calendar/{s}.ics"><b>{html.escape(n)}</b>'
        f'<a class="btn ios">iPhone に追加</a><a class="btn g" target="_blank" rel="noopener">Google に追加</a>'
        f'<button class="btn copy">URLをコピー</button></li>' for n, s in cal_rows)
    feed_links = '<a href="feed/all.xml">全員</a>' + "".join(
        f' <a href="feed/{slug(a["name"])}.xml">{html.escape(a["name"])}</a>' for a in artists)
    status = db.get("source_status", {})
    failed = [k for k, v in status.items() if not v.get("ok")]
    warn = f'<p class="warn">取得に失敗した情報源: {html.escape(", ".join(failed))}</p>' if failed else ""
    r = lambda rows: [_row(d, colors, now) for d in rows]
    bday = ""
    if birthdays:
        names = "、".join(f'{html.escape(d["title"].replace(" 誕生日", ""))}（{html.escape("・".join(d.get("artists") or []))}）'
                         for d in birthdays)
        bday = f'<p class="bday">今日は {names} の誕生日です</p>'

    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(site["title"])}</title>
<meta name="description" content="{html.escape(site.get("description", ""))}">
<meta name="theme-color" content="#1d1d1f">
<link rel="manifest" href="manifest.webmanifest">
<link rel="alternate" type="application/atom+xml" title="{html.escape(site["title"])}" href="feed/all.xml">
<link rel="icon" href="icon-192.png">
<link rel="apple-touch-icon" href="icon-180.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="推し活">
<meta property="og:title" content="{html.escape(site["title"])}">
<meta property="og:description" content="{html.escape(site.get("description", ""))}">
<style>
:root{{--bg:#fafaf7;--fg:#1d1d1f;--sub:#6e6e73;--line:#e5e5e0;--card:#fff}}
@media (prefers-color-scheme:dark){{:root{{--bg:#111;--fg:#eee;--sub:#999;--line:#2a2a2a;--card:#1a1a1a}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.6 system-ui,-apple-system,"Hiragino Sans","Noto Sans JP",sans-serif}}
main{{max-width:760px;margin:0 auto;padding:16px}}
header h1{{font-size:20px;margin:8px 0 2px}}.unoff{{font-size:12px}}header p{{margin:0;color:var(--sub);font-size:13px}}
.filters{{position:sticky;top:0;background:var(--bg);padding:10px 0;display:flex;gap:6px;flex-wrap:wrap;z-index:1}}
.f{{border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:999px;padding:4px 12px;font-size:13px;cursor:pointer}}
.f.on{{background:var(--c,var(--fg));border-color:var(--c,var(--fg));color:#fff}}
section{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin:12px 0}}
h2{{font-size:16px;margin:0 0 6px}}h3{{font-size:14px;margin:10px 0 4px}}
.list{{list-style:none;margin:0;padding:0}}.list li{{padding:8px 0;border-top:1px solid var(--line)}}.list li:first-child{{border-top:0}}
.list a{{color:var(--fg);text-decoration:none}}.list a:hover{{text-decoration:underline}}
.meta{{display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:12px;color:var(--sub);margin-bottom:2px}}
.cat{{border:1px solid var(--line);border-radius:4px;padding:0 5px}}.c-ticket{{border-color:#cf222e;color:#cf222e;font-weight:600}}.c-birthday{{border-color:#db61a2;color:#db61a2}}
.who{{background:var(--c);color:#fff;border-radius:4px;padding:0 6px}}
.new{{color:#cf222e;font-weight:700}}.empty{{color:var(--sub)}}
.digest ul{{padding-left:18px;margin:4px 0}}.note,.warn{{font-size:12px;color:var(--sub)}}.warn{{color:#cf222e}}
footer{{font-size:12px;color:var(--sub);margin:20px 0}}footer a{{color:var(--sub)}}
.day{{font-weight:700;font-size:13px;padding:10px 0 2px!important;border-top:0!important;color:var(--fg)}}
.day.sat{{color:#1f6feb}}.day.sun{{color:#cf222e}}
.dl{{border-radius:4px;padding:0 6px;background:#fff1f0;color:#cf222e;font-weight:600}}
.dl.urgent{{background:#cf222e;color:#fff}}.dl.soon{{background:#eef6ff;color:#1f6feb}}.dl.over{{background:transparent;color:var(--sub);font-weight:400}}
.k-birthday a{{font-weight:600}}
.bday{{background:linear-gradient(90deg,#fde2ef,#fff4d6);color:#7a2850;border-radius:12px;padding:10px 14px;margin:12px 0;font-weight:600}}
.hide{{display:none!important}}
.tools{{display:flex;gap:8px;align-items:center;margin-top:8px}}
#q{{flex:1;border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:8px;padding:6px 10px;font-size:14px}}
.jump{{display:flex;gap:10px;font-size:12px;overflow-x:auto;white-space:nowrap;padding-bottom:2px}}.jump a{{color:var(--sub)}}
h2 .n{{font-weight:400;color:var(--sub);font-size:13px}}
.stale{{background:#fff8c5;color:#7d4e00;border-radius:8px;padding:8px 12px;font-size:13px}}
.cals{{list-style:none;padding:0;margin:6px 0}}.cal{{display:flex;gap:6px;align-items:center;flex-wrap:wrap;padding:4px 0}}.cal b{{flex-basis:100%;font-size:14px}}
.btn{{border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:6px;padding:2px 8px;font-size:12px;cursor:pointer;text-decoration:none}}
</style></head><body data-base="{html.escape(site.get("url") or "")}"><main>
<header><h1>{html.escape(site["title"])}</h1><p>{html.escape(site.get("description", ""))}<br><span class="unoff">非公式のファンツールです。各アーティスト・事務所とは関係ありません。</span><br>最終更新 <time id="upd" datetime="{now.isoformat(timespec="minutes")}">{_fmt(now.isoformat())}</time></p></header>
<div class="filters">{filters}</div>
<nav class="jump"><a href="#soon">今日・明日</a><a href="#tickets">チケット</a><a href="#later">これから</a><a href="#past">最近の活動</a><a href="#news">ニュース</a><a href="#videos">動画</a><a href="#subscribe">カレンダー登録</a></nav>
<div class="tools"><input id="q" type="search" placeholder="キーワードで絞り込む（例: ラジオ、MV、メンバー名）"></div>
<p class="stale hide" id="stale">しばらく更新されていません。GitHub の Actions が止まっていないか確かめてください。</p>
{warn}
{bday}
{digest_html}
{_section("今日・明日", _by_day(soon, colors, now), "予定はありません", "soon")}
{_section("チケット・受付", r(tickets), "ありません", "tickets")}
{_section(f"これからの予定（{site.get('upcoming_days', 14)}日先まで）", _by_day(later, colors, now), "予定はありません", "later")}
{_section(f"最近の活動（{site.get('past_days', 14)}日前まで）", _by_day(past, colors, now), "ありません", "past")}
{_section(f"新着ニュース（{site.get('new_days', 7)}日分）", r(news), "ありません", "news")}
{_section(f"新着動画（{site.get('new_days', 7)}日分）", r(videos), "ありません", "videos")}
<section id="subscribe"><h2>カレンダーに登録</h2>
<p class="note">予定とチケットの締切が、スマホのカレンダーに自動で入ります（購読なので、こちらの更新に合わせて増えます）。</p>
<ul class="cals">{cal_links}</ul></section>
<footer>
<p>スマホではブラウザの「ホーム画面に追加」で、アプリのように開けます。</p>
<p>フィードリーダーで読む（Atom）: {feed_links}</p>
<p>情報は各公式サイト・BMSG公式カレンダー・公式YouTubeから自動で集めています（毎週のレギュラー番組は設定から作っているので、休みの回などは番組の公式ページで確かめてください）。タイトルとリンクのみ掲載し、内容は必ずリンク先の公式情報で確認してください。非公式のファンツールで、各アーティスト・事務所とは関係ありません。</p>
</footer>
</main>
<script>
const $=(q,el=document)=>[...el.querySelectorAll(q)];
let artist='', word='';
function apply(){{
  const w=word.trim().toLowerCase();
  $('.list li[data-artists]').forEach(li=>{{
    const okA=!artist || li.dataset.artists.split('|').includes(artist);
    const okW=!w || li.textContent.toLowerCase().includes(w);
    li.classList.toggle('hide', !(okA&&okW));
  }});
  $('.list .day').forEach(h=>{{
    let n=h.nextElementSibling, any=false;
    while(n && !n.classList.contains('day')){{ if(n.dataset.artists!==undefined && !n.classList.contains('hide')) any=true; n=n.nextElementSibling; }}
    h.classList.toggle('hide', !any);
  }});
  $('.list').forEach(ul=>{{
    const rows=$('li[data-artists]',ul), vis=rows.filter(li=>!li.classList.contains('hide')).length;
    const n=ul.parentElement.querySelector('h2 .n'); if(n) n.textContent=rows.length?`${{vis}}件`:'';
    if(!rows.length) return;
    let e=ul.querySelector('.none');
    if(!e){{e=document.createElement('li');e.className='empty none';e.textContent='該当なし';ul.appendChild(e);}}
    e.classList.toggle('hide', vis>0);
  }});
  $('.f').forEach(x=>x.classList.toggle('on', x.dataset.f===artist));
}}
function setArtist(a){{
  artist=a; try{{localStorage.setItem('oshi',a)}}catch(e){{}}
  history.replaceState(null,'',a?'#a='+encodeURIComponent(a):location.pathname);
  apply();
}}
$('.f').forEach(b=>b.onclick=()=>setArtist(b.dataset.f));
document.getElementById('q').oninput=e=>{{word=e.target.value;apply();}};
const fromHash=decodeURIComponent((location.hash.match(/^#a=(.+)/)||[])[1]||'');
let saved=''; try{{saved=localStorage.getItem('oshi')||''}}catch(e){{}}
const start=fromHash||saved;
artist=$('.f').some(b=>b.dataset.f===start)?start:''; apply();
// 最終更新からの時間
const upd=new Date(document.getElementById('upd').getAttribute('datetime')), hrs=(Date.now()-upd)/36e5;
document.getElementById('upd').textContent+=hrs<1?'（1時間以内）':`（${{Math.floor(hrs)}}時間前）`;
document.getElementById('stale').classList.toggle('hide', hrs<9);
// カレンダー登録のボタン
const base=document.body.dataset.base||location.href.replace(/[#?].*$/,'').replace(/[^/]*$/,'');
$('.cal').forEach(li=>{{
  const url=base+li.dataset.ics, webcal=url.replace(/^https?:/,'webcal:');
  li.querySelector('.ios').href=webcal;
  li.querySelector('.g').href='https://calendar.google.com/calendar/render?cid='+encodeURIComponent(webcal);
  li.querySelector('.copy').onclick=async e=>{{
    try{{await navigator.clipboard.writeText(url); e.target.textContent='コピーしました';}}
    catch(_){{prompt('このURLをコピーしてください',url);}}
  }};
}});
</script></body></html>"""


# ---------- iCalendar ----------
def _ics_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _ics_dt(iso: str, all_day: bool) -> str:
    dt = datetime.fromisoformat(iso)
    return f";VALUE=DATE:{dt:%Y%m%d}" if all_day else f";TZID=Asia/Tokyo:{dt:%Y%m%dT%H%M%S}"


def _fold(line: str) -> str:
    """iCalendar は1行75バイトまで。長い行は折り返す。"""
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode("utf-8")) > 73:
            out.append(cur); cur = " " + ch
        else:
            cur += ch
    out.append(cur)
    return "\r\n".join(out)


def build_ics(events: list[dict], name: str) -> str:
    stamp = now_jst().strftime("%Y%m%dT%H%M%S")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//oshikatsu-agent//JA", "CALSCALE:GREGORIAN",
             f"X-WR-CALNAME:{_ics_escape(name)}", "X-WR-TIMEZONE:Asia/Tokyo",
             "BEGIN:VTIMEZONE", "TZID:Asia/Tokyo", "BEGIN:STANDARD", "DTSTART:19700101T000000",
             "TZOFFSETFROM:+0900", "TZOFFSETTO:+0900", "TZNAME:JST", "END:STANDARD", "END:VTIMEZONE"]
    for d in events:
        if not d.get("start"):
            continue
        all_day = d.get("all_day")
        start = datetime.fromisoformat(d["start"])
        end = datetime.fromisoformat(d["end"]) if d.get("end") else start + timedelta(hours=1)
        if all_day:
            end = start + timedelta(days=1)
        elif end <= start:
            end = start + timedelta(hours=1)
        who = "・".join(d.get("artists") or [])
        lines += ["BEGIN:VEVENT", f"UID:{re.sub(r'[^A-Za-z0-9-]', '-', d['id'])}@oshikatsu-agent",
                  f"DTSTAMP:{stamp}",
                  f"DTSTART{_ics_dt(start.isoformat(), all_day)}", f"DTEND{_ics_dt(end.isoformat(), all_day)}",
                  f"SUMMARY:{_ics_escape(f'[{who}] {d['title']}' if who else d['title'])}",
                  f"DESCRIPTION:{_ics_escape(CATEGORY_LABELS.get(d.get('category'), '') + ' ' + d['url'])}",
                  f"URL:{d['url']}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"


def _deadline_events(items: list[dict]) -> list[dict]:
    """チケットの締切を、カレンダー用の30分の予定にする。"""
    out = []
    for d in items:
        if d.get("category") == "ticket" and d.get("ticket_close"):
            c = datetime.fromisoformat(d["ticket_close"])
            out.append(dict(d, id=d["id"] + ":close", title=f'締切: {d["title"]}', kind="event",
                            start=(c - timedelta(minutes=30)).isoformat(timespec="minutes"),
                            end=c.isoformat(timespec="minutes"), all_day=False))
    return out


# ---------- Atom フィード ----------
def build_atom(items: list[dict], title: str, page_url: str | None) -> str:
    esc = html.escape
    upd = now_jst().isoformat(timespec="seconds")
    base = page_url or ""
    entries = []
    for d in items:
        when = d.get("first_seen") or d.get("published") or upd
        when = datetime.fromisoformat(when).isoformat(timespec="seconds")
        who = "・".join(d.get("artists") or [])
        cat = CATEGORY_LABELS.get(d.get("category"), "")
        extra = f"（{_fmt(d['start'], d.get('all_day'))}）" if d["kind"] == "event" and d.get("start") else ""
        entries.append(
            f"<entry><id>tag:oshikatsu-agent,2026:{quote(d['id'], safe='')}</id><title>{esc(f'[{who}] ' if who else '')}{esc(d['title'])}{esc(extra)}</title>"
            f"<link href=\"{esc(d['url'])}\"/><updated>{when}</updated><category term=\"{esc(cat)}\"/>"
            f"<summary>{esc(cat)} / {esc(who)}</summary></entry>")
    self_link = f'<link href="{esc(base)}"/>' if base else ""
    return ('<?xml version="1.0" encoding="utf-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom">'
            f"<title>{esc(title)}</title><id>tag:oshikatsu-agent,2026:feed:{quote(title, safe='')}</id>{self_link}<updated>{upd}</updated>"
            "<author><name>oshikatsu-agent</name></author>" + "".join(entries) + "</feed>\n")


ASSETS = Path(__file__).parent / "assets"


def write_all(db: dict, cfg: dict, out: Path) -> None:
    (out / "calendar").mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(build_html(db, cfg), encoding="utf-8")
    for f in ASSETS.glob("*"):  # アイコンとホーム画面用の設定
        (out / f.name).write_bytes(f.read_bytes())
    manifest = {"name": cfg["site"]["title"], "short_name": "推し活", "start_url": ".", "display": "standalone",
                "background_color": "#fafaf7", "theme_color": "#1d1d1f",
                "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
                          {"src": "icon-512.png", "sizes": "512x512", "type": "image/png"}]}
    (out / "manifest.webmanifest").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    events = sorted([d for d in db["items"].values() if d["kind"] == "event"] + _deadline_events(list(db["items"].values())),
                    key=lambda d: d.get("start") or "")
    title = cfg["site"]["title"]
    (out / "calendar" / "all.ics").write_text(build_ics(events, title), encoding="utf-8", newline="")
    for a in cfg["artists"]:
        mine = [d for d in events if a["name"] in (d.get("artists") or [])]
        (out / "calendar" / f"{slug(a['name'])}.ics").write_text(build_ics(mine, f"{a['name']}（{title}）"),
                                                                encoding="utf-8", newline="")
    # フィード: 初めて見た順に新しいもの60件（予定は見つけた時点で1件）
    (out / "feed").mkdir(exist_ok=True)
    allitems = sorted(db["items"].values(), key=lambda d: d.get("first_seen") or "", reverse=True)
    page = cfg["site"].get("url")
    (out / "feed" / "all.xml").write_text(build_atom(allitems[:60], title, page), encoding="utf-8")
    for a in cfg["artists"]:
        mine = [d for d in allitems if a["name"] in (d.get("artists") or [])][:60]
        (out / "feed" / f"{slug(a['name'])}.xml").write_text(build_atom(mine, f"{a['name']}（{title}）", page),
                                                             encoding="utf-8")
    public = [{k: v for k, v in d.items() if k != "excerpt"} for d in db["items"].values()]
    public.sort(key=lambda d: d.get("start") or d.get("published") or "", reverse=True)
    (out / "items.json").write_text(json.dumps({"generated_at": now_jst().isoformat(timespec="minutes"),
                                                "items": public}, ensure_ascii=False, indent=1), encoding="utf-8")
