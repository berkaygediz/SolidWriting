# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""ja interface strings for SolidWriting."""

from __future__ import annotations

STRINGS: dict[str, str] = {
    "1 app allowed.": "1 個のアプリを許可しています。",
    "1 personal template": "個人用テンプレート 1 件",
    "1 recovery draft ready.": "復元用の下書きが 1 件準備できています。",
    "1 saved approval.": "保存された承認が 1 件あります。",
    "A local word-break table derived from the public-domain Moby Hyphenator II word list.": (
        "パブリックドメインの Moby Hyphenator II 単語リストに基づくローカル改行位置テーブル。"
    ),
    "A3": "A3",
    "A4": "A4",
    "A5": "A5",
    "About": "バージョン情報",
    "About SolidWriting": "SolidWriting について",
    "Accept messages from the Meshranium relay on your network. Off by default.": (
        "ネットワーク上の Meshranium 中継からのメッセージを受け入れます。既定ではオフです。"
    ),
    "Active, {clock} left (127.0.0.1 only)": "有効、残り {clock}（127.0.0.1 のみ）",
    "Add": "追加",
    "Add a bookmark for the current selection": "現在の選択範囲にブックマークを追加",
    "Add bookmark": "ブックマークを追加",
    "Add word...": "単語を追加...",
    "Adjust control spacing and typography on mobile screens.": (
        "モバイル画面の余白と文字サイズを調整します。"
    ),
    "All": "すべて",
    "All documents": "すべてのドキュメント",
    "All pages": "すべてのページ",
    "Allow 127.0.0.1 relay routing for 5 minutes.": "5 分間、127.0.0.1 の中継を許可します。",
    "Allow LAN relay peers": "LAN 中継ピアを許可",
    (
        "Allow an AI assistant to run SolidWriting tools from a terminal or MCP client. Off"
        " "
        "by default."
    ): (
        "AI アシスタントがターミナルまたは MCP クライアントから SolidWriting "
        "ツールを実行できるようにします。既定ではオフです。"
    ),
    (
        "Allow local scripts to ask the open window for basic document info over a private "
        "local channel. Off by default."
    ): (
        "ローカルスクリプトがプライベートなローカルチャネル経由で開いているウィンドウに基本"
        "のドキュメント情報を問い合わせられるようにします。既定ではオフです。"
    ),
    "Allowed Apps": "許可するアプリ",
    "Always": "常に",
    "Animate panels, transitions, and editing feedback.": (
        "パネル、切り替え、編集フィードバックをアニメーション表示します。"
    ),
    "Animate zoom changes and caret motion.": (
        "ズームの変化とカーソルの動きをアニメーション表示します。"
    ),
    "Animate zoom changes on the canvas.": (
        "キャンバス上のズーム変化をアニメーション表示します。"
    ),
    "Animation effects": "アニメーション効果",
    "Apache 2.0": "Apache 2.0",
    "Applied.": "適用しました。",
    "Apply": "適用",
    (
        "Approving a transfer saves it for that app and document or folder. Select a saved "
        "approval to revoke it."
    ): (
        "転送を承認すると、そのアプリとドキュメントまたはフォルダーに対して承認が保存されま"
        "す。取り消すには保存された承認を選択してください。"
    ),
    "Apps are blocked until you allow them here. Changes save immediately.": (
        "ここで許可するまでアプリはブロックされます。変更はすぐに保存されます。"
    ),
    "Ask before opening documents or images sent over IPC.": (
        "IPC 経由で送信されたドキュメントや画像を開く前に確認します。"
    ),
    "Ask for approval again the next time this app sends content.": (
        "このアプリが次にコンテンツを送信するとき、もう一度承認を求めます。"
    ),
    "Author": "作成者",
    "Author initials": "作成者のイニシャル",
    "Author name": "作成者名",
    "Auto": "自動",
    "Auto uses the document page orientation.": (
        "自動ではドキュメントのページの向きを使用します。"
    ),
    "AutoCorrect": "オートコレクト",
    "AutoRecovery drafts": "自動復元の下書き",
    "AutoRecovery saves unsaved edits every minute.": (
        "自動復元は未保存の編集を 1 分ごとに保存します。"
    ),
    "AutoSave": "自動保存",
    "Automatic hyphenation": "自動ハイフネーション",
    "Automatically save changes to the current file": "変更を現在のファイルに自動保存する",
    "Back": "戻る",
    "Back to Document": "ドキュメントに戻る",
    "Back to document": "ドキュメントに戻る",
    "Blank": "白紙",
    "Blank Document": "白紙のドキュメント",
    "Blink the insertion caret.": "挿入カーソルを点滅させます。",
    "Bold": "太字",
    "Bookmarks": "ブックマーク",
    "Browse": "参照",
    "Browse all {count} templates": "{count} 件のテンプレートをすべて表示",
    "Browse for a document": "ドキュメントを参照",
    "Browse this device for a document": "このデバイスからドキュメントを参照",
    "Browse…": "参照…",
    "Built-in templates": "組み込みテンプレート",
    "Bundled fonts": "同梱フォント",
    "Bundled fonts and licenses": "同梱フォントとライセンス",
    "Business Letter": "ビジネスレター",
    "CLI": "CLI",
    "CLI & MCP": "CLI と MCP",
    "Cancel": "キャンセル",
    "Caret animation": "カーソルアニメーション",
    "Characters": "文字数",
    "Characters (no spaces)": "文字数（空白なし）",
    "Characters (with spaces)": "文字数（空白あり）",
    "Check Relay": "中継を確認",
    "Check that Meshranium Connect is listening on 127.0.0.1:{port}.": (
        "Meshranium Connect が 127.0.0.1:{port} で待ち受けているか確認してください。"
    ),
    "Checking the local relay...": "ローカル中継を確認しています...",
    "Checking...": "確認中...",
    "Choose a folder in Options to add personal templates.": (
        "オプションでフォルダーを選択すると個人用テンプレートを追加できます。"
    ),
    "Choose one-sided or two-sided printing.": "片面印刷または両面印刷を選択します。",
    "Clear": "クリア",
    "Clear Activity": "履歴を消去",
    "Clear unpinned recent documents": "ピン留めされていない最近のドキュメントを消去",
    "Clear unpinned recent documents. Files are not deleted.": (
        "ピン留めされていない最近のドキュメントを消去します。ファイルは削除されません。"
    ),
    "Clipboard": "クリップボード",
    "Close": "閉じる",
    "Close current document": "現在のドキュメントを閉じる",
    "Close navigator": "ナビゲーターを閉じる",
    "Close the current document": "現在のドキュメントを閉じます",
    "Collapse section": "セクションを折りたたむ",
    "Collate": "部単位",
    "Collate is available when printing more than one copy.": (
        "部単位は 2 部以上印刷する場合に使用できます。"
    ),
    "Colours for the whole app.": "アプリ全体の配色。",
    "Comments": "コメント",
    "Community": "コミュニティ",
    "Compact": "コンパクト",
    "Confirm external files": "外部ファイルを確認",
    (
        "Connect an AI assistant or a local script to SolidWriting. Both controls above are"
        " "
        "off by default. Live tools such as live_status and live_read act on the document "
        "open in this window."
    ): (
        "AI アシスタントまたはローカルスクリプトを SolidWriting に接続します。上記の 2 "
        "つのコントロールは既定ではオフです。live_status や live_read "
        "などのライブツールは、このウィンドウで開いているドキュメントに対して動作します。"
    ),
    "Connection": "接続",
    "Connection works. SolidWriting answered in {ms} ms.": (
        "接続は正常です。SolidWriting が {ms} ms で応答しました。"
    ),
    "Content preview": "内容のプレビュー",
    "Continue Without Restoring": "復元せずに続行",
    (
        "Contributions are welcome through the project repository and issue tracker. The "
        "project follows the Contributor Covenant Code of Conduct, version 2.1."
    ): (
        "プロジェクトリポジトリと課題トラッカーを通じて貢献を歓迎します。本プロジェクトは "
        "Contributor Covenant 行動規範バージョン 2.1 に従います。"
    ),
    "Contributors": "貢献者",
    "Copied!": "コピーしました",
    "Copies": "部数",
    "Copy": "コピー",
    "Copy MCP Config": "MCP 設定をコピー",
    "Copy Prompt Guide": "プロンプトガイドをコピー",
    (
        "Copy this block into your MCP client's server settings. It starts the stdio tools "
        "in this installation."
    ): (
        "このブロックを MCP "
        "クライアントのサーバー設定にコピーしてください。このインストールの stdio "
        "ツールが起動します。"
    ),
    "Could not create folder: {error}": "フォルダーを作成できませんでした: {error}",
    "Could not open folder: {path}": "フォルダーを開けませんでした: {path}",
    "Could not open template: {name}": "テンプレートを開けませんでした: {name}",
    "Could not open {name}.": "{name} を開けませんでした。",
    "Could not open {name}: {error}": "{name} を開けませんでした: {error}",
    (
        "Could not reach the local relay. Check that Meshranium Connect is running, then "
        "try again."
    ): (
        "ローカル中継に接続できませんでした。Meshranium Connect "
        "が実行中か確認してから、もう一度お試しください。"
    ),
    "Could not start the local service: {detail}": (
        "ローカルサービスを開始できませんでした: {detail}"
    ),
    "Cream": "クリーム",
    "Create Folder": "フォルダーを作成",
    "Create a document from a template": "テンプレートからドキュメントを作成",
    "Current page": "現在のページ",
    "Current page is not available.": "現在のページは使用できません。",
    "Custom dictionary words": "カスタム辞書の単語",
    "Custom range": "カスタム範囲",
    "Custom range: page numbers or ranges such as 1, 3-5.": (
        "カスタム範囲: 1, 3-5 のようなページ番号または範囲。"
    ),
    "Cut": "切り取り",
    "DOCM (OOXML, macros)": "DOCM (OOXML、マクロ)",
    "DOCX (OOXML)": "DOCX (OOXML 文書)",
    "Dark Mode": "ダークモード",
    "Dark Page": "ダークページ",
    "Dark page": "ダークページ",
    "Dark paper for uncolored pages.": "色なしページ用の暗い用紙。",
    "Default page size": "既定のページサイズ",
    "Default save format": "既定の保存形式",
    "Delete": "削除",
    "Delete Local Copy": "ローカルコピーを削除",
    "Delete bookmark": "ブックマークを削除",
    "Delete selected bookmark": "選択したブックマークを削除",
    "Delete the selected local recovery copy?\nYour original files are unaffected.": (
        "選択したローカル復元コピーを削除しますか？\n元のファイルには影響しません。"
    ),
    "Description": "説明",
    "Design": "デザイン",
    "Desktop and mobile word processor.": "デスクトップとモバイル向けのワードプロセッサー。",
    (
        "Deterministic pure-Python layout and pagination with font metrics read from Qt and"
        " "
        "bundled fonts."
    ): (
        "Qt と同梱フォントから読み取ったフォントメトリクスを使用する、決定的な純 Python "
        "のレイアウトとページ分割。"
    ),
    "Developer": "開発",
    "Device storage": "デバイスストレージ",
    "Dictionaries folder": "辞書フォルダー",
    "Dictionary": "辞書",
    "Dictionary used for spelling checks.": "スペルチェックに使用する辞書。",
    "Direct formatting on this text": "このテキストに直接書式が適用されています",
    "Dismiss": "閉じる",
    "Display": "表示",
    "Distance covered by one wheel notch.": "ホイール 1 ノッチで移動する距離。",
    "Document Info": "ドキュメント情報",
    "Document statistics": "ドキュメント統計",
    (
        "Documents are processed locally on this device. SolidWriting has zero telemetry "
        "and makes no automatic network requests. Recovery drafts stay encrypted on your "
        "device, and the application source is Apache-2.0 licensed."
    ): (
        "ドキュメントはこのデバイス上でローカルに処理されます。SolidWriting "
        "はテレメトリを収集せず、自動的なネットワーク要求も行いません。復元用の下書きはデバ"
        "イス上で暗号化されたまま保持され、アプリケーションのソースコードは "
        "Apache-2.0 ライセンスです。"
    ),
    "Done": "完了",
    "Draft": "下書き",
    "Draw": "描画",
    (
        "Each shipped locale carries a complete catalog for the shared interface keys "
        "({keys} keys in English). Right-to-left interface locales are not shipped in this "
        "release."
    ): (
        "同梱される各ロケールは、共有インターフェースキー（英語で {keys} "
        "キー）の完全なカタログを備えています。右から左に記述するインターフェースロケールは"
        "このリリースでは同梱されません。"
    ),
    "Editable OpenDocument text file for ODF and other ODF editors.": (
        "ODF やその他の ODF エディター用の編集可能な OpenDocument テキストファイル。"
    ),
    "Editable OOXML document for sharing and further editing.": (
        "共有やさらなる編集のための編集可能な OOXML ドキュメント。"
    ),
    "Editing": "編集",
    "Enable for 5 Minutes": "5 分間有効にする",
    "End the relay session immediately.": "中継セッションをすぐに終了します。",
    "English": "英語",
    "English is the fallback for any untranslated interface string.": (
        "未翻訳のインターフェース文字列は英語がフォールバックになります。"
    ),
    "Equation Tools": "数式ツール",
    "Even pages": "偶数ページ",
    "Expand section": "セクションを展開",
    "Export": "エクスポート",
    "Export Diagnostics": "診断情報をエクスポート",
    "Export Diagnostics...": "診断情報をエクスポート...",
    "Export Document": "ドキュメントをエクスポート",
    "Export a copy of the document": "ドキュメントのコピーをエクスポート",
    "FODT (Flat XML)": "FODT (フラット XML)",
    "Fast": "速い",
    "File": "ファイル",
    "File / Batch": "ファイル / バッチ",
    "File details": "ファイルの詳細",
    "File not found": "ファイルが見つかりません",
    "Filter headings": "見出しを絞り込み",
    "Filter headings…": "見出しを絞り込み…",
    "Fit": "合わせる",
    "Fit page to preview width": "プレビュー幅にページを合わせる",
    "Fit to page": "ページに合わせる",
    "Fit to width": "幅に合わせる",
    "Fix smart punctuation and capitals while you type.": (
        "入力中にスマート句読点と大文字を自動修正します。"
    ),
    "Fixed-layout PDF for printing, sharing and archiving.": (
        "印刷、共有、アーカイブ用の固定レイアウト PDF。"
    ),
    "Flat OpenDocument (.fodt)": "フラット OpenDocument (.fodt)",
    "Focus View": "フォーカスビュー",
    "Folder not created yet": "フォルダーはまだ作成されていません",
    "Font": "フォント",
    "Footnotes": "脚注",
    "Format": "形式",
    "Format Painter": "書式のコピー",
    "Format Picture": "図の書式設定",
    "Format Shape": "図形の書式設定",
    "Format suggested in Save As.": "名前を付けて保存で提案される形式。",
    "Formatting Marks": "編集記号",
    (
        "Full license and third-party notice files ship with SolidWriting as LICENSE, "
        "NOTICE, THIRD_PARTY_NOTICES.md, COPYING and COPYING.LESSER."
    ): (
        "完全なライセンスとサードパーティ通知ファイルは、LICENSE、NOTICE、THIRD_PARTY_NOTIC"
        "ES.md、COPYING、COPYING.LESSER が SolidWriting に同梱されています。"
    ),
    "Full ribbon or a compact command bar.": "フルリボンまたはコンパクトなコマンドバー。",
    "General": "一般",
    "GitHub": "GitHub",
    "Glide the caret between edits.": "編集間でカーソルを滑らかに移動します。",
    "Good afternoon": "こんにちは",
    "Good evening": "こんばんは",
    "Good morning": "おはようございます",
    "Got it": "了解",
    "Grammar as you type": "入力中の文法チェック",
    "Granted at {time}": "{time} に許可",
    "Grayscale": "グレースケール",
    "Grayscale printing is not supported by this printer.": (
        "このプリンターはグレースケール印刷をサポートしていません。"
    ),
    "Gridlines": "グリッド線",
    "HTML": "HTML 形式",
    "HTML (.html)": "HTML ファイル (.html)",
    "Headings": "見出し",
    "Help": "ヘルプ",
    "Hidden bookmarks": "隠しブックマーク",
    "Hide Advanced Diagnostics": "詳細診断を非表示",
    "Hide Details": "詳細を隠す",
    "Home": "ホーム",
    "How many recent files to keep.": "保持する最近のファイル数。",
    "Ignore uppercase words": "大文字の単語を無視",
    "Images & shapes": "画像と図形",
    "Include page colors in print output.": "印刷出力にページの色を含めます。",
    "Include tracked changes and comments in the printed output.": (
        "印刷出力に変更履歴とコメントを含めます。"
    ),
    "Included tools": "含まれるツール",
    "Incoming Meshranium content": "受信した Meshranium の内容",
    "Info": "情報",
    "Insert": "挿入",
    "Insert Endnote": "文末脚注を挿入",
    "Insert Field": "フィールドを挿入",
    "Insert Footnote": "脚注を挿入",
    "Inspector": "インスペクター",
    "Interface language": "インターフェース言語",
    "Interface locale coverage": "インターフェースロケールの範囲",
    "Interface scale": "インターフェースの拡大率",
    "Interpolate mouse-wheel scrolling for fluid page motion.": (
        "滑らかなページ移動のためマウスホイールスクロールを補間します。"
    ),
    "Issues": "Issue",
    "Italic": "斜体",
    "Just now": "たった今",
    "Keep a backup copy": "バックアップコピーを保持",
    "Keep recently opened files on Home.": "最近開いたファイルをホームに保持します。",
    "Keep the previous saved file next to the new one.": (
        "以前に保存したファイルを新しいファイルの隣に保持します。"
    ),
    "Keyboard Shortcuts...": "キーボード ショートカット...",
    "Landscape": "横",
    "Language": "言語",
    "Language and text data": "言語とテキストデータ",
    "Language data": "言語データ",
    "Language of Ribbon tabs.": "リボンタブの言語。",
    "Layout": "レイアウト",
    "Layout Options": "レイアウト オプション",
    "Layout and measurement": "レイアウトと計測",
    "Layout paused - page list unavailable until layout completes.": (
        "レイアウト一時停止中 - 完了までページ一覧は利用できません。"
    ),
    "Leave out created, modified and printed times.": "作成、変更、印刷の日時を省略します。",
    "Leave out document creator and last-modified-by.": (
        "ドキュメントの作成者と最終更新者を省略します。"
    ),
    "Legal": "法的情報",
    "Legal notices": "法的通知",
    "Letter": "レター",
    "Libraries / licenses": "ライブラリ / ライセンス",
    "License": "ライセンス",
    "Licenses": "ライセンス",
    "Listening": "待ち受け中",
    "Listening. Allowed apps on this device can reach SolidWriting.": (
        "待ち受け中です。このデバイスで許可されたアプリから SolidWriting にアクセスできます。"
    ),
    "Live Window": "ライブウィンドウ",
    "Live endpoint": "ライブエンドポイント",
    (
        "Local IPC bridge for desktop, mobile and extension integrations; it is not an AI "
        "model and stays off by default."
    ): (
        "デスクトップ、モバイル、拡張機能の統合用のローカル IPC ブリッジです。AI "
        "モデルではなく、既定ではオフのままです。"
    ),
    "Local JSON automation": "ローカル JSON 自動化",
    "Local LLM Service": "ローカル LLM サービス",
    "Local Relay": "ローカル中継",
    "Local channel: {endpoint}": "ローカルチャネル: {endpoint}",
    "Local data and components": "ローカルデータとコンポーネント",
    "Local summary service URL": "ローカル要約サービスの URL",
    "Location": "場所",
    "Long edge": "長辺",
    "MCP client configuration": "MCP クライアント設定",
    "MCP stdio tools": "MCP stdio ツール",
    (
        "Macro-enabled OOXML package for workflows that require a .docm container; exported "
        "files strip macros."
    ): (
        ".docm コンテナーを必要とするワークフロー用のマクロ有効 OOXML "
        "パッケージ。エクスポートされたファイルからはマクロが削除されます。"
    ),
    "Markdown": "Markdown 形式",
    "Markdown (.md)": "Markdown ファイル (.md)",
    "Markdown Source": "Markdown ソース",
    "Markdown text with lightweight formatting for notes, documentation and the web.": (
        "メモ、ドキュメント、Web 用の軽量な書式を持つ Markdown テキスト。"
    ),
    "Marks": "ブックマーク",
    "Markup printing is not available.": "マークアップ印刷は使用できません。",
    "Measurement scale shown on horizontal and vertical rulers.": (
        "水平・垂直ルーラーに表示する目盛りの単位。"
    ),
    "Menu bar": "メニューバー",
    "Meshranium": "Meshranium",
    "Meshranium Connect": "Meshranium Connect",
    "Meshranium Connect answered on 127.0.0.1:{port}.": (
        "Meshranium Connect が 127.0.0.1:{port} で応答しました。"
    ),
    "Meshranium Connect is off. Turn it on first.": (
        "Meshranium Connect はオフです。先にオンにしてください。"
    ),
    "Meshranium Links": "Meshranium リンク",
    "Meshranium Mobile": "Meshranium Mobile",
    "Meshranium request": "Meshranium の要求",
    "Mini Toolbar on selection": "選択時のミニツールバー",
    "Minimal": "ミニマル",
    "Mobile density": "モバイル密度",
    "Moby Hyphenator II": "Moby Hyphenator II 単語リスト",
    "Models": "モデル",
    "More print settings": "その他の印刷設定",
    "Mouse wheel scroll speed": "マウスホイールのスクロール速度",
    "Multiple Pages": "複数ページ",
    "My templates": "マイ テンプレート",
    "Navigation": "ナビゲーション",
    "Needs attention": "要確認",
    "New": "新規",
    "No activity yet.": "まだ履歴はありません。",
    "No apps allowed yet.": "許可されたアプリはまだありません。",
    "No folder selected.": "フォルダーが選択されていません。",
    "No generative models are bundled": "生成モデルは同梱されていません",
    "No images, shapes, tables or equations yet.": "画像・図形・表・数式はまだありません。",
    "No matches": "一致する項目はありません",
    "No matching settings": "一致する設定がありません",
    "No pages match the selected options.": "選択したオプションに一致するページはありません。",
    "No pages will be printed.": "印刷されるページはありません。",
    "No personal templates found.": "個人用テンプレートが見つかりません。",
    "No personal templates match.": "一致する個人用テンプレートはありません。",
    "No preview available.": "プレビューはありません。",
    "No printer is selected.": "プリンターが選択されていません。",
    "No recent file matches \"{query}\".": "\"{query}\" に一致する最近のファイルはありません。",
    "No recent files": "最近のファイルはありません",
    "No recent files yet": "最近のファイルはまだありません",
    "No recovery drafts yet. AutoRecovery saves unsaved edits every minute.": (
        "復元用の下書きはまだありません。自動復元は未保存の編集を 1 分ごとに保存します。"
    ),
    "No saved approvals.": "保存された承認はありません。",
    "No scaling": "拡大縮小なし",
    "No selected pages are available.": "選択したページは使用できません。",
    "No selection is available.": "選択範囲がありません。",
    (
        "No spell-check dictionary is bundled. Optional Hunspell-style .dic files are "
        "loaded from the configured Dictionaries folder, plus the user's custom word list."
    ): (
        "スペルチェック辞書は同梱されていません。オプションの Hunspell 形式 .dic "
        "ファイルは設定された辞書フォルダーから読み込まれ、ユーザーのカスタム単語リストも使"
        "用されます。"
    ),
    "No styles defined.": "スタイルが定義されていません。",
    "No templates available.": "利用できるテンプレートはありません。",
    "No templates folder configured.": "テンプレートフォルダーが設定されていません。",
    "No tests run yet.": "まだテストは実行されていません。",
    "Normal": "標準",
    "Not available in this build.": "このビルドでは使用できません。",
    (
        "Not bundled. Optional Hunspell-style .dic files are loaded from the configured "
        "Dictionaries folder with no network access."
    ): (
        "同梱されていません。オプションの Hunspell 形式 .dic "
        "ファイルは、ネットワークアクセスなしで設定された辞書フォルダーから読み込まれます。"
    ),
    "Not checked": "未確認",
    "Not set": "未設定",
    "Number of copies to print.": "印刷する部数。",
    "Number of document pages printed on each sheet.": (
        "1 枚の用紙に印刷するドキュメントページ数。"
    ),
    "ODT (OpenDocument)": "ODT (OpenDocument 文書)",
    "OTT (Template)": "OTT (テンプレート)",
    "Objects": "オブジェクト",
    "Odd pages": "奇数ページ",
    "Off": "オフ",
    "Off (explicit opt-in required)": "オフ（明示的な同意が必要）",
    "Off. Nothing is listening on this device.": (
        "オフです。このデバイスでは何も待ち受けていません。"
    ),
    "On": "オン",
    "On startup": "起動時",
    "One Page": "1 ページ",
    "One word per line or comma-separated": "1 行に 1 語、またはカンマ区切り",
    "One-sided": "片面",
    "Only connections from 127.0.0.1 are accepted during this session.": (
        "このセッション中は 127.0.0.1 からの接続のみ受け付けます。"
    ),
    "Open": "開く",
    "Open Document": "ドキュメントを開く",
    "Open Folder": "フォルダーを開く",
    "Open Settings": "設定を開く",
    "Open Template": "テンプレートを開く",
    "Open a document from this device": "このデバイスからドキュメントを開く",
    "Open a document from this device or recent files": (
        "このデバイスまたは最近のファイルからドキュメントを開く"
    ),
    "Open a template file from this device": "このデバイスからテンプレートファイルを開く",
    "Open document": "ドキュメントを開く",
    "Open print preview": "印刷プレビューを開く",
    "Open selected recent document": "選択した最近のドキュメントを開く",
    "Open template": "テンプレートを開く",
    "Open the selected file": "選択したファイルを開く",
    "Open the selected recent document": "選択した最近のドキュメントを開きます",
    "Open the selected recovery draft as an unsaved copy. Your original file stays unchanged.": (
        "選択した復元用の下書きを未保存のコピーとして開きます。元のファイルは変更されません。"
    ),
    "Open the system printer properties and options.": (
        "システムのプリンターのプロパティとオプションを開きます。"
    ),
    "OpenDocument Template (.ott)": "OpenDocument テンプレート (.ott)",
    "OpenDocument Text (.odt)": "OpenDocument テキスト (.odt)",
    "OpenDocument template with preset styles and page setup for new documents.": (
        "新しいドキュメント用にスタイルとページ設定が事前定義された OpenDocument テンプレート。"
    ),
    "Optional. Routes allowed requests through 127.0.0.1 for up to 5 minutes at a time.": (
        "任意。許可された要求を 1 回につき最大 5 分間、127.0.0.1 経由で転送します。"
    ),
    "Options": "オプション",
    "Order the list by name, or by position in the document": (
        "名前順または文書内の位置順に並べ替え"
    ),
    "Orientation": "向き",
    "Outline": "アウトライン",
    "PDF (.pdf)": "PDF ファイル (.pdf)",
    "PDF (Export)": "PDF (エクスポート)",
    "Page": "ページ",
    "Page Width": "ページ幅",
    "Page parity": "ページの奇数/偶数",
    "Page selection": "ページの選択",
    "Page size": "ページサイズ",
    "Page {current} of {total}": "{current} / {total} ページ",
    "Page {number}": "{number} ページ",
    "Pages": "ページ",
    "Pages and ranges": "ページと範囲",
    "Pages per sheet": "1 枚あたりのページ数",
    "Paper size used for new documents created from the Start Screen.": (
        "スタート画面から作成する新しいドキュメントに使用する用紙サイズ。"
    ),
    "Paper tint for uncolored pages.": "色なしページの用紙の色合い。",
    "Paragraph": "段落",
    "Paragraphs & blocks": "段落とブロック",
    "Parity": "奇数/偶数",
    "Paste": "貼り付け",
    "Path is not a folder": "パスがフォルダーではありません",
    "Personal .dotx and .ott templates in this folder appear on the Start screen.": (
        "このフォルダー内の個人用 .dotx および .ott テンプレートがスタート画面に表示されます。"
    ),
    "Personal template": "個人用テンプレート",
    "Personal templates": "個人用テンプレート",
    "Picture Format": "図の書式",
    "Pin": "ピン留め",
    "Pin or unpin selected recent file": "選択した最近のファイルをピン留め/解除",
    "Pin or unpin the selected recent file": "選択した最近のファイルをピン留めまたは解除します",
    "Plain text (.txt)": "プレーンテキスト (.txt)",
    "Portrait": "縦",
    "Preparing pages…": "ページを準備中…",
    "Preview and save redacted local diagnostics": (
        "秘匿化したローカル診断情報をプレビューして保存"
    ),
    "Preview zoom": "プレビューのズーム",
    "Print": "印刷",
    "Print Layout": "印刷レイアウト",
    "Print Markup": "マークアップを印刷",
    "Print all pages, or only odd or even numbered pages.": (
        "すべてのページ、または奇数/偶数ページのみを印刷します。"
    ),
    "Print copies in page order (collated).": "部ごとにページ順に印刷します（部単位）。",
    "Print page backgrounds": "ページ背景を印刷",
    "Print pages in grayscale.": "ページをグレースケールで印刷します。",
    "Print preview...": "印刷プレビュー...",
    "Printer": "プリンター",
    "Printer Properties": "プリンターのプロパティ",
    "Printer properties": "プリンターのプロパティ",
    "Printer properties are not available for this printer.": (
        "このプリンターではプロパティを使用できません。"
    ),
    "Privacy": "プライバシー",
    (
        "Private local link between SolidWriting and Meshranium apps on this device. Off by"
        " "
        "default."
    ): (
        "このデバイス上の SolidWriting と Meshranium "
        "アプリを結ぶプライベートなローカル接続です。既定ではオフです。"
    ),
    "Project links": "プロジェクトリンク",
    "Project maintainer: {author}": "プロジェクト管理者: {author}",
    "Proofing": "校正",
    "Proofing dictionaries": "校正辞書",
    "Proofing language": "校正言語",
    "Properties...": "プロパティ...",
    (
        "Public-domain word list compiled into the automatic hyphenation table at "
        "unified_libs/hyphenation/hyph_data.py."
    ): (
        "パブリックドメインの単語リストを自動ハイフネーションテーブル（unified_libs/hy"
        "phenation/hyph_data.py）にコンパイルしたもの。"
    ),
    "RTF (Rich Text)": "RTF (リッチテキスト)",
    "Range": "範囲",
    "Reachable ({ms} ms)": "到達可能（{ms} ms）",
    "Read Mode": "閲覧モード",
    "Recent Activity": "最近の履歴",
    "Recent Meshranium activity": "最近の Meshranium 履歴",
    "Recent documents": "最近のドキュメント",
    "Recent documents limit": "最近のドキュメントの上限",
    "Recover": "復元",
    "Recover Documents": "ドキュメントを復元",
    "Recover unsaved drafts": "未保存の下書きを復元",
    "Recovered document": "復元されたドキュメント",
    "Recovery drafts": "復元用の下書き",
    "Recovery storage is unavailable on this device.": (
        "このデバイスでは復元ストレージを使用できません。"
    ),
    "References": "参照",
    "Refresh": "更新",
    "Refresh page references in the output.": "出力内のページ参照を更新します。",
    "Refresh personal templates": "個人用テンプレートを更新",
    "Refresh preview": "プレビューを更新",
    "Refresh printers": "プリンターを更新",
    "Refresh recovery drafts": "復元用の下書きを更新",
    "Refresh the list of available printers.": "利用可能なプリンターの一覧を更新します。",
    "Relay session:": "中継セッション:",
    "Relay:": "中継:",
    "Reload personal templates from the templates folder": (
        "テンプレートフォルダーから個人用テンプレートを再読み込み"
    ),
    "Reload the local recovery drafts list.": "ローカル復元用の下書き一覧を再読み込みします。",
    "Remove": "削除",
    "Remove author metadata on save": "保存時に作成者メタデータを削除",
    "Remove selected recent document": "選択した最近のドキュメントを削除",
    "Remove the selected file from recent documents. The file is not deleted.": (
        "選択したファイルを最近のドキュメントから削除します。ファイルは削除されません。"
    ),
    "Remove this local recovery copy from this device. Original files are unaffected.": (
        "このローカル復元コピーをこのデバイスから削除します。元のファイルには影響しません。"
    ),
    "Remove timestamps on save": "保存時にタイムスタンプを削除",
    "Rename": "名前の変更",
    "Rename bookmark": "ブックマークの名前を変更",
    "Rename selected bookmark": "選択したブックマークの名前を変更",
    "Reorder pages…": "ページを並べ替え…",
    "Request from {app}": "{app} からの要求",
    "Reset this text to its paragraph style": "このテキストを段落スタイルにリセット",
    "Reset to Defaults": "既定値に戻す",
    "Resolved folder": "解決されたフォルダー",
    "Restore Draft": "下書きを復元",
    "Restore opens an unsaved copy. Your original file stays unchanged.": (
        "復元すると未保存のコピーが開きます。元のファイルは変更されません。"
    ),
    "Restrict Editing": "編集を制限",
    "Return to the document": "ドキュメントに戻る",
    "Return to the document without opening a recovery draft.": (
        "復元用の下書きを開かずにドキュメントに戻ります。"
    ),
    "Review": "校閲",
    "Review before applying. Nothing changes until you choose Apply.": (
        "適用する前に確認してください。適用を選ぶまで何も変更されません。"
    ),
    (
        "Review the redacted diagnostics below. The zip is created locally and is never "
        "uploaded automatically."
    ): (
        "下の秘匿化された診断情報を確認してください。zip "
        "はローカルで作成され、自動的にアップロードされることはありません。"
    ),
    "Revoke Selected Approval": "選択した承認を取り消す",
    "Ribbon": "リボン",
    "Rich Text Format (.rtf)": "リッチテキスト形式 (.rtf)",
    "Rich Text Format for older word processors and cross-application exchange.": (
        "古いワープロやアプリケーション間の交換用のリッチテキスト形式。"
    ),
    "Ruler": "ルーラー",
    "Ruler units": "ルーラーの単位",
    "Running": "実行中",
    "Sage": "セージ",
    "Save": "保存",
    "Save As": "名前を付けて保存",
    "Save Redacted Diagnostics Zip": "秘匿化した診断 zip を保存",
    "Save Redacted Zip...": "秘匿化した zip を保存...",
    "Save a copy in the selected format": "選択した形式でコピーを保存",
    "Save a local recovery snapshot every minute after changes.": (
        "変更後 1 分ごとにローカル復元スナップショットを保存します。"
    ),
    "Save as PDF": "PDF として保存",
    "Save as PDF (default)": "PDF として保存（既定）",
    "Save changes to the current document": "変更を現在のドキュメントに保存",
    "Save changes to the current file after edits.": (
        "編集後に変更を現在のファイルに保存します。"
    ),
    "Save current document": "現在のドキュメントを保存",
    "Save current document as": "現在のドキュメントを名前を付けて保存",
    "Save export copy": "エクスポートコピーを保存",
    "Save print output": "印刷出力を保存",
    "Save the current document under a new name or format": (
        "現在のドキュメントを新しい名前または形式で保存"
    ),
    "Save these pages as PDF": "これらのページを PDF として保存",
    "Saved": "保存済み",
    "Saved Approvals": "保存された承認",
    "Saved redacted diagnostics to {path}": "秘匿化した診断情報を {path} に保存しました",
    "Saved snapshot from {when}": "{when} の保存済みスナップショット",
    "Scale the document to fit a paper size or page.": (
        "用紙サイズまたはページに合わせてドキュメントを拡大縮小します。"
    ),
    "Scale to paper size": "用紙サイズに合わせて拡大縮小",
    "Scope": "範囲",
    "Screen paper color": "画面の用紙色",
    "Search commands and help...": "コマンドとヘルプを検索...",
    "Search contributors...": "貢献者を検索...",
    "Search recent files...": "最近のファイルを検索...",
    "Search settings...": "設定を検索...",
    "Search templates...": "テンプレートを検索...",
    "Sections": "セクション",
    "Selected pages": "選択したページ",
    "Selection": "選択範囲",
    "Selection Pane": "選択ウィンドウ",
    "Send Active Document": "現在のドキュメントを送信",
    "Send a local status request to SolidWriting.": (
        "SolidWriting にローカルの状態要求を送信します。"
    ),
    "Send the active document through the local relay.": (
        "現在のドキュメントをローカル中継経由で送信します。"
    ),
    "Sender, recipient, and formal body.": "差出人、宛先、および本文。",
    "Sending the active document...": "現在のドキュメントを送信中...",
    "Sent the active document through the local relay.": (
        "現在のドキュメントをローカル中継経由で送信しました。"
    ),
    "Settings": "設定",
    "Shape Format": "図形の書式",
    "Short edge": "短辺",
    "Shortcuts": "ショートカット",
    "Show": "表示",
    "Show Advanced Diagnostics": "詳細診断を表示",
    "Show Details": "詳細を表示",
    "Show KeyTips with Alt": "Alt でキーヒントを表示",
    "Show Ribbon shortcut badges when you press Alt.": (
        "Alt キーを押したときにリボンのショートカットバッジを表示します。"
    ),
    "Show document statistics and file details": "ドキュメントの統計とファイルの詳細を表示",
    "Show guides and snap while dragging an object.": (
        "オブジェクトのドラッグ中にガイドとスナップを表示します。"
    ),
    "Show hidden \"_\"-prefixed bookmarks too": "\"_\" で始まる隠しブックマークも表示",
    "Show templates and recent files when launched without a document.": (
        "ドキュメントなしで起動したときにテンプレートと最近のファイルを表示します。"
    ),
    "Show the floating format bar over selected text.": (
        "選択したテキスト上にフローティング書式バーを表示します。"
    ),
    "Show the menu bar only on demand, or always.": (
        "メニューバーを必要なときだけ表示するか、常に表示します。"
    ),
    "Shown on new comments and suggested edits.": "新しいコメントと変更提案に表示されます。",
    "Single-file OpenDocument XML for tools and version control.": (
        "ツールとバージョン管理用の単一ファイル OpenDocument XML。"
    ),
    "Size": "サイズ",
    "Size of text and controls across the app. Steps run from 50% to 200%.": (
        "アプリ全体のテキストとコントロールのサイズ。50% から 200% まで設定できます。"
    ),
    "Skip abbreviations in capitals when checking spelling.": (
        "スペルチェック時に大文字の略語をスキップします。"
    ),
    "Slow": "遅い",
    "Smart alignment guides": "スマート整列ガイド",
    "Smooth caret glide": "スムーズなカーソル移動",
    "Smooth scrolling": "スムーズスクロール",
    "Smooth zoom animation": "スムーズなズームアニメーション",
    "Snap to Grid": "グリッドに合わせる",
    "SolidWriting (self)": "SolidWriting（自身）",
    "SolidWriting could not complete the request: {message}": (
        "SolidWriting は要求を完了できませんでした: {message}"
    ),
    (
        "SolidWriting does not bundle, download, or call generative AI models. There is no "
        "model runtime or model service in the application. Editing, layout, proofing and "
        "export run locally on this device."
    ): (
        "SolidWriting は生成 AI "
        "モデルを同梱、ダウンロード、呼び出しません。アプリケーションにモデルランタイムやモ"
        "デルサービスはありません。編集、レイアウト、校正、エクスポートはこのデバイス上でロ"
        "ーカルに実行されます。"
    ),
    "SolidWriting is busy with another request. Try again in a moment.": (
        "SolidWriting は別の要求を処理中です。しばらくしてからもう一度お試しください。"
    ),
    "SolidWriting is created and maintained by {author}.": (
        "SolidWriting は {author} によって作成および維持されています。"
    ),
    "SolidWriting is ready": "SolidWriting の準備ができました",
    "Sort by Location": "位置順",
    "Sort by Name": "名前順",
    "Spelling as you type": "入力中のスペルチェック",
    "Start Screen": "スタート画面",
    "Start from a clean page.": "空白のページから開始します。",
    "Start screen and recent documents": "スタート画面と最近のドキュメント",
    "Starting the local service...": "ローカルサービスを開始しています...",
    "Starting...": "開始しています...",
    "Statistic shown in the footer.": "フッターに表示する統計。",
    "Status bar count": "ステータスバーのカウント",
    "Stopped": "停止",
    "Styled web page for viewing and sharing in a browser.": (
        "ブラウザーで表示・共有するためのスタイル付き Web ページ。"
    ),
    "Styles": "スタイル",
    "Suggesting": "提案",
    "Summary": "概要",
    "Support": "サポート",
    "Supports Meshranium Protocol v1 and v2.": (
        "Meshranium プロトコル v1 と v2 に対応しています。"
    ),
    "Switch Modes": "モード切替",
    "System default printer": "システムの既定のプリンター",
    "TOC Options": "目次オプション",
    "Table Design": "表のデザイン",
    "Table Layout": "表のレイアウト",
    "Table of Contents": "目次",
    "Tables": "表",
    "Tabloid": "タブロイド",
    "Target": "挿入先",
    "Target:": "挿入先:",
    "Technical details": "技術的な詳細",
    "Template file not found: {name}": "テンプレートファイルが見つかりません: {name}",
    "Templates": "テンプレート",
    "Templates folder": "テンプレートフォルダー",
    "Test Connection": "接続をテスト",
    "Testing the local connection...": "ローカル接続をテストしています...",
    (
        "The local authorization token did not match. Restart Meshranium Connect and "
        "SolidWriting, then try again."
    ): (
        "ローカルの認証トークンが一致しませんでした。Meshranium Connect と SolidWriting "
        "を再起動してから、もう一度お試しください。"
    ),
    "The local relay is off until you enable a short session.": (
        "短時間のセッションを有効にするまで、ローカル中継はオフです。"
    ),
    "The local relay is off. Enable a session to check it.": (
        "ローカル中継はオフです。確認するにはセッションを有効にしてください。"
    ),
    "The local relay is off. Turn on a relay session to send the document.": (
        "ローカル中継はオフです。ドキュメントを送信するには中継セッションを有効にしてください。"
    ),
    "The printer could not start the next sheet.": (
        "プリンターが次の用紙を開始できませんでした。"
    ),
    "The printer could not start.": "プリンターを開始できませんでした。",
    "The printer {name} is not available.": "プリンター {name} は使用できません。",
    "The request could not be read: {message}": "要求を読み取れませんでした: {message}",
    "The request failed: {message}": "要求に失敗しました: {message}",
    "Theme": "テーマ",
    (
        "Third-party components and bundled font families are credited in the Libraries / "
        "licenses tab and in THIRD_PARTY_NOTICES.md."
    ): (
        "サードパーティコンポーネントと同梱フォントファミリーのクレジットは、ライブラリ / "
        "ライセンスタブと THIRD_PARTY_NOTICES.md に記載されています。"
    ),
    "Third-party libraries": "サードパーティライブラリ",
    "This printer supports one-sided printing only.": (
        "このプリンターは片面印刷のみをサポートしています。"
    ),
    "This request was blocked by your permission settings. Allow the app under Allowed Apps.": (
        "この要求は権限設定によりブロックされました。[許可するアプリ] でアプリを許可してください。"
    ),
    "This source is not allowed. Check Allowed Apps or the relay session.": (
        "この送信元は許可されていません。[許可するアプリ] または中継セッションを確認してください。"
    ),
    "Tool": "ツール",
    "Toolbar": "ツールバー",
    "Touch mode simulation": "タッチモードのシミュレーション",
    "Track recent documents": "最近のドキュメントを記録",
    "Turkish": "トルコ語",
    "Turn Off Meshranium Connect": "Meshranium Connect をオフにする",
    "Turn Off Relay": "中継をオフにする",
    "Turn On Meshranium Connect": "Meshranium Connect をオンにする",
    "Turn on Meshranium Connect to accept requests from allowed apps.": (
        "許可したアプリからの要求を受け付けるには、Meshranium Connect をオンにしてください。"
    ),
    "Turn on Meshranium Connect to test the connection.": (
        "接続をテストするには、Meshranium Connect をオンにしてください。"
    ),
    "Turn on a relay session to check it.": "確認するには中継セッションを有効にしてください。",
    "Two-sided": "両面",
    "Two-sided printing is not supported by this printer.": (
        "このプリンターは両面印刷をサポートしていません。"
    ),
    "Unavailable: {reason}": "利用不可: {reason}",
    "Underline": "下線",
    "Underline repeated words in the current paragraph.": (
        "現在の段落内の繰り返し単語に下線を引きます。"
    ),
    "Underline words missing from the dictionary.": "辞書にない単語に下線を引きます。",
    "Undo": "元に戻す",
    "Undone.": "元に戻しました。",
    "Unformatted plain text for simple readers, scripts and portable notes.": (
        "シンプルなリーダー、スクリプト、ポータブルメモ用の書式なしプレーンテキスト。"
    ),
    "Unicode Character Database 17.0 tables for segmentation, bidi and text preparation.": (
        "分節化、双方向テキスト、テキスト準備用の Unicode Character Database 17.0 テーブル。"
    ),
    "Unicode Character Database 17.0.0": "Unicode 文字データベース 17.0.0",
    (
        "Unicode License V3. Used for segmentation, bidi and text tables; attribution is in"
        " "
        "NOTICE and THIRD_PARTY_NOTICES.md."
    ): (
        "Unicode License "
        "V3。分節化、双方向テキスト、テキストテーブルに使用されています。帰属表示は NOTICE "
        "と THIRD_PARTY_NOTICES.md にあります。"
    ),
    "Unicode text data": "Unicode テキストデータ",
    "Unpin": "ピン留め解除",
    "Unsaved": "未保存",
    "Untitled": "無題",
    "Update Table": "目次を更新",
    "Update fields before printing": "印刷前にフィールドを更新",
    "Use Browse to open a document.": "参照を使用してドキュメントを開きます。",
    "Use touch-sized handles and hit targets.": (
        "タッチ操作に適したサイズのハンドルとヒット領域を使用します。"
    ),
    "Version": "バージョン",
    "Vertical Ruler": "垂直ルーラー",
    "View": "表示",
    "Viewing": "閲覧",
    "Views": "表示",
    "Waiting for layout...": "レイアウトを待機しています...",
    "Waiting for the local reply...": "ローカルの応答を待っています...",
    "Watermark": "透かし",
    "Web Layout": "Web レイアウト",
    "Welcome to SolidWriting": "SolidWriting へようこそ",
    "White": "白",
    "OOXML document (.docx)": "OOXML ドキュメント (.docx)",
    "OOXML macro-enabled (.docm)": "OOXML マクロ有効 (.docm)",
    "Words": "単語",
    (
        "Works with Meshranium Connect and Meshranium Mobile on this device. Turn on the "
        "connection above to begin."
    ): (
        "このデバイス上の Meshranium Connect と Meshranium Mobile "
        "で動作します。開始するには上記の接続をオンにしてください。"
    ),
    "Yesterday": "昨日",
    "Your name": "名前",
    "Zoom": "ズーム",
    "Zoom In": "拡大",
    "Zoom Out": "縮小",
    "Zoom in": "拡大",
    "Zoom in (Ctrl++)": "拡大 (Ctrl++)",
    "Zoom out": "縮小",
    "Zoom out (Ctrl+-)": "縮小 (Ctrl+-)",
    "allowed": "許可済み",
    "allowed apps": "許可するアプリ",
    "blocked": "ブロック済み",
    "check relay": "中継を確認",
    "could not be read": "読み取れませんでした",
    "disable relay": "中継をオフ",
    "e.g. 1, 3-5": "例: 1, 3-5",
    "enable relay": "中継をオン",
    "locales": "ロケール",
    "no response": "応答なし",
    "not a directory": "ディレクトリではありません",
    "not found": "見つかりません",
    "relay session is off": "中継セッションはオフです",
    "removed": "削除済み",
    "revoke approval": "承認を取り消す",
    "uKick Browser Extension": "uKick ブラウザー拡張機能",
    "unknown error": "不明なエラー",
    "{chars} character": "{chars} 文字",
    "{chars} characters": "{chars} 文字",
    "{chars} characters (no spaces)": "{chars} 文字 (スペース除く)",
    "{chars} characters (with spaces)": "{chars} 文字 (スペース含む)",
    "{count} apps allowed.": "{count} 個のアプリを許可しています。",
    "{count} copies": "{count} 部",
    "{count} of {total} recent files": "最近のファイル {total} 件中 {count} 件",
    "{count} personal templates": "個人用テンプレート {count} 件",
    "{count} recent files": "最近のファイル {count} 件",
    "{count} recovery drafts ready.": "復元用の下書きが {count} 件準備できています。",
    "{count} saved approvals.": "保存された承認が {count} 件あります。",
    "{days} days ago": "{days} 日前",
    (
        "{families} bundled families ({faces} TTF files) under SIL OFL 1.1 ship with their "
        "license files in solidwriting/assets/fonts/. Additional OFL 1.1 license records "
        "for Source Sans 3, Source Serif 4, Inter and JetBrains Mono are included without "
        "bundling those font files. See THIRD_PARTY_NOTICES.md."
    ): (
        "SIL OFL 1.1 の {families} 個の同梱ファミリー（{faces} 個の TTF "
        "ファイル）がライセンスファイルとともに solidwriting/assets/fonts/ "
        "に同梱されています。Source Sans 3、Source Serif 4、Inter、JetBrains Mono の追加の "
        "OFL 1.1 "
        "ライセンス記録は、フォントファイルを同梱せずに含まれています。THIRD_PARTY_NOTICES."
        "md "
        "を参照してください。"
    ),
    (
        "{families} font families ({faces} TTF files) under SIL OFL 1.1 are bundled for "
        "rendering, measurement and PDF export."
    ): (
        "SIL OFL 1.1 の {families} 個のフォントファミリー（{faces} 個の TTF "
        "ファイル）が、レンダリング、計測、PDF エクスポート用に同梱されています。"
    ),
    "{group} settings": "{group} 設定",
    "{hours} h ago": "{hours} 時間前",
    "{minutes} min ago": "{minutes} 分前",
    "{printed} of {total} pages will be printed": (
        "{total} ページ中 {printed} ページが印刷されます"
    ),
    "{words} word": "{words} 語",
    "{words} words": "{words} 語",
    "Add Shape": "図形を追加",
    "Arrange": "配置",
    "Color": "色",
    "Columns Dialog": "段組み設定",
    "Commands": "コマンド",
    "Drawing Tools": "描画ツール",
    "Eraser": "消しゴム",
    "Find in document": "文書内を検索",
    "Highlighter": "蛍光ペン",
    "More commands (Ctrl+K)": "その他のコマンド (Ctrl+K)",
    "No Space": "行間なし",
    "No matching files.": "一致するファイルはありません。",
    "No recent documents yet.": "最近使った文書はまだありません。",
    "Page Background": "ページの背景",
    "Page Borders": "ページ罫線",
    "Page Color": "ページの色",
    "Page Layout": "ページ設定",
    "Pen": "ペン",
    "Replace with": "置換後の文字列",
    "Select": "選択",
    "Thickness": "太さ",
    "Sample": "サンプル",
    "Heading 1": "見出し 1",
    "Default": "既定",
    "Blinking cursor": "点滅するカーソル",
    "Smooth cursor movement": "滑らかなカーソル移動",
    "Smooth zoom": "滑らかなズーム",
    "Keyboard shortcut badges (Alt)": "キーボードショートカット表示 (Alt)",
    "Large touch controls": "大きめのタッチ操作",
    "Ask before opening incoming files": "受信ファイルを開く前に確認",
    "Allow local network relay": "ローカルネットワーク中継を許可",
    "Local script access": "ローカルスクリプトからのアクセス",
    "AI assistant tools (MCP)": "AI アシスタントツール (MCP)",
    'More tabs': 'その他のタブ',
    'Colour': '色',
    'More colours…': 'その他の色…',
    'Font size (pt)': 'フォント サイズ (pt)',
    'Insert table': '表を挿入',
    'Insert shape': '図形を挿入',
    'Web address': 'Web アドレス',
    'This document': 'この文書',
    'Select a place in this document:': 'この文書内の場所を選択:',
    'No outline': '枠線なし',
    'Paragraph / character style': '段落 / 文字スタイル',
    'Opening {name}...': '{name} を開いています...',
    'Exporting PDF': 'PDF をエクスポート中',
    'Exporting {name}...': '{name} をエクスポート中...',
    'Reading file': 'ファイルを読み込み中',
    'Parsing document': '文書を解析中',
    'Preparing layout': 'レイアウトを準備中',
    'Writing PDF': 'PDF を書き込み中',
    '[Text]': '[テキスト]',
    'Type your text here': 'ここにテキストを入力',
    'Show / Hide Text Pane': 'テキスト ウィンドウの表示 / 非表示',
    'Chart Data': 'グラフ データ',
    'Text Pane': 'テキスト ウィンドウ',
    'Format Pane': '書式設定ペイン',
    'Chart Design': 'グラフのデザイン',
    'Diagram Design': '図表のデザイン',
    'Shape Tools': '図形ツール',
    'Picture Tools': '図ツール',
    'Style': 'スタイル',
    'Edit Data': 'データの編集',
    'Switch Row/Col': '行/列の切り替え',
    'Colors': '色',
    'Reset': 'リセット',
    'Chart Elements': 'グラフ要素',
    'Create Graphic': 'グラフィックの作成',
    'Layouts': 'レイアウト',
    "All Fonts": "すべてのフォント",
    "Body": "本文",
    "Theme Fonts": "テーマのフォント",
}
