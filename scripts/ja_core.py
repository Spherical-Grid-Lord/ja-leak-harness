#!/usr/bin/env python3
# ja_core.py — check_ja / gate_ja の共通コア（生バイト検証＋最速チェック）
#
# 位置づけ: 両検知器が共有する「前処理＋コードポイント判定」の単一正本。
#   出所: 2026-12-06 ユーザー提示の知見「生バイト検証ロジックと最速チェック手順」
#   。
#   組み込み GO: 2026-12-06 ユーザー指示「組み込めるか全て」。
#
# 原則（SSOT＝単一の事実）:
#   1. 見た目やシェル経由の文字列を信用せず、ディスク上の UTF-8 生バイト列（rb 読込）を唯一の事実とする
#   2. 厳格 UTF-8 デコード（errors="strict"）で不正バイト配列・BOM・制御文字を即異常判定（E6／G4 対応）
#   3. 判定前に NFC 正規化を適用し、macOS 由来の NFD（濁点分離・例「が」→か＋結合濁点 U+3099）を吸収する
#   4. ord(ch) を許可範囲と直接照合し、違反をバイトオフセットと UTF-8 16 進ダンプ付きで特定する
#
# 限界開示（必須）:
#   生バイト検証が検出できるのは「不正コードポイントの混入」（簡体字専用・ハングル・キリル等）のみ。
#   「有効だが誤った文字」への置換（仮名の「え」と「わ」の混入・同音スリップ等）は許可範囲内の正当な
#   文字であるため検出できない＝文脈・意味の人手吟味が必要（自動検知の分担外）。
#
# BOM 豁免（2026-12-06 追加）: scripts/enc_exempt.txt に登録したファイルのみ BOM 報告を豁免する
#   （原本忠実の証跡として BOM を保持する正当な場合のみ登録する）。
#   豁免は BOM のみ。不正バイト配列・制御文字は常に報告する。
#
# 用法:
#   python3 scripts/ja_core.py <ファイル>...   # 最速チェック（診断専用。違反判定は check_ja／gate_ja の責務）

import os
import sys
import unicodedata

# 最速チェックの許可範囲（日本語コア＋ワークスペース実文書で使用が確認済みの記号）。
# 注意: これは診断補助の範囲であり違反ルールではない。違反判定は check_ja の E1〜E6／gate_ja の G1〜G4
PERMITTED_RANGES = (
    (0x0009, 0x000D),  # タブ・改行・復帰などの構造制御文字（行構造として許容）
    (0x0020, 0x007E),  # 印刷可能 ASCII
    (0x00A0, 0x00FF),  # ラテン 1 補足（度・掛ける・プラスマイナス等の記号を含む）
    (0x2010, 0x2027),  # ダッシュ・引用符・省略記号等
    (0x2103, 0x2103),  # 摂氏記号
    (0x2190, 0x21FF),  # 矢印
    (0x2460, 0x24FF),  # 囲み英数字（①②③ 等）
    (0x3000, 0x30FF),  # 中国語記号＋ひらがな＋カタカナ
    (0x3400, 0x4DBF),  # 中国文字拡張 A
    (0x4E00, 0x9FFF),  # 中国文字基本（日本語漢字）
    (0xFF00, 0xFFEF),  # 全角形
)


def _is_control_byte(b):
    """制御バイト判定（タブ・改行・復帰は行構造として許容）"""
    return b < 0x09 or (0x0B <= b <= 0x0C) or (0x0E <= b <= 0x1F) or b == 0x7F


# BOM 豁免レジストリ（2026-12-06 追加）。
#   enc_exempt.txt に 1 行 1 パス（絶対、または環境変数
#   JA_WORKSPACE_ROOT（既定カレントディレクトリ）からの相対）で列挙する。# 始まりはコメント。
#   豁免の範囲は BOM のみ。不正バイト配列・制御文字は豁免しても報告し続ける
#   （原本忠実の証跡としての BOM 保持が正当な場合のみ登録する）。
_EXEMPT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'enc_exempt.txt')
_WORKSPACE_ROOT = os.environ.get('JA_WORKSPACE_ROOT', os.getcwd())


def _bom_exempt(path):
    """対象ファイルが BOM 豁免レジストリに登録されているかを返す（決定論的・照合のみ）"""
    try:
        with open(_EXEMPT_FILE, encoding='utf-8') as f:
            entries = [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith('#')]
    except OSError:
        return False
    real = os.path.realpath(path)
    for e in entries:
        cand = e if os.path.isabs(e) else os.path.join(_WORKSPACE_ROOT, e)
        if os.path.realpath(cand) == real:
            return True
    return False


def permitted(cp):
    """コードポイントが最速チェックの許可範囲内かどうか"""
    return any(lo <= cp <= hi for lo, hi in PERMITTED_RANGES)


# 部首領域（2026-12-10 追加）: CJK 部首補助 U+2E80..U+2EFF＋康熙部首 U+2F00..U+2FDF。
#   見た目は漢字だが別コードポイントで、トークナイザ異常や簡体字誘発の原因になる。
#   全件スキャン実測（352 コードポイント）: 216 字は NFKC で統合漢字に変換可能
#   （変換先は全件 U+4E00..U+9FFF・例外ゼロ）、113 字はマッピングなし（不変のまま）、
#   23 件は未割当。
RADICAL_LO, RADICAL_HI = 0x2E80, 0x2FDF

# 日本語新字体への優先変換（簡体字化バグ防止）。
#   NFKC の素のままだと U+2EF3→簡体字 U+9F9F・U+2F09→簡体字 U+513F になるため、
#   日本の新字体（U+4E80・U+5150）を優先する。
RADICAL_JP_MAP = {
    0x2EF3: '\u4e80',   # → 亀（U+4E80）
    0x2F09: '\u5150',   # → 児（U+5150）
}


