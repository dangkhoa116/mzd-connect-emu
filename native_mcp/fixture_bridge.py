"""One SLIRP guest connection to one fixed loopback fixture connection.

Executed on demand by QEMU guestfwd; no listener, arbitrary host or command.
TLS remains end-to-end between the unmodified guest curl and fixture server.
"""
import os
import select
import socket
import sys


def bridge(port):
    if not 1 <= port <= 65535: raise ValueError('Invalid fixture port')
    with socket.create_connection(('127.0.0.1',port),timeout=10) as peer:
        peer.settimeout(None)
        inputs = [0,peer]
        while inputs:
            ready,_,_ = select.select(inputs,[],[])
            for source in ready:
                if source == 0:
                    data = os.read(0,65536)
                    if data: peer.sendall(data)
                    else:
                        inputs.remove(0); peer.shutdown(socket.SHUT_WR)
                else:
                    data = peer.recv(65536)
                    if not data: return
                    while data:
                        count = os.write(1,data)
                        data = data[count:]


if __name__ == '__main__':
    if len(sys.argv) != 2: raise SystemExit(64)
    try: bridge(int(sys.argv[1]))
    except (OSError,ValueError): raise SystemExit(1)
