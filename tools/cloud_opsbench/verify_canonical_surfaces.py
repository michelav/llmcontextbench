#!/usr/bin/env python3
"""Offline canonical coverage: exhaustive evidence reads and bounded diagnostic checks."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import subprocess

from jsonschema import Draft202012Validator
from ctxbench.adapters.cloud_opsbench.canonical import CanonicalToolService, load_content
from ctxbench.adapters.cloud_opsbench.diagnostic import DIAGNOSTIC_OPERATIONS
from ctxbench.core.fingerprint import file_digest, tree_digest


def verify(root, output, sample_limit=3):
    root, output = root.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(root) or sample_limit < 1:
        raise ValueError('Use a fresh output outside the release and a positive sample limit')
    output.mkdir(parents=True)
    totals = Counter()
    families = defaultdict(Counter)
    manifest = json.loads((root / 'cloudopsbench.manifest.json').read_text())
    if manifest.get('evidenceMode') != 'suite-canonical-v1':
        raise ValueError('Expected canonical release')
    catalogs = {}
    with (output / 'incidents.jsonl').open('w') as report:
        for number, item in enumerate(manifest['instances'], 1):
            identifier = item['instanceId']
            content = load_content(root, identifier)
            service = CanonicalToolService(content)
            catalog = {s.name: s.input_schema for s in service.list_tools()}
            catalogs.update(catalog)
            counts = Counter()
            coverage = {}
            def call(name, args):
                result = service.call_tool(name, args)
                if result.is_error:
                    raise AssertionError((identifier, name, args, result.content))
                counts[name] += 1
                return json.loads(result.content)
            listed, offset = [], 0
            while True:
                page = call('ListEvidence', {'offset': offset})
                listed.extend(page['paths'])
                if page['nextOffset'] is None:
                    break
                offset = page['nextOffset']
            assert listed == sorted(content)
            for path in listed:
                parts, offset = [], 0
                while True:
                    page = call('ReadEvidence', {'path': path, 'offset': offset})
                    parts.append(page['text'])
                    if page['nextOffset'] is None:
                        break
                    offset = page['nextOffset']
                assert ''.join(parts) == content[path]
                family = path.split('/')[0]
                families[family]['files'] += 1
                families[family]['characters'] += len(content[path])
                families[family]['evidence_verified_files'] += 1
            assert call('GetAlerts', {})['alerts'] == json.loads(content['alerts.json'])
            coverage['alerts'] = {'population': 1, 'verified': 1}
            # Query every captured probe/unit, independently comparing raw records.
            for path, operation, mapping in [
                ('probes.json', 'CheckServiceConnectivity', {'namespace': 'namespace', 'service_name': 'service_name', 'port': 'port'}),
                ('units.json', 'CheckNodeServiceStatus', {'node_name': 'node', 'service_name': 'unit'}),
            ]:
                rows = json.loads(content[path])
                for row in rows:
                    actual = call(operation, {k: row[v] for k, v in mapping.items()})
                    assert row in actual['records']
                coverage[path] = {'population': len(rows), 'verified': len(rows)}
            missing = call('CheckServiceConnectivity', {'namespace': '__absent__', 'service_name': '__absent__', 'port': 1})
            assert missing['status'] == 'not_captured'
            rows = json.loads(content['manifests.json'])
            apps = sorted({json.loads(r['evidence'].split(':', 1)[1])['app_name'] for r in rows})
            found = set()
            for app in apps:
                result = call('GetAppYAML', {'app_name': app})
                expected = [r for r in rows if json.loads(r['evidence'].split(':', 1)[1])['app_name'] == app]
                assert result['manifests'] == [{**r, 'text': content[r['path']]} for r in expected]
                found.update(r['path'] for r in expected)
            coverage['manifests'] = {'population': sum(p.startswith('manifests/') for p in content), 'verified': len(found)}
            edges = json.loads(content['topology.json'])['edges']
            for name in sorted({r[k] for r in edges for k in ('caller', 'callee')}):
                assert call('GetServiceDependencies', {'service_name': name})['edges'] == [r for r in edges if name in (r['caller'], r['callee'])]
            coverage['topology_edges'] = {'population': len(edges), 'verified': len(edges)}
            code = [p for p in content if p.startswith('code/')]
            for app in sorted({p.split('/')[1] for p in code}):
                prefix = f'code/{app}/'
                expected = sorted(p[len(prefix):] for p in code if p.startswith(prefix))
                assert call('ListCodeFiles', {'app_name': app})['files'] == expected
                for path in expected:
                    assert call('GetSourceCode', {'app_name': app, 'file_path': path})['text'] == content[prefix + path]
            coverage['code'] = {'population': len(code), 'verified': len(code)}
            # All recorded Kubernetes tuples are counted; only a bounded sorted
            # sample per verb is executed. Invalid/unrepresentable views remain explicit.
            records = json.loads(content['kubernetes.json'])
            candidates = defaultdict(list)
            for key, record in sorted(records.items()):
                verb, kind, ns, name, view, labels, selector = json.loads(key)
                operation = 'GetResources' if verb == 'get' else 'DescribeResource'
                args = {'resource_type': kind, 'namespace': ns}
                if name:
                    args['name'] = name
                if verb == 'get':
                    args.update(output_wide=view == 'wide', output_yaml=view == 'yaml', show_labels=labels)
                    if selector:
                        args['label_selector'] = selector
                if verb not in ('get', 'describe') or view not in ('table', 'wide', 'yaml') or (labels and view in ('wide', 'yaml')) or (view == 'yaml' and selector):
                    continue
                if not Draft202012Validator(catalog[operation]).is_valid(args):
                    continue
                candidates[(operation, view)].append((args, record))
            verified = 0
            for (operation, view), queries in candidates.items():
                for args, record in queries[:sample_limit]:
                    assert call(operation, args)['stdout'] == record['stdout']
                    verified += 1
            representable = sum(map(len, candidates.values()))
            coverage['kubernetes_records'] = {'population': len(records), 'representable_derived': representable,
                'verified_sample': verified, 'unverified': len(records) - verified}
            # Independent full stream grouping for the approved projection.
            timed = defaultdict(list)
            for line in content['logs.jsonl'].splitlines():
                source, stamp, text = json.loads(line)
                timed[source].append({'timestamp_ns': stamp, 'text': text})
            untimed = {p[len('untimed_logs/'):-4]: value.splitlines() for p, value in content.items() if p.startswith('untimed_logs/') and p.endswith('.log')}
            sources = set(timed) | set(untimed)
            services = sorted({s.removesuffix('.previous').removesuffix('.istio-proxy') for s in sources})
            namespace = json.loads(content['case.json'])['namespace']
            reached = set()
            for name in services:
                actual = call('GetRecentLogs', {'namespace': namespace, 'service_name': name})
                expected = []
                for source in (name, name + '.previous', name + '.istio-proxy'):
                    if source in sources:
                        expected.append({'source': source, 'timestamped': timed.get(source, [])[-50:], 'untimed': untimed.get(source, [])[-50:]})
                        reached.add(source)
                assert actual['logs'] == expected
            coverage['timestamped_logs'] = {'population': sum(map(len, timed.values())), 'verified_projection_records': sum(min(50, len(timed[s])) for s in reached)}
            coverage['untimed_log_lines'] = {'population': sum(map(len, untimed.values())), 'verified_projection_records': sum(min(50, len(untimed.get(s, []))) for s in reached)}
            totals.update({'incidents': 1, 'evidence_files': len(content), 'calls': sum(counts.values())})
            for family, metrics in coverage.items():
                families[family].update(metrics)
            report.write(json.dumps({'instanceId': identifier, 'canonicalSha256': file_digest(root / 'canonical' / f'{identifier}.json'),
                'catalog': list(catalog), 'calls': counts, 'coverage': coverage}) + '\n')
            service.close()
            if number % 50 == 0 or number == len(manifest['instances']):
                print(f'Verified {number}/{len(manifest["instances"])}', flush=True)
    summary = {'status': 'passed', 'provenance': 'derived deterministic verification', 'population': totals,
        'datasetVersion': manifest['datasetVersion'], 'datasetDigest': tree_digest(root),
        'upstreamRevision': manifest['upstream']['revision'],
        'repositoryRevision': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
        'sourceHashes': {str(p): file_digest(p) for p in [Path(__file__), Path('src/ctxbench/adapters/cloud_opsbench/canonical.py'), Path('src/ctxbench/adapters/cloud_opsbench/diagnostic.py')]},
        'parameters': {'kubernetesSamplesPerOperationAndViewPerIncident': sample_limit, 'logLimitPerSourceAndTimeClass': 50},
        'surfaces': {'diagnostic': list(DIAGNOSTIC_OPERATIONS), 'evidence': ['ListEvidence', 'ReadEvidence']},
        'catalog': catalogs, 'families': dict(families),
        'limits': ['Kubernetes content checks sampled; representable count is derived, not exhaustive invocation coverage',
                   'Log projection is truncated and cannot reconstruct native ordering or removed prefixes',
                   'Cluster configuration and grouped error summaries are unavailable',
                   'case metadata and metric files have no diagnostic operation; evidence retrieves all files',
                   'Code operations are an optional incident-specific extension; mixed diagnostic surface excludes them',
                   'This verifier checks local content; separate SDK tests establish bounded transport parity, not provider networking']}
    (output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(totals))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--sample-limit', type=int, default=3)
    args = parser.parse_args()
    verify(args.dataset_root, args.output, args.sample_limit)
