"""Phone link: the 'Rongon's Remote' Android app talks to Jarvis over your Wi-Fi.

- Discovery: the phone broadcasts on UDP 8766, the PC answers with its name and port.
- Pairing: the first time, the phone sends the 6-digit code shown in the PC's Phone tab and gets a token.
- WebSocket (port 8765), JSON messages:
    phone -> pc: hello{code|token, device}, text{text}, audio_start{mode: command|dictate_bn|dictate_en},
                 audio_cancel,
                 <binary int16 16 kHz mono PCM>, audio_end, answer{ok}, ping
                 prefs{speak}, action{name, value}, clip_get, share_text{text, target}, file_start{name, size},
                 <binary file chunks>, file_end, memory_get, memory_save{items}
    pc -> phone: welcome{token, pc}, denied{reason}, history{items}, chat{item}, state{text}, ask{q}, asked_done,
                 speak{rate, pcm}, volume{value, muted}, image{data}, clip{text}, toast{text}, usage{...}, memory{items}
Voice from the phone goes only to Jarvis, never to Windows as a microphone.
"""
import asyncio
import base64
import json
import logging
import secrets
import socket
import threading

import numpy as np

log = logging.getLogger("remote")
WS_PORT, UDP_PORT = 8765, 8766


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                ips.add(ip)
    except Exception:
        pass
    return sorted(ips)


