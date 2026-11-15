import os, sys, csv, wave, types, pickle
import numpy as np
import scipy.io.wavfile as wav
import scipy.stats as stats

# --- 1. Pure-SciPy shim for soundfile ---
sf_mod = types.ModuleType("soundfile")
class _SFInfo:
    def __init__(self, path):
        with wave.open(str(path), "rb") as w:
            self.samplerate = w.getframerate()
            self.channels = w.getnchannels()
            self.frames = w.getnframes()
            self.duration = self.frames / float(self.samplerate) if self.samplerate else 0.0
            self.format = "WAV"
            self.subtype = f"PCM_{w.getsampwidth() * 8}"

def _sf_read(file, dtype="float64", always_2d=False, **kwargs):
    fs, data = wav.read(str(file))
    if data.dtype == np.int16:
        arr = data.astype(np.float64) / 32768.0
    elif data.dtype == np.int32:
        arr = data.astype(np.float64) / 2147483648.0
    elif data.dtype == np.uint8:
        arr = (data.astype(np.float64) - 128.0) / 128.0
    else:
        arr = data.astype(np.float64)
    arr = arr.astype(dtype)
    if always_2d and arr.ndim == 1:
        arr = arr[:, None]
    return arr, int(fs)

def _sf_write(file, data, samplerate, **kwargs):
    arr = np.asarray(data)
    if np.issubdtype(arr.dtype, np.floating):
        arr = np.clip(arr * 32767.0, -32768, 32767).astype(np.int16)
    wav.write(str(file), int(samplerate), arr)

sf_mod.info = _SFInfo
sf_mod.read = _sf_read
sf_mod.write = _sf_write
sf_mod.SoundFileError = Exception
sys.modules["soundfile"] = sf_mod

# --- 2. Pure-Python shim for joblib & sklearn ---
joblib_mod = types.ModuleType("joblib")
joblib_mod.dump = lambda obj, filename, **kw: open(str(filename), "wb").write(pickle.dumps(obj))
joblib_mod.load = lambda filename, **kw: pickle.loads(open(str(filename), "rb").read())
sys.modules["joblib"] = joblib_mod

sklearn_mod = types.ModuleType("sklearn")
sklearn_mod.__version__ = "1.5.0"
sys.modules["sklearn"] = sklearn_mod

# --- 3. Pure-SciPy shim for statsmodels.stats.diagnostic.acorr_ljungbox ---
sm_mod = types.ModuleType("statsmodels")
sm_stats = types.ModuleType("statsmodels.stats")
sm_diag = types.ModuleType("statsmodels.stats.diagnostic")

def _acorr_ljungbox(x, lags=None, **kwargs):
    arr = np.asarray(x, dtype=np.float64)
    arr = arr - np.mean(arr)
    n = len(arr)
    max_lag = int(lags[0]) if isinstance(lags, (list, tuple, np.ndarray)) else int(lags or 10)
    var = np.dot(arr, arr) / n if n > 0 else 1.0
    q_stats, p_vals = [], []
    q = 0.0
    for k in range(1, max_lag + 1):
        r_k = np.dot(arr[:-k], arr[k:]) / (n * var) if (n > k and var > 0) else 0.0
        q += (r_k ** 2) / max(n - k, 1)
        q_val = n * (n + 2) * q
        p_val = float(1.0 - stats.chi2.cdf(q_val, df=k))
        q_stats.append(q_val)
        p_vals.append(p_val)
    return {"lb_stat": np.array(q_stats), "lb_pvalue": np.array(p_vals)}

sm_diag.acorr_ljungbox = _acorr_ljungbox
sm_stats.diagnostic = sm_diag
sm_mod.stats = sm_stats
sys.modules["statsmodels"] = sm_mod
sys.modules["statsmodels.stats"] = sm_stats
sys.modules["statsmodels.stats.diagnostic"] = sm_diag

# --- 4. Lightweight CSV/DataFrame shim for pandas (used by reference_loader.py) ---
pd_mod = types.ModuleType("pandas")

class _SimpleSeries:
    def __init__(self, arr):
        self._arr = np.asarray(arr)
    def to_numpy(self, dtype=None):
        return self._arr.astype(dtype) if dtype else self._arr
    @property
    def values(self):
        return self._arr
    def isna(self):
        return _SimpleSeries(np.isnan(self._arr) if np.issubdtype(self._arr.dtype, np.number) else np.array([x is None or x == "" for x in self._arr]))
    def __len__(self):
        return len(self._arr)
    def __getitem__(self, idx):
        return self._arr[idx]

class _SimpleDF:
    def __init__(self, data_dict):
        self._data = {k: np.asarray(v) for k, v in data_dict.items()}
        self.columns = list(self._data.keys())
    def __len__(self):
        return len(next(iter(self._data.values()))) if self._data else 0
    @property
    def empty(self):
        return len(self) == 0
    def __getitem__(self, key):
        if isinstance(key, str):
            return _SimpleSeries(self._data[key])
        return _SimpleDF({k: v[key] for k, v in self._data.items()})
    def __contains__(self, key):
        return key in self._data
    def sort_values(self, by, **kwargs):
        idx = np.argsort(self._data[by])
        return _SimpleDF({k: v[idx] for k, v in self._data.items()})
    def reset_index(self, drop=True, **kwargs):
        return self
    def to_dict(self, orient="records"):
        n = len(self)
        return [{k: self._data[k][i].item() if hasattr(self._data[k][i], "item") else self._data[k][i] for k in self.columns} for i in range(n)]

def _read_csv(filepath, **kwargs):
    with open(str(filepath), "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        cols = {k: [] for k in (reader.fieldnames or [])}
        for row in reader:
            for k in cols:
                v = row[k]
                try:
                    cols[k].append(float(v))
                except (ValueError, TypeError):
                    cols[k].append(v)
    return _SimpleDF(cols)

def _to_numeric(series_or_arr, errors="coerce"):
    arr = series_or_arr._arr if isinstance(series_or_arr, _SimpleSeries) else np.asarray(series_or_arr)
    out = []
    for x in arr:
        try:
            out.append(float(x))
        except (ValueError, TypeError):
            out.append(np.nan)
    return _SimpleSeries(np.array(out, dtype=np.float64))

pd_mod.DataFrame = _SimpleDF
pd_mod.Series = _SimpleSeries
pd_mod.read_csv = _read_csv
pd_mod.to_numeric = _to_numeric
pd_mod.isna = lambda x: np.isnan(x)
sys.modules["pandas"] = pd_mod

# --- 5. Boot the Integrated SAMAY FastAPI Backend ---
import uvicorn
be_dir = r"E:\samay\samay-main\backend"
os.chdir(be_dir)
if be_dir not in sys.path:
    sys.path.insert(0, be_dir)

if __name__ == "__main__":
    print("[OK] Pure-SciPy/NumPy shims loaded. Starting integrated SAMAY backend on http://127.0.0.1:8001 ...")
    uvicorn.run("app.main:app", host="127.0.0.1", port=8001, reload=False)
