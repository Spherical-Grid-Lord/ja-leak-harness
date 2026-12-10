#!/usr/bin/env python3
# check_ja.py — 「全出力は日本語のみ」ルールの違反オート検知器（ユーザー明示ルール 2026-11-30）
#
# 用法:
#   python3 scripts/check_ja.py <ファイル>...
#   python3 scripts/check_ja.py --allow-file 追加語彙.txt <ファイル>...
#   python3 scripts/check_ja.py --fastcheck <ファイル>...  # 診断: 許可範囲外文字をバイトオフセット＋U+XXXX＋16 進で出力
#   python3 scripts/check_ja.py -                 # 標準入力（パイプ）を doc として検査
#   echo テキスト | python3 scripts/check_ja.py  # ファイル引数省略＋パイプ入力でも同上
#
# 検知モード（拡張子で自動判定）:
#   doc    (.md .txt)       : コードフェンス外の全行。インラインコード・URL は除外して判定
#   script (.sh .zsh .py)   : コメント行のみ（#! シェバンガ行は除外）= コード本体は対象外
#   other                      : 対象外（.json・.sha256 等）
#
# 判定ルール:
#   E1: 日本語文字が 0 かつ英単語（英字2文字以上）を含む行 = 違反（英語行）
#   E2: (doc のみ) 技術語 allowlist 外の英単語を含む行 = 違反（英語散文の混入疑い）
#   E3: 簡体字専用文字（日本語新字体と相違する中国簡体字）を含む行 = 違反
#   E4: ハングル（朝鮮語）Unicode レンジを含む行 = 違反
#   E5: 中国語の機能語・語尾（日本語散文に現れないもの）を含む行 = 違反
#       （2026-12-05 追加。E3〜E5 で簡体字・ハングル・中国語機能語を構造的に検出）
#   E6: エンコーディング異常（不正な UTF-8 配列・BOM・制御文字）= 違反
#       （2026-12-06 追加。生バイト検証コア ja_core.py 由来。従来は errors="replace" で黙って通過していた穴を塞ぐ）
#   E7: CJK 部首補助（U+2E80..U+2EFF）・康熙部首（U+2F00..U+2FDF）を含む行 = 違反
#       （2026-12-10 追加。見た目は漢字だが別コードポイントで、トークナイザ異常や
#         簡体字誘発の原因になる。修復は ja_core.sanitize_radicals のオプトイン関数が担当）
#   スラッシュ含みトークン（パス様）は除外
#
# 生バイト検証コア: scripts/ja_core.py（共通コア・生バイト直読＝SSOT・厳格デコード・NFC 正規化・許可範囲照合）
#   出所: 2026-12-06 ユーザー提示の知見「生バイト検証ロジックと最速チェック手順」＋訂正記録
#   限界: 「不正コードポイントの混入」のみ検出。
#   「有効だが誤った文字」への置換（仮名の混入等）は検出不可＝文脈・意味の人手吟味が必要（ja_core.py のヘッダ参照）
#
# 終了コード: 0 = 違反なし / 1 = 違反あり
# 運用: 文書・スクリプトの write/edit 直後に必ず実行し、違反は他の作業より最優先で修正

import re
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ja_core  # 生バイト検証コア（SSOT・NFC 正規化・許可範囲照合・最速チェック）

