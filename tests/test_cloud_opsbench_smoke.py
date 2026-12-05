"""Exercise the offline inspection script using a tiny native package."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from tests.test_cloud_opsbench_package import release
from tools.cloud_opsbench import check_framework_pilot


ROOT = Path(__file__).resolve().parents[1]


def test_smoke_script_executes_public_workflows_and_preserves_existing_outputs(release, tmp_path_factory):
    target = tmp_path_factory.mktemp("framework-output") / "smoke"
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    environment.pop("CLOUD_OPSBENCH_UPSTREAM", None)
    command = [sys.executable, str(ROOT / "tools/cloud_opsbench/check_framework_pilot.py"),
               "--dataset-root", str(release), "--output", str(target)]
    result = subprocess.run(command, check=True, capture_output=True, text=True, env=environment)
    report = json.loads(result.stdout)
    assert report["status"] == "passed"
    assert report["provider"] == "mock"
    assert report["inline"]["responses"] == 1
    assert report["inline"]["status"]["succeeded"] == 1
    assert report["adaptiveInline"]["status"]["delivered"] == 4
    assert report["adaptiveInline"]["status"]["attempts"] == 4
    assert report["toolChecks"]["status"] == "not_run"
    assert report["diagnosticQuality"] == "not_evaluated"
    assert report["remoteProtocol"] == "not_tested"
    saved = (target / "smoke-report.json").read_bytes()
    assert json.loads(saved) == report
    for name in ("inline", "adaptive-inline"):
        status = subprocess.run([str(ROOT / ".venv/bin/llmctxbench"), "status", str(target / name)],
                                check=True, capture_output=True, text=True, env=environment)
        assert status.stdout
    repeated = subprocess.run(command, capture_output=True, text=True, env=environment)
    assert repeated.returncode != 0
    assert "Use a fresh output directory" in repeated.stderr
    assert (target / "smoke-report.json").read_bytes() == saved


def test_smoke_refuses_output_inside_the_immutable_release(release):
    target = release / "smoke"
    with pytest.raises(ValueError, match="outside the dataset release"):
        check_framework_pilot.check(release, target)
    assert not target.exists()


@pytest.mark.parametrize("provider,enabled", [("openai", False), ("mock", True)])
def test_smoke_refuses_real_models_and_enabled_evaluation(tmp_path, monkeypatch, provider, enabled):
    examples = tmp_path / "examples"
    examples.mkdir()
    (examples / "benchmark.json").write_text(json.dumps({
        "models": {"model": {"provider": provider, "name": "unused"}}, "evaluation": {"enabled": enabled}}))
    monkeypatch.setattr(check_framework_pilot, "HERE", tmp_path)
    with pytest.raises(ValueError, match="mock providers|evaluation to be disabled"):
        check_framework_pilot.definition("benchmark", {"root": "unused"})
