"""Bridge to the 'Jarvis Bridge' Chrome extension (WebSocket on 127.0.0.1:8767, this PC only)."""
import asyncio
import itertools
import json
import logging
import threading

log = logging.getLogger("browser")
PORT = 8767


class BrowserBridge:
    def __init__(self):
        self.loop = None
        self.ws = None
        self.version = None
        self._ids = itertools.count(1)
        self._waiting = {}
        self.listeners = []  # fn(connected: bool)

    @property
    def connected(self):
        return self.ws is not None

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="browser-bridge").start()

    def call(self, method, timeout=30, **params):
        """Blocking call from any thread. Raises RuntimeError if the extension is not connected or fails."""
        if not self.loop or not self.ws:
            raise RuntimeError("Chrome extension not connected")
        fut = asyncio.run_coroutine_threadsafe(self._call(method, params, timeout), self.loop)
        return fut.result(timeout + 2)

    async def _call(self, method, params, timeout):
        rid = next(self._ids)
        f = self.loop.create_future()
        self._waiting[rid] = f
        try:
            await self.ws.send(json.dumps({"id": rid, "method": method, "params": params}, ensure_ascii=False))
            msg = await asyncio.wait_for(f, timeout)
        finally:
            self._waiting.pop(rid, None)
        if not msg.get("ok"):
            raise RuntimeError(msg.get("error") or "extension error")
        return msg.get("result")

    def _notify(self):
        for fn in self.listeners:
            try:
                fn(self.connected)
            except Exception:
                pass

    def _run(self):
        try:
            from websockets.asyncio.server import serve
        except Exception as e:
            log.warning("browser bridge disabled: %s", e)
            return

        async def main():
            self.loop = asyncio.get_running_loop()
            async with serve(self._handler, "127.0.0.1", PORT, max_size=16 * 1024 * 1024, ping_interval=20):
                log.info("browser bridge on 127.0.0.1:%d", PORT)
                await asyncio.Future()

        try:
            asyncio.run(main())
        except Exception:
            log.exception("browser bridge stopped")

    async def _handler(self, ws):
        origin = (ws.request.headers.get("Origin") or "") if getattr(ws, "request", None) else ""
        if origin and not origin.startswith("chrome-extension://"):
            log.warning("refused browser connection from %s", origin)  # web pages may not connect
            return
        try:
            hello = json.loads(await asyncio.wait_for(ws.recv(), 10))
            if hello.get("type") != "hello":
                return
            self.ws, self.version = ws, hello.get("version")
            log.info("Chrome extension connected (v%s)", self.version)
            self._notify()
            async for raw in ws:
                m = json.loads(raw)
                f = self._waiting.get(m.get("id"))
                if f and not f.done():
                    f.set_result(m)
        except Exception as e:
            log.info("Chrome extension disconnected: %s", e)
        finally:
            if self.ws is ws:
                self.ws = None
                self._notify()
