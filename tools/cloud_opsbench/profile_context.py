#!/usr/bin/env python3
"""Measure public raw blocks offline; optional local tiktoken, never downloads models."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics


def profile(root: Path, output: Path, encoding: str | None) -> None:
    tokenizer = None
    if encoding:
        import tiktoken
        tokenizer = tiktoken.get_encoding(encoding)
    instances = json.loads((root / 'provenance/instances.json').read_text())
    output.mkdir(parents=True, exist_ok=True)
    groups = {}
    with (output / 'sizes.jsonl').open('w') as stream:
        for instance in instances:
            identifier = instance['instanceId']
            blocks = json.loads((root / 'context' / identifier / 'blocks.json').read_text())['evidence']
            # This is the dataset payload, not the provider's complete chat prompt.
            rendered = '\n\n'.join(block['content'] for block in blocks)
            sizes = {}
            for item in instance['publicFiles']:
                family = item['path'].split('/')[0]
                sizes[family] = sizes.get(family, 0) + item['bytes']
            row = {'instanceId': identifier, 'system': instance['system'], 'familyBytes': sizes,
                   'toolCacheBytes': instance['toolCacheBytes'], 'blockCount': len(blocks),
                   'payloadBytes': len(rendered.encode()), 'payloadSha256': hashlib.sha256(rendered.encode()).hexdigest(),
                   'payloadTokens': len(tokenizer.encode(rendered, disallowed_special=())) if tokenizer else None,
                   'tokenizer': encoding, 'tokenProvenance': 'derived' if tokenizer else 'unavailable',
                   'promptTokens': None, 'feasibility': 'unknown'}
            stream.write(json.dumps(row) + '\n')
            groups.setdefault(instance['system'], []).append(row['payloadBytes'])
    summary = {}
    for system, sizes in groups.items():
        sizes.sort()
        summary[system] = {'count': len(sizes), 'medianPayloadBytes': statistics.median(sizes),
                           'maxPayloadBytes': max(sizes)}
    (output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--encoding', help='Optional installed/cached tiktoken encoding; counts payload only')
    args = parser.parse_args()
    profile(args.dataset_root, args.output, args.encoding)
