# How it works

Data Digitization turns what a scientist sees, says or writes at the bench into a **confirmed
observation**: reviewed text and lab tags, signed, and linked to a sample ID.

An observation holds one or more files captured together: photos, scans and voice notes, in any
mix. They are read into one draft, reviewed once and signed as one record.

## The life of an observation

```mermaid
stateDiagram-v2
    [*] --> processing: photos, scans, voice notes captured
    processing --> review: readings ready
    processing --> error: nothing could be read
    error --> processing: process again
    review --> review: reviewer corrects text, tags, sample
    review --> approved: approve and sign
    review --> rejected: reject
    approved --> [*]
```

| Status | Meaning | What can be done |
|---|---|---|
| `processing` | The AI models are reading the files | Wait, or delete |
| `review` | A draft waits for a person | Edit, suggest tags again, approve, reject, delete |
| `approved` | A confirmed observation: signed | Read, verify, download the signed record. Nothing else |
| `rejected` | Set aside by a reviewer, unsigned | Read, delete |
| `error` | Reading failed; the originals are stored | Process again, delete |

## The pipeline

```mermaid
flowchart TB
    U["Camera photos, voice recording or uploaded files<br/>one or several, sent together"] --> C["Check each file by its content<br/>store the originals, SHA-256"]
    C -->|photos and scans| P["Render pages<br/>(upright, PDF pages to images)"]
    C -->|voice notes| S["Speech to text<br/>Whisper · audio-analyzer"]
    P --> O["Text reading (OCR)<br/>PP-OCR on OpenVINO · in the service"]
    P --> V["Vision-language reading<br/>Qwen3-VL · OVMS"]
    O --> D["Compare the two readings<br/>word by word"]
    V --> D
    D --> T["One draft text<br/>in the order captured"]
    S --> T
    T --> G["Suggest lab tags<br/>Qwen3-VL, held to the vocabulary"]
    T --> I["Find the sample ID<br/>against the sample registry"]
    G --> R["Review by a person"]
    I --> R
    R --> A["Approve: build the record, sign it<br/>TPM"]
    A --> E["Evidence store"]
```

1. **Check and store.** Each file is classified by its extension and confirmed by its content
   (an image must decode, a PDF must open, audio must start with a known container). The originals
   are stored unchanged under names the service chooses, each with its SHA-256. One file that is
   refused refuses the whole capture, so an observation is never stored with a part missing.
2. **Pages.** A photo is turned upright from its EXIF data; a PDF is rendered page by page. Pages
   are numbered through all the photos and scans of the observation, in the order captured. The page
   images are what OCR and the vision-language model read and what the reviewer sees.
3. **Two readings.** OCR and the vision-language model read each page at the same time and
   independently. OCR runs inside digitization-service; the vision-language model is called on OVMS
   with the page image. If one fails, the draft is made from the other with a warning.
4. **Comparison.** The two readings of what was written are compared word by word, ignoring case
   and punctuation. Where they agree the reading is likely right; where they differ the reviewer is
   shown both. A voice note has one reading, so it is not compared.
5. **Draft text.** One text for the observation, file by file in the order captured: for a photo
   or scan the vision-language reading (`review.primary_reading`), for a voice note its
   transcript. A file that could not be read is left out with a warning; the observation goes to
   `error` only when nothing at all could be read.
6. **Lab tags.** The same model maps the draft text to `configs/lab-tags.yaml`. Its answer is held
   to the vocabulary by structured output, with "not stated" as a choice for every category so it
   never has to invent a value; whatever it replies, only vocabulary values are kept.
