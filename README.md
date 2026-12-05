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

## 公開MCP

Vercel Productionで公開しています。

```text
https://real-estate-mcp-five.vercel.app/mcp
```

`/mcp` はStreamable HTTPのJSON-RPC POSTエンドポイント、`/healthz` は設定確認専用です（外部プロバイダーへの実呼び出しはせず、設定の有無だけを高速に返します）。`health` MCPツールは13プロバイダーへ小さな本番読み取りリクエストを実行し、13件すべてが設定済みかつデータを返した場合だけ `all_ok: true` を返します。公開5 APIは認証情報なしで構成済みとして検証されます。

過去にはRailway Production（`real-estate-mcp-production-791d.up.railway.app`）で公開していましたが、現行の本番は上記Vercel URLです。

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
