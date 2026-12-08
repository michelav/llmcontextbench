#!/usr/bin/env python3
"""Audit native public evidence against bounded, reproducible tool calls offline."""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile

from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.adapters.cloud_opsbench.package import TASK_ID
from ctxbench.core.fingerprint import digest, file_digest, tree_digest


def leaves(value, pointer=""):
    """Typed leaves with RFC 6901 pointers; retain empty containers."""
    if isinstance(value, dict) and value:
        for key, child in value.items():
            part = str(key).replace("~", "~0").replace("/", "~1")
            yield from leaves(child, pointer + "/" + part)
    elif isinstance(value, list) and value:
        for index, child in enumerate(value):
            yield from leaves(child, f"{pointer}/{index}")
    else:
        yield pointer, value


def public_index(public):
    index = defaultdict(list)
    def visit(value, pointer):
        index[digest(value)].append(pointer)
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, pointer + "/" + str(key).replace("~", "~0").replace("/", "~1"))
        elif isinstance(value, list):
            for i, child in enumerate(value):
                visit(child, f"{pointer}/{i}")
    visit(public, "")
    return index


def decode_observation(text):
    # Preserve the original text separately. Official ToolExecutor uses str().
    for parser in (json.loads, ast.literal_eval):
        try:
            value = parser(text)
            if isinstance(value, (dict, list)):
                return value
        except (ValueError, SyntaxError, TypeError):
            pass
    return text


def log_projection(logs, service, limit=50):
    output, selected, total = [], [], 0
    for key, header in ((service, f"From {service} logs:"),
                        (service + ".previous", "From previous container logs:"),
                        (service + ".istio-proxy", "From istio-proxy logs:")):
        raw = logs.get(key)
        if raw in (None, "", []):
            rows = []
        elif isinstance(raw, list):
            rows = [str(x) for x in raw if str(x).strip()]
        elif isinstance(raw, str):
            rows = [x for x in raw.splitlines() if x.strip()]
        else:
            rows = [str(raw)]
        total += len(rows)
        if rows:
            if output:
                output.append("")
            output.extend([header, *rows[-limit:]])
            selected.append({"sourceKey": key, "normalizedRecordCount": len(rows),
                             "selectedRecordCount": len(rows[-limit:])})
    return output, selected, total


def cache_calls(cache, catalog, limit):
    groups = defaultdict(list)
    for key in sorted(cache):
        name, _, encoded = key.partition(":")
        if name not in catalog:
            continue
        try:
            args = json.loads(encoded or "{}")
        except ValueError:
            continue
        if isinstance(args, dict):
            groups[name].append((args, key))
    calls = []
    for name, rows in sorted(groups.items()):
        if name in {"GetRecentLogs", "GetAlerts", "GetSourceCode", "ListCodeFiles"}:
            continue
        for args, key in rows[:limit]:
            calls.append({"name": name, "arguments": args, "argumentSource": "private_cache_index",
                          "cacheKey": key, "cacheEntryPresent": True})
    return calls, {name: len(rows) for name, rows in groups.items()}