7. **Sample ID.** The note's words are matched against the sample registry (`S-12`, `s12` and
   `S 12` are the same ID). In order: the ID scanned from the tube label or typed at capture; the
   first registry ID in the
   note; a word that looks like a misread ID (`S-1Z`), kept as written and marked invalid, with the
   nearest valid IDs as suggestions.

   **Scan label** (at capture and at review) takes a photo of the tube label and reads a barcode
   (1D, QR or DataMatrix) with zxing-cpp, else the printed text with OCR. Only an ID that is in the
   registry fills the field; otherwise the dialog shows what the label reads. The photo of the
   label is not stored. Each observation records how its sample ID was entered (`sample_source`:
   `scanned`, `typed` or `note`), in the review history and in the signed record.
8. **Review.** Every correction is written to the review history with who made it, when, and the old
   and new value.
9. **Approve and sign.** See below.

## The components

Six containers and the TPM. Only the gateway is reachable from outside; the rest talk on the
internal `data-digitization` network.

![Data Digitization high-level architecture](_assets/architecture.png)

### gateway

nginx, the single entry point, published on `127.0.0.1:8090`.

- Sends `/api/` to digitization-service and everything else to the ui.
- Limits an upload to 100 MB and sets the security headers.
- Allows the page to use the microphone and camera (`Permissions-Policy`), and nothing else.

### ui

A Next.js app that only presents: it holds no data and calls nothing but `/api`.

| Page | What it does |
|---|---|
| Capture (`/`) | Choose **Camera and microphone** or **File upload**; collect photos and a voice note into one observation; scan or type the sample ID; lists what waits for review |
| Review (`/observations/<id>`) | The original next to the readings; edit text, tags and sample; approve, reject; signature checks and review history |
| Observations (`/history`) | Every observation with status, sample, reviewer and signature result; filters |
| System (`/system`) | The AI services and models, hardware charts, time per AI step |

- The camera and microphone are the browser's own (`getUserMedia`, `MediaRecorder`); the photos and
  the recording are then sent like files.
- **Capture with** offers two groups, and only the chosen group's buttons are enabled. The page
  asks the browser which devices exist (`enumerateDevices`, no permission prompt): with a camera or
  microphone it starts on **Camera and microphone**; with neither, that choice is disabled and
  **File upload** is chosen. Plugging a device in or out updates it.
- What is captured waits in the **In this observation** list, in the browser, until **Read as one
  observation** sends it all in one request.
- While an observation is being read, the page asks for it again every 2 seconds.
- The reviewer's name is kept in the browser's local storage, not on the server.

### digitization-service

A FastAPI service: the API, the pipeline and the evidence store. It is the only component written
for this app that holds logic.

| Module | What it does |
|---|---|
| [main.py](../../services/digitization-service/app/main.py) | The API endpoints and the rules of each status (what may be edited, approved, deleted) |
| [documents.py](../../services/digitization-service/app/documents.py) | Accepts an upload by its content; turns a photo or PDF into upright page images |
| [ocr.py](../../services/digitization-service/app/ocr.py) | Text reading: PP-OCRv6 detection and recognition on OpenVINO (CPU), inside this service |
| [clients.py](../../services/digitization-service/app/clients.py) | Calls audio-analyzer (speech to text) and ovms (page reading, lab tags) |
| [compare.py](../../services/digitization-service/app/compare.py) | Compares the OCR and vision-language readings word by word |
| [tags.py](../../services/digitization-service/app/tags.py) | The lab tag vocabulary; keeps only vocabulary values from the model's answer |
| [samples.py](../../services/digitization-service/app/samples.py) | The sample registry; finds the sample ID in a note; nearest valid IDs for a misread one |
| [labels.py](../../services/digitization-service/app/labels.py) | Reads the sample ID from a tube label: barcode, else printed text |
| [pipeline.py](../../services/digitization-service/app/pipeline.py) | Runs the steps for one observation as a background task and writes the draft |
| [records.py](../../services/digitization-service/app/records.py) | Builds the record that is signed; verifies a stored observation against it |
| [signing.py](../../services/digitization-service/app/signing.py) | Signs with the TPM (or the software key) |
| [store.py](../../services/digitization-service/app/store.py) | SQLite and the evidence files |

