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
    spec('GetAlerts', 'Read captured active alerts associated with metric anomalies. Empty captured alert data means no active alerts were observed; missing data is not_captured.'),
    spec('GetResources', 'Replay a captured Kubernetes get view. Use GetResources(resource_type="services", namespace=...) to discover exact service names before calling GetRecentLogs, GetErrorLogs, GetAppYAML, GetServiceDependencies, or CheckServiceConnectivity when the needed name is unknown. Use the NAME column value, not a pod name. For namespaced resources, namespace defaults to the incident namespace. Choose at most one of show_labels, output_wide, or output_yaml.', {
        'resource_type': {'type': 'string', 'enum': sorted(ALIASES),
                         'description': 'Required. Kubernetes resource kind, singular, plural, or supported short alias.'},
        'namespace': {**OPTIONAL_STRING,
                      'description': 'Optional. Kubernetes namespace. Defaults to the public namespace for this incident; cluster-scoped kinds ignore it.'},
        'name': {**OPTIONAL_STRING,
                 'description': 'Optional exact resource name. Omit to list resources of this kind.'},
        'show_labels': {**BOOL,
                        'description': 'Show labels in the captured table. Mutually exclusive with output_wide and output_yaml.'},
        'output_wide': {**BOOL,
                        'description': 'Use the captured wide table view. Mutually exclusive with show_labels and output_yaml.'},
        'output_yaml': {**BOOL,
                        'description': 'Return a captured YAML view. Mutually exclusive with show_labels, output_wide, and label_selector. Upstream captures support deployments, statefulsets, services, configmaps, secrets, ingresses, networkpolicies, and serviceaccounts.'},
        'label_selector': {'type': ['string', 'null'], 'pattern': r'^[A-Za-z0-9._/-]+=[A-Za-z0-9._-]*$',
                           'description': 'Optional simple key=value selector with non-empty key and value. Upstream supports pods, services, deployments, and persistentvolumeclaims. May be combined with show_labels or output_wide, but not output_yaml.'},
    }, ('resource_type',)),
    spec('DescribeResource', 'Read a captured Kubernetes description for one exact resource. For namespaced kinds, namespace defaults to the incident namespace; omit it for cluster-scoped kinds. Use GetResources for namespaces.', {
        'resource_type': {'type': 'string', 'enum': sorted(ALIASES),
                          'description': 'Required Kubernetes resource kind, singular, plural, or supported short alias.'},
        'name': {**STRING, 'description': 'Required exact name of the resource to inspect.'},
        'namespace': {**OPTIONAL_STRING,
                      'description': 'Optional namespace. Defaults to the incident namespace for namespaced kinds; ignored for cluster-scoped kinds.'}},
         ('resource_type', 'name')),
    spec('GetAppYAML', 'Read the captured manifest YAML associated with one exact microservice. If the name is unknown, first discover services with GetResources(resource_type="services", namespace=...) and use the exact NAME of the application service, not a pod or external-only service. The result may be not_captured when no manifest was recorded.',
         {'app_name': {**STRING, 'description': 'Required microservice name matching an application service; not a pod name.'}}, ('app_name',)),
    spec('GetRecentLogs', 'Read captured service logs. If the service name is unknown, first call GetResources(resource_type="services", namespace=...) and use the exact service NAME, not a pod name. The server validates whether the selected service supports this operation. Canonical projection: last 50 timestamped records and separately last 50 untimed lines per current/previous/proxy source; native ordering is unavailable.',
         {'namespace': {**STRING, 'description': 'Required Kubernetes namespace for this incident.'},
          'service_name': {**STRING, 'description': 'Required exact Kubernetes service name discovered from GetResources(resource_type="services"); do not pass a pod name.'}},
         ('namespace', 'service_name')),
    spec('CheckServiceConnectivity', 'Read a captured TCP connectivity probe. If the service name is unknown, first call GetResources(resource_type="services", namespace=...) and use the exact internal service NAME. This replays evidence and does not perform a live connection. A missing probe is unavailable, not a failed connection.',
         {'namespace': {**STRING, 'description': 'Required Kubernetes namespace.'},
          'service_name': {**STRING, 'description': 'Required internal Kubernetes Service name discovered from GetResources(resource_type="services").'},
          'port': {'type': 'integer', 'minimum': 1, 'maximum': 65535,
                   'description': 'Required target TCP port.'}},
         ('namespace', 'service_name', 'port')),
    spec('GetServiceDependencies', 'Read captured directed network edges touching one microservice. If the service name is unknown, first call GetResources(resource_type="services", namespace=...) and use the exact application service NAME, not a pod name. Empty is not proof that the service has no dependencies.',
         {'service_name': {**STRING, 'description': 'Required exact application service name discovered from GetResources(resource_type="services"); do not pass a pod name.'}}, ('service_name',)),
    spec('CheckNodeServiceStatus', 'Read captured systemctl status for a supported Kubernetes node and system component.',
         {'node_name': {'type': 'string', 'enum': ['master', 'worker-01', 'worker-02', 'worker-03'],
                        'description': 'Required Kubernetes node name.'},
          'service_name': {'type': 'string', 'enum': ['kube-scheduler', 'kubelet', 'kube-proxy', 'containerd'],
                           'description': 'Required system component name.'}}, ('node_name', 'service_name')),
]
CODE_SPECS = [
    spec('ListCodeFiles', 'List captured business-code paths relative to one Boutique microservice. Use the returned path values with GetSourceCode.',
         {'app_name': {**STRING, 'description': 'Required exact Boutique microservice name.'}}, ('app_name',)),
    spec('GetSourceCode', 'Read the complete captured source file. file_path must exactly match a path returned by ListCodeFiles for the same app_name.',
         {'app_name': {**STRING, 'description': 'Required exact Boutique microservice name.'},
          'file_path': {**STRING, 'description': 'Required exact service-relative path returned by ListCodeFiles; do not use a bare filename or absolute path.'}},
         ('app_name', 'file_path')),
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
