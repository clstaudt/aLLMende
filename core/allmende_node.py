#!/usr/bin/env python3
"""aLLMende node, demo build. Everything it reports is simulated.

It listens on 127.0.0.1 and serves:

  /v1/...   an OpenAI-style endpoint
  /api/...  the desktop app's control API (needs the X-Allmende-Token header)
  /health   a liveness check

Standard library only, so PyInstaller turns it into one small binary.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import re
import secrets
import socket
import socketserver
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "0.0.1-demo"
DEFAULT_PORT = 11500
POOL_NAME = "Kollektiv Werkbank"

# Models this machine could serve. In the real node they come from the local
# inference engine (Ollama, llama.cpp).
SELF_MODELS = ["qwen3-30b-a3b", "gemma-3-27b"]

# The simulated other members of the pool.
MEMBERS = [
    {"id": "anna", "owner": "Anna", "machine": "Mac Studio", "spec": "M3 Ultra · 256 GB",
     "models": ["gpt-oss-120b", "llama-3.3-70b", "qwen3-30b-a3b"], "status": "online"},
    {"id": "ben", "owner": "Ben", "machine": "DGX Spark", "spec": "GB10 · 128 GB",
     "models": ["gpt-oss-120b", "qwen3-coder-30b"], "status": "busy"},
    {"id": "mira", "owner": "Mira", "machine": "Gaming PC", "spec": "RTX 4090 · 24 GB",
     "models": ["mistral-small-3.2", "gemma-3-27b"], "status": "online"},
    {"id": "jonas", "owner": "Jonas", "machine": "MacBook Pro", "spec": "M4 Max · 128 GB",
     "models": ["llama-3.3-70b"], "status": "asleep"},
]

BASE_ALLOWANCE = 200_000  # tokens per week every member may use
GIVE_FACTOR = 3  # plus this many times the tokens they serve

POLICIES = [{"title": t} for t in ("Owner first", "Equal turns", "Give and take", "By invitation")]
POLICY_NOTE = "Agreed on 12 Nov 2026 by 5 of 5 members"

DEFAULT_SETTINGS = {
    "sharing_enabled": True,
    "schedule": "always",  # "always" or "hours"
    "hours_from": "22:00",
    "hours_to": "08:00",
    "require_ac": True,
    "require_idle": False,
    "idle_minutes": 5,
    "max_parallel": 2,
    "shared_models": list(SELF_MODELS),
    "demo_quiet_pool": False,  # demo only: every other member asleep
}

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# --- this machine ------------------------------------------------------------

def _run(cmd: list[str]) -> str:
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=2, creationflags=flags)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _windows_memory() -> int:
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in (
                "ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")
        ]

    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.ullTotalPhys


def machine_info() -> dict:
    """Name, chip and memory of this machine, shown in the app."""
    system = platform.system()
    if os.environ.get("ALLMENDE_MACHINE"):  # "name|spec", for screenshots
        name, _, spec = os.environ["ALLMENDE_MACHINE"].partition("|")
        return {"name": name, "spec": spec, "os": system}
    name = socket.gethostname().split(".")[0]
    chip = platform.processor() or platform.machine()
    memory = 0
    try:
        if system == "Darwin":
            name = _run(["scutil", "--get", "ComputerName"]) or name
            chip = _run(["sysctl", "-n", "machdep.cpu.brand_string"]) or chip
            memory = int(_run(["sysctl", "-n", "hw.memsize"]) or 0)
        elif system == "Linux":
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.startswith("model name"):
                    chip = line.split(":", 1)[1].strip()
                    break
            memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        elif system == "Windows":
            import winreg
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                 r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            chip = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
            memory = _windows_memory()
    except Exception:  # machine details are cosmetic in the demo
        pass
    if system != "Darwin":
        gpus = _run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"]).splitlines()
        if gpus:
            chip = gpus[0].replace("NVIDIA ", "").replace("GeForce ", "")
    parts = [chip, f"{round(memory / 2**30)} GB" if memory else ""]
    return {"name": name, "spec": " · ".join(p for p in parts if p), "os": system}


def within_hours(start: str, end: str, now: datetime | None = None) -> bool:
    t = (now or datetime.now()).strftime("%H:%M")
    if start <= end:
        return start <= t < end
    return t >= start or t < end  # the window runs past midnight


# --- the node ------------------------------------------------------------------

class Node:
    def __init__(self, data_dir: Path):
        self.lock = threading.RLock()
        self.settings_path = data_dir / "settings.json"
        self.settings = self._load_settings()
        self.machine = machine_info()
        self.members = [dict(m) for m in MEMBERS]
        self.signals = {"idle_seconds": 0, "on_battery": False}
        self.active = 0  # pool requests this machine is serving right now
        self.ledger = {"served_tokens": 412_300, "served_requests": 318,
                       "used_tokens": 287_900, "used_requests": 204}
        self.port = DEFAULT_PORT
        if self.settings["demo_quiet_pool"]:
            self._apply_quiet_pool()

    # settings

    def _load_settings(self) -> dict:
        settings = dict(DEFAULT_SETTINGS)
        try:
            settings.update(self._clean(json.loads(self.settings_path.read_text())))
        except (OSError, ValueError):
            pass
        return settings

    def _save_settings(self) -> None:
        try:
            self.settings_path.write_text(json.dumps(self.settings, indent=2))
        except OSError as err:
            print(f"could not save settings: {err}", file=sys.stderr)

    @staticmethod
    def _clean(patch: dict) -> dict:
        """Keep only known settings with valid values."""
        out = {}
        for key in ("sharing_enabled", "require_ac", "require_idle", "demo_quiet_pool"):
            if isinstance(patch.get(key), bool):
                out[key] = patch[key]
        if patch.get("schedule") in ("always", "hours"):
            out["schedule"] = patch["schedule"]
        for key in ("hours_from", "hours_to"):
            if isinstance(patch.get(key), str) and HHMM.match(patch[key]):
                out[key] = patch[key]
        if isinstance(patch.get("idle_minutes"), int) and 1 <= patch["idle_minutes"] <= 120:
            out["idle_minutes"] = patch["idle_minutes"]
        if patch.get("max_parallel") in (1, 2, 4):
            out["max_parallel"] = patch["max_parallel"]
        if isinstance(patch.get("shared_models"), list):
            out["shared_models"] = [m for m in SELF_MODELS if m in patch["shared_models"]]
        return out

    def update_settings(self, patch: dict) -> None:
        with self.lock:
            was_quiet = self.settings["demo_quiet_pool"]
            self.settings.update(self._clean(patch))
            self._save_settings()
            if self.settings["demo_quiet_pool"] != was_quiet:
                self._apply_quiet_pool()

    def _apply_quiet_pool(self) -> None:
        quiet = self.settings["demo_quiet_pool"]
        for member, initial in zip(self.members, MEMBERS):
            member["status"] = "asleep" if quiet else initial["status"]

    def set_signals(self, patch: dict) -> None:
        with self.lock:
            if isinstance(patch.get("idle_seconds"), (int, float)):
                self.signals["idle_seconds"] = max(0, int(patch["idle_seconds"]))
            if isinstance(patch.get("on_battery"), bool):
                self.signals["on_battery"] = patch["on_battery"]

    # sharing state

    def sharing_state(self) -> tuple[str, str]:
        """One of sharing, standby or paused, and the reason shown to the owner."""
        s = self.settings
        if not s["sharing_enabled"]:
            return "paused", "Paused"
        if s["schedule"] == "hours" and not within_hours(s["hours_from"], s["hours_to"]):
            return "standby", f"Waiting · {s['hours_from']}–{s['hours_to']}"
        if s["require_ac"] and self.signals["on_battery"]:
            return "standby", "Waiting for power"
        if s["require_idle"] and self.signals["idle_seconds"] < s["idle_minutes"] * 60:
            return "standby", f"Waiting · away {s['idle_minutes']} min"
        if not s["shared_models"]:
            return "standby", "Waiting · no models"
        if self.active:
            return "sharing", f"Active · {self.active}"
        return "sharing", "Active"

    def simulate(self) -> None:
        """Make the pool look alive: members come and go, requests arrive."""
        while True:
            time.sleep(random.uniform(2.5, 5.0))
            with self.lock:
                self._churn()
                state, _ = self.sharing_state()
                awake = [m for m in self.members if m["status"] in ("online", "busy")]
                if not awake:
                    continue
                if (state == "sharing" and self.active < self.settings["max_parallel"]
                        and random.random() < 0.5):
                    self.active += 1
                    timer = threading.Timer(random.uniform(2, 6), self._finish_served,
                                            args=(random.randint(180, 2400),))
                    timer.daemon = True
                    timer.start()

    def _churn(self) -> None:
        if self.settings["demo_quiet_pool"]:
            return
        for m in self.members:
            r = random.random()
            if m["status"] == "online" and r < 0.12:
                m["status"] = "busy"
            elif m["status"] == "busy" and r < 0.35:
                m["status"] = "online"
            elif m["status"] == "asleep" and r < 0.02:
                m["status"] = "online"
            elif m["status"] == "online" and r > 0.995:
                m["status"] = "asleep"

    def _finish_served(self, tokens: int) -> None:
        with self.lock:
            self.active = max(0, self.active - 1)
            self.ledger["served_tokens"] += tokens
            self.ledger["served_requests"] += 1

    # requests from this machine's apps

    def available_models(self) -> list[str]:
        with self.lock:
            models = list(SELF_MODELS)  # owner first: your own machine always serves you
            for m in self.members:
                if m["status"] in ("online", "busy"):
                    models += [x for x in m["models"] if x not in models]
            return models

    def route(self, model: str) -> str | None:
        """Pick the machine that answers a request, as text for the reply."""
        with self.lock:
            if model in SELF_MODELS:
                return f"your own {self.machine['name']}"
            servers = [m for m in self.members if model in m["models"]
                       and m["status"] in ("online", "busy")]
            if not servers:
                return None
            servers.sort(key=lambda m: m["status"] != "online")  # free machines first
            return f"{servers[0]['owner']}'s {servers[0]['machine']}"

    def record_use(self, tokens: int) -> None:
        with self.lock:
            self.ledger["used_tokens"] += tokens
            self.ledger["used_requests"] += 1

    def create_invite(self) -> dict:
        link = f"allmende://join/{POOL_NAME.lower().replace(' ', '-')}#{secrets.token_urlsafe(18)}"
        return {"link": link, "valid_hours": 24}

    # snapshot for the app

    def snapshot(self) -> dict:
        with self.lock:
            state, reason = self.sharing_state()
            self_status = {"sharing": "busy" if self.active else "online",
                           "standby": "standby", "paused": "paused"}[state]
            me = {"id": "self", "owner": "You", "machine": self.machine["name"],
                  "spec": self.machine["spec"], "models": list(self.settings["shared_models"]),
                  "status": self_status, "self": True}
            members = [me] + [dict(m, self=False) for m in self.members]
            awake = [m for m in members if m["status"] in ("online", "busy")]

            models: dict[str, list[dict]] = {}
            for m in members:
                for model in m["models"]:
                    models.setdefault(model, []).append(
                        {"owner": m["owner"], "machine": m["machine"], "status": m["status"]})
            model_list = [
                {"id": model, "servers": servers,
                 "available": sum(1 for s in servers if s["status"] in ("online", "busy"))}
                for model, servers in sorted(models.items())
            ]

            # Can the pool serve you? Other members' machines that are up and share models.
            # (Your own machine always serves you as well: owner first.)
            serving = [m for m in self.members if m["status"] in ("online", "busy") and m["models"]]
            inference = {"available": bool(serving), "machines": len(serving),
                         "models": len({x for m in serving for x in m["models"]})}

            allowance = BASE_ALLOWANCE + GIVE_FACTOR * self.ledger["served_tokens"]
            return {
                "version": VERSION,
                "node": self.machine,
                "sharing": {"enabled": self.settings["sharing_enabled"], "state": state,
                            "reason": reason, "active": self.active},
                "pool": {"name": POOL_NAME, "members": members, "models": model_list,
                         "online": len(awake), "total": len(members), "inference": inference,
                         "policies": POLICIES, "policy_note": POLICY_NOTE},
                "ledger": dict(self.ledger, allowance=allowance),
                "settings": dict(self.settings),
                "self_models": SELF_MODELS,
                "signals": dict(self.signals),
                "endpoint": {"base_url": f"http://localhost:{self.port}/v1"},
            }


# --- HTTP ------------------------------------------------------------------------

def openai_error(message: str, code: str) -> dict:
    return {"error": {"message": message, "type": "invalid_request_error", "code": code}}


def prompt_text(messages: list) -> str:
    for msg in reversed(messages):
        if isinstance(msg, dict) and msg.get("role") == "user":
            content = msg.get("content")
            if isinstance(content, list):  # content parts
                content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
            return str(content or "")
    return ""


class Handler(BaseHTTPRequestHandler):
    server_version = f"aLLMende/{VERSION}"
    node: Node
    token: str

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    def _send_json(self, status: int, payload: dict, cors: bool = False) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if cors:
            self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1_000_000:
            raise ValueError("request body too large")
        data = json.loads(self.rfile.read(length) or b"{}") if length else {}
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        return data

    def _authorized(self) -> bool:
        return secrets.compare_digest(self.headers.get("X-Allmende-Token", ""), self.token)

    def _route(self, method: str) -> None:
        path = self.path.split("?", 1)[0]
        try:
            if path == "/health" and method == "GET":
                return self._send_json(200, {"ok": True, "version": VERSION})
            if path == "/v1/models" and method == "GET":
                data = [{"id": m, "object": "model", "created": 0, "owned_by": "allmende-pool"}
                        for m in self.node.available_models()]
                return self._send_json(200, {"object": "list", "data": data}, cors=True)
            if path == "/v1/chat/completions" and method == "POST":
                return self._chat(self._read_json())
            if path.startswith("/api/"):
                if not self._authorized():
                    return self._send_json(401, {"error": "unauthorized"})
                return self._control(method, path)
            self._send_json(404, {"error": "not found"})
        except (ValueError, json.JSONDecodeError) as err:
            self._send_json(400, {"error": str(err)})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _control(self, method: str, path: str) -> None:
        node = self.node
        if method == "GET" and path == "/api/state":
            return self._send_json(200, node.snapshot())
        if method == "POST" and path == "/api/sharing":
            node.update_settings({"sharing_enabled": bool(self._read_json().get("enabled"))})
            return self._send_json(200, node.snapshot())
        if method == "PUT" and path == "/api/settings":
            node.update_settings(self._read_json())
            return self._send_json(200, node.snapshot())
        if method == "POST" and path == "/api/signals":
            node.set_signals(self._read_json())
            return self._send_json(200, {"ok": True})
        if method == "POST" and path == "/api/invite":
            return self._send_json(200, node.create_invite())
        self._send_json(404, {"error": "not found"})

    def _chat(self, req: dict) -> None:
        models = self.node.available_models()
        model = req.get("model") or models[0]
        where = self.node.route(model)
        if where is None:
            return self._send_json(
                404, openai_error(f"No machine in the pool serves '{model}' right now.",
                                  "model_not_found"), cors=True)

        prompt = prompt_text(req.get("messages") or [])
        snippet = (prompt[:60] + "…") if len(prompt) > 60 else prompt
        text = f"aLLMende prototype: no model ran. “{snippet}” would have gone to {where}."
        words = text.split(" ")
        completion_tokens = int(len(words) * 1.3)
        prompt_tokens = max(1, len(prompt) // 4)
        cid = f"chatcmpl-{secrets.token_hex(12)}"
        created = int(time.time())

        if req.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

            def chunk(delta: dict, finish: str | None = None) -> None:
                payload = {"id": cid, "object": "chat.completion.chunk", "created": created,
                           "model": model,
                           "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                self.wfile.write(f"data: {json.dumps(payload)}\n\n".encode())
                self.wfile.flush()

            chunk({"role": "assistant", "content": ""})
            for i, word in enumerate(words):
                chunk({"content": word if i == 0 else " " + word})
                time.sleep(0.03)
            chunk({}, "stop")
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        else:
            self._send_json(200, {
                "id": cid, "object": "chat.completion", "created": created, "model": model,
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": text}}],
                "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                          "total_tokens": prompt_tokens + completion_tokens},
            }, cors=True)
        self.node.record_use(prompt_tokens + completion_tokens)

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")

    def do_OPTIONS(self):
        if not self.path.startswith("/v1/"):
            return self._send_json(404, {"error": "not found"})
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.end_headers()


class LocalServer(ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer looks up the host's full DNS name here, which can stall for many
        # seconds where DNS is slow (it did on GitHub's macOS runners). A server that
        # only listens on 127.0.0.1 has no use for that name.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]


def bind(port: int) -> ThreadingHTTPServer:
    for candidate in range(port, port + 10):
        try:
            return LocalServer(("127.0.0.1", candidate), Handler)
        except OSError:
            continue
    raise SystemExit(f"no free port between {port} and {port + 9}")


def exit_when_stdin_closes() -> None:
    """The desktop app holds our stdin open; when it goes away, so do we."""
    try:
        sys.stdin.read()
    finally:
        os._exit(0)


def main() -> None:
    parser = argparse.ArgumentParser(description="aLLMende node core (demo)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("ALLMENDE_PORT", DEFAULT_PORT)))
    parser.add_argument("--data-dir", default=str(Path.home() / ".allmende-demo"))
    parser.add_argument("--exit-on-stdin-close", action="store_true",
                        help="quit when stdin closes (set by the desktop app)")
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    token = os.environ.get("ALLMENDE_TOKEN") or secrets.token_hex(24)

    node = Node(data_dir)
    server = bind(args.port)
    node.port = server.server_address[1]
    Handler.node = node
    Handler.token = token

    threading.Thread(target=node.simulate, daemon=True).start()
    if args.exit_on_stdin_close:
        threading.Thread(target=exit_when_stdin_closes, daemon=True).start()

    ready = {"event": "ready", "port": node.port, "version": VERSION}
    if "ALLMENDE_TOKEN" not in os.environ:
        ready["token"] = token  # standalone run: print it so curl can use the control API
    print(json.dumps(ready), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
