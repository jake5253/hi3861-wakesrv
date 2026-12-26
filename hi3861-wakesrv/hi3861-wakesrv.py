#!/usr/bin/env python3
"""hi3861-wakesrv: a local keepalive and wake server for Meari Hi3861L cameras.

While the T31 is off, the Hi3861L holds a TCP connection to a keepalive
server and powers the T31 on when the server sends a wake frame. This server
answers the chip's keepalives and sends the wake frame on request, so a
battery camera can be woken without the Meari cloud.

Protocol (from the KM03 project's notes, docs/km03-keepalive.md in
jonathan-gtd/km-cameras; written independently here):

    e6 | dir | role | cmd | d1 e6 | len16 LE | JSON | sum8(JSON) | 9d
    dir:  a2 camera -> server, a5 server -> camera (a3 in UDP config replies)
    role: b1 request, b2 reply
    cmd:  d0 keepalive, d1 wake

Every keepalive must be acked (the chip drops the link after three unacked
ones). The wake payload is {"attach":{"awaken_type":1}}.

Before the TCP link, the chip asks for its server over UDP: it sends
{"action":"conf",...} to the host from `hi3861ctl keepalive` on port 18675,
and takes the reply ({"contact": ...} plus Meari's host, dns and dnssvr
keys) only from source port 9263. Both config ports are on by default.

The chip keeps for itself all traffic from its keepalive server's address, so
run this on an address the T31 itself never talks to.
"""

import argparse
import asyncio
import hmac
import json
import os
import socket
import sys
import time

MAGIC, TAIL = 0xE6, 0x9D
DIR_CAM, DIR_SRV, DIR_SRV_CONF = 0xA2, 0xA5, 0xA3
ROLE_REQ, ROLE_REPLY = 0xB1, 0xB2
CMD_KEEPALIVE, CMD_WAKE = 0xD0, 0xD1
CONF_CMD = (0xC7, 0xD3)          # bytes 3-4 of UDP config frames
WAKE_JSON = {"attach": {"awaken_type": 1}}


def frame(direction, role, cmd, payload=b"", b4=(0xD1, 0xE6)):
    if isinstance(payload, (dict, list)):
        payload = json.dumps(payload, separators=(",", ":")).encode()
    n = len(payload)
    return bytes([MAGIC, direction, role, cmd, b4[0], b4[1], n & 0xFF, n >> 8]) + \
        payload + bytes([sum(payload) & 0xFF, TAIL])


def parse(buf):
    """Return (frames, rest). A frame is (direction, role, cmd, b4, payload)."""
    frames = []
    while True:
        i = buf.find(bytes([MAGIC]))
        if i < 0:
            return frames, b""
        buf = buf[i:]
        if len(buf) < 10:
            return frames, buf
        n = buf[6] | buf[7] << 8
        if len(buf) < 10 + n:
            return frames, buf
        payload, chk, tail = buf[8:8 + n], buf[8 + n], buf[9 + n]
        if tail != TAIL or chk != sum(payload) & 0xFF:
            buf = buf[1:]           # not a frame start; resync
            continue
        frames.append((buf[1], buf[2], buf[3], (buf[4], buf[5]), payload))
        buf = buf[10 + n:]


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


class Chip:
    def __init__(self, ip, writer):
        self.ip, self.writer = ip, writer
        self.uuid = None
        self.since = time.time()
        self.last_seen = time.time()
        self.keepalives = 0
        self.wakes_sent = 0
        self.last_wake_reply = None


