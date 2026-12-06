"""スマホへのお知らせ（任意）。

送り先は2つから選べる（両方でもよい）。どちらも GitHub の Secrets に入れる。
  - NTFY_TOPIC          : ntfy（https://ntfy.sh）のトピック名。スマホに ntfy アプリを入れて同じ名前を購読する。
                          アカウント不要・無料。名前を知っている人は誰でも読めるので、推測されにくい長い名前にする
  - DISCORD_WEBHOOK_URL : Discord のチャンネルの Webhook URL

送るもの（config.yaml の notify で変えられる）:
  1. 新しく見つけた告知のうち、決めた種類（既定: チケット・ライブ・リリース）
  2. チケットの締切が近づいたとき（既定: 24時間前）
  3. 毎朝1回、今日の予定（既定: 7時以降の最初の実行）

同じお知らせを2回送らないよう、送ったものは data/items.json の notified に記録する。
"""
from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime, timedelta

from .core import CATEGORY_LABELS, USER_AGENT, now_jst

DEFAULTS = {"categories": ["ticket", "live", "release"], "deadline_hours": 24,
            "morning_hour": 7, "max_per_run": 5, "artists": None}
WEEK = "月火水木金土日"


def _settings(cfg: dict) -> dict:
    s = dict(DEFAULTS)
    s.update(cfg.get("notify") or {})
    return s


def _hm(iso: str) -> str:
    dt = datetime.fromisoformat(iso)
    return f"{dt.month}/{dt.day}({WEEK[dt.weekday()]}) {dt:%H:%M}"


def _who(d: dict) -> str:
    return "・".join(d.get("artists") or [])


def collect(db: dict, cfg: dict, new_ids: list[str], now: datetime | None = None) -> list[dict]:
    """今回送るお知らせを作る（送った記録もここで付ける）。"""
    s = _settings(cfg)
    now = now or now_jst()
    sent = db.setdefault("notified", {})
    stamp = now.isoformat(timespec="minutes")
    want = set(s["artists"]) if s["artists"] else None
    items = db["items"]

    def ok(d):
        return not want or set(d.get("artists") or []) & want

    out: list[dict] = []

    # 1. 新しい告知
    fresh = [items[i] for i in new_ids if i in items and items[i].get("category") in s["categories"] and ok(items[i])]
    fresh.sort(key=lambda d: (d.get("category") != "ticket", d.get("published") or d.get("start") or ""))
    for d in fresh:
        key = f"new:{d['id']}"
        if key in sent:
            continue
        sent[key] = stamp
        cat = CATEGORY_LABELS.get(d.get("category"), "")
        when = f"（{_hm(d['start'])}）" if d.get("kind") == "event" and d.get("start") else ""
        out.append({"title": f"【{cat}】{_who(d)}", "message": d["title"] + when, "url": d["url"],
                    "priority": 4 if d.get("category") == "ticket" else 3, "tags": ["new"]})

    # 2. チケットの締切が近い
    limit = now + timedelta(hours=int(s["deadline_hours"]))
    for d in items.values():
        c = d.get("ticket_close")
        if d.get("category") != "ticket" or not c or not ok(d):
            continue
        close = datetime.fromisoformat(c)
        key = f"close:{d['id']}:{c}"
        if now <= close <= limit and key not in sent:
            sent[key] = stamp
            out.append({"title": f"⏰ 締切が近い {_who(d)}", "message": f"{_hm(c)} 締切\n{d['title']}",
                        "url": d["url"], "priority": 5, "tags": ["alarm_clock"]})

    # 3. 朝のお知らせ（今日の予定）
    day_key = f"morning:{now.date().isoformat()}"
    if s["morning_hour"] is not None and now.hour >= int(s["morning_hour"]) and day_key not in sent:
        sent[day_key] = stamp
        today = sorted((d for d in items.values() if d["kind"] == "event" and d.get("start") and ok(d)
                        and datetime.fromisoformat(d["start"]).date() == now.date()),
                       key=lambda d: d["start"])
        if today:
            lines = [("終日 " if d.get("all_day") else datetime.fromisoformat(d["start"]).strftime("%H:%M ")) +
                     f"[{_who(d)}] {d['title']}" for d in today]
            page = (cfg.get("site") or {}).get("url")
            out.append({"title": f"今日の予定 {now.month}/{now.day}({WEEK[now.weekday()]}) {len(today)}件",
                        "message": "\n".join(lines), "url": page, "priority": 3, "tags": ["calendar"]})

    # 古い記録は消す
    old = (now - timedelta(days=90)).isoformat(timespec="minutes")
    db["notified"] = {k: v for k, v in sent.items() if v >= old}

    cap = int(s["max_per_run"])
    if len(out) > cap:  # 一度にたくさん来ないよう、まとめる
        rest = out[cap - 1:]
        out = out[:cap - 1] + [{"title": f"ほかに {len(rest)} 件のお知らせ",
                                "message": "\n".join(f"{m['title']} {m['message'].splitlines()[0]}" for m in rest)[:900],
                                "url": (cfg.get("site") or {}).get("url"), "priority": 3, "tags": ["new"]}]
    return out


def _post(url: str, payload: dict) -> None:
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    urllib.request.urlopen(req, timeout=15).read()


def send(messages: list[dict], dry_run: bool = False) -> int:
    """環境変数に送り先があるところへ送る。送れた件数を返す。"""
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    hook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if dry_run or not (topic or hook):
        for m in messages:
            print(f"[通知{'（試し）' if dry_run else '・送り先なし'}] {m['title']} / {m['message'].splitlines()[0]}")
        return 0
    n = 0
    for m in messages:
        try:
            if topic:
                p = {"topic": topic, "title": m["title"], "message": m["message"],
                     "priority": m.get("priority", 3), "tags": m.get("tags", [])}
                if m.get("url"):
                    p["click"] = m["url"]
                _post(server, p)
            if hook:
                text = f"**{m['title']}**\n{m['message']}" + (f"\n{m['url']}" if m.get("url") else "")
                _post(hook, {"content": text[:1900], "allowed_mentions": {"parse": []}})
            n += 1
        except Exception as e:  # 通知が失敗しても、ページの更新は止めない
            print(f"[通知] 送れませんでした: {str(e)[:120]}")
    return n
