"""Phone link: the 'Rongon's Remote' Android app talks to Jarvis over your Wi-Fi.

- Discovery: the phone broadcasts on UDP 8766, the PC answers with its name and port.
- Pairing: the first time, the phone sends the 6-digit code shown in the PC's Phone tab and gets a token.
- WebSocket (port 8765), JSON messages:
    phone -> pc: hello{code|token, device}, text{text}, audio_start{mode: command|dictate_bn|dictate_en},
                 audio_cancel,
                 <binary int16 16 kHz mono PCM>, audio_end, answer{ok}, ping
    pc -> phone: welcome{token, pc}, denied{reason}, history{items}, chat{item}, state{text}, ask{q}, asked_done
Voice from the phone goes only to Jarvis, never to Windows as a microphone.
"""
import asyncio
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
            self.clients.add(ws)
            self._notify_count()
            log.info("phone connected: %s", device)

            audio, mode = None, "command"
            async for msg in ws:
                if isinstance(msg, (bytes, bytearray)):
                    if audio is not None:
                        audio.append(bytes(msg))
                    continue
                m = json.loads(msg)
                t = m.get("type")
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
                elif t == "ping":
                    await ws.send(json.dumps({"type": "pong"}))
        except Exception as e:
            log.info("phone %s disconnected: %s", device, e)
        finally:
            if ws in self.clients:
                self.clients.discard(ws)
                self._notify_count()
