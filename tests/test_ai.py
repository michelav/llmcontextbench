from __future__ import annotations

from io import StringIO
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from ctxbench.ai.engine import Engine
from ctxbench.ai.models.base import AIRequest, ModelAdapter, ModelInput, ModelResponse, ToolCall, ToolResult, ToolSpec
from ctxbench.ai.models.claude import ClaudeModel
from ctxbench.ai.models.gemini import GeminiModel
from ctxbench.ai.models.mock import MockModel
from ctxbench.ai.models.openai import OpenAIModel
from ctxbench.ai.rate_control import RateControlRegistry, RateLimitedModelAdapter
from ctxbench.ai.runtime import MCPRuntime
from ctxbench.ai.trace import TraceCollector
from ctxbench.benchmark import executor as executor_module
from ctxbench.benchmark.evaluation import _evaluate_judge, build_evaluation_jobs, evaluate_run_result
from ctxbench.benchmark.executor import resolve_trial_dataset
from ctxbench.benchmark.models import (
    EvaluationJudgeInfo,
    EvaluationTrace,
    Experiment,
    ExperimentDataset,
    TrialResult,
    TrialSpec,
)
from ctxbench.benchmark.runtime_adapter import TrialRuntimeAdapter
from ctxbench.dataset.errors import CapabilityUnavailableError, UnsupportedRepresentationError
from ctxbench.dataset.package import DatasetMetadata
from ctxbench.dataset.payloads import ORACLE_UNAVAILABLE, ContextPayload, EvidencePayload, TaskPayload
from ctxbench.dataset.provider import LocalDatasetPackage
from ctxbench.util.logging import PhaseLogger
import json


def _execute_trial_runtime(runspec, engine):
    bridge = TrialRuntimeAdapter()
    dataset = resolve_trial_dataset(runspec)
    execution = executor_module.execute_runtime_request(
        bridge.to_runtime_request(runspec), engine, dataset,
    )
    return bridge.to_trial_result(runspec, execution)


def make_request(**overrides: object) -> AIRequest:
    payload = {
        "quest" + "ion": "How many publications are listed?",
        "context": '{"answers": {"q1": "3"}}',
        "provider_name": "mock",
        "model_name": "mock",
        "strategy_name": "inline",
        "context_representation": "json",
        "params": {},
        "metadata": {"taskId": "q1", "instance_id": "cv-demo", "instanceId": "cv-demo", "surface": "full", "surfaceSpec": {"type": "full_context"}},
    }
    payload.update(overrides)
    return AIRequest(**payload)


def make_experiment() -> Experiment:
    return Experiment.model_validate(
        {
            "id": "exp-test",
            "output": "outputs",
            "dataset": str((Path.cwd() / "examples" / "datasets" / "lattes").resolve()),
            "scope": {"instances": [], "tasks": []},
            "factors": {"model": [{"provider": "mock", "name": "mock"}], "configuration": ['inline-json']},
            "configurations": {'inline-json': {'strategy': 'inline', 'representation': 'json', 'surface': 'full'}},
            "surfaces": {"full": {"type": "full_context"}},
            "evaluation": {
                "enabled": True,
                "judges": [{"provider": "mock", "model": "mock", "temperature": 0}],
            },
        }
    )


