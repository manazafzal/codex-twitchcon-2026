"""Small Chrome DevTools client; no browser framework or runtime downloads."""

import asyncio
import base64
import os
import shutil
import signal
import struct
import subprocess
import tempfile
import zlib
from contextlib import AsyncExitStack, suppress
from pathlib import Path

import aiohttp
import numpy as np
from aiohttp.test_utils import TestServer

from nous.server.app import create_app

CHROME = shutil.which("chromium") or shutil.which("google-chrome")
STARTUP_SECONDS = 45


async def wait_for_devtools_port(portfile, process, deadline):
    """Wait for a complete port announcement, not just the presence of a file."""
    loop = asyncio.get_running_loop()
    while True:
        if (code := process.poll()) is not None:
            raise RuntimeError(f"Chrome exited during startup (exit code {code})")
        try:
            lines = portfile.read_text().splitlines()
            if len(lines) >= 2 and lines[1].startswith("/devtools/browser/"):
                port = int(lines[0])
                if 0 < port <= 65535:
                    return port
        except (FileNotFoundError, ValueError):
            # Chrome can create the file before it finishes writing both lines.
            pass
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise RuntimeError("Chrome startup timed out waiting for a complete DevToolsActivePort")
        await asyncio.sleep(min(0.05, remaining))


async def connect_devtools(http, port, process, deadline):
    """Retry only the local transport bootstrap, before any functional check."""
    loop = asyncio.get_running_loop()
    last_error = "no page target announced"
    while (remaining := deadline - loop.time()) > 0:
        if (code := process.poll()) is not None:
            raise RuntimeError(f"Chrome exited during DevTools connection (exit code {code})")
        try:
            async with asyncio.timeout(min(5, remaining)):
                async with http.get(f"http://127.0.0.1:{port}/json/list") as response:
                    response.raise_for_status()
                    targets = await response.json()
                page = next((target for target in targets if target.get("type") == "page"), None)
                if page and page.get("webSocketDebuggerUrl"):
                    return await http.ws_connect(page["webSocketDebuggerUrl"])
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            last_error = type(exc).__name__
        await asyncio.sleep(min(0.05, max(0, deadline - loop.time())))
    raise RuntimeError(f"Chrome DevTools connection timed out ({last_error})")


async def stop_browser(process):
    """Reap the owned browser, including its isolated POSIX process group."""

    def send(force=False):
        if os.name == "posix":
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
        elif process.poll() is None:
            (process.kill if force else process.terminate)()

    send()
    try:
        await asyncio.to_thread(process.wait, timeout=5)
    except subprocess.TimeoutExpired:
        send(force=True)
        await asyncio.to_thread(process.wait, timeout=5)
    finally:
        # A browser wrapper may exit before its renderer children.
        if os.name == "posix":
            send(force=True)


def stderr_tail(path):
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 4096))
            return stream.read().decode("utf-8", errors="replace").strip()
    except OSError:
        return ""


