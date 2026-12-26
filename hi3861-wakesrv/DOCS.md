# Hi3861L wake server

This add-on lets you wake a battery camera built on the HiSilicon Hi3861L (for example the ANRAN C2 running Thingino) from Home Assistant, with no cloud.

While the camera sleeps, its main processor is off. The Hi3861L Wi-Fi chip stays on and holds a link to this server. When you ask for a wake, the server sends the chip a wake frame and the camera boots; on the ANRAN C2 it is reachable about 25 s later.

## 1. Give the server its own address

The Hi3861L keeps for itself every packet that comes from its keepalive server's IP address, and does not pass it on to the camera's Linux side (reported by the KM03 project; not yet tested on the ANRAN C2). If Home Assistant also pulls the camera's video, use a separate address for the wake server, or the camera may stop answering Home Assistant.

On Home Assistant OS, give the host a second static IPv4 address on the same network. For example, with the command line add-on (check `ha network update --help`; the address list can be given more than once):

```sh
ha network update eth0 --ipv4-method static \
  --ipv4-address 192.168.1.10/24 --ipv4-address 192.168.1.250/24 \
  --ipv4-gateway 192.168.1.1 --ipv4-nameserver 192.168.1.1
```

Here 192.168.1.10 stays Home Assistant's address and 192.168.1.250 is for the wake server. Use addresses from your own network, outside your router's DHCP range.

## 2. Configure the add-on

| Option | Meaning |
|---|---|
| `bind` | The address from step 1 (`192.168.1.250`). Empty = all addresses; the camera is then told the host's address on the route to it. |
| `keepalive_port` | TCP/UDP port the chip connects to (default 18675). Keep the default. |
| `control_port` | Port of the control API on the host's loopback (default 8763). |
| `token` | Optional. If set, the control API needs `Authorization: Bearer <token>`. |
| `verbose` | Log the raw bytes the chip sends. |

The add-on also answers on UDP 9263: the chip accepts its config reply only from that port.

## 3. Point the camera at the server

On the camera (Thingino battery build, over SSH), edit `/etc/hi3861-power.conf`:

```sh
ka_host=192.168.1.250    # the add-on's address (bind)
ka_port=18675
ka_interval=30           # seconds between keepalives
enabled=1
```

Then run `killall hi3861-power`; init restarts it with the new settings. At every boot it gives the chip the server, the PIR settings and the keepalive interval.

To try it once without the power manager:

```sh
hi3861ctl keepalive 192.168.1.250 18675 30
```

Within a few seconds the add-on log shows `config request`, then `connected` and a keepalive every 30 s. Check it from Home Assistant: `GET http://127.0.0.1:8763/status` lists the chip.

`hi3861-power` starts in dry-run mode (`dry_run=1`): it only logs when it would sleep. Set `dry_run=0` once wakes work. While an SSH, RTSP or web client is connected, or while `/run/hi3861-power.hold` exists, the camera stays up.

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