def write_mock_dataset(root: Path) -> ExperimentDataset:
    instance_dir = root / "context" / "cv-demo"
    instance_dir.mkdir(parents=True, exist_ok=True)
    (root / "tasks.json").write_text(
        json.dumps(
            {
                "datasetId": "mock-v2",
                "tasks": [
                    {
                        "id": "q_year",
                        "statement": "In which year did the researcher obtain their PhD?",
                        "tags": ["objective", "simple"],
                        "validation": {"type": "judge"},
                        "contextBlocks": ["summary"],
                    },
                    {
                        "id": "q_summary",
                        "statement": "Summarize the main research areas for {researcher_name}.",
                        "tags": ["subjective", "simple"],
                        "validation": {"type": "judge"},
                        "contextBlocks": ["summary", "research"],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (root / "tasks.instance.json").write_text(
        json.dumps(
            {
                "datasetId": "mock-v2",
                "instances": [
                    {
                        "instanceId": "cv-demo",
                        "contextBlocks": "context/cv-demo/blocks.json",
                        "tasks": [
                            {"id": "q_year"},
                            {"id": "q_summary", "parameters": {"researcher_name": "CV Demo"}},
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (instance_dir / "parsed.json").write_text(json.dumps({"answers": {"q_year": 2020}}), encoding="utf-8")
    (instance_dir / "raw.html").write_text("ANSWER[q_year]: 2020\n", encoding="utf-8")
    (instance_dir / "clean.html").write_text("ANSWER[q_year]: 2020\n", encoding="utf-8")
    (instance_dir / "blocks.json").write_text(
        json.dumps({"summary": "Researcher in software engineering.", "research": "Works with distributed systems."}),
        encoding="utf-8",
    )
    return ExperimentDataset(root=str(root.resolve()), id="ctxbench/lattes", version="0.1.0")


def test_dataset_provider_context_blocks_falls_back_to_instance_blocks_file(tmp_path):
    dataset = write_mock_dataset(tmp_path / "dataset")
    payload = json.loads((Path(dataset.root) / "tasks.instance.json").read_text(encoding="utf-8"))
    payload["instances"][0].pop("contextBlocks", None)
    (Path(dataset.root) / "tasks.instance.json").write_text(json.dumps(payload), encoding="utf-8")

    provider = LocalDatasetPackage.from_dataset(dataset)

    assert provider.get_context_blocks("cv-demo") == {
        "summary": "Researcher in software engineering.",
        "research": "Works with distributed systems.",
    }


class RecordingModel(ModelAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.last_input: ModelInput | None = None
        self.last_request: AIRequest | None = None

    def generate(self, model_input: ModelInput, request: AIRequest, trace: TraceCollector | None = None) -> ModelResponse:
        self.last_input = model_input
        self.last_request = request
        return ModelResponse(
            text="3",
            raw_response={"provider": "recording"},
            input_tokens=11,
            output_tokens=1,
            total_tokens=12,
            cached_input_tokens=4,
            cache_read_input_tokens=4,
            duration_ms=7,
            metadata={"provider": "recording"},
        )


class RecordingJudgeModel(ModelAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.last_input: ModelInput | None = None
        self.last_request: AIRequest | None = None

    def generate(self, model_input: ModelInput, request: AIRequest, trace: TraceCollector | None = None) -> ModelResponse:
        self.last_input = model_input
        self.last_request = request
        return ModelResponse(
            text='{"correctness":{"rating":"meets","justification":"ok"},"completeness":{"rating":"meets","justification":"ok"}}',
            raw_response={"provider": "recording-judge"},
            input_tokens=10,
            output_tokens=10,
            total_tokens=20,
            duration_ms=5,
            metadata={"provider": "recording-judge"},
        )


class ScriptedToolModel(ModelAdapter):
    def __init__(self, responses: list[ModelResponse]) -> None:
        super().__init__()
        self.responses = list(responses)
        self.inputs: list[ModelInput] = []

    def generate(self, model_input: ModelInput, request: AIRequest, trace: TraceCollector | None = None) -> ModelResponse:
        self.inputs.append(model_input)
        return self.responses.pop(0)


class FlakyRateLimitModel(ModelAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def generate(self, model_input: ModelInput, request: AIRequest, trace: TraceCollector | None = None) -> ModelResponse:
        self.calls += 1
        if self.calls == 1:
            raise TimeoutError("timed out")
        return ModelResponse(text="ok")


class FakeLattesRuntime:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    def list_tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(name="get_profile", input_schema={"type": "object"}),
            ToolSpec(name="get_publications", input_schema={"type": "object"}),
        ]

    def call_tool(self, name: str, arguments: dict[str, object]) -> ToolResult:
        self.calls.append((name, arguments))
        if name == "get_profile":
            return ToolResult(name=name, content={"name": "Ada Lovelace"})
        return ToolResult(name=name, content={"items": [{"year": 2024, "title": "Software Engineering Paper"}]})

    def close(self) -> None:
        return None


class FakeDatasetAdapter:
    def __init__(
        self,
        *,
        context_content: object = '{"answers": {"q_year": 2020}}',
        evidence: object | None = None,
        oracle: object = ORACLE_UNAVAILABLE,
        tool_provider: object | None = None,
        mcp_server: object | None = None,
        unsupported_context: bool = False,
    ) -> None:
        self.context_content = context_content
        self.evidence = evidence if evidence is not None else {
            "summary": {"title": "Summary", "content": "Researcher in software engineering."}
        }
        self.oracle = oracle
        self._tool_provider = tool_provider
        self._mcp_server = mcp_server
        self.unsupported_context = unsupported_context
        self.context_calls: list[tuple[str, str, str]] = []
        self.evidence_calls: list[tuple[str | None, str]] = []
        self.oracle_calls: list[tuple[str | None, str]] = []
        self.tool_provider_calls = 0
        self.mcp_server_calls = 0

    def metadata(self) -> DatasetMetadata:
        return DatasetMetadata(
            name="ctxbench/fake-adapter",
            description="Fake adapter for executor tests.",
            domain="testing",
            intended_uses="Unit tests",
            limitations="None",
            license_url=None,
            citation_url=None,
        )

    def identity(self) -> str:
        return "ctxbench/fake-adapter"

    def version(self) -> str:
        return "0.1.0"

    def origin(self) -> str | None:
        return None

    def list_instance_ids(self) -> list[str]:
        return ["cv-demo"]

    def list_task_ids(self) -> list[str]:
        return ["q_year"]

    def get_task(self, task_id: str) -> TaskPayload:
        return TaskPayload(task_id=task_id, statement="Task?")

    def get_context(self, instance_id: str, task_id: str, representation: str) -> ContextPayload:
        self.context_calls.append((instance_id, task_id, representation))
        if self.unsupported_context:
            raise UnsupportedRepresentationError("unsupported representation")
        return ContextPayload(
            role="context",
            representation=representation,
            content=self.context_content,
        )

    def get_evidence(self, instance_id: str, task_id: str) -> EvidencePayload:
        self.evidence_calls.append((instance_id, task_id))
        return EvidencePayload(
            role="evidence",
            task={"context_blocks": ["summary"]},
            evidence=self.evidence,
        )

    def get_oracle(self, instance_id: str, task_id: str) -> object:
        self.oracle_calls.append((instance_id, task_id))
        return self.oracle

    def capability_report(self) -> object:
        return object()

    def tool_provider(self) -> object | None:
        self.tool_provider_calls += 1
        return self._tool_provider

    def mcp_server(self) -> object | None:
        self.mcp_server_calls += 1
        return self._mcp_server


class FakeRegistry:
    def __init__(self, adapter: FakeDatasetAdapter) -> None:
        self.adapter = adapter
        self.resolved: list[object] = []

    def resolve(self, dataset_ref: object) -> FakeDatasetAdapter:
        self.resolved.append(dataset_ref)
        return self.adapter


def _runspec_for_executor(
    dataset: ExperimentDataset,
    *,
    strategy: str = "inline",
    provider: str = "recording",
    params: dict[str, object] | None = None,
) -> TrialSpec:
    surface = "full" if strategy == "inline" else "ops"
    surface_spec = {"type": "full_context"} if strategy == "inline" else {"type": "operations", "operations": ["get_evidence"]}
    return TrialSpec.model_validate(
        {
            "trialId": "run-1",
            "experimentId": "exp-1",
            "dataset": dataset.model_dump(mode="json"),
            "taskId": "q_year",
            "taskStatement": "In which year did the researcher obtain their PhD?",
            "taskTemplate": "In which year did the researcher obtain their PhD?",
            "instanceId": "cv-demo",
            "provider": provider,
            "model": "recording-model",
            "strategy": strategy,
            "representation": "json",
            "surface": surface,
            "surfaceSpec": surface_spec,
            "configurationId": "inline-json",
            "repeatIndex": 1,
            "params": params or {},
            "trace": {"enabled": True},
            "metadata": {
                "canonicalId": f"exp-1|q_year|cv-demo|{provider}|recording-model|{strategy}|json|1",
                "taskId": "q_year",
                "instanceId": "cv-demo",
                "provider": provider,
                "modelName": "recording-model",
                "strategy": strategy,
                "representation": "json",
                "surface": surface,
                "surfaceSpec": surface_spec,
                "configurationId": "inline-json",
                "repeatIndex": 1,
            },
        }
    )


def _run_result_for_evaluation(dataset: ExperimentDataset) -> TrialResult:
    return TrialResult.model_validate(
        {
            "trialId": "run-1",
            "experimentId": "exp-1",
            "dataset": dataset.model_dump(mode="json"),
            "taskId": "q_year",
            "taskStatement": "In which year did the researcher obtain their PhD?",
            "taskTemplate": "In which year did the researcher obtain their PhD?",
            "taskTags": [],
            "validationType": "judge",
            "contextBlocks": ["summary"],
            "parameters": {},
            "instanceId": "cv-demo",
            "provider": "mock",
            "model": "mock",
            "strategy": "inline",
            "representation": "json",
            "surface": "full",
            "surfaceSpec": {"type": "full_context"},
            "configurationId": "inline-json",
            "repeatIndex": 1,
            "response": "The PhD was obtained in 2020.",
            "status": "success",
            "timing": {
                "startedAt": "2026-01-01T00:00:00Z",
                "finishedAt": "2026-01-01T00:00:01Z",
                "durationMs": 1000,
            },
            "usage": {},
            "metricsSummary": {},
            "trace": {},
            "metadata": {
                "canonicalId": "exp-1|q_year|cv-demo|mock|mock|inline|json|1",
                "taskId": "q_year",
                "instanceId": "cv-demo",
                "provider": "mock",
                "modelName": "mock",
                "strategy": "inline",
                "representation": "json",
                "surface": "full",
                "surfaceSpec": {"type": "full_context"},
                "configurationId": "inline-json",
                "repeatIndex": 1,
            },
        }
    )


def test__execute_trial_runtime_resolves_adapter_and_uses_get_context_for_inline(monkeypatch, tmp_path):
    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    adapter = FakeDatasetAdapter(context_content={"answers": {"q_year": 2020}})
    registry = FakeRegistry(adapter)
    monkeypatch.setattr(executor_module, "get_default_registry", lambda: registry)
    engine = Engine()
    model = RecordingModel()
    engine._models["recording"] = model

    result = _execute_trial_runtime(_runspec_for_executor(dataset), engine)

    assert result.response == "3"
    assert registry.resolved == [result.dataset]
    assert adapter.context_calls == [("cv-demo", "q_year", "json")]
    assert model.last_request is not None
    assert model.last_request.context == '{"answers": {"q_year": 2020}}'


def test__execute_trial_runtime_inline_metadata_uses_adapter_boundary_keys(monkeypatch, tmp_path):
    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    adapter = FakeDatasetAdapter()
    monkeypatch.setattr(executor_module, "get_default_registry", lambda: FakeRegistry(adapter))
    engine = Engine()
    model = RecordingModel()
    engine._models["recording"] = model

    _execute_trial_runtime(_runspec_for_executor(dataset), engine)

    assert model.last_request is not None
    metadata = model.last_request.metadata
    assert metadata["instance_id"] == "cv-demo"
    assert metadata["context_representation"] == "json"
    assert metadata["context_obtained"] is True
    assert "context_path" not in metadata
    assert "instance_dir" not in metadata


def test__execute_trial_runtime_inline_unsupported_representation_propagates(monkeypatch, tmp_path):
    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    adapter = FakeDatasetAdapter(unsupported_context=True)
    monkeypatch.setattr(executor_module, "get_default_registry", lambda: FakeRegistry(adapter))

    with pytest.raises(UnsupportedRepresentationError):
        _execute_trial_runtime(_runspec_for_executor(dataset), Engine())


def test__execute_trial_runtime_local_function_uses_tool_provider_runtime(monkeypatch, tmp_path):
    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    service = FakeLattesRuntime()
    adapter = FakeDatasetAdapter(tool_provider=service)
    monkeypatch.setattr(executor_module, "get_default_registry", lambda: FakeRegistry(adapter))
    constructed: list[object] = []

    class SpyLocalFunctionRuntime(FakeLattesRuntime):
        def __init__(self, provider: object) -> None:
            super().__init__()
            constructed.append(provider)

    monkeypatch.setattr("ctxbench.runtime.runtime.LocalFunctionRuntime", SpyLocalFunctionRuntime)
    engine = Engine()
    model = RecordingModel()
    engine._models["recording"] = model

    result = _execute_trial_runtime(_runspec_for_executor(dataset, strategy="local_function"), engine)

    assert result.status == "success"
    assert adapter.context_calls == []
    assert adapter.tool_provider_calls == 1
    assert adapter.mcp_server_calls == 0
    assert constructed == [service]
    assert model.last_request is not None
    assert model.last_request.metadata["context_obtained"] is False


def test__execute_trial_runtime_local_mcp_uses_dataset_mcp_server(monkeypatch, tmp_path):
    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")

    class FakeMCPServer:
        app = object()

    server = FakeMCPServer()
    adapter = FakeDatasetAdapter(tool_provider=FakeLattesRuntime(), mcp_server=server)
    monkeypatch.setattr(executor_module, "get_default_registry", lambda: FakeRegistry(adapter))
    constructed: list[object] = []

    def fake_for_local_server(mcp_server: object) -> FakeLattesRuntime:
        constructed.append(mcp_server)
        return FakeLattesRuntime()

    monkeypatch.setattr("ctxbench.runtime.runtime.MCPRuntime.for_local_server", staticmethod(fake_for_local_server))
    engine = Engine()
    model = RecordingModel()
    engine._models["recording"] = model

    result = _execute_trial_runtime(_runspec_for_executor(dataset, strategy="local_mcp"), engine)

    assert result.status == "success"
    assert adapter.context_calls == []
    assert adapter.tool_provider_calls == 0
    assert adapter.mcp_server_calls == 1
    assert constructed == [server]
    assert model.last_request is not None
    assert model.last_request.metadata["context_obtained"] is False
    events = result.trace.aiTrace.get("events", [])
    assert any(event["name"] == "strategy.local_mcp.execute" for event in events)
    assert not any(event["name"] == "strategy.local_function.execute" for event in events)


def test__execute_trial_runtime_remote_mcp_does_not_call_tool_provider(monkeypatch, tmp_path):
    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    adapter = FakeDatasetAdapter(tool_provider=FakeLattesRuntime())
    monkeypatch.setattr(executor_module, "get_default_registry", lambda: FakeRegistry(adapter))
    monkeypatch.setattr("ctxbench.runtime.runtime.MCPRuntime.from_config", classmethod(lambda cls, config: FakeLattesRuntime()))
    engine = Engine()
    model = RecordingModel()
    engine._models["recording"] = model

    result = _execute_trial_runtime(
        _runspec_for_executor(
            dataset,
            strategy="remote_mcp",
            params={"mcp_server": {"server_url": "https://example.test/mcp"}},
        ),
        engine,
    )

    assert result.status == "success"
    assert adapter.context_calls == []
    assert adapter.tool_provider_calls == 0
    assert adapter.mcp_server_calls == 0
    assert model.last_request is not None
    assert model.last_request.metadata["context_obtained"] is False
    assert "dataset_tool_provider" not in model.last_request.metadata
    events = result.trace.aiTrace.get("events", [])
    assert any(event["name"] == "strategy.remote_mcp.execute" for event in events)
    assert not any(event["name"] == "strategy.local_mcp.execute" for event in events)


def test__execute_trial_runtime_local_function_missing_provider_raises(monkeypatch, tmp_path):
    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    adapter = FakeDatasetAdapter(tool_provider=None)
    monkeypatch.setattr(executor_module, "get_default_registry", lambda: FakeRegistry(adapter))

    with pytest.raises(CapabilityUnavailableError):
        _execute_trial_runtime(_runspec_for_executor(dataset, strategy="local_function"), Engine())


def test__execute_trial_runtime_local_mcp_missing_server_raises(monkeypatch, tmp_path):
    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    adapter = FakeDatasetAdapter(tool_provider=FakeLattesRuntime(), mcp_server=None)
    monkeypatch.setattr(executor_module, "get_default_registry", lambda: FakeRegistry(adapter))

    with pytest.raises(CapabilityUnavailableError, match="mcp_server capability"):
        _execute_trial_runtime(_runspec_for_executor(dataset, strategy="local_mcp"), Engine())

    assert adapter.tool_provider_calls == 0
    assert adapter.mcp_server_calls == 1


def test__execute_trial_runtime_remote_mcp_missing_config_raises_without_tool_provider(monkeypatch, tmp_path):
    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    adapter = FakeDatasetAdapter(tool_provider=FakeLattesRuntime())
    monkeypatch.setattr(executor_module, "get_default_registry", lambda: FakeRegistry(adapter))

    with pytest.raises(CapabilityUnavailableError, match="execution MCP server settings"):
        _execute_trial_runtime(_runspec_for_executor(dataset, strategy="remote_mcp"), Engine())

    assert adapter.tool_provider_calls == 0
    assert adapter.mcp_server_calls == 0


def test_engine_inline_execution_records_prompt_trace_and_usage():
    engine = Engine()
    model = RecordingModel()
    engine._models["recording"] = model

    result = engine.execute(make_request(provider_name="recording"))

    assert result.answer == "3"
    assert result.usage == {
        "inputTokens": 11,
        "outputTokens": 1,
        "totalTokens": 12,
        "cachedInputTokens": 4,
        "cacheReadInputTokens": 4,
        "knownTotalTokens": 12,
        "totalTokensProvenance": "derived",
        "usageCompleteness": "complete",
    }


def test_trace_preserves_known_partial_usage_without_reporting_it_as_complete():
    trace = TraceCollector()
    trace.record_model_call(duration_ms=1, input_tokens=10, output_tokens=2, total_tokens=12,
                            metadata={"provider": "mock"}, provider="mock")
    trace.record_model_call(duration_ms=1, input_tokens=5, output_tokens=None, total_tokens=None,
                            metadata={"provider": "recording"}, provider="recording")

    metrics = trace.to_trace().metrics
    assert metrics.totalTokens is None
    assert metrics.knownTotalTokens == 17
    assert metrics.usageCompleteness == "partial"
    assert metrics.totalTokensProvenance == "unavailable"


def test_failed_model_attempt_retains_measured_time_and_unknown_usage():
    class FailingModel(ModelAdapter):
        def generate(self, model_input, request, trace=None):
            raise TimeoutError("provider timeout")

    engine = Engine()
    engine._models["failing"] = FailingModel()
    result = engine.execute(make_request(provider_name="failing"))

    metrics = result.trace["metrics"]
    assert metrics["modelAttempts"] == 1
    assert metrics["failedModelAttempts"] == 1
    assert metrics["modelAttemptDurationMs"] is not None
    assert metrics["usageCompleteness"] == "unavailable"
    assert metrics["totalTokens"] is None


def test_classify_provider_error_treats_taskgroup_as_transient():
    from ctxbench.ai.rate_control import classify_provider_error

    info = classify_provider_error("google", RuntimeError("unhandled errors in a TaskGroup (1 sub-exception)"))

    assert info.kind == "transient"


def test_engine_error_trace_records_normalized_failure_category():
    engine = Engine()
    result = engine.execute(make_request(params={"context_limit_tokens": 1}))
    error = next(event for event in result.trace["events"] if event["type"] == "error")
    assert error["metadata"]["category"] == "context_overflow"
    assert error["metadata"]["exceptionType"] == "RuntimeError"

    class FailingModel(ModelAdapter):
        def generate(self, model_input, request, trace=None):
            raise RuntimeError("opaque provider failure")

    engine._models["mock"] = FailingModel()
    unknown = engine.execute(make_request())
    unknown_error = next(event for event in unknown.trace["events"] if event["type"] == "error")
    assert unknown_error["metadata"]["category"] == "provider_error"


def test_engine_local_function_uses_resource_tools_and_records_calls():
    runtime = FakeLattesRuntime()
    engine = Engine(tool_runtime_factories={"local_function": lambda: runtime})
    model = ScriptedToolModel(
        [
            ModelResponse(
                requested_tool_calls=[ToolCall(name="get_publications", arguments={"lattes_id": "cv-demo", "start_year": 2020})],
                duration_ms=5,
                input_tokens=10,
                output_tokens=0,
                total_tokens=10,
            ),
            ModelResponse(
                text="Software engineering",
                duration_ms=6,
                input_tokens=4,
                output_tokens=2,
                total_tokens=6,
            ),
        ]
    )
    engine._models["scripted"] = model

    result = engine.execute(make_request(provider_name="scripted", strategy_name="local_function"))

    assert result.answer == "Software engineering"
    assert runtime.calls == [("get_publications", {"lattes_id": "cv-demo", "start_year": 2020})]
    assert "# Instance ID:\ncv-demo" in model.inputs[0].prompt
    assert "Researcher Lattes ID:" not in model.inputs[0].prompt
    assert result.trace["metrics"]["mcpToolCalls"] == 1


def test_engine_resolves_remote_mcp_and_keeps_local_mcp_distinct():
    engine = Engine(tool_runtime_factories={
        "remote_mcp": lambda: FakeLattesRuntime(),
        "local_mcp": lambda: FakeLattesRuntime(),
    })

    remote_strategy, remote_runtime = engine._resolve_strategy("remote_mcp")
    local_strategy, local_runtime = engine._resolve_strategy("local_mcp")

    assert type(remote_strategy).__name__ == "MCPStrategy"
    assert remote_runtime is not None
    assert type(local_strategy).__name__ == "LocalMCPStrategy"
    assert local_runtime is not None
    remote_runtime.close()
    local_runtime.close()


def test_engine_rejects_unknown_provider_and_mock_tool_strategy():
    engine = Engine()
    unknown = engine.execute(make_request(provider_name="openai-compatible"))
    unsupported = engine.execute(make_request(provider_name="mock", strategy_name="remote_mcp"))
    assert "Unknown provider" in (unknown.error or "")
    assert "does not support tool calling" in (unsupported.error or "")


def test_engine_resolves_only_explicit_provider_aliases():
    engine = Engine()
    assert isinstance(engine._resolve_model("openai", "gpt-5").delegate, OpenAIModel)
    assert isinstance(engine._resolve_model("claude", "claude-sonnet").delegate, ClaudeModel)
    assert isinstance(engine._resolve_model("google", "gemini-flash").delegate, GeminiModel)


def test_remote_mcp_runtime_applies_operation_allow_list(monkeypatch):
    from ctxbench.ai.runtime import MCPRuntime

    runtime = MCPRuntime.from_config({
        "server_url": "https://example.test/mcp",
        "allowed_operations": ["lookup"],
    })

    async def list_tools():
        return [ToolSpec(name="lookup"), ToolSpec(name="delete")]

    async def call_tool(name, arguments):
        return ToolResult(name=name, content="ok")

    monkeypatch.setattr(runtime, "_list_tools_async", list_tools)
    monkeypatch.setattr(runtime, "_call_tool_async", call_tool)
    assert [tool.name for tool in runtime.list_tools()] == ["lookup"]
    with pytest.raises(ValueError, match="not allowed"):
        runtime.call_tool("delete", {})
    assert runtime.call_tool("lookup", {}).content == "ok"


def test_trace_collector_recognizes_remote_mcp_strategy_span():
    trace = TraceCollector()

    with trace.span("strategy.remote_mcp.execute", "strategy.remote_mcp.execute"):
        pass

    serialized = trace.to_trace().model_dump(mode="json")

    assert serialized["metrics"]["strategyDurationMs"] is not None
    assert any(event["name"] == "strategy.remote_mcp.execute" for event in serialized["events"])
    assert not any(event["name"] == "strategy.mcp.execute" for event in serialized["events"])


def test_engine_rejects_bare_mcp_strategy_name():
    engine = Engine()

    with pytest.raises(ValueError, match="Unknown strategy: mcp"):
        engine._resolve_strategy("mcp")


def test_experiment_validation_rejects_bare_mcp_strategy_factor():
    with pytest.raises(ValueError, match="unknown strategy: mcp"):
        Experiment.model_validate(
            {
                "id": "exp-test",
                "output": "outputs",
                "dataset": "/tmp/dataset",
                "scope": {"instances": [], "tasks": []},
                "factors": {"model": [{"provider": "mock", "name": "mock"}], "configuration": ['mcp-json']},
                "configurations": {'mcp-json': {'strategy': 'mcp', 'representation': 'json', 'surface': 'full'}},
                "surfaces": {"full": {"type": "full_context"}},
            }
        )


def test_runspec_model_validate_rejects_bare_mcp_strategy_in_public_record():
    with pytest.raises(ValueError, match="unknown strategy: mcp"):
        TrialSpec.model_validate(
            {
                "trialId": "trial-1",
                "experimentId": "exp-1",
                "taskId": "q_year",
                "taskStatement": "In which year did the researcher obtain their PhD?",
                "dataset": {"root": "/tmp/dataset"},
                "instanceId": "cv-demo",
                "provider": "mock",
                "model": "mock",
                "modelId": "mock",
                "strategy": "mcp",
                "representation": "json",
                "surface": "full",
                "configurationId": "inline-json",
                "params": {},
                "repeatIndex": 1,
                "trace": {"enabled": False, "writeFiles": True, "save_raw_response": False, "save_tool_calls": False, "save_usage": False, "save_errors": False},
                "artifacts": {"writeJsonl": True, "writeIndividualJson": False},
                "metadata": {
                    "canonicalId": "exp-1|q_year|cv-demo|mock|mock|mcp|json|1",
                    "taskId": "q_year",
                    "instanceId": "cv-demo",
                    "provider": "mock",
                    "modelId": "mock",
                    "modelName": "mock",
                    "strategy": "mcp",
                    "representation": "json",
                    "surface": "full",
                    "configurationId": "inline-json",
                    "repeatIndex": 1,
                },
            }
        )


def test_runresult_model_validate_rejects_bare_mcp_strategy_in_public_record():
    with pytest.raises(ValueError, match="unknown strategy: mcp"):
        TrialResult.model_validate(
            {
                "trialId": "trial-1",
                "experimentId": "exp-1",
                "taskId": "q_year",
                "taskStatement": "In which year did the researcher obtain their PhD?",
                "dataset": {"root": "/tmp/dataset"},
                "instanceId": "cv-demo",
                "provider": "mock",
                "model": "mock",
                "modelId": "mock",
                "strategy": "mcp",
                "representation": "json",
                "surface": "full",
                "configurationId": "inline-json",
                "repeatIndex": 1,
                "status": "success",
                "response": "2018",
                "timing": {"startedAt": "2026-01-01T00:00:00Z", "finishedAt": "2026-01-01T00:00:01Z", "durationMs": 1000},
                "usage": {},
                "metricsSummary": {},
                "metadata": {
                    "canonicalId": "exp-1|q_year|cv-demo|mock|mock|mcp|json|1",
                    "taskId": "q_year",
                    "instanceId": "cv-demo",
                    "provider": "mock",
                    "modelId": "mock",
                    "modelName": "mock",
                    "strategy": "mcp",
                    "representation": "json",
                    "surface": "full",
                    "configurationId": "inline-json",
                    "repeatIndex": 1,
                },
            }
        )


def test_evaluate_judge_persists_rating_and_justification(monkeypatch):
    from ctxbench.benchmark import evaluation as evaluation_module

    def fake_judge_request(**kwargs):
        config = kwargs["config"]
        return (
            {
                "correctness": {"rating": "meets", "justification": f"Consistent according to {config.model}."},
                "completeness": {"rating": "partially meets", "justification": f"Partial according to {config.model}."},
            },
            EvaluationJudgeInfo(used=True, role="judge", provider=config.provider, model=config.model),
            EvaluationTrace(),
        )

    monkeypatch.setattr(evaluation_module, "_judge_request", fake_judge_request)

    details, judge_info, _ = _evaluate_judge(
        result=type("R", (), {"configurationId": "inline-json", "representation": "json", "response": "Answer", "trialId": "run-1", "experimentId": "exp-1", "instanceId": "cv-demo", "taskId": "q_summary"})(),
        task_statement="Task?",
        context_payload={"summary": "Ground truth answer."},
        judges=make_experiment().evaluation.judges,
        engine=Engine(),
    )

    assert details["outcome"]["correctness"]["rating"] == "meets"
    assert details["outcome"]["completeness"]["rating"] == "partial"
    assert details["outcome"]["correctness"]["agreement"] is True
    assert details["outcome"]["completeness"]["agreement"] is True
    assert len(details["judges"]) == 1
    assert judge_info.used is True


def test_evaluate_judge_aggregates_multiple_judges(monkeypatch):
    from ctxbench.benchmark import evaluation as evaluation_module

    experiment = Experiment.model_validate(
        {
            "id": "exp-test",
            "output": "outputs",
            "dataset": str((Path.cwd() / "datasets" / "lattes").resolve()),
            "scope": {"instances": [], "tasks": []},
            "factors": {"model": [{"provider": "mock", "name": "mock"}], "configuration": ['inline-json']},
            "configurations": {'inline-json': {'strategy': 'inline', 'representation': 'json', 'surface': 'full'}},
            "surfaces": {"full": {"type": "full_context"}},
            "evaluation": {
                "enabled": True,
                "judges": [
                    {"provider": "mock", "model": "judge-a", "temperature": 0},
                    {"provider": "mock", "model": "judge-b", "temperature": 0},
                ],
            },
        }
    )

    def fake_judge_request(**kwargs):
        config = kwargs["config"]
        if config.model == "judge-a":
            return (
                {
                    "correctness": {"rating": "meets", "justification": "A says correct."},
                    "completeness": {"rating": "partially meets", "justification": "A says partial."},
                },
                EvaluationJudgeInfo(used=True, role="judge", provider=config.provider, model=config.model),
                EvaluationTrace(),
            )
        return (
            {
                "correctness": {"rating": "does not meet", "justification": "B says incorrect."},
                "completeness": {"rating": "partially meets", "justification": "B says partial."},
            },
            EvaluationJudgeInfo(used=True, role="judge", provider=config.provider, model=config.model),
            EvaluationTrace(),
        )

    monkeypatch.setattr(evaluation_module, "_judge_request", fake_judge_request)

    details, judge_info, _ = _evaluate_judge(
        result=type("R", (), {"configurationId": "inline-json", "representation": "json", "response": "Answer", "trialId": "run-1", "experimentId": "exp-1", "instanceId": "cv-demo", "taskId": "q_summary"})(),
        task_statement="Task?",
        context_payload={"summary": "Ground truth answer."},
        judges=experiment.evaluation.judges,
        engine=Engine(),
    )

    assert details["outcome"]["correctness"]["rating"] == "meets"
    assert details["outcome"]["correctness"]["agreement"] is False
    assert details["outcome"]["completeness"]["rating"] == "partial"
    assert details["outcome"]["completeness"]["agreement"] is True
    assert len(details["judges"]) == 2
    assert judge_info.used is True


def test_judge_request_injects_structured_output_schema():
    from ctxbench.benchmark.evaluation import _judge_request

    engine = Engine()
    model = RecordingJudgeModel()
    engine._models["openai"] = model

    payload, judge_info, _ = _judge_request(
        config=type(
            "Cfg",
            (),
            {
                "provider": "openai",
                "model": "recording_judge",
                "temperature": 0,
                "params": {"max_tokens": 256, "top_p": 0.4},
            },
        )(),
        prompt="Judge this response.",
        response_text="The candidate response.",
        trial_id="run-1",
        exp_id="exp-1",
        instance_id="cv-demo",
        task_id="q_summary",
        task_statement="Task?",
        evaluation_evidence='{"summary":"Research summary"}',
        engine=engine,
    )

    assert payload is not None
    assert judge_info.used is True
    assert model.last_request is not None
    assert model.last_request.params["structured_output"]["schema"]["type"] == "object"
    assert model.last_request.params["structured_output"]["schema"]["required"] == ["correctness", "completeness"]
    assert model.last_request.params["prompt_cache_key"].startswith("jud:ctx:")
    assert model.last_request.params["max_tokens"] == 256
    assert model.last_request.params["top_p"] == 0.4


def test__execute_trial_runtime_persists_metrics_summary_for_client_remote_mcp(monkeypatch, tmp_path):
    dataset = write_mock_dataset(tmp_path / "dataset")
    runspec = TrialSpec.model_validate(
        {
            "trialId": "run-1",
            "experimentId": "exp-1",
            "dataset": dataset.model_dump(mode="json"),
            "taskId": "q_year",
            "instanceId": "cv-demo",
            "provider": "recording",
            "model": "recording",
            "strategy": "remote_mcp",
            "representation": "json",
            "surface": "ops",
            "surfaceSpec": {"type": "operations", "operations": ["get_evidence"]},
            "configurationId": "inline-json",
            "repeatIndex": 1,
            "params": {"mcp_server": {"server_url": "https://example.test/mcp"}},
            "trace": {"enabled": True},
            "metadata": {
                "canonicalId": "exp-1|q_year|cv-demo|recording|recording|remote_mcp|json|1",
                "taskId": "q_year",
                "instanceId": "cv-demo",
                "provider": "recording",
                "modelName": "recording",
                "strategy": "remote_mcp",
                "representation": "json",
                "surface": "ops",
                "surfaceSpec": {"type": "operations", "operations": ["get_evidence"]},
                "configurationId": "inline-json",
                "repeatIndex": 1,
            },
        }
    )

    monkeypatch.setattr("ctxbench.runtime.runtime.MCPRuntime.from_config", classmethod(lambda cls, config: FakeLattesRuntime()))
    engine = Engine(tool_runtime_factories={"remote_mcp": lambda: FakeLattesRuntime()})
    engine._models["recording"] = RecordingModel()
    result = _execute_trial_runtime(runspec, engine)

    assert isinstance(result.response, str)
    assert result.metricsSummary["toolCalls"] == 0
    assert result.metricsSummary["functionCalls"] == 0
    assert result.metricsSummary["inputTokens"] is not None
    events = result.trace.aiTrace.get("events", [])
    assert any(event["name"] == "strategy.remote_mcp.execute" for event in events)
    assert not any(event["name"] == "strategy.mcp.execute" for event in events)
    assert result.trace.aiTrace.get("metrics", {}).get("strategyDurationMs") is not None
    assert result.metricsSummary["totalDurationMs"] == result.timing.durationMs
    assert result.metricsSummary["totalDurationProvenance"] == "measured"
    assert result.metricsSummary["modelAttempts"] == 1

    no_trace_runspec = runspec.model_copy(deep=True)
    no_trace_runspec.trace.enabled = False
    no_trace_result = _execute_trial_runtime(no_trace_runspec, engine)
    assert no_trace_result.trace.aiTrace == {}
    assert no_trace_result.metricsSummary["modelAttempts"] == 1
    assert no_trace_result.metricsSummary["totalDurationMs"] == no_trace_result.timing.durationMs

    class FailingModel(ModelAdapter):
        def generate(self, model_input, request, trace=None):
            raise TimeoutError("provider timeout")

    failing_engine = Engine()
    failing_engine._models["broken"] = FailingModel()
    failed_spec = no_trace_runspec.model_copy(update={"provider": "broken"})
    failed_result = _execute_trial_runtime(failed_spec, failing_engine)
    assert failed_result.status == "error"
    assert failed_result.metricsSummary["failedModelAttempts"] == 1
    assert failed_result.metricsSummary["totalTokens"] is None
    assert failed_result.metricsSummary["usageCompleteness"] == "unavailable"


def test__execute_trial_runtime_injects_openai_inline_prompt_cache_key(tmp_path):
    dataset = write_mock_dataset(tmp_path / "dataset")
    runspec = TrialSpec.model_validate(
        {
            "trialId": "run-1",
            "experimentId": "exp-1",
            "dataset": dataset.model_dump(mode="json"),
            "taskId": "q_year",
            "taskStatement": "In which year did the researcher obtain their PhD?",
            "taskTemplate": "In which year did the researcher obtain their PhD?",
            "instanceId": "cv-demo",
            "provider": "openai",
            "model": "gpt-5.4-mini",
            "strategy": "inline",
            "representation": "html",
            "surface": "full",
            "surfaceSpec": {"type": "full_context"},
            "configurationId": "inline-html",
            "repeatIndex": 1,
            "params": {},
            "metadata": {
                "canonicalId": "exp-1|q_year|cv-demo|openai|gpt-5.4-mini|inline|html|1",
                "taskId": "q_year",
                "instanceId": "cv-demo",
                "provider": "openai",
                "modelName": "gpt-5.4-mini",
                "strategy": "inline",
                "representation": "html",
                "surface": "full",
                "surfaceSpec": {"type": "full_context"},
                "configurationId": "inline-html",
                "repeatIndex": 1,
            },
        }
    )
    engine = Engine()
    model = RecordingModel()
    engine._models["openai"] = model

    _execute_trial_runtime(runspec, engine)

    assert model.last_request is not None
    cache_key = model.last_request.params["prompt_cache_key"]
    assert cache_key.startswith("inl:html:")
    assert len(cache_key) <= 64


def test_openai_model_build_payload_includes_prompt_cache_fields():
    model = OpenAIModel()
    request = AIRequest(
        question="Task?",
        context="Context",
        provider_name="openai",
        model_name="gpt-5.4-mini",
        strategy_name="inline",
        context_representation="text",
        params={
            "prompt_cache_key": "inl:html:abc123",
            "prompt_cache_retention": "24h",
        },
        metadata={},
    )
    model_input = ModelInput(system_instruction="System", prompt="Prompt")

    payload = model._build_payload(model_input, request)

    assert payload["prompt_cache_key"] == "inl:html:abc123"
    assert payload["prompt_cache_retention"] == "24h"


def test_rate_limited_model_retry_logs_structured_context(monkeypatch):
    events: list[tuple[str, str, dict[str, object]]] = []
    delegate = FlakyRateLimitModel()
    adapter = RateLimitedModelAdapter(
        delegate,
        RateControlRegistry(),
        provider_name="mock",
        model_name="mock",
        event_logger=lambda event_name, message, fields: events.append((event_name, message, fields)),
    )
    monkeypatch.setattr("ctxbench.ai.rate_control.time.sleep", lambda _seconds: None)
    request = AIRequest(
        question="Task?",
        context="Context",
        provider_name="mock",
        model_name="mock",
        strategy_name="inline",
        context_representation="json",
        params={"rate_limit": {"max_attempts": 2, "base_delay_ms": 0, "jitter": False}},
        metadata={
            "phase": "EXECUTE",
            "experimentId": "exp-1",
            "trialId": "trial-1",
            "taskId": "q_year",
            "instanceId": "cv-demo",
            "modelId": "mock",
            "modelName": "mock",
            "strategy": "inline",
            "representation": "json",
            "surface": "full",
            "surfaceSpec": {"type": "full_context"},
            "configurationId": "inline-json",
            "repeatIndex": 1,
        },
    )
    trace = TraceCollector()

    response = adapter.generate(ModelInput(prompt="Prompt"), request, trace=trace)

    assert response.text == "ok"
    started = [item for item in events if item[0] == "model.retry.started"]
    assert len(started) == 1
    fields = started[0][2]
    assert fields["level"] == "WARN"
    assert fields["phase"] == "EXECUTE"
    assert fields["attempt"] == 1
    assert fields["errorKind"] == "transient"
    assert fields["trialId"] == "trial-1"
    assert fields["taskId"] == "q_year"
    assert fields["modelId"] == "mock"
    assert fields["modelName"] == "mock"
    metrics = trace.to_trace().metrics
    assert metrics.modelAttempts == 2
    assert metrics.failedModelAttempts == 1
    assert metrics.modelAttemptDurationMs is not None
    assert metrics.usageCompleteness == "unavailable"


def test_rate_limited_model_tpm_wait_logs_info_and_logger_suppresses_without_verbose(monkeypatch):
    events: list[tuple[str, str, dict[str, object]]] = []
    def fake_acquire(self, tokens, *, on_wait=None):
        if on_wait is not None:
            on_wait(250)
        return 250

    monkeypatch.setattr("ctxbench.ai.rate_control.TokenRateLimiter.acquire", fake_acquire)
    adapter = RateLimitedModelAdapter(
        RecordingModel(),
        RateControlRegistry(),
        provider_name="mock",
        model_name="mock",
        event_logger=lambda event_name, message, fields: events.append((event_name, message, fields)),
    )
    monkeypatch.setattr("ctxbench.ai.rate_control.time.sleep", lambda _seconds: None)
    request = AIRequest(
        question="Task?",
        context="Context",
        provider_name="mock",
        model_name="mock",
        strategy_name="inline",
        context_representation="json",
        params={"rate_limit": {"tpm": 120, "estimated_output_tokens": 1}},
        metadata={"phase": "EXECUTE", "trialId": "trial-1", "taskId": "q_year"},
    )

    adapter.generate(ModelInput(prompt="Prompt"), request)

    waits = [item for item in events if item[0] == "rate_limit.tpm.wait"]
    assert waits
    assert waits[0][2]["level"] == "INFO"
    assert waits[0][2]["phase"] == "EXECUTE"
    stream = StringIO()
    logger = PhaseLogger(verbose=False, stream=stream)
    logger.event(str(waits[0][2]["level"]), str(waits[0][2]["phase"]), waits[0][0], waits[0][1], waitMs=250)
    assert stream.getvalue() == ""


def test_openai_model_request_metadata_uses_target_public_keys():
    model = OpenAIModel()
    request = AIRequest(
        question="Task?",
        context="Context",
        provider_name="openai",
        model_name="gpt-5.4-mini",
        strategy_name="inline",
        context_representation="text",
        params={},
        metadata={
            "trialId": "trial-1",
            "experimentId": "exp-1",
            "taskId": "q_summary",
            "phase": "execution",
        },
    )

    metadata = model._request_metadata(request)

    assert metadata == {
        "trialId": "trial-1",
        "experimentId": "exp-1",
        "taskId": "q_summary",
        "phase": "execution",
    }


def test_claude_model_request_metadata_uses_target_public_keys():
    model = ClaudeModel()
    request = AIRequest(
        question="Task?",
        context="Context",
        provider_name="anthropic",
        model_name="claude-sonnet",
        strategy_name="inline",
        context_representation="text",
        params={},
        metadata={
            "trialId": "trial-1",
            "experimentId": "exp-1",
            "taskId": "q_summary",
            "phase": "evaluation",
        },
    )

    metadata = model._request_metadata(request)

    assert metadata == {
        "user_id": "trialId=trial-1;experimentId=exp-1;taskId=q_summary;phase=evaluation"
    }


def test_openai_native_mcp_tools_accept_remote_mcp_and_reject_mcp():
    model = OpenAIModel()
    remote_request = AIRequest(
        question="Task?",
        context="Context",
        provider_name="openai",
        model_name="gpt-5.4-mini",
        strategy_name="remote_mcp",
        context_representation="text",
        params={"mcp_server": {"server_url": "https://example.test/mcp"}},
        metadata={},
    )

    tools = model._build_native_mcp_tools(remote_request)

    assert tools[0]["type"] == "mcp"
    assert tools[0]["server_label"] == "ctxbench-lattes"

    legacy_request = remote_request.model_copy(update={"strategy_name": "mcp"})
    with pytest.raises(ValueError, match="unknown strategy: mcp"):
        model._build_native_mcp_tools(legacy_request)


def test_claude_native_mcp_servers_accept_remote_mcp_and_reject_mcp():
    model = ClaudeModel()
    remote_request = AIRequest(
        question="Task?",
        context="Context",
        provider_name="anthropic",
        model_name="claude-sonnet",
        strategy_name="remote_mcp",
        context_representation="text",
        params={"mcp_server": {"server_url": "https://example.test/mcp"}},
        metadata={},
    )

    servers = model._build_native_mcp_servers(remote_request)

    assert servers[0]["name"] == "ctxbench-lattes"
    assert servers[0]["url"] == "https://example.test/mcp"

    legacy_request = remote_request.model_copy(update={"strategy_name": "mcp"})
    with pytest.raises(ValueError, match="unknown strategy: mcp"):
        model._build_native_mcp_servers(legacy_request)


def test_gemini_native_mcp_tool_accepts_remote_mcp_and_rejects_mcp():
    model = GeminiModel()
    remote_request = AIRequest(
        question="Task?",
        context="Context",
        provider_name="google",
        model_name="gemini-2.5-flash",
        strategy_name="remote_mcp",
        context_representation="text",
        params={"mcp_server": {"server_url": "https://example.test/mcp"}},
        metadata={},
    )

    tool = model._build_native_mcp_tool(remote_request)
    tool_payload = tool.model_dump(mode="json") if hasattr(tool, "model_dump") else tool

    assert tool_payload["mcp_servers"][0]["name"] == "ctxbench-lattes"
    assert tool_payload["mcp_servers"][0]["streamable_http_transport"]["url"] == "https://example.test/mcp"

    with pytest.raises(ValueError, match="unknown strategy: mcp"):
        model.generate(
            ModelInput(system_instruction="System", prompt="Prompt"),
            remote_request.model_copy(update={"strategy_name": "mcp"}),
        )


def test_gemini_remote_mcp_uses_client_supplied_tool_declarations(monkeypatch):
    model = GeminiModel()
    request = AIRequest(
        question="Task?",
        context="Context",
        provider_name="google",
        model_name="gemini-2.5-flash",
        strategy_name="remote_mcp",
        context_representation="text",
        params={"mcp_server": {"server_url": "https://example.test/mcp"}},
        metadata={},
    )
    from types import SimpleNamespace

    sent: dict[str, object] = {}
    response = SimpleNamespace(text="ok", candidates=[], usage_metadata=None)
    client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kwargs: (sent.update(kwargs) or response)))
    monkeypatch.setattr(model, "_create_client", lambda: client)
    monkeypatch.setattr(model, "_sdk_types", lambda: None)
    tool_input = ModelInput(
        system_instruction="System",
        prompt="Prompt",
        tools=[ToolSpec(name="lookup", description="Lookup", input_schema={"type": "object"})],
    )
    result = model.generate(tool_input, request)

    assert result.text == "ok"
    assert "mcp_servers" not in sent["config"]
    assert sent["config"]["tools"][0]["function_declarations"][0]["name"] == "lookup"


def test_mock_model_uses_task_metadata_lookup():
    model = MockModel()
    request = AIRequest(
        question="Task?",
        context='{"answers": {"q_task": "42"}}',
        provider_name="mock",
        model_name="mock",
        strategy_name="inline",
        context_representation="json",
        params={},
        metadata={"taskId": "q_task"},
    )

    response = model.generate(ModelInput(system_instruction="System", prompt="Prompt"), request)

    assert response.text == "42"


def test_build_evaluation_jobs_resolves_adapter_and_uses_evidence(monkeypatch, tmp_path):
    from ctxbench.benchmark import evaluation as evaluation_module

    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    adapter = FakeDatasetAdapter()
    registry = FakeRegistry(adapter)
    monkeypatch.setattr(evaluation_module, "get_default_registry", lambda: registry)

    jobs = build_evaluation_jobs(
        [_run_result_for_evaluation(dataset)],
        judges=[make_experiment().evaluation.judges[0]],
    )

    assert len(jobs) == 1
    assert registry.resolved == [jobs[0].result.dataset]
    assert adapter.evidence_calls == [("cv-demo", "q_year")]
    assert adapter.oracle_calls == [("cv-demo", "q_year")]
    assert jobs[0].context_payload == {
        "summary": {"title": "Summary", "content": "Researcher in software engineering."}
    }
    assert "Researcher in software engineering." in jobs[0].prompt


def test_evaluate_run_result_records_unavailable_oracle_without_using_it_in_prompt(monkeypatch, tmp_path):
    from ctxbench.benchmark import evaluation as evaluation_module

    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    adapter = FakeDatasetAdapter(oracle=ORACLE_UNAVAILABLE)
    seen: dict[str, object] = {}

    def fake_judge_request(**kwargs):
        seen.update(kwargs)
        return (
            {
                "correctness": {"rating": "meets", "justification": "supported"},
                "completeness": {"rating": "meets", "justification": "complete"},
            },
            EvaluationJudgeInfo(used=True, role="judge", provider="mock", model="mock"),
            EvaluationTrace(aiTrace={"events": []}),
        )

    monkeypatch.setattr(evaluation_module, "_judge_request", fake_judge_request)

    evaluated = evaluate_run_result(
        _run_result_for_evaluation(dataset),
        adapter,
        judges=[make_experiment().evaluation.judges[0]],
        engine=Engine(),
    )

    assert evaluated is not None
    item = evaluated.items[0]
    assert adapter.evidence_calls == [("cv-demo", "q_year")]
    assert adapter.oracle_calls == [("cv-demo", "q_year")]
    assert item.details["evidence_obtained"] is True
    assert item.details["oracle_available"] is False
    assert item.details["oracle_used"] is False
    assert item.evaluationTrace.aiTrace["metadata"]["oracle_used"] is False
    assert "oracle" not in seen
    assert "oracle" not in str(seen["prompt"]).lower()
    assert "oracle" not in str(seen["evaluation_evidence"]).lower()


def test_evaluate_run_result_records_available_oracle_but_keeps_it_out_of_prompt(monkeypatch, tmp_path):
    from ctxbench.benchmark import evaluation as evaluation_module

    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    adapter = FakeDatasetAdapter(oracle={"answer": "SECRET_ORACLE_VALUE"})
    seen: dict[str, object] = {}

    def fake_judge_request(**kwargs):
        seen.update(kwargs)
        return (
            {
                "correctness": {"rating": "meets", "justification": "supported"},
                "completeness": {"rating": "meets", "justification": "complete"},
            },
            EvaluationJudgeInfo(used=True, role="judge", provider="mock", model="mock"),
            EvaluationTrace(),
        )

    monkeypatch.setattr(evaluation_module, "_judge_request", fake_judge_request)

    evaluated = evaluate_run_result(
        _run_result_for_evaluation(dataset),
        adapter,
        judges=[make_experiment().evaluation.judges[0]],
        engine=Engine(),
    )

    assert evaluated is not None
    item = evaluated.items[0]
    assert item.details["oracle_available"] is True
    assert item.details["oracle_used"] is False
    assert item.evaluationTrace.aiTrace["metadata"]["oracle_available"] is True
    assert "SECRET_ORACLE_VALUE" not in str(seen["prompt"])
    assert "SECRET_ORACLE_VALUE" not in str(seen["evaluation_evidence"])


def test_mcp_runtime_defaults_public_server_label_to_ctxbench():
    runtime = MCPRuntime(transport="streamable_http", server_url="https://example.test/mcp")

    metadata = runtime._session_metadata()

    assert metadata["serverLabel"] == "ctxbench-lattes"
    assert metadata["serverUrl"] == "https://example.test/mcp"


def test_evaluate_run_result_skips_when_context_block_missing(tmp_path):
    # Add a task whose contextBlocks references a block that doesn't exist in blocks.json
    dataset_root = tmp_path / "dataset"
    dataset = write_mock_dataset(dataset_root)
    tasks_path = dataset_root / "tasks.json"
    tasks = json.loads(tasks_path.read_text(encoding="utf-8"))
    tasks["tasks"].append({
        "id": "q_missing",
        "statement": "What is the missing answer?",
        "tags": [],
        "validation": {"type": "judge"},
        "contextBlocks": ["nonexistent_block"],
    })
    tasks_path.write_text(json.dumps(tasks), encoding="utf-8")
    instances_path = dataset_root / "tasks.instance.json"
    instances = json.loads(instances_path.read_text(encoding="utf-8"))
    instances["instances"][0]["tasks"].append({"id": "q_missing"})
    instances_path.write_text(json.dumps(instances), encoding="utf-8")

    provider = LocalDatasetPackage.from_dataset(dataset)
    events: list[tuple[str, str, dict[str, object]]] = []
    result = TrialResult.model_validate(
        {
            "trialId": "run-skip",
            "experimentId": "exp-1",
            "dataset": dataset.model_dump(mode="json"),
            "taskId": "q_missing",
            "taskStatement": "What is the missing answer?",
            "taskTemplate": "What is the missing answer?",
            "taskTags": [],
            "validationType": "judge",
            "contextBlocks": [],
            "parameters": {},
            "instanceId": "cv-demo",
            "provider": "mock",
            "model": "mock",
            "strategy": "inline",
                "representation": "json",
                "surface": "full",
                "surfaceSpec": {"type": "full_context"},
                "configurationId": "inline-json",
            "repeatIndex": 1,
            "response": "unknown",
            "status": "success",
            "timing": {
                "startedAt": "2026-01-01T00:00:00Z",
                "finishedAt": "2026-01-01T00:00:01Z",
                "durationMs": 1000,
            },
            "usage": {},
            "metricsSummary": {},
            "trace": {},
            "metadata": {
                "canonicalId": "exp-1|q_missing|cv-demo|mock|mock|inline|json|1",
                "taskId": "q_missing",
                "instanceId": "cv-demo",
                "provider": "mock",
                "modelName": "mock",
                "strategy": "inline",
                "representation": "json",
                "surface": "full",
                "surfaceSpec": {"type": "full_context"},
                "configurationId": "inline-json",
                "repeatIndex": 1,
            },
        }
    )

    evaluated = evaluate_run_result(
        result,
        provider,
        judges=[make_experiment().evaluation.judges[0]],
        engine=Engine(),
        event_logger=lambda label, message, fields: events.append((label, message, fields)),
    )

    assert evaluated is not None
    item = evaluated.items[0]
    assert item.status == "skipped"
    assert "nonexistent_block" in item.details.get("error", "")
    artifact = item.to_persisted_artifact()
    assert artifact["trialId"] == "run-skip"
    assert artifact["taskId"] == "q_missing"
    assert artifact["status"] == "skipped"
    assert artifact["judgeCount"] == 0
    assert any(
        label == "evaluation.job.skipped" and fields.get("taskId") == "q_missing"
        for label, _message, fields in events
    )


def test_openai_model_extracts_cache_metadata():
    class UsageDetails:
        def __init__(self, cached_tokens: int) -> None:
            self.cached_tokens = cached_tokens

    class Usage:
        def __init__(self) -> None:
            self.input_tokens = 100
            self.output_tokens = 10
            self.total_tokens = 110
            self.input_tokens_details = UsageDetails(cached_tokens=64)
            self.prompt_tokens_details = [{"type": "cached_tokens", "token_count": 64}]
            self.cache_tokens_details = {"cached_tokens": 64}
            self.cached_content_token_count = 64

    class Response:
        def __init__(self) -> None:
            self.usage = Usage()
            self.output_text = "ok"
            self.output = []

    model = OpenAIModel()
    metadata = model._extract_cache_metadata(Response())

    assert metadata == {
        "cache": {
            "input_tokens_details": {"cached_tokens": 64},
            "prompt_tokens_details": [{"type": "cached_tokens", "token_count": 64}],
            "cache_tokens_details": {"cached_tokens": 64},
            "cached_content_token_count": 64,
        }
    }


def test_openai_model_extracts_cached_input_tokens():
    class UsageDetails:
        def __init__(self, cached_tokens: int) -> None:
            self.cached_tokens = cached_tokens

    class Usage:
        def __init__(self) -> None:
            self.input_tokens_details = UsageDetails(cached_tokens=64)

    class Response:
        def __init__(self) -> None:
            self.usage = Usage()

    assert OpenAIModel()._extract_cached_input_tokens(Response()) == 64


def test_claude_model_extracts_cache_usage():
    class Usage:
        def __init__(self) -> None:
            self.cache_read_input_tokens = 100
            self.cache_creation_input_tokens = 25

    class Response:
        def __init__(self) -> None:
            self.usage = Usage()

    assert ClaudeModel()._extract_cache_usage(Response()) == (100, 25)


def test_gemini_model_extracts_cached_input_tokens():
    class UsageMetadata:
        def __init__(self) -> None:
            self.cached_content_token_count = 42

    class Response:
        def __init__(self) -> None:
            self.usage_metadata = UsageMetadata()

    assert GeminiModel()._extract_cached_input_tokens(Response()) == 42


class EchoMcpConfigModel(RecordingModel):
    def generate(self, model_input: ModelInput, request: AIRequest, trace: TraceCollector | None = None) -> ModelResponse:
        self.last_request = request
        config = request.params["mcp_server"]
        return ModelResponse(text=f"3 {config['auth_token']}", raw_response={"tools": [config]},
                             input_tokens=11, output_tokens=1, total_tokens=12)


def test__execute_trial_runtime_resolves_mcp_credentials_only_in_the_request_and_redacts_echoes(monkeypatch, tmp_path):
    secret = "s3cr3t-token-value-0123456789"
    monkeypatch.setenv("CTXBENCH_TEST_MCP_TOKEN", secret)
    dataset = ExperimentDataset(root=str((tmp_path / "dataset").resolve()), id="ctxbench/fake", version="0.1.0")
    monkeypatch.setattr(executor_module, "get_default_registry", lambda: FakeRegistry(FakeDatasetAdapter()))
    monkeypatch.setattr("ctxbench.runtime.runtime.MCPRuntime.from_config", classmethod(lambda cls, config: FakeLattesRuntime()))
    engine = Engine()
    model = EchoMcpConfigModel()
    engine._models["recording"] = model
    config = {"server_url": "https://example.test/mcp", "auth_token": "${CTXBENCH_TEST_MCP_TOKEN}",
              "headers": {"X-Api-Key": "Bearer ${CTXBENCH_TEST_MCP_TOKEN}", "X-MCP-Delay-Ms": "500"}}
    runspec = _runspec_for_executor(dataset, strategy="remote_mcp", params={"mcp_server": config})
    runspec.trace.save_raw_response = True

    result = _execute_trial_runtime(runspec, engine)

    assert model.last_request.params["mcp_server"]["auth_token"] == secret
    assert model.last_request.params["mcp_server"]["headers"]["X-Api-Key"] == f"Bearer {secret}"
    assert runspec.params["mcp_server"] == config
    persisted = result.model_dump_json()
    assert secret not in persisted
    assert result.response == "3 [REDACTED]"
    assert result.trace.rawResponse["tools"][0]["headers"] == {"X-Api-Key": "[REDACTED]", "X-MCP-Delay-Ms": "500"}


def test_plan_params_keep_mcp_credential_placeholders_and_check_them(monkeypatch):
    from ctxbench.util.env import resolve_plan_params

    monkeypatch.setenv("CTXBENCH_TEST_MCP_URL", "https://example.test/mcp")
    monkeypatch.setenv("CTXBENCH_TEST_MCP_TOKEN", "s3cr3t")
    params = {"model_name": "m", "mcp_server": {"server_url": "${CTXBENCH_TEST_MCP_URL}",
                                                "auth_token": "${CTXBENCH_TEST_MCP_TOKEN}",
                                                "headers": {"Authorization": "Bearer ${CTXBENCH_TEST_MCP_TOKEN}"}}}
    resolved = resolve_plan_params(params)
    assert resolved["mcp_server"] == {**params["mcp_server"], "server_url": "https://example.test/mcp"}
    monkeypatch.delenv("CTXBENCH_TEST_MCP_TOKEN")
    with pytest.raises(ValueError, match="CTXBENCH_TEST_MCP_TOKEN"):
        resolve_plan_params(params)


def _error_category(result) -> str:
    return next(event for event in result.trace["events"] if event["type"] == "error")["metadata"]["category"]


def test_engine_error_category_comes_from_the_layer_that_failed():
    tool_request = ModelResponse(
        requested_tool_calls=[ToolCall(name="get_profile", arguments={"lattes_id": "cv-demo"})],
        duration_ms=1, input_tokens=1, output_tokens=0, total_tokens=1,
    )

    class BrokenRuntime(FakeLattesRuntime):
        def call_tool(self, name, arguments):
            # Wording that looks like a provider failure must not change the category.
            raise RuntimeError("429 rate limit: maximum context length exceeded")

    engine = Engine(tool_runtime_factories={"local_function": BrokenRuntime})
    engine._models["scripted"] = ScriptedToolModel([tool_request])
    tool_failure = engine.execute(make_request(provider_name="scripted", strategy_name="local_function"))
    assert _error_category(tool_failure) == "tool_error"

    engine = Engine(tool_runtime_factories={"local_function": FakeLattesRuntime})
    engine._models["scripted"] = ScriptedToolModel([tool_request, tool_request])
    step_limit = engine.execute(make_request(provider_name="scripted", strategy_name="local_function",
                                             params={"max_steps": 2}))
    assert _error_category(step_limit) == "step_limit"

    unsupported = Engine(tool_runtime_factories={"local_function": FakeLattesRuntime}).execute(
        make_request(strategy_name="local_function"))
    assert _error_category(unsupported) == "capability_unavailable"

    not_a_provider_failure = Engine().execute(make_request(provider_name="no-such-provider"))
    assert _error_category(not_a_provider_failure) == "unknown"


def test_engine_classifies_context_overflow_whose_token_count_contains_429():
    request = make_request(context=" ".join(["word"] * 1420), params={"context_limit_tokens": 5})
    result = Engine().execute(request)
    assert "429" in result.error
    assert _error_category(result) == "context_overflow"


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_provider_adapters_preserve_three_round_tool_history(monkeypatch, provider):
    from ctxbench.ai.models.base import AIRequest, ModelInput, ToolCall, ToolResult, ToolSpec

    from types import SimpleNamespace as NS

    request = AIRequest(
        question="Use all evidence", context="", provider_name=provider, model_name="offline",
        strategy_name="local_function", context_representation="json",
    )
    tool = ToolSpec(name="lookup", input_schema={"type": "object"})
    responses = []
    for call_id, query in (("call-a", "A"), ("call-b", "B"), (None, None)):
        if provider == "claude":
            content = ([NS(type="tool_use", id=call_id, name="lookup", input={"query": query})]
                       if query is not None else [NS(type="text", text="final")])
            responses.append(NS(content=content, usage=None))
        else:
            parts = ([NS(function_call=NS(id=call_id, name="lookup", args={"query": query}))]
                     if query is not None else [NS(text="final")])
            responses.append(NS(candidates=[NS(content=NS(role="model", parts=parts))]))

    payloads = []
    def invoke(**payload):
        payloads.append(payload)
        return responses[len(payloads) - 1]

    if provider == "claude":
        adapter = ClaudeModel()
        monkeypatch.setattr(adapter, "_create_client", lambda: NS(beta=NS(messages=NS(create=invoke))))
    else:
        adapter = GeminiModel()
        monkeypatch.setattr(adapter, "_create_client", lambda: NS(models=NS(generate_content=invoke)))
        monkeypatch.setattr(adapter, "_sdk_types", lambda: None)

    model_input = ModelInput(prompt="Use all evidence", tools=[tool])
    first = adapter.generate(model_input, request)
    model_input = ModelInput(prompt="Use all evidence", tools=[tool],
        previous_tool_calls=first.requested_tool_calls,
        tool_results=[ToolResult(name="lookup", tool_call_id="call-a", content="evidence-A")],
        continuation_state=first.continuation_state)
    second = adapter.generate(model_input, request)
    model_input = ModelInput(prompt="Use all evidence", tools=[tool],
        previous_tool_calls=second.requested_tool_calls,
        tool_results=[ToolResult(name="lookup", tool_call_id="call-b", content="evidence-B")],
        continuation_state=second.continuation_state)
    adapter.generate(model_input, request)

    third_payload = payloads[2]
    transcript = json.dumps(third_payload.get("messages", third_payload.get("contents")), default=str)
    assert transcript.count("Use all evidence") == 1
    assert transcript.count("evidence-A") == 1
    assert transcript.count("evidence-B") == 1
    assert transcript.index("call-a") < transcript.index("evidence-A")
    assert transcript.index("evidence-A") < transcript.index("call-b")
    assert transcript.index("call-b") < transcript.index("evidence-B")


def test_openai_continuation_history_is_not_stored_on_shared_adapter(monkeypatch):
    from ctxbench.ai.models.base import AIRequest, ModelInput
    from types import SimpleNamespace as NS

    payloads = []
    responses = [
        NS(output_text="", output=[NS(type="function_call", name="lookup", call_id="old-call", arguments="{}")]),
        NS(output_text="fresh answer", output=[]),
    ]

    def invoke(**payload):
        payloads.append(payload)
        return responses[len(payloads) - 1]

    adapter = OpenAIModel()
    monkeypatch.setattr(adapter, "_create_client", lambda: NS(responses=NS(create=invoke)))
    request = AIRequest(question="old trial", context="", provider_name="openai", model_name="offline",
        strategy_name="local_function", context_representation="json")
    old_response = adapter.generate(ModelInput(prompt="old trial"), request)
    fresh = AIRequest(question="new trial", context="", provider_name="openai", model_name="offline",
        strategy_name="local_function", context_representation="json")
    adapter.generate(ModelInput(prompt="new trial"), fresh)

    assert old_response.continuation_state
    assert payloads[1]["input"] == "new trial"