def generate_calls(public, namespace, cache, catalog, limit):
    calls, inventory = cache_calls(cache, catalog, limit)
    calls.append({"name": "GetAlerts", "arguments": {}, "argumentSource": "public_catalog",
                  "cacheEmpty": 'GetAlerts:{}' in cache and cache['GetAlerts:{}'] in ('', None, [], {})})
    logs = public.get("raw_data", {}).get("logs.json", {})
    services = sorted({key.removesuffix(".previous").removesuffix(".istio-proxy") for key in logs})
    for service in services[:limit]:
        calls.append({"name": "GetRecentLogs", "arguments": {"namespace": namespace, "service_name": service},
                      "argumentSource": "public_logs_key"})
    # A known cached connectivity call supplies schema-valid service/namespace.
    # Vary its port until a genuinely absent key is obtained.
    connectivity = next((c for c in calls if c['name'] == 'CheckServiceConnectivity'), None)
    if connectivity:
        args = dict(connectivity['arguments'])
        for port in range(1, 65536):
            args['port'] = port
            key = 'CheckServiceConnectivity:' + json.dumps({
                'namespace': args['namespace'], 'service_name': args['service_name'], 'port': port}, separators=(',', ':'))
            if key not in cache:
                calls.append({'name': 'CheckServiceConnectivity', 'arguments': dict(args),
                              'argumentSource': 'private_cache_service_and_synthetic_missing_port',
                              'cacheKey': key, 'cacheEntryPresent': False})
                break
    code_counts = {}
    if 'GetSourceCode' in catalog:
        for app, tree in sorted(public.get('code', {}).items()):
            files = list(leaves(tree))
            code_counts[app] = len(files)
            calls.append({'name': 'ListCodeFiles', 'arguments': {'app_name': app}, 'argumentSource': 'public_code_path'})
            for pointer, content in files[:limit]:
                path = pointer.lstrip('/').replace('~1', '/').replace('~0', '~')
                calls.append({'name': 'GetSourceCode', 'arguments': {'app_name': app, 'file_path': path},
                              'argumentSource': 'public_code_path', 'expectedPublicContent': content})
    # Exercise a no-argument operation even if it has no recorded cache entry.
    if 'GetClusterConfiguration' in catalog and not any(c['name'] == 'GetClusterConfiguration' for c in calls):
        calls.append({'name': 'GetClusterConfiguration', 'arguments': {}, 'argumentSource': 'public_catalog'})
    return calls, {'cacheEntriesByOperation': inventory, 'publicLogServices': len(services),
                   'selectedLogServices': min(limit, len(services)), 'publicCodeFilesByApp': code_counts}


def assess(call, observation, is_error, public, index):
    name, args = call['name'], call['arguments']
    value = decode_observation(observation)
    result = {'classification': 'indeterminate', 'facts': []}
    if is_error or observation.startswith(('Error:', ' Error:', 'Tool execution failed')):
        result['reason'] = 'Tool returned an error; no equivalence conclusion'
        return result
    if name == 'CheckServiceConnectivity' and call.get('cacheEntryPresent') is False:
        if observation == 'Connection failed':
            result.update(classification='backend_default', reason='Confirmed absent exact cache key')
        return result
    if name == 'GetRecentLogs':
        expected, sources, total = log_projection(public['raw_data']['logs.json'], args['service_name'])
        expected_text = str(expected) if expected else f"No recent logs found for {args['service_name']} in {args['namespace']} namespace."
        matches = observation == expected_text
        result.update(classification='derivable' if matches else 'indeterminate',
                      expectedObservation=expected_text, sources=sources,
                      examinedLogRecords=total,
                      retrievedLogRecords=sum(s['selectedRecordCount'] for s in sources) if matches else None)
        return result
    if name == 'GetSourceCode':
        expected = call.get('expectedPublicContent')
        if expected is not None:
            classification = 'indeterminate'
            if observation == expected:
                classification = 'directly_present'
            elif observation == expected.replace('\r\n', '\n').replace('\r', '\n'):
                classification = 'derivable'
            result.update(classification=classification,
                          transformation='universal_newlines' if classification == 'derivable' else None,
                          expectedContentSha256=digest(expected))
            return result
    if name == 'GetAlerts':
        if call.get('cacheEmpty') and observation == 'No active metric anomalies detected at this time.':
            result.update(classification='backend_default', reason='Confirmed empty cache entry')
            return result
        expected = public.get('raw_data', {}).get('alert.json')
        expected_fields = dict(leaves(expected))
        if isinstance(value, dict):
            for pointer, field in leaves(value):
                present = pointer in expected_fields
                equal = present and type(field) is type(expected_fields[pointer]) and field == expected_fields[pointer]
                result['facts'].append({'pointer': pointer, 'value': field,
                    'classification': 'directly_present' if equal else 'indeterminate',
                    'samePointerPresent': present, 'publicValue': expected_fields.get(pointer)})
            if value == expected:
                result['classification'] = 'directly_present'
        return result
    matches = index.get(digest(value), [])
    if matches:
        result.update(classification='directly_present', publicPointers=matches,
                      reason='Exact typed whole-value match; semantic role requires inspection')
    return result


