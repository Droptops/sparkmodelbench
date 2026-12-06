# SPDX-License-Identifier: AGPL-3.0-only
"""Measure the configured needle requests offline with the pinned Qwen3-4B-Instruct-2507 tokenizer."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
from unittest.mock import patch

from jinja2.sandbox import ImmutableSandboxedEnvironment
from tokenizers import Tokenizer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import needles
from verification.check_corpus_token_cap import TOKENIZER_SHA256

CONFIG_SHA256 = "a62ff0a2472a0fa1b8eaabcb57c59b58afa42a22831dc141400b6e0cf2b65ce3"


def pinned_bytes(path, digest):
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError(f"Unexpected SHA-256 for {path.name}")
    return content


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="local tokenizer directory at revision cdbee75f17c01a7cc42f958dc650907174af0554")
    args = parser.parse_args()
    tokenizer = Tokenizer.from_str(pinned_bytes(args.snapshot / "tokenizer.json", TOKENIZER_SHA256).decode("utf-8"))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    config = json.loads(pinned_bytes(args.snapshot / "tokenizer_config.json", CONFIG_SHA256))
    template = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True).from_string(config["chat_template"])
    settings = json.loads((ROOT / "protocol.json").read_bytes())["needles"]
    reserve = settings["max_tokens"]

    for spec in settings["depths"]:
        depth = spec["depth"]
        limit = depth + reserve
        counts = []

        def capture(request, timeout):
            body = json.loads(request.data)
            messages = body["messages"]
            assert [m["role"] for m in messages] == ["user"] and body["max_tokens"] == reserve
            rendered = template.render(messages=messages, tools=None, add_generation_prompt=True)
            plain = len(tokenizer.encode(messages[0]["content"], add_special_tokens=False).ids)
            chat = len(tokenizer.encode(rendered, add_special_tokens=False).ids)
            counts.append((plain, chat))
            return io.BytesIO(b'{"choices":[{"message":{"content":""},"finish_reason":"stop"}]}')

        with patch.object(needles.urllib.request, "urlopen", side_effect=capture):
            needles.run_needles("http://fixture", "fixture", "", limit, "low", dict(settings, depths=[spec]))
        assert len(counts) == settings["tables_per_depth"] * settings["queries_per_table"]
        plain, chat = zip(*counts)
        print(f"depth={depth} limit={limit} reserve={reserve} "
              f"content={min(plain)}..{max(plain)} chat={min(chat)}..{max(chat)} "
              f"chat_over_budget={sum(n + reserve > limit for n in chat)}/{len(chat)}")


if __name__ == "__main__":
    main()
