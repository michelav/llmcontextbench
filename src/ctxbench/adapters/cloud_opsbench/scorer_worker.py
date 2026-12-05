"""Run the verified official evaluator in a disposable interpreter."""
import json
from pathlib import Path
import runpy
import subprocess
import sys

REVISION = '0a9faaa95371e5272c936908010bf257e455d776'


def main():
    request = json.load(sys.stdin)
    root = Path(request['upstream']).resolve()
    revision = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    if revision != REVISION:
        raise ValueError('Cloud-OpsBench evaluator revision differs from approved pin')
    base = 'agents/cloudops_agent/'
    paths = [base + 'evaluation.py']
    paths.extend(subprocess.check_output([
        'git', '-C', str(root), 'ls-tree', '-r', '--name-only', REVISION,
        base + 'evaluation_utils'], text=True).splitlines())
    for relative in paths:
        if relative.endswith('.py'):
            committed = subprocess.check_output(['git', '-C', str(root), 'show', f'{REVISION}:{relative}'])
            if (root / relative).read_bytes() != committed:
                raise ValueError(f'Modified upstream evaluator module: {relative}')
    evaluator = runpy.run_path(str(root / base / 'evaluation.py'))
    payload, source = evaluator['extract_final_answer_payload']({'final_answer': request['response']})
    try:
        metrics = evaluator['prediction_scores'](payload['top_3_predictions'] if payload else [], request['oracle'])
        result = {'metrics': metrics, 'parseSource': source}
    except (AttributeError, TypeError, ValueError) as exc:
        result = {'metrics': None, 'error': f'{type(exc).__name__}: {exc}', 'parseSource': source}
    print(json.dumps(result))


if __name__ == '__main__':
    main()
