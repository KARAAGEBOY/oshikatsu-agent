"""集めた項目を data/items.json に貯める。初めて見た日時（first_seen）で「新着」を判断する。"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from .core import Item, extract_air_time, match_artists, now_jst

HEAD_CHARS = 300  # 誰の話かを見分けるときに読む本文の長さ
KEEP_DAYS = {"news": 180, "video": 180, "event": 60}


def load(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"items": {}, "last_run": None, "source_status": {}}


def save(path: Path, db: dict) -> None:
    """本文（excerpt）は公式サイトの文章なので、リポジトリには残さない。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    out = dict(db, items={k: {kk: vv for kk, vv in d.items() if kk != "excerpt"} for k, d in db["items"].items()})
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def tag_artists(item: Item, src: dict, artists: list[dict]) -> list[str]:
    """誰の情報か。情報源が1組専用ならその組、そうでなければ本文の名前から見分ける。"""
    followed = {a["name"] for a in artists}
    if src.get("artist"):
        names = [src["artist"]]
    elif item.artists:  # カレンダーは出演者が付いている（D.U.N.K. など全体の枠は題名でも見る）
        names = item.artists + match_artists(item.title, artists)
    else:  # 本文は冒頭だけ見る（後半の「これまでにも BE:FIRST と…」のような触れただけの名前を拾わない）
        names = match_artists(f"{item.title} {item.excerpt[:HEAD_CHARS]}", artists)
    return list(dict.fromkeys(n for n in names if n in followed))


def merge(db: dict, new_items: list[Item], first_run: bool = False) -> list[str]:
    """取得した項目を足す。既にある項目は内容だけ更新し、first_seen は残す。戻り値は新しく足した項目のID。"""
    now = now_jst().isoformat(timespec="minutes")
    added: list[str] = []
    for it in new_items:
        d = it.to_dict()
        if _too_old(d, now_jst()):
            continue
        old = db["items"].get(it.id)
        if old:
            d["first_seen"] = old.get("first_seen") or now
            # 本文が取れなかった回でも、前に読めた締切は残す
            for k in ("ticket_open", "ticket_close"):
                d[k] = d.get(k) or old.get(k)
        elif d["kind"] == "event" and d.get("start") and d["start"] < now:
            # さかのぼって取った、もう始まっている予定は「新着」にもお知らせにもしない
            d["first_seen"] = d["start"]
        else:
            # 初回は全部が「新着」にならないよう、公開日時（予定は前日）を初見とみなす
            d["first_seen"] = ((d.get("published") or (now_jst() - timedelta(days=1)).isoformat(timespec="minutes"))
                               if first_run else now)
            added.append(it.id)
        if d["kind"] == "news" and not d.get("published"):  # 更新日の分からないページは、見つけた日時
            d["published"] = d["first_seen"]
        db["items"][it.id] = d
    return added


AIR_SUFFIX = "#air"  # ニュースの出演告知から作った予定のIDの末尾
_LEAD_DATE = re.compile(r"^\s*(?:\d{4}\s*[/年])?\s*\d{1,3}\s*[/月]\s*\d{1,2}日?\s*(?:[(（][^)）]{1,3}[)）])?"
                        r"\s*(?:DAY\d+)?\s*[-‐－~〜～]?\s*")


def news_to_event(it: Item) -> Item | None:
    """テレビ・ラジオの出演告知から、放送日時の予定を作る（公式カレンダーに載るのが遅い・載らない回のため）。"""
    if it.kind != "news" or it.category not in ("tv", "radio") or not it.artists:
        return None
    if not _name(it.title):  # 題名に「番組名」の無いもの（おわび・出演見合わせのお知らせなど）は作らない
        return None
    ref = datetime.fromisoformat(it.published) if it.published else now_jst()
    air = extract_air_time(f"{it.excerpt[:300]} {it.title}", ref)
    if not air:
        return None
    start, end, all_day = air
    return Item(id=it.id + AIR_SUFFIX, kind="event", title=_LEAD_DATE.sub("", it.title).strip() or it.title,
                url=it.url, source=it.source, artists=list(it.artists), start=start, end=end,
                all_day=all_day, category=it.category)


def _name(title: str) -> str:
    """題名の「」『』の中（番組名）。空白と大文字小文字は無視して比べる。"""
    m = re.search(r"[「『](.+?)[」』]", title)
    return _norm(m.group(1)) if m else ""


def _norm(s: str) -> str:
    return re.sub(r"[\s　]", "", s).lower()


def drop_covered_air_events(db: dict) -> None:
    """告知から作った予定のうち、公式カレンダーなどに同じ出演が載ったものを消す。

    同じ出演とみなすのは、同じアーティストで、開始が30分以内（時刻のある予定どうし）、
    または番組名が相手の題名に入っていて、開始が36時間以内のとき。
    """
    others = [d for d in db["items"].values()
              if d["kind"] == "event" and d.get("start") and not d["id"].endswith(AIR_SUFFIX)]
    for k, d in list(db["items"].items()):
        if not k.endswith(AIR_SUFFIX):
            continue
        s, name = datetime.fromisoformat(d["start"]), _name(d["title"])
        for o in others:
            if not set(o.get("artists") or []) & set(d.get("artists") or []):
                continue
            gap = abs(datetime.fromisoformat(o["start"]) - s)
            close = gap <= timedelta(minutes=30) and not d.get("all_day") and not o.get("all_day")
            same = gap <= timedelta(hours=36) and (
                (name and name in _norm(o["title"])) or (_name(o["title"]) and _name(o["title"]) in _norm(d["title"])))
            if close or same:
                del db["items"][k]
                break


def _program_key(d: dict, match: dict) -> str:
    """番組名の照合に使う文字列（設定の match、なければ題名の「（」より前）。"""
    m = match.get(d["source"]) or d["title"].split("（")[0]
    return m.replace(" ", "").replace("　", "").lower()


def drop_weekly_duplicates(db: dict, weekly_ids: set[str], match: dict | None = None) -> None:
    """毎週の番組が、公式カレンダーにも同じ回として載っていたら、設定から作った方を消す。

    同じ回とみなすのは、同じアーティスト・同じ種類で、
      - 開始が30分以内、または
      - 題名に番組名が入っていて、開始が36時間以内（深夜番組は日付の書き方が局とカレンダーでずれるため）
    """
    if not weekly_ids:
        return
    match = match or {}
    others = [d for d in db["items"].values() if d["kind"] == "event" and d["source"] not in weekly_ids and d.get("start")]
    for k, d in list(db["items"].items()):
        if d["source"] not in weekly_ids or not d.get("start"):
            continue
        s = datetime.fromisoformat(d["start"])
        for o in others:
            gap = abs(datetime.fromisoformat(o["start"]) - s)
            same_name = _program_key(d, match) in o["title"].replace(" ", "").replace("　", "").lower()
            if set(o.get("artists") or []) & set(d.get("artists") or [])                     and o.get("category") == d.get("category")                     and (gap <= timedelta(minutes=30) or (same_name and gap <= timedelta(hours=36))):
                del db["items"][k]
                break


def _too_old(d: dict, now: datetime) -> bool:
    ref = d.get("end") or d.get("start") or d.get("published") or d.get("first_seen")
    try:
        age = now - datetime.fromisoformat(ref)
    except (TypeError, ValueError):
        return False
    return age > timedelta(days=KEEP_DAYS.get(d["kind"], 180))


def prune(db: dict, source_ids: set[str] | None = None, followed: set[str] | None = None) -> None:
    """古い項目と、config.yaml から外した情報源・アーティストの項目を消す。"""
    now = now_jst()
    db["items"] = {k: d for k, d in db["items"].items()
                   if not _too_old(d, now)
                   and (source_ids is None or d["source"] in source_ids)
                   and (followed is None or set(d.get("artists") or []) & followed)}
    if source_ids is not None:
        db["source_status"] = {k: v for k, v in db.get("source_status", {}).items() if k in source_ids}