class Browser:
    def __init__(
        self,
        query="manual&scale=.5",
        width=1920,
        height=1080,
        *,
        app_factory=create_app,
        path="/fixture.html",
    ):
        self.app_factory, self.path = app_factory, path
        self.query, self.width, self.height = query, width, height
        self.errors = []
        self.counter = 0

    async def __aenter__(self):
        if not CHROME:
            raise RuntimeError("Chrome is unavailable")
        self.stack = AsyncExitStack()
        try:
            return await self.start()
        except BaseException as exc:
            if hasattr(self, "stderr_path") and (tail := stderr_tail(self.stderr_path)):
                exc.add_note(f"Chrome stderr (last 4096 bytes):\n{tail}")
            await self.stack.aclose()
            raise

    async def start(self):
        self.temp = tempfile.TemporaryDirectory(prefix="nous-chrome-", ignore_cleanup_errors=True)
        self.stack.callback(self.temp.cleanup)
        self.server = TestServer(self.app_factory())
        self.stack.push_async_callback(self.server.close)
        await self.server.start_server()
        self.stderr_path = Path(self.temp.name) / "chrome-stderr.log"
        stderr = self.stack.enter_context(self.stderr_path.open("wb"))
        # Popen is short and synchronous; register cleanup before the next await.
        self.process = subprocess.Popen(  # noqa: ASYNC220 - register cleanup before awaiting
            [
                CHROME,
                "--headless=new",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-default-apps",
                "--no-first-run",
                "--no-default-browser-check",
                "--no-proxy-server",
                "--disable-sync",
                "--metrics-recording-only",
                "--disable-domain-reliability",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
                "--disable-gpu-sandbox",
                "--disable-lcd-text",
                "--font-render-hinting=none",
                "--force-color-profile=srgb",
                "--hide-scrollbars",
                "--run-all-compositor-stages-before-draw",
                "--disable-threaded-animation",
                "--disable-threaded-scrolling",
                "--disable-features=PaintHolding,MediaRouter,OptimizationHints",
                "--remote-debugging-port=0",
                f"--user-data-dir={self.temp.name}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=stderr,
            start_new_session=os.name == "posix",
        )
        self.stack.push_async_callback(stop_browser, self.process)
        deadline = asyncio.get_running_loop().time() + STARTUP_SECONDS
        portfile = Path(self.temp.name) / "DevToolsActivePort"
        port = await wait_for_devtools_port(portfile, self.process, deadline)
        self.http = aiohttp.ClientSession()
        self.stack.push_async_callback(self.http.close)
        self.ws = await connect_devtools(self.http, port, self.process, deadline)
        self.stack.push_async_callback(self.ws.close)
        await self.call("Runtime.enable")
        await self.call("Log.enable")
        await self.call("Page.enable")
        await self.call(
            "Emulation.setDeviceMetricsOverride",
            width=self.width,
            height=self.height,
            deviceScaleFactor=1,
            mobile=False,
        )
        await self.call(
            "Emulation.setDefaultBackgroundColorOverride", color={"r": 0, "g": 0, "b": 0, "a": 0}
        )
        url = str(self.server.make_url(self.path).with_query(self.query))
        await self.call("Page.navigate", url=url)
        condition = (
            "!!window.NOUS_WELCOME_READY"
            if self.path.startswith("/welcome")
            else "!!window.NOUS_CONTROL_READY"
            if self.path.startswith("/control")
            else "!!window.NousOverlay?.fixture"
        )
        try:
            async with asyncio.timeout(30):
                while not await self.evaluate(condition):
                    await asyncio.sleep(0.025)
        except TimeoutError as exc:
            raise RuntimeError(f"Fixture did not start in 30 seconds: {self.errors}") from exc
        await self.evaluate(
            "Promise.all([document.fonts.load('56px Cormorant'),document.fonts.load('20px Plex')]).then(()=>true)",
            await_promise=True,
        )
        return self

    async def call(self, method, **params):
        self.counter += 1
        request_id = self.counter
        async with asyncio.timeout(60):
            await self.ws.send_json({"id": request_id, "method": method, "params": params})
            while True:
                message = await self.ws.receive_json()
                if (
                    message.get("method") == "Log.entryAdded"
                    and message["params"]["entry"]["level"] == "error"
                ):
                    self.errors.append(message["params"]["entry"])
                if message.get("method") == "Runtime.exceptionThrown":
                    self.errors.append(message["params"]["exceptionDetails"])
                if (
                    message.get("method") == "Runtime.consoleAPICalled"
                    and message["params"]["type"] == "error"
                ):
                    self.errors.append(message["params"])
                if message.get("id") == request_id:
                    if "error" in message:
                        raise RuntimeError(message["error"])
                    return message.get("result", {})

    async def evaluate(self, expression, await_promise=False):
        result = await self.call(
            "Runtime.evaluate",
            expression=expression,
            returnByValue=True,
            awaitPromise=await_promise,
        )
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"])
        return result.get("result", {}).get("value")

    async def screenshot(self):
        result = await self.call(
            "Page.captureScreenshot", format="png", captureBeyondViewport=False
        )
        return base64.b64decode(result["data"])

    async def __aexit__(self, *args):
        await self.stack.aclose()


def pixels(png):
    """Decode Chrome's lossless RGB/RGBA PNGs using only the standard library."""
    offset, compressed = 8, bytearray()
    while offset < len(png):
        size = struct.unpack(">I", png[offset : offset + 4])[0]
        kind, data = png[offset + 4 : offset + 8], png[offset + 8 : offset + 8 + size]
        if kind == b"IHDR":
            width, height, bits, color, _, _, interlace = struct.unpack(">IIBBBBB", data)
            assert bits == 8 and color in (2, 6) and interlace == 0
        if kind == b"IDAT":
            compressed.extend(data)
        offset += size + 12
    channels = 4 if color == 6 else 3
    raw, stride = zlib.decompress(compressed), width * channels
    image = np.zeros((height, stride), dtype=np.uint8)
    for y in range(height):
        filter_type = raw[y * (stride + 1)]
        row = np.frombuffer(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)], dtype=np.uint8)
        if filter_type == 0:
            image[y] = row
        elif filter_type == 2:
            image[y] = row + (image[y - 1] if y else 0)
        else:
            for x, value in enumerate(row):
                a = int(image[y, x - channels]) if x >= channels else 0
                b = int(image[y - 1, x]) if y else 0
                c = int(image[y - 1, x - channels]) if y and x >= channels else 0
                if filter_type == 1:
                    predictor = a
                elif filter_type == 3:
                    predictor = (a + b) // 2
                else:
                    p = a + b - c
                    distances = (abs(p - a), abs(p - b), abs(p - c))
                    predictor = (a, b, c)[distances.index(min(distances))]
                image[y, x] = (int(value) + predictor) % 256
    image = image.reshape(height, width, channels)
    if channels == 3:
        image = np.concatenate([image, np.full((height, width, 1), 255, dtype=np.uint8)], axis=2)
    return image


def fixture_environment():
    os.environ["NOUS_DEV_FIXTURES"] = "1"
