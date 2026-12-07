"""推し活エージェントの入口。

    python run.py              # 集める → まとめる → ページを作る
    python run.py --no-llm     # AIまとめを使わない
    python run.py --only bmsg_calendar   # 情報源を1つだけ試す
    python run.py --check      # config.yaml の書き間違いだけ調べる
    python run.py --dry-notify # お知らせを送らず、送る内容を表示する
"""
from __future__ import annotations

import argparse
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

from oshikatsu import config as config_mod, digest, notify, render, store
from oshikatsu.core import extract_ticket_window, now_jst
from oshikatsu.sources import ADAPTERS

ROOT = Path(__file__).parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--dry-notify", action="store_true")
    args = ap.parse_args()

    try:
        cfg = config_mod.load(args.config)
    except config_mod.ConfigError as e:
        print(f"::error::{e}" if "GITHUB_ACTIONS" in os.environ else str(e))
        return 1
    if args.check:
        print(f"config.yaml は大丈夫です（アーティスト {len(cfg['artists'])} 組 / 情報源 {len(cfg['sources'])} 個）")
        return 0
    db_path = ROOT / "data" / "items.json"
    db = store.load(db_path)
    now = now_jst().isoformat(timespec="minutes")

    first_run = not db["items"]
    total_new = 0
    new_ids: list[str] = []
    air_events = []  # 出演告知から作る予定（本文はこの回にしか無いので、取ったときに作る）
    read_news: set[str] = set()
    for src in cfg["sources"]:
        if args.only and src["id"] != args.only:
            continue
        adapter = ADAPTERS.get(src["type"])
        if not adapter:
            print(f"[{src['id']}] 知らない type: {src['type']}")
            continue
        try:
            items = adapter(src, cfg)
        except Exception as e:  # 1つの情報源が壊れても、ほかは続ける
            print(f"[{src['id']}] 取得失敗: {e}")
            traceback.print_exc(limit=1)
            db.setdefault("source_status", {})[src["id"]] = {"ok": False, "at": now, "error": str(e)[:200]}
            continue
        kept = []
        for it in items:
            it.artists = store.tag_artists(it, src, cfg["artists"])
            if it.category == "ticket":
                ref = datetime.fromisoformat(it.published) if it.published else now_jst()
                it.ticket_open, it.ticket_close = extract_ticket_window(f"{it.title} {it.excerpt}", ref)
            if it.artists:  # 追いかけているアーティストの話だけ残す
                kept.append(it)
                read_news.add(it.id)
                ev = store.news_to_event(it)
                if ev:
                    air_events.append(ev)
        # 初回、または情報源を足した直後は、過去の分が全部「新着」にならないようにする
        is_new_source = src["id"] not in db.get("source_status", {})
        quiet = first_run or is_new_source
        # 読み直したら追いかけているアーティストの話でなくなった項目（見分け方を直したときなど）は消す
        gone = {it.id for it in items} - {it.id for it in kept}
        db["items"] = {k: d for k, d in db["items"].items() if k not in gone}
        if src["type"] == "manual":  # 自分で書く予定は、config.yaml から消した・直した分を残さない
            ids = {it.id for it in kept}
            db["items"] = {k: d for k, d in db["items"].items() if d["source"] != src["id"] or k in ids}
        added = store.merge(db, kept, quiet)
        total_new += len(added)
        if not quiet:
            new_ids += added
        db.setdefault("source_status", {})[src["id"]] = {"ok": True, "at": now, "fetched": len(items), "kept": len(kept)}
        print(f"[{src['id']}] 取得 {len(items)} 件 / 対象 {len(kept)} 件 / 新規 {len(added)} 件")

    # 告知はもうお知らせしているので、作った予定は「新着」にしない。カレンダーに載っている分は消す
    made = {e.id for e in air_events}  # 読み直した告知から作れなくなった予定（作り方を直したときなど）は消す
    db["items"] = {k: d for k, d in db["items"].items()
                   if not (k.endswith(store.AIR_SUFFIX) and k[:-len(store.AIR_SUFFIX)] in read_news and k not in made)}
    store.merge(db, air_events, first_run=True)
    store.drop_covered_air_events(db)
    store.prune(db, {s["id"] for s in cfg["sources"]}, {a["name"] for a in cfg["artists"]})
    weekly_srcs = [s for s in cfg["sources"] if s["type"] == "weekly"]
    store.drop_weekly_duplicates(db, {s["id"] for s in weekly_srcs},
                                 {s["id"]: s["match"] for s in weekly_srcs if s.get("match")})
    if not args.no_llm:
        d = digest.build(db, cfg)
        if d:
            db["digest"] = d
    if not args.only:
        sent = notify.send(notify.collect(db, cfg, new_ids), dry_run=args.dry_notify)
        if sent:
            print(f"お知らせ {sent} 件を送りました")
    db["last_run"] = now
    store.save(db_path, db)
    render.write_all(db, cfg, ROOT / "docs")
    print(f"完了: 新規 {total_new} 件 / 保存 {len(db['items'])} 件 → docs/index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
