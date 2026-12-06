# Patient Monitoring Hub – High-Level Design (2027.0)

| | |
|---|---|
| Requirement | ITEP-97802 – HLS AI Suite – Patient Monitoring Hub |
| Written | 2026-12-05 (revision 2) |
| Status | Draft for review. Nothing in this design has been built or run yet. |
| Based on | The POC code and guides (read, not run), the walkthrough call with the application owners, and the decisions listed in section 4. The JIRA acceptance text has not been seen. |
| POC source | `open-edge-platform/edge-developer-kit-reference-scripts`, `samples/patient-monitoring-hub`. Our working copy: [patient-monitoring-hub-poc](https://github.com/sachinkaushik/health-and-life-sciences-ai-suite/tree/poc-2027-0/patient-monitoring-hub-poc) |

Three labels are used throughout:

- **Agreed** – decided by us, or confirmed by the application owners.
- **Proposed** – suggested by this document to fill a gap. Not yet confirmed.
- **Open** – needs a decision or an answer before the affected work starts.

---

## 1. Summary

The Patient Monitoring Hub is a small Intel box placed in a patient room. Bedside monitors connect to it, usually over Wi-Fi, and send their vital signs to it. The hub stores the data locally and forwards it to a central server that feeds the nurses' station.

We are turning the existing proof of concept into a reference application for **hardware sizing**. A partner should be able to set it up on three machines, increase the number of simulated monitors, and read off how many monitors their hub box can serve and how much of the box that uses.

The hub keeps the POC's structure: Proxmox, the OpenWRT router and the hub container. The design changes four things around it:

1. Nothing that limits the hub is fixed. Resource limits and internal sizes become settings.
2. The simulator becomes a load generator with a working device-count setting and a ramp.
3. Measurement is rebuilt so the numbers can be trusted: latency, message loss, and hub resource use from our existing metrics collector.
4. The user interface is rebuilt in React, with a ward view and a sizing view.

---

## 2. Background

### 2.1 The problem

- Hospitals need vital signs from the monitors in each patient room to reach the nurses' station.
- Patient rooms often have no Ethernet ports, and hospitals do not want to change their infrastructure. Monitors therefore connect wirelessly.
- Each room's devices must be isolated from other rooms and from the hospital network.

The hub solves these together. The owners stress that it is a **gateway** (network isolation and routing) as well as a data collector.

### 2.2 What the POC has

| Part | What it is |
|---|---|
| Hub base system | Proxmox, hosting one virtual machine and one container |
| Router | OpenWRT virtual machine: room network, DHCP, firewall, Wi-Fi access point through a USB Wi-Fi dongle |
| Hub services | A container inside Proxmox (built from an Ubuntu image) running Docker: MQTT broker (Mosquitto), a Python bridge, a local InfluxDB database |
| Monitors | A Python script that simulates monitors and publishes random vitals over MQTT |
| Central server | InfluxDB in Docker on a separate machine |
| Nurses' station | A Streamlit dashboard reading the central database |
| Benchmark | Two Python scripts that compute and print latency |

The validated layout uses five machines. The published benchmark covers 1 to 30 channels and reports latency only.

### 2.3 What the owners told us

- Proxmox is not mandatory. (We keep it; see D3.)
- The router function is required, and OpenWRT is how they provide it.
- Wireless is required. Running the box's built-in Intel Wi-Fi as an access point is difficult, which is why the USB dongle is used.
- The customer's latency expectation was 2 to 3 seconds.
- Running AI on the hub was a planned second phase and is not being pursued.
- The person who ran the demo has left the team.

### 2.4 What reading the code showed

These findings drive most of the changes in this design.

| Finding | Why it matters |
|---|---|
| The simulator's topics repeat after 10 devices (2 wards × 5 patients are fixed in the code) | "30 channels" in the published benchmark is 10 patients with 3 streams each |
| The hub container is fixed at 2 CPU cores and 2 GB of memory | The hub services can never use more than that, whatever box they run on |
| The bridge discards latency samples above 2 seconds, and skips latency records when its queue is long | The published latency figures leave out the worst cases |
| The bridge makes one blocking write to the central database for every message | This is likely to limit throughput before the hardware does (not measured) |
| Every message id is stored as a database tag | The database index grows with every message and will slow down over a long run |
| Nothing counts messages sent against messages stored | Message loss is invisible |
| The bridge subscribes at the lowest delivery level and does not re-subscribe after a reconnect | Messages can be lost silently, and the bridge can stop receiving after a broker restart |
| No CPU, memory or power use is captured anywhere | The benchmark cannot be used for sizing as it stands |
| The dashboard shows one patient at a time and has a fixed time zone | It is a demo view, not a ward view |
| Tokens and addresses are typed into the scripts by hand | Setup is error-prone and secrets end up in source files |

---

## 3. Goals

### 3.1 What the application must do

| # | Goal |
|---|---|
| G1 | Run the full flow on three machines: monitors → hub → central server → nurses' station |
| G2 | Let the user raise the load: number of monitors, message rate, and message content |
| G3 | Find the highest number of monitors the hub serves within a latency budget with no lost messages |
| G4 | Show how much of the hub that load uses |
| G5 | Give a nurses' station view of a whole ward, and a sizing view for the engineer |
| G6 | Produce a report that allows two hub boxes to be compared |
| G7 | Keep the gateway function: private room network, isolation, wired and wireless monitors |

### 3.2 What a run proves

- **Capacity:** one hub box of a given type serves N monitors within the latency budget with no loss.
- **Headroom:** the share of the box used at that load. The remainder is available for other work, such as AI at the hub.
- **Scaling:** how latency and resource use grow as monitors are added, wired and wireless.

### 3.3 What is out of scope

- AI or analytics on the hub. The application has none, so it does not demonstrate AI acceleration. (See O2.)
- Real patient monitors and medical device protocols. All data is simulated.
- Clinical use. This remains a reference for evaluation and benchmarking.
- Windows. The POC is Linux only.
- A single-machine setup (D10).
- More than one hub feeding the central server.

---

## 4. Decisions

### 4.1 Agreed

| # | Decision |
|---|---|
| D1 | Three machines: simulator, hub (device under test), central server on the upstream network |
| D2 | The central server stays in the design. The web UI runs on the central server machine and reads the central database |
| D3 | The hub continues to run on Proxmox, as in the POC |
| D4 | The router function is required (owners). The OpenWRT virtual machine and the USB dongle are kept as in the POC |
| D5 | Nothing that limits the hub is fixed. Because this is a sizing application, resource limits and internal sizes are settings |
| D6 | Hub resource use is measured on the Proxmox host, using the `metrics-collector` service from our multi-modal patient monitoring application. Docker is installed on the Proxmox host to run it |
| D7 | The UI container connects to the collector on the hub directly. There is no separate benchmark service |
| D8 | The UI is built in React |
| D9 | A load step passes when end-to-end latency at the 99th percentile is within 2 seconds and no messages are lost. Both values are configurable |
| D10 | The single-machine `local/` setup is not part of the design |

### 4.2 Proposed

These fill gaps that the agreed decisions leave. Each needs confirmation.

| # | Proposal | Section |
|---|---|---|
| P1 | Load is started from the command line on the simulator machine, including a ramp that follows a fixed list of device counts. The UI judges each step afterwards | 7 |
| P2 | Every message carries a sequence number, a run identifier and a step number | 7.4 |
| P3 | The bridge is corrected as listed in section 6.3 | 6.3 |
| P4 | The server side of the UI container stores the collector's figures and each run's results in the central database, so runs can be reported and compared | 6.7 |
| P5 | All three machines use one time source, and each run records the clock differences | 5.4 |
| P6 | The collector's port on the hub accepts connections only from the central server | 11 |
| P7 | Phase 1 brings up the POC unchanged on three machines before anything is altered | 12 |

---

## 5. Deployment

### 5.1 Overview

```mermaid
flowchart LR
    subgraph B["Machine B – Simulator"]
        SIM[Simulator<br/>N simulated monitors]
    end
    subgraph A["Machine A – Hub on Proxmox (device under test)"]
        RT[OpenWRT router VM<br/>room network, access point, firewall]
        subgraph HC["Hub container"]
            MQ[MQTT broker]
            BR[Bridge]
            HDB[(Hub database)]
        end
        MC[Metrics collector<br/>on the Proxmox host]
    end
    subgraph C["Machine C – Central server"]
        CDB[(Central database)]
        UI[UI container<br/>React front end and server side]
    end
    SIM -->|vitals over MQTT<br/>Wi-Fi or Ethernet| MQ
    MQ --> BR --> HDB
    BR -->|vitals, timings, counts<br/>out through the router| CDB
    UI -->|reads| CDB
    UI -->|polls resource use| MC
```

### 5.2 What runs on each machine

**Machine A – Hub (the device under test)**

| Item | Detail |
|---|---|
| Base system | Proxmox, installed from its own installer as in the POC. This replaces any system already on the box |
| Hardware | The Intel box being sized. Two Ethernet ports, built-in Wi-Fi, and the MediaTek MT7612U USB Wi-Fi dongle |
| Router | OpenWRT virtual machine, as in the POC. Creates the room network, hands out addresses, runs the dongle as the access point, routes outward, blocks inward connections |
| Hub container | A container inside Proxmox that runs Docker, as in the POC. The POC builds it from an Ubuntu 24.04 container image; the hub's base system is still Proxmox. Its processor and memory limits are settings (D5) |
| – MQTT broker | Mosquitto. Every monitor publishes to it |
| – Bridge | Python service. Reads from the broker, writes to the hub database, forwards to the central database, records timings and counts |
| – Hub database | InfluxDB. Keeps the room's vitals locally |
| Metrics collector | New on the hub. Runs in Docker on the Proxmox host, so it sees the whole box including the router and the hub container (D6) |

**Machine B – Simulator**

| Item | Detail |
|---|---|
| Operating system | Ubuntu 24.04, as in the POC |
| Hardware | Any PC with Ethernet and Wi-Fi. It must be fast enough to generate the load without falling behind |
| Simulator | Opens one MQTT connection per simulated monitor and publishes vitals. Started from the command line |
| Connection to the hub | Joins the hub's Wi-Fi for the wireless test, or plugs into the hub's second Ethernet port for the wired test |

**Machine C – Central server and nurses' station**

| Item | Detail |
|---|---|
| Operating system | Ubuntu 24.04, as in the POC |
| Hardware | Any PC or server on the upstream network. It must not be the bottleneck |
| Central database | InfluxDB in Docker. Receives vitals, timings and counts from the hub |
| UI container | React front end with a server side. The server side reads the central database, polls the collector on the hub, and works out latency, loss and capacity (D7) |

**Upstream network.** An ordinary router or switch that machines A and C plug into. It stands in for the hospital network and gives internet access during installation.

### 5.3 Network

| Network | Who is on it | Notes |
|---|---|---|
| Room network (private) | Simulator, router, hub container | Created by the router, which also hands out the addresses |
| Upstream network | Proxmox host, central server | Stands in for the hospital network |

- **Isolation is unchanged.** Connections start only from the room side. Nothing on the upstream network can open a connection into the room network.
- **The collector does not cross that boundary.** It runs on the Proxmox host, which is already on the upstream network. The UI container reaches it there without entering the room network.
- **The simulator cannot be reached from machine C.** This is why load is started on machine B itself (P1).
- **The hub's uplink** can be Ethernet or the built-in Wi-Fi, as in the POC. The lab starts with Ethernet.

Two settings need attention when the device count grows:

- **Address pool:** the router's pool of room addresses limits how many real devices can join. One simulator machine uses one address however many monitors it simulates.
- **Connection limits:** the broker's limit on open connections must be raised for large device counts.

### 5.4 Time synchronisation (Proposed, P5)

Device-to-hub latency compares a timestamp taken on machine B with one taken on machine A. If their clocks disagree, the figure is wrong by that amount. The POC already installs time synchronisation on the hub container and the simulator machine.

- All three machines use the same time source.
- The simulator and the bridge each report their clock difference with the run data.
- A run is marked invalid if the difference exceeds a configurable limit.

---

## 6. Components

### 6.1 Proxmox host (machine A)

As in the POC, with one addition: Docker is installed on the host to run the metrics collector (D6). The POC's network setup script is reused.

### 6.2 Router (machine A)

As in the POC. Any fixed processor or memory values in its setup script become settings (D5); the script has not yet been checked for these (O8).

### 6.3 Hub container and bridge (machine A)

The container is created as in the POC, except that its processor and memory limits are settings, not the fixed 2 cores and 2 GB (D5).

The broker configuration gains a higher connection limit and optional login and encryption (section 11).

The bridge keeps its job and is corrected in these ways (Proposed, P3):

| Area | Change |
|---|---|
| Settings | Broker address, topic pattern, queue sizes, worker count, batch size and database addresses come from configuration, not from the code (D5) |
| Subscription | Subscribes at the configured delivery level and re-subscribes after every reconnect |
| Topic check | Accepts only topics that match the expected `ward/patient` pattern. Anything else is counted and dropped |
| Data layout | Ward and patient remain tags. The message id is no longer a tag |
| Forwarding | Writes to both databases in batches. No blocking write per message |
| Timings | Records for every message when it was sent, when the hub received it, and when the central database confirmed it. No sample is discarded for being slow |
| Counts | Tracks messages received per monitor, gaps in sequence numbers, duplicates, out-of-order messages, and messages dropped under pressure |
| Logging | No line printed per message |

### 6.4 Metrics collector (machine A)

The existing `metrics-collector` service from [multi_modal_patient_monitoring](multi_modal_patient_monitoring/services/metrics-collector/README.md), built on the Open Edge Platform `intel/retail-benchmark` image.

| Aspect | Detail |
|---|---|
| Where it runs | In Docker on the Proxmox host, with access to the host's system information |
| What it provides today | Processor use, memory use, processor package power, and platform information (processor model and similar) for the whole box |
| How it is read | A plain HTTP interface on port 9000. The UI container polls it |
| What it does not provide | A split by part (router, broker, bridge, database), disk and network figures, wireless link figures (O5) |
| What it also runs | Collectors for the graphics and AI processors, which this application does not use. Whether they can be switched off is to be checked |

Three things are unverified: Docker on a Proxmox host, the collector's power measurement on the Proxmox kernel, and how much load the collector itself adds to the device under test.

The collector has no streaming interface today. "Connecting directly" therefore means the UI container polls it at a regular interval. A streaming connection would be an addition to the collector.

### 6.5 Simulator (machine B)

The POC simulator, extended. See section 7.

### 6.6 Central database (machine C)

InfluxDB, as in the POC. It holds the vitals, and the timings and counts recorded by the bridge.

### 6.7 UI container (machine C)

New, replacing the POC's Streamlit dashboard and its two benchmark scripts (D7, D8).

- **Front end:** React. Our multi-modal patient monitoring UI already uses React with TypeScript and Chart.js, and is the pattern to follow.
- **Server side:** a small service inside the same container. It is needed because the browser must not hold the database token.

The server side does the following:

- reads vitals, timings and counts from the central database;
- polls the metrics collector on the hub;
- works out latency, loss and resource use for each load step, and whether the step passed (D9);
- stores the collector's figures and the results of each run in the central database, and produces the report (Proposed, P4).

Storing the figures matters because a ramp must be recorded even when no browser is open, and because past runs must remain available for comparison.

---

## 7. Load generation

### 7.1 Load settings

| Setting | Meaning | In the POC |
|---|---|---|
| Devices | Number of simulated monitors, each with its own connection and its own topic | Partly: `--channels`, but topics repeat after 10 |
| Rate | Messages per second from each monitor | Yes: `--rate` |
| Delivery level | MQTT quality of service 0, 1 or 2 | Yes: `--qos` |
| Duration | Length of a run or of each step | Yes: `--duration` |
| Patients per ward | How devices are grouped into wards for the ward view | No: fixed in code |
| Step list | The device counts a ramp goes through | No |
| Data pattern | Steady values, or values that drift and include abnormal episodes | No: uniform random numbers |
| Seed | Makes a run repeatable | No |
| Content | Vitals only, or vitals with waveforms | No: vitals only (O1) |

### 7.2 Hub settings (D5)

Nothing that limits the hub is fixed. These are settings, and every value used is recorded in the report:

| Setting | In the POC |
|---|---|
| Processor cores and memory for the hub container | Fixed: 2 cores, 2 GB |
| Processor cores and memory for the router | To be checked (O8) |
| Bridge worker count | Fixed: 2 |
| Bridge queue sizes | Fixed |
| Batch size and flush interval for database writes | Fixed |
| Latency cut-off above which samples are discarded | Fixed: 2 seconds. Removed, not made a setting |
| Local data retention | Fixed: 5 days |
| Broker connection limit | Default |

### 7.3 Run modes (Proposed, P1)

| Mode | What it does | Use |
|---|---|---|
| Fixed | Runs a chosen number of devices for a chosen time | Demos and spot checks |
| Ramp | Goes through a list of device counts, holding each for a set time | Finding capacity |

Both are started from the command line on machine B, because machine C cannot reach into the room network. The ramp follows its list to the end. The UI then marks each step as passed or failed and reports the highest device count that passed.

Starting or changing load from the UI is not in this design (O6).

### 7.4 Changes to the simulator

- Every device gets a unique topic, so N devices are N patients.
- Each message carries a sequence number, a run identifier and a step number (Proposed, P2). The sequence number lets loss, duplicates and reordering be detected. The run and step let results be grouped.
- Values follow a realistic pattern and can include abnormal episodes, so the ward view has something to show.
- The simulator reports the rate it achieved. If it falls behind its target, the run is invalid, because the simulator and not the hub was the limit.
- The POC uses one thread per device. This will need a more efficient approach for large device counts.

### 7.5 Known limit of simulated wireless load

All simulated monitors on one machine share one Wi-Fi radio. Real monitors each have their own radio and compete for airtime. Wireless results from one simulator machine may therefore be better than a real room.

---

## 8. Measurement

### 8.1 What is measured

| Measure | Definition | Source |
|---|---|---|
| Device-to-hub latency | Time from the monitor sending a message to the bridge receiving it | Bridge |
| Hub-to-server latency | Time from the bridge receiving a message to the central database confirming it | Bridge |
| End-to-end latency | The sum of the two | UI container |
| Latency statistics | Median, 95th percentile, 99th percentile and maximum, for each of the three | UI container |
| Messages received at the hub | Count per monitor | Bridge |
| Messages stored centrally | Count per monitor | Central database |
| Loss, duplicates, out-of-order | From the sequence numbers | Bridge and UI container |
| Hub processor use | Whole box; average and peak | Metrics collector |
| Hub memory use | Whole box; average and peak | Metrics collector |
| Hub power | Processor package power; average and peak | Metrics collector |

The three latency definitions are the same as the POC's, so results can be set beside the owners' published table.

### 8.2 When a load step passes (D9)

- End-to-end latency at the 99th percentile is within the budget (default 2 seconds).
- No messages were lost.

### 8.3 When a run is valid

- The clocks agreed within the limit (P5).
- The simulator achieved its target rate.
- The warm-up period at the start of each step was excluded.

### 8.4 The report

One report per run:

- **Setup:** hub processor and memory (from the collector's platform information), software versions, wired or wireless, and every load and hub setting.
- **Per step:** device count, message rate, the latency statistics, loss, and hub resource use.
- **Result:** the highest device count that passed, and the hub resource use at that point.
- **Validity:** whether each of the checks in 8.3 held.

---

## 9. User interface

One React application served from the UI container on machine C. It never runs on the hub.

### 9.1 Ward overview (new)

- One tile per patient: heart rate, oxygen saturation, respiratory rate, temperature and blood pressure.
- Colour by status: normal, warning or critical, from configurable limits.
- A clear mark when a monitor has gone quiet, so a lost connection is visible. The POC lists this as a known gap.
- Filter by ward, with paging for large device counts.

### 9.2 Patient detail

The content of the POC dashboard, rebuilt:

- Current values and trends for one patient.
- A selectable time range.
- Blood pressure, which the POC collects but does not show.
- Times shown in the viewer's time zone, not a fixed one.

### 9.3 Sizing (new)

- **Live load:** monitors connected; messages per second received and stored; loss.
- **Latency:** the three latency figures against the budget line.
- **Hub resources:** processor use, memory use and power for the whole box, from the collector.
- **Ramp progress:** the current step and whether earlier steps passed.
- **Capacity curve:** device count against latency and processor use.
- **Run history:** past runs, comparison of two runs or two boxes, and report download.

---

## 10. What is reused and what changes

| POC part | Reuse | Change |
|---|---|---|
| `proxmox_setup.sh` | As is | Add the installation of Docker on the host for the collector |
| `openwrt_setup.sh` and the router settings | As is | Any fixed resource values become settings (O8) |
| `setup_ubuntu_lxc.sh` | Yes | Processor and memory limits become settings |
| [multi_channels_test.py](https://github.com/sachinkaushik/health-and-life-sciences-ai-suite/blob/poc-2027-0/patient-monitoring-hub-poc/scripts/patient_device/multi_channels_test.py) (simulator) | Base of the new simulator | Everything in section 7.4, plus the ramp |
| [bridge/app.py](https://github.com/sachinkaushik/health-and-life-sciences-ai-suite/blob/poc-2027-0/patient-monitoring-hub-poc/scripts/monitoring_hub/bridge/app.py) | The flow: read, store locally, forward | Everything in section 6.3 |
| `mosquitto.conf` and the hub `docker-compose.yml` | Yes | Connection limit; optional login and encryption |
| Server `docker-compose.yml` and `setup.sh` | Yes | Tokens generated at setup, not typed into scripts; add the UI container |
| [nurse_dashboard.py](https://github.com/sachinkaushik/health-and-life-sciences-ai-suite/blob/poc-2027-0/patient-monitoring-hub-poc/scripts/nurse_dashboard/nurse_dashboard.py) | As a reference for the queries and the patient view | Replaced by the React UI |
| `latency_processor.py`, `watcher.py` | The three latency definitions and the percentile summary | Replaced by the server side of the UI container |
| Setup guides under `docs/` | Yes | Updated for three machines, the collector and the new UI |
| `local/` (our earlier addition) | No | Not part of the design (D10) |
| `metrics-collector` from our multi-modal application | As is | Run on the Proxmox host; extensions depend on O5 |

---

## 11. Security and data

The POC states that it has no encryption or login on MQTT. This design improves what it reasonably can for a reference application.

| Area | Design |
|---|---|
| Secrets | Database tokens are generated at setup and kept in protected files. None are typed into source code |
| Browser | The React front end never holds a database token. It talks only to the UI container's server side |
| Least privilege | The hub's token for the central database can only write. The UI container's token can only read vitals and write run results |
| Collector | Its interface has no login and it runs with wide access to the host. Its port on the hub accepts connections only from the central server (Proposed, P6) |
| MQTT | Login and encryption are supported and can be switched on (O3) |
| Untrusted input | Topic names from devices become database tags and are later used in queries. The bridge accepts only the expected pattern, and the UI's server side checks names before using them in a query |
| Isolation | Unchanged from the POC: nothing on the upstream network can open a connection into the room network |
| Data | All data is simulated. No patient data is used |
| Use | The application remains a reference and is not for clinical deployment |

---

## 12. Delivery phases

| Phase | Content | Outcome |
|---|---|---|
| 0 | Confirm the Proposed items and the Open items; obtain the three machines and the dongle | Work can start |
| 1 | The POC unchanged on three machines, wired only, with the central server and the POC dashboard together on machine C (Proposed, P7) | The flow works in our lab and we have the owners' baseline |
| 2 | Simulator changes; bridge corrections; fixed limits turned into settings; metrics collector on the Proxmox host | A load that can be raised, and figures that can be trusted |
| 3 | React UI: ward overview, patient detail, sizing view, report | The user interface in section 9 and a capacity result, wired |
| 4 | Dongle and access point; wired against wireless | Wireless capacity |
| Later | Items that depend on Open decisions | – |

---

## 13. Risks

| Risk | Effect | Response |
|---|---|---|
| Docker on the Proxmox host is untested | The collector cannot run where it sees the whole box | Try it in Phase 2 before building on it |
| The collector's power measurement is untested on the Proxmox kernel | No power figures | Report processor and memory only until resolved |
| The collector adds its own load to the device under test | Resource figures are overstated | Measure the box idle with the collector running, and state it in the report |
| The collector gives whole-box figures only | We cannot say which part of the hub used the processor | O5 |
| The load is too light to stress the box | The processor is never the limit, and the capacity is set by the wireless link or the software | Consider waveforms (O1) |
| The bridge, not the hardware, limits throughput | We would be sizing our own script | Bridge corrections in Phase 2 |
| Clock differences between machines | Wrong latency figures | Section 5.4 |
| The simulator machine falls behind | False capacity limit | Achieved-rate check; more efficient simulator |
| One radio for all simulated monitors | Wireless results look better than a real room | Stated in the report |
| Limited support from the owners | Questions on the Proxmox and router setup go unanswered | Keep their setup unchanged where possible |
| The JIRA acceptance text has not been seen | The design may miss a stated requirement | Review against the ticket before Phase 1 |
| Third-party licences | Release delay | Confirm in the open-source scan |

---

## 14. Open items

| # | Item | Why it matters |
|---|---|---|
| O1 | Should the simulator also send waveforms (for example ECG)? | Vitals at one message per second is a very light load. Waveforms make sizing more meaningful and add work to the simulator, bridge and UI |
| O2 | Should any analytics or AI run on the hub? | Without it the application has no AI story. The owners have dropped their plan for it |
| O3 | Should MQTT login and encryption be on by default? | On is safer. Off matches the POC and its published figures |
| O4 | Should the hub resend stored data to the central server after the uplink recovers? | The POC leaves a gap in the central data after an outage |
| O5 | Do we need resource use split by part, or disk, network and wireless link figures? | The collector does not provide them today. Adding them means extending it |
| O6 | Should load be started or changed from the UI? | Today it can only be started on machine B. Machine C cannot reach into the room network, so this needs a design of its own |
| O7 | JIRA acceptance criteria for ITEP-97802 | Not yet reviewed against this design |
| O8 | Does the router setup script fix processor or memory values? | If so they become settings under D5. The script has not been read for this |
| O9 | Confirm P1 to P7 | They are this document's suggestions, not decisions |
