"""Diagnostic projections over public canonical text, without native dependencies."""
from collections import defaultdict, deque
import json
from pathlib import PurePosixPath

from ctxbench.ai.models.base import ToolSpec

KINDS = dict(
    pods='pod po', services='service svc', deployments='deployment deploy',
    statefulsets='statefulset sts', daemonsets='daemonset ds', configmaps='configmap cm',
    secrets='secret', persistentvolumeclaims='persistentvolumeclaim pvc', replicasets='replicaset rs',
    ingresses='ingress ing', networkpolicies='networkpolicy netpol', serviceaccounts='serviceaccount sa',
    jobs='job', endpoints='endpoint ep', persistentvolumes='persistentvolume pv',
    resourcequotas='resourcequota quota', nodes='node no', rolebindings='rolebinding',
    storageclasses='storageclass sc', events='event ev', namespaces='namespace ns',
)
ALIASES = {alias: kind for kind, aliases in KINDS.items() for alias in [kind, *aliases.split()]}
CLUSTER_SCOPED = {'nodes', 'namespaces', 'persistentvolumes', 'storageclasses'}
STRING = {'type': 'string', 'minLength': 1}
OPTIONAL_STRING = {'type': ['string', 'null']}
BOOL = {'type': 'boolean'}


def spec(name, description, properties=None, required=()):
    return ToolSpec(name=name, description=description + ' Results include canonical sources; absent capture is not_captured.',
                    input_schema={'type': 'object', 'properties': properties or {},
                                  'required': list(required), 'additionalProperties': False})


COMMON_SPECS = [
    spec('GetAlerts', 'Read the public captured alerts.'),
    spec('GetResources', 'Replay a captured Kubernetes view. Defaults to the public case namespace.', {
        'resource_type': {'type': 'string', 'enum': sorted(ALIASES)},
        'namespace': OPTIONAL_STRING, 'name': OPTIONAL_STRING,
        'show_labels': BOOL, 'output_wide': BOOL, 'output_yaml': BOOL,
        'label_selector': {'type': ['string', 'null'], 'pattern': r'^[A-Za-z0-9._/-]+=[A-Za-z0-9._-]*$'},
    }, ('resource_type',)),
    spec('DescribeResource', 'Read a captured Kubernetes description.', {
        'resource_type': {'type': 'string', 'enum': sorted(ALIASES)},
        'name': STRING, 'namespace': OPTIONAL_STRING}, ('resource_type', 'name')),
    spec('GetAppYAML', 'Read captured manifests associated with the application.', {'app_name': STRING}, ('app_name',)),
    spec('GetRecentLogs', 'Canonical projection: last 50 timestamped records and separately last 50 untimed lines per current/previous/proxy source. Native ordering is unavailable.',
         {'namespace': STRING, 'service_name': STRING}, ('namespace', 'service_name')),
    spec('CheckServiceConnectivity', 'Read a recorded probe. A missing probe is unavailable, not a failed connection.',
         {'namespace': STRING, 'service_name': STRING, 'port': {'type': 'integer', 'minimum': 1, 'maximum': 65535}},
         ('namespace', 'service_name', 'port')),
    spec('GetServiceDependencies', 'Return captured directed edges touching the service. Empty is not proof of no dependencies.',
         {'service_name': STRING}, ('service_name',)),
    spec('CheckNodeServiceStatus', 'Read recorded systemctl output.',
         {'node_name': STRING, 'service_name': STRING}, ('node_name', 'service_name')),
]
CODE_SPECS = [
    spec('ListCodeFiles', 'List exact captured source paths relative to the application.', {'app_name': STRING}, ('app_name',)),
    spec('GetSourceCode', 'Read the complete canonical source file.',
         {'app_name': STRING, 'file_path': STRING}, ('app_name', 'file_path')),
]
DIAGNOSTIC_OPERATIONS = tuple(s.name for s in COMMON_SPECS)
EVIDENCE_OPERATIONS = ('ListEvidence', 'ReadEvidence')


def diagnostic_specs(content, *, format_version=1):
    # Availability depends on public evidence only, never private system/category.
    common = COMMON_SPECS
    if format_version == 2:
        from .diagnostic_v2 import SPECS
        overrides = {s.name: s for s in SPECS}
        common = [overrides.get(s.name, s) for s in COMMON_SPECS]
        common += [s for s in SPECS if s.name not in DIAGNOSTIC_OPERATIONS]
    return common + (CODE_SPECS if any(p.startswith('code/') for p in content) else [])


