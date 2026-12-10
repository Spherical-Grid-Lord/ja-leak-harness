#!/usr/bin/env python3
# gate_ja.py — ゲート①（出力の異常・言語スリップ検知ゲート・2026-12-05 完成）
#
# 位置づけ: check_ja.py（言語ルール違反の検知・E1〜E5）の補助ネット。
#   check_ja = 違反の「検知・報告」、本ゲート = 異常の「遮断・人手確認待ち」。
#   判定は決定論的のみ。検知したファイルへの自動書き換え・自動保存は行わない（設計境界）。
#
# 用法:
#   python3 scripts/gate_ja.py <ファイル>...        # 検査（既定）
#   python3 scripts/gate_ja.py --unlock <ファイル>  # 人間 GO: 書き込み禁止の解除のみ
#
# 検査モード（check_ja と同じ拡張子判定）:
#   doc（.md .txt）= コードフェンス外・インラインコード除く / script（.sh .zsh .py）= コメント行のみ
#
# 判定（実測ベースライン 2026-12-05・ワークスペース実文書 1080 行＋ひらがな連続 5964 件）:
#   G1: 簡体字専用文字・ハングル・中国語機能語（check_ja の E3〜E5 と同一定義を再利用）= BLOCK
#   G2: 非日本語の文字種（キリル・ギリシャ・アラビア・ヘブライ・タイ・デーヴァナーガリー）= BLOCK
#       （実測: 正当文書 0 件 → 誤検知ゼロの範囲で遮断）
#   G3: ひらがな連続（正常日本語散文の実測最大=10 文字・1 件のみ）:
#       11〜12 文字 = WARN / 13 文字以上 = BLOCK（機械翻訳・スリップ文本の典型シグナル）
#   G4: エンコーディング異常（不正な UTF-8 配列・BOM・制御文字）= BLOCK（2026-12-06 追加）
#       生バイト検証コア ja_core.py 由来（SSOT・厳格デコード・NFC 正規化）。
#       限界開示: 生バイト検証は「不正コードポイントの混入」のみ検出。
#       「有効だが誤った文字」への置換は検出不可＝人手吟味（ja_core.py ヘッダ参照）
#   G5: CJK 部首補助（U+2E80..U+2EFF）・康熙部首（U+2F00..U+2FDF）= BLOCK（2026-12-10 追加）
#       見た目は漢字だが別コードポイントで、トークナイザ異常や簡体字誘発の原因になる。
#       修復は ja_core.sanitize_radicals（オプトイン・範囲限定 NFKC）が担当
#
# 遮断の強制（自動書き換えではなく「書き込み禁止」のみ）:
#   BLOCK 時、対象ファイルに書き込み禁止フラグ（uchg・内容不変）を付与し、
#   人手確認（GO）まで編集・保存を構造的に防ぐ。解除は人間が --unlock で行う。
#   WARN はフラグを付けない（報告のみ・作業継続可）。
#   クロスプラットフォーム（2026-12-10 追加）: macOS 以外では読み取り専用
#   権限（0o444・解除時 0o644 復帰）へ安全にフォールバックする。
#
# 終了コード: 0 = クリーン / 1 = WARN あり / 2 = BLOCK あり（書き込み禁止・人手 GO 待ち）
# 監査証跡: 検知時に logs/gate_ja.log へ 1 行追記（対象ファイルには一切書き込まない）

import os
import re
import stat
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_ja  # 同一ディレクトリの言語検知器（E3〜E5 の定義を再利用・単一正本）
import ja_core   # 生バイト検証コア（SSOT・NFC 正規化・G4 の報告にも使用）

# G2: 非日本語の文字種（日本語出力に現れない文字集合・実測で正当文書への出現 0 件を確認）
FOREIGN_RE = re.compile(
    '[' + chr(0x0400) + '-' + chr(0x04FF)   # キリル
    + chr(0x0370) + '-' + chr(0x03FF)       # ギリシャ
    + chr(0x0590) + '-' + chr(0x05FF)       # ヘブライ
    + chr(0x0600) + '-' + chr(0x06FF)       # アラビア
    + chr(0x0900) + '-' + chr(0x097F)       # デーヴァナーガリー
    + chr(0x0E00) + '-' + chr(0x0E7F) + ']' # タイ
)
# G3: ひらがな連続（10 文字以上のみ対象・しきい値は実測根拠: 正当文書の最大 10・2 番目 9）
HIRAGANA_RUN_RE = re.compile('[぀-ゟ]{10,}')
RUN_WARN = 11   # 11〜12 文字 = WARN
RUN_BLOCK = 13  # 13 文字以上 = BLOCK

LOG_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs', 'gate_ja.log')

# クロスプラットフォーム分岐: chflags（不変フラグ）が使える環境（macOS 等）か
_USE_CHFLAGS = hasattr(os, 'chflags') and hasattr(stat, 'UF_IMMUTABLE')

