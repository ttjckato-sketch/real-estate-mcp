# 不動産API MCP Connector v4.0

ChatGPTから直接利用できる、読み取り専用のRemote MCPサーバーです。

対応する本番データプロバイダー:

- 国土交通省「不動産情報ライブラリ API」
- 国税庁「法人番号システム Web-API Ver.4」
- 広島県「DoboX API」
- e-Stat API 3.0
- 日本郵便「郵便番号・デジタルアドレスAPI」
- G空間情報センター CKAN API
- Yahoo! JAPAN YOLP
- e-Gov 法令API Version 2（公開API）
- J-SHIS Web API（公開API）
- PLATEAU API（公開API・試験提供）
- 国土地理院 API（公開API）
- 官公需情報ポータル検索API（公開API）
- 駅すぱあとWebサービス

## 公開MCP（現行）

本番（Vercel Production）:

```text
https://real-estate-mcp-five.vercel.app/mcp
```

- **MCPエンドポイント（Streamable HTTP / JSON-RPC POST）**: `https://real-estate-mcp-five.vercel.app/mcp`
- **ヘルスチェック（設定確認専用）**: `https://real-estate-mcp-five.vercel.app/healthz`  
  外部プロバイダーへの実呼び出しは行わず、設定の有無だけを高速に返します（本番の `/healthz` は `ok` と各プロバイダーの `configured` を返します）。

過去には Railway Production（`real-estate-mcp-production-791d.up.railway.app`）で公開していましたが、**現行の本番は上記 Vercel URL**です。

## 使い方（接続・つなぎ方）

- **認証なし**で利用できます（本番は公開MCPとして動作します）。
- **ChatGPT（自作アプリ「不動産API」経由）での使い方（現行の実態）**:
  1. ChatGPT の Developer Mode / アプリ設定で、カスタムアプリ（例: **「不動産API」**）の MCP URL に `https://real-estate-mcp-five.vercel.app/mcp` を登録します。
  2. ツール一覧を更新・再スキャンします。
  3. チャットでそのアプリ（「不動産API」）を選択し、`health` ツールを実行して接続確認します。
- その他の MCP クライアント（Streamable HTTP に対応するもの）でも、MCP URL に `https://real-estate-mcp-five.vercel.app/mcp` を指定すれば接続できます（認証ヘッダー不要）。

## ツールの例（本番 tools/list の実在名 / 13プロバイダ・37ツール）

本番の `tools/list`（2026-12-08 時点の実測）では **37ツール** が公開されています（**13プロバイダ**構成）。代表例:

- `health`（13プロバイダの本番読み取りで疎通確認）
- `real_estate_research`（統合リサーチ。`reinfolib`/`nta`/`dobox`/`estat`/`japanpost`/`gspace`/`yahoo`/`jshis`/`plateau`/`gsi` などを任意入力で実行し、各サービスの `ok` / `error` / `skipped` / `not_applicable` を分離）
- 例: `reinfolib_municipalities` / `reinfolib_transactions` / `nta_search_name` / `nta_lookup_numbers` / `dobox_search_datasets` / `dobox_get_dataset`
- 例: `estat_search_stats` / `estat_get_stats` / `japanpost_postal_lookup` / `japanpost_address_search`
- 例: `gspace_search_datasets` / `gspace_get_dataset` / `gspace_get_resource` / `yahoo_geocode` / `yahoo_reverse_geocode` / `yahoo_local_search`
- 例: `egov_law_search` / `egov_law_get` / `egov_law_revisions` / `jshis_hazard` / `jshis_ground_info` / `plateau_search` / `plateau_city_info`
- 例: `gsi_elevation` / `gsi_distance` / `gsi_coordinate_convert` / `kkj_search_procurements`
- 例: `reinfolib_appraisal_reports` / `reinfolib_price_points` / `reinfolib_land_price_points` / `reinfolib_tile_data`
- 例: `moj_parcel_datasets` / `ksj_datasets` / `ksj_download_links` / `ekispert_station`

全37ツールの正式名・引数は `tools/list` を参照してください（READMEの一覧節「MCPツール」も参照）。

## health の見方（`health` ツール）

`health` は 13プロバイダへ小さな本番読み取りリクエストを実行します。結果の見方（現行の実装に合わせた要点）:

- `estat_status` は **`ok` / `slow` / `timeout` の3値**です。
- **e-Stat が `timeout` でも `all_ok` が `true` になることがあります**（2026-12-04 の対策）。`all_ok` は「e-Stat 以外の 12 プロバイダが設定済みかつライブデータ取得できたこと」を基準にした総合判定であり、e-Stat は `estat_status` として別途報告されます。
- `providers` に各プロバイダの状態、`configured`（/healthz 相当の設定有無の要約）を確認できます。公開5 API など認証情報なしで利用できるものは、設定済みとして検証される場合があります。

## Railway Secret Variables

RailwayのProduction Variablesへ、次の12項目をSecretとして登録します。値はソース、Git、ZIP、README、ログ、MCPレスポンスへ置きません。

