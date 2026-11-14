import numpy as np
import scipy.io.wavfile as wav

fs, data = wav.read("record.wav")

# Handle stereo or mono channels cleanly
if data.ndim > 1:
    data = data[:, 0]

# Remove 2 seconds of audio between second 10 and 12
cut_start = int(10 * fs)
cut_end = int(12 * fs)

# Verify the recording is long enough for the slice
if len(data) > cut_end:
    tampered_data = np.delete(data, slice(cut_start, cut_end), axis=0)
    wav.write("tampered.wav", fs, tampered_data)
    print("tampered.wav created with an artificial splice at 10.0s!")
else:
    print(f"Error: Audio too short ({len(data)/fs:.1f}s) to cut between 10s and 12s.")