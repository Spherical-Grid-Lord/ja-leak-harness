#!/usr/bin/env python3
"""自己テスト: 検知→修復→再検知のエンドツーエンド検証（決定論的・LLM 不要）

リポジトリルートから実行:
    python3 scripts/selftest.py

手順:
  1. 既知の違反サンプル（簡体字・裸の英字識別子を含む）を一時ファイルへ書く
  2. 検知器（check_ja）が違反を報告することを確認する
  3. 出口調整（adjust_ja）を適用して書き直す
  4. 検知器の再検査で違反ゼロ＋冪等性（2 回適用で変化なし）を確認する
  5. 部首検知（E7）・sanitize_radicals（簡体字化防止含む）・標準入出力パイプの回帰を確認する
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ja_core  # サニタイズ関数 sanitize_radicals の回帰テスト用  # noqa: E402
from exit_adjust import adjust_ja  # noqa: E402

# 違反サンプル（簡体字はコードポイント表記で構築。実ファイルに混入させない）
#   1 行目: 簡体字熟語 2 種（U+5B9A U+4E49 様式）
#   2 行目: 簡体字 1 文字（盲点文字）＋量子化ラベル 2 種
#   3 行目: 連続英単語（大文字始まり 5 語）
SAMPLE = (
    "\u3053\u306e\u6587\u66f8\u306f" + "\u5b9a\u4e49" + "と" + "\u77e5\u9053" + "を説明する。\n"
    "量子化方式は Q5_K_M と IQ3_S を使い、" + "\u4eea" + "表は" + "\u4e2a" + "別的に変わる。\n"
    "Attention Is All You Need という論文も参照する。\n"
)


def run_check(path):
    """検知器をサブプロセスで実行し、(終了コード, 違反件数, 出力) を返す"""
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "check_ja.py"), path],
        capture_output=True, text=True,
    )
    m = re.search(r"違反 (\d+) 件", r.stdout)
    return r.returncode, (int(m.group(1)) if m else 0), r.stdout


def protection_cases():
    """退避保護の回帰テスト: フェンス・インラインコード・数式・リンクが壊れないこと、
    通貨表記（$100 等）が誤退避されないことを検証する"""
    s1 = "\u5b9a\u4e49"   # 簡体字熟語 1
    s2 = "\u77e5\u9053"   # 簡体字熟語 2
    cases = [
        ("コードフェンス内が書き換えられない",
         "```text\n" + s1 + "\u3068" + s2 + "\n```",
         "```text\n" + s1 + "\u3068" + s2 + "\n```"),
        ("インラインコード内は不変・外側は修復",
         "`" + s1 + "`\u3068" + s2 + "\u3002",
         "`" + s1 + "`\u3068\u77e5\u308b\u3002"),
        ("単一行数式が壊れない",
         "$\\frac{" + s1 + "}{" + s2 + "}$\u306e\u6570\u5f0f\u3002",
         "$\\frac{" + s1 + "}{" + s2 + "}$\u306e\u6570\u5f0f\u3002"),
        ("表示数式が壊れない",
         "\u6570\u5f0f\uff1a$$" + s1 + "$$\u3092\u793a\u3059\u3002",
         "\u6570\u5f0f\uff1a$$" + s1 + "$$\u3092\u793a\u3059\u3002"),
        ("MD リンク内が包囲されない",
         "[" + "Attention Is All You Need" + "](https://example.com/a)\u3092\u53c2\u7167\u3002",
         "[" + "Attention Is All You Need" + "](https://example.com/a)\u3092\u53c2\u7167\u3002"),
        ("通貨表記が誤退避されない",
         "$100 \u3068 $200 \u304c\u3042\u308b\u3002",
         "$100 \u3068 $200 \u304c\u3042\u308b\u3002"),
    ]
    ok = True
    for name, src, expect in cases:
        out = adjust_ja(src)
        passed = (out == expect) and ("\x00" not in out)
        ok = ok and passed
        print(f"[{'OK' if passed else 'NG'}] 保護: {name}")
        if not passed:
            print(f"  入力: {src!r}")
            print(f"  出力: {out!r}")
    return ok


def radical_cases(td):
    """部首検知（E7）と sanitize_radicals の回帰テスト。
    部首文字はコードポイント構築で扱い、実ファイルへのリテラル混入を防ぐ"""
    ok = True
    # 1. E7 検知: 部首を含む一時ファイルを検知器が弾くこと
    rad_path = os.path.join(td, "radical.md")
    with open(rad_path, "w", encoding="utf-8") as f:
        f.write("これはテストです。\n" + chr(0x2F3F) + "と" + chr(0x2E81) + "の文字。\n")
    rc, n, out = run_check(rad_path)
    passed = rc != 0 and "E7" in out
    ok = ok and passed
    print(f"[{'OK' if passed else 'NG'}] 部首検知: E7 を報告（終了コード {rc}）")
    if not passed:
        print(out)

    # 2. sanitize_radicals: 変換と簡体字化防止・非部首保護
    cases = [
        ("康熙部首→統合漢字（U+2F3F→手 U+624B）", chr(0x2F3F), chr(0x624B)),
        ("U+2EF3→亀 U+4E80（簡体字 U+9F9F にしない）", chr(0x2EF3), chr(0x4E80)),
        ("U+2F09→児 U+5150（簡体字 U+513F にしない）", chr(0x2F09), chr(0x5150)),
    ]
    for name, src, expect in cases:
        out = ja_core.sanitize_radicals(src)
        passed = out == expect
        ok = ok and passed
        print(f"[{'OK' if passed else 'NG'}] sanitize: {name}")
    # 3. 範囲外の保護: 全角英数・丸数字は不変
    guard = "ＡＢ①②" + chr(0x3042)
    passed = ja_core.sanitize_radicals(guard) == guard
    ok = ok and passed
    print(f"[{'OK' if passed else 'NG'}] sanitize: 全角英数・丸数字・ひらがなは不変")
    # 4. マッピングなし部首（部首補助の不変字）は原文のまま
    passed = ja_core.sanitize_radicals(chr(0x2E80)) == chr(0x2E80)
    ok = ok and passed
    print(f"[{'OK' if passed else 'NG'}] sanitize: マッピングなし部首は原文のまま")
    # 5. 冪等性＋変換結果がすべて許可範囲内
    mixed = "\u6587\u672c" + chr(0x2F3F) + chr(0x2EF3) + chr(0x2F09) + "Ａ①"
    once = ja_core.sanitize_radicals(mixed)
    twice = ja_core.sanitize_radicals(once)
    passed = (once == twice) and all(ja_core.permitted(ord(c)) for c in once)
    ok = ok and passed
    print(f"[{'OK' if passed else 'NG'}] sanitize: 冪等性＋変換先は許可範囲内")
    return ok


def pipe_cases():
    """標準入出力（パイプ）モードの回帰テスト: check_ja と exit_adjust 両方"""
    ok = True
    bad = "これは" + "\u5b9a\u4e49" + "です。\n"   # 簡体字熟語 1 種を含む行
    good = "これは" + "\u5b9a\u7fa9" + "です。\n"  # 日本語新字体
    # 1. check_ja '-': 違反入力で終了コード 1・E3 報告
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "check_ja.py"), "-"],
        input=bad, capture_output=True, text=True,
    )
    passed = r.returncode == 1 and "E3" in r.stdout and "<stdin>" in r.stdout
    ok = ok and passed
    print(f"[{'OK' if passed else 'NG'}] パイプ: check_ja - が違反を検出（終了コード {r.returncode}）")
    # 2. check_ja 引数省略＋パイプ: 同上
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "check_ja.py")],
        input=good, capture_output=True, text=True,
    )
    passed = r.returncode == 0 and "クリーン" in r.stdout
    ok = ok and passed
    print(f"[{'OK' if passed else 'NG'}] パイプ: check_ja 省略形がクリーン入力を通す（終了コード {r.returncode}）")
    # 3. exit_adjust '-': 簡体字が新字体に修復される
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "exit_adjust.py"), "-"],
        input=bad, capture_output=True, text=True,
    )
    passed = r.returncode == 0 and r.stdout == good
    ok = ok and passed
    print(f"[{'OK' if passed else 'NG'}] パイプ: exit_adjust - が FIX_MAP を適用")
    # 4. exit_adjust 引数省略＋パイプ: 同上
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "exit_adjust.py")],
        input=bad, capture_output=True, text=True,
    )
    passed = r.returncode == 0 and r.stdout == good
    ok = ok and passed
    print(f"[{'OK' if passed else 'NG'}] パイプ: exit_adjust 省略形が同じ結果")
    # 5. 2026-12-11 新 2 熟語: check_ja が E3 検知・exit_adjust が日本語へ変換（熟語優先の回帰）
    bad2 = "\u98ce\u9669" + "と" + "\u7528\u6237" + "の文\n"
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "check_ja.py"), "-"],
        input=bad2, capture_output=True, text=True,
    )
    passed = r.returncode == 1 and "E3" in r.stdout
    ok = ok and passed
    print(f"[{'OK' if passed else 'NG'}] パイプ: 新 2 熟語（U+98CE U+9669・U+7528 U+6237）を E3 検出（終了コード {r.returncode}）")
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "exit_adjust.py"), "-"],
        input=bad2, capture_output=True, text=True,
    )
    passed = r.returncode == 0 and r.stdout == "リスク" + "と" + "ユーザー" + "の文\n"
    ok = ok and passed
    print(f"[{'OK' if passed else 'NG'}] パイプ: exit_adjust - が新 2 熟語を日本語へ変換（長さ順・単字 U+98CE U+6237 より先）")
    return ok


def main():
    ok = protection_cases()
    with tempfile.TemporaryDirectory() as td:
        ok = radical_cases(td) and ok
        raw_path = os.path.join(td, "sample_raw.md")
        fixed_path = os.path.join(td, "sample_fixed.md")

        # 1. 違反サンプルを書いて検知
        with open(raw_path, "w", encoding="utf-8") as f:
            f.write(SAMPLE)
        rc1, n1, _ = run_check(raw_path)
        print(f"[{'OK' if rc1 != 0 else 'NG'}] 適用前: 違反 {n1} 件を検知（終了コード {rc1}）")
        ok = ok and rc1 != 0 and n1 > 0

        # 2. 出口調整を適用して書き直し、再検知
        fixed = adjust_ja(SAMPLE)
        with open(fixed_path, "w", encoding="utf-8") as f:
            f.write(fixed)
        rc2, n2, out2 = run_check(fixed_path)
        print(f"[{'OK' if rc2 == 0 else 'NG'}] 適用後: 違反 {n2} 件（終了コード {rc2}）")
        if rc2 != 0:
            print(out2)
        ok = ok and rc2 == 0 and n2 == 0

        # 3. 冪等性（2 回適用で変化なし）と実変化（サンプルと異なる）
        twice = adjust_ja(fixed)
        print(f"[{'OK' if twice == fixed else 'NG'}] 冪等性: 2 回適用で結果不変")
        print(f"[{'OK' if fixed != SAMPLE else 'NG'}] 実変化: 調整前後でテキストが異なる")
        ok = ok and twice == fixed and fixed != SAMPLE

    ok = pipe_cases() and ok
    print("エンドツーエンド自己テスト: 全ケース合格" if ok else "不合格あり")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())