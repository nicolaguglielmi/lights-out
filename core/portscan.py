"""The open TCP ports of `backend`, on one line (docs/adr/0143 §6, 0146 §1).

Run in the plane's probe container, which is on the network of the
application's, as `python3 - < core/portscan.py`: it needs nothing from the
application's image, `scratch` included. The delivery adapter's ready.sh runs
it when the probe runs out of time, core/init.py when the Dockerfile declares
no port. Standard library only, and nothing of lights-out's: the container has
no checkout.
"""

import errno
import selectors
import socket
import time

# Resolve once: 65535 lookups of the name would take longer than the scan.
family, _, _, _, address = socket.getaddrinfo("backend", None, type=socket.SOCK_STREAM)[0]
host = address[0]
found = []
for start in range(1, 65536, 512):
    sel = selectors.DefaultSelector()
    for port in range(start, min(start + 512, 65536)):
        s = socket.socket(family, socket.SOCK_STREAM)
        s.setblocking(False)
        try:
            rc = s.connect_ex((host, port))
        except OSError:
            s.close()
            continue
        if rc == 0:
            found.append(port)
            s.close()
        elif rc in (errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EAGAIN):
            sel.register(s, selectors.EVENT_WRITE, port)
        else:
            s.close()
    deadline = time.monotonic() + 1.0
    while sel.get_map() and time.monotonic() < deadline:
        for key, _ in sel.select(timeout=max(0.0, deadline - time.monotonic())):
            if key.fileobj.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) == 0:
                found.append(key.data)
            sel.unregister(key.fileobj)
            key.fileobj.close()
    for key in list(sel.get_map().values()):
        key.fileobj.close()
    sel.close()
print(" ".join(str(p) for p in sorted(found)))
