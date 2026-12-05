"""One stateless Streamable HTTP deployment for all release incidents."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from .package import CloudOpsBenchDatasetAdapter, TASK_ID


def create_app(package: CloudOpsBenchDatasetAdapter):
    incident: ContextVar[str] = ContextVar("cloudops_incident")
    server = Server("ctxbench-cloud-opsbench")

    def with_service(action):
        service = package.tool_provider(instance_id=incident.get())
        try:
            return action(service)
        finally:
            service.close()

    @server.list_tools()
    async def list_tools():
        specs = await asyncio.to_thread(with_service, lambda service: service.list_tools())
        return [types.Tool(name=spec.name, description=spec.description, inputSchema=spec.input_schema)
                for spec in specs]

    # The official ToolExecutor defines argument filtering and validation. MCP's
    # additional schema validation would change its errors and accepted inputs.
    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        result = await asyncio.to_thread(with_service, lambda service: service.call_tool(name, arguments))
        return types.CallToolResult(content=[types.TextContent(type="text", text=result.content)],
                                    isError=result.is_error)

    manager = StreamableHTTPSessionManager(server, stateless=True, json_response=True)

    class IncidentEndpoint:
        async def __call__(self, scope, receive, send):
            instance_id = scope["path_params"]["instance_id"]
            try:
                package._case(instance_id, TASK_ID)
            except KeyError:
                await PlainTextResponse("Unknown incident", status_code=404)(scope, receive, send)
                return
            token = incident.set(instance_id)
            try:
                await manager.handle_request(scope, receive, send)
            finally:
                incident.reset(token)

    @asynccontextmanager
    async def lifespan(app):
        async with manager.run():
            yield

    return Starlette(routes=[Route("/incidents/{instance_id}/mcp", IncidentEndpoint(),
                                   methods=["GET", "POST", "DELETE"])], lifespan=lifespan)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", required=True)
    parser.add_argument("--upstream-root", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    import uvicorn
    package = CloudOpsBenchDatasetAdapter(args.dataset_root, upstream_root=args.upstream_root)
    uvicorn.run(create_app(package), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
