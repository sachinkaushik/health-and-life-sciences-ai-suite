from functools import lru_cache

import numpy as np
from openecg import report
from openecg.deploy import OnnxCodec
from scipy.signal import resample_poly


@lru_cache(maxsize=1)
def _codec():
    return OnnxCodec()


def analyze_lead(signal, rate, gain):
    """Run the single-channel codec at its native 500 Hz, in millivolts."""
    samples = np.asarray(signal, dtype=np.float32)
    if samples.ndim != 1 or samples.size < 10 * rate:
        raise ValueError("OpenECG requires at least 10 seconds per lead")
    if np.ptp(samples) == 0:
        return {"model": "openecg-codec-v6", "rhythm": "uninterpretable",
                "rhythm_sample_fractions": {}, "intervals_ms": {}}
    millivolts = resample_poly(samples / gain, 500, rate)
    reading = report(millivolts, fs=500, model=_codec())
    if not reading.rhythm["distribution"]:
        raise RuntimeError("OpenECG returned no model rhythm prediction")
    return {
        "model": "openecg-codec-v6",
        "rhythm": reading.rhythm["label"],
        "rhythm_sample_fractions": reading.rhythm["distribution"],
        "intervals_ms": reading.intervals_ms,
    }