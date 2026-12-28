import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import socket
import sys
import threading

import uvicorn

from .app import create_app, event
from .config import Settings
from .owner_setup import provision
from .synthetic_workspace import Workspace


class LocalServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started:
            port = sockets[0].getsockname()[1]
            print(json.dumps({"event": "listening", "port": port, "pid": os.getpid()}), flush=True)


def main():
    parser = argparse.ArgumentParser(description="Run the local RetailOS backend")
    parser.add_argument("--managed", action="store_true", help="stop when the owner closes stdin")
    parser.add_argument("--live-workspace", action="store_true", help="open the primary workspace sign-in")
    parser.add_argument("--provision-owner", action="store_true", help="provision owner setup in the closed workspace")
    parser.add_argument("--demo-code", action="store_true", help="permit a shorter code in a disposable demo workspace")
    args = parser.parse_args()
    if args.demo_code and not args.provision_owner:
        parser.error('--demo-code requires --provision-owner')
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = Settings.from_env()
    workspace = Workspace(settings.data_dir, force_live=args.live_workspace)
    with workspace.lock():
        if args.provision_owner:
            provision(settings, demo=args.demo_code)
            return 0
        if settings.mode == "standalone":
            workspace.select()
        return serve(args, settings, workspace)


def serve(args, settings, workspace):
    if os.environ.get("RETAILOS_DIAGNOSTICS") == "1":
        log_dir = workspace.directory
        handler = RotatingFileHandler(log_dir / "backend.log", maxBytes=1024 * 1024,
                                      backupCount=1, encoding="utf-8")
        logging.getLogger("retailos").addHandler(handler)
    app = create_app(settings, workspace)
    config = uvicorn.Config(app, host="127.0.0.1", port=settings.port,
                            lifespan="on", access_log=False, timeout_graceful_shutdown=5)
    server = LocalServer(config)
    if args.managed:
        def watch_owner():
            try:
                os.read(sys.stdin.fileno(), 1)
            finally:
                server.should_exit = True

        threading.Thread(target=watch_owner, daemon=True).start()
    with socket.socket() as listener:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", settings.port))
        server.run(sockets=[listener])
    return 0 if server.started else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError) as exc:
        event("startup.failed", reason=str(exc))
        sys.exit(1)
