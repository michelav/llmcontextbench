"""Inline prompt instructions must match operation prompts without changing legacy prompts."""
from pathlib import Path

import pytest

from ctxbench.adapters.repoqa.package import RepoQADatasetAdapter
from ctxbench.ai.engine import Engine
from ctxbench.ai.models.base import AIRequest, ModelAdapter, ModelResponse
from ctxbench.runtime import ProvisioningRuntime
from tests.test_runtime_instance_scope import request


class CaptureModel(ModelAdapter):
    def __init__(self):
        super().__init__()
        self.inputs = []

    def generate(self, model_input, request, trace=None):
        self.inputs.append(model_input)
        return ModelResponse(text="offline answer")


@pytest.mark.parametrize("instructions", [None, "", "  ", 17, "Return the complete function."])
def test_inline_includes_only_nonempty_text_instructions(instructions):
    model = CaptureModel()
    engine = Engine()
    engine._models["mock"] = model
    result = engine.execute(AIRequest(
        question="task", context="evidence", provider_name="mock", model_name="mock",
        strategy_name="inline", context_representation="json",
        metadata={"dataset_instructions": instructions}))
    assert not result.error
    original = "# Context:\nevidence\n\n# Task:\ntask\n"
    expected = "# Dataset Instructions\nReturn the complete function.\n\n" + original if instructions == "Return the complete function." else original
    assert model.inputs[0].prompt == expected


def test_repoqa_inline_receives_existing_dataset_instructions_and_complete_context():
    root = Path(__file__).parent / "fixtures/repoqa_tools_dataset"
    package = RepoQADatasetAdapter(root)
    instance_id, task_id = package.list_instance_ids()[0], package.list_task_ids()[0]
    model = CaptureModel()
    engine = Engine()
    engine._models["mock"] = model
    runtime_request = request("inline", instance_id=instance_id, task_id=task_id)
    result = ProvisioningRuntime(engine, package).execute(runtime_request).ai_result
    assert not result.error
    instructions = package.dataset_instructions()
    assert instructions
    assert model.inputs[0].prompt.startswith(f"# Dataset Instructions\n{instructions}\n\n# Context:\n")
    assert package.get_context(instance_id, task_id, "json").content
