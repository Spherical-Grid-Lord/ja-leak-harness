# `ja-leak-harness` (Japanese Output Governance Harness)

[English](<README_en.md>)｜[日本語](<README.md>)

A general-purpose, public governance harness that enforces a "Japanese-only output" rule for local large language models, using a two-layer design: a defensive prompt plus deterministic post-processing.

There is still room for improvement, but it achieved a measured 93% reduction, so it is published. Please try it and share your feedback.

## Design Philosophy

- **Two-layer design: preventive defense + post-hoc adjustment**: A defensive instruction in the system role suppresses leaks at the source; whatever still leaks is repaired at the exit by deterministic processing
- **No repair loop (no regeneration)**: Regeneration distorts and compresses output content, so it is deliberately not used. Repair consists only of character-by-character and span-by-span replacement, which is deterministic: the same input always produces the same output
- **Machine detection + human gate**: The detector automatically counts violations; the gate stops writing when a violation is found and waits for human review. No automatic rewriting is performed

## Example Preventive-Defense Prompt (System Role)

A general-purpose example so you can try the first layer immediately (see `templates/AGENTS_TEMPLATE.md` for the full operating rules):

```text
You are an assistant operating under a "Japanese-only output" rule.
Use natural Japanese only for all reasoning, comments, and output; never mix in Simplified or Traditional Chinese characters.
Write technical terms in natural Japanese notation (katakana, etc.), and always wrap bare Latin identifiers in backticks.
After creating or editing documents or scripts, always run the language checker and fix violations as the top priority over any other work.
When a violation is found, do not rewrite automatically; stop and wait for human confirmation.
```

## Components

- `scripts/ja_core.py` — Raw-byte validation core. Strict UTF-8 decoding → NFC normalization → code-point allowlist check (fastest path). Also provides the opt-in radical sanitizer `sanitize_radicals` (range-limited NFKC)
- `scripts/check_ja.py` — Automatic detector for language-rule violations (E1–E7) plus the deterministic replacement dictionary `FIX_MAP` (Simplified Chinese → Japanese shinjitai). Supports stdin pipe mode
- `scripts/gate_ja.py` — Detection gate. On a violation it makes the file unwritable and waits for human approval (no automatic rewriting)
- `scripts/exit_adjust.py` — Exit-adjustment module. Compound-first dictionary replacement plus automatic coding of bare Latin identifiers (backtick wrapping, with protection of existing inline code). Supports stdin pipe mode
- `scripts/selftest.py` — End-to-end self-test (detect → fix → re-detect, plus idempotence check; deterministic, no LLM required)
- `templates/AGENTS_TEMPLATE.md` — Operating-rules template (language rules, report format, four required items when asking questions, information classification and timestamps, port-safety procedure)
- `README.md` — Japanese version (cross-linked with this file at the top)

## Python Function Interface (One-Line Call)

Callable in a single line from any other Python application:

```python
# From the repository root (package import)
from scripts.exit_adjust import adjust_ja

clean = adjust_ja(llm_output)   # one line: returns the adjusted text (str)
```

If `scripts/` is on the import path, `from exit_adjust import adjust_ja` works the same way.
When you need replacement statistics (number of replacements and keys used), call `exit_adjust()` directly:

```python
from scripts.exit_adjust import exit_adjust

text, count, used_keys = exit_adjust(llm_output)
```

To repair radical contamination (characters in U+2E80..U+2FDF that look like
Han characters but have different code points), use the opt-in function
`sanitize_radicals` from `ja_core` (range-limited NFKC, deterministic, leaves
all other characters untouched; a few characters are mapped to Japanese
shinjitai first to avoid producing Simplified Chinese forms):

```python
from scripts.ja_core import sanitize_radicals

clean = sanitize_radicals(raw_text)   # radicals only; fullwidth alphanumerics etc. unchanged
```

## Detection Categories

- E1: Lines of English prose (lines containing no Japanese characters)
- E2: English words outside the technical-term allowlist (inline code, URLs, and domains are exempt)
- E3: Simplified Chinese characters
- E4: Hangul
- E5: Chinese function words and sentence endings
- E6: Encoding anomalies (invalid UTF-8 byte sequences, byte-order marks, control characters)
- E7: CJK Radicals Supplement (U+2E80..U+2EFF) and Kangxi Radicals (U+2F00..U+2FDF) — look like Han characters but have different code points

## Measured Results (Reference)

All figures below are self-measured facts in the same local environment (a 35B-class local LLM with fixed sampling at `temperature=0.2` and `top_p=0.9`; all three methods use the same model); they include no comparisons with other vendors and no vendor claims.
Verification design: from a baseline of all 12 questions × 3 repetitions = 36 runs, we extracted the 3 hardest question types where violations concentrated, × 3 repetitions = 9 runs in total, and measured them (9 runs per method).

- **Unprotected**: 241 total violations across the 9 runs (Simplified Chinese characters, bare English words, etc.)
- **Regeneration-retry approach (controlled experiment)**: The rewrite instruction caused severe compression and shortening of the output — measured outputs of 178–382 characters (an information-degradation side effect)
- **This harness (zero regeneration repairs)**: Character count preserved (measured 702–1,609 characters) while violations dropped 93% to 16. Simplified Chinese (E3) reached a final count of 0. The remaining 16 were mostly bare English words in prose (E2); false positives from automatic coding (double wrapping, syntax breakage) were 0.

## Example: Before and After

The following is an example output from a general technical-explanation task (an explanation of quantization and the cache mechanism). Both texts are **measured output** produced by this repository's scripts. Notation conventions:

- Simplified Chinese characters are shown as `U+XXXX` code-point notation in this document (in real output they would be mixed in as literal characters)
- Technical terms that would appear bare in real output are shown wrapped in backticks here, per this document's own rules (on the "after" side, the harness adds this wrapping automatically)

### Before (unprotected: Simplified Chinese contamination + bare English words + regeneration degradation)

> `Local Large Language Model` の 出力 に U+5173する 定U+4E49 であり、量子化 の U+65F6 U+95F4 に `Q5_K_M` を 使えば U+8282 U+7EA6 されるが、その U+4EEA 表 は U+4E2A 別 的 に 変 わる。`Key Value Cache` の 機構 も 含めて U+8BF4 明 する。

Repairing this state with a "regeneration loop" would rewrite the whole paragraph and lose the second half to summarization (information degradation). Because this harness never regenerates, that degradation cannot occur by construction.

### After (harness applied: measured output)

> `Local Large Language Model` の 出力 に 関する 定義 であり、量子化 の 時 間 に `Q5_K_M` を 使えば 節約 されるが、その 儀 表 は 個 別 的 に 変 わる。`Key Value Cache` の 機構 も 含めて 説明 する。

With 9 deterministic replacements (compound-first) plus automatic coding of bare Latin identifiers, the adjusted text **passes this repository's detector with zero violations** (measured). Character count is preserved (no summarization, no deletion).

## Limitations

- Simplified Chinese detection is based on an inventory of high-frequency characters, not full coverage of the entire set (~2,200 characters). Remaining gaps are covered by manual inspection
- Dictionary replacement only handles "contamination by invalid characters". Substitution with "valid but wrong characters" (homophone slips, etc.) cannot be detected and requires human review of context and meaning
- Polysemous Simplified Chinese characters (whose correct mapping depends on context) are deliberately excluded from the dictionary and routed to manual correction

## Quick Start

```bash
python3 scripts/check_ja.py <target-file>       # inspection
python3 scripts/gate_ja.py <target-file>        # gate (makes file unwritable on violation)
python3 scripts/exit_adjust.py --demo           # self-test of exit adjustment
python3 scripts/selftest.py                     # end-to-end self-test (detect -> fix -> re-detect)

# stdin/stdout pipe mode: use it directly from the shell without creating files
echo "text to inspect" | python3 scripts/check_ja.py -   # inspect (exit code 1 on violation)
echo "text to repair" | python3 scripts/exit_adjust.py   # adjust and print to stdout
```

### Calling from Other Languages (Node.js, Shell, etc.)

Both scripts support stdin/stdout pipe mode, so any language can invoke them as
subprocesses — no Python library changes required.

Node.js / TypeScript example:

```javascript
import { execFileSync } from "node:child_process";

// Feed raw LLM output via stdin; the adjusted text comes back on stdout
const cleanText = execFileSync("python3", ["scripts/exit_adjust.py"], {
  input: rawLlmOutput,
  encoding: "utf-8",
});
```

Shell example (pipe a curl response through the exit adjuster):

```bash
# Pipe a local LLM API response through the adjuster (replace <PORT> with yours)
curl -s http://localhost:<PORT>/completion -d '{"prompt":"..."}' \
  | python3 scripts/exit_adjust.py > clean.txt
```

Note: per-call startup overhead is ~25 ms (measured). For high-frequency use,
batch your text into a single call.

## License

`Apache-2.0` (see `LICENSE`).