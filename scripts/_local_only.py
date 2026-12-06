"""Offline boundary for standalone maintenance scripts (stdlib only)."""
import os
import sys


def enforce_local_only():
    os.environ.update({
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1",
        "PIP_NO_INDEX": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    })

    def audit(event, args):
        if event in {"socket.connect", "socket.connect_ex", "socket.bind",
                     "socket.getaddrinfo", "socket.gethostbyname",
                     "socket.gethostbyaddr", "socket.sendto"}:
            raise RuntimeError("Network access is disabled in this offline tool")
    sys.addaudithook(audit)