```text
MLIT_API_KEY
NTA_APPLICATION_ID
DOBOX_CLIENT_ID
DOBOX_CLIENT_SECRET
DOBOX_USERNAME
DOBOX_PASSWORD
ESTAT_APP_ID
JAPANPOST_CLIENT_ID
JAPANPOST_CLIENT_SECRET
GSPACE_API_TOKEN
YAHOO_CLIENT_ID
EKISPERT_API_KEY
```

`REINFOLIB_API_KEY` と `NTA_APP_ID` は旧版との互換エイリアスとしても受け付けます。実行時は新しい `MLIT_API_KEY` / `NTA_APPLICATION_ID` を優先します。

非秘密の既定エンドポイントは `.env.example` に記載しています。DoboXの認証方式は公式OpenAPIと実アカウントの接続結果で確定した `POST /oauth/token`、`grant_type=password`、`client_id`、`client_secret`、`username`、`password`、Bearer API呼び出しです。通常のDoboX Webログイン資格情報はAPI認証に使用しません。

## MCPツール

既存8ツールは名前と互換性を維持し、e-Stat以降の21ツール、不動産情報ライブラリ拡張4ツール、法務省地図・国土数値情報拡張3ツール、駅すぱあと1ツールを追加しています（合計37ツール）。

1. `health`
2. `reinfolib_municipalities`
3. `reinfolib_transactions`
4. `nta_search_name`
5. `nta_lookup_numbers`
6. `dobox_search_datasets`
7. `dobox_get_dataset`
8. `real_estate_research`
9. `estat_search_stats`
10. `estat_get_stats`
11. `japanpost_postal_lookup`
12. `japanpost_address_search`
13. `gspace_search_datasets`
14. `gspace_get_dataset`
15. `gspace_get_resource`
16. `yahoo_geocode`
17. `yahoo_reverse_geocode`
18. `yahoo_local_search`
19. `egov_law_search`
20. `egov_law_get`
21. `egov_law_revisions`
22. `jshis_hazard`
23. `jshis_ground_info`
24. `plateau_search`
25. `plateau_city_info`
26. `gsi_elevation`
27. `gsi_distance`
28. `gsi_coordinate_convert`
29. `kkj_search_procurements`
30. `reinfolib_appraisal_reports`
31. `reinfolib_price_points`
32. `reinfolib_land_price_points`
33. `reinfolib_tile_data`
34. `moj_parcel_datasets`
35. `ksj_datasets`
36. `ksj_download_links`
37. `ekispert_station`

e-Statの検索・データ応答、CKANメタデータ、外部API応答は上限を設けて要約し、巨大なレスポンスをMCPへそのまま返しません。`real_estate_research` は `reinfolib`、`nta`、`dobox`、`estat`、`japanpost`、`gspace`、`yahoo`、`jshis`、`plateau`、`gsi` を任意入力で実行し、各サービスの `ok` / `error` / `skipped` / `not_applicable` を分離します。官公需は物件調査とは性質が異なるため統合していません。

### 公開APIの実装方針

- [e-Gov 法令API V2](https://laws.e-gov.go.jp/api/2/swagger-ui) の `laws`、`keyword`、`law_data`、`law_revisions` を使用します。
- [J-SHIS API一覧](https://www.j-shis.bosai.go.jp/api-list) と [地震ハザード](https://www.j-shis.bosai.go.jp/api-pshm-meshinfo)／[表層地盤](https://www.j-shis.bosai.go.jp/api-sstruct-meshinfo) のGeoJSON APIを使用します。
- [PLATEAU API](https://docs.plateauview.mlit.go.jp/api/) は [GraphQL](https://docs.plateauview.mlit.go.jp/api/graphql/) を優先し、試験提供のスキーマ変更時は公開RESTカタログへフォールバックします。
- [国土地理院の標高API](https://maps.gsi.go.jp/development/elevation_s.html) と [測量計算API](https://vldb.gsi.go.jp/sokuchi/surveycalc/api_help.html) を使用します。
- [官公需情報ポータルAPI仕様書](https://www.kkj.go.jp/doc/ja/api_guide.pdf) の検索XMLを正規化して返します。

## ChatGPT接続

ChatGPTのDeveloper Mode / Apps設定で上記URLをcustom appのMCP URLとして登録し、Toolsを更新・再スキャンします。チャットでアプリを選択して `health` を実行し、`providers` の12キーと `all_ok` を確認します。公開ツールは追加のSecretなしで認識されます。

## ローカル検証

```bash
pip install -r requirements.txt
PYTHONPATH=. pytest -q
python -m compileall -q app scripts index.py
python scripts/build_manifest.py .
python scripts/verify_manifest.py .
```

## セキュリティ

- APIキー、Application ID、client ID、client secret、password、JWT、access tokenをコード・Git・ZIP・テストfixture・ログ・例外・MCPレスポンスへ出力しません。
- SecretはRailwayのSecret Variables、または自己ホスト時のAES-256-GCM暗号化ストアで管理します。
- APIエラーは認証ヘッダー、URLクエリ、リクエスト本文を例外へ含めません。
- ユーザー入力をURLホストや任意エンドポイントへ使わず、エンドポイントは設定値を検証します。
