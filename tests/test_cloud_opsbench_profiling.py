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


def test_canonical_profiles_separate_catalogs_and_public_text_bytes(profiler, release, tmp_path):
    manifest_path = release / 'cloudopsbench.manifest.json'
    manifest = json.loads(manifest_path.read_text())
    manifest['evidenceMode'] = 'suite-canonical-v2'
    manifest_path.write_text(json.dumps(manifest))
    content = {'logs.raw.json': '{"source": ["ação"]}', 'code/main.py': 'pass\n',
               'diagnostic-contract.json': json.dumps({'version': 2, 'namespace': 'public-namespace',
                                                      'system': 'boutique', 'logServices': []})}
    (release / 'canonical').mkdir()
    (release / 'canonical/opaque-id.json').write_text(json.dumps(content))
    output = tmp_path.parent / (tmp_path.name + '-canonical-profile')
    profiler.profile(release, output)
    rows = [json.loads(line) for line in (output / 'initial-inputs.jsonl').read_text().splitlines()]
    assert [(r['surface'], r['toolCount']) for r in rows] == [('full', 0), ('diagnostic', 10), ('evidence', 2)]
    assert rows[0]['familyBytes']['logs'] == len(content['logs.raw.json'].encode())
    assert sum(rows[0]['familyBytes'].values()) == sum(len(v.encode()) for v in content.values())
    assert all(r['contextBytes'] == 0 for r in rows[1:])
    provenance = json.loads((output / 'provenance.json').read_text())
    assert provenance['familyBytesScope'] == 'canonical UTF-8 text'
    assert provenance['profileSchemaVersion'] == 2


def test_pilot_selection_uses_sizes_not_labels_and_never_executes(profiler, tmp_path, monkeypatch):
    prepare = importlib.import_module('prepare_canonical_v2_pilot')
    profile = tmp_path / 'profile'
    profile.mkdir()
    dataset = tmp_path / 'dataset'
    dataset.mkdir()
    monkeypatch.setattr(prepare, 'tree_digest', lambda root: 'fixture')
    (profile / 'provenance.json').write_text(json.dumps({'datasetVersion': 'suite-canonical-full-v2',
        'tokenizer': {'encoding': 'o200k_base'}, 'datasetDigest': 'fixture'}))
    rows = [{'instanceId': f'id-{n:03d}', 'system': 'boutique' if n < 550 else 'trainticket',
             'strategy': 'inline', 'initialContentTokens': 10000 + n, 'category': 'unused'} for n in range(754)]
    (profile / 'initial-inputs.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in reversed(rows)))
    output = tmp_path / 'prepared'
    prepare.prepare(profile, dataset, output)
    definition = json.loads((output / 'experiment.json').read_text())
    assert definition['scope']['instances'] == ['id-000', 'id-550']
    assert len(definition['candidates']) == 3
    assert definition['execution']['options']['max_steps'] == 6
    assert definition['models']['answer']['provider'] == 'openai'
    mock = json.loads((output / 'experiment-mock.json').read_text())
    assert mock['models']['answer']['provider'] == 'mock'
    assert json.loads((output / 'selection.json').read_text())['providerCalls'] == 0
    with pytest.raises(ValueError, match='fresh'):
        prepare.prepare(profile, dataset, output)
    rows[-1]['initialContentTokens'] = 500000
    for row in rows[550:]:
        row['initialContentTokens'] = 500000
    (profile / 'initial-inputs.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
    prepare.prepare(profile, dataset, tmp_path / 'partial-fit')
    partial = json.loads((tmp_path / 'partial-fit/experiment-inline.json').read_text())
    assert partial['scope']['instances'] == ['id-000']
    for row in rows:
        row['initialContentTokens'] = 500000
    (profile / 'initial-inputs.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
    with pytest.raises(ValueError, match='No eligible'):
        prepare.prepare(profile, dataset, tmp_path / 'no-fit')


def test_scripted_pilot_model_requires_observations_and_refuses_real_provider(profiler):
    module = importlib.import_module('check_canonical_v2_pilot_runtime')
    from ctxbench.ai.models.base import AIRequest, ModelInput, ToolResult
    model = module.ScriptedModel()
    request = AIRequest(question='fixture', context='', provider_name='mock', model_name='mock',
                        strategy_name='local_function', context_representation='json')
    initial = ModelInput(prompt='fixture', tools=[ToolSpec(name='GetAlerts')])
    first = model.generate(initial, request)
    assert first.requested_tool_calls[0].name == 'GetAlerts'
    initial.previous_tool_calls = first.requested_tool_calls
    with pytest.raises(ValueError, match='observation failed'):
        model.generate(initial, request)
    initial.tool_results = [ToolResult(name='GetAlerts', content='public alert')]
    assert 'top_3_predictions' in json.loads(model.generate(initial, request).text)
    request.provider_name = 'openai'
    with pytest.raises(ValueError, match='only mock'):
        model.generate(initial, request)
