import json
import numpy as np
import os
import random
import scipy.io as sio

STEP = 256

class Preproc:

    def __init__(self, ecg, labels):
        self.mean, self.std = compute_mean_std(ecg)
        self.classes = sorted(set(l for label in labels for l in label))
        self.int_to_class = dict( zip(range(len(self.classes)), self.classes))
        self.class_to_int = {c : i for i, c in self.int_to_class.items()}


    def process_x(self, x):
        x = pad(x)
        x = (x - self.mean) / self.std
        x = x[:, :, None]
        return x


def pad(x, val=0, dtype=np.float32):
    max_len = max(len(i) for i in x)
    padded = np.full((len(x), max_len), val, dtype=dtype)
    for e, i in enumerate(x):
        padded[e, :len(i)] = i
    return padded

def compute_mean_std(x):
    x = np.hstack(x)
    return (np.mean(x).astype(np.float32),
           np.std(x).astype(np.float32))

def load_ecg(record):
    if os.path.splitext(record)[1] == ".npy":
        ecg = np.load(record)
    elif os.path.splitext(record)[1] == ".mat":
        ecg = sio.loadmat(record)['val'].squeeze()
    else: # Assumes binary 16 bit integers
        with open(record, 'rb') as fid:
            ecg = np.fromfile(fid, dtype=np.int16)

    return ecg


def load_recording(record):
    mat = sio.loadmat(record, squeeze_me=True)
    if 'val' not in mat:
        raise ValueError('Missing ECG sample array: val')
    values = np.asarray(mat['val'])
    if values.ndim == 1:
        values = values[None, :]
    if values.ndim != 2 or not 1 <= values.shape[0] <= 12:
        raise ValueError('Expected 1 to 12 leads in rows and samples in columns')
    if values.shape[0] > 1 and not {'lead_names', 'fs', 'counts_per_mv'} <= mat.keys():
        raise ValueError('Multi-lead ECG requires lead_names, fs, and counts_per_mv')
    names = [str(name).strip() for name in np.atleast_1d(mat.get('lead_names', 'ECG'))]
    if len(names) != values.shape[0] or not all(names) or len(set(names)) != len(names):
        raise ValueError('Expected one unique name per lead')
    rate = float(mat.get('fs', 300))
    gain = float(mat.get('counts_per_mv', 1000))
    if not rate.is_integer() or not 1 <= rate <= 10000 or not np.isfinite(gain) or gain <= 0:
        raise ValueError('Expected a positive integer sample rate and a positive finite gain')
    if not np.isrealobj(values) or not np.issubdtype(values.dtype, np.number) or not np.isfinite(values).all():
        raise ValueError('Expected finite real ECG samples')
    return names, values, int(rate), gain

