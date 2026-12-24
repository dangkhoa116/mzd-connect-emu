"""Live SocketCAN interfaces for the MCU probe's two CAN controllers: see docs/MCU-CAN.md.

Receive-only unless TRANSMIT, and then only to the kernel's virtual interfaces ("vcan"):
frames of an emulated unit have no place on a real car's bus.
"""
import array
import fcntl
import select
import socket
import struct
import threading

FRAME = struct.Struct('=IB3x8s')


def driver(interface):
    """Name of the kernel driver behind a network interface."""
    info = array.array('B', struct.pack('I', 3) + bytes(192))        # ETHTOOL_GDRVINFO
    request = struct.pack('16sP', interface.encode(), info.buffer_info()[0]).ljust(40, b'\0')
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        fcntl.ioctl(s, 0x8946, request)                                # SIOCETHTOOL
    return info.tobytes()[4:36].split(b'\0')[0].decode()


def parse(text):
    """'0=can0' as (0, 'can0')."""
    bus, _, name = text.partition('=')
    if bus not in ('0', '1') or not 0 < len(name) < 16:
        raise ValueError('Give a CAN interface as BUS=NAME, for example 0=can0')
    return int(bus), name


class Bridge:
    """FD goes to the probe (CMU_MCU_CAN_FD). INTERFACES is {bus: name}."""

    def __init__(self, interfaces, transmit=False):
        if not hasattr(socket, 'AF_CAN'):
            raise ValueError('Live CAN needs Linux')
        for name in interfaces.values() if transmit else ():
            if driver(name) != 'vcan':
                raise ValueError(f'{name} is not a virtual interface: transmission refused')
        self.counts = {'received': 0, 'rejected': 0, 'dropped': 0, 'transmitted': 0, 'not transmitted': 0}
        self.transmit, self.links = transmit, {}
        for bus, name in interfaces.items():
            link = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
            link.bind((name,))
            self.links[bus] = link
        self.near, self.far = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.near.setblocking(False)
        self.fd = self.far.fileno()
        self.wake, self.stop = socket.socketpair()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while True:
            ready, _, _ = select.select([self.near, self.wake, *self.links.values()], [], [])
            if self.wake in ready:
                return
            for bus, link in self.links.items():
                if link in ready:
                    self.arrived(bus, link.recv(72))
            if self.near in ready:
                message = self.near.recv(64)
                if not message:
                    return
                self.leaving(message)

    def arrived(self, bus, packet):
        identifier, length, _ = FRAME.unpack(packet) if len(packet) == 16 else (0x20000000, 0, b'')
        if identifier & 0x20000000 or length > 8:       # error frame, CAN FD
            self.counts['rejected'] += 1
            return
        try:
            self.near.send(bytes([bus]) + packet)
            self.counts['received'] += 1
        except BlockingIOError:                          # the emulated controller is too slow
            self.counts['dropped'] += 1

    def leaving(self, message):
        link = self.links.get(message[0]) if self.transmit else None
        if link:
            link.send(message[1:])
        self.counts['transmitted' if link else 'not transmitted'] += 1

    def close(self):
        self.stop.close()
        self.thread.join(5)
        for s in (self.near, self.far, self.wake, *self.links.values()):
            s.close()
