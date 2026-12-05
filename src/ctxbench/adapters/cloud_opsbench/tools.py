"""Request-scoped access to the official, read-only diagnostic tools."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from ctxbench.ai.models.base import ToolResult, ToolSpec
from .upstream import load_upstream


class CloudOpsToolService:
    def __init__(self, *, case: Path, upstream_root: Path, allowed_operations=None) -> None:
        tools, core = load_upstream(upstream_root)
        system, category = case.parent.parent.name, case.parent.name
        registry = tools.build_tool_registry(tools.create_k8s_tools(
            str(case), system="train-ticket" if system == "trainticket" else system,
            fault_category=category))
        if allowed_operations is not None:
            selected = tuple(allowed_operations)
            if not selected or len(selected) != len(set(selected)) or set(selected) - registry.keys():
                raise ValueError("Invalid Cloud-OpsBench allowed_operations")
            registry = {name: tool for name, tool in registry.items() if name in selected}
        self._executor = core.ToolExecutor(registry)
        self._specs = [ToolSpec(name=name, description=tool.description,
                               input_schema=tool.args_schema.model_json_schema() if tool.args_schema else {
                                   "type": "object", "properties": {}})
                       for name, tool in registry.items()]
        self._closed = False

    def list_tools(self) -> list[ToolSpec]:
        self._ensure_open()
        return deepcopy(self._specs)

    def call_tool(self, name: str, arguments: dict) -> ToolResult:
        self._ensure_open()
        # Preserve upstream filtering and handler validation, including errors
        # returned as ordinary observations. Do not add JSON-schema coercion.
        outcome = self._executor.execute(name, arguments)
        return ToolResult(name=name, content=outcome["observation"] if outcome["success"] else outcome["error"],
                          is_error=not outcome["success"], metadata={"server_event": {
                              "toolName": name, "arguments": deepcopy(arguments),
                              "durationMs": max(0, int(outcome["latency"] * 1000))}})

    def close(self) -> None:
        self._closed = True

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("Cloud-OpsBench tool service is closed")