def audit(root, upstream, output, limit=3):
    root, output = root.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(root):
        raise ValueError('Use a new output directory outside the dataset')
    package = CloudOpsBenchDatasetAdapter(root, upstream_root=upstream)
    manifest = json.loads((root / 'cloudopsbench.manifest.json').read_text())
    selected_operations = json.loads((Path(__file__).parent / 'examples/adaptive-local.json').read_text())['surfaces']['diagnostic']['operations']
    output.parent.mkdir(parents=True, exist_ok=True)
    counts, affected = Counter(), defaultdict(set)
    coverage = []
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.audit-') as temporary:
        staging = Path(temporary) / 'audit'
        staging.mkdir()
        with (staging / 'findings.jsonl').open('w') as stream:
            for number, item in enumerate(manifest['instances'], 1):
                identifier = item['instanceId']
                public = package.get_context(identifier, TASK_ID).content
                index = public_index(public)
                case = package._case(identifier, TASK_ID)
                cache = json.loads((case / 'tool_cache.json').read_text())
                namespace = package.get_task_instance(identifier, TASK_ID)['parameters']['namespace']
                service = package.tool_provider(instance_id=identifier)
                try:
                    specs = service.list_tools()
                    catalog = {s.name: s.input_schema for s in specs}
                    calls, denominators = generate_calls(public, namespace, cache, catalog, limit)
                    tested = set()
                    reverse = Counter()
                    for call in calls:
                        with redirect_stdout(io.StringIO()):
                            returned = service.call_tool(call['name'], call['arguments'])
                        assessment = assess(call, returned.content, returned.is_error, public, index)
                        name = call['name']
                        tested.add(name)
                        counts[(item['caseKey'].split('/')[0], name, assessment['classification'])] += 1
                        affected[(name, assessment['classification'])].add(identifier)
                        if name == 'GetRecentLogs':
                            reverse['examinedLogRecords'] += assessment.get('examinedLogRecords', 0)
                            reverse['retrievedLogRecords'] += assessment.get('retrievedLogRecords') or 0
                        if name == 'GetSourceCode':
                            reverse['examinedCodeFiles'] += 1
                            reverse['retrievedCodeFiles'] += assessment['classification'] in {'directly_present', 'derivable'}
                        record = {key: val for key, val in call.items() if key != 'expectedPublicContent'}
                        record.update(instanceId=identifier, system=item['caseKey'].split('/')[0],
                                      observation=returned.content, isError=returned.is_error,
                                      inAdaptiveExample=name in selected_operations, **assessment)
                        stream.write(json.dumps(record, ensure_ascii=False) + '\n')
                    coverage.append({'instanceId': identifier, 'catalog': catalog,
                                     'testedOperations': sorted(tested), 'untestedOperations': sorted(set(catalog) - tested),
                                     **denominators, 'reverseCoverage': dict(reverse)})
                finally:
                    service.close()
                if number % 50 == 0 or number == len(manifest['instances']):
                    print(f'Audited {number}/{len(manifest["instances"])} incidents', flush=True)
        summary = {'schemaVersion': 1, 'datasetVersion': manifest['datasetVersion'],
                   'datasetDigest': tree_digest(root), 'upstreamRevision': manifest['upstream']['revision'],
                   'auditorSha256': file_digest(Path(__file__)), 'incidentCount': len(coverage),
                   'sampleLimit': limit, 'sampling': 'sorted cache keys per operation; sorted public services and files per app',
                   'limits': ['Bounded arguments; no exhaustive semantic equivalence claim',
                              'Unmatched values remain indeterminate',
                              'Reverse log counts cover selected services; code counts cover selected files',
                              'Generic whole-value matches establish textual availability only',
                              'Cache-derived arguments do not establish model discoverability',
                              'GetRecentLogs public schema fixes limit at 50; lines=5/20 is not exposed'],
                   'counts': [{'system': s, 'operation': op, 'classification': cl, 'calls': n}
                              for (s, op, cl), n in sorted(counts.items())],
                   'affectedIncidents': [{'operation': op, 'classification': cl, 'count': len(ids)}
                                        for (op, cl), ids in sorted(affected.items())]}
        (staging / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
        (staging / 'coverage.json').write_text(json.dumps(coverage, indent=2) + '\n')
        staging.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset-root', type=Path, required=True)
    parser.add_argument('--upstream-root', type=Path, default=os.environ.get('CLOUD_OPSBENCH_UPSTREAM'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--sample-limit', type=int, default=3)
    args = parser.parse_args()
    if args.upstream_root is None or args.sample_limit < 1:
        parser.error('Provide upstream root and positive sample limit')
    audit(args.dataset_root, args.upstream_root, args.output, args.sample_limit)


if __name__ == '__main__':
    main()