def sanitize_radicals(text):
    """部首領域限定のオプトイン正規化（決定論的・依存ゼロ・明示呼び出しのみで発動）。

    挙動:
      - U+2E80..U+2FDF の範囲外文字は一切変更しない（全角英数・丸数字等を壊さない）
      - 範囲内の文字は RADICAL_JP_MAP 優先 → なければピンポイント NFKC で変換
      - マッピングのない文字（部首補助の不変 113 字等）は原文のまま
      - 変換後は必ず permitted() で許可範囲内を再検証し、範囲外なら原文のまま
        （変換が状況を悪化させることを構造的に防止する）
    """
    out = []
    for ch in text:
        cp = ord(ch)
        if not (RADICAL_LO <= cp <= RADICAL_HI):
            out.append(ch)
            continue
        rep = RADICAL_JP_MAP.get(cp)
        if rep is None:
            rep = unicodedata.normalize('NFKC', ch)
            if rep == ch:
                out.append(ch)   # マッピングなし: 原文のまま
                continue
        if all(permitted(ord(c)) for c in rep):
            out.append(rep)
        else:
            out.append(ch)       # 再検証不合格: 原文のまま（悪化防止）
    return ''.join(out)


def read_source(path, nfc=True):
    """生バイト直読→厳格 UTF-8 デコード→NFC 正規化（nfc=False で正規化を省略）。

    戻り値は (text, issues)。issues は (種別, 詳細) のリストで、
    種別は invalid_byte（不正バイト配列）／bom／control_char のいずれか。
    デコード失敗時は検査継続のため代替文字で読み替える（異常自体は issues に報告）。
    注: 自動修正（check_ja --fix）では書き戻し範囲を FIX_MAP 置換に限定するため nfc=False を使う。
    """
    with open(path, 'rb') as f:
        raw = f.read()
    issues = []
    if raw.startswith(b'\xef\xbb\xbf') and not _bom_exempt(path):
        issues.append(('bom', 'ファイル先頭に UTF-8 BOM（U+FEFF）を検出'))
    control_count = 0
    for pos, b in enumerate(raw):
        if _is_control_byte(b):
            control_count += 1
            if control_count <= 20:
                issues.append(('control_char', f'バイトオフセット {pos} に制御文字 0x{b:02x}'))
    if control_count > 20:
        issues.append(('control_char', f'ほか {control_count - 20} 件以上'))
    try:
        text = raw.decode('utf-8', errors='strict')
    except UnicodeDecodeError as e:
        seg = raw[max(0, e.start - 4):e.start + 8]
        issues.append(('invalid_byte',
                       f'バイトオフセット {e.start} で不正な UTF-8 配列（文脈 16 進: {seg.hex(" ")}）'))
        text = raw.decode('utf-8', errors='replace')
    # NFC 正規化: macOS 由来の NFD（濁点分離）を吸収し、照合を決定論的にする
    if nfc:
        text = unicodedata.normalize('NFC', text)
    return text, issues


def describe(chars):
    """各文字に U+XXXX と UTF-8 16 進を付記する（違反報告の高度化用）。ASCII はそのまま"""
    out = []
    for ch in chars:
        cp = ord(ch)
        if cp < 0x80:
            out.append(ch)
        else:
            out.append(f'{ch}(U+{cp:04X}·{ch.encode("utf-8").hex()})')
    return out


def fast_report(path):
    """最速チェック: 許可範囲外の文字について（バイトオフセット・文字・コードポイント・16 進）を返す。

    バイトオフセットは生のファイル基準（正規化なし・NFD 分離配列はそのまま報告）。
    戻り値は (rows, issues)。rows は (バイトオフセット, 文字, コードポイント, 16 進) のリスト。
    """
    with open(path, 'rb') as f:
        raw = f.read()
    issues = []
    try:
        text = raw.decode('utf-8', errors='strict')
    except UnicodeDecodeError as e:
        seg = raw[max(0, e.start - 4):e.start + 8]
        issues.append(('invalid_byte',
                       f'バイトオフセット {e.start} で不正な UTF-8 配列（文脈 16 進: {seg.hex(" ")}）'))
        text = raw.decode('utf-8', errors='replace')
    rows = []
    byte_pos = 0
    for ch in text:
        cp = ord(ch)
        if not permitted(cp):
            rows.append((byte_pos, ch, cp, ch.encode('utf-8').hex()))
        byte_pos += len(ch.encode('utf-8'))
    return rows, issues


def main():
    args = sys.argv[1:]
    if not args:
        print('用法: ja_core.py <ファイル>...（最速チェック・診断専用）', file=sys.stderr)
        return 1
    suspicious = 0
    for path in args:
        try:
            rows, issues = fast_report(path)
        except OSError as e:
            print(f'[ja_core] {path}: 読込失敗: {e}', file=sys.stderr)
            suspicious += 1
            continue
        for kind, detail in issues:
            print(f'[ja_core] {path}: エンコーディング異常 {kind}: {detail}')
            suspicious += 1
        for pos, ch, cp, hx in rows[:200]:
            print(f'[ja_core] {path}: pos={pos} char={ch} U+{cp:04X} utf8_hex={hx}')
            suspicious += 1
        if len(rows) > 200:
            print(f'[ja_core] {path}: ほか {len(rows) - 200} 件')
        if not rows and not issues:
            print(f'[ja_core] {path}: 許可範囲内（異常なし）')
    # 診断モードのため終了コードは常に 0（違反判定は check_ja／gate_ja の責務）
    print(f'RESULT: {"疑義あり（" + str(suspicious) + " 件）" if suspicious else "OK（すべて許可範囲内）"}')
    return 0


if __name__ == '__main__':
    sys.exit(main())