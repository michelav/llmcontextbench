import importlib
import json
from pathlib import Path

import pytest

from tests.test_cloud_opsbench_package import release
from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.ai.models.base import ToolSpec
from ctxbench.runtime.runtime import _context_to_text


@pytest.fixture
def profiler(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'tools/cloud_opsbench'))
    return importlib.import_module('profile_native_prompts')


def test_capture_uses_inline_runtime_rendering(profiler, release):
    package = CloudOpsBenchDatasetAdapter(release)
    identifier = package.list_instance_ids()[0]
    model_input, request = profiler.capture(package, identifier, 'inline')
    expected = _context_to_text(package.get_context(identifier, 'diagnose_root_cause', 'json').content)
    assert request.context == expected
    assert f'# Context:\n{expected}' in model_input.prompt
    assert package.dataset_instructions() in model_input.prompt
    assert '{query}' not in request.question
    assert not model_input.tools


def test_tools_capture_closes_service_and_never_invokes_tools(profiler, release, monkeypatch):
    package = CloudOpsBenchDatasetAdapter(release)
    class Service:
        closed = False
        def list_tools(self):
            return [ToolSpec(name='Probe', description='fixture', input_schema={'type': 'object'})]
        def call_tool(self, *args):
            pytest.fail('Profiling must not invoke diagnostic tools')
        def close(self):
            self.closed = True
    service = Service()
    monkeypatch.setattr(package, 'tool_provider', lambda **kwargs: service)
    model_input, request = profiler.capture(package, package.list_instance_ids()[0], 'local_function')
    assert service.closed
    assert request.context == ''
    assert [tool.name for tool in model_input.tools] == ['Probe']
    assert package.dataset_instructions() in model_input.prompt


def test_profile_deterministic_and_no_policy_inputs(profiler, release, tmp_path_factory):
    output_root = tmp_path_factory.mktemp('profiles')
    first, second = output_root / 'first', output_root / 'second'
    profiler.profile(release, first)
    profiler.profile(release, second)
    for name in ('initial-inputs.jsonl', 'summary.json', 'provenance.json'):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    row = json.loads((first / 'initial-inputs.jsonl').read_text())
    assert row['promptTokens'] is None
    assert row['tokenProvenance'] == 'unavailable'
    assert row['initialContentBytes'] == row['systemBytes'] + row['promptBytes']
    assert json.loads((first / 'provenance.json').read_text())['policyInput'] is False
    with pytest.raises(ValueError, match='fresh'):
        profiler.profile(release, first)
    with pytest.raises(ValueError, match='outside'):
        profiler.profile(release, release / 'profile')


def test_token_count_and_estimate_have_distinct_provenance(profiler, release, tmp_path_factory, monkeypatch):
    import tiktoken
    # Construct a local encoding so this test never needs vocabulary downloads.
    encoding = tiktoken.Encoding(name='fixture-bytes', pat_str=r'(?s).',
                                mergeable_ranks={bytes([i]): i for i in range(256)}, special_tokens={})
    monkeypatch.setattr(tiktoken, 'get_encoding', lambda name: encoding)
    output = tmp_path_factory.mktemp('token-profile') / 'result'
    profiler.profile(release, output, encoding='fixture-bytes')
    row = json.loads((output / 'initial-inputs.jsonl').read_text())
    assert row['initialContentTokens'] == row['initialContentBytes']
    assert row['tokenProvenance'] == 'derived'
    assert row['bytesPer4TokensEstimated'] == (row['initialContentBytes'] + 3) // 4
    assert row['estimateProvenance'] == 'estimated'
    assert row['promptTokens'] is None
    assert row['feasibility'] == 'unknown'