class Server:
    def __init__(self, args):
        self.args = args
        self.chips = {}             # ip -> Chip

    # --- chip keepalive link (TCP) ---
    async def on_chip(self, reader, writer):
        ip = writer.get_extra_info("peername")[0]
        chip = Chip(ip, writer)
        old = self.chips.get(ip)
        if old:
            old.writer.close()
        self.chips[ip] = chip
        log(f"chip {ip}: connected")
        buf = b""
        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    break
                if self.args.verbose:
                    log(f"chip {ip}: rx {data.hex()}")
                frames, buf = parse(buf + data)
                for d, role, cmd, b4, payload in frames:
                    chip.last_seen = time.time()
                    self.handle(chip, d, role, cmd, payload)
        except (ConnectionError, OSError) as e:
            log(f"chip {ip}: {e}")
        finally:
            if self.chips.get(ip) is chip:
                del self.chips[ip]
            writer.close()
            log(f"chip {ip}: disconnected after {time.time() - chip.since:.0f} s, "
                f"{chip.keepalives} keepalive(s)")

    def handle(self, chip, d, role, cmd, payload):
        text = payload.decode("utf-8", "replace")
        try:
            obj = json.loads(text) if payload else {}
        except ValueError:
            obj = {}
        if isinstance(obj, dict) and obj.get("uuid"):
            chip.uuid = str(obj["uuid"])
        if cmd == CMD_KEEPALIVE and role == ROLE_REQ:
            chip.keepalives += 1
            chip.writer.write(frame(DIR_SRV, ROLE_REPLY, CMD_KEEPALIVE))
            log(f"chip {chip.ip}: keepalive #{chip.keepalives} "
                f"({'uuid set' if chip.uuid else 'no uuid'}), acked")
        elif cmd == CMD_WAKE and role == ROLE_REPLY:
            chip.last_wake_reply = time.time()
            log(f"chip {chip.ip}: wake acknowledged")
        else:
            log(f"chip {chip.ip}: frame dir={d:02x} role={role:02x} cmd={cmd:02x} "
                f"len={len(payload)}")

    def wake(self, target):
        chips = [c for c in self.chips.values()
                 if target in ("any", c.ip, c.uuid)]
        for c in chips:
            c.writer.write(frame(DIR_SRV, ROLE_REQ, CMD_WAKE, WAKE_JSON))
            c.wakes_sent += 1
            log(f"chip {c.ip}: wake sent")
        return [c.ip for c in chips]

    def status(self):
        now = time.time()
        return {"chips": [{
            "ip": c.ip, "uuid_set": bool(c.uuid),
            "connected_s": round(now - c.since), "last_seen_s": round(now - c.last_seen),
            "keepalives": c.keepalives, "wakes_sent": c.wakes_sent,
            "last_wake_reply_s": None if c.last_wake_reply is None
            else round(now - c.last_wake_reply),
        } for c in self.chips.values()]}

    # --- control (HTTP) ---
    async def on_control(self, reader, writer):
        try:
            line = (await reader.readline()).decode("latin-1").split()
            auth = ""
            while True:
                h = await reader.readline()
                if h in (b"\r\n", b"\n", b""):
                    break
                k, _, v = h.decode("latin-1").partition(":")
                if k.strip().lower() == "authorization":
                    auth = v.strip()
            method, path = (line + ["", ""])[:2]
            token = self.args.token
            if token and not hmac.compare_digest(auth.encode(), f"Bearer {token}".encode()):
                code, body = 401, {"error": "missing or wrong token"}
            elif method == "GET" and path == "/status":
                code, body = 200, self.status()
            elif method == "POST" and path.startswith("/wake/"):
                woke = self.wake(path[len("/wake/"):] or "any")
                code, body = (200 if woke else 404), {"woke": woke}
            else:
                code, body = 404, {"error": "GET /status, POST /wake/<ip|uuid|any>"}
            data = (json.dumps(body, indent=1) + "\n").encode()
            reason = {200: "OK", 401: "Unauthorized", 404: "Not Found"}[code]
            writer.write(f"HTTP/1.0 {code} {reason}\r\nContent-Type: application/json\r\n"
                         f"Content-Length: {len(data)}\r\n\r\n".encode() + data)
            await writer.drain()
        finally:
            writer.close()


