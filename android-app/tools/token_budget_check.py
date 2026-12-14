#!/usr/bin/env python3
"""Checks the app's prompt token budget against the REAL Qwen2.5 tokenizer (SHAI R2-F4).

TokenBudgetTest (JVM) writes every real source page, every sample question (including the 296-character Kannada
fixture) and every built source prompt to android-app/app/build/token-budget/. This tool counts them with the real
tokenizer from the pinned GGUF and checks:
  * the pinned TokenBudget.FRAME_TOKENS / FRAME_SHA256 match the shipped frame (tags + persona + source rules);
  * the Kotlin estimate is >= the real count for every page and every non-adversarial question;
  * every built prompt is <= 928 real tokens (chat.cpp's limit).
Needs llama-cpp-python and the model file, so it is NOT run in CI. Usage:
  python android-app/tools/token_budget_check.py --model path/to/qwen.gguf [--dir android-app/app/build/token-budget]
Exit status 0 = all checks passed, 1 = a check failed.
"""
import argparse
import hashlib
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIMIT = 928
ADVERSARIAL = ("rand_", "rare_cjk_ext")


def pinned():
    src = (HERE.parent / "app/src/main/java/org/tuuwanasavi/synthshai/TokenBudget.kt").read_text(encoding="utf-8")
    return int(re.search(r"const val FRAME_TOKENS = (\d+)", src).group(1)), re.search(r'const val FRAME_SHA256 = "([^"]*)"', src).group(1)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--dir", default=str(HERE.parent / "app/build/token-budget"))
    args = ap.parse_args(argv)
    from llama_cpp import Llama  # imported here so the module loads without it
    llm = Llama(model_path=args.model, vocab_only=True, verbose=False)

    def count(text):
        return len(llm.tokenize(text.encode("utf-8"), add_bos=False, special=True))

    d = Path(args.dir)
    failures = []
    system = (d / "frame.txt").read_text(encoding="utf-8")
    real_system = count(system)
    sha = hashlib.sha256(system.encode("utf-8")).hexdigest()
    pin_tokens, pin_sha = pinned()
    print("frame (tags + persona + source rules): %d real tokens, sha256 %s (pinned %d, %s)" % (real_system, sha, pin_tokens, pin_sha))
    if pin_sha != sha or pin_tokens < real_system:
        failures.append("pin: set FRAME_TOKENS = %d and FRAME_SHA256 = \"%s\"" % (real_system, sha))
    worst = {}
    for line in (d / "index.tsv").read_text(encoding="utf-8").splitlines()[1:]:
        kind, name, estimate, f = line.split("\t")
        real = count((d / f).read_text(encoding="utf-8"))
        estimate = int(estimate)
        if kind == "prompt":
            print("prompt %-28s real %4d  app budget %4d" % (name, real, estimate))
            if real > LIMIT:
                failures.append("%s: %d real tokens > %d" % (name, real, LIMIT))
            if estimate < real:
                failures.append("%s: app budget %d < real %d" % (name, estimate, real))
            continue
        ratio = estimate / real if real else 99.0
        if kind == "question":
            print("question %-14s real %4d  estimate %4d  ratio %.2f" % (name, real, estimate, ratio))
        if estimate < real and not name.startswith(ADVERSARIAL):
            failures.append("%s %s: estimate %d < real %d" % (kind, name, estimate, real))
        if kind == "page" and (not worst or ratio < worst["ratio"]):
            worst = {"name": name, "real": real, "estimate": estimate, "ratio": ratio}
    if worst:
        print("lowest page ratio: %(name)s real %(real)d estimate %(estimate)d ratio %(ratio).2f" % worst)
    for f in failures:
        print("FAIL", f)
    print("RESULT", "FAIL" if failures else "PASS")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
