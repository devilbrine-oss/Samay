"""Standalone INMP441 -> /record.wav recorder for ESP32-S3-WROOM-1 CAM.

Records directly to ESP32-S3 flash at 1:1 real time (no serial bottleneck),
writes a standard 16-bit mono PCM WAV file (/record.wav), and stops cleanly so
you can right-click /record.wav in Thonny -> Download to PC and upload it to
SAMAY (/examine or /experimental).

Wiring (INMP441 -> ESP32-S3-WROOM-1 CAM):
  VDD -> 3.3V, GND -> GND, L/R -> GND
  SCK -> GPIO 41, WS -> GPIO 42, SD -> GPIO 21
"""
import struct
import time
from machine import I2S, Pin

# --- Settings ---
OUTPUT_PATH = "/record.wav"
DURATION_S = 45       # 30 to 100 seconds (45s @ 16kHz = ~1.44 MB)
SAMPLE_RATE = 16000   # 16000 Hz works for both /examine (ENF) and /experimental (HF > 4 kHz)

I2S_SCK_GPIO = 41
I2S_WS_GPIO = 42
I2S_SD_GPIO = 21
LED_GPIO = 2          # Set to None if unused


def _wav_header(sample_rate: int, data_bytes: int) -> bytes:
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_bytes,
        b"WAVE",
        b"fmt ",
        16,             # PCM chunk size
        1,              # PCM format
        1,              # Mono
        sample_rate,
        sample_rate * 2,
        2,              # Block align
        16,             # Bits per sample
        b"data",
        data_bytes,
    )


def record() -> None:
    led = Pin(LED_GPIO, Pin.OUT) if LED_GPIO is not None else None
    chunk_samples = 1600  # 100 ms per chunk at 16 kHz
    raw = bytearray(chunk_samples * 4)
    pcm = bytearray(chunk_samples * 2)

    i2s = I2S(
        0,
        sck=Pin(I2S_SCK_GPIO),
        ws=Pin(I2S_WS_GPIO),
        sd=Pin(I2S_SD_GPIO),
        mode=I2S.RX,
        bits=32,
        format=I2S.MONO,
        rate=SAMPLE_RATE,
        ibuf=chunk_samples * 16,
    )

    total_samples_target = SAMPLE_RATE * DURATION_S
    written_bytes = 0
    written_samples = 0

    print("Recording", DURATION_S, "s at", SAMPLE_RATE, "Hz to", OUTPUT_PATH, "...")
    t0 = time.ticks_ms()

    try:
        with open(OUTPUT_PATH, "wb") as f:
            f.write(b"\x00" * 44)  # Placeholder WAV header

            last_sec = -1
            while written_samples < total_samples_target:
                n_read = i2s.readinto(raw)
                if not n_read:
                    continue
                n_samp = n_read // 4
                for i in range(n_samp):
                    # INMP441 sends 24-bit audio left-justified in 32-bit slot;
                    # shift down 16 bits to int16 (little-endian).
                    lo = raw[i * 4 + 2]
                    hi = raw[i * 4 + 3]
                    pcm[i * 2] = lo
                    pcm[i * 2 + 1] = hi
                f.write(memoryview(pcm)[: n_samp * 2])
                written_samples += n_samp
                written_bytes += n_samp * 2

                sec = written_samples // SAMPLE_RATE
                if sec != last_sec and sec % 5 == 0:
                    last_sec = sec
                    print(" ", sec, "/", DURATION_S, "s")
                    if led is not None:
                        led.value(1 - led.value())

            # Patch exact WAV header at byte 0
            f.seek(0)
            f.write(_wav_header(SAMPLE_RATE, written_bytes))
    finally:
        i2s.deinit()
        if led is not None:
            led.value(0)

    elapsed = time.ticks_diff(time.ticks_ms(), t0) / 1000.0
    print("Done! Saved", OUTPUT_PATH, "(", written_bytes + 44, "bytes ) in", round(elapsed, 1), "s")


if __name__ == "__main__":
    record()
