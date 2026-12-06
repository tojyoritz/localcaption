"""Defense in depth, not an OS firewall. The app has no network workflow."""
import os
import sys

_installed = False


def enforce_offline() -> None:
    global _installed
    if _installed:
        return
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK"):
        os.environ[name] = "1"
    blocked = {"socket.connect", "socket.connect_ex", "socket.bind", "socket.sendto",
               "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}

    def audit(event, args):
        if event in blocked:
            raise PermissionError("LocalCaption は外部通信を行いません。ローカルのモデルを指定してください。")

    sys.addaudithook(audit)
    _installed = True
