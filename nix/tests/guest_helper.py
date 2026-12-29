"""Calls the guest helper of Macus as its service would after a request from the Mac.

    guest_helper.py seed FILE   installs the seed that the Mac would send
    guest_helper.py retry       what the helper does every minute
    guest_helper.py restart     restarts everything of exOS
    guest_helper.py health

Prints the exOS part of its health report. The helper only accepts vsock connections from
the host, which a VM in a build sandbox does not have.
"""
import importlib.util
import json
from pathlib import Path
import sys

spec = importlib.util.spec_from_file_location("bridge", "/usr/local/libexec/tama-bridge.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)

action, *files = sys.argv[1:]
bridge.load_exos_seed()
if action == "seed":
    bridge.install_exos_seed(Path(files[0]).read_bytes())
elif action == "retry":
    bridge.retry_exos_state()
elif action == "restart":
    bridge.restart_exos()
elif action != "health":
    raise ValueError("unknown action")
print(json.dumps(bridge.exos_health()))
