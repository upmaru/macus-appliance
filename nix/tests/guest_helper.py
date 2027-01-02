"""Calls the guest helper of Macus as its service would after a request from the Mac.

    guest_helper.py seed FILE    installs the seed that the Mac would send
    guest_helper.py retry        what the helper does every minute
    guest_helper.py restart      restarts everything of exOS
    guest_helper.py health
    guest_helper.py policy       what became of the baseline
    guest_helper.py policy FILE  stores the baseline that the Mac would send
    guest_helper.py access       what exOS can use in Incus
    guest_helper.py access FILE  hands over the signed list that the Mac would send
    guest_helper.py port NUMBER  whether the port relay connects the Mac to this port

Prints the exOS part of its health report, or for `policy`, `access` and `port` the answer
that the Mac would get.
The helper only accepts vsock connections from the host, which a VM in a build sandbox does
not have.
"""
import importlib.util
import json
from pathlib import Path
import socket
import sys
import threading

spec = importlib.util.spec_from_file_location("bridge", "/usr/local/libexec/tama-bridge.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


def relay(guest, port):
    try:
        bridge.port_relay(guest)
    except OSError as error:
        print(f"port {port}: {error}", file=sys.stderr)
    guest.close()


action, *files = sys.argv[1:]
if action == "port":
    mac, guest = socket.socketpair()
    mac.settimeout(20)
    threading.Thread(target=relay, args=(guest, files[0]), daemon=True).start()
    mac.sendall(bridge.PORT_RELAY_REQUEST.pack(int(files[0])))
    print(json.dumps(mac.recv(1) == bridge.PORT_RELAY_ACK))
    sys.exit()
if action == "policy":
    answer = bridge.install_exos_policy(Path(files[0]).read_bytes()) if files else bridge.exos_policy()
    print(answer.decode())
    sys.exit()
if action == "access":
    if files:
        code, answer = bridge.deliver_exos_access(Path(files[0]).read_bytes())
        print(json.dumps({"code": code, **json.loads(answer)}))
    else:
        print(json.dumps(bridge.refresh_exos_access()))
    sys.exit()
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
