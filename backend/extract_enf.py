import numpy as np
import scipy.io.wavfile as wav
import scipy.signal as signal
import matplotlib.pyplot as plt

# 1. Load audio
fs, data = wav.read("record.wav")
if data.ndim > 1:
    data = data[:, 0]
data = data.astype(np.float32) / 32768.0

# 2. Bandpass filter around 50 Hz (48 Hz to 52 Hz)
b, a = signal.butter(3, [48.0 / (fs / 2), 52.0 / (fs / 2)], btype='bandpass')
data_filt = signal.filtfilt(b, a, data)

# 3. Sliding Window FFT with Zero Padding
window_sec = 3.0
step_sec = 0.5
window_size = int(fs * window_sec)
step_size = int(fs * step_sec)
n_steps = (len(data_filt) - window_size) // step_size

time_axis = []
enf_curve = []

for i in range(n_steps):
    start = i * step_size
    segment = data_filt[start : start + window_size] * signal.windows.hann(window_size)
    
    # High-density FFT interpolation
    nfft = window_size * 8
    spectrum = np.abs(np.fft.rfft(segment, n=nfft))
    freqs = np.fft.rfftfreq(nfft, 1.0 / fs)
    
    # Window between 49.0 and 51.0 Hz
    mask = (freqs >= 49.0) & (freqs <= 51.0)
    sub_freqs = freqs[mask]
    sub_spec = spectrum[mask]
    
    peak_idx = np.argmax(sub_spec)
    
    # Parabolic interpolation to get millihertz precision
    if 0 < peak_idx < len(sub_spec) - 1:
        alpha = sub_spec[peak_idx - 1]
        beta = sub_spec[peak_idx]
        gamma = sub_spec[peak_idx + 1]
        delta = 0.5 * (alpha - gamma) / (alpha - 2 * beta + gamma + 1e-12)
        true_freq = sub_freqs[peak_idx] + delta * (sub_freqs[1] - sub_freqs[0])
    else:
        true_freq = sub_freqs[peak_idx]
        
    enf_curve.append(true_freq)
    time_axis.append((start + window_size / 2) / fs)

# 4. Moving average smoothing
enf_curve = np.convolve(enf_curve, np.ones(3)/3, mode='same')

# 5. Plot
plt.figure(figsize=(10, 5))
plt.plot(time_axis[1:-1], enf_curve[1:-1], color="#d62728", linewidth=2, marker='o', markersize=4, label="Extracted Audio ENF")
plt.axhline(50.0, color="navy", linestyle="--", alpha=0.7, label="Nominal 50.00 Hz")

# Auto-scale Y around actual extracted values
mean_val = np.mean(enf_curve[1:-1])
plt.ylim(mean_val - 0.25, mean_val + 0.25)

plt.title("SAMAY: Forensic Audio ENF Trajectory Extraction", fontsize=12, fontweight='bold')
plt.xlabel("Time (seconds)")
plt.ylabel("Frequency (Hz)")
plt.grid(True, linestyle=":", alpha=0.6)
plt.legend(loc="upper right")
plt.tight_layout()
plt.show()