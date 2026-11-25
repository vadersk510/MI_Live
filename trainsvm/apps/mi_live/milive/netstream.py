"""Raw EEG over the network: the laptop (headphones, Windows driver) sends, the Jetson receives. 2026-11-01.

Protocol (TCP): first 4 bytes b"EEG4", then frames: uint32 little-endian n, then n x 4 float32 little-endian
(A1, C3, C4, A2 in microvolts, NaN = sample lost over Bluetooth). 250 samples/s.
The Jetson is the server (listens), the laptop connects to it (over USB-C the Jetson is 192.168.55.1).
"""
import socket
import struct
import threading
import time
from collections import deque

import numpy as np

MAGIC = b"EEG4"
PORT = 5006


class NetSource:
    """Receives EEG on the Jetson. read() -> (n, 4) array, like the headset sources of mi_bci."""
    name = "network"

    def __init__(self, host="0.0.0.0", port=PORT):
        self.host, self.port = host, int(port)
        self.q = deque()
        self.lock = threading.Lock()
        self.received = 0
        self.connected = False
        self.peer = None
        self.last_t = None
        self._stop = False
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind((self.host, self.port))
        self.srv.listen(1)
        self.srv.settimeout(0.5)
        threading.Thread(target=self._serve, daemon=True).start()

    def _recv(self, c, n):
        b = b""
        while len(b) < n:
            part = c.recv(n - len(b))
            if not part:
                raise ConnectionError("closed")
            b += part
        return b

    def _serve(self):
        while not self._stop:
            try:
                c, addr = self.srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                c.settimeout(5.0)
                if self._recv(c, 4) != MAGIC:
                    c.close()
                    continue
                self.connected, self.peer = True, addr[0]
                while not self._stop:
                    n = struct.unpack("<I", self._recv(c, 4))[0]
                    x = np.frombuffer(self._recv(c, 16 * n), "<f4").reshape(n, 4).astype(float)
                    with self.lock:
                        self.q.extend(x)
                        self.received += n
                        self.last_t = time.time()
            except (ConnectionError, OSError, socket.timeout):
                pass
            finally:
                self.connected = False
                try:
                    c.close()
                except Exception:
                    pass

    def read(self):
        with self.lock:
            if not self.q:
                return np.zeros((0, 4))
            x = np.array(self.q, float)
            self.q.clear()
        return x

    def status(self):
        return dict(connected=self.connected, peer=self.peer, received=self.received)

    def close(self):
        self._stop = True
        try:
            self.srv.close()
        except Exception:
            pass


class NetSender:
    """Sends EEG from the laptop. send(x) never blocks the recording for long; reconnects by itself."""

    def __init__(self, host, port=PORT):
        self.addr = (host, int(port))
        self.s = None
        self.sent = 0
        self.next_try = 0.0

    def _connect(self):
        if time.time() < self.next_try:
            return False
        try:
            s = socket.create_connection(self.addr, timeout=2.0)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.sendall(MAGIC)
            self.s = s
            return True
        except OSError:
            self.next_try = time.time() + 2.0
            return False

    @property
    def connected(self):
        return self.s is not None

    def send(self, x):
        x = np.asarray(x, "<f4").reshape(-1, 4)
        if len(x) == 0:
            return True
        if self.s is None and not self._connect():
            return False
        try:
            self.s.sendall(struct.pack("<I", len(x)) + x.tobytes())
            self.sent += len(x)
            return True
        except OSError:
            self.close()
            return False

    def close(self):
        if self.s is not None:
            try:
                self.s.close()
            except Exception:
                pass
        self.s = None
