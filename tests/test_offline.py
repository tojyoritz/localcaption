import os
from pathlib import Path
import subprocess
import sys
import unittest


class OfflineTests(unittest.TestCase):
    def test_network_calls_block_before_any_connection(self):
        source = '''
from localcaption.offline import enforce_offline
enforce_offline()
import socket
for action in (lambda: socket.getaddrinfo("example.invalid",443),
               lambda: socket.socket().connect(("127.0.0.1",9)),
               lambda: socket.socket().bind(("127.0.0.1",0))):
    try:
        action()
    except PermissionError:
        pass
    else:
        raise AssertionError("Network action was not blocked")
print("BLOCKED")
'''
        env = dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent)
        run = subprocess.run([sys.executable,"-c",source], capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "BLOCKED")


if __name__ == "__main__":
    unittest.main()
