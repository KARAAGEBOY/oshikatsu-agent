# 推し活エージェント（oshikatsu-agent）

**SNSを見なくても、推しの公式情報と予定が1ページにまとまる**仕組みです。
BE:FIRST・STARGLOW・MAZZEL・HANA など BMSG 所属アーティスト向けの設定で動いていますが、
`config.yaml` を書き換えれば、ほかのアーティストにもそのまま使えます。

**動いている例:** https://karaageboy.github.io/oshikatsu-agent/

- サーバー不要・無料（GitHub Actions が3時間ごとに動き、GitHub Pages で公開）
- 公式の情報だけを集める（公式サイト・公式カレンダー・公式YouTube）
- 予定とチケットの締切は、スマホのカレンダーに「購読」で入る（.ics）
- チケットの告知から受付開始・締切を読み取り、「締切 12/7 23:59（明日）」のように出す
- スマホの「ホーム画面に追加」でアプリのように開ける
- **スマホにお知らせ（任意）**: 新しいチケット・ライブ・リリースの告知、締切の24時間前、毎朝の「今日の予定」を ntfy アプリか Discord に送る
- キーワード検索と、推しの絞り込みの記憶（次に開いたときも同じ推しで出る。`#a=STARGLOW` 付きのURLで共有も）
- カレンダーは「iPhone に追加」「Google に追加」のボタン1つで購読できる
- フィードリーダー用の Atom フィード（全員／アーティストごと）
- `config.yaml` の書き間違いを、保存した時点で日本語で教える（どの行・何を直すか）
- 公式サイトのURLを渡すと、使える情報源を探して設定を書き出す道具付き
- AIまとめ（任意）: 新着と直近の予定から「今日のハイライト」「要アクション（チケットの受付など）」を書く

## できあがるもの

| 画面の欄 | 中身 |
|---|---|
| AIまとめ | 今日のハイライト／要アクション／今後の予定（APIキーがあるときだけ） |
| 今日は〇〇の誕生日 | メンバーの誕生日の当日に出る |
| 今日・明日 | まだ終わっていない出演・ライブ・発売日・誕生日（日付ごと） |
| チケット・受付 | 受付・抽選・リセールのお知らせ。締切が近い順 |
| これからの予定 | 14日先までの出演予定（日付ごと） |
| 最近の活動 | 終わった出演・ライブ・ラジオなど（14日前まで、新しい日から） |
| 新着ニュース／新着動画 | 14日分。24時間以内に初めて見たものに NEW |
| カレンダーに登録 | 全員／アーティストごとの予定表。iPhone・Google へボタンで追加 |

9時間以上更新が止まると、ページの上に「しばらく更新されていません」と出ます。

上部のボタンでアーティストごとに絞り込めます。

## 仕組み

```mermaid
flowchart LR
  subgraph 情報源["情報源（公式のみ）"]
    A[公式サイトのRSS]
    B[WordPress REST API]
    C[BMSG公式カレンダー]
    D[公式YouTubeのRSS]
  end
  subgraph agent["推し活エージェント（GitHub Actions・3時間ごと）"]
    S[sources.py<br>情報源ごとに取得] --> T[store.py<br>誰の話か・分類・重複除去<br>初めて見た日時を記録]
    T --> L[digest.py<br>AIまとめ（任意）]
    T --> N[notify.py<br>お知らせ（任意）]
    T --> R[render.py<br>ページ・カレンダー・フィード]
    L --> R
  end
  A & B & C & D --> S
  T <--> DB[(data/items.json)]
  R --> P[docs/index.html<br>docs/calendar/*.ics<br>docs/feed/*.xml]
  N --> M[ntfy アプリ／Discord]
  P --> GP[GitHub Pages]
  GP --> U[スマホのブラウザ／カレンダー]
```

設計で決めたこと:

