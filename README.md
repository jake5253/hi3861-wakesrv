# hi3861-wakesrv

A small local keepalive and wake server for battery cameras built on the HiSilicon Hi3861L (the ANRAN C2 and other Meari-cloud cameras). It runs on a home server, not on the camera.

## What

When a battery camera's main SoC (T31) is powered off, its Hi3861L Wi-Fi chip stays awake, holds a TCP connection to a "keepalive server" and powers the T31 back on when that server sends a wake frame. Stock firmware uses the Meari cloud for this. `hi3861-wakesrv` takes the cloud's place:

- it answers the chip's UDP config request with this server's address (the chip asks on port 18675 and takes the reply only from port 9263; both are on by default);
- it accepts the chip's TCP connection (port 18675) and acks each keepalive;
- `POST /wake/<ip|uuid|any>` on the control port sends the wake frame;
- `GET /status` lists the connected chips, their keepalive counts and the time since each was last seen.

Ways to run it: as a script, as a container (also next to Home Assistant Container), or as a Home Assistant OS add-on.

## Run it

### Script (Python 3.8+, standard library only)

```sh
./hi3861-wakesrv/hi3861-wakesrv.py
curl -s http://127.0.0.1:8763/status
curl -s -X POST http://127.0.0.1:8763/wake/any
```

- By default it listens on all addresses and tells each camera this host's address on the route to it. `--bind <address>` limits it to one address (and tells the cameras that one).
- `--token` (or `$HI3861_WAKESRV_TOKEN`) makes the control API require `Authorization: Bearer <token>`.
- `--self-test` checks the framing code.

### Container

`docker-compose.yml` builds the image from this repo and runs it with host networking:

```sh
docker compose up -d
docker logs -f hi3861-wakesrv
```

Host networking keeps it simple: the chip connects to 18675/tcp and 18675/udp on the host, and takes config replies only from 9263/udp. The control API stays on the host's loopback (`127.0.0.1:8763`). The image runs as `nobody`, needs only Python, and runs its self-test while building.

### Next to Home Assistant Container

Home Assistant Container has no add-on store, so run the container above on the same host. If Home Assistant runs with `network_mode: host` (the usual way), it reaches the control API at `http://127.0.0.1:8763`. The `rest_command` and REST sensor in [DOCS.md](hi3861-wakesrv/DOCS.md#4-use-it-in-home-assistant) work unchanged. Without a token, leave out their `Authorization` lines.

On a Dockge host, put `docker-compose.yml` into `/opt/stacks/hi3861-wakesrv/` as `compose.yaml` and set `build: https://github.com/jake5253/hi3861-wakesrv.git#main`. Watchtower can't update a locally built image, so the file labels the container to be skipped; rebuild with `docker compose build && docker compose up -d`.

### Home Assistant OS add-on

Settings → Apps (Add-ons) → App store → ⋮ → Repositories, then add `https://github.com/jake5253/hi3861-wakesrv`, reload the store and install "Hi3861L wake server". Its Documentation tab ([DOCS.md](hi3861-wakesrv/DOCS.md)) covers the options, pointing the camera at it, and Home Assistant examples. The Marketplace's "Add from a GitHub link" can't install it: that is for integrations, and this is an app (add-on).

## Point the camera at it

On a Thingino battery build (package `hi3861-power`), set the server in `/etc/hi3861-power.conf`:

```sh
enabled=1
dry_run=1         # 1: never sleeps, only logs "would go to standby"; 0: sleeps when idle
ka_host=192.168.1.20
ka_port=18675
ka_interval=30
```

```sh
killall hi3861-power      # init restarts it with the new settings
```

At every boot hi3861-power sends the server, the PIR settings and the keepalive interval to the chip. It sends nothing while `enabled=0`, so `ka_host` needs `enabled=1`; keep `dry_run=1` for a camera that should never sleep.

To set it once by hand: `hi3861ctl keepalive 192.168.1.20 18675 30`. The chip keeps it until it loses power. The server log then shows `config request`, `connected` and a keepalive every 30 s.

## Frigate

Thingino serves RTSP on port 554: `/ch0` is the main stream (H.264 at the sensor's resolution, 1920×1080 on the ANRAN C2, AAC audio), `/ch1` the sub stream (H.264, 640×360). Use the camera's RTSP username and password; Frigate's config accepts `{FRIGATE_RTSP_PASSWORD}`-style environment variables so the password stays out of the file.

```yaml
go2rtc:
  streams:
    anran_c2:
      - rtsp://{FRIGATE_RTSP_USER}:{FRIGATE_RTSP_PASSWORD}@192.168.1.50:554/ch0
    anran_c2_sub:
      - rtsp://{FRIGATE_RTSP_USER}:{FRIGATE_RTSP_PASSWORD}@192.168.1.50:554/ch1

cameras:
  anran_c2:
    ffmpeg:
      output_args:
        record: preset-record-generic-audio-copy
      inputs:
        - path: rtsp://127.0.0.1:8554/anran_c2
          input_args: preset-rtsp-restream
          roles: [record]
        - path: rtsp://127.0.0.1:8554/anran_c2_sub
          input_args: preset-rtsp-restream
          roles: [detect]
    live:
      streams:
        Main: anran_c2
        Sub: anran_c2_sub
    detect:
      width: 640
      height: 360
      fps: 5
```

Set `FRIGATE_RTSP_USER` and `FRIGATE_RTSP_PASSWORD` in Frigate's container environment (for example an `.env` file next to its compose file).

**Sleep and Frigate.** Frigate keeps the detect stream open all the time, and hi3861-power counts an open RTSP connection as busy (`busy_ports`), so a camera in Frigate's `cameras:` never sleeps. That is fine on mains power. For a camera that should sleep, list it only under `go2rtc: streams:`. go2rtc opens the camera only while someone is watching. Send a wake first (`POST /wake/<camera IP>`), wait about 25 s, then open the stream.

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

- **Shared address works (CONFIRMED on the ANRAN C2, 2026-12-26).** KM03 reports that the chip keeps every packet from its keepalive server's IP for itself. On the ANRAN C2 it doesn't: with the chip linked to a host's own address, HTTP, SSH and RTSP from that host still reached the camera, and a wake still arrived. A long video stream from the server's address has not been tested yet (UNKNOWN). If one stalls once the chip connects, give the server a second address on the host and `--bind` to it.
- **Config step (CONFIRMED on the ANRAN C2, 2026-12-26).** After `hi3861ctl keepalive`, the chip first sends a UDP config request to `<host>:18675`. It accepts the reply only when it comes from **source port 9263**; a reply from any other port is passed to the camera's Linux side and ignored. hi3861-wakesrv listens on both and replies from 9263 by default. Then the chip opens TCP to the `contact` address.
- **Ack every keepalive.** After three unacked keepalives the chip drops the link.
- **Confidence.** All of it is CONFIRMED on the ANRAN C2. The config reply, keepalives and ack work, and so does the wake: with the T31 awake it arrives as chip event 0x25, and from standby (hi3861ctl `standby`) it powers the T31 on (wake reason 0x08), with SSH back after about 25 s. The chip holds the link while the T31 is off. No cloud device ID is needed (the chip sends `"uuid":""`).

MIT licence.
