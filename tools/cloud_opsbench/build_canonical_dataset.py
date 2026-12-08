#!/usr/bin/env python3
"""Build and verify a common evidence release from the pinned Suite converter."""
import argparse
from contextlib import redirect_stdout
import gzip
import importlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.adapters.cloud_opsbench.upstream import REVISION, load_upstream

if __package__:
    from .canonical_v2_content import upgrade_content, require_pilot_report
else:
    from canonical_v2_content import upgrade_content, require_pilot_report
from ctxbench.core.fingerprint import file_digest, tree_digest


def build(source, upstream, output, version, *, format_version=1, pilot_report=None):
    if format_version not in (1, 2):
        raise ValueError("Canonical format must be 1 or 2")
    source, upstream, output = source.resolve(), upstream.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(source):
        raise ValueError('Use a fresh output outside the source release')
    revision = subprocess.check_output(['git', '-C', str(upstream), 'rev-parse', 'HEAD'], text=True).strip()
    if revision != REVISION:
        raise ValueError('Wrong upstream revision')
    manifest = json.loads((source / 'cloudopsbench.manifest.json').read_text())
    if manifest.get('evidenceMode') or manifest['upstream']['revision'] != revision:
        raise ValueError('Expected native source at the pinned revision')
    system_config = None
    if format_version == 2:
        tools, _ = load_upstream(upstream)
        system_config = tools.SYSTEM_CONFIG
        if len(manifest['instances']) > 2:
            if pilot_report is None:
                raise ValueError('Full v2 build requires --pilot-report from a passed current pilot')
            require_pilot_report(pilot_report, revision)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.canonical-build-') as temporary:
        work = Path(temporary)
        modules = work / 'modules'
        modules.mkdir()
        hashes = {}
        for name in ('convert_case', 'tool_api', 'verify_cases'):
            path = f'suite/sources/cloudopsbench/{name}.py'
            (modules / f'{name}.py').write_bytes(subprocess.check_output(['git', '-C', str(upstream), 'show', f'{revision}:{path}']))
            hashes[path] = file_digest(modules / f'{name}.py')
        sys.path.insert(0, str(modules))
        try:
            converter = importlib.import_module('convert_case')
            verifier = importlib.import_module('verify_cases')
            staging = work / 'release'
            staging.mkdir()
            (staging / 'canonical').mkdir()
            manifest['datasetVersion'] = version
            manifest['evidenceMode'] = f'suite-canonical-v{format_version}'
            (staging / 'cloudopsbench.manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
            for name in ('tasks.json', 'tasks.instance.json', 'ctxbench.dataset.json'):
                data = json.loads((source / name).read_text())
                data['datasetVersion' if name == 'ctxbench.dataset.json' else 'version'] = version
                (staging / name).write_text(json.dumps(data, indent=2) + '\n')
            shutil.copy2(source / 'LICENSE.upstream', staging / 'LICENSE.upstream')
            reports = []
            for number, item in enumerate(manifest['instances'], 1):
                key, identifier = item['caseKey'], item['instanceId']
                case = source / 'benchmark' / key
                converted = work / 'converted'
                with redirect_stdout(io.StringIO()):
                    info = converter.convert(case, converted, key)
                    verifier.verify_fixture(converted, case, key)
                public = {}
                for path in sorted(converted.rglob('*')):
                    if not path.is_file():
                        continue
                    relative = path.relative_to(converted).as_posix()
                    if path.suffix == '.gz':
                        text = gzip.decompress(path.read_bytes()).decode('utf-8')
                        relative = relative.removesuffix('.gz')
                    else:
                        text = path.read_bytes().decode('utf-8')
                    public[relative] = text.replace(info['case_id'], identifier)
                # Suite omits the public alerts. Preserve them in the common corpus.
                public['alerts.json'] = (case / 'raw_data/alert.json').read_bytes().decode('utf-8')
                if format_version == 2:
                    public = upgrade_content(public, case, system_config)
                (staging / 'canonical' / f'{identifier}.json').write_text(json.dumps(public, ensure_ascii=False, sort_keys=True) + '\n')
                for family, filename in (('benchmark', 'metadata.json'), ('process-label', 'milestone.json')):
                    target = staging / family / key / filename
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source / family / key / filename, target)
                reports.append({'instanceId': identifier, 'verification': 'passed',
                                'unsupportedKubernetesCommands': info['unsupported_kubernetes_commands'],
                                'canonicalFiles': len(public)})
                shutil.rmtree(converted)
                if number % 25 == 0 or len(manifest['instances']) <= 2 or number == len(manifest['instances']):
                    print(f'Converted and verified {number}/{len(manifest["instances"])}', flush=True)
            package = CloudOpsBenchDatasetAdapter(staging)
            for identifier in package.list_instance_ids():
                content = package.get_context(identifier, 'diagnose_root_cause').content
                service = package.tool_provider(instance_id=identifier)
                try:
                    listed, offset = [], 0
                    while True:
                        page = json.loads(service.call_tool('ListEvidence', {'offset': offset}).content)
                        listed.extend(page['paths'])
                        if page['nextOffset'] is None:
                            break
                        offset = page['nextOffset']
                    if listed != sorted(content):
                        raise ValueError('Listing differs from inline')
                    for path in listed:
                        parts, offset = [], 0
                        while True:
                            page = json.loads(service.call_tool('ReadEvidence', {'path': path, 'offset': offset}).content)
                            parts.append(page['text'])
                            if page['nextOffset'] is None:
                                break
                            offset = page['nextOffset']
                        if ''.join(parts) != content[path]:
                            raise ValueError('Paged content differs from inline')
                finally:
                    service.close()
            provenance = staging / 'provenance'
            provenance.mkdir()
            (provenance / 'conversion.json').write_text(json.dumps({
                'formatVersion': format_version,
                **({'v2TransformerSha256': file_digest(Path(__file__).with_name('canonical_v2_content.py'))}
                   if format_version == 2 else {}),
                'sourceDigest': tree_digest(source), 'upstreamRevision': revision,
                'converterSources': hashes, 'builderSha256': file_digest(Path(__file__)),
                'adjustments': ['opaque case identity', 'gzip decoded for text access', 'public alerts retained'] + (['original log JSON retained without reordering; transformed log copies removed',
                    'allowlisted error/cluster captures retained; public tool contract retained'] if format_version == 2 else []),
                'equivalence': 'all canonical files reconstructed through local pagination',
                'limits': ['Suite conversion fidelity follows upstream verification; full native preservation is not claimed',
                           'Official process metrics require revalidation for this catalog'],
                'incidents': reports}, indent=2) + '\n')
            staging.rename(output)
        finally:
            sys.path.remove(str(modules))
            for name in ('convert_case', 'tool_api', 'verify_cases'):
                sys.modules.pop(name, None)
    print(f'Published {output}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--upstream', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--format-version', type=int, choices=(1, 2), default=1)
    parser.add_argument('--pilot-report', type=Path, help='Required for v2 releases with more than two incidents')
    args = parser.parse_args()
    build(args.source, args.upstream, args.output, args.version,
          format_version=args.format_version, pilot_report=args.pilot_report)
