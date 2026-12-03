# Patient Monitoring Hub: Walkthrough Call Summary

Summary of the walkthrough call with the application owners. The source is the auto-generated
transcript in `meeting-discussion.txt`, which garbles several terms: "Proxbox/Prosmods" is read
as Proxmox and "MTP" as MQTT. Where the spoken benchmark numbers were unclear, the figures come
from the latency table in `README.md`.

The Patient Monitoring Hub is an edge gateway that collects patient vitals from bedside monitors
in one room and forwards them to a central server and a nurses' station dashboard.

## What the app does

- **Data flow, one way:** patient monitors publish vitals over MQTT to the hub. A subscriber on
  the hub parses the messages, stores them locally, and forwards them to a central database
  server. The nurses' station dashboard reads from that server.
- **Dashboard:** shows live vitals and trends (for example the last hour), with a drop-down to
  pick the patient.
- **Channels:** one channel is one monitoring device's data stream. The demo simulates 10
  channels as 10 devices.
- **Network isolation:** each patient room gets its own private network, so rooms cannot see
  each other's devices. The hub routes between that room network and the hospital network.

The owners stressed that it is more than data aggregation: the hub is effectively a gateway that
also handles the routing and isolation.

## The three parts on the hub device

| Part | Role |
|---|---|
| Proxmox | Manages the virtual machine and container on the box through a web UI |
| OpenWRT (virtual machine) | Router: private room network, routing to the hospital network, Wi-Fi access point |
| Monitoring hub (container) | MQTT broker, subscriber, local storage, forwarding to the server |

## Questions raised on the call

- **Is Proxmox mandatory?** No. It was chosen because it is open source, has a UI, manages both
  virtual machines and containers, and is easy for a partner (not an engineer) to configure. Any
  tool that does the same is fine. Kubernetes was avoided as too complex, and virt-manager cannot
  manage containers.
- **Is OpenWRT needed?** Yes, for the routing. It also solves the hardest part, the wireless
  setup.

## Wireless

- Hospitals often don't have Ethernet ports in patient rooms and don't want to change
  infrastructure, so wireless is required both to the monitors and to the hospital network.
- The hub therefore needs two wireless devices: a USB Wi-Fi adapter acting as the access point
  for the monitors, and the box's built-in Wi-Fi acting as a client to the hospital router.
- The owners called this the only challenging part of the project. Running an Intel wireless
  device as an access point is difficult, which is why the USB adapter was added.

## Benchmark

A script simulates the monitors, and another script on the server side measures latency from
device to hub, hub to server, and end to end. The README's figures for 30 channels are:

| 30 channels | Average | 95% of messages within | 99% of messages within |
|---|---|---|---|
| Wired | 0.21 s | 0.33 s | 0.40 s |
| Wireless | 0.84 s | 1.93 s | 2.17 s |

The customer's expectation was 2–3 seconds, so the owners said 30 channels on one box exceeds it.
They credited MQTT being lightweight, and said this data is what convinced the customer that
streaming many channels was possible.

## Project status

- **Phase 1, data aggregation:** done. This is the reference implementation in the repo.
- **Phase 2, AI on the hub:** not being pursued now because of a recent reorganisation. The idea
  was to run analytics on the aggregated data, such as flagging abnormal heart rate or blood
  pressure and sending alerts.
- **Wearables:** the hub's Wi-Fi and Bluetooth are meant to support contactless and wearable
  monitors that stream vitals continuously.

## Practical notes

- A full setup needs five machines: the hub, a wired device, a wireless device, the central
  server and the nurses' station. Simulator scripts stand in for real patient monitors, which are
  expensive.
- The presenter who ran the demo has moved to another group.

## Next steps

- Our team will set the app up and try it, then go back to the owners with questions.
- No dates or other owners were agreed on the call.
