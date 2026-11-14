import numpy as np
import scipy.io.wavfile as wav
import scipy.signal as signal
import matplotlib.pyplot as plt

# 1. Load the recorded audio
fs, data = wav.read("record.wav")
if data.ndim > 1:
  data = data[:, 0]

# Normalize
data = data.astype(np.float32) / 32768.0

# 2. Compute Short-Time Fourier Transform (STFT)
# 1-second window gives 1 Hz base resolution
nperseg = fs
noverlap = int(fs * 0.75)  # 75% overlap
f, t, Zxx = signal.stft(data, fs=fs, nperseg=nperseg, noverlap=noverlap)
magnitude = np.abs(Zxx)

# 3. Plot Spectrogram focused on low-frequency mains hum (0 to 250 Hz)
plt.figure(figsize=(10, 6))
plt.subplot(2, 1, 1)
plt.title("Waveform")
plt.plot(np.linspace(0, len(data) / fs, len(data)), data, color="steelblue")
plt.xlabel("Time (s)")
plt.ylabel("Amplitude")

plt.subplot(2, 1, 2)
plt.title("ENF Spectrogram (0 - 250 Hz)")
# Filter display to low frequencies
freq_mask = (f >= 40) & (f <= 220)
plt.pcolormesh(
    t,
    f[freq_mask],
    20 * np.log10(magnitude[freq_mask, :] + 1e-6),
    shading="gouraud",
    cmap="magma",
)
plt.axhline(50, color="cyan", linestyle="--", alpha=0.6, label="50 Hz")
plt.axhline(100, color="yellow", linestyle="--", alpha=0.6, label="100 Hz")
plt.axhline(150, color="orange", linestyle="--", alpha=0.6, label="150 Hz")
plt.xlabel("Time (s)")
plt.ylabel("Frequency (Hz)")
plt.legend(loc="upper right")
plt.tight_layout()
plt.show()