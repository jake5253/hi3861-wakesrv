# hi3861-wakesrv

A small local keepalive and wake server for battery cameras built on the HiSilicon Hi3861L (the ANRAN C2 and other Meari-cloud cameras). It runs on a home server, not on the camera.

## What

When a battery camera's main SoC (T31) is powered off, its Hi3861L Wi-Fi chip stays awake, holds a TCP connection to a "keepalive server" and powers the T31 back on when that server sends a wake frame. Stock firmware uses the Meari cloud for this. `hi3861-wakesrv` takes the cloud's place:

- it accepts the chip's TCP connection (default port 18675) and acks each keepalive;
- `POST /wake/<ip|uuid|any>` on the local control port sends the wake frame;
- `GET /status` lists the connected chips, their keepalive counts and the time since each was last seen;
- optional: it answers the chip's UDP config request (`--conf-port 9263`) with this server's address.

## How

Point the chip at the server from the camera (needs the hi3861d with battery commands):

```sh
hi3861ctl keepalive 10.77.0.2 18675 30     # host, port, keepalive interval in seconds
```

Run the server on that address:

```sh
./hi3861-wakesrv.py --bind 10.77.0.2 --conf-port 9263 --conf-port 18675
curl -s http://127.0.0.1:8763/status
curl -s -X POST http://127.0.0.1:8763/wake/any
```

`./hi3861-wakesrv.py --self-test` checks the framing code.

Frame format (both directions):

```
e6 | dir | role | cmd | d1 e6 | len16 LE | JSON | sum8(JSON) | 9d
dir:  a2 camera->server, a5 server->camera     role: b1 request, b2 reply
cmd:  d0 keepalive, d1 wake                    wake JSON: {"attach":{"awaken_type":1}}
keepalive ack: e6 a5 b2 d0 d1 e6 00 00 00 9d
```

## Why

The goal is a battery camera that sleeps like stock and can be woken from home, with no cloud. The protocol was documented by the KM03 project (jonathan-gtd/km-cameras, `docs/km03-keepalive.md`); this is an independent implementation from that description, with the frame bytes checked against their kmcloud server.

Things to know:

- **Dedicated address.** The chip keeps every packet from its keepalive server's IP for itself and does not pass it to the T31. Run the server on an address the camera's Linux side never talks to, e.g. a second IP on the host.
- **Config step (CONFIRMED on the ANRAN C2, 2026-12-26).** After `hi3861ctl keepalive`, the chip first sends a UDP config request to `<host>:18675`. It accepts the reply only when it comes from **source port 9263**; a reply from any other port is passed to the camera's Linux side and ignored. So listen on 18675 and reply from 9263: `--conf-port 9263 --conf-port 18675` (replies leave from the first). Then the chip opens TCP to the `contact` address.
- **Ack every keepalive.** After three unacked keepalives the chip drops the link.
- **Confidence.** All of it is CONFIRMED on the ANRAN C2. The config reply, keepalives and ack work, and so does the wake: with the T31 awake it arrives as chip event 0x25, and from standby (hi3861ctl `standby`) it powers the T31 on (wake reason 0x08), with SSH back after about 25 s. The chip holds the link while the T31 is off. No cloud device ID is needed (the chip sends `"uuid":""`).

Python 3.8+, standard library only. MIT licence.
