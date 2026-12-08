"""Regressions for false audit conclusions observed in the initial corpus run."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location('audit', Path(__file__).parents[1] / 'tools/cloud_opsbench/audit_information.py')
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def test_log_observation_is_official_string_with_fifty_records():
    logs = {'svc': [str(i) for i in range(60)]}
    call = {'name': 'GetRecentLogs', 'arguments': {'service_name': 'svc', 'namespace': 'ns'}}
    text = str(['From svc logs:', *[str(i) for i in range(10, 60)]])
    result = audit.assess(call, text, False, {'raw_data': {'logs.json': logs}}, {})
    assert result['classification'] == 'derivable'
    assert result['retrievedLogRecords'] == 50
    assert result['examinedLogRecords'] == 60
    assert audit.assess(call, 'different', False, {'raw_data': {'logs.json': logs}}, {})['classification'] == 'indeterminate'


def test_alert_fields_decode_python_repr_and_keep_mismatches_unknown():
    call = {'name': 'GetAlerts', 'arguments': {}}
    public = {'raw_data': {'alert.json': {'count': 2, 'alerts': []}}}
    result = audit.assess(call, "{'count': 2, 'alerts': []}", False, public, {})
    assert result['classification'] == 'directly_present'
    assert all(f['classification'] == 'directly_present' for f in result['facts'])
    result = audit.assess(call, "{'count': 3}", False, public, {})
    assert result['classification'] == 'indeterminate'
    assert result['facts'][0]['publicValue'] == 2


def test_failure_text_requires_confirmed_missing_cache_entry():
    call = {'name': 'CheckServiceConnectivity', 'arguments': {}}
    assert audit.assess(call, 'Connection failed', False, {}, {})['classification'] == 'indeterminate'
    call['cacheEntryPresent'] = False
    assert audit.assess(call, 'Connection failed', False, {}, {})['classification'] == 'backend_default'
    call['cacheEntryPresent'] = True
    assert audit.assess(call, 'Connection failed', False, {}, {})['classification'] == 'indeterminate'


def test_source_universal_newlines_and_errors():
    call = {'name': 'GetSourceCode', 'arguments': {}, 'expectedPublicContent': 'a\r\nb\r'}
    assert audit.assess(call, 'a\nb\n', False, {}, {})['classification'] == 'derivable'
    assert audit.assess(call, 'Error: missing', False, {}, {})['classification'] == 'indeterminate'


def test_missing_port_is_generated_against_exact_cache_keys():
    cache = {'CheckServiceConnectivity:{"namespace":"ns","service_name":"svc","port":1}': 'Connection failed'}
    calls, _ = audit.generate_calls({'raw_data': {'logs.json': {}}}, 'ns', cache, {'CheckServiceConnectivity': {}}, 3)
    missing = next(c for c in calls if c.get('cacheEntryPresent') is False)
    assert missing['arguments']['port'] == 2
    assert missing['cacheKey'] not in cache
