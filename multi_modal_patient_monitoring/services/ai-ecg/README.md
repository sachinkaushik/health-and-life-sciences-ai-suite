
# AI ECG Service (Python)


HuBERT-ECG produces a feature embedding for the displayed lead using OpenVINO.
VitalDB OpenECG 0.11.0 runs its bundled v6 ONNX codec on CPU to estimate rhythms
and P/QRS/T intervals independently for each lead. The ECG image build installs
the pinned package with its weights. No separate OpenECG model download is needed.
Rebuild the local application from the project root with `make run REGISTRY=false`.

The file and streaming prediction routes return the first lead's waveform,
rhythm (`result`) and `hubert_embedding`. `openecg.display_lead` identifies this
lead. `openecg.by_lead` contains each lead's estimated rhythm, intervals in ms
and fraction of evaluated samples assigned to each rhythm. These fractions are
not probabilities of disease. Missing intervals are not zero measurements.
`hubert_inference_ms` and the legacy `inference_ms` time only the HuBERT forward pass.

Input is a MATLAB `val` array, leads by samples, with at least 10 seconds of
signal for OpenECG. For multi-lead files (up to 12 leads), include `lead_names`
in row order, integer sample rate `fs` in Hz, and a scalar `counts_per_mv`
shared by all leads (use 1 for millivolt input). Samples must already be
baseline-offset corrected. For legacy single-lead CinC 2017 recordings
without metadata, defaults are 300 Hz and 1000 counts/mV. OpenECG receives a
resampled 500 Hz signal in mV. The dashboard shows the first lead, not a fused
12-lead diagnosis. This integration is for research; it has not been clinically validated.

## Real 12-lead examples

The demo includes six recordings adapted from Wagner et al., [PTB-XL v1.0.3](https://doi.org/10.13026/kfzx-aw45), PhysioNet, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See also the [dataset paper](https://doi.org/10.1038/s41597-020-0495-6). Each is 10 seconds at 500 Hz. The importer converts WFDB to MAT, subtracts each channel's baseline and scales it to 1000 counts/mV. It preserves the source's row order and records attribution inside the MAT file.

| File in `backend/data` | PTB-XL rhythm annotation (record level) |
| --- | --- |
| `ptbxl_00001_hr.mat` | SR (sinus rhythm) |
| `ptbxl_00009_hr.mat` | SR (sinus rhythm) |
| `ptbxl_00038_hr.mat` | SR (sinus rhythm) |
| `ptbxl_00318_hr.mat` | AFIB (atrial fibrillation) |
| `ptbxl_00452_hr.mat` | AFIB (atrial fibrillation) |
| `ptbxl_00569_hr.mat` | AFIB (atrial fibrillation) |

To reproduce a file or fetch another 500 Hz record, run from the project root in a separate Python environment (not the inference container):

```bash
python -m pip install 'wfdb==4.3.0' 'pandas<3'
python services/ai-ecg/backend/scripts/import_ptbxl.py 318
```

For a running service, upload the generated file with `POST /upload`, then open `GET /predict/ptbxl_00318_hr.mat` and inspect `openecg.by_lead`. On a fresh local image build the files are included automatically. The displayed lead is I. The [OpenECG v6 model card](https://github.com/vitaldb/openecg/blob/main/openecg/models/codec_v6_MODEL_CARD.md) specifies one channel at a time; the external rhythm audit used lead II. Outputs for other leads are exploratory, not independently validated by that audit. Comparing per-lead predictions with these record-level annotations is a smoke test, not a performance benchmark.