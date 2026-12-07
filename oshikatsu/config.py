"""config.yaml を読み、書き間違いを日本語で教える。

GitHub の画面で config.yaml を直したあと、どこが悪いか分からずに止まるのを防ぐ。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import yaml

KNOWN_TYPES = {"rss", "tour_sites", "manual", "page_watch", "wp_rest", "youtube", "bmsg_calendar", "weekly"}
KNOWN_CATEGORIES = {"ticket", "live", "tv", "radio", "release", "goods", "magazine", "video", "birthday", "other"}


class ConfigError(Exception):
    pass


def load(path: str | Path) -> dict:
    path = Path(path)
    try:
        cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f"{mark.line + 1} 行目あたり" if mark else "どこか"
        raise ConfigError(f"{path.name} の {where}の書き方が崩れています。"
                          "字下げ（行頭の空白）と、: の後ろの空白、\" の閉じ忘れを確かめてください。\n詳細: {e}") from None
    errors = validate(cfg)
    if errors:
        raise ConfigError(f"{path.name} に直すところがあります:\n" + "\n".join(f"  - {m}" for m in errors))
    _fill_defaults(cfg)
    return cfg


def validate(cfg) -> list[str]:
    errs: list[str] = []
    if not isinstance(cfg, dict):
        return ["ファイルが空か、形が違います。見本の config.yaml からやり直してください"]
    artists = cfg.get("artists")
    if not isinstance(artists, list) or not artists:
        errs.append("artists: に、追いかけるアーティストを1組以上書いてください")
        artists = []
    names = set()
    for i, a in enumerate(artists, 1):
        if not isinstance(a, dict) or not a.get("name"):
            errs.append(f"artists の {i} 組目に name: がありません")
            continue
        n = str(a["name"])
        if n in names:
            errs.append(f"artists に「{n}」が2回あります")
        names.add(n)
        c = a.get("color")
        if c and not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(c)):
            errs.append(f"「{n}」の color: は #1f6feb のような6桁の色コードにしてください（今: {c}）")
        al = a.get("aliases")
        if al is not None and not isinstance(al, list):
            errs.append(f"「{n}」の aliases: は [\"名前1\", \"名前2\"] のように [ ] で囲んでください")

    sources = cfg.get("sources")
    if not isinstance(sources, list) or not sources:
        errs.append("sources: に情報源を1つ以上書いてください")
        sources = []
    ids = set()
    for i, s in enumerate(sources, 1):
        if not isinstance(s, dict):
            errs.append(f"sources の {i} 番目の形が違います（- id: から始めてください）")
            continue
        sid = s.get("id") or f"{i} 番目"
        if not s.get("id"):
            errs.append(f"sources の {i} 番目に id: がありません")
        elif not re.fullmatch(r"[A-Za-z0-9_\-]+", str(s["id"])):
            errs.append(f"情報源「{sid}」の id: は英数字と _ だけにしてください")
        elif s["id"] in ids:
            errs.append(f"情報源の id「{sid}」が2回あります。別の名前にしてください")
        ids.add(s.get("id"))
        t = s.get("type")
        if t not in KNOWN_TYPES:
            errs.append(f"情報源「{sid}」の type: は {', '.join(sorted(KNOWN_TYPES))} のどれかにしてください（今: {t}）")
        if t == "youtube":
            if not re.fullmatch(r"UC[\w\-]{22}", str(s.get("channel_id", ""))):
                errs.append(f"情報源「{sid}」の channel_id: は UC から始まる24文字です。"
                            "find-sources で調べられます")
        elif t == "weekly":
            if not s.get("title"):
                errs.append(f"情報源「{sid}」に title:（番組名）がありません")
            if str(s.get("weekday", ""))[:1] not in "月火水木金土日" or not s.get("weekday"):
                errs.append(f"情報源「{sid}」の weekday: は 月〜日 のどれかにしてください（例: 土）")
            # YAML は 24:00 を " で囲まないと分単位の数（1440）にするので、それも受け付ける
            if not (isinstance(s.get("time"), int) or re.fullmatch(r"\d{1,2}:\d{2}", str(s.get("time", "")))):
                errs.append(f"情報源「{sid}」の time: は \"24:00\" のように書いてください（\" で囲む）")
            if not s.get("artist"):
                errs.append(f"情報源「{sid}」に artist: がありません")
        elif t == "manual":
            for j, ev in enumerate(s.get("events") or [], 1):
                if not isinstance(ev, dict) or not ev.get("title") or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(ev.get("date", ""))):
                    errs.append(f"情報源「{sid}」の {j} 件目は title: と date: \"2026-11-30\" を書いてください")
                else:
                    a = ev.get("artist") or []
                    for n in (a if isinstance(a, list) else [a]):
                        if n not in names:
                            errs.append(f"情報源「{sid}」の {j} 件目の artist:「{n}」が artists にありません")
        elif t in KNOWN_TYPES and not str(s.get("url", "")).startswith(("http://", "https://")):
            errs.append(f"情報源「{sid}」の url: は https:// から書いてください")
        if s.get("artist") and s["artist"] not in names:
            errs.append(f"情報源「{sid}」の artist:「{s['artist']}」が artists にありません。"
                        "name: と1文字も違わないようにしてください（: や空白、大文字小文字も）")

    n = cfg.get("notify") or {}
    if not isinstance(n, dict):
        errs.append("notify: の形が違います")
    else:
        for c in n.get("categories") or []:
            if c not in KNOWN_CATEGORIES:
                errs.append(f"notify の categories に知らない種類「{c}」があります。"
                            f"使えるのは {', '.join(sorted(KNOWN_CATEGORIES))}")
        for a in n.get("artists") or []:
            if a not in names:
                errs.append(f"notify の artists に、artists に無い「{a}」があります")
    return errs


def _fill_defaults(cfg: dict) -> None:
    site = cfg.setdefault("site", {}) or {}
    cfg["site"] = site
    site.setdefault("title", "推し活ダッシュボード")
    site.setdefault("new_days", 7)
    site.setdefault("upcoming_days", 14)
    if not site.get("url"):  # GitHub Actions の上なら、Pages の URL が分かる
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        if "/" in repo:
            owner, name = repo.split("/", 1)
            site["url"] = (f"https://{owner.lower()}.github.io/" if name.lower() == f"{owner.lower()}.github.io"
                           else f"https://{owner.lower()}.github.io/{name}/")
    for a in cfg["artists"]:
        a.setdefault("aliases", [a["name"]])
