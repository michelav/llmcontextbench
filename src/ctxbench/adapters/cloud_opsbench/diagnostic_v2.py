"""Native observation rendering from the public v2 corpus only.

The three renderers follow the pinned snapshot.py and ToolExecutor string conversion.
Input schemas stay strict: malformed/extra arguments are adapter errors, unlike the
native executor's filtering. No filesystem, native cache or oracle access is used.
"""
import json

from ctxbench.ai.models.base import ToolSpec

NATIVE_OPERATIONS = ('GetRecentLogs', 'GetErrorLogs', 'GetClusterConfiguration')
SPECS = [ToolSpec(
    name=name,
    description=description + ' Returns the original observation text, including absence messages.',
    input_schema={'type': 'object', 'properties': properties, 'required': list(properties),
                  'additionalProperties': False},
) for name, description, properties in (
    ('GetRecentLogs', 'Retrieves captured recent container logs for a Kubernetes service. If the service name is unknown, first call GetResources with resource_type="services" in the incident namespace and use an exact service NAME from its result; do not use a pod name. The server validates whether the selected service supports this operation. Returns the original captured observation; at most 50 records per current, previous, and proxy source.',
     {'namespace': {'type': 'string'}, 'service_name': {'type': 'string'}}),
    ('GetErrorLogs', 'Retrieves the captured statistical summary of application error logs for a Kubernetes service. If the service name is unknown, first call GetResources with resource_type="services" in the incident namespace and use an exact service NAME from its result; do not use a pod name. The server validates whether the selected service supports this operation.',
     {'namespace': {'type': 'string'}, 'service_name': {'type': 'string'}}),
    ('GetClusterConfiguration', 'Retrieves the captured holistic cluster configuration, including nodes, taints, conditions, allocatable resources, and labels.', {}),
)]

# v2 adds exact native-observation renderers while retaining the common diagnostic
# catalog. This keeps the default surface aligned with the upstream operation set.
OPERATIONS = NATIVE_OPERATIONS


class NativeObservationReader:
    operations = OPERATIONS

    def __init__(self, content):
        self.content = content
        self._decoded = {}
        contract = self.read('diagnostic-contract.json')
        if contract.get('version') != 2:
            raise ValueError('Invalid v2 public diagnostic contract')
        self.namespace = contract['namespace']
        self.system = contract['system']
        self.services = sorted(contract['logServices'])
        # Keep the per-incident allowlist server-side. The model discovers services
        # through GetResources instead of receiving this catalog in the tool schema.
        self.specs = [ToolSpec(
            name=spec.name,
            description=spec.description,
            input_schema={**spec.input_schema,
                'properties': {**spec.input_schema.get('properties', {}), **(
                     {'namespace': {'type': 'string', 'const': self.namespace},
                     'service_name': {'type': 'string'}}
                    if spec.name in {'GetRecentLogs', 'GetErrorLogs'} else {})}},
        ) for spec in SPECS]

    def read(self, path):
        if path not in self._decoded:
            self._decoded[path] = json.loads(self.content[path])
        return self._decoded[path]

    def call(self, name, args):
        if name == 'GetClusterConfiguration':
            captures = self.read('cluster-configuration.json')
            for key in ('GetClusterConfiguration:{}', 'GetClusterConfiguration'):
                if key in captures:
                    value = captures[key]
                    return str(value) if value is not None else 'Error: Cluster configuration snapshot is not available in the dataset.'
            return 'Error: Cluster configuration snapshot is not available in the dataset.'
        namespace, service = args['namespace'], args['service_name']
        if name == 'GetRecentLogs':
            if not service:
                return "Error: Error: GetRecentLogs requires a specific 'service_name'."
            if not namespace:
                return "Error: Error: GetRecentLogs requires a specific 'namespace'."
            if service not in self.services:
                return f"Error: GetRecentLogs does not support service '{service}' for {self.system}. Allowed: {self.services}"
            if namespace != self.namespace:
                return f"Error: GetRecentLogs expected namespace '{self.namespace}' for system '{self.system}', got '{namespace}'."
            raw = self.read('logs.raw.json')
            collected = []
            for source, header in ((service, f'From {service} logs:'),
                                   (service + '.previous', 'From previous container logs:'),
                                   (service + '.istio-proxy', 'From istio-proxy logs:')):
                value = raw.get(source)
                if value in (None, '', []):
                    entries = []
                elif isinstance(value, list):
                    entries = [str(item) for item in value if str(item).strip()]
                elif isinstance(value, str):
                    entries = [line for line in value.splitlines() if line.strip()]
                else:
                    entries = [str(value)]
                if entries:
                    if collected:
                        collected.append('')
                    collected.append(header)
                    collected.extend(entries[-50:])
            return str(collected) if collected else f'No recent logs found for {service} in {namespace} namespace.'
        if not service:
            return "Error: Error: 'service_name' is required."
        if not namespace:
            return "Error: Error: 'namespace' is required."
        if service not in self.services:
            return f"Error: Error: GetErrorLogs does not support service '{service}' for {self.system}. Allowed: {self.services}"
        key = 'GetErrorLogs:' + json.dumps({'namespace': namespace, 'service_name': service}, separators=(',', ':'))
        captures = self.read('error-logs.json')
        if key not in captures:
            return 'Error: Error logs for the specified service are not available.'
        value = captures[key]
        if value in ('', None, [], {}) or isinstance(value, dict) and (
                value.get('total_errors') == 0 or 'patterns' in value and not value['patterns']):
            return f'No error logs found for {service} in {namespace} namespace.'
        return json.dumps(value, indent=2, ensure_ascii=False)