JA_RE = re.compile(r'[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\uFF00-\uFFEF]')
LATIN_RE = re.compile(r'[A-Za-z]{2,}[A-Za-z0-9_]*')
INLINE_CODE_RE = re.compile(r'`[^`]*`')
URL_RE = re.compile(r'https?://\S+')
# ドメイン様トークン（https:// なしの裸ドメイン・パス付き）: en.wikipedia.org/api/x / duck.ai / www.w3.org
DOMAIN_RE = re.compile(r'[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?:/[A-Za-z0-9._/-]*)?')
# 簡体字専用文字（日本語で使われない中国簡体字・E3 判定用・2026-12-05 追加・網羅拡張）
# 2026-12-06: 検知網羅の拡充（Phase 1 の BLOCK 統合テストで常用簡体字混入の検知漏れを実証。
#   従来は人手 grep でのみ捕捉れていた）。29 文字追加 — リテラルは下記正規表現の第 3 文字クラス参照
#   （本コメントは自己検知を避けるため意図的にリテラルを回避。一部文字は FIX_MAP に存在したが RE に
#   欠落していた不整合も是正。中国語文末助詞は CHINESE_RE が既にカバーのため重複追加しない）
# 2026-12-06（3 度目拡充・ユーザー GO）: 58 文字追加（1 批 34＋2 批 24）。契機＝
#   スリップ（簡体字 1 字）が検知器を潜り自己検査でのみ捕捉 → ギャップ実測。候補を棚卸しし、日本語漢字
#   （写・医・点 等）を除外（誤検知防止）。2 批目は検証ファイル作成時に 遼 系の簡体字が再潜りした
#   実測に由来。FIX_MAP と同期（下記マップ本体参照）。限界: 簡体字全集（約 2200 字）の網羅ではなく
#   高頻度語の継続的棚卸しであり、残ギャップは人手検査（決定 17）で補完する
SIMPLIFIED_RE = re.compile(r'[节关认证键确发现对响迁误该请说读这还让删复规则时间处应么报义乐书买车门鸟'
                           r'观视览觉计记许论设词语课谁谢输边达过运远连进选邮乡备传'
                           r'户顺执测试标简预见长为问东难题风阳队级红约纪纸获离龙们实假开轮'
                           r'军农剧动劳势单厅历变听启员层态术权极编议评识话调负责质费资转软轻较释'
                           r'辽逊孙际陆陈页顶项须顾领频飞马鱼击机头夺卖购贵货'
                           # 2026-12-09（4 度目拡充・委譲裁定）: 汎（U+6C4E）の中国語変種字（U+6CDB）を
                           #   追加。契機＝記録ノート内のスリップが検知器を潜り自己検査でのみ捕捉した実測。
                           #   日本語新字体は 汎（U+6C4E）のため U+6CDB→U+6C4E が正しい対応。FIX_MAP には非同步（検知のみ・人手是正）。
                           # 2026-12-10（5 度目拡充・本番投入 GO 時の監査）: 難関 3 問テスト出力の実測スキャンで
                            #   盲点 2 文字を確定（U+4EEA と U+4E2A。FIX_MAP・RE 双方に不在だった）。FIX_MAP と同期追加。
                            # 2026-12-11: U+9669 を追加（険 U+9675 の簡体字。RE 欠落だった — 熟語 U+98CE U+9669 の検知ギャップ。
                            #   FIX_MAP には熟語登録済みのため、単字は汎 U+6CDB の先例どおり検知のみ・人手是正）
                            r'仪个泛险]')
