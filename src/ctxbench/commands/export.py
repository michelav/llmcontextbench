from __future__ import annotations

from pathlib import Path

from ctxbench.api.workflows import registry
from ctxbench.phases.export import run_export


def _prepare(root: Path):
    return registry.for_run(root).prepare_responses(root)


def export_command(evals: str | None = None, **options) -> int:
    if options.pop('scorer_comparison', False):
        from ctxbench.metrics.comparison import write_comparison
        source = Path(evals or 'evals.jsonl').resolve()
        root = source if source.is_dir() else source.parent
        selector = options.get('selector')
        if options.get('by') or options.get('run_id') or (selector and any(vars(selector).values())):
            raise ValueError('Scorer comparison uses the complete workload; selectors are unsupported.')
        _prepare(root)
        write_comparison([root], options.get('output') or root / 'scorer-export')
        return 0
    return run_export(evals, prepare=_prepare, **options)
