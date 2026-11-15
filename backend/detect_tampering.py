import numpy as np
import scipy.io.wavfile as wav
import scipy.signal as signal
import matplotlib.pyplot as plt

# 1. Load the tampered audio file
fs, data = wav.read("tampered.wav")
if data.ndim > 1:
    data = data[:, 0]
data = data.astype(np.float32) / 32768.0

# 2. Bandpass filter around 50 Hz (48 Hz to 52 Hz)
b, a = signal.butter(3, [48.0 / (fs / 2), 52.0 / (fs / 2)], btype='bandpass')
filtered = signal.filtfilt(b, a, data)

# 3. Sliding Window Frequency Extraction (3-second window for higher stability)
window_sec = 2.5
step_sec = 0.25
window_size = int(fs * window_sec)
step_size = int(fs * step_sec)
n_steps = (len(filtered) - window_size) // step_size

time_axis = []
freq_values = []

for i in range(n_steps):
    start = i * step_size
    seg = filtered[start : start + window_size] * signal.windows.blackmanharris(window_size)
    
    nfft = window_size * 8
    spec = np.abs(np.fft.rfft(seg, n=nfft))
    freqs = np.fft.rfftfreq(nfft, 1.0 / fs)
    
    mask = (freqs >= 49.0) & (freqs <= 51.0)
    sub_freqs, sub_spec = freqs[mask], spec[mask]
    
    p = np.argmax(sub_spec)
    if 0 < p < len(sub_spec) - 1:
        alpha = np.log(sub_spec[p - 1] + 1e-12)
        beta = np.log(sub_spec[p] + 1e-12)
        gamma = np.log(sub_spec[p + 1] + 1e-12)
        delta = 0.5 * (alpha - gamma) / (alpha - 2 * beta + gamma + 1e-12)
        true_f = sub_freqs[p] + delta * (sub_freqs[1] - sub_freqs[0])
    else:
        true_f = sub_freqs[p]
        
    freq_values.append(true_f)
    time_axis.append((start + window_size / 2) / fs)

time_axis = np.array(time_axis)
freq_values = np.array(freq_values)

# 4. Outlier suppression with median filtering
smooth_freqs = signal.medfilt(freq_values, kernel_size=3)

# 5. Discontinuity Metric (|df/dt|)
diff = np.abs(np.diff(smooth_freqs))
diff_times = time_axis[:-1]

# Mask out the first 2.5 seconds (prevents buffer startup false triggers)
valid_mask = diff_times > 2.5
diff_search = diff.copy()
diff_search[~valid_mask] = 0.0

# Dynamic threshold (mean + 3 standard deviations of valid window)
threshold = np.mean(diff[valid_mask]) + 3.0 * np.std(diff[valid_mask])
# Ensure a realistic baseline floor for audio ENF cut detection
threshold = max(threshold, 0.4)

tamper_indices = np.where(diff_search > threshold)[0]

# 6. Plotting
fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6), sharex=True)

# ENF Trajectory
ax1.plot(time_axis, smooth_freqs, color="#1f77b4", linewidth=1.8, label="Tracked ENF")
ax1.axhline(50.0, color="gray", linestyle="--", alpha=0.7, label="Nominal 50.00 Hz")
ax1.set_ylabel("Frequency (Hz)")
ax1.set_title("SAMAY: Automated Tamper Detection via ENF Discontinuity", fontweight="bold")
ax1.grid(True, linestyle=":", alpha=0.6)

# Discontinuity
ax2.plot(diff_times, diff_search, color="#6a0dad", linewidth=1.5, label="|Δ Frequency / Δt|")
ax2.axhline(threshold, color="#ff7f0e", linestyle="--", label=f"Detection Threshold ({threshold:.2f})")
ax2.set_xlabel("Time (seconds)")
ax2.set_ylabel("Discontinuity Magnitude")
ax2.grid(True, linestyle=":", alpha=0.6)

if len(tamper_indices) > 0:
    # Pick the most prominent discontinuity event
    cut_idx = tamper_indices[np.argmax(diff_search[tamper_indices])]
    cut_timestamp = diff_times[cut_idx]
    
    ax1.axvline(cut_timestamp, color="red", linestyle="-.", linewidth=2, label=f"Tamper Detected ({cut_timestamp:.2f}s)")
    ax2.axvline(cut_timestamp, color="red", linestyle="-.", linewidth=2)
    print(f"\n[ALERT] Audio Tampering detected at timestamp: {cut_timestamp:.2f} seconds!")
else:
    print("\n[OK] No tampering detected above threshold.")

ax1.legend(loc="upper right")
ax2.legend(loc="upper right")
plt.tight_layout()
plt.show()