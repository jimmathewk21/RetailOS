import asyncio
import ipaddress
import os
import socket
import ssl
import threading
from pathlib import Path

import uvicorn

from .network_api import network_app


LAN = tuple(ipaddress.ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


class NetworkListener:
    @classmethod
    def from_env(cls, master):
        keys = ("BIND", "PORT", "CERT", "KEY")
        values = [os.environ.get("RETAILOS_NETWORK_" + key) for key in keys]
        if not any(values):
            return None
        if not all(values):
            raise ValueError("Configure the network bind, port, certificate and key together")
        return cls(master, *values)

    def __init__(self, master, address, port, cert, key):
        bind = ipaddress.IPv4Address(address)
        if not bind.is_loopback and not any(bind in block for block in LAN):
            raise ValueError("Bind the Master listener to a loopback or private IPv4 interface")
        self.address, self.port = str(bind), int(port)
        if not 1 <= self.port <= 65535:
            raise ValueError("Choose an explicit Master network port")
        if not Path(cert).is_absolute() or not Path(key).is_absolute():
            raise ValueError("Master certificate and key paths must be absolute")
        config = uvicorn.Config(network_app(master), host=self.address, port=self.port, access_log=False,
                                proxy_headers=False, lifespan="off", limit_concurrency=32,
                                timeout_keep_alive=3, timeout_graceful_shutdown=3,
                                h11_max_incomplete_event_size=8192, ssl_certfile=cert, ssl_keyfile=key)
        config.load()
        config.ssl.minimum_version = ssl.TLSVersion.TLSv1_2
        self.server = uvicorn.Server(config)
        self.socket = None
        self.thread = None

    def start(self):
        self.socket = socket.socket()
        try:
            if os.name == "nt":
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            self.socket.bind((self.address, self.port))
            self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.socket]}, daemon=True)
            self.thread.start()
        except BaseException:
            self.socket.close()
            raise

    async def ready(self):
        for _ in range(100):
            if self.server.started:
                return
            if not self.thread.is_alive():
                break
            await asyncio.sleep(0.05)
        raise RuntimeError("The Master TLS listener could not start")

    def close(self):
        self.server.should_exit = True
        if self.thread:
            self.thread.join()
        if self.socket:
            self.socket.close()
