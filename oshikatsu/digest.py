"""AIまとめ（任意）。新しく入った情報と直近の予定から「今日見ておくこと」を短く書く。

APIの認証情報（ANTHROPIC_API_KEY など）が無い、またはライブラリが入っていないときは何もしない。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta

from .core import CATEGORY_LABELS, now_jst

SYSTEM = """あなたは、BMSG所属アーティストのファンのための情報整理係です。
公式サイト・公式カレンダー・公式YouTubeから集めた項目だけを材料に、日本語で短いまとめを書きます。

守ること:
- 材料に書かれていないことは書かない。推測で日付や内容を補わない。
- 先頭に「## 今日のハイライト」（3行以内）。
- 次に「## 要アクション」: チケットの受付・締切、予約、投票など、ファンが自分で動く必要があるものだけ。期限が材料にあれば必ず書く。無ければ「なし」。
- 次に「## 今後の予定」: 日時順に、テレビ・ラジオ・ライブなど見逃したくないもの。
- 各行は「- 」で始め、末尾に（アーティスト名）を付ける。
- 全体で20行以内。絵文字は使わない。"""


def _has_credentials() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return os.path.isdir(os.path.expanduser("~/.config/anthropic"))  # `ant auth login` 済み


def _line(d: dict) -> str:
    when = d.get("start") or d.get("published") or ""
    who = "・".join(d.get("artists") or []) or "BMSG"
    cat = CATEGORY_LABELS.get(d.get("category"), "")
    ex = f" / {d['excerpt'][:160]}" if d.get("excerpt") else ""
    return f"[{when}] [{cat}] {d['title']}（{who}）{ex}"


def build(db: dict, cfg: dict) -> dict | None:
    llm = cfg.get("llm") or {}
    if not llm.get("enabled") or not _has_credentials():
        print("AIまとめ: 認証情報が無いのでスキップ")
        return None
    try:
        import anthropic
    except ImportError:
        print("AIまとめ: anthropic ライブラリが無いのでスキップ（pip install anthropic）")
        return None

    now = now_jst()
    prev = db.get("digest") or {}
    since = prev.get("generated_at") or (now - timedelta(days=1)).isoformat()
    items = list(db["items"].values())
    fresh = [d for d in items if (d.get("first_seen") or "") > since]
    if not fresh and prev:
        print("AIまとめ: 新着が無いので前回のまとめを使う")
        return prev

    horizon = (now + timedelta(days=7)).isoformat()
    upcoming = sorted((d for d in items if d["kind"] == "event" and now.isoformat() <= (d.get("start") or "") <= horizon),
                      key=lambda d: d["start"])
    tickets = [d for d in items if d.get("category") == "ticket"
               and (d.get("published") or "") >= (now - timedelta(days=30)).isoformat()]

    prompt = (f"今日は {now:%Y-%m-%d(%a) %H:%M} です。\n\n"
              "### 前回のまとめ以降に入った新着\n" + ("\n".join(map(_line, fresh)) or "なし") +
              "\n\n### 今後7日間の予定\n" + ("\n".join(map(_line, upcoming)) or "なし") +
              "\n\n### 直近30日のチケット関連\n" + ("\n".join(map(_line, tickets)) or "なし"))

    client = anthropic.Anthropic()
    try:
        resp = client.beta.messages.create(
            model=llm.get("model", "claude-opus-5-5"),
            max_tokens=4000,
            system=SYSTEM,
            output_config={"effort": llm.get("effort", "low")},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # 安全判定で断られたときは別モデルで続ける
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIStatusError as e:
        print(f"AIまとめ: APIエラー {e.status_code}。前回のまとめを使う")
        return prev or None
    except anthropic.APIConnectionError:
        print("AIまとめ: 接続できなかった。前回のまとめを使う")
        return prev or None
    if resp.stop_reason == "refusal":
        print("AIまとめ: 断られたのでスキップ")
        return prev or None
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return {"generated_at": now.isoformat(timespec="minutes"), "model": resp.model, "text": text}
