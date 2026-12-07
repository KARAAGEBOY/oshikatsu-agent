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
    excerpt: str = ""              # 本文の冒頭。分類・締切・AIまとめ用で、保存も公開もしない
    first_seen: str | None = None
    ticket_open: str | None = None   # チケットの受付開始（本文から読み取れたとき）
    ticket_close: str | None = None  # チケットの受付締切

    def to_dict(self) -> dict:
        return asdict(self)


# ---------- 分類 ----------
# 上から順に判定し、最初に当たったものにする（チケットを最優先）
CATEGORY_RULES: list[tuple[str, list[str]]] = [
    ("ticket", ["チケット", "先行受付", "先行抽選", "抽選受付", "一般発売", "リセール", "受付開始", "受付中", "ticket",
                "会員先行", "封入先行", "次先行", "最速先行", "プレリクエスト", "受付スタート", "アップグレード",
                "当日券", "追加販売", "機材席", "見切れ席", "注釈付"]),
    ("radio", ["ラジオ", "RADIO", "FM", "J-WAVE", "文化放送", "ニッポン放送", "TBSラジオ", "radiko"]),
    ("release", ["映画", "劇場公開", "全国公開"]),  # 映画の出演は「出演」の語でテレビにしない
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


# ---------- チケットの受付期間 ----------
_DATE = re.compile(
    r"(?:(\d{4})[年/])?(\d{1,2})[月/](\d{1,2})日?\s*[(（][^)）]{1,3}[)）]\s*(\d{1,2})?[:：時]?(\d{2})?")
_OPEN_WORDS = ("より", "から", "開始", "スタート")
_CLOSE_WORDS = ("まで", "締切", "締め切り", "〆", "迄", "終了")
_RANGE = ("〜", "～", "~", "-", "－", "ー")


def _to_dt(m: re.Match, ref: datetime, default_hm: tuple[int, int]) -> datetime | None:
    y, mo, d, hh, mm = m.groups()
    try:
        year = int(y) if y else ref.year
        h = int(hh) if hh else default_hm[0]
        mi = int(mm) if mm else (default_hm[1] if not hh else 0)
        dt = datetime(year, int(mo), int(d), min(h, 23), mi, tzinfo=JST)
    except ValueError:
        return None
    if not y and dt < ref - timedelta(days=60):  # 年が書かれていない日付は、近い未来の方とみなす
        dt = dt.replace(year=year + 1)
    return dt


def extract_ticket_window(text: str, ref: datetime) -> tuple[str | None, str | None]:
    """「11月27日(金)15:00より」「12月3日(木)23:59まで」「A〜B」から受付期間を読む。

    公演日程（「2027年1月16日(土) OPEN 17:00」など）は前後に手がかりの語が無いので拾わない。
    """
    opens, closes = [], []
    ms = list(_DATE.finditer(text))
    for i, m in enumerate(ms):
        after = text[m.end():m.end() + 8].lstrip()
        if after.startswith(_RANGE) and i + 1 < len(ms) and ms[i + 1].start() - m.end() <= 6:
            a, b = _to_dt(m, ref, (0, 0)), _to_dt(ms[i + 1], ref, (23, 59))
            if a and b and b >= a:
                opens.append(a); closes.append(b)
            continue
        if after.startswith(_OPEN_WORDS):
            dt = _to_dt(m, ref, (0, 0))
            if dt: opens.append(dt)
        elif after.startswith(_CLOSE_WORDS):
            dt = _to_dt(m, ref, (23, 59))
            if dt: closes.append(dt)
    iso = lambda dt: dt.isoformat(timespec="minutes") if dt else None
    o = min(opens) if opens else None
    c = max(closes) if closes else None
    return iso(o), iso(c)


# ---------- 出演告知の放送日時 ----------
_AIR = re.compile(
    r"(?:(\d{4})\s*[年/])?\s*(\d{1,2})\s*[月/]\s*(\d{1,2})日?\s*[(（][^)）]{1,3}[)）]"
    r"\s*(?:(\d{1,2})[:：](\d{2}))?(?:\s*[-‐－~〜～]\s*(\d{1,2})[:：](\d{2}))?")


def extract_air_time(text: str, ref: datetime) -> tuple[str, str | None, bool] | None:
    """出演告知の「12/9(水) 9:00-11:10」「12月14日(日)18:30-」から放送日時を読む。

    日付が2つ以上ある告知（月まとめ・複数番組）は、どれが何の日か分からないので読まない。
    25:00 のような深夜の書き方は翌日に直す。戻り値は (開始, 終了, 終日か)。
    """
    ms = list(_AIR.finditer(text))
    if not ms:
        return None
    days = set()
    for m in ms:
        y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
        try:
            day = datetime(int(y) if y else ref.year, mo, d, tzinfo=JST)
        except ValueError:
            return None
        if not y and day < ref - timedelta(days=60):  # 年が無ければ、公開日より後の近い方
            day = day.replace(year=day.year + 1)
        days.add(day)
    if len(days) != 1:
        return None
    day, m = days.pop(), ms[0]
    if not m.group(4) or len(ms) > 2:  # 時刻なし、または同じ日に何本もある告知は終日
        return day.isoformat(timespec="minutes"), None, True
    start = day + timedelta(hours=int(m.group(4)), minutes=int(m.group(5)))
    end = None
    if m.group(6):
        end = day + timedelta(hours=int(m.group(6)), minutes=int(m.group(7)))
        if end <= start:
            end += timedelta(days=1)
    return start.isoformat(timespec="minutes"), end.isoformat(timespec="minutes") if end else None, False
