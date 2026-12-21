"""Import one 500 Hz PTB-XL v1.0.3 recording for the AI-ECG demo."""

import argparse
from pathlib import Path

import numpy as np
from scipy.io import savemat
import wfdb


def import_record(record_id, output_dir):
    name = f'{record_id:05d}_hr'
    group = f'{record_id // 1000 * 1000:05d}'
    source = f'ptb-xl/1.0.3/records500/{group}'
    record = wfdb.rdrecord(name, pn_dir=source, physical=False)
    if (record.fs != 500 or record.d_signal.shape != (5000, 12)
            or len(set(record.sig_name)) != 12 or set(record.units) != {'mV'}):
        raise ValueError('Expected a calibrated 10-second, 12-lead PTB-XL record')
    gain = np.asarray(record.adc_gain)
    if not np.all(np.isfinite(gain)) or not np.all(gain > 0):
        raise ValueError('Invalid WFDB gain')
    counts = (record.d_signal - np.asarray(record.baseline)) * (1000.0 / gain)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f'ptbxl_{name}.mat'
    savemat(path, dict(val=counts.T, fs=record.fs, counts_per_mv=1000,
                       lead_names=record.sig_name, source=f'{source}/{name}',
                       license='CC BY 4.0; Wagner et al., PTB-XL v1.0.3, doi:10.13026/kfzx-aw45'),
            do_compression=True)
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('record_id', type=int, nargs='?', default=1)
    parser.add_argument('--output-dir', type=Path, default=Path(__file__).resolve().parents[1] / 'data')
    args = parser.parse_args()
    print(import_record(args.record_id, args.output_dir))