#!/usr/bin/env python3
"""自己テスト: 検知→修復→再検知のエンドツーエンド検証（決定論的・LLM 不要）

リポジトリルートから実行:
    python3 scripts/selftest.py

手順:
  1. 既知の違反サンプル（簡体字・裸の英字識別子を含む）を一時ファイルへ書く
  2. 検知器（check_ja）が違反を報告することを確認する
  3. 出口調整（adjust_ja）を適用して書き直す
  4. 検知器の再検査で違反ゼロ＋冪等性（2 回適用で変化なし）を確認する
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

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


def main():
    ok = protection_cases()
    with tempfile.TemporaryDirectory() as td:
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

    print("エンドツーエンド自己テスト: 全ケース合格" if ok else "不合格あり")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())