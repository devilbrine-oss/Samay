import numpy as np
import scipy.io.wavfile as wav
import scipy.signal as signal
import matplotlib.pyplot as plt

# 1. Load the recorded audio
fs, data = wav.read("record.wav")
if data.ndim > 1:
    data = data[:, 0]
data = data.astype(np.float32) / 32768.0

# 2. Select Harmonic to Track
# 2nd harmonic (100 Hz) or 3rd harmonic (150 Hz) provides a much higher SNR
HARMONIC = 2  
NOMINAL_FREQ = 50.0 * HARMONIC
SEARCH_BAND = 0.4 * HARMONIC  # Only allow +/- 0.4 Hz realistic grid drift

# 3. Bandpass Filter tightly around target harmonic
lowcut = NOMINAL_FREQ - (SEARCH_BAND * 1.5)
highcut = NOMINAL_FREQ + (SEARCH_BAND * 1.5)
b, a = signal.butter(4, [lowcut / (fs / 2), highcut / (fs / 2)], btype='bandpass')
data_clean = signal.filtfilt(b, a, data)

# 4. Sliding Window FFT with Zero-Padding
window_sec = 4.0
step_sec = 0.5

window_size = int(fs * window_sec)
step_size = int(fs * step_sec)
n_steps = (len(data_clean) - window_size) // step_size

time_axis = []
enf_curve = []

for i in range(n_steps):
    start = i * step_size
    segment = data_clean[start : start + window_size] * signal.windows.blackmanharris(window_size)
    
    # 8x zero-padding
    nfft = window_size * 8
    spectrum = np.abs(np.fft.rfft(segment, n=nfft))
    freqs = np.fft.rfftfreq(nfft, 1.0 / fs)
    
    # Constrain search window
    mask = (freqs >= (NOMINAL_FREQ - SEARCH_BAND)) & (freqs <= (NOMINAL_FREQ + SEARCH_BAND))
    sub_freqs = freqs[mask]
    sub_spec = spectrum[mask]
    
    peak_idx = np.argmax(sub_spec)
    
    # Parabolic interpolation on log-spectrum
    if 0 < peak_idx < len(sub_spec) - 1:
        alpha = np.log(sub_spec[peak_idx - 1] + 1e-12)
        beta = np.log(sub_spec[peak_idx] + 1e-12)
        gamma = np.log(sub_spec[peak_idx + 1] + 1e-12)
        delta = 0.5 * (alpha - gamma) / (alpha - 2 * beta + gamma + 1e-12)
        est_freq = sub_freqs[peak_idx] + delta * (sub_freqs[1] - sub_freqs[0])
    else:
        est_freq = sub_freqs[peak_idx]
        
    base_freq = est_freq / HARMONIC
    enf_curve.append(base_freq)
    time_axis.append((start + window_size / 2) / fs)

# 5. Smooth spurious outlier jumps with a median filter
enf_smooth = signal.medfilt(enf_curve, kernel_size=5)

# 6. Plot
plt.figure(figsize=(10, 4))
plt.plot(time_axis, enf_smooth, color="crimson", linewidth=2, marker='.', label=f"Tracked ENF ({HARMONIC}x Harmonic)")
plt.axhline(50.0, color="gray", linestyle="--", label="Nominal 50.00 Hz")

plt.ylim(49.7, 50.3)
plt.title(f"Stable Extracted Audio ENF Trajectory (Harmonic: {HARMONIC}x)")
plt.xlabel("Time (seconds)")
plt.ylabel("Grid Frequency (Hz)")
plt.grid(True, linestyle=":", alpha=0.6)
plt.legend()
plt.tight_layout()
plt.show()