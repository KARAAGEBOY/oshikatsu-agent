"""共通部品: 取得・時刻・項目の形・分類。"""
from __future__ import annotations

import re
import time
import urllib.request
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
USER_AGENT = "oshikatsu-agent/0.1 (personal fan digest; polite, low-frequency)"


def fetch(url: str, timeout: int = 20) -> str:
    """1回だけ取りに行く。公式サイトに負担をかけないよう、呼び出し側で間隔を空ける。"""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "ja"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        charset = res.headers.get_content_charset() or "utf-8"
        body = res.read().decode(charset, errors="replace")
    time.sleep(1.0)
    return body


def now_jst() -> datetime:
    return datetime.now(JST)


def to_jst_iso(value: str | datetime | None) -> str | None:
    """いろいろな形の日時を JST の ISO 文字列にそろえる。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        s = value.strip()
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            from email.utils import parsedate_to_datetime  # RSS の pubDate 形式
            dt = parsedate_to_datetime(s)
    if dt.tzinfo is None:  # WordPress の date はサイトの現地時刻（日本）
        dt = dt.replace(tzinfo=JST)
    return dt.astimezone(JST).isoformat(timespec="minutes")


def strip_html(s: str | None, limit: int = 300) -> str:
    if not s:
        return ""
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"&[a-z#0-9]+;", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


@dataclass
class Item:
    id: str                 # 情報源の中で一意なID（source:元ID）
    kind: str               # news / event / video
    title: str
    url: str
    source: str
    artists: list[str] = field(default_factory=list)
    published: str | None = None   # 公開日時（news / video）
    start: str | None = None       # 予定の開始（event）
    end: str | None = None
    all_day: bool = False
    category: str = "other"
    excerpt: str = ""              # 分類とAIまとめ用。画面には出さない
    first_seen: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


# ---------- 分類 ----------
# 上から順に判定し、最初に当たったものにする（チケットを最優先）
CATEGORY_RULES: list[tuple[str, list[str]]] = [
    ("ticket", ["チケット", "先行受付", "先行抽選", "抽選受付", "一般発売", "リセール", "受付開始", "受付中", "ticket"]),
    ("radio", ["ラジオ", "RADIO", "FM", "J-WAVE", "文化放送", "ニッポン放送", "TBSラジオ", "radiko"]),
    ("tv", ["テレビ", "TV", "NHK", "日本テレビ", "日テレ", "TBS", "フジテレビ", "テレビ朝日", "テレビ東京", "ABEMA", "Abema", "地上波", "放送", "出演"]),
    ("magazine", ["月号", "冬号", "春号", "夏号", "秋号", "雑誌", "掲載", "新聞", "表紙", "WEB記事", "インタビュー"]),
    ("live", ["LIVE", "ライブ", "公演", "ツアー", "TOUR", "FES", "フェス", "ワンマン", "Fan Meeting", "ファンミーティング"]),
    ("goods", ["グッズ", "Merch", "特典", "POP UP", "POPUP", "ポップアップ", "コラボ", "キャンペーン", "ノベルティ", "販売"]),
    ("release", ["リリース", "発売", "配信", "Music Video", "MV", "アルバム", "シングル", "楽曲"]),
]
CATEGORY_LABELS = {
    "ticket": "チケット", "live": "ライブ", "tv": "テレビ・出演", "radio": "ラジオ",
    "release": "リリース", "goods": "グッズ", "magazine": "雑誌・記事",
    "video": "動画", "birthday": "誕生日", "other": "その他",
}
# BMSG カレンダーのカテゴリ名 → 共通カテゴリ
CALENDAR_CATEGORY_MAP = {"ライブ": "live", "テレビ": "tv", "ラジオ": "radio", "配信": "release",
                         "リリース": "release", "雑誌": "magazine", "WEB": "magazine",
                         "イベント": "goods", "グッズ": "goods",
                         "BIRTHDAY": "birthday"}


def classify(title: str, excerpt: str = "") -> str:
    """タイトルで判定し、決まらなければ本文の冒頭も見る。"""
    for text in (title, excerpt[:120]):
        for cat, words in CATEGORY_RULES:
            if any(w.lower() in text.lower() for w in words):
                return cat
    return "other"


def match_artists(text: str, artists: list[dict]) -> list[str]:
    found = []
    for a in artists:
        for alias in a.get("aliases", [a["name"]]):
            # 英字の別名は前後が英字でないときだけ一致（"HANA" が "HANABI" に当たらないように）
            if re.search(r"[A-Za-z]", alias):
                if re.search(rf"(?<![A-Za-z]){re.escape(alias)}(?![A-Za-z])", text, re.IGNORECASE):
                    found.append(a["name"])
                    break
            elif alias in text:
                found.append(a["name"])
                break
    return found
