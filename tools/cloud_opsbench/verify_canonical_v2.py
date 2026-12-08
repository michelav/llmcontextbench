#!/usr/bin/env python3
"""Exhaustive captured-query checks for the three v2 operations, without providers."""
import argparse
from collections import Counter
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path

from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.adapters.cloud_opsbench.upstream import REVISION, load_upstream
from ctxbench.core.fingerprint import file_digest, tree_digest

if __package__:
    from .canonical_v2_content import implementation_hashes
else:
    from canonical_v2_content import implementation_hashes


def check(condition, message):
    if not condition:
        raise ValueError(message)


def compare_results(expected, actual, label):
    """No parsing, substring matching or sorting: compare the actual observations."""
    check((expected.is_error, expected.content) == (actual.is_error, actual.content),
          f'{label}: native/canonical observation differs '
          f'(native sha256={hashlib.sha256(expected.content.encode()).hexdigest()}, '
          f'canonical sha256={hashlib.sha256(actual.content.encode()).hexdigest()})')


def verify_evidence(service, content):
    paths, offset = [], 0
    while True:
        result = service.call_tool('ListEvidence', {'offset': offset})
        check(not result.is_error, 'Evidence listing failed')
        page = json.loads(result.content)
        paths.extend(page['paths'])
        if page['nextOffset'] is None:
            break
        offset = page['nextOffset']
    check(paths == sorted(content), 'Evidence listing differs from inline')
    for path in paths:
        chunks, offset = [], 0
        while True:
            result = service.call_tool('ReadEvidence', {'path': path, 'offset': offset})
            check(not result.is_error, f'Evidence read failed: {path}')
            page = json.loads(result.content)
            chunks.append(page['text'])
            if page['nextOffset'] is None:
                break
            offset = page['nextOffset']
        check(''.join(chunks) == content[path], f'Evidence reconstruction differs: {path}')
    return len(paths)


