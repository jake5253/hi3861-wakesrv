# hi3861-wakesrv

A small local keepalive and wake server for battery cameras built on the HiSilicon Hi3861L (the ANRAN C2 and other Meari-cloud cameras). It runs on a home server, not on the camera.

## What

When a battery camera's main SoC (T31) is powered off, its Hi3861L Wi-Fi chip stays awake, holds a TCP connection to a "keepalive server" and powers the T31 back on when that server sends a wake frame. Stock firmware uses the Meari cloud for this. `hi3861-wakesrv` takes the cloud's place:

- it answers the chip's UDP config request with this server's address (the chip asks on port 18675 and takes the reply only from port 9263; both are on by default);
- it accepts the chip's TCP connection (port 18675) and acks each keepalive;
- `POST /wake/<ip|uuid|any>` on the control port sends the wake frame;
- `GET /status` lists the connected chips, their keepalive counts and the time since each was last seen.

Three ways to run it: as a script, as a container, or as a Home Assistant add-on.

## Run it

### Script (Python 3.8+, standard library only)

```sh
./hi3861-wakesrv/hi3861-wakesrv.py --bind 192.168.1.250
curl -s http://127.0.0.1:8763/status
curl -s -X POST http://127.0.0.1:8763/wake/any
```

- `--bind` is the server's own address (see "Dedicated address" below). With `--bind 0.0.0.0`, each camera is told this host's address on the route to it.
- `--token` (or `$HI3861_WAKESRV_TOKEN`) makes the control API require `Authorization: Bearer <token>`.
- `--self-test` checks the framing code.

### Container

```sh
docker build -t hi3861-wakesrv .
docker compose up -d        # docker-compose.yml: own LAN address via macvlan
```

The image runs as `nobody` and listens on 18675/tcp, 18675/udp, 9263/udp (the chip) and 8763/tcp (control). Edit `docker-compose.yml` for your network: the parent interface, subnet, the container's address, and a token. With host networking instead (`network_mode: host`), pass `--bind <a second address on the host>`.

### Home Assistant add-on

Settings → Add-ons → Add-on store → ⋮ → Repositories, then add `https://github.com/jake5253/hi3861-wakesrv`. Install "Hi3861L wake server". Its Documentation tab (`hi3861-wakesrv/DOCS.md`) covers a dedicated address on Home Assistant OS, pointing the camera at it, and a `rest_command` for the wake.

## Point the camera at it

On a Thingino battery build (package `hi3861-power`), set the server in `/etc/hi3861-power.conf` and restart the manager:

```sh
ka_host=192.168.1.250
ka_port=18675
ka_interval=30
enabled=1
```

```sh
killall hi3861-power      # init restarts it; it sends the server to the chip at every boot
```

Or once, by hand: `hi3861ctl keepalive 192.168.1.250 18675 30`. The server log then shows `config request`, `connected` and a keepalive every 30 s.

Frame format (both directions):

```
e6 | dir | role | cmd | b4 e6 | len16 LE | JSON | sum8(JSON) | 9d
dir:  a2 camera->server, a5 server->camera, a3 config reply
role: b1 request, b2 reply
cmd:  d0 keepalive, d1 wake (b4 = d1); c7 config (b4 = d3)
wake JSON: {"attach":{"awaken_type":1}}
keepalive ack: e6 a5 b2 d0 d1 e6 00 00 00 9d
```

## Why

The goal is a battery camera that sleeps like stock and can be woken from home, with no cloud. The protocol was documented by the KM03 project (jonathan-gtd/km-cameras, `docs/km03-keepalive.md`); this is an independent implementation from that description, with the frame bytes checked against their kmcloud server.

Things to know:

- **Dedicated address.** The chip keeps every packet from its keepalive server's IP for itself and does not pass it to the T31 (reported by KM03; not yet tested on the ANRAN C2). Run the server on an address that nothing else uses to talk to the camera: a second IP on the host, or a macvlan container. Otherwise, for example, Home Assistant on the same address could lose the camera's stream.
- **Config step (CONFIRMED on the ANRAN C2, 2026-12-26).** After `hi3861ctl keepalive`, the chip first sends a UDP config request to `<host>:18675`. It accepts the reply only when it comes from **source port 9263**; a reply from any other port is passed to the camera's Linux side and ignored. hi3861-wakesrv listens on both and replies from 9263 by default. Then the chip opens TCP to the `contact` address.
- **Ack every keepalive.** After three unacked keepalives the chip drops the link.
- **Confidence.** All of it is CONFIRMED on the ANRAN C2. The config reply, keepalives and ack work, and so does the wake: with the T31 awake it arrives as chip event 0x25, and from standby (hi3861ctl `standby`) it powers the T31 on (wake reason 0x08), with SSH back after about 25 s. The chip holds the link while the T31 is off. No cloud device ID is needed (the chip sends `"uuid":""`).

MIT licence.
