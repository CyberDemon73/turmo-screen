"""An emulated revision A panel, for testing the driver without hardware.

It follows the rules measured on a real screen: writes arrive as 64-byte USB packets, a packet of exactly
6 bytes is a command, anything else is pixel data for the open window, and HELLO is answered in order.
"""
import threading
import time

import numpy as np
import serial

W, H = 320, 480


class FakePanel:
    def __init__(self, hello=True, cmd_ms=0.0, packet_ms=0.0):
        self.fb = np.random.default_rng(0).integers(0, 65536, (H, W), dtype=np.uint16)  # power-on garbage
        self.hello, self.cmd_ms, self.packet_ms = hello, cmd_ms, packet_ms
        self.win, self.pos, self.spill = None, 0, 0
        self.commands, self.pixel_bytes = [], 0
        self.out = bytearray()
        self.cv = threading.Condition()
        self.dead = False
        self.timeout = 1
        self.busy_until = time.perf_counter()
        self.ready = []  # (time, bytes): replies become readable once the work before them is done

    # --- the serial.Serial methods the driver uses
    def write(self, data):
        if self.dead:
            raise serial.SerialException("write failed: device gone")
        data = bytes(data)
        for i in range(0, len(data), 64):
            self._packet(data[i:i + 64])
        ahead = self.busy_until - time.perf_counter() - 0.09  # the real buffer holds ~90 ms
        if ahead > 0:
            time.sleep(ahead)
        return len(data)

    def read(self, n):
        end = time.perf_counter() + self.timeout
        while True:
            if self.dead:
                raise serial.SerialException("read failed: device gone")
            now = time.perf_counter()
            while self.ready and self.ready[0][0] <= now:
                self.out += self.ready.pop(0)[1]
            if len(self.out) >= n or now >= end:
                r, self.out = bytes(self.out[:n]), self.out[n:]
                return r
            time.sleep(0.0003)

    def reset_input_buffer(self):
        self.out.clear()

    @property
    def in_waiting(self):
        if self.dead:
            raise serial.SerialException("device gone")
        return len(self.out)

    def close(self):
        pass

    # --- the firmware
    def _packet(self, p):
        cost = self.cmd_ms if len(p) == 6 else self.packet_ms
        self.busy_until = max(self.busy_until, time.perf_counter()) + cost / 1000
        if len(p) != 6:
            self.pixel_bytes += len(p)
            self._pixels(p)
            return
        x = (p[0] << 2) | (p[1] >> 6)
        y = ((p[1] & 63) << 4) | (p[2] >> 4)
        ex = ((p[2] & 15) << 6) | (p[3] >> 2)
        ey = ((p[3] & 3) << 8) | p[4]
        cmd = p[5]
        self.commands.append(cmd)
        if p == bytes([69] * 6):
            if self.hello:
                self.ready.append((self.busy_until, b"\x01" * 6))
        elif cmd == 197:
            assert x <= ex < W and y <= ey < H, f"window out of range {(x, y, ex, ey)}"
            self.win, self.pos = (x, y, ex, ey), 0

    def _pixels(self, p):
        assert self.win is not None, "pixels without a window"
        assert len(p) % 2 == 0
        x, y, ex, ey = self.win
        w, h = ex - x + 1, ey - y + 1
        vals = np.frombuffer(p, dtype="<u2")
        if self.pos + len(vals) > w * h:
            self.spill += 1  # more pixels than the window holds: the driver lost count
            return
        idx = np.arange(self.pos, self.pos + len(vals))
        self.fb[y + idx // w, x + idx % w] = vals
        self.pos += len(vals)
