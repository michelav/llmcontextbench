#!/usr/bin/env python3
"""Offline-of-LLM MCP smoke check for an authenticated Cloud Run service."""
import argparse
import json
import os
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

PROTOCOL_VERSION = "2025-03-26"


def post(url, payload, token, *, initialized=False):
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    if initialized:
        headers["MCP-Protocol-Version"] = PROTOCOL_VERSION
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urlopen(request, timeout=45) as response:
            body = response.read().decode()
    except HTTPError as exc:
        raise RuntimeError(f"MCP HTTP {exc.code}") from exc
    if not body:
        return {}
    if body.startswith("event:"):
        body = next((line[6:].strip() for line in body.splitlines() if line.startswith("data: ")), "{}")
    return json.loads(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Cloud Run service URL, without the incident route")
    parser.add_argument("--instance", required=True)
    args = parser.parse_args()
    token = os.environ.get("CLOUD_OPSBENCH_AUTHORIZATION")
    endpoint = args.url.rstrip("/") + f"/incidents/{quote(args.instance, safe='')}/surfaces/diagnostic/mcp"
    initialize = post(endpoint, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
        "clientInfo": {"name": "cloud-run-smoke", "version": "1"}}}, token)
    if "result" not in initialize:
        raise RuntimeError("MCP initialize returned no result")
    post(endpoint, {"jsonrpc": "2.0", "method": "notifications/initialized"}, token, initialized=True)
    catalog = post(endpoint, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, token, initialized=True)
    names = [tool["name"] for tool in catalog.get("result", {}).get("tools", [])]
    if "GetAlerts" not in names:
        raise RuntimeError("GetAlerts is absent from tools/list")
    alerts = post(endpoint, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                             "params": {"name": "GetAlerts", "arguments": {}}}, token, initialized=True)
    if "result" not in alerts:
        raise RuntimeError("GetAlerts returned no result")
    print(json.dumps({"initialize": "ok", "tools": names, "GetAlerts": alerts["result"]}, indent=2))


if __name__ == "__main__":
    main()
