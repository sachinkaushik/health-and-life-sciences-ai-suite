import tempfile
import unittest
from pathlib import Path

import numpy as np
from scipy.io import savemat

from inference.openecg_analysis import analyze_lead
from load import load_recording


class OpenECGTest(unittest.TestCase):
    def test_bundled_recording(self):
        recording = Path(__file__).resolve().parents[1] / 'data' / 'ptbxl_00001_hr.mat'
        names, signals, rate, gain = load_recording(recording)
        self.assertEqual((len(names), signals.shape, rate, gain), (12, (12, 5000), 500, 1000))
        reading = analyze_lead(signals[0], rate, gain)
        self.assertIn(reading['rhythm'], reading['rhythm_sample_fractions'])
        self.assertAlmostEqual(sum(reading['rhythm_sample_fractions'].values()), 1.0)
        self.assertGreater(reading['intervals_ms']['qrs_duration'], 0)

    def test_multi_lead_requires_calibration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'leads.mat'
            values = np.zeros((2, 5000))
            savemat(path, {'val': values})
            with self.assertRaisesRegex(ValueError, 'lead_names'):
                load_recording(path)
            savemat(path, dict(val=values, lead_names=['I', 'II'], fs=500, counts_per_mv=1))
            names, signals, rate, gain = load_recording(path)
            self.assertEqual(names, ['I', 'II'])
            self.assertEqual(analyze_lead(signals[1], rate, gain)['rhythm'], 'uninterpretable')