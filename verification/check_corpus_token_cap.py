# SPDX-License-Identifier: AGPL-3.0-only
"""Offline check for the short corpus with the pinned Qwen3-4B-Instruct-2507 tokenizer."""
import argparse
import hashlib
import json
from pathlib import Path

from tokenizers import Tokenizer

ROOT = Path(__file__).resolve().parents[1]
TOKENIZER_SHA256 = "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tokenizer", type=Path, help="local tokenizer.json at revision cdbee75f17c01a7cc42f958dc650907174af0554")
    parser.add_argument("--corpus", type=Path, default=ROOT / "fidelity_corpus.json")
    args = parser.parse_args()
    tokenizer_bytes = args.tokenizer.read_bytes()
    if hashlib.sha256(tokenizer_bytes).hexdigest() != TOKENIZER_SHA256:
        parser.error("unexpected tokenizer.json SHA-256")
    tokenizer = Tokenizer.from_str(tokenizer_bytes.decode("utf-8"))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    chunks = json.loads(args.corpus.read_bytes())["short"]
    if not chunks:
        parser.error("empty short corpus")
    encodings = tokenizer.encode_batch([chunk["text"] for chunk in chunks], add_special_tokens=True)
    lengths = [len(encoding.ids) for encoding in encodings]
    above_cap = [chunk["id"] for chunk, length in zip(chunks, lengths) if length > 1024]
    print(f"{len(chunks)} short chunks, {min(lengths)} to {max(lengths)} tokens, {len(above_cap)} above 1024")
    if above_cap:
        raise SystemExit("Over cap: " + ", ".join(above_cap))


if __name__ == "__main__":
    main()
