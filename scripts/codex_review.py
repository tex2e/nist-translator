"""Have Codex review the batches written by ``translation_review.py export``.

    python scripts/codex_review.py BATCH_DIR [--jobs N] [--effort E] [--model M]

For each ``<key>.<nnn>.batch.json`` without a ``.verdict.json``, Codex (the
codex plugin's companion, read-only, no file writes) reads the batch in the
prompt and answers with the JSON verdict array, which is validated and saved.
Then apply with ``translation_review.py apply BATCH_DIR --reviewer codex``.
Rerunning only handles the batches still without a verdict.
"""

import argparse
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

COMPANION = max(Path.home().glob(".claude/plugins/cache/openai-codex/codex/*/scripts/codex-companion.mjs"))

RULES = """You are an independent reviewer of Japanese translations of NIST publications for an unofficial English-Japanese parallel-text site. A block becomes "reviewed" only if you answer "ok". A wrong "ok" is much worse than a wrong "issue".

Each block has id, kind, source_hash, en (the English source, verified against the original PDF) and ja (the draft translation). Blocks are not necessarily contiguous.

Rules:
- LaTeX formulas in ja must be the same formulas as in en; only \\text{...} contents may be translated. Do not "correct" formulas.
- In a reference-list entry, authors, titles, publication names, identifiers and URLs stay in the original language on purpose; only connective words are translated. Every element must be present and URLs identical.
- A fragment that begins or ends mid-sentence (the original paragraph is split there) must correspond to exactly that English fragment and read naturally when continued.
- For prose: read the Japanese on its own, then compare clause by clause: grammatical roles and direction of relations, negation, conditions, scope of modifiers, requirement strength (shall = しなければなりません, shall not = してはなりません, should = すべきです, may = してもよいです / 場合があります as the sense requires; uppercase keywords SHALL/SHOULD/MAY stay in English the same number of times), omissions and additions, numbers and section references, terminology consistent within the block, same HTML tags, natural polite-register (です・ます) Japanese: sentences ending in 。 end in です・ます (list fragments, table cells and noun-ending phrases may stay as they are; avoid i-adjective + です where a natural alternative exists); headings end in a noun phrase where possible. Purely stylistic alternatives are not an issue when the draft is accurate and readable.
- In a list item, a trailing "and" / "or" that only joins it to the next item may be left untranslated when the Japanese item ends with 。 (the site's convention). It is an issue only when dropping it loses meaning, e.g. an "or" that makes requirements alternatives rather than cumulative.
- Fixed terms across all documents: keying material = 鍵素材 (not 鍵材料); key agreement = 鍵合意 (not 鍵共有); key transport = 鍵輸送 (not 鍵配送); private key = 秘密鍵 (not 私有鍵/プライベート鍵), with key names in the 〜用秘密鍵 form (署名用秘密鍵, 鍵合意用秘密鍵, 認可用秘密鍵, 認証用秘密鍵, 鍵輸送用秘密鍵), and likewise 〜用公開鍵 and 〜用共通鍵 (認証用公開鍵, 鍵合意用共通鍵, 鍵ラッピング用共通鍵, データ暗号化用共通鍵; symmetric master key = 共通マスター鍵); symmetric (key/cryptography) = 共通鍵 (共通鍵暗号, 共通鍵アルゴリズム; not 対称鍵), asymmetric cryptography/algorithms = 公開鍵暗号/公開鍵アルゴリズム while the keys themselves stay 非対称鍵/非対称鍵ペア, and a secret (symmetric) key is 共通鍵 so it stays distinct from a private key; secret keying material = シークレット鍵素材; shared secret key = 共有シークレット鍵; shared secret = 共有シークレット (not 共有秘密; shared secret value = 共有シークレット値); should (recommendation) = すべきです (not 望ましい); CSF 2.0 functions = 統治（GOVERN）・識別（IDENTIFY）・防御（PROTECT）・検知（DETECT）・対応（RESPOND）・復旧（RECOVER）; risk appetite = リスク選好度, risk tolerance = リスク許容度, risk register = リスク登録簿 (as in SP 800-221). Flag a draft that breaks these, or that makes secret and private keys indistinguishable. Also: sensitive = 機微 (機密 only for classified/confidential/secret); stakeholder = 利害関係者; nonce = ノンス; root of trust = ルートオブトラスト; authenticator = 認証器 (802.1X/EAP authenticator and cryptographic authentication tags excepted); threat actor = 脅威アクター; mode of operation of a cipher = 暗号利用モード (a system's operating mode stays 動作モード); provenance = 来歴; revoke/revocation = 失効; integrity = 完全性; accreditation = 認定; katakana with the long vowel (サーバー, ユーザー, インターフェース, パラメーター, コンピューター).
- In "suggested_ja" keep the draft's notation: footnote reference numbers as superscript digits (³⁷) where the draft has them, 「または」「および」 rather than 「又は」「及び」, and the draft's terms unless a term itself is wrong.
- An obvious slip in the English original (misspelling, a doubled or missing word, an unbalanced bracket, a garbled abbreviation) should be rendered in ja with the evident intended meaning, not reproduced; numbers, identifiers, formulas and section numbers stay as printed. Flag a draft that copies such a slip into unreadable Japanese, and do not flag one that silently renders the intended meaning.
- Do not run commands or read other files; judge from the text below.

Answer with ONLY a JSON array (no prose, no code fence), one object per block in the same order:
{"id", "source_hash" (copied), "verdict": "ok" or "issue", "note": "" for ok else a short Japanese explanation, "suggested_ja": "" for ok else a complete corrected translation with exactly the same HTML tags and LaTeX formulas as en}.

Batch:
"""