class ConfProtocol(asyncio.DatagramProtocol):
    """UDP config step: tell a chip which keepalive server to use."""

    reply_transport = None      # replies leave from the first --conf-port

    def __init__(self, args, first=False):
        self.args, self.first = args, first

    def connection_made(self, transport):
        self.transport = transport
        if self.first:
            ConfProtocol.reply_transport = transport

    def datagram_received(self, data, addr):
        frames, _ = parse(data)
        for d, role, cmd, b4, payload in frames:
            if (cmd, b4[0]) != CONF_CMD:
                continue
            log(f"chip {addr[0]}: config request ({len(payload)} bytes)")
            ip = self.args.contact_ip or local_ip_for(addr[0])
            # The Meari reply as kmcloud sends it: addresses point here, the
            # two host names are Meari's own.
            reply = {"contact": {"ip": ip, "port": self.args.port},
                     "host": "natsvreuce16.mearicloud.com",
                     "dns": {"ip": ip, "port": 18671},
                     "dnssvr": {"ip": ip, "port": 9265},
                     "dnssvr_host": "euce.mearicloud.com"}
            (ConfProtocol.reply_transport or self.transport).sendto(frame(DIR_SRV_CONF, ROLE_REPLY, CONF_CMD[0], reply,
                                        b4=(CONF_CMD[1], 0xE6)), addr)


def local_ip_for(peer):
    """This host's address on the route to peer (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((peer, 9))
        return s.getsockname()[0]


def self_test():
    ka = frame(DIR_SRV, ROLE_REPLY, CMD_KEEPALIVE)
    assert ka.hex() == "e6a5b2d0d1e60000009d", ka.hex()
    cam = frame(DIR_CAM, ROLE_REQ, CMD_KEEPALIVE, b'{"uuid":"0123456789abcdef"}')
    assert cam[6] == 0x1b and cam[-1] == TAIL
    frames, rest = parse(b"\x00\x01" + cam + ka + ka[:4])
    assert len(frames) == 2 and rest == ka[:4], (frames, rest)
    assert frames[0][2] == CMD_KEEPALIVE and frames[1][0] == DIR_SRV
    wake = frame(DIR_SRV, ROLE_REQ, CMD_WAKE, WAKE_JSON)
    assert parse(wake)[0][0][4] == b'{"attach":{"awaken_type":1}}'
    assert local_ip_for("127.0.0.1") == "127.0.0.1"
    print("self-test OK")


async def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bind", default="0.0.0.0", help="address for the chip link")
    ap.add_argument("--port", type=int, default=18675, help="TCP keepalive port")
    ap.add_argument("--conf-port", type=int, action="append", default=[],
                    help="answer UDP config requests on this port (repeatable); "
                    "replies leave from the first one (default: 9263 and --port; "
                    "the chip asks on --port and takes replies only from 9263)")
    ap.add_argument("--contact-ip", help="keepalive address given in config replies "
                    "(default: --bind, or with 0.0.0.0 this host's address on the "
                    "route to the chip)")
    ap.add_argument("--control", default="127.0.0.1:8763", help="HTTP control address")
    ap.add_argument("--token", default=os.environ.get("HI3861_WAKESRV_TOKEN", ""),
                    help="require 'Authorization: Bearer <token>' on the control API "
                    "(default: $HI3861_WAKESRV_TOKEN; empty = no token)")
    ap.add_argument("-v", "--verbose", action="store_true", help="hex-dump received data")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        self_test()
        return
    if args.bind != "0.0.0.0":
        args.contact_ip = args.contact_ip or args.bind
    args.conf_port = args.conf_port or [9263, args.port]

    srv = Server(args)
    chip_srv = await asyncio.start_server(srv.on_chip, args.bind, args.port)
    host, port = args.control.rsplit(":", 1)
    ctl_srv = await asyncio.start_server(srv.on_control, host, int(port))
    log(f"keepalive server on {args.bind}:{args.port}, control on http://{args.control}"
        + (" (token required)" if args.token else ""))
    loop = asyncio.get_running_loop()
    for i, cp in enumerate(args.conf_port):
        await loop.create_datagram_endpoint(lambda first=(i == 0): ConfProtocol(args, first),
                                            local_addr=(args.bind, cp))
        log(f"config responder on udp {args.bind}:{cp}" + (" (replies from here)" if i == 0 else ""))
    async with chip_srv, ctl_srv:
        await asyncio.gather(chip_srv.serve_forever(), ctl_srv.serve_forever())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