- An upload returns at once with status `processing`; the pipeline runs on the server, so it
  finishes even if the browser is closed.
- OCR and the vision-language call for a page run at the same time.
- After a restart, an observation that was still `processing` is marked `error` and can be
  processed again from its stored original.

### audio-analyzer

The OEP `intel/audio-analyzer` image, unchanged. It turns a voice note into text.

- [services/audio-analyzer/entrypoint.sh](../../services/audio-analyzer/entrypoint.sh) reads
  `speech-to-text` from the model config and starts it with Whisper on OpenVINO.
- digitization-service posts the audio to `/v1/audio/transcriptions` and gets the text, the
  language and the duration back.
- Speaker diarization is off: a bench note has one speaker.

### ovms

The official OpenVINO Model Server image, unchanged, serving the Qwen3-VL vision-language model.

- [services/ovms/entrypoint.sh](../../services/ovms/entrypoint.sh) reads `vision-language` from the
  model config, pulls the model if it is not on disk, and serves it as a vision-language pipeline.
- It is called through its OpenAI-compatible endpoint `/v3/chat/completions` for two jobs:
  - **Read a page:** the page image and the `read-page` prompt go in; the transcribed text comes out.
  - **Suggest lab tags:** the draft text and the `lab-tags` prompt go in, with a JSON schema of the
    vocabulary, so the answer can only be vocabulary values or "not stated".
- It starts after audio-analyzer is healthy, so the two do not initialise the GPU together.

### metrics-collector

The performance-tools image used by the other suite apps. It reads CPU, GPU, NPU, memory and power
from the host and serves them on port 9000. digitization-service passes them on at `/api/metrics`,
and the UI's System page polls that every 3 seconds. It runs privileged on the host network
because the hardware counters are only readable there.

### TPM

