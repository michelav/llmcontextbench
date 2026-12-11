# Version-pinned build tool and Python runtime. Update both versions and digests
# together after checking the upstream registries.
FROM docker.io/astral/uv:0.9.5@sha256:f459f6f73a8c4ef5d69f4e6fbbdb8af751d6fa40ec34b39a1ab469acd6e289b7 AS uv-tool
FROM docker.io/library/python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

COPY --from=uv-tool /uv /uvx /bin/

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/
COPY datasets/cloud-opsbench/suite-canonical-full-v2/ ./dataset/

RUN uv sync --locked --no-dev --no-editable

ENV PYTHONPATH=/app/src
EXPOSE 8080
CMD ["/app/.venv/bin/python", "-m", "ctxbench.adapters.cloud_opsbench.mcp_server", "--dataset-root", "/app/dataset", "--host", "0.0.0.0", "--port", "8080"]