def review(batch_path, effort, model=None):
    verdict_path = batch_path.with_name(batch_path.name.replace(".batch.json", ".verdict.json"))
    batch = json.loads(batch_path.read_text())
    command = ["node", str(COMPANION), "task"]
    if effort:
        command += ["--effort", effort]
    if model:
        command += ["--model", model]
    command.append(RULES + json.dumps(batch, ensure_ascii=False, indent=1))
    run = subprocess.run(command, capture_output=True, text=True, timeout=1800)
    text = run.stdout
    start, end = text.find("["), text.rfind("]")
    try:
        answers = json.loads(text[start:end + 1])
        expected = [block["id"] for block in batch["blocks"]]
        if [item["id"] for item in answers] != expected:
            raise ValueError("ids do not match the batch")
        if any(item.get("verdict") not in {"ok", "issue"} for item in answers):
            raise ValueError("bad verdict value")
    except (ValueError, KeyError, TypeError) as error:
        (batch_path.with_suffix(".codex-error.txt")).write_text(text + "\n---\n" + run.stderr[-4000:])
        return batch_path.name, "error: %s" % error
    verdict_path.write_text(json.dumps(answers, ensure_ascii=False, indent=1) + "\n")
    counts = {verdict: sum(item["verdict"] == verdict for item in answers) for verdict in ("ok", "issue")}
    return batch_path.name, counts


def main():
    cli = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    cli.add_argument("batch_dir", type=Path)
    cli.add_argument("--jobs", type=int, default=1)
    cli.add_argument("--effort", choices=["low", "medium", "high", "xhigh"])
    cli.add_argument("--model", help="codex model, e.g. gpt-6-luna (default: the codex CLI default)")
    args = cli.parse_args()
    todo = [path for path in sorted(args.batch_dir.glob("*.batch.json"))
            if not path.with_name(path.name.replace(".batch.json", ".verdict.json")).exists()]
    print("batches to review:", len(todo), flush=True)
    with ThreadPoolExecutor(args.jobs) as pool:
        for name, result in pool.map(lambda path: review(path, args.effort, args.model), todo):
            print(name, result, flush=True)


if __name__ == "__main__":
    main()
