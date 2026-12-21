import os
import time
from typing import Dict, Any

import numpy as np
from openvino import Core, PartialShape, Type, save_model
from openvino import opset13 as opset

import load
from inference_metrics import instrument
from inference.openecg_analysis import analyze_lead
from scipy.signal import resample_poly


BASE_DIR = os.path.dirname(os.path.dirname(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
MODEL_DIR = "/models/ai-ecg"


def resolve_data_path(filename: str) -> str:
    """Return the absolute path of ``filename`` inside DATA_DIR.

    Raises ValueError if the name would resolve outside DATA_DIR.
    """
    root = os.path.realpath(DATA_DIR)
    path = os.path.realpath(os.path.join(root, os.path.basename(filename)))
    if not path.startswith(root + os.sep):
        raise ValueError("invalid filename")
    return path


class HubertECGInferenceEngine:
    """Inference helper for the backbone ECG encoder IR.

    Currently this wraps the HuBERT-ECG encoder converted to
    OpenVINO IR (hubert_ecg_small_fp16.xml) and returns a pooled
    feature vector for a single ECG file. It does *not* perform
    AF/arrhythmia classification by itself; a downstream classifier
    would be needed for that.
    """

    def __init__(self) -> None:
        self.device = os.getenv("ECG_DEVICE", "GPU")
        self.core = Core()
        self.model_path = os.path.join(MODEL_DIR, "hubert_ecg_small_fp16.xml")

        if not os.path.exists(self.model_path):
            raise FileNotFoundError(
                f"ECG encoder IR not found at {self.model_path}. "
                "Ensure patient-monitoring-assets has generated it into /models/ai-ecg."
            )

        ov_model = self.core.read_model(self.model_path)

        # NPU requires static shapes — reshape dynamic dims to fixed input size
        if self.device.upper() == "NPU":
            try:
                ov_model.reshape({ov_model.input(0): PartialShape([1, 5000])})
                print("[INFO] ECG model reshaped to static [1, 5000] for NPU")
            except Exception as e:
                print(f"[WARNING] Failed to reshape ECG model for NPU: {e}")

            # NPU SDPA requires all inputs to be the same float type.
            # Convert attention mask (input[3]) from char/i8 to f32 to match other inputs.
            try:
                fixed_count = 0
                for node in ov_model.get_ordered_ops():
                    if node.get_type_name() == "ScaledDotProductAttention":
                        mask_input = node.input(3)
                        mask_type = mask_input.get_element_type()
                        if mask_type != Type.f32:
                            source_output = mask_input.get_source_output()
                            convert = opset.convert(source_output, Type.f32)
                            mask_input.replace_source_output(convert.output(0))
                            fixed_count += 1
                if fixed_count > 0:
                    # Serialize and reload to materialize graph changes
                    tmp_xml = "/tmp/ecg_npu_fixed.xml"
                    save_model(ov_model, tmp_xml)
                    ov_model = self.core.read_model(tmp_xml)
                    print(f"[INFO] Converted {fixed_count} SDPA attention masks to f32 for NPU")
                else:
                    print("[INFO] No SDPA attention mask conversion needed")
            except Exception as e:
                print(f"[WARNING] Failed to fix SDPA attention mask: {e}")

        room_id = os.getenv("ROOM_ID")
        self.compiled = instrument(
            self.core.compile_model(ov_model, self.device),
            workload=f"ai-ecg-{room_id}" if room_id else "ai-ecg",
            model=os.path.splitext(os.path.basename(self.model_path))[0],
        )
        self.output_port = self.compiled.output(0)

    def _prepare_input(self, ecg: np.ndarray, target_len: int = 5000) -> np.ndarray:
        """Prepare 1D ECG signal for encoder input.

        The current IR was converted with example input [1, 5000], so
        we truncate or zero-pad the signal to 5000 samples and cast to
        float32.
        """

        ecg = np.asarray(ecg, dtype=np.float32)
        if ecg.size >= target_len:
            seq = ecg[:target_len]
        else:
            seq = np.zeros(target_len, dtype=np.float32)
            seq[: ecg.size] = ecg

        return seq[None, :]  # shape (1, target_len)

    def predict(self, filename: str, *, embedding_only: bool = False) -> Dict[str, Any]:
        file_path = resolve_data_path(filename)
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"ECG file not found: {filename}")

        names, signals, rate, gain = load.load_recording(file_path)
        ecg = signals[0]
        encoder_signal = resample_poly(ecg.astype(np.float32) * (1000.0 / gain), 300, rate)
        input_tensor = self._prepare_input(encoder_signal)

        start = time.perf_counter()
        outputs = self.compiled([input_tensor])
        infer_ms = (time.perf_counter() - start) * 1000.0

        hidden = outputs[self.output_port]  # expected shape (1, T, D)
        # Mean-pool over time dimension to obtain a single embedding vector
        embedding = hidden.mean(axis=1).squeeze(0)  # (D,)

        prediction = {
            "display_lead": names[0],
            "waveform_frequency_hz": rate,
            "signal": ecg.tolist(),
            "embedding": embedding.tolist(),
            "inference_ms": round(infer_ms, 2),
            "length": int(ecg.size),
        }
        if not embedding_only:
            by_lead = {name: analyze_lead(trace, rate, gain) for name, trace in zip(names, signals)}
            analysis = by_lead[names[0]]
            counts = {}
            for name, trace in zip(names, signals):
                rhythm = by_lead[name]["rhythm"]
                counts[rhythm] = counts.get(rhythm, 0) + 1
                bins = np.array_split(trace, min(600, len(trace)))
                by_lead[name]["preview_mv"] = [[float(chunk.min()) / gain, float(chunk.max()) / gain]
                                               for chunk in bins]
            prediction.update(openecg={"model": analysis["model"], "rhythm": analysis["rhythm"],
                                       "intervals_ms": analysis["intervals_ms"],
                                       "rhythm_sample_fractions": analysis["rhythm_sample_fractions"],
                                       "rhythm_counts": counts, "display_lead": names[0], "by_lead": by_lead},
                              classification=analysis["rhythm"])
        return prediction