1. **取り方（アダプター）と、何を取るか（設定）を分けた。** 新しい推しを足すのに Python を触らなくていい。
2. **データベースは JSON 1枚。** Git に入るので、いつ何が増えたかの履歴がそのまま残る。
3. **「新着」は公開日時ではなく、初めて見た日時で決める。** 後から日付を遡って載る告知も取りこぼさない。
4. **AIは最後の味付けだけ。** AIが止まっても、ページとカレンダーは必ず更新される。AIには集めた材料だけを渡し、書かれていないことは書かせない。
5. **1つの情報源が壊れても、ほかは続ける。** 失敗した情報源はページ上部に表示される。

## 自分用に作る（5分）

1. このリポジトリの「**Use this template**」→「Create a new repository」で自分用にコピーする（Public を選ぶ）
2. `config.yaml` の `artists` と `sources` を自分の推しに書き換える（下の「別の推しに使う」）。GitHub の画面でファイルを開き、鉛筆マークで編集できる。外したアーティスト・情報源の古い項目は次の実行で自動で消える
3. リポジトリの **Settings → Pages** で、Source を「Deploy from a branch」、Branch を `main` / `/docs` にする
4. **Actions** タブで workflow を有効にし、`update` を「Run workflow」で1回動かす
5. 数分後、`https://<あなたのユーザー名>.github.io/<リポジトリ名>/` を開く

AIまとめを使うときだけ:

6. [Claude Console](https://console.anthropic.com/) で API キーを作り、**Settings → Secrets and variables → Actions** に `ANTHROPIC_API_KEY` として登録する

お知らせを使うときだけ:

7. 下の「スマホにお知らせを届ける」

カレンダーに入れるには、ページ下の「カレンダーに登録」で「iPhone に追加」か「Google に追加」を押します。
うまくいかないときは「URLをコピー」して、iPhone は「設定 → カレンダー → アカウント → 照会するカレンダーを追加」、Google カレンダーは「他のカレンダー → URLで追加」に貼り付けます。

`config.yaml` を GitHub の画面で保存すると、**check** というワークフローが書き間違いを調べます。
赤い×が付いたら、Actions の実行結果を開くと「どこを・どう直すか」が日本語で出ています。

## スマホにお知らせを届ける（任意）

いちばん簡単なのは [ntfy](https://ntfy.sh/)（無料・アカウント不要）です。

1. スマホに ntfy アプリを入れる（iPhone / Android）
2. アプリで「+」→ トピック名を決めて購読する。**名前を知っている人は誰でも読めるので、`oshi-` のあとに長い英数字を付けるなど、推測されにくい名前にする**
3. GitHub の **Settings → Secrets and variables → Actions** に `NTFY_TOPIC` として同じ名前を登録する

Discord に送るなら、チャンネルの「連携サービス → ウェブフック」で URL を作り、`DISCORD_WEBHOOK_URL` として登録します（両方でも可）。

何を送るかは `config.yaml` の `notify` で決めます。

```yaml
notify:
  categories: [ticket, live, release]   # 新着で知らせる種類
  artists: ["BE:FIRST", "STARGLOW"]     # 書かなければ全員
  deadline_hours: 24                    # チケット締切の何時間前に知らせるか
  morning_hour: 7                       # この時刻以降の最初の実行で「今日の予定」（送らないなら null）
  max_per_run: 5                        # 1回に送る上限（超えた分は1通にまとめる）
```

同じお知らせは2回送りません。最初の実行と、情報源を足した直後は、過去の分をまとめて送らないようにしています。

## 時間どおりに動かす（任意）

GitHub の予約実行（cron）は、混み具合で数時間遅れたり抜けたりします。実際、1日8回の設定で2回ほどしか動かない日がありました。時間どおりに動かしたいときは、外の無料サービスから3時間ごとに「実行して」と頼みます。GitHub の予約はそのまま残しておけば予備になります（同時には動かない設定です）。

1. **トークンを作る**: GitHub の Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token
   - Repository access: **Only select repositories** でこのリポジトリだけ
   - Permissions → Repository permissions → **Actions: Read and write**（ほかは触らない）
   - 有効期限は最長1年。切れたら作り直して貼り替える
2. **[cron-job.org](https://cron-job.org/) に登録して、ジョブを作る**
   - URL: `https://api.github.com/repos/<あなたの名前>/oshikatsu-agent/actions/workflows/update.yml/dispatches`
   - 実行間隔: 3時間ごと（例: 毎日 0,3,6,…,21 時の17分）
   - Advanced → Request method: **POST**
   - Headers: `Authorization: Bearer <作ったトークン>` / `Accept: application/vnd.github+json` / `X-GitHub-Api-Version: 2022-11-28`
   - Request body: `{"ref":"main"}`
3. 「Test run」で **204** が返れば成功。Actions 画面に `workflow_dispatch` の実行が増えます

トークンはリポジトリのファイルやチャットには書かず、cron-job.org の画面にだけ入れてください。

## 別の推しに使う

`config.yaml` の書き方:

```yaml
artists:
  - name: "グループ名"
    focus: true            # 最推しは上に出る
    color: "#1f6feb"
    aliases: ["グループ名", "カタカナ表記", "メンバー名"]   # 本文から誰の話か見分ける

sources:
  - id: group_news         # 好きな英数字
    type: rss
    url: "https://example.com/feed/"
    artist: "グループ名"    # この情報源は全部このグループの話、という指定
```

情報源の見つけ方（まずは道具に任せる）:

```bash
python tools/find_sources.py https://公式サイトのURL/ --artist "グループ名"
```

RSS・WordPress の REST API・YouTube のチャンネルIDを調べて、`config.yaml` に貼る形で出します。
パソコンに Python を入れていなくても、GitHub の **Actions → find-sources → Run workflow** で URL とグループ名を入れれば、
実行結果の Summary に同じものが出ます。
手で調べるときは下の表のとおりです。

| 探すもの | 調べ方 | type |
|---|---|---|
| 公式サイトのRSS | サイトのURLの後ろに `/feed/` を付けて開いてみる。ページのソースで `rss+xml` を検索 | `rss` |
| RSSが空のサイト | WordPress 製なら `/wp-json/wp/v2/types` を開き、`rest_base` にニュース用の名前（`news` など）があるか見る | `wp_rest` |
| YouTube | チャンネルページのソースで `"externalId":"UC` を検索。`UC` から始まる文字列がチャンネルID | `youtube` |
| ツアー専用サイト（先行・アップグレード抽選など） | 公式サイトのトップの URL を書くだけ。`/tour/○○/` へのリンクを探して、各ツアーの RSS を読む（新しいツアーも自動） | `tour_sites` |
| BMSG の出演予定 | `https://calendar-bmsg.tokyo/`（BMSG所属なら共通） | `bmsg_calendar` |
| RSS の無いページ（特設サイトなど） | ページの URL を書くだけ。中身が変わったら「更新」として新着に出す | `page_watch` |
| 取り逃した回・どこにも流れない発表 | 日付・時刻・題名を自分で書く（`events:` に並べる。`end_date` で複数日も） | `manual` |
| 公式カレンダーに載らないレギュラー番組 | 番組の公式ページで曜日と時刻を調べて、自分で書く（下の例） | `weekly` |

ニュースのテレビ・ラジオ出演の告知に「12/9(水) 9:00-11:10 日本テレビ「DayDay.」」のような放送日時と番組名があれば、設定なしでその日時の予定も作ります。公式カレンダーに同じ出演（同じアーティストで、開始が30分以内か、番組名が同じ）が載ったら、作った方は消えます。日付がいくつも並ぶ告知（月ごとのまとめなど）と、番組名の無いお知らせからは作りません。

毎週のレギュラー番組（ラジオなど）は、公式カレンダーに載らないことがあります。そのときは `weekly` で書きます。

```yaml
  - id: millionbillion
    type: weekly
    title: "MILLION BILLION（J-WAVE・毎週土曜 24:00〜）"
    artist: "BE:FIRST"
    weekday: "土"
    time: "24:00"        # ラジオ欄どおりに書ける（土曜の 24:00 = 日曜 0:00）
    minutes: 60
    category: radio
    url: "https://www.j-wave.co.jp/original/millionbillion/"
    # until: "2027-03-31"      最終回の日
    # skip: ["2026-12-26"]     休みの回
    # nth: 2                   毎月第2○曜だけ（月1回の番組）
    # match: "スタメン"         公式カレンダーの題名と照らし合わせる番組名
```

公式カレンダーに同じ回が載ったら、設定から作った方は自動で消えます（同じアーティスト・同じ種類で、開始が30分以内、または番組名が同じで36時間以内。深夜番組は局とカレンダーで日付の書き方がずれることがあるため）。

新しい種類の情報源を足すときは、`oshikatsu/sources.py` に「設定を受け取って `Item` のリストを返す関数」を書き、`ADAPTERS` に登録します。

## ルール（公開するなら守ってほしいこと）

- **公式の情報だけ。** まとめサイトや個人の投稿は集めない。
- **タイトルとリンクだけ載せる。** 本文・画像は転載しない。本文は分類・締切の読み取り・AIまとめにだけ使い、ページにもリポジトリ（`data/items.json`）にも残さない。
- **取りに行く頻度は3時間ごと。** 1回の実行で1つの情報源に1〜2回だけアクセスし、間に1秒空ける。
- **X（旧Twitter）・Instagram は対象外。** APIが有料、またはログインが必要で、規約上も自動取得に向かないため。公式サイトとカレンダーには、SNSで告知される内容の大半が載ります。
- 非公式のファンツールであることをページに明記している。

## 費用

- GitHub Actions・Pages: 公開リポジトリなら無料
- お知らせ: ntfy・Discord とも無料
- AIまとめ: 新着があったときだけ1回呼ぶ。1回あたり入力5,000〜8,000トークン程度。`claude-opus-5-5`（effort: low）で月数百〜千円程度、`claude-haiku-5-5` にすれば月数十円程度の見込み（新着の量で変わる）

## 手元で動かす

```bash
pip install -r requirements.txt
python run.py --no-llm             # AIまとめ無し
python run.py                      # ANTHROPIC_API_KEY があればAIまとめも
python run.py --only bmsg_calendar # 情報源を1つだけ試す
python run.py --check              # config.yaml の書き間違いだけ調べる
python run.py --no-llm --dry-notify  # お知らせを送らず、送る内容を表示する
python -m unittest discover -s tests # テスト（ネット不要）
```

`docs/index.html` をブラウザで開くと確認できます。

## ファイル構成

```
config.yaml              何を・どこから集めるか（ここだけ書き換えればよい）
run.py                   入口
oshikatsu/core.py        取得・時刻・分類のルール
oshikatsu/sources.py     情報源ごとの取り方（rss / tour_sites / wp_rest / youtube / bmsg_calendar / weekly / manual / page_watch）
oshikatsu/store.py       貯める・重複を除く・古いものを消す
oshikatsu/digest.py      AIまとめ（任意）
oshikatsu/notify.py      スマホへのお知らせ（任意・ntfy / Discord）
oshikatsu/config.py      config.yaml の読み込みと書き間違いの検査
oshikatsu/render.py      ページ・カレンダー・フィード・JSON を作る
oshikatsu/assets/        ホーム画面用アイコン（tools/make_icons.py で作り直せる）
tools/find_sources.py    公式サイトから情報源を探す
data/items.json          集めた項目（自動更新）
docs/                    公開されるページ（自動更新）
tests/                   ネットにつながずに動く確認
.github/workflows/update.yml   3時間ごとの自動実行
.github/workflows/check.yml    設定の検査とテスト（保存のたび）
.github/workflows/find-sources.yml  公式サイトから情報源を探す（手動）
```
