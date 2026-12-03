# Patient Monitoring Hub: Lab Setup Plan

A plan for bringing up the Patient Monitoring Hub in a lab with three machines instead of the
five in the validated layout. It follows the setup guides under [docs/](./docs/) and has not
been run yet; use the check in each step to confirm that stage.

## Machines and what runs on each

| Machine | Runs | Needs |
|---|---|---|
| **A. Hub box** | Proxmox, with the OpenWRT virtual machine (router and Wi-Fi access point) and the monitoring hub container (MQTT broker, bridge, local database) | Two Ethernet ports, MediaTek MT7612U USB Wi-Fi adapter, a monitor and keyboard |
| **B. Producer** | The simulator script, `multi_channels_test.py` | Ubuntu 24.04, Ethernet and Wi-Fi |
| **C. Server and nurses' station** | Central database in Docker, the two benchmark scripts, and the dashboard | Ubuntu 24.04 |
| **Router** | The upstream network that A and C plug into | Internet access for installs |

The validated layout uses five machines: B split into a wired and a wireless device, and C split
into a server and a nurses' station. Combining them is our reduction; the guides do not describe
it. If results from this layout are published, say that the server and dashboard were combined.

> **Installing Proxmox wipes machine A.** Use a spare box, not a workstation with data on it.

## Network layout

```mermaid
flowchart LR
  B["B. Producer"] -- "Ethernet or Wi-Fi<br/>room network 10.0.0.0/24" --> A["A. Hub box<br/>OpenWRT + monitoring hub"]
  A -- "uplink" --> R["Router"]
  R --- C["C. Server :8086<br/>dashboard :8501"]
```

- A → router: Ethernet (port 1).
- C → router: Ethernet or Wi-Fi, on the same subnet as A.
- B → A: Ethernet into A's port 2 for the wired test, or join A's Wi-Fi network for the wireless
  test. B gets a `10.0.0.100–150` address from OpenWRT.
- Traffic goes one way: B can reach out through the hub, but C cannot reach into the room network.

## Setup order

### 1. Hub box: Proxmox (machine A, local console)

Guide: [docs/proxmox_setup.md](./docs/proxmox_setup.md)

- Install Proxmox VE from a USB stick.
- Plug in the router cable, switch the network config to DHCP, and fix the package sources as the
  guide describes.
- Clone the repository and run `bash proxmox_setup.sh`, then reboot.
- Run it from the local console, not over SSH, because it changes the network bridges.
- **Check:** the Proxmox web UI opens at `http://<A's IP>:8006`.

### 2. Hub box: OpenWRT (machine A)

Guide: [docs/openwrt_setup.md](./docs/openwrt_setup.md)

- Plug in the USB Wi-Fi adapter first.
- Set the Wi-Fi name and password in `openwrt_setup.sh`, then run `bash openwrt_setup.sh`.
- **Check:** `qm status 201` shows running, and `/root/openwrt-firstboot.log` in the virtual
  machine ends with "OpenWRT first-boot complete".

### 3. Central server (machine C)

Guide: [docs/server_setup.md](./docs/server_setup.md)

- In `scripts/server`, run `bash setup.sh`.
- Save the `SERVER_TOKEN` it prints. The hub, the dashboard and the benchmark scripts all need it.

### 4. Monitoring hub container (machine A)

Guide: [docs/monitoring_hub_setup.md](./docs/monitoring_hub_setup.md)

- In `scripts/monitoring_hub`, run `bash setup_ubuntu_lxc.sh`, then `pct enter 102`.
- Inside the container: run `bash ./setup.sh`, put C's address (`http://<C's IP>:8086`) and the
  `SERVER_TOKEN` into `influxdb_token.env`, then run `bash ./start.sh`.
- **Check:** `docker ps` shows `influxdb`, `mqtt-broker` and `mqtt-influx-bridge` up. Note the
  container's `10.0.0.x` address; the producer needs it.

### 5. Producer (machine B)

Guide: [docs/patient_device.md](./docs/patient_device.md)

- Wired: attach A's port 2 to the room-network bridge `vmbr1` as the guide shows, then plug B in.
- Wireless: join the Wi-Fi network from step 2.
- In `scripts/patient_device`, run `bash mqtt_setup.sh`.
- **Check:** B gets a `10.0.0.100–150` address and can ping the hub container.

### 6. Dashboard (machine C)

Guide: [docs/nurse_dashboard.md](./docs/nurse_dashboard.md)

- In `scripts/nurse_dashboard`, run `bash setup.sh`.
- Set the server address and token in `nurse_dashboard.py`. On the combined machine the address
  is `http://localhost:8086`.

## Running it

Guide: [docs/end_to_end_workflow.md](./docs/end_to_end_workflow.md)

Start in this order, so data is visible as soon as it flows:

1. **C:** `python3 latency_processor.py` (after putting the token in both benchmark scripts).
2. **C:** `python3 watcher.py` in a second terminal.
3. **C:** `streamlit run nurse_dashboard.py`, then open `http://<C's IP>:8501`.
4. **B:** `python3 multi_channels_test.py --broker <hub container IP> --channels 5 --duration 60`.

Success looks like: the watcher prints latency summaries, the dashboard shows live vitals, and
`docker logs mqtt-influx-bridge` on the hub shows `[LATENCY]` lines.

## Phases

1. **Wired only:** steps 1–6 without the USB adapter. This proves the data flow and isolation
   with the least hardware.
2. **Wireless:** add the adapter and repeat the producer test over Wi-Fi.
3. **Benchmark:** run 120 seconds at 1, 10, 20 and 30 channels, wired and wireless, to compare
   with the table in [README.md](./README.md).

## Things to watch

- **Repository path:** the guides clone the original public repository. When testing this copy,
  the paths in the commands differ.
- **Corporate network:** every machine downloads packages and Docker images. The guides assume
  open internet through a standalone router and do not cover proxy settings.
- **Clock sync:** the latency figures compare timestamps taken on different machines. The hub
  container and the producer setup both install time-sync packages; confirm the clocks agree
  before benchmarking.
- **Adapter model:** the OpenWRT script looks for the MT7612U specifically (USB ID `0e8d:7612`).
  Another adapter is not picked up without changes.
- **No single-machine shortcut here:** the `local/` folder runs the software flow on one host,
  but it skips Proxmox, OpenWRT, isolation and wireless, so it does not replace this lab.
