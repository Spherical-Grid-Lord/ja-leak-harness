#!/usr/bin/env python3
"""出口調整モジュール（汎用公開版）

LLM の出力に決定論的な後処理を適用し、言語ルール違反を修復する。
設計原則（ユーザー明示ルール・2026-12-09）:
  - 削除・要約・再生成は行わない。一字ずつ／一区画ずつの置換のみ。
    （再生成ループは出力内容を変質させるため意図的に不使用）
  - 置換は決定論的（同じ入力なら常に同じ出力）。

2 種類の調整:
  1. E3（簡体字）救済: check_ja の FIX_MAP（簡体字→日本語新字体）を適用。
     2 文字以上の熟語を 1 文字より先に適用する（キー長さ降順の順序制御）。
  2. E2（裸の英字識別子）救済: 量子化ラベル（`Q5_K_M` 様式）と
     連続英単語（3 語以上の大文字始まり）をバッククォートで囲み、
     インラインコード豁免の範囲に入れる。E2 はインラインコードを豁免する
     設計のため、この包囲は「削除ではない」格式の救済である。

使い方:
  python3 scripts/exit_adjust.py --demo   # 自己テスト（標準出力に結果）
  python3 scripts/exit_adjust.py <ファイル>...  # 指定ファイルの調整結果を標準出力へ
  python3 scripts/exit_adjust.py -        # 標準入力（パイプ）を読み調整して標準出力へ
  echo テキスト | python3 scripts/exit_adjust.py  # ファイル引数省略＋パイプ入力でも同上
  その他モジュールから: from exit_adjust import exit_adjust

注意: E3 にはインラインコード豁免がないため、バッククォート包囲では
  簡体字は治らない。簡体字は FIX_MAP 置換（このモジュールの機能 1）で扱う。
"""
import argparse
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# check_ja.py から FIX_MAP を読み込む（同一ディレクトリ・単一正本）
_spec = importlib.util.spec_from_file_location("cj_mod", os.path.join(HERE, "check_ja.py"))
_cj = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_cj)
FIX_MAP = _cj.FIX_MAP

# E2 救済用のパターン
QUANT_RE = re.compile(r'\b[QI]Q?\d+_[A-Z0-9_]+\b')         # 量子化ラベル（`Q5_K_M`・`IQ3_S` 様式。IQ 2 字接頭も対応）
ENGLISH_RUN_RE = re.compile(r'\b(?:[A-Z][a-z]+\s+){2,}[A-Z][a-z]+\b')  # 連続英単語（3 語以上）
INLINE_CODE_RE = re.compile(r'`[^`]*`')                    # ② インラインコード（二重包囲防止）

# 退避保護パターン（①→④ の順に退避し、逆順 ④→① で復元する）
FENCE_RE = re.compile(r'```.*?```', re.DOTALL)             # ① コードフェンス（ブロック全体）
DISPLAY_MATH_RE = re.compile(r'\$\$.+?\$\$', re.DOTALL)    # ③a 表示数式
INLINE_MATH_RE = re.compile(r'\$(?!\d)(?:[^$\n\\]|\\.)+?\$(?!\d)')  # ③b 単一行数式（通貨表記を除外）
LINK_RE = re.compile(r'\[[^\]]*\]\([^)]*\)')               # ④ MD リンク
PROTECT_RES = (FENCE_RE, INLINE_CODE_RE, DISPLAY_MATH_RE, INLINE_MATH_RE, LINK_RE)


def exit_adjust(text):
    """FIX_MAP 決定論的置換（熟語優先）＋E2 救済を適用する。

    退避保護: コードフェンス・インラインコード・数式・MD リンクを
    プレースホルダへ一時退避（①→④ 順）してから置換・包囲を行い、
    完全に逆順（④→③→②→①）で復元する（ネスト破壊の防止）。

    戻り値: (調整後テキスト, 置換数, 置換キー集合)
    """
    count = 0
    used = set()

    # 0. 保護対象の退避（①フェンス→②インラインコード→③数式→④リンクの順）
    protected = []       # 退避内容の平らな保管庫（索引＝プレースホルダ番号）
    spans_by_rx = []     # パターンごとのプレースホルダ番号（逆順復元用）
    out = text
    for rx in PROTECT_RES:
        idxs = []
        def _stash(m, idxs=idxs):
            idxs.append(len(protected))
            protected.append(m.group(0))
            return f"\x00P{len(protected) - 1}\x00"
        out = rx.sub(_stash, out)
        spans_by_rx.append(idxs)

    # 1. FIX_MAP 置換（長いキーから順に適用=熟語優先の順序制御）
    for k in sorted(FIX_MAP.keys(), key=len, reverse=True):
        if k in out:
            n = out.count(k)
            out = out.replace(k, FIX_MAP[k])
            count += n
            used.add(k)

    # 2. E2 救済: 量子化ラベルと連続英単語をバッククォートで包囲
    def wrap(m):
        return '`' + m.group(0) + '`'
    out = QUANT_RE.sub(wrap, out)
    out = ENGLISH_RUN_RE.sub(wrap, out)

    # 3. 退避と完全に逆の順序（④→③→②→①）で復元
    for idxs in reversed(spans_by_rx):
        for i in idxs:
            out = out.replace(f"\x00P{i}\x00", protected[i])

    return out, count, used


