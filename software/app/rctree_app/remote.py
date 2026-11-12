"""
Remote control from phones on the same network (the RCTree mobile app).

* Bonjour / mDNS: the app is advertised as `_rctree._tcp` with the desktop's
  name, so phones find it without typing an address. Only the computer's
  LAN addresses are advertised (never a tree's USB link 10.77.N.x).
* Pairing: a phone needs a 6-digit code shown in Settings -> Phones. The code
  is valid for 5 minutes and for 10 attempts; the phone then gets its own
  token (only a hash is stored) that can be revoked any time.
* API (JSON over HTTP, port 5590 or the next free one): /v1/hello and
  /v1/pair are open, everything else needs `Authorization: Bearer <token>`.
  It only exposes what the dashboard does (effects, colours, scenes, sound,
  music sync, Teams), not firmware updates or the local app API.

The server runs in its own thread with its own event loop; actions are
handed to the app's loop (where the tree client lives).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import logging
import secrets
import socket
import threading
import time
import uuid
from typing import Any, Awaitable, Callable, Optional

from fastapi import FastAPI, HTTPException, Request

log = logging.getLogger("rctree.remote")

PORT = 5590
SERVICE = "_rctree._tcp.local."
API_VERSION = 1
CODE_TTL = 300.0
CODE_TRIES = 10


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def lan_addresses() -> list[str]:
    """IPv4 addresses phones can reach: not loopback, link-local or a tree link."""
    import psutil
    out = []
    for addrs in psutil.net_if_addrs().values():
        for a in addrs:
            if a.family != socket.AF_INET:
                continue
            ip = ipaddress.ip_address(a.address)
            if ip.is_loopback or ip.is_link_local or ip in ipaddress.ip_network("10.77.0.0/16"):
                continue
            out.append(a.address)
    return sorted(set(out))


def desktop_name() -> str:
    name = socket.gethostname().split(".")[0] or "computer"
    return name.replace("-", " ") if name.lower() != "localhost" else "computer"


class Remote:
    def __init__(self, settings, state_fn: Callable[[], dict],
                 action_fn: Callable[[dict], Awaitable[dict]]):
        self.settings = settings
        self.state_fn = state_fn
        self.action_fn = action_fn
        self.loop: Optional[asyncio.AbstractEventLoop] = None   # the app's loop
        self.port: Optional[int] = None
        self.code: Optional[str] = None
        self.code_until = 0.0
        self.code_tries = 0
        self._server = None
        self._thread: Optional[threading.Thread] = None
        self._zc = None
        self._info = None
        self._addrs: list[str] = []
        cfg = dict(settings.data.get("remote") or {})
        cfg.setdefault("enabled", False)
        cfg.setdefault("devices", [])
        cfg.setdefault("id", uuid.uuid4().hex[:12])
        settings["remote"] = cfg

    # ---- settings ---------------------------------------------------------------------
    @property
    def cfg(self) -> dict:
        return self.settings["remote"]

    def _save(self, **changes) -> None:
        self.settings["remote"] = dict(self.cfg, **changes)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def devices(self) -> list[dict]:
        return list(self.cfg["devices"])

    def revoke(self, dev_id: str) -> None:
        self._save(devices=[d for d in self.cfg["devices"] if d["id"] != dev_id])

    def new_code(self) -> str:
        self.code = f"{secrets.randbelow(10 ** 6):06d}"
        self.code_until = time.monotonic() + CODE_TTL
        self.code_tries = 0
        return self.code

    def code_left(self) -> int:
        return max(0, int(self.code_until - time.monotonic())) if self.code else 0

    # ---- lifecycle -------------------------------------------------------------------
    def set_enabled(self, on: bool) -> None:
        self._save(enabled=on)
        if on:
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        if self.running:
            return
        self.loop = asyncio.get_running_loop()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        for port in (PORT, PORT + 1, PORT + 2, 0):
            try:
                sock.bind(("0.0.0.0", port))
                break
            except OSError:
                continue
        sock.listen(16)
        self.port = sock.getsockname()[1]
        import uvicorn
        cfg = uvicorn.Config(self._make_api(), log_level="warning", lifespan="off",
                             access_log=False)
        self._server = uvicorn.Server(cfg)
        self._thread = threading.Thread(target=self._server.run, kwargs={"sockets": [sock]},
                                        name="rctree-remote", daemon=True)
        self._thread.start()
        asyncio.get_running_loop().create_task(self._advertise())
        log.info("phone remote control on port %d", self.port)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._server = self._thread = None
        if self._zc is not None:
            zc, self._zc = self._zc, None
            try:
                zc.unregister_all_services()
                zc.close()
            except Exception:
                pass

    async def _advertise(self) -> None:
        """Register the Bonjour service and follow address changes (Wi-Fi switch)."""
        from zeroconf import IPVersion, ServiceInfo, Zeroconf
        while self.running:
            addrs = await asyncio.to_thread(lan_addresses)
            if addrs != self._addrs:
                self._addrs = addrs
                try:
                    if self._zc is not None:
                        await asyncio.to_thread(self._zc.close)
                        self._zc = None
                    if addrs:
                        name = desktop_name()
                        self._info = ServiceInfo(
                            SERVICE, f"RCTree on {name}.{SERVICE}",
                            addresses=[socket.inet_aton(a) for a in addrs], port=self.port,
                            properties={"v": str(API_VERSION), "id": self.cfg["id"], "name": name},
                            server=f"rctree-{self.cfg['id']}.local.")
                        zc = Zeroconf(interfaces=addrs, ip_version=IPVersion.V4Only)
                        await asyncio.to_thread(zc.register_service, self._info, None, True)
                        self._zc = zc
                        log.info("Bonjour: %s on %s", self._info.name, ", ".join(addrs))
                except Exception as e:
                    log.warning("Bonjour advertising failed: %s", e)
            await asyncio.sleep(30)

    # ---- HTTP API --------------------------------------------------------------------
    def _call(self, coro) -> Any:
        """Run a coroutine on the app's loop from the server thread."""
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout=10)

    def _make_api(self):
        api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        remote = self

        def auth(request: Request) -> dict:
            h = request.headers.get("authorization", "")
            token = h[7:] if h.lower().startswith("bearer ") else ""
            th = _hash(token) if token else ""
            for d in remote.cfg["devices"]:
                if th and hmac.compare_digest(d["hash"], th):
                    return d
            raise HTTPException(status_code=401, detail="not paired")

        @api.get("/v1/hello")
        def hello() -> dict:
            st = remote._call(_async(remote.state_fn))
            return {"app": "rctree", "v": API_VERSION, "id": remote.cfg["id"],
                    "name": desktop_name(), "tree": st.get("tree_name"),
                    "connected": st.get("connected", False)}

        @api.post("/v1/pair")
        async def pair(body: dict) -> dict:
            code = str(body.get("code", "")).strip()
            if not remote.code or time.monotonic() > remote.code_until:
                raise HTTPException(status_code=403, detail="open Settings > Phones on the "
                                    "computer and press 'Pair a phone'")
            remote.code_tries += 1
            if remote.code_tries > CODE_TRIES:
                remote.code = None
                raise HTTPException(status_code=429, detail="too many attempts: make a new code")
            if not hmac.compare_digest(code, remote.code):
                raise HTTPException(status_code=403, detail="wrong code")
            token = secrets.token_urlsafe(32)
            dev = {"id": uuid.uuid4().hex[:10], "name": str(body.get("device", "Phone"))[:40],
                   "hash": _hash(token), "added": int(time.time())}
            remote._save(devices=remote.cfg["devices"] + [dev])
            remote.code = None
            log.info("paired phone %s", dev["name"])
            return {"token": token, "id": remote.cfg["id"], "name": desktop_name()}

        @api.get("/v1/state")
        def get_state(request: Request) -> dict:
            auth(request)
            return remote._call(_async(remote.state_fn))

        @api.post("/v1/action")
        def action(body: dict, request: Request) -> dict:
            auth(request)
            try:
                return remote._call(remote.action_fn(body))
            except KeyError as e:
                raise HTTPException(status_code=400, detail=f"unknown action {e}")

        @api.post("/v1/unpair")
        def unpair(request: Request) -> dict:
            remote.revoke(auth(request)["id"])
            return {"ok": True}

        return api


async def _async(fn):
    return fn()