Not a container: the machine's TPM 2.0 (Intel® PTT on Core™ Ultra), given to digitization-service
as `/dev/tpmrm0`. It holds the signing key and makes the signatures. See [Signing](#signing).

## The signed record

Approval needs a reviewer name, text, and a sample ID that is in the registry. The service then
builds the record, signs it, and stores the exact signed bytes with the signature and public key.

```json
{
  "schema": "hl-ai-data-digitization/confirmed-observation/v2",
  "observation_id": "82204150ca864445a718af0383e2fbbe",
  "sample_id": "S-12",
  "sample_source": "scanned",
  "batch_id": "B-7",
  "text": "S-12 looks cloudy, slight yellow tint after dextrose feed. Some foam on top.\n\nA few particles are visible.",
  "tags": { "appearance": "turbid", "colour": "yellow", "foam": "slight", "particles": "few" },
  "sources": [
    {
      "kind": "image", "name": "note-s12.jpg", "media_type": "image/jpeg",
      "size_bytes": 74309, "sha256": "e0b25d33…"
    },
    {
      "kind": "audio", "name": "voice-s12.wav", "media_type": "audio/wav",
      "size_bytes": 267620, "sha256": "5a1c09f2…"
    }
  ],
  "extraction": {
    "models": { "ocr": "…", "vision_language": "…", "speech_to_text": "…", "tags": "…" },
    "readings_sha256": "7b3fdf23…"
  },
  "review_history_sha256": "8f18344b…",
  "captured_at": "2026-12-17T13:43:15+00:00",
  "reviewed_by": "Scientist A",
  "approved_at": "2026-12-17T13:46:49+00:00"
}
```

The signed bytes are this record as canonical JSON: keys sorted, no spaces, UTF-8. The record holds
digests of every original file, of the machine readings and of the review history, so one signature
covers all of them: the photos and the voice note of one observation are signed together.

Records signed before an observation could hold several files have the schema `…/v1`, with one
`source` object where v2 has the `sources` list. They are verified in the form they were signed in.

### Signing

What happens on **Approve and sign**:

1. **Build the record.** The service assembles the record shown above from the reviewed
   observation, the stored original and the review history.
2. **Make it canonical.** The record is written as JSON with sorted keys and no spaces, so the same
   record always gives the same bytes.
3. **Sign in the TPM.** The bytes are hashed with SHA-256 and the TPM signs the hash with ECDSA
   P-256. The private key does the signing inside the TPM.
4. **Store.** The exact signed bytes, the signature and the public key are saved with the
   observation, which then becomes read-only.

Where the TPM key lives:

- **Created inside the TPM** on first use, with the attributes `fixedtpm` and
  `sensitivedataorigin`: the TPM generated it, and it cannot be exported or moved to another TPM.
- **Stored as a wrapped blob** in `data/evidence-store/keys/tpm/`. The blob is encrypted by the TPM
  and is useless without this machine's TPM. Nothing is stored permanently in the TPM itself.
- **Loaded for each signature** with `tpm2-tools`, under the owner hierarchy's primary key, which
  the TPM re-derives identically each time.

On Intel® Core™ Ultra the TPM is usually Intel® Platform Trust Technology (PTT): a firmware TPM
2.0 that runs isolated from the operating system, not a separate chip.

| Provider | Key | What the signature shows |
|---|---|---|
| `tpm` | ECDSA P-256, created inside the TPM with `tpm2-tools`. The private key never leaves the chip. Its TPM-wrapped blob is kept in `data/evidence-store/keys/tpm/` and loaded under the owner hierarchy's primary key for each signature; nothing is persisted in the TPM | The record was approved on this machine and is unchanged |
| `software` | The same algorithm with a key file in `data/evidence-store/keys/software/` | The record is unchanged. Whoever can read the key file can sign |

Both give a DER ECDSA signature over SHA-256 that any tool can check with the public key:

```bash
curl -s localhost:8090/api/observations/<id>/record > record.json
python3 - <<'EOF'
import base64, json
r = json.load(open("record.json"))
open("record.bin", "wb").write(r["signed_record"].encode())
open("signature.der", "wb").write(base64.b64decode(r["signature"]))
open("public.pem", "w").write(r["public_key"])
EOF
openssl dgst -sha256 -verify public.pem -signature signature.der record.bin   # Verified OK
```

#### What the signature does and does not prove

| Claim | Holds? |
|---|---|
| The record has not changed since approval | Yes. Any change to the text, tags, sample, original file, readings or history fails verification |
| It was signed on this machine | Yes, as checked on this machine: verification compares the signing key with this TPM's key |
| Which person approved it | No. The key has no password and the app has no login, so the reviewer name is whatever was typed |
| An outsider can confirm the key is in a real TPM | No. The key is not certified against the TPM's endorsement key, so a third party has only the public key |
| The approval time is trustworthy | No. It is the machine's clock, not a trusted timestamp |

The software provider is used when `signing.provider` is `software`, or is `auto` and the service
has no usable TPM (for example when started with `docker compose up` instead of `make up`). The
record and the UI then say "software key".

Proof of who approved, or proof to an outside auditor, would need user login with a per-user key and
TPM key certification. Neither is built.

### Verification

`GET /api/observations/<id>/verification` (and the Observations page) rebuilds the record from what
is stored now and compares it with what was signed:

| Check | Fails when |
|---|---|
| `signature` | The signed bytes, the signature or the stored public key were changed |
| `key` | The record was signed with a key that is not this machine's (for example re-signed after a change) |
| `record` | Text, tags, sample, how the sample ID was entered, batch, reviewer or approval time in the database differ from the signed record |
| `original` | Any of the original files was changed or removed |
| `readings` | The stored machine readings were changed |
| `history` | A review history entry was changed, added or removed |

## Evidence store

```text
data/evidence-store/
  observations.db                      observations and review history (SQLite)
  evidence/<observation id>/
    original-01.<ext>, -02.<ext> ...   the files exactly as uploaded, in the order captured
    pages/page-001.jpg ...             the pages as OCR and the vision-language model saw them
  keys/tpm/key.pub, key.priv           the TPM-wrapped signing key
  keys/software/private_key.pem        only when the software provider has signed
```

A store made by an earlier version is upgraded in place when the service starts: database columns
are added or merged, the files stay where they are (an observation from before several files keeps
its `original.<ext>`), and signed records are not rewritten.

## API

Interactive docs: <http://127.0.0.1:8090/api/docs>.

| Method and path | |
|---|---|
| `GET /api/status`, `/api/config`, `/api/metrics` | Service readiness; models, devices, tag vocabulary, limits; hardware metrics |
| `GET /api/samples` | The sample registry |
| `POST /api/samples/scan` | Read the sample ID from a photo of a tube label: multipart `file`. Returns `sample_id`, `valid`, `batch_id`, `method` (`barcode` or `text`), `read`, `suggestions` |
| `POST /api/observations` | Capture: multipart `file`, repeated to put several files in one observation; optional `language`, `sample_id`, `sample_source` (`scanned` or `typed`), `captured_by`. Returns `202` |
| `GET /api/observations` | List; filters `status`, `sample_id`. Confirmed ones carry `verified` |
| `GET /api/observations/{id}` | One observation with its review history |
| `PATCH /api/observations/{id}` | Corrections in review: `reviewer` and any of `text`, `tags`, `sample_id` (with `sample_source`) |
| `POST /api/observations/{id}/tags` | Suggest the tags again from the saved text |
| `POST /api/observations/{id}/approve` | Sign: `reviewer` |
| `POST /api/observations/{id}/reject` | `reviewer`, `reason` |
| `POST /api/observations/{id}/process` | Read a failed observation again |
| `DELETE /api/observations/{id}` | Any observation that is not confirmed |
| `GET /api/observations/{id}/originals/{n}`, `/pages/{n}` | The n-th original file; the n-th page image, counted through all photos and scans |
| `GET /api/observations/{id}/record`, `/verification` | The signed record; the verification checks |

## What is reused

Nothing in digitization-service is imported from Smart Classroom or pulled from OEP at run time.
The OCR code is adapted from Smart Classroom, the upload handling is new, and the other AI services
are unchanged images.

| Piece | Where it comes from | How |
|---|---|---|
| OCR logic | Smart Classroom | Copied and rewritten from its `components/ocr/openvino` into [app/ocr.py](../../services/digitization-service/app/ocr.py); it runs inside digitization-service |
| OCR models | Same as Smart Classroom | PP-OCRv6 small detection and recognition, downloaded as ONNX from Hugging Face and read directly by OpenVINO |
| Upload and file checks | New | [app/documents.py](../../services/digitization-service/app/documents.py) and the capture endpoint in [app/main.py](../../services/digitization-service/app/main.py), following the Medical Scribe upload pattern |
| PDF to page images | New | Uses `pypdfium2`, not Smart Classroom's PyMuPDF, which is AGPL-licensed |
| Speech to text | OEP | The `intel/audio-analyzer` image, unchanged |
| Vision-language model | OpenVINO Model Server | The official image, unchanged, as Smart Classroom also uses it |
| Metrics | performance-tools | The `intel/retail-benchmark` image, unchanged |
| Service layout | Medical Scribe (this suite) | Gateway, Next.js UI, FastAPI service, `configs/model-config.yaml`, Makefile targets, the hardware metrics on the System page |

Smart Classroom's OCR and upload code is not used directly because both are tied to its own session
folders, config loader and model manager, so they cannot be imported on their own.

### Gaps against "reuse from OEP"

- **OCR:** whether `edge-ai-libraries` has an OCR microservice that could replace the in-service
  OCR has not been checked.
- **Model download:** the OEP model-download service is not used. OVMS and audio-analyzer each
  download their own model, and digitization-service fetches the OCR models itself. Medical Scribe
  shows how to route downloads through model-download.