def adjust_ja(text):
    """1 行呼び出しインターフェース: 調整後のテキスト（str）のみを返す。

    使い方（リポジトリルートから）:
        from scripts.exit_adjust import adjust_ja
        clean = adjust_ja(llm_output)

    使い方（scripts/ を import 経路に入れた場合）:
        from exit_adjust import adjust_ja
        clean = adjust_ja(llm_output)

    統計情報（置換数・使用キー）が必要な場合は exit_adjust() を直接呼ぶ。
    """
    out, _, _ = exit_adjust(text)
    return out


def _demo():
    """自己テスト: 既知の違反入力が正しく修復されることを確認する"""
    cases = [
        # (説明, 入力, 期待される部分文字列)
        # 熟語の 1 文字目も FIX_MAP に存在するケース。辞書挿入順（1 文字先行）だと
        # 熟語キーが匹配不能になるため、長さ降順の順序制御で正しく変換されることを検証する
        ("熟語優先（1 文字キーより熟語が先に適用される）",
         "\u5b9a\u4e49\u3068" + "\u77e5\u9053" + "。",
         "定義と知る。"),
        ("簡体字 1 文字の置換（盲点文字 2 字を含む）",
         "\u4eea\u5f0f\u3068\u4e00\u4e2a\u306e\u5165\u529b\u3002",
         "儀式と一個の入力。"),
        ("量子化ラベルの包囲",
         "量子化は Q5_K_M と IQ3_S を使う。",
         "`Q5_K_M`"),
        ("二重包防止（既存インラインコードは保護される）",
         "既定は `Q5_K_M` である。",
         "`Q5_K_M` である。"),
        ("連続英単語の包囲",
         "Attention Is All You Need という論文。",
         "`Attention Is All You Need`"),
        ("冪等性（2 回適用で結果が変わらない）",
         "定義を知る。",
         "定義を知る。"),
    ]
    ok = True
    for name, src, expect in cases:
        once, n1, _ = exit_adjust(src)
        twice, _, _ = exit_adjust(once)
        passed = (expect in once) and (once == twice) and ("``" not in once.replace("```", ""))
        ok = ok and passed
        print(f"[{'OK' if passed else 'NG'}] {name}")
        if not passed:
            print(f"  入力: {src}")
            print(f"  出力: {once}")
    # 1 行呼び出しインターフェース（adjust_ja）の動作確認
    probe = "定義と" + "\u77e5\u9053" + "。"
    assert adjust_ja(probe) == exit_adjust(probe)[0] and isinstance(adjust_ja("テスト"), str)
    print("[OK] adjust_ja 1 行呼び出し（str を返す）")
    # 既知の簡体字熟語が FIX_MAP に実在することの確認（コードポイント表記で統一）
    for compound in ("\u77e5\u9053", "\u5b9a\u4e49"):
        assert compound in FIX_MAP, f"FIX_MAP に {compound} が不在"
    print("冪等性・熟語優先・FIX_MAP 実在性: 全ケース合格" if ok else "不合格あり")
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="出口調整モジュール（汎用公開版）")
    ap.add_argument("--demo", action="store_true", help="自己テストを実行する")
    ap.add_argument("files", nargs="*", help="対象ファイル（'-' または省略＋パイプ入力で標準入力モード）")
    args = ap.parse_args()
    if args.demo:
        sys.exit(_demo())
    # パイプモード: '-' 指定、または引数省略＋標準入力がパイプのときに発動
    if '-' in args.files or (not args.files and not sys.stdin.isatty()):
        sys.stdout.write(adjust_ja(sys.stdin.read()))
        sys.exit(0)
    if not args.files:
        ap.print_help()   # 引数なし＋ターミナル従来動作（ヘルプ表示）を維持
        sys.exit(0)
    for path in args.files:
        with open(path, encoding='utf-8') as f:
            sys.stdout.write(adjust_ja(f.read()))
    sys.exit(0)
