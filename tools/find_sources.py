"""公式サイトのURLから、使える情報源を探して config.yaml に貼る形で出す。

    python tools/find_sources.py https://befirst.tokyo/ --artist "BE:FIRST"

調べること:
  1. RSS（ページに書かれたフィードと /feed/）に記事が入っているか
  2. RSS が空なら、WordPress の REST API にニュース用の入口があるか
  3. ページにある YouTube へのリンクから、チャンネルID
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from oshikatsu.core import fetch  # noqa: E402

DEFAULT_WP_TYPES = {"posts", "pages", "media", "menu-items", "blocks", "templates", "template-parts",
                    "global-styles", "navigation", "font-families", "wp_font_face", "wp_font_family"}


def try_fetch(url: str) -> str | None:
    try:
        return fetch(url)
    except Exception as e:  # 404 などは「無かった」とみなす
        print(f"  - {url} … 取れない（{str(e)[:60]}）", file=sys.stderr)
        return None


def count_items(xml: str) -> int:
    return xml.count("<item>") + xml.count("<item ") + xml.count("<entry>")


def find_rss(base: str, page: str) -> list[tuple[str, int]]:
    cands = re.findall(r'<link[^>]+type="application/(?:rss|atom)\+xml"[^>]+href="([^"]+)"', page)
    cands += [urljoin(base, "feed/"), urljoin(base, "news/feed/")]
    seen, out = set(), []
    for u in cands:
        if u in seen or "comments" in u:
            continue
        seen.add(u)
        body = try_fetch(u)
        if body and count_items(body):
            out.append((u, count_items(body)))
    return out


def find_wp_rest(base: str) -> list[tuple[str, int]]:
    body = try_fetch(urljoin(base, "wp-json/wp/v2/types"))
    if not body:
        return []
    try:
        types = json.loads(body)
    except json.JSONDecodeError:
        return []
    out = []
    bases = [t.get("rest_base") for t in types.values()] if isinstance(types, dict) else []
    for rb in [b for b in bases if b and b not in DEFAULT_WP_TYPES] + ["posts"]:
        url = urljoin(base, f"wp-json/wp/v2/{rb}")
        res = try_fetch(url + "?per_page=5&_fields=id")
        try:
            n = len(json.loads(res)) if res else 0
        except json.JSONDecodeError:
            n = 0
        if n:
            out.append((url, n))
    return out


def find_youtube(page: str) -> list[tuple[str, str]]:
    links = set(re.findall(r'https?://(?:www\.)?youtube\.com/(@[\w.\-]+|channel/UC[\w\-]{22})', page))
    out = []
    for l in sorted(links):
        if l.startswith("channel/"):
            cid = l.split("/")[1]
        else:
            body = try_fetch(f"https://www.youtube.com/{l}")
            m = re.search(r'"externalId":"(UC[\w\-]{22})"', body or "")
            if not m:
                continue
            cid = m.group(1)
        out.append((l, cid))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url", help="公式サイトのトップページ")
    ap.add_argument("--artist", default="アーティスト名", help="config.yaml の artists に書いた名前")
    args = ap.parse_args()
    base = args.url if args.url.endswith("/") else args.url + "/"
    key = re.sub(r"[^a-z0-9]+", "_", urlparse(base).netloc.split(".")[0].lower())

    print(f"調べています: {base}", file=sys.stderr)
    page = try_fetch(base) or ""
    rss = find_rss(base, page)
    wp = [] if rss else find_wp_rest(base)
    yt = find_youtube(page)

    print("\n# ↓ config.yaml の sources: の下に貼り付けてください")
    if rss:
        u, n = rss[0]
        print(f"  - id: {key}_news          # RSS（記事 {n} 件）\n    type: rss\n    url: \"{u}\"\n    artist: \"{args.artist}\"")
    elif wp:
        u, n = wp[0]
        print(f"  - id: {key}_news          # WordPress REST API（{n} 件以上）\n    type: wp_rest\n    url: \"{u}\"\n    artist: \"{args.artist}\"")
        for u2, _ in wp[1:]:
            print(f"  # 候補: {u2}")
    else:
        print("  # ニュースの RSS / REST API は見つかりませんでした")
    for handle, cid in yt:
        print(f"  - id: {key}_youtube       # {handle}\n    type: youtube\n    channel_id: \"{cid}\"\n    artist: \"{args.artist}\"")
    if not yt:
        print("  # YouTube へのリンクは見つかりませんでした（チャンネルページのソースで \"externalId\" を検索）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
