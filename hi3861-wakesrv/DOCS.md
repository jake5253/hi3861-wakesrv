# Hi3861L wake server

This add-on lets you wake a battery camera built on the HiSilicon Hi3861L (for example the ANRAN C2 running Thingino) from Home Assistant, with no cloud.

While the camera sleeps, its main processor is off. The Hi3861L Wi-Fi chip stays on and holds a link to this server. When you ask for a wake, the server sends the chip a wake frame and the camera boots; on the ANRAN C2 it is reachable about 25 s later.

## 1. Pick the server's address

Usually there is nothing to do: the camera can use Home Assistant's own address. The KM03 project reports that the chip keeps every packet from its keepalive server's IP for itself. On the ANRAN C2 it doesn't (CONFIRMED 2026-12-26): with the chip linked to a host's own address, HTTP, SSH and RTSP from that host still reached the camera, and a wake still arrived.

A long video stream from the same address has not been tested yet. If the camera's stream in Home Assistant or Frigate stalls once the chip connects, give the host a second static address and set `bind` to it, for example with the command line add-on:

```sh
ha network update eth0 --ipv4-method static \
  --ipv4-address 192.168.1.20/24 --ipv4-address 192.168.1.250/24 \
  --ipv4-gateway 192.168.1.1 --ipv4-nameserver 192.168.1.1
```

## 2. Configure the add-on

| Option | Meaning |
|---|---|
| `bind` | Empty (default): all addresses; each camera is told the host's address on the route to it. Or one address, such as a second one from step 1. |
| `keepalive_port` | TCP/UDP port the chip connects to (default 18675). Keep the default. |
| `control_port` | Port of the control API on the host's loopback (default 8763). |
| `token` | Optional. If set, the control API needs `Authorization: Bearer <token>`. |
| `verbose` | Log the raw bytes the chip sends. |

The add-on also answers on UDP 9263: the chip accepts its config reply only from that port.

## 3. Point the camera at the server

On the camera (Thingino battery build, over SSH), edit `/etc/hi3861-power.conf`. `192.168.1.20` stands for Home Assistant's address (or `bind`, if set):

```sh
enabled=1
dry_run=1                # 1: never sleeps, only logs; 0: sleeps when idle
ka_host=192.168.1.20
ka_port=18675
ka_interval=30           # seconds between keepalives
```

Then run `killall hi3861-power`; init restarts it with the new settings. At every boot it gives the chip the server, the PIR settings and the keepalive interval. With `enabled=0` it sends nothing, so `ka_host` needs `enabled=1`.

To try it once by hand (the chip keeps it until it loses power):

```sh
hi3861ctl keepalive 192.168.1.20 18675 30
```

Within a few seconds the add-on log shows `config request`, then `connected` and a keepalive every 30 s.

Set `dry_run=0` once wakes work, if the camera should sleep. While an SSH, RTSP or web client is connected, or while `/run/hi3861-power.hold` exists, it stays up.

## 4. Use it in Home Assistant

`configuration.yaml`:

```yaml
rest_command:
  wake_camera:
    url: http://127.0.0.1:8763/wake/any
    method: POST
    # headers:
    #   Authorization: "Bearer YOUR_TOKEN"

rest:
  - resource: http://127.0.0.1:8763/status
    scan_interval: 60
    # headers:
    #   Authorization: "Bearer YOUR_TOKEN"
    sensor:
      - name: Camera wake link
        value_template: "{{ value_json.chips | count }}"
        json_attributes: [chips]
```

- `rest_command.wake_camera` wakes the camera, for example from a dashboard button, or before opening the camera's stream.
- `/wake/<camera IP>` wakes one camera when several are connected.
- The sensor counts the connected chips. 0 means the camera has lost its link: no wake is possible until it reconnects.

After a wake the camera stays up for `stay_wake` seconds (default 60, in `/etc/hi3861-power.conf`), or longer while a client is connected, then sleeps again.

## Frigate

For adding the camera to Frigate, and how Frigate's always-open stream keeps a camera from sleeping, see the [Frigate section of the README](https://github.com/jake5253/hi3861-wakesrv#frigate).
