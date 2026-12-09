"""Common, paged access to the exact canonical content rendered inline."""
from copy import deepcopy
import json

from ctxbench.ai.models.base import ToolResult, ToolSpec
from jsonschema import Draft202012Validator
from .diagnostic import DiagnosticReader, diagnostic_specs


def load_content(root, instance_id):
    path = root / 'canonical' / f'{instance_id}.json'
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError('Canonical content escapes release')
    content = json.loads(path.read_text())
    if not isinstance(content, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in content.items()):
        raise ValueError('Canonical content must map paths to text')
    return content


class CanonicalToolService:
    def __init__(self, content, allowed_operations=None, *, format_version=1):
        if format_version not in (1, 2):
            raise ValueError("Unsupported canonical format")
        self.content = content
        schemas = {
            'ListEvidence': {'offset': {'type': 'integer', 'minimum': 0},
                             'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100}},
            'ReadEvidence': {'path': {'type': 'string'}, 'offset': {'type': 'integer', 'minimum': 0},
                             'limit': {'type': 'integer', 'minimum': 1, 'maximum': 16000}},
        }
        diagnostics = {spec.name: spec for spec in diagnostic_specs(content, format_version=1)}
        self.native_reader = None
        if format_version == 2:
            from .diagnostic_v2 import NativeObservationReader
            self.native_reader = NativeObservationReader(content)
            diagnostics.update({spec.name: spec for spec in self.native_reader.specs})
        names = [*schemas, *diagnostics] if allowed_operations is None else list(allowed_operations)
        if not names or len(names) != len(set(names)) or set(names) - (schemas.keys() | diagnostics.keys()):
            raise ValueError('Invalid canonical operation filter')
        self.specs = [diagnostics[name] if name in diagnostics else ToolSpec(name=name, description=(
            'List evidence paths. Continue with nextOffset until null.' if name == 'ListEvidence' else
            'Read evidence text by Unicode character offset. Continue with nextOffset until null. Missing paths return not_captured.'),
            input_schema={'type': 'object', 'properties': schemas[name],
                          'required': ['path'] if name == 'ReadEvidence' else [], 'additionalProperties': False}) for name in names]
        self.reader = DiagnosticReader(content)
        self.validators = {s.name: Draft202012Validator(s.input_schema) for s in self.specs}
        self.closed = False

    def list_tools(self):
        if self.closed:
            raise RuntimeError('Service is closed')
        return deepcopy(self.specs)

    def call_tool(self, name, arguments):
        if self.closed:
            raise RuntimeError('Service is closed')
        try:
            if name not in {spec.name for spec in self.specs}:
                raise ValueError('Unknown or filtered operation')
            if name not in {'ListEvidence', 'ReadEvidence'}:
                errors = list(self.validators[name].iter_errors(arguments))
                if errors:
                    raise ValueError(errors[0].message)
                if self.native_reader is not None and name in self.native_reader.operations:
                    return ToolResult(name=name, content=self.native_reader.call(name, arguments), is_error=False)
                value = self.reader.call(name, arguments)
                return ToolResult(name=name, content=json.dumps(value, ensure_ascii=False), is_error=False)
            allowed = {'offset', 'limit'} | ({'path'} if name == 'ReadEvidence' else set())
            if not isinstance(arguments, dict) or set(arguments) - allowed:
                raise ValueError('Invalid arguments')
            offset = arguments.get('offset', 0)
            maximum = 100 if name == 'ListEvidence' else 16000
            limit = arguments.get('limit', maximum)
            if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= maximum:
                raise ValueError('Invalid page bounds')
            if name == 'ListEvidence':
                source = sorted(self.content)
                value = {'paths': source[offset:offset + limit]}
            else:
                path = arguments.get('path')
                if not isinstance(path, str):
                    raise ValueError('path is required')
                if path not in self.content:
                    return ToolResult(name=name, content=json.dumps({'status': 'not_captured', 'path': path}), is_error=False)
                source = self.content[path]
                value = {'path': path, 'text': source[offset:offset + limit]}
            value.update(status='ok', total=len(source), nextOffset=offset + limit if offset + limit < len(source) else None)
            return ToolResult(name=name, content=json.dumps(value, ensure_ascii=False), is_error=False)
        except ValueError as exc:
            return ToolResult(name=name, content=json.dumps({'status': 'error', 'message': str(exc)}), is_error=True)

    def close(self):
        self.closed = True
