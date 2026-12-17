# How it works

Data Digitization turns what a scientist sees, says or writes at the bench into a **confirmed
observation**: reviewed text and lab tags, signed, and linked to a sample ID.

## The life of an observation

```mermaid
stateDiagram-v2
    [*] --> processing: photo, scan or voice note captured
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
| `processing` | The AI models are reading the file | Wait, or delete |
| `review` | A draft waits for a person | Edit, suggest tags again, approve, reject, delete |
| `approved` | A confirmed observation: signed | Read, verify, download the signed record. Nothing else |
| `rejected` | Set aside by a reviewer, unsigned | Read, delete |
| `error` | Reading failed; the original is stored | Process again, delete |

## The pipeline

```mermaid
flowchart TB
    U["Upload, recording or camera photo"] --> C["Check the file by its content<br/>store the original, SHA-256"]
    C -->|photo or scan| P["Render pages<br/>(upright, PDF pages to images)"]
    C -->|voice note| S["Speech to text<br/>Whisper · audio-analyzer"]
    P --> O["Text reading (OCR)<br/>PP-OCR on OpenVINO · in the service"]
    P --> V["Vision-language reading<br/>Qwen3-VL · OVMS"]
    O --> D["Compare the two readings<br/>word by word"]
    V --> D
    D --> T["Draft text"]
    S --> T
    T --> G["Suggest lab tags<br/>Qwen3-VL, held to the vocabulary"]
    T --> I["Find the sample ID<br/>against the sample registry"]
    G --> R["Review by a person"]
    I --> R
    R --> A["Approve: build the record, sign it<br/>TPM"]
    A --> E["Evidence store"]
```

1. **Check and store.** An upload is classified by its extension and confirmed by its content
   (an image must decode, a PDF must open, audio must start with a known container). The original is
   stored unchanged under a name the service chooses, with its SHA-256.
2. **Pages.** A photo is turned upright from its EXIF data; a PDF is rendered page by page. The page
   images are what OCR and the vision-language model read and what the reviewer sees.
3. **Two readings.** OCR and the vision-language model read each page at the same time and
   independently. OCR runs inside digitization-service; the vision-language model is called on OVMS
   with the page image. If one fails, the draft is made from the other with a warning; if both fail,
   the observation goes to `error`.
4. **Comparison.** The readings are compared word by word, ignoring case and punctuation. Where they
   agree the reading is likely right; where they differ the reviewer is shown both.
5. **Draft text.** The vision-language reading (`review.primary_reading`), or the speech-to-text
   transcript for a voice note.
6. **Lab tags.** The same model maps the draft text to `configs/lab-tags.yaml`. Its answer is held
   to the vocabulary by structured output, with "not stated" as a choice for every category so it
   never has to invent a value; whatever it replies, only vocabulary values are kept.
7. **Sample ID.** The note's words are matched against the sample registry (`S-12`, `s12` and
   `S 12` are the same ID). In order: the sample picked at capture; the first registry ID in the
   note; a word that looks like a misread ID (`S-1Z`), kept as written and marked invalid, with the
   nearest valid IDs as suggestions.
8. **Review.** Every correction is written to the review history with who made it, when, and the old
   and new value.
9. **Approve and sign.** See below.

## The signed record

Approval needs a reviewer name, text, and a sample ID that is in the registry. The service then
builds the record, signs it, and stores the exact signed bytes with the signature and public key.

```json
{
  "schema": "hl-ai-data-digitization/confirmed-observation/v1",
  "observation_id": "82204150ca864445a718af0383e2fbbe",
  "sample_id": "S-12",
  "batch_id": "B-7",
  "text": "S-12 looks cloudy, slight yellow tint after dextrose feed. Some foam on top.",
  "tags": { "appearance": "turbid", "colour": "yellow", "foam": "slight" },
  "source": {
    "kind": "image", "name": "note-s12.jpg", "media_type": "image/jpeg",
    "size_bytes": 74309, "sha256": "e0b25d33…"
  },
  "extraction": {
    "models": { "ocr": "…", "vision_language": "…", "tags": "…" },
    "readings_sha256": "7b3fdf23…"
  },
  "review_history_sha256": "8f18344b…",
  "captured_at": "2026-12-17T13:43:15+00:00",
  "reviewed_by": "Scientist A",
  "approved_at": "2026-12-17T13:46:49+00:00"
}
```

The signed bytes are this record as canonical JSON: keys sorted, no spaces, UTF-8. The record holds
digests of the original file, of the machine readings and of the review history, so one signature
covers all of them.

### Signing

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

### Verification

`GET /api/observations/<id>/verification` (and the Observations page) rebuilds the record from what
is stored now and compares it with what was signed:

| Check | Fails when |
|---|---|
| `signature` | The signed bytes, the signature or the stored public key were changed |
| `key` | The record was signed with a key that is not this machine's (for example re-signed after a change) |
| `record` | Text, tags, sample, batch, reviewer or approval time in the database differ from the signed record |
| `original` | The original file was changed or removed |
| `readings` | The stored machine readings were changed |
| `history` | A review history entry was changed, added or removed |

## Evidence store

```text
data/evidence-store/
  observations.db                      observations and review history (SQLite)
  evidence/<observation id>/
    original.<ext>                     the file exactly as uploaded
    pages/page-001.jpg ...             the pages as OCR and the vision-language model saw them
  keys/tpm/key.pub, key.priv           the TPM-wrapped signing key
  keys/software/private_key.pem        only when the software provider has signed
```

## API

Interactive docs: <http://127.0.0.1:8090/api/docs>.

| Method and path | |
|---|---|
| `GET /api/status`, `/api/config`, `/api/metrics` | Service readiness; models, devices, tag vocabulary, limits; hardware metrics |
| `GET /api/samples` | The sample registry |
| `POST /api/observations` | Capture: multipart `file`, optional `language`, `sample_id`, `captured_by`. Returns `202` |
| `GET /api/observations` | List; filters `status`, `sample_id`. Confirmed ones carry `verified` |
| `GET /api/observations/{id}` | One observation with its review history |
| `PATCH /api/observations/{id}` | Corrections in review: `reviewer` and any of `text`, `tags`, `sample_id` |
| `POST /api/observations/{id}/tags` | Suggest the tags again from the saved text |
| `POST /api/observations/{id}/approve` | Sign: `reviewer` |
| `POST /api/observations/{id}/reject` | `reviewer`, `reason` |
| `POST /api/observations/{id}/process` | Read a failed observation again |
| `DELETE /api/observations/{id}` | Any observation that is not confirmed |
| `GET /api/observations/{id}/original`, `/pages/{n}` | The original file; a page image |
| `GET /api/observations/{id}/record`, `/verification` | The signed record; the verification checks |

## What is reused

| From | What |
|---|---|
| Open Edge Platform | `intel/audio-analyzer` (speech to text), OpenVINO Model Server (model serving and download), performance-tools (metrics) |
| Education AI Suite Smart Classroom | The PP-OCR pre- and post-processing on OpenVINO (`components/ocr/openvino`), the choice of Whisper, PP-OCRv6 and Qwen3-VL, the model configuration file read by each service |
| Medical Scribe (this suite) | The service layout: gateway, Next.js UI, FastAPI service, `configs/model-config.yaml`, Makefile targets, the performance panel |