# 2026-12-06（2 度目拡充）: 3 文字追加（当セッションの出力スリップ実例＝仮説・開示・輪 の簡体字。
#   リテラルは上記正規表現の第 3 文字クラス末尾参照・ユーザー観測「混入が酷くなった」への構造化対応）
# ハングル（朝鮮語）Unicode レンジ（E4 判定用・完全検出）
HANGUL_RE = re.compile('[' + chr(0x1100) + '-' + chr(0x11FF) + chr(0x3130) + '-' + chr(0x318F) + chr(0xA960) + '-' + chr(0xA97F) + chr(0xAC00) + '-' + chr(0xD7A3) + chr(0xD7B0) + '-' + chr(0xD7FF) + ']')
# 中国語の機能語・語尾・代名詞（日本語散文に現れないもの・E5 判定用）
CHINESE_RE = re.compile(r'[吗呢吧啊哦嗯啦呗哟啥咋咱]')
# E7: 部首領域（CJK 部首補助 U+2E80..U+2EFF＋康熙部首 U+2F00..U+2FDF・2026-12-10 追加）
#   chr() 構築で本ファイル内リテラルを回避する（自検知防止）
RADICAL_RE = re.compile('[' + chr(0x2E80) + '-' + chr(0x2FDF) + ']')
# 簡体字→日本語新字体の決定論的マップ（E3 自動修正用・一対一が明確なもののみ・2026-12-05 追加）
# 注意: 一対一の日本語新字体が存在しない簡体字は対象外（人手・E3 で検知のみ）
FIX_MAP = {
 '节':'節','关':'関','认':'認','证':'証','键':'鍵','确':'確','发':'発','现':'現',
 '对':'対','响':'響','迁':'遷','误':'誤','该':'該','请':'請','说':'説','读':'読',
 '复':'復','规':'規','则':'則','时':'時','间':'間','处':'処','应':'応','报':'報',
 '义':'義','乐':'楽','书':'書','买':'買','东':'東','车':'車','门':'門','鸟':'鳥',
 '观':'観','视':'視','览':'覧','觉':'覚','计':'計','记':'記','许':'許','论':'論',
 '设':'設','词':'詞','语':'語','课':'課','谁':'誰','谢':'謝','输':'輸','边':'辺',
 '达':'達','过':'過','运':'運','远':'遠','连':'連','进':'進','选':'選','邮':'郵',
 '乡':'郷','备':'備','传':'伝',
 # 2026-12-06: SIMPLIFIED_RE 拡充に同期して 26 文字追加（1 文字は日本語新字体の対応無のため検知のみ・リテラルはマップ本体参照）
 '户':'戸','顺':'順','执':'執','测':'測','试':'試','标':'標','简':'簡','预':'預',
 '见':'見','长':'長','为':'為','问':'問','难':'難','题':'題','风':'風','阳':'陽',
 '队':'隊','级':'級','红':'紅','约':'約','纪':'紀','纸':'紙','获':'獲','离':'離','龙':'龍','实':'実',
 # 2026-12-06（2 度目拡充）: SIMPLIFIED_RE と同期して 3 文字追加（仮説・開示・輪 のスリップ簡体字）
 '假':'仮','开':'開','轮':'輪',
 # 2026-12-06（3 度目拡充・ユーザー GO）: SIMPLIFIED_RE と同期して 58 文字追加（写・医・点 等は日本語漢字のため除外）
 '军':'軍','农':'農','剧':'劇','动':'動','劳':'労','势':'勢','单':'単','厅':'庁','历':'暦','变':'変',
 '听':'聴','启':'啓','员':'員','层':'層','态':'態','术':'術','权':'権','极':'極','编':'編','议':'議',
 '评':'評','识':'識','话':'話','调':'調','负':'負','责':'責','质':'質','费':'費','资':'資','转':'転',
 '软':'軟','轻':'軽','较':'較','释':'釈',
 '辽':'遼','逊':'遜','孙':'孫','际':'際','陆':'陸','陈':'陳','页':'頁','顶':'頂','项':'項','须':'須',
 '顾':'顧','领':'領','频':'頻','飞':'飛','马':'馬','鱼':'魚','击':'撃','机':'機','头':'頭','夺':'奪',
 '卖':'売','购':'購','贵':'貴','货':'貨',
  # 2026-12-10: A/B テスト（B2・F2）で検出された簡体字熟語を追加（2 文字以上の熟語は 1 文字より先に置換されるよう guard_test 側で順序制御）
  '知道':'知る','定义':'定義',
  # 2026-12-10（5 度目拡充・本番投入 GO 時の監査）: F2 出力（U+4EEA 使用例）・F1 出力（U+4E2A 使用例）の実測で検知器盲点と判明した 2 文字
  '仪':'儀','个':'個',
  # 2026-12-11: 報告文へのスリップ 2 熟語を追加（U+98CE U+9669 → リスク、U+7528 U+6237 → ユーザー。
  #   キーのリテラルはマップ本体参照。熟語は fix_file の長さ順整列で 1 文字キーより先に置換される）
  '风险':'リスク','用户':'ユーザー',
}

DOC_EXT = {'.md', '.txt'}
SCRIPT_EXT = {'.sh', '.zsh', '.py'}