class PhoneLink:
    def __init__(self, settings, ctl):
        self.s, self.ctl = settings, ctl
        self.code = f"{secrets.randbelow(1000000):06d}"
        self.loop = None
        self.clients = set()
        self.prefs = {}      # ws -> {"speak": "pc" | "phone" | "both"}
        self.listeners = []  # fn(count) when phones connect/disconnect
        self.pc_name = socket.gethostname()

    # ---------------- public
    def start(self):
        threading.Thread(target=self._run, daemon=True, name="phone-link").start()
        threading.Thread(target=self._discovery, daemon=True, name="phone-discovery").start()

    def new_code(self):
        self.code = f"{secrets.randbelow(1000000):06d}"
        return self.code

    def forget_all(self):
        self.s.set("phone_tokens", {})
        if self.loop:
            for ws in list(self.clients):
                asyncio.run_coroutine_threadsafe(ws.close(), self.loop)

    def speak_mode_wanted(self):
        modes = [self.prefs.get(ws, {}).get("speak", "pc") for ws in self.clients]
        return modes

    def play_on_pc(self):
        return "phone" not in self.speak_mode_wanted()

    def send_speech(self, raw, rate, text):
        targets = [ws for ws in list(self.clients) if self.prefs.get(ws, {}).get("speak", "pc") in ("phone", "both")]
        if not targets or not self.loop:
            return
        data = json.dumps({"type": "speak", "rate": rate, "text": text, "pcm": base64.b64encode(raw).decode()})
        for ws in targets:
            asyncio.run_coroutine_threadsafe(self._safe_send(ws, data), self.loop)

    def broadcast(self, msg):
        """Thread-safe: send a JSON message to every paired phone."""
        if not self.loop or not self.clients:
            return
        data = json.dumps(msg, ensure_ascii=False)
        for ws in list(self.clients):
            asyncio.run_coroutine_threadsafe(self._safe_send(ws, data), self.loop)

    # ---------------- internals
    async def _safe_send(self, ws, data):
        try:
            await ws.send(data)
        except Exception:
            pass

    def _notify_count(self):
        for fn in self.listeners:
            try:
                fn(len(self.clients))
            except Exception:
                pass

    def _discovery(self):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("", UDP_PORT))
        except Exception as e:
            log.warning("discovery not available: %s", e)
            return
        while True:
            try:
                data, addr = sock.recvfrom(1024)
                if data.strip() == b"RPA_DISCOVER":
                    reply = json.dumps({"app": "RPA", "name": self.pc_name, "port": WS_PORT}).encode()
                    sock.sendto(reply, addr)
            except Exception:
                log.debug("discovery error", exc_info=True)

    def _run(self):
        try:
            from websockets.asyncio.server import serve
        except Exception as e:
            log.warning("phone link disabled (websockets missing): %s", e)
            return

        try:  # pycaw (volume) uses COM, which must be started in this thread
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass

        async def main():
            self.loop = asyncio.get_running_loop()
            async with serve(self._handler, "0.0.0.0", WS_PORT, max_size=8 * 1024 * 1024, ping_interval=20):
                log.info("phone link on port %d, IPs %s", WS_PORT, lan_ips())
                await asyncio.Future()

        try:
            asyncio.run(main())
        except Exception:
            log.exception("phone link stopped")

    async def _handler(self, ws):
        device = "phone"
        fobj = None
        streaming = False
        try:
            first = json.loads(await asyncio.wait_for(ws.recv(), 15))
            if first.get("type") != "hello":
                return
            device = str(first.get("device") or "phone")[:40]
            tokens = dict(self.s.get("phone_tokens") or {})
            token = first.get("token")
            if token and token in tokens:
                pass
            elif first.get("code") and str(first["code"]).strip() == self.code:
                token = secrets.token_urlsafe(24)
                tokens[token] = device
                self.s.set("phone_tokens", tokens)
                self.new_code()  # a code works once
                self.ctl.note(f"Phone paired: {device}")
            else:
                await ws.send(json.dumps({"type": "denied", "reason": "Wrong code. Check the Phone tab on your PC."}))
                return
            await ws.send(json.dumps({"type": "welcome", "token": token, "pc": self.pc_name}))
            await ws.send(json.dumps({"type": "history", "items": self.ctl.chat.recent(200)}, ensure_ascii=False))
            await ws.send(json.dumps({"type": "state", "text": self.ctl.last_state}))
            from . import pcactions as pa
            await ws.send(json.dumps(dict(type="volume", **pa.volume_get())))
            self.prefs[ws] = {"speak": "pc"}
            self.clients.add(ws)
            self._notify_count()
            log.info("phone connected: %s", device)

            audio, mode, fobj, fpath, fsize = None, "command", None, None, 0
            streaming = False
            loop = asyncio.get_running_loop()

            async def reply(obj):
                await ws.send(json.dumps(obj, ensure_ascii=False))

            async for msg in ws:
                if isinstance(msg, (bytes, bytearray)):
                    if fobj is not None:
                        fobj.write(msg)
                        fsize += len(msg)
                    elif audio is not None:
                        audio.append(bytes(msg))
                    elif streaming:
                        self.ctl.wake.feed(bytes(msg))
                    continue
                m = json.loads(msg)
                t = m.get("type")
                if t in ("prefs", "action", "clip_get", "share_text", "file_start", "file_end", "file_cancel",
                         "memory_get", "memory_save"):
                    from . import pcactions as pa
                if t == "prefs":
                    self.prefs.setdefault(ws, {}).update({k: v for k, v in m.items() if k != "type"})
                    continue
                if t == "action":
                    name = m.get("name")
                    try:
                        if name == "screenshot":
                            img = await loop.run_in_executor(None, pa.screenshot_jpeg)
                            await reply({"type": "image", "data": img})
                        elif name == "volume_set":
                            await reply(dict(type="volume", **pa.volume_set(value=m.get("value"))))
                        elif name == "mute":
                            await reply(dict(type="volume", **pa.volume_set(mute=m.get("value", True))))
                        elif name == "volume_get":
                            await reply(dict(type="volume", **pa.volume_get()))
                        elif name in ("playpause", "next", "prev"):
                            pa.media(name)
                        elif name == "lock":
                            pa.lock()
                        elif name == "sleep":
                            self.ctl.chat.add("action", f"PC going to sleep ({device})")
                            await asyncio.sleep(0.5)
                            pa.sleep()
                        elif name == "shutdown":
                            pa.shutdown()
                            self.ctl.chat.add("action", f"PC shuts down in 30 s ({device}) — tap Cancel shutdown to stop")
                        elif name == "cancel_shutdown":
                            pa.shutdown(cancel=True)
                            self.ctl.chat.add("action", "Shutdown cancelled")
                        if name in ("lock",):
                            self.ctl.chat.add("action", f"PC locked ({device})")
                    except Exception as e:
                        log.exception("action %s failed", name)
                        await reply({"type": "toast", "text": f"{name} failed: {e}"})
                    continue
                if t == "clip_get":
                    await reply({"type": "clip", "text": pa.clipboard_get()})
                    continue
                if t == "share_text" and m.get("text"):
                    result = pa.share_text(m["text"], m.get("target", "auto"))
                    self.ctl.chat.add("action", f"{result} (from {device}): {m['text'][:200]}")
                    await reply({"type": "toast", "text": result})
                    continue
                if t == "file_start":
                    fpath = pa.safe_name(m.get("name"))
                    fobj, fsize = open(fpath, "wb"), 0
                    continue
                if t in ("file_end", "file_cancel") and fobj is not None:
                    fobj.close()
                    fobj = None
                    if t == "file_cancel":
                        fpath.unlink(missing_ok=True)
                    else:
                        self.ctl.notify(f"File received from {device}: {fpath.name} ({fsize // 1024} KB) "
                                        f"→ Downloads\\Rongon's Remote")
                        await reply({"type": "toast", "text": f"Saved on PC: {fpath.name}"})
                    continue
                if t == "memory_get":
                    await reply({"type": "memory", "items": self.ctl.mem.items})
                    continue
                if t == "memory_save" and isinstance(m.get("items"), list):
                    items = [i for i in m["items"] if isinstance(i, dict) and str(i.get("name", "")).strip()]
                    self.ctl.mem.items = items
                    self.ctl.mem.save()
                    self.ctl.memory_changed.emit()
                    self.ctl.chat.add("action", f"Memory updated from {device} ({len(items)} items)")
                    await reply({"type": "toast", "text": "Memory saved on PC"})
                    continue
                if t == "text" and m.get("text", "").strip():
                    self.ctl.on_text(m["text"].strip(), via=f"typed on {device}")
                elif t == "audio_start":
                    audio, mode = [], m.get("mode", "command")
                    self.ctl.state.emit("🎙 Listening (phone)…")
                elif t == "audio_end" and audio is not None:
                    pcm = np.frombuffer(b"".join(audio), dtype=np.int16).astype(np.float32) / 32768.0
                    audio = None
                    self.ctl.on_phone_audio(pcm, mode, device)
                elif t == "audio_cancel":
                    audio = None
                    self.ctl.state.emit("Ready")
                elif t == "answer":
                    self.ctl.answer(bool(m.get("ok")))
                elif t == "stream_start":
                    streaming = True
                    self.ctl.wake_stream(True, device)
                elif t == "stream_stop":
                    streaming = False
                    self.ctl.wake_stream(False, device)
                elif t == "wake":
                    self.ctl.wake.manual_wake()
                elif t == "stop":
                    self.ctl.stop_task()
                elif t == "ping":
                    await ws.send(json.dumps({"type": "pong"}))
        except Exception as e:
            log.info("phone %s disconnected: %s", device, e)
        finally:
            try:
                if fobj is not None:
                    fobj.close()
            except Exception:
                pass
            self.prefs.pop(ws, None)
            try:
                if streaming:
                    self.ctl.wake_stream(False, device)
            except Exception:
                pass
            if ws in self.clients:
                self.clients.discard(ws)
                self._notify_count()