class DiagnosticReader:
    def __init__(self, content):
        self.content = content
        self._decoded = {}
        self._logs = None

    def read(self, path):
        if path not in self._decoded:
            self._decoded[path] = json.loads(self.content[path])
        return self._decoded[path]

    def result(self, sources, **values):
        return {'status': 'ok', 'sources': sources, **values}

    def missing(self, *sources):
        return {'status': 'not_captured', 'sources': list(sources)}

    def manifests(self, select):
        if 'manifests.json' not in self.content:
            return self.missing('manifests.json')
        rows = [r for r in self.read('manifests.json') if select(r)]
        if not rows:
            return self.missing('manifests.json')
        return self.result(['manifests.json', *[r['path'] for r in rows]], manifests=[
            {**r, 'text': self.content[r['path']]} for r in rows])

    def kubernetes(self, name, args):
        kind = ALIASES[args['resource_type']]
        namespace = '' if kind in CLUSTER_SCOPED else (args.get('namespace') or self.read('case.json')['namespace'])
        if sum(bool(args.get(k)) for k in ('show_labels', 'output_wide', 'output_yaml')) > 1:
            raise ValueError('Kubernetes views are mutually exclusive')
        if args.get('output_yaml') and args.get('label_selector'):
            raise ValueError('YAML label selection is unsupported')
        if 'kubernetes.json' not in self.content:
            return self.missing('kubernetes.json')
        key = json.dumps(['get' if name == 'GetResources' else 'describe', kind, namespace,
                          args.get('name') or '', 'yaml' if args.get('output_yaml') else ('wide' if args.get('output_wide') else 'table'),
                          args.get('show_labels', False), args.get('label_selector') or ''], separators=(',', ':'))
        record = self.read('kubernetes.json').get(key)
        if record is None and args.get('output_yaml'):
            return self.manifests(lambda r: ALIASES.get(r['kind'].lower()) == kind and
                                  (r['namespace'] or '') == namespace and
                                  (not args.get('name') or r['name'] == args['name']))
        if record is None:
            return self.missing('kubernetes.json')
        body = record['stdout']
        status = 'not_found' if body.startswith('Error from server (NotFound)') else (
            'empty' if not body.strip() or body.startswith('No resources found') else 'ok')
        return self.result(['kubernetes.json'], **record, status=status, commandKey=key)

    def recent_logs(self, args):
        if 'case.json' not in self.content:
            return self.missing('case.json')
        if args['namespace'] != self.read('case.json')['namespace']:
            raise ValueError('namespace differs from captured namespace')
        if self._logs is None:
            self._logs = defaultdict(lambda: deque(maxlen=50))
            for line in self.content.get('logs.jsonl', '').splitlines():
                source, timestamp, body = json.loads(line)
                self._logs[source].append({'timestamp_ns': timestamp, 'text': body})
        sources, records = [], []
        service = args['service_name']
        for source in (service, service + '.previous', service + '.istio-proxy'):
            path = f'untimed_logs/{source}.log'
            timed = list(self._logs.get(source, []))
            if timed or path in self.content:
                if timed and 'logs.jsonl' not in sources:
                    sources.append('logs.jsonl')
                if path in self.content:
                    sources.append(path)
                records.append({'source': source, 'timestamped': timed,
                                'untimed': self.content.get(path, '').splitlines()[-50:]})
        if not records:
            return self.missing('logs.jsonl', f'untimed_logs/{service}.log')
        return self.result(sources, logs=records, projection='canonical-last-50-per-source-and-time-class-v1')

    def call(self, name, args):
        if name in ('GetResources', 'DescribeResource'):
            return self.kubernetes(name, args)
        if name == 'GetRecentLogs':
            return self.recent_logs(args)
        if name == 'GetAlerts':
            if 'alerts.json' not in self.content:
                return self.missing('alerts.json')
            value = self.read('alerts.json')
            return self.result(['alerts.json'], alerts=value, status='ok' if value else 'empty')
        if name == 'GetAppYAML':
            def matches(row):
                operation, _, raw = row['evidence'].partition(':')
                return operation == 'GetAppYAML' and json.loads(raw).get('app_name') == args['app_name']
            return self.manifests(matches)
        if name in ('CheckServiceConnectivity', 'CheckNodeServiceStatus'):
            path = 'probes.json' if name == 'CheckServiceConnectivity' else 'units.json'
            query = args if name == 'CheckServiceConnectivity' else {'node': args['node_name'], 'unit': args['service_name']}
            if path in self.content:
                records = [r for r in self.read(path) if all(r.get(k) == v for k, v in query.items())]
                if records:
                    # Keep every matching capture, including mixed/unknown outcomes.
                    return self.result([path], records=records)
            return self.missing(path)
        if name == 'GetServiceDependencies':
            if 'topology.json' not in self.content:
                return self.missing('topology.json')
            edges = [r for r in self.read('topology.json')['edges'] if args['service_name'] in (r['caller'], r['callee'])]
            return self.result(['topology.json'], edges=edges, status='ok' if edges else 'empty')
        app = args['app_name']
        if '/' in app or app in ('.', '..'):
            raise ValueError('Invalid application path')
        prefix = f'code/{app}/'
        paths = sorted(p[len(prefix):] for p in self.content if p.startswith(prefix))
        if name == 'ListCodeFiles':
            return self.result([prefix + p for p in paths], files=paths) if paths else self.missing(prefix)
        path = args['file_path']
        if PurePosixPath(path).is_absolute() or '..' in PurePosixPath(path).parts:
            raise ValueError('Invalid source path')
        if path not in paths:
            return self.missing(prefix + path)
        return self.result([prefix + path], path=path, text=self.content[prefix + path])
