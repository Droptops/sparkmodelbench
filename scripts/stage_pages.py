# SPDX-License-Identifier: AGPL-3.0-only
"""Stage a new Pages directory from the compiled static site."""
import argparse
import json
from pathlib import Path
import re
import shutil
import tempfile


SITE = Path(__file__).resolve().parents[1] / "site"
FETCH = b'fetch("data/leaderboard.json", { cache: "no-cache" })'
STAGED_FETCH = b'''fetch("data/leaderboard.compact.json", { cache: "no-cache" }).then(response =>
      response.status === 404 || response.status === 410
        ? fetch("data/leaderboard.json", { cache: "no-cache" })
        : response)'''
JSON_TOKENS = re.compile(rb'("(?:[^"\\]|\\.)*")|[ \t\r\n]+')


def compact_json(data):
    def reject_constant(token):
        raise ValueError(f"Invalid JSON literal {token}")

    json.loads(data.decode("utf-8"), parse_constant=reject_constant)
    # Match complete strings first, preserving every escape and number spelling.
    return JSON_TOKENS.sub(lambda match: match[1] or b"", data)


def stage_pages(site, destination):
    site, destination = site.resolve(), destination.resolve()
    if destination.is_relative_to(site):
        raise ValueError("Stage the Pages artifact outside the source site")
    if destination.exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        staged = Path(temporary) / "site"
        shutil.copytree(site, staged)
        data = staged / "data"
        compact = compact_json((data / "leaderboard.json").read_bytes())
        (data / "leaderboard.compact.json").write_bytes(compact)
        index = staged / "index.html"
        html = index.read_bytes()
        if html.count(FETCH) != 1:
            raise ValueError("Expected one early leaderboard fetch in index.html")
        index.write_bytes(html.replace(FETCH, STAGED_FETCH))
        staged.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--site", type=Path, default=SITE)
    args = parser.parse_args()
    stage_pages(args.site, args.destination)
