#!/usr/bin/env python3
"""Compare the prepared pilot across local functions and a running HTTP MCP server."""
import argparse
import asyncio
import json
from pathlib import Path
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--pilot', type=Path, required=True)
parser.add_argument('--base-url', default='http://127.0.0.1:8000')
args_cli = parser.parse_args()
root = args_cli.pilot
base_url = args_cli.base_url.rstrip('/')
config=json.loads((root/'experiment.json').read_text())
package=CloudOpsBenchDatasetAdapter(config['dataset']['root'])
ids=config['scope']['instances']
async def main():
    calls=0
    for identifier in [*ids,ids[0]]:
        content=package.get_context(identifier,'diagnose_root_cause').content
        contract=json.loads(content['diagnostic-contract.json'])
        args={'namespace':contract['namespace'],'service_name':contract['logServices'][0]}
        for surface in ['diagnostic','evidence']:
            ops=config['surfaces'][surface]['operations']
            service=package.tool_provider(instance_id=identifier,allowed_operations=ops)
            try:
                async with streamable_http_client(f'{base_url}/incidents/{identifier}/surfaces/{surface}/mcp') as (read,write,_):
                    async with ClientSession(read,write) as client:
                        await client.initialize()
                        specs=await client.list_tools()
                        assert {t.name for t in specs.tools}==set(ops)
                        queries=[('GetRecentLogs',args),('GetErrorLogs',args),('GetClusterConfiguration',{})] if surface=='diagnostic' else [('ListEvidence',{}),('ReadEvidence',{'path':'logs.raw.json','limit':1000})]
                        for name,arguments in queries:
                            local=service.call_tool(name,arguments)
                            remote=await client.call_tool(name,arguments)
                            text=''.join(b.text for b in remote.content if b.type=='text')
                            assert (remote.isError,text)==(local.is_error,local.content),name
                            calls+=1
            finally:service.close()
    (root/'http-acceptance.json').write_text(json.dumps({'status':'passed','calls':calls,'instanceIds':ids,'datasetVersion':package.version(),'order':'A/B/A','transport':'real SDK over localhost HTTP','providerCalls':0},indent=2)+'\n')
    print('HTTP parity passed:',calls)
asyncio.run(main())