def scan_text(text):
    """1 テキストを走査し ((行番号, コード, 標本), ...) を返す。コード = G1a/G1b/G1c/G2/G3w/G3b/G5"""
    probs = []
    fence = False
    fm = False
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
        clean = check_ja.INLINE_CODE_RE.sub(' ', line)
        # G1: 簡体字・ハングル・中国語機能語（check_ja の E3〜E5 と同一定義）
        simp = check_ja.SIMPLIFIED_RE.findall(clean)
        if simp:
            probs.append((i, 'G1a簡体字', ja_core.describe(simp)))
        hang = check_ja.HANGUL_RE.findall(clean)
        if hang:
            probs.append((i, 'G1bハングル', ja_core.describe(hang)))
        ch = check_ja.CHINESE_RE.findall(clean)
        if ch:
            probs.append((i, 'G1c中国語機能語', ja_core.describe(ch)))
        # G5: 部首領域（check_ja の E7 と同一定義を再利用・単一正本）
        rad = check_ja.RADICAL_RE.findall(clean)
        if rad:
            probs.append((i, 'G5部首', ja_core.describe(rad)))
        # G2: 非日本語の文字種
        fo = FOREIGN_RE.findall(clean)
        if fo:
            probs.append((i, 'G2非日本語文字種', ja_core.describe(fo)))
        # G3: ひらがな連続の異常
        for m in HIRAGANA_RUN_RE.finditer(clean):
            n = len(m.group())
            if n >= RUN_BLOCK:
                probs.append((i, 'G3bひらがな連続', [m.group()[:24]]))
            elif n >= RUN_WARN:
                probs.append((i, 'G3wひらがな連続', [m.group()[:24]]))
    return probs

def scan_file(path):
    """ファイルをモード別に走査。((行, コード, 標本), ...) を返す。
    生バイトコア（ja_core.read_source）使用: 直読＋厳格デコード＋NFC 正規化。
    エンコーディング異常は G4 として報告（BLOCK 判定の対象）"""
    mode = check_ja.classify(path)
    if mode == 'other':
        return []
    text, enc_issues = ja_core.read_source(path)
    probs = [(0, 'G4エンコーディング異常', [f'{kind}: {detail}']) for kind, detail in enc_issues]
    if mode == 'doc':
        return probs + scan_text(text)
    # script: コメント行のみ（check_ja と同じ対象範囲）
    fence = False
    for i, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if stripped.startswith('```'):
            fence = not fence
            continue
        if fence:
            continue
        if not stripped.startswith('#') or stripped.startswith('#!'):
            continue
        body = stripped.lstrip('#').strip()
        for _, code, words in scan_text(body):
            probs.append((i, code, words))
    return probs

def lock_file(path):
    """書き込み禁止フラグを付与。ファイル内容には一切触れない

    クロスプラットフォーム対応（2026-12-10 追加）:
      macOS は chflags の不変フラグ（UF_IMMUTABLE）を使い、
      非 macOS 環境では読み取り専用権限（0o444）へ安全にフォールバックする。
      解除時は権限を 0o644 へ戻す（フラグ系は不変フラグの除去）。
    """
    if _USE_CHFLAGS:
        st = os.stat(path)
        os.chflags(path, st.st_flags | stat.UF_IMMUTABLE)
    else:
        os.chmod(path, 0o444)

def unlock_file(path):
    """書き込み禁止フラグを解除（人間 GO 時・--unlock からのみ実行）"""
    if _USE_CHFLAGS:
        st = os.stat(path)
        os.chflags(path, st.st_flags & ~stat.UF_IMMUTABLE)
    else:
        os.chmod(path, 0o644)

def log_event(path, verdict, probs):
    """検知を logs/gate_ja.log へ 1 行追記（対象ファイルには書き込まない）"""
    codes = sorted({code for _, code, _ in probs})
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')}|{verdict}|{path}|{len(probs)}件|{','.join(codes)}\n"
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    with open(LOG_PATH, 'a', encoding='utf-8') as f:
        f.write(line)

def main():
    args = sys.argv[1:]
    if '--unlock' in args:
        idx = args.index('--unlock')
        targets = args[idx + 1:]
        if not targets:
            print("用法: gate_ja.py --unlock <ファイル>...（人間 GO による書き込み禁止解除）", file=sys.stderr)
            return 1
        for path in targets:
            try:
                unlock_file(path)
                print(f"[gate_ja] {path}: 書き込み禁止を解除（人手 GO）")
            except OSError as e:
                print(f"[gate_ja] {path}: 解除失敗: {e}", file=sys.stderr)
                return 1
        return 0
    if not args:
        print("用法: gate_ja.py <ファイル>... / gate_ja.py --unlock <ファイル>...", file=sys.stderr)
        return 1
    total_warn = 0
    total_block = 0
    blocked = []
    for path in args:
        try:
            probs = scan_file(path)
        except OSError as e:
            print(f"[gate_ja] {path}: 読込失敗: {e}", file=sys.stderr)
            total_block += 1
            continue
        if not probs:
            print(f"[gate_ja] {path}: クリーン")
            continue
        for i, code, words in probs:
            sample = ' '.join(words[:6]) + (' …' if len(words) > 6 else '')
            print(f"[gate_ja] {path}:{i}: {code}: {sample}")
        has_block = any(code.startswith('G3b') or code.startswith('G1') or code.startswith('G2') or code.startswith('G4') or code.startswith('G5') for _, code, _ in probs)
        verdict = 'BLOCK' if has_block else 'WARN'
        log_event(path, verdict, probs)
        if has_block:
            total_block += 1
            blocked.append(path)
            # 書き込み禁止（内容不変・人手 GO まで構造的に編集を防ぐ）
            try:
                lock_file(path)
                print(f"[gate_ja] {path}: BLOCK {len(probs)} 件 → 書き込み禁止を付与（人手 GO 待ち・解除は --unlock）")
            except OSError as e:
                print(f"[gate_ja] {path}: BLOCK だが書き込み禁止付与失敗: {e}", file=sys.stderr)
        else:
            total_warn += 1
            print(f"[gate_ja] {path}: WARN {len(probs)} 件（人手確認推奨・書き込み禁止は付与しない）")
    if total_block:
        print(f"RESULT: BLOCK（{total_block} ファイル・書き込み禁止・人手 GO 待ち）")
        return 2
    if total_warn:
        print(f"RESULT: WARN（{total_warn} ファイル）")
        return 1
    print("RESULT: OK（クリーン）")
    return 0

if __name__ == '__main__':
    sys.exit(main())