# 技術語 allowlist（散文でない正当な英語トークン・小文字比較）
# 注: 英語散文の検知は主軸 E1（日本語 0 の行）が担当。E2 は補助ネットであり、
#     接続詞等の汎用語を含んでも検知力は E1 に依存する（設計上のトレードオフ）
# ALLOW= E2 判定の技術語 allowlist。追記時は日付コメントをこの行の上に置く
# 2026-12-05: oom compressor 追加（ファイルキャッシュ監視プロトコル用）
# 2026-12-05: thinking rss ttft tok 追加（新モデルベンチ・thinking モード運用用）
# ALLOW= E2 判定の技術語 allowlist（汎用ベースライン公開版）。
# 追記時は日付コメントをこの行の上に置く。プロジェクト固有の語は含めないこと。
ALLOW = set("""
api json curl shasum sha256 sha sum allowlist blocklist endpoint fetch put verify
inbox archive manifest request uchg nouchg get post html css xml atom rest
tos tou ua ip url http https nel csp ch cookie header query timeout bytes
status rate limit ok fail pass reject warn error info log test selftest tmp
ts clean missing mismatch result setup max time filesize
bash zsh python python3 jq grep sed awk chmod chflags mkdir mv cp rm ls
find date cat head tail wc tr sort uniq
macos darwin pid swap ctx ops sync
github arxiv wikipedia terminal tui web ui app js frontend varnish
pipeline stateless shell os zone scripts mb done resume launch server config
write edit temperature default deny guardrail allow exclude pending local public upstream
echo set terms oss id ai ml jp dtd cdn robot help use automated
scraping crawling training machine learning serial foundation task item
email script endpoints md active base check curation new nomatch requests review approve stats
blocklist_extra depth stderr exit size hash8 diff fs gib
in the and or to of for with as at by on it is are was were not no be a an
this that loop
tty pty audit policy pypi drift checksum jsonl event protocol
build kv kb gram ram oom compressor thinking rss ttft tok
utf bom ssot nfc nfd cwd export health reasoning llm gpu cpu ram rom
# 2026-12-10: 公開版 README の言語切替リンク用に一般語 3 語を追加
english japanese readme
# 2026-12-10: 部首検知（E7）の README 説明用に Unicode 標準の一般用語 2 語を追加
nfkc cjk
# 2026-12-11: 他言語呼び出し例（Node.js・実測注記）用に一般用語 2 語を追加
typescript ms
""".split())

def classify(path):
    base = os.path.basename(path)
    ext = '.' + base.rsplit('.', 1)[-1].lower() if '.' in base else ''
    if ext in DOC_EXT:
        return 'doc'
    if ext in SCRIPT_EXT:
        return 'script'
    return 'other'

def latin_words(line):
    """インラインコード・URL・ドメイン・パス区画を除去後の英語トークン"""
    s = INLINE_CODE_RE.sub(' ', line)
    s = URL_RE.sub(' ', s)
    s = DOMAIN_RE.sub(' ', s)
    s = re.sub(r'/[\w.-]+', ' ', s)   # スラッシュ後のパス区画（/Users, /bin/zsh 等）
    s = re.sub(r'[\w.-]+/', ' ', s)   # スラッシュ前のディレクトリ参照（research/, inbox/ 等）
    s = re.sub(r'</?[A-Za-z][A-Za-z0-9]*[^>]*>', ' ', s)   # HTML タグ（<br> 等=マークアップ）
    s = re.sub(r'[Uu]\+[0-9A-Fa-f]{4,8}', ' ', s)          # コードポイント表記（U+XXXX 様式）=機械トークン
    s = re.sub(r'0[xX][0-9A-Fa-f]+', ' ', s)                # 16 進リテラル（0x... 様式）=機械トークン
    return [w for w in LATIN_RE.findall(s) if '/' not in w]

def check_doc_line(line):
    """doc モード: E1（英語行）/ E2（allowlist 外の混入）"""
    lat = latin_words(line)
    if not lat:
        return []
    s = INLINE_CODE_RE.sub(' ', line)
    if not JA_RE.search(s):
        return [('E1', lat)]
    unknown = [w for w in lat if w.lower() not in ALLOW]
    return [('E2', unknown)] if unknown else []

def check_script_line(body):
    """script モード: コメント行の E1 のみ（コード識別子・文字列は対象外）"""
    lat = latin_words(body)
    if not lat:
        return []
    if not JA_RE.search(body):
        return [('E1', lat)]
    return []

def check_doc_text(text):
    """doc テキストを行走査し ((行番号, コード, 標本), ...) を返す。
    コード = E1/E2（check_doc_line 経由）・E3〜E5・E7。
    ファイル検査（check_file）と標準入力パイプ検査（check_stdin）の共通正本"""
    probs = []
    fence = False
    fm = False   # YAML frontmatter（1行目---〜閉---）は機械メタデータ=対象外
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip('\n')
        stripped = line.strip()
        if fm:
            if stripped == '---':
                fm = False
            continue
        if i == 1 and stripped == '---':
            fm = True
            continue
        if stripped.startswith('```'):
            fence = not fence
            continue
        if fence:
            continue
        for code, words in check_doc_line(line):
            probs.append((i, code, words))
        clean = INLINE_CODE_RE.sub(' ', line)
        simp = SIMPLIFIED_RE.findall(clean)
        if simp:
            probs.append((i, 'E3', simp))
        hang = HANGUL_RE.findall(clean)
        if hang:
            probs.append((i, 'E4', hang))
        ch = CHINESE_RE.findall(clean)
        if ch:
            probs.append((i, 'E5', ch))
        rad = RADICAL_RE.findall(clean)
        if rad:
            probs.append((i, 'E7', rad))
    return probs

def check_file(path, allow):
    """1ファイルを走査。違反件数を返す"""
    mode = classify(path)
    if mode == 'other':
        print(f"[check_ja] {path}: 対象外（{mode}）")
        return 0
    text, enc_issues = ja_core.read_source(path)  # 生バイト直読＋厳格デコード＋NFC 正規化（E6 報告含む）
    probs = [(0, 'E6', [f'{kind}: {detail}']) for kind, detail in enc_issues]
    if mode == 'doc':
        probs += check_doc_text(text)
    else:  # script
        for i, raw in enumerate(text.splitlines(), 1):
            stripped = raw.strip()
            if not stripped.startswith('#') or stripped.startswith('#!'):
                continue
            for code, words in check_script_line(stripped.lstrip('#').strip()):
                probs.append((i, code, words))
            body = stripped.lstrip('#').strip()
            simp = SIMPLIFIED_RE.findall(body)
            if simp:
                probs.append((i, 'E3', simp))
            hang = HANGUL_RE.findall(body)
            if hang:
                probs.append((i, 'E4', hang))
            ch = CHINESE_RE.findall(body)
            if ch:
                probs.append((i, 'E5', ch))
            rad = RADICAL_RE.findall(body)
            if rad:
                probs.append((i, 'E7', rad))
    for i, code, words in probs:
        if code in ('E3', 'E4', 'E5', 'E7'):
            words = ja_core.describe(words)  # U+XXXX と UTF-8 16 進を付記（生バイト検証のピンポイント特定）
        sample = ' '.join(words[:8]) + (' …' if len(words) > 8 else '')
        print(f"[check_ja] {path}:{i}: {code}: {sample}")
    if probs:
        print(f"[check_ja] {path}: 違反 {len(probs)} 件")
    else:
        print(f"[check_ja] {path}: クリーン")
    return len(probs)

def fix_file(path):
    """doc のみ: FIX_MAP の簡体字を日本語新字体に自動置換。置換数を返し、変更があれば .bak を一時フォルダへ保存。
    エンコーディング異常（不正バイト・制御文字）のファイルは自動修正の対象外（書き戻しによる破損防止）"""
    if classify(path) != 'doc':
        return 0
    orig, enc_issues = ja_core.read_source(path, nfc=False)  # 書き戻しは FIX_MAP 置換のみに限定（NFC 正規化による全体変化を避ける）
    if any(kind in ('invalid_byte', 'control_char') for kind, _ in enc_issues):
        print(f"[check_ja] {path}: エンコーディング異常あり → 自動修正をスキップ（E6: 人手で復旧こと）")
        return 0
    s = orig
    n = 0
    # 2026-12-10: 熟語優先の順序制御（長いキーを先に置換）。辞書挿入順では 1 文字キー
    #   （例: U+4E49）が先に適用され 2 文字熟語（U+5B9A U+4E49）のキーが匹配不能になるため、長さ順に整列して適用する
    for k, v in sorted(FIX_MAP.items(), key=lambda kv: len(kv[0]), reverse=True):
        if k in s:
            n += s.count(k)
            s = s.replace(k, v)
    if s != orig:
        bak = os.path.join(os.environ.get('TMPDIR', '/tmp'), os.path.basename(path) + '.bak')
        with open(bak, 'w', encoding='utf-8') as f:
            f.write(orig)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(s)
        print(f"[check_ja] {path}: 自動修正 {n} 件（バックアップ={bak}）")
    return n

def check_stdin():
    """標準入力パイプモード: 入力を doc テキストとして検査し、標準出力へ報告する。
    違反件数を返す（RESULT 行は呼び出し側が出力する。終了コードはファイルモードと同じ）"""
    text = sys.stdin.read()
    probs = check_doc_text(text)
    for i, code, words in probs:
        if code in ('E3', 'E4', 'E5', 'E7'):
            words = ja_core.describe(words)
        sample = ' '.join(words[:8]) + (' …' if len(words) > 8 else '')
        print(f"[check_ja] <stdin>:{i}: {code}: {sample}")
    if probs:
        print(f"[check_ja] <stdin>: 違反 {len(probs)} 件")
    else:
        print("[check_ja] <stdin>: クリーン")
    return len(probs)

def main():
    args = sys.argv[1:]
    allow = set(ALLOW)
    do_fix = '--fix' in args
    if do_fix:
        args = [a for a in args if a != '--fix']
    do_fastcheck = '--fastcheck' in args
    if do_fastcheck:
        args = [a for a in args if a != '--fastcheck']
    if '--allow-file' in args:
        idx = args.index('--allow-file')
        try:
            with open(args[idx + 1], encoding='utf-8') as f:
                allow.update(t.lower() for t in f.read().split())
            args = args[:idx] + args[idx + 2:]
        except OSError as e:
            print(f"[check_ja] --allow-file 読込失敗: {e}", file=sys.stderr)
            return 1
    stdin_total = 0
    if not args:
        # パイプモード: ファイル引数省略＋標準入力がパイプなら stdin を doc として検査
        if not sys.stdin.isatty():
            stdin_total = check_stdin()
            print(f"RESULT: {'FAIL（違反 ' + str(stdin_total) + ' 件）' if stdin_total else 'OK（クリーン）'}")
            return 1 if stdin_total else 0
        print("用法: check_ja.py [--allow-file 語彙.txt] [--fastcheck] <ファイル>... / -（標準入力）", file=sys.stderr)
        return 1
    # パイプモード: '-' が指定されれば stdin、残りはファイルとして従来どおり検査
    if '-' in args:
        args = [a for a in args if a != '-']
        stdin_total = check_stdin()
    if not args:
        print(f"RESULT: {'FAIL（違反 ' + str(stdin_total) + ' 件）' if stdin_total else 'OK（クリーン）'}")
        return 1 if stdin_total else 0
    if do_fastcheck:
        # 最速チェック（診断専用）: 許可範囲外の文字をバイトオフセット＋U+XXXX＋16 進で出力
        rc = 0
        for path in args:
            try:
                rows, issues = ja_core.fast_report(path)
            except OSError as e:
                print(f"[check_ja] {path}: 読込失敗: {e}", file=sys.stderr)
                rc = 1
                continue
            for kind, detail in issues:
                print(f"[check_ja] {path}: エンコーディング異常 {kind}: {detail}")
            for pos, ch, cp, hx in rows[:200]:
                print(f"[check_ja] {path}: pos={pos} char={ch} U+{cp:04X} utf8_hex={hx}")
            if len(rows) > 200:
                print(f"[check_ja] {path}: ほか {len(rows) - 200} 件")
            if not rows and not issues:
                print(f"[check_ja] {path}: 許可範囲内（異常なし）")
        print("RESULT: OK（fastcheck 診断完了・違反判定は通常モードの責務）")
        return rc
    total = stdin_total
    for path in args:
        try:
            if do_fix:
                fix_file(path)   # 自動修正（FIX_MAP の簡体字のみ）→ その後に再検査
            total += check_file(path, allow)
        except OSError as e:
            print(f"[check_ja] {path}: 読込失敗: {e}", file=sys.stderr)
            total += 1
    print(f"RESULT: {'FAIL（違反 ' + str(total) + ' 件）' if total else 'OK（クリーン）'}")
    return 1 if total else 0

if __name__ == '__main__':
    sys.exit(main())
