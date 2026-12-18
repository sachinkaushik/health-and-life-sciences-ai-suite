# Get started

## 1. Check the machine

- Ubuntu 24.04 on Intel® Core™ Ultra, Docker with Compose v2.
- The Intel GPU driver (`ls /dev/dri` shows `renderD128`); for the NPU, `ls /dev/accel` shows `accel0`.
- For hardware signing, a TPM 2.0: `ls /dev/tpmrm0`. The app runs without one and then signs with
  a software key.

## 2. Start

```bash
cd data-digitization
make up
```

`make up` builds the three app images, starts every service and waits until all are healthy. The
first start downloads about 5 GB of models into `models/`. Behind a proxy, export `http_proxy`,
`https_proxy` and `no_proxy` first; they are passed to the builds and to the services that download.

```bash
make status        # every service "running", the AI services "(healthy)"
```

Open <http://127.0.0.1:8090>. From another computer, forward the port first, for example
`ssh -L 8090:127.0.0.1:8090 <user>@<host>`: the app listens on `127.0.0.1` only, and the browser
allows the camera and microphone only on `localhost` or `https`.

## 3. Check the System page

Open **System**. All four AI services should be ready:

| Service | Ready means |
|---|---|
| Speech to text | Whisper is exported and loaded |
| Vision-language model | Qwen3-VL is loaded in OpenVINO Model Server |
| Text reading (OCR) | The PP-OCR models are downloaded and compiled |
| Signing (tpm) | The TPM signing key loads. `Signing (software)` means no TPM is in use |

## 4. Digitize a first note

The sample registry [configs/samples.csv](../../configs/samples.csv) ships with example samples
`S-10` to `S-13` (batch `B-7`) and `S-20`, `S-21` (batch `B-8`).

1. Write on paper: `S-12 looks cloudy, slight yellow tint`. Photograph it.
2. On **Capture**, choose **File upload** under **Capture with**, then **Choose files** and pick
   the photo. With a camera on this computer, **Camera and microphone** and **Take photo** do the
   same. The photo appears under **In this observation**.
3. Choose **Read observation**. The observation page opens and shows "Reading the page…" for some
   seconds.
4. Compare the original on the left with **Two readings compared** and the **Observation text**.
   Correct the text where the reading is wrong.
5. Check the **Lab tags** (`appearance: turbid`, `colour: yellow`) and the **Sample ID**
   (`S-12`, "In the registry · batch B-7").
6. Enter your name under **Reviewed by** and choose **Approve and sign**.
7. The **Signature** panel shows what signed the record and the result of each verification check.
   **Observations** lists it as Confirmed and Verified.

For a voice note, choose **Record voice**, say for example "Sample S 13 looks clear, no particles",
choose **Stop recording**, then **Read observation**.

To capture a photo and a voice note as one observation, add both before reading: **Take photo**,
then **Record voice** and **Stop recording** (or the other way round, or a photo while recording).
Both are listed under **In this observation**; **Read as one observation** reads them together,
and one **Approve and sign** signs both.

When the note does not name its sample, choose **Scan label** next to the Sample ID field (on
**Capture** or at review) and show the tube's barcode or printed ID to the camera, or type the ID.

## 5. Make it yours

- Replace [configs/samples.csv](../../configs/samples.csv) with the lab's sample and batch IDs.
- Replace [configs/lab-tags.yaml](../../configs/lab-tags.yaml) with the lab's tag vocabulary.
- Change models and devices in [configs/model-config.yaml](../../configs/model-config.yaml), then
  `make download-models` and `make restart`.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| System shows `Signing (software)` on a machine with a TPM | The service was started without the TPM device, usually with `docker compose up` instead of `make up`. Run `make up`. Check with `docker exec data-digitization-service ls -l /dev/tpmrm0`: a character device owned by the `tss` group id |
| **Approve and sign** fails with "the TPM cannot be used" | `signing.provider` is `tpm` and the TPM is not reachable. See the row above, or set `auto` |
| **Camera and microphone** cannot be chosen | The browser found no camera or microphone, or the page is not on `localhost` or `https` (the text under the choice says which). Forward the port (step 2), plug in a device, or use **File upload** |
| **Choose files** is greyed out | **Camera and microphone** is chosen. Choose **File upload** |
| An AI service stays "not ready" | `make logs SERVICE=ovms` (or `audio-analyzer`, `digitization-service`). The first start waits for the model download |
| "Text reading (OCR) failed" warning on an observation | The OCR models could not be downloaded (no network or proxy at first start). Fix the proxy, `make download-models`, then `make restart` |
| A photo from an iPhone is refused | HEIC is not accepted. Set the camera to "Most compatible" (JPEG) or convert the photo |

To start again with an empty evidence store, stop the app and remove its data folder:

```bash
make down
rm -r data/evidence-store data/speech-to-text
make up
```

This deletes every observation, original file and the signing key blobs.
