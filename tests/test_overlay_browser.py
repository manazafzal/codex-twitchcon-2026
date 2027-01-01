import asyncio
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from tools import overlay_browser


def test_devtools_port_waits_for_complete_announcement(tmp_path):
    async def run():
        portfile = tmp_path / "DevToolsActivePort"
        process = Mock()
        process.poll.return_value = None
        portfile.write_text("123")
        deadline = asyncio.get_running_loop().time() + 2
        pending = asyncio.create_task(
            overlay_browser.wait_for_devtools_port(portfile, process, deadline)
        )
        await asyncio.sleep(0.03)
        assert not pending.done()
        portfile.write_text("12345\n/devtools/browser/test-id\n")
        assert await pending == 12345

    asyncio.run(run())


def test_missing_port_timeout_is_explicit(tmp_path):
    async def run():
        process = Mock()
        process.poll.return_value = None
        deadline = asyncio.get_running_loop().time() + 0.02
        with pytest.raises(RuntimeError, match="timed out.*DevToolsActivePort"):
            await overlay_browser.wait_for_devtools_port(
                tmp_path / "DevToolsActivePort", process, deadline
            )

    asyncio.run(run())


def test_browser_exit_before_port_reports_exit_code(tmp_path):
    async def run():
        process = Mock()
        process.poll.return_value = 7
        with pytest.raises(RuntimeError, match="exit code 7"):
            await overlay_browser.wait_for_devtools_port(
                tmp_path / "DevToolsActivePort",
                process,
                asyncio.get_running_loop().time() + 2,
            )

    asyncio.run(run())


def test_partial_browser_startup_failure_reaps_child_and_removes_profile(monkeypatch):
    # Deliberately use an owned inert subprocess to test failure cleanup without Chrome.
    actual_popen = subprocess.Popen

    def inert_browser(args, **kwargs):
        return actual_popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)

    async def fail_after_spawn(portfile, process, deadline):
        assert process.poll() is None
        assert portfile.parent.is_dir()
        (portfile.parent / "chrome-stderr.log").write_text("simulated startup diagnostic")
        raise RuntimeError("simulated incomplete browser startup")

    monkeypatch.setattr(overlay_browser, "CHROME", sys.executable)
    monkeypatch.setattr(overlay_browser.subprocess, "Popen", inert_browser)
    monkeypatch.setattr(overlay_browser, "wait_for_devtools_port", fail_after_spawn)

    async def run():
        browser = overlay_browser.Browser()
        with pytest.raises(RuntimeError, match="simulated incomplete browser startup") as exc:
            async with browser:
                pytest.fail("an incomplete startup must not run functional checks")
        assert "simulated startup diagnostic" in "\n".join(exc.value.__notes__)
        assert browser.process.poll() is not None
        assert not Path(browser.temp.name).exists()
        assert browser.server.closed

    asyncio.run(run())


def test_devtools_connect_waits_for_page_target():
    async def run():
        attempts = 0

        async def targets(request):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                return web.json_response([])
            return web.json_response(
                [
                    {"type": "worker"},
                    {"type": "page", "webSocketDebuggerUrl": f"ws://{request.host}/page"},
                ]
            )

        async def page(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            await ws.send_json({"ready": True})
            await ws.close()
            return ws

        app = web.Application()
        app.router.add_get("/json/list", targets)
        app.router.add_get("/page", page)
        process = Mock()
        process.poll.return_value = None
        async with TestServer(app) as server, aiohttp.ClientSession() as http:
            ws = await overlay_browser.connect_devtools(
                http, server.port, process, asyncio.get_running_loop().time() + 2
            )
            assert await ws.receive_json() == {"ready": True}
            await ws.close()
        assert attempts == 2

    asyncio.run(run())
