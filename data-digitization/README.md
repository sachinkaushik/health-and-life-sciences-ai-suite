# Data Digitization

Photograph or scan a lab notebook page, or record a voice note at the bench. The note is read by AI
models on the device, a person checks and corrects the reading, and the confirmed observation is
signed and linked to its sample ID. All AI runs on Intel® Core™ Ultra CPU, GPU and NPU: no image,
audio or text leaves the machine.

This is the Data Digitization component of the Biopharma suite design, built as a standalone app of
the Health and Life Sciences AI Suite. It reuses what the Education AI Suite Smart Classroom uses for
the same steps (speech to text, PP-OCR on OpenVINO, a Qwen3-VL vision-language model on OpenVINO
Model Server, the resource monitor) and adds what a lab record needs: lab tags, comparison of two
readings, human review, the link to a sample, signing, and an evidence store.

> This software is for reference and evaluation. It is not validated for regulated (GxP) use, and how
> well it reads real handwriting has not been measured: see [Known limitations](#known-limitations).

## Architecture

![Data Digitization high-level architecture](docs/user-guide/_assets/architecture.png)

Source: [architecture.svg](docs/user-guide/_assets/architecture.svg) (edit it, then re-render the PNG). The same as text:

```mermaid
flowchart LR
  B["Browser"] -->|":8090"| GW["gateway<br/>nginx"]
  GW -->|"/"| UI["ui<br/>Next.js (presentation)"]
  GW -->|"/api"| DS["digitization-service<br/>Data Digitization API<br/>OCR · review · signing · evidence store"]
  DS --> STT["audio-analyzer<br/>OEP · speech to text: Whisper"]
  DS --> VLM["ovms<br/>OpenVINO Model Server · Qwen3-VL"]
  DS -->|"/dev/tpmrm0"| TPM["TPM 2.0<br/>signing key"]
  DS -.->|":9000"| MC["metrics-collector<br/>performance-tools"]
```

| Service | Image | What it does |
|---|---|---|
| gateway | `intel/hl-ai-data-digitization-gateway` | The only published port. UI at `/`, API at `/api` |
| ui | `intel/hl-ai-data-digitization-ui` | Capture, review, Observations and System pages. Calls only `/api` |
| digitization-service | `intel/hl-ai-data-digitization-service` | The API and the pipeline: checks uploads, renders pages, runs PP-OCR on OpenVINO, compares the two readings, maps the text to lab tags, finds the sample ID, records the review, signs with the TPM. Stores observations and review history in SQLite, and the original files next to it |
| audio-analyzer | `intel/audio-analyzer:latest` (OEP) | Speech to text: Whisper on OpenVINO |
| ovms | `openvino/model_server:2026.4.1-gpu` (official) | The vision-language model: reads the page image, and maps the note to lab tags |
| metrics-collector | `intel/retail-benchmark` | performance-tools: CPU, GPU, NPU, memory and power on `:9000` |

How an observation moves through these: [docs/user-guide/how-it-works.md](docs/user-guide/how-it-works.md).

## Requirements

- Ubuntu 24.04 on Intel® Core™ Ultra (built and run on Arrow Lake, Core Ultra 7 265K), with the Intel
  GPU kernel driver; the NPU driver if you use the NPU.
- Docker with Compose v2.
- A TPM 2.0 for hardware signing (`/dev/tpmrm0`; Intel® PTT is one). Without it the app signs with a
  software key and says so on every record.
- About 7 GB of disk for images and 6 GB for models. No Hugging Face token is needed: the default
  models are public.

## Quick start

```bash
make up                # builds the app images, starts every service, waits until healthy
```

Open <http://127.0.0.1:8090>. The first start downloads the models into `models/` (about 5 GB) and
exports Whisper to OpenVINO; `make download-models` does the same ahead of time. A first run, step
by step: [docs/user-guide/get-started.md](docs/user-guide/get-started.md).

Start the app with `make`, not with `docker compose` directly: `make` passes the TPM device and the
host group that may use it to the service. Without them the service has no TPM and signs with a
software key.

| Command | |
|---|---|
| `make status` | Container state and health |
| `make download-models` | Download the configured models (run again after changing a model) |
| `make build` | Build the app images from source |
| `make test` | Run the digitization-service unit tests in a throwaway container |
| `make logs SERVICE=digitization-service` | Follow one service's log |
| `make down` | Stop (models and data stay) |
| `make help` | All targets |

## Using it

1. **Capture**: choose how under **Capture with**. Only the chosen group's buttons are enabled.
   - **Camera and microphone**: take photos and record a voice note. It is chosen by default when
     this computer has a camera or a microphone, and cannot be chosen when it has neither.
   - **File upload**: pick photos, scans (image or PDF) or recordings that are already files.

   What you capture is listed under **In this observation**. Add several photos, or photos and a
   voice note together, then choose **Read as one observation**: they are read together, reviewed
   once and signed as one record. Optionally give the sample first: **Scan label** reads the
   barcode or printed ID on the tube, or type the ID. Left empty, the sample ID is looked for in
   the note.
2. **Review**: the originals are shown next to what was read from them.
   - For photos and scans, text reading (OCR) and the vision-language model each read the pages;
     the words where they differ are highlighted, with both readings.
   - A voice note's transcript is shown on its own and added to the observation text after what
     was written, in the order captured.
   - Correct the text, the lab tags and the sample ID (scan the tube label, or type it). A sample
     ID that is not in the registry is marked, with the nearest valid IDs offered. How the ID was
     entered (scanned, typed, or found in the note) is kept with the record.
3. **Approve and sign**: needs your name, some text and a sample ID from the registry. The record is
   signed and from then on read-only. **Reject** sets a draft aside without signing it.
4. **Observations**: every observation with its status, sample, reviewer and signature. Each
   signature is checked again when the page loads; opening an observation shows each check and the
   review history, and offers the signed record as JSON.
5. **System**: the AI services and their models, live CPU / GPU / NPU / memory / power, and how long
   each AI step took per observation.

The camera and the microphone work in the browser only on `https` or `localhost`. Uploading works
everywhere.

## Configuration

### Models and devices (`configs/model-config.yaml`)

Edit [configs/model-config.yaml](configs/model-config.yaml), then `make download-models` and
`make restart`.

| Section | Keys (default) | |
|---|---|---|
| `speech-to-text` | `model` (`openai/whisper-large-v3-turbo`), `device` (`GPU`), `precision` (`int8`), `language` (`auto`) | Device: `CPU`, `GPU`, `NPU` |
| `ocr` | `detection_model` (`PaddlePaddle/PP-OCRv6_small_det_onnx`), `recognition_model` (`PaddlePaddle/PP-OCRv6_small_rec_onnx`), `device` (`CPU`), `min_confidence` (`0.5`) | PaddleOCR ONNX repositories on Hugging Face. The service image has the OpenVINO CPU plugin only |
| `vision-language` | `model` (`OpenVINO/Qwen3-VL-4B-Instruct-int4-ov`), `device` (`GPU`), `cache_size` (`0`) | Any Hugging Face OpenVINO vision-language repository. Device: `CPU`, `GPU`, `NPU`, `AUTO` |
| `vision-language.generation` | `temperature` (`0.0`), `max_tokens` (`1024`) | |

The prompts for reading a page and for mapping to lab tags are `prompts` in the same file. They are
read for every observation, so prompt edits apply without a restart.

### Behaviour (`configs/app-config.yaml`)

The limits of one observation (`upload.max_mb` for all its files together, also
`client_max_body_size` in [services/gateway/default.conf](services/gateway/default.conf);
`upload.max_files`; `documents.max_pages`), the PDF render
resolution, which reading becomes the draft text (`review.primary_reading`), and the signing provider
(`signing.provider`: `auto`, `tpm` or `software`). Applies after `make restart`.

### Lab tags and samples

- [configs/lab-tags.yaml](configs/lab-tags.yaml): the tag vocabulary, one value per category. It is
  an example: replace it with the lab's own. Read for every observation.
- [configs/samples.csv](configs/samples.csv): the valid sample IDs with their batch. It stands in
  for the Data Context Layer, which is meant to supply this list. Re-read when it changes.

### Deployment (environment variables)

Export them in the shell or pass them to make, for example `make up UI_PORT=9090`.

| Variable | Default | |
|---|---|---|
| `BIND_ADDRESS` / `UI_PORT` | `127.0.0.1` / `8090` | Where the UI is published |
| `REGISTRY` | `false` | `false`: build the app images from source; `true`: run published images (none are published yet) |
| `REGISTRY_URL`, `TAG` | `intel/`, `latest` | App image names: `${REGISTRY_URL}hl-ai-data-digitization-<service>:${TAG}`; `TAG` is also the `intel/audio-analyzer` and `intel/retail-benchmark` tag |
| `OVMS_TAG` | `2026.4.1-gpu` | `openvino/model_server` tag |
| `TPM_DEVICE`, `TSS_GID` | `/dev/tpmrm0` and the `tss` group when the host has them | The TPM given to digitization-service |
| `HF_TOKEN` | — | Only for a gated model |

## API

The UI is a client of the same API that other systems can use. Interactive docs:
<http://127.0.0.1:8090/api/docs>.

```bash
curl -F file=@note.jpg -F captured_by='Scientist A' localhost:8090/api/observations   # starts reading; returns the id
curl -F file=@note.jpg -F file=@voice.wav localhost:8090/api/observations             # several files, one observation
curl localhost:8090/api/observations/<id>                                              # poll: status, readings, draft
curl -X PATCH localhost:8090/api/observations/<id> -H 'Content-Type: application/json' \
     -d '{"reviewer":"Scientist A","text":"S-12 looks cloudy","sample_id":"S-12"}'     # corrections
curl -X POST localhost:8090/api/observations/<id>/approve -H 'Content-Type: application/json' \
     -d '{"reviewer":"Scientist A"}'                                                   # sign
curl localhost:8090/api/observations/<id>/record                                       # the signed record
curl localhost:8090/api/observations/<id>/verification                                 # does it still match?
```

## Security

- The app has **no login**. The reviewer is the name the person types; it is written into the review
  history and the signed record, but it is not authenticated. The app is published on `127.0.0.1`
  only. Before exposing it on a network, put a TLS reverse proxy with authentication in front of the
  gateway.
- The TPM signature shows that a record was approved on this machine and has not changed since. It
  does not show which person approved it.
- Only the gateway publishes a port; every other service is on the internal `data-digitization`
  network. Services run as non-root users. `metrics-collector` runs privileged with the host PID
  namespace and network because it reads hardware counters (as in the other suite apps).
- An upload is accepted by its content, not its name, and is stored under a name the service
  chooses. Originals are served as downloads with their stored media type.
- Observations, original files and review history are lab records. They are stored in
  `data/evidence-store/`; protect and back up that folder. `data/evidence-store/keys/` holds the
  TPM-wrapped key blobs (usable only with this machine's TPM) or the software key file.

## Known limitations

- **Handwriting accuracy is not measured.** The pipeline was run end to end on synthetic notebook
  pages in a printed italic font and on a synthetic voice note, which both readers got right. That
  says nothing about real handwriting: there is no test set, no accuracy target, and no fine-tuning.
- **Label scanning is untested on real tubes.** It read generated labels (QR, Code 128, DataMatrix,
  and printed text) on a flat grey background. Curved tubes, glare, small or frosted labels and the
  lab's actual label format have not been tried, and the live camera path was not exercised. Printed
  text next to a barcode was misread once (`S-10` as `1S-10`); such a reading is shown, not used.
- **Lab tags are suggestions.** On eight trial notes the 4B model usually picked the stated values,
  but it also inferred a value the note did not state and missed one that it did. The reviewer sets
  the final tags.
- **Linux only.** The requirement names Windows first; this app follows the suite's Docker on Ubuntu
  layout. A Windows version would follow Smart Classroom's Windows setup and is not built.
- **The sample registry is a CSV file** and the confirmed observation is not sent anywhere: the Data
  Context Layer does not exist yet. `GET /api/observations/<id>/record` is what it would receive.
- **Software signing fallback.** With `signing.provider: auto` a machine without a usable TPM signs
  with a key file. Records say which provider signed them; set `tpm` to refuse instead.
- A signature can be verified on the machine that made it. Moving the data folder to another machine
  leaves TPM-signed records unverifiable there ("signed with this machine's signing key" fails).
- **The camera and microphone path is tested with stand-ins.** Taking a photo and recording a voice
  note into one observation was run in a browser with a generated video and audio stream, not a
  real camera and microphone. The same two files sent through the API were read, signed with the
  TPM and verified.
- **Whether a device is present is the browser's answer.** "Camera and microphone" is offered when
  the browser lists a camera or microphone. A device the browser may not use (permission refused,
  page not on `localhost` or `https`) shows as an error when used, or as not available.
- OCR runs on the CPU only. HEIC photos are not accepted. One observation holds up to 10 files,
  10 pages and 100 MB.