def verify(source, canonical, upstream, output):
    source, canonical, upstream, output = [Path(p).resolve() for p in (source, canonical, upstream, output)]
    check(not output.exists(), 'Choose a fresh report path')
    check(not output.is_relative_to(source) and not output.is_relative_to(canonical), 'Report must be outside releases')
    upstream_tools, _ = load_upstream(upstream)
    native = CloudOpsBenchDatasetAdapter(source, upstream_root=upstream)
    v2 = CloudOpsBenchDatasetAdapter(canonical)
    check(native._manifest.get('evidenceMode') is None, 'Expected native source release')
    check(v2._manifest.get('evidenceMode') == 'suite-canonical-v2', 'Expected suite-canonical-v2')
    check(native._manifest['upstream']['revision'] == REVISION == v2._manifest['upstream']['revision'], 'Revision mismatch')
    ids = native.list_instance_ids()
    check(bool(ids) and ids == v2.list_instance_ids(), 'Incident populations differ or are empty')
    check(native._manifest['instances'] == v2._manifest['instances'], 'Opaque incident bindings differ')
    source_digest = tree_digest(source)
    provenance = json.loads((canonical / 'provenance/conversion.json').read_text())
    check(provenance['sourceDigest'] == source_digest, 'Source changed since conversion')
    output.parent.mkdir(parents=True, exist_ok=True)
    counts, rows, namespaces = Counter(), [], set()
    report = {'reportSchema': 2, 'status': 'running', 'revision': REVISION,
              'source': {'root': str(source), 'digest': source_digest},
              'canonical': {'root': str(canonical), 'digest': tree_digest(canonical)},
              'implementationHashes': implementation_hashes()}
    try:
        for number, identifier in enumerate(ids, 1):
            case = native._case(identifier, 'diagnose_root_cause')
            content = v2.get_context(identifier, 'diagnose_root_cause').content
            cache = json.loads((case / 'tool_cache.json').read_bytes())
            raw_text = (case / 'raw_data/logs.json').read_bytes().decode('utf-8')
            raw = json.loads(raw_text)
            namespace = native.get_task_instance(identifier, 'diagnose_root_cause')['parameters']['namespace']
            namespaces.add(namespace)
            config = next(config for config in upstream_tools.SYSTEM_CONFIG.values()
                          if config['default_namespace'] == namespace)
            check(content['logs.raw.json'] == raw_text, f'{identifier}: raw log bytes changed')
            check('logs.jsonl' not in content and not any(p.startswith('untimed_logs/') for p in content),
                  f'{identifier}: duplicate transformed logs')
            expected_errors = {k: v for k, v in cache.items() if k.startswith('GetErrorLogs:')}
            check(json.loads(content['error-logs.json']) == expected_errors, f'{identifier}: error captures differ')
            expected_cluster = {k: cache[k] for k in ('GetClusterConfiguration:{}', 'GetClusterConfiguration') if k in cache}
            check(json.loads(content['cluster-configuration.json']) == expected_cluster, f'{identifier}: cluster captures differ')
            services = set(config['log_services']) | {s.removesuffix('.previous').removesuffix('.istio-proxy') for s in raw}
            queries = [('GetRecentLogs', {'namespace': namespace, 'service_name': s}) for s in sorted(services)]
            error_args = {json.dumps(json.loads(k.split(':', 1)[1]), sort_keys=True) for k in expected_errors}
            error_args.update(json.dumps({'namespace': namespace, 'service_name': s}, sort_keys=True) for s in config['log_services'])
            queries += [('GetErrorLogs', json.loads(a)) for a in sorted(error_args)]
            queries.append(('GetClusterConfiguration', {}))
            service = sorted(config['log_services'])[0]
            for op in ('GetRecentLogs', 'GetErrorLogs'):
                queries.extend((op, args) for args in (
                    {'namespace': namespace, 'service_name': '__absent__'},
                    {'namespace': '__absent__', 'service_name': service},
                    {'namespace': namespace, 'service_name': ''},
                    {'namespace': '', 'service_name': service},
                ))
            native_service = native.tool_provider(instance_id=identifier)
            canonical_service = v2.tool_provider(instance_id=identifier)
            incident_counts = Counter()
            try:
                for name, args in queries:
                    with redirect_stdout(io.StringIO()):
                        expected = native_service.call_tool(name, args)
                    actual = canonical_service.call_tool(name, args)
                    compare_results(expected, actual, f'{identifier}/{name}/{args}')
                    incident_counts[name] += 1
                for name, args in [('GetRecentLogs', {}), ('GetErrorLogs', {'namespace': 1}),
                                   ('GetRecentLogs', {'namespace': namespace, 'service_name': service, 'lines': 1}),
                                   ('GetClusterConfiguration', {'unexpected': True})]:
                    check(canonical_service.call_tool(name, args).is_error, f'{name}: invalid args accepted')
                    incident_counts['strict_schema_checks'] += 1
                incident_counts['evidence_files'] = verify_evidence(canonical_service, content)
            finally:
                native_service.close()
                canonical_service.close()
            counts.update(incident_counts)
            rows.append({'instanceId': identifier, 'status': 'passed', 'counts': dict(incident_counts),
                         'rawLogSha256': hashlib.sha256(raw_text.encode()).hexdigest(),
                         'canonicalSha256': file_digest(canonical / 'canonical' / f'{identifier}.json')})
            print(f'Compared {number}/{len(ids)}', flush=True)
        check(report['implementationHashes'] == implementation_hashes(), 'Implementation changed during verification')
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        report.update(incidents=len(rows), population=len(ids), namespaces=sorted(namespaces), counts=dict(counts), results=rows,
                      provenance='derived deterministic verification',
                      limits=['Strict schema rejects malformed or extra arguments; native executor may filter/coerce them',
                              'Native observation equality is established for enumerated queries, not every possible argument',
                              'Other diagnostic operations and official trajectory metrics retain their documented limits',
                              'SDK/ASGI transport and runtime acceptance are covered by the separate pytest suite'])
        output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'status': report['status'], 'incidents': len(rows), 'counts': counts}))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'canonical', 'upstream', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    verify(args.source, args.canonical, args.upstream, args.output)
