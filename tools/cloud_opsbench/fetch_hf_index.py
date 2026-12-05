#!/usr/bin/env python3
"""Download only the hash-pinned administrative HF files into an immutable cache."""
import argparse
import json
from pathlib import Path
import tempfile
import urllib.request

from build_dataset import HERE
from reconcile_inventory import load_hf


def fetch(output: Path) -> None:
    output = output.resolve()
    if output.exists():
        load_hf(output)
        return
    pin = json.loads((HERE / 'hf-source.json').read_text())
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.hf-index-') as temporary:
        staging = Path(temporary) / 'index'
        staging.mkdir()
        for name in pin['files']:
            url = f"https://huggingface.co/datasets/{pin['repository']}/resolve/{pin['revision']}/{name}"
            with urllib.request.urlopen(url, timeout=60) as response:
                (staging / name).write_bytes(response.read())
        load_hf(staging)
        staging.rename(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    fetch(parser.parse_args().output)
