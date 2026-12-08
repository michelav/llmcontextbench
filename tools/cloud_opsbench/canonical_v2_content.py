"""Build v2 public files after the pinned Suite conversion/verification."""
import json


def upgrade_content(public, case, system_config):
    """Retain original logs and only allowlisted diagnostic cache captures.

    system_config is pinned public tool configuration selected by the public
    namespace, never by fault category or oracle.
    """
    info = json.loads(public['case.json'])
    namespace = info['namespace']
    systems = [(name, config) for name, config in system_config.items()
               if config['default_namespace'] == namespace]
    if len(systems) != 1:
        raise ValueError(f'Unknown public namespace: {namespace}')
    system, config = systems[0]
    raw_text = (case / 'raw_data/logs.json').read_bytes().decode('utf-8')
    raw = json.loads(raw_text)
    if not isinstance(raw, dict):
        raise ValueError('Native logs must map sources to values')
    cache = json.loads((case / 'tool_cache.json').read_bytes())
    result = {path: text for path, text in public.items()
              if path != 'logs.jsonl' and not path.startswith('untimed_logs/')}
    result['logs.raw.json'] = raw_text
    result['error-logs.json'] = json.dumps(
        {key: value for key, value in cache.items() if key.startswith('GetErrorLogs:')}, ensure_ascii=False)
    result['cluster-configuration.json'] = json.dumps(
        {key: cache[key] for key in ('GetClusterConfiguration:{}', 'GetClusterConfiguration') if key in cache},
        ensure_ascii=False)
    result['diagnostic-contract.json'] = json.dumps({
        'version': 2, 'namespace': namespace, 'system': system,
        'logServices': sorted(config['log_services']),
    }, ensure_ascii=False)
    info['logs'] = {'path': 'logs.raw.json', 'representation': 'native-source-values',
                    'sources': list(raw), 'ordering': 'original per-source sequence'}
    result['case.json'] = json.dumps(info, ensure_ascii=False, indent=2) + '\n'
    return result


def implementation_hashes():
    from pathlib import Path
    from ctxbench.core.fingerprint import file_digest
    repo = Path(__file__).resolve().parents[2]
    paths = [*sorted((repo / 'src/ctxbench/adapters/cloud_opsbench').glob('*.py')),
             Path(__file__).resolve(), repo / 'tools/cloud_opsbench/build_canonical_dataset.py',
             repo / 'tools/cloud_opsbench/verify_canonical_v2.py']
    return {p.relative_to(repo).as_posix(): file_digest(p) for p in paths}


def require_pilot_report(path, revision):
    from pathlib import Path
    from ctxbench.core.fingerprint import tree_digest
    report = json.loads(Path(path).read_text())
    if (report.get('reportSchema') != 2 or report.get('status') != 'passed' or
            report.get('revision') != revision or report.get('incidents') != 2 or
            set(report.get('namespaces', [])) != {'boutique', 'train-ticket'} or
            report.get('implementationHashes') != implementation_hashes()):
        raise ValueError('Pilot report is incomplete or stale; rerun the v2 verifier')
    for role in ('source', 'canonical'):
        if tree_digest(Path(report[role]['root'])) != report[role]['digest']:
            raise ValueError(f'Pilot {role} changed after verification')
