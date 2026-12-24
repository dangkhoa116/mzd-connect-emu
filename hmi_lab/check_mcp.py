"""Real MCP stdio integration. --protocol-only needs no rootfs or browser."""
import argparse
import asyncio
from contextlib import AsyncExitStack
from datetime import timedelta
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent


async def client(stack):
    streams = await stack.enter_async_context(stdio_client(StdioServerParameters(
        command=sys.executable, args=[str(HERE / 'mcp_server.py')], env=dict(os.environ))))
    session = await stack.enter_async_context(ClientSession(*streams, read_timeout_seconds=timedelta(seconds=90)))
    await session.initialize()
    return session


async def call(session, name, **arguments):
    result = await session.call_tool(name, arguments)
    assert not result.isError, (name, result.content)
    return result.structuredContent or json.loads(result.content[0].text)


async def main(protocol_only):
    async with AsyncExitStack() as stack:
        a = await client(stack)
        names = {tool.name for tool in (await a.list_tools()).tools}
        assert len(names) == 16 and {'sim_start', 'sim_screenshot', 'sim_wait'} <= names
        state = await call(a, 'sim_status')
        assert state['running'] is False
        guide = await a.read_resource('mzd://guide')
        assert 'sim_start' in guide.contents[0].text
        prompt = await a.get_prompt('test_tpms_warning')
        assert prompt.messages
        bad = await a.call_tool('sim_commander', {'action': 'invalid'})
        assert bad.isError
        assert (await call(a, 'sim_doctor'))['isolation']
        print('PASS real stdio initialize, 16 tool schemas, resources, prompt, validation and lazy startup', flush=True)
        if protocol_only:
            return
        b = await client(stack)
        sa, sb = await asyncio.gather(call(a, 'sim_start'), call(b, 'sim_start'))
        assert sa['context'] == sb['context'] == 'HomeScreen'
        assert sa['session_id'] != sb['session_id'] and sa['url'] != sb['url']
        print('PASS two MCP processes boot separate OEM HMI instances', flush=True)
        await call(a, 'sim_goto', uia='system', context='Applications')
        assert (await call(b, 'sim_status'))['context'] == 'HomeScreen'
        await call(a, 'sim_click', text='Dev Hello')
        await call(a, 'sim_wait', selector='.helloPanel', text='Dev Hello')
        await call(a, 'sim_click', text='Go to Communication')
        await call(a, 'sim_wait', context='Communication')
        await call(a, 'sim_commander', action='home')
        assert (await call(a, 'sim_wait', context='HomeScreen'))['ready']
        print('PASS real add-on clicks, navigation, wait conditions and Commander Home', flush=True)
        await call(a, 'sim_set_vehicle', speed=72, latitude=10.8)
        assert (await call(b, 'sim_status'))['backend']['vehicle']['speed'] == 0
        await call(a, 'sim_tpms', preset='low')
        if sa['backend']['tpms_addon']:
            await call(a, 'sim_wait', selector='.SbnCtrl', text='Front left', timeout_ms=10000)
        clean_b = await call(b, 'sim_tpms', preset='normal')
        assert clean_b['tyres']['fl']['p'] == 2.2
        assert (await call(a, 'sim_status'))['backend']['vehicle']['speed'] == 72
        image = await a.call_tool('sim_screenshot', {'label': 'mcp-tpms-low'})
        assert not image.isError, image.content
        assert any(block.type == 'image' and block.mimeType == 'image/png' for block in image.content), image.content
        print('PASS isolated data and inline MCP screenshot image (TPMS UI checked when external add-on supplied)', flush=True)
        evs = await call(a, 'sim_events', limit=2)
        assert len(evs['events']) == 2 and evs['has_more']
        next_evs = await call(a, 'sim_events', since=evs['next'], limit=2)
        assert next_evs['next'] > evs['next']
        timeout = await a.call_tool('sim_wait', {'selector': '#definitely-missing', 'timeout_ms': 100})
        assert timeout.isError
        diagnostic_text = timeout.content[0].text
        diagnostic = json.loads(diagnostic_text[diagnostic_text.index('{'):])
        assert Path(diagnostic['screenshot']).is_file() and diagnostic['observation']['ready']
        print('PASS paged event cursors and failure screenshot/observation diagnostics', flush=True)
        await call(a, 'sim_set_addon', addon_id='hello', enabled=False)
        state = await call(a, 'sim_status')
        assert any(x['id'] == 'hello' and not x['enabled'] for x in state['backend']['addons'])
        assert any(x['id'] == 'hello' and x['enabled'] for x in (await call(b, 'sim_status'))['backend']['addons'])
        old_id = state['session_id']
        state = await call(a, 'sim_reset')
        assert state['session_id'] != old_id and state['backend']['vehicle']['speed'] == 0
        assert any(x['id'] == 'hello' and x['enabled'] for x in state['backend']['addons'])
        print('PASS add-on isolation and reset to clean backend/browser state', flush=True)
        for agent in (a, b):
            state = await call(agent, 'sim_status')
            errors = [e for e in state['browser_messages'] if e['kind'] == 'pageerror']
            assert not errors, errors
        active_a = (await call(a, 'sim_status'))['url']
        urls = [sa['url'], active_a]
        await call(a, 'sim_stop')
        assert not (await call(a, 'sim_status'))['running']
        await call(a, 'sim_stop')
        import httpx
        async with httpx.AsyncClient(trust_env=False, timeout=1) as http:
            for url in urls:
                try:
                    await http.get(url + '/api/dev/state')
                except httpx.TransportError:
                    continue
                raise AssertionError('Owned backend leaked after stop: ' + url)
        print('PASS no pageerrors; stop closes owned backends; repeated stop is safe', flush=True)
        disconnected_url = sb['url']
    # B deliberately disconnects without sim_stop: lifespan must clean it up.
    async with httpx.AsyncClient(trust_env=False, timeout=1) as http:
        try:
            await http.get(disconnected_url + '/api/dev/state')
        except httpx.TransportError:
            print('PASS MCP client disconnect closes its backend automatically', flush=True)
        else:
            raise AssertionError('Backend leaked after MCP client disconnect')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--protocol-only', action='store_true')
    asyncio.run(main(parser.parse_args().protocol_only))
