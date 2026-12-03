"""SAMAY Reference ENF + INMP441 Audio Logger — MicroPython Firmware for ESP32-S3-WROOM-1 CAM.

Implements SAMAY serial/TCP binary frame protocol v1 (CONTRACT v1.1):
  - HELLO (type 4) on startup and periodically
  - REF_BLOCK (type 1): 200 x uint16 LE 12-bit ADC samples @ 2000 Hz
  - AUDIO_BLOCK (type 3): optional INMP441 I2S PCM @ 16000 Hz, sent as int16
    (read as 32-bit slots and shifted down, because the INMP441 is 24-bit)
  - HEARTBEAT (type 2): every 1.0 s
  - CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF)

Pinout for ESP32-S3-WROOM-1 CAM (e.g. N16R8 / Freenove / Goouuu):
  - ADC1_CH0 = GPIO 1   (ENF reference analog input)
  - LED_PIN  = GPIO 2   (Optional status LED; set to None to disable)
  - INMP441 I2S (optional; set ENABLE_I2S_AUDIO = True when wired):
      SCK (BCLK) = GPIO 41
      WS (LRCLK) = GPIO 42
      SD (DATA)  = GPIO 21

ELECTRICAL SAFETY:
  NEVER connect mains AC directly to GPIO 1. Use an isolated, certified
  extra-low-voltage (ELV) AC step-down + DC-biased (1.65 V) conditioning
  circuit clamped strictly within 0.0 V .. 3.3 V.
"""
import struct
import sys
import time
from machine import ADC, Pin, Timer

# --- Hardware configuration (ESP32-S3-WROOM-1 CAM) ---
ADC_GPIO = 1          # ADC1_CH0 (GPIO 1)
LED_GPIO = 2          # Status LED (set to None to disable)
DEVICE_ID = b"SAMAY-S3-CAM-01\x00"   # 16 bytes
FIRMWARE_VER = b"0.2.1-s3"          # 8 bytes

FS_NOMINAL_HZ = 2000
BLOCK_SAMPLES = 200   # 100 ms per block at 2000 Hz

# The 16 kHz audio is ~32 kB/s on the same link as the reference stream, so the
# default 115200 baud cannot carry it in real time (a 60 s take arrived as ~10 s).
# The host must open the port at this rate; CH343 supports 921600.
UART_BAUD = 921600
ADC_BITS = 12

# --- Optional INMP441 I2S Microphone (set True when wired to GPIO 41/42/21) ---
ENABLE_I2S_AUDIO = True
I2S_SCK_GPIO = 41
I2S_WS_GPIO = 42
I2S_SD_GPIO = 21
AUDIO_FS_HZ = 16000
AUDIO_BLOCK_SAMPLES = 1600  # 100 ms per block at 16 kHz

# --- SAMAY Protocol v1 constants ---
MAGIC = b"SM"
VERSION = 1
T_REF_BLOCK = 1
T_HEARTBEAT = 2
T_AUDIO_BLOCK = 3
T_HELLO = 4
FMT_INT16 = 1
STREAM_REFERENCE = 1
STREAM_AUDIO = 2

FLAG_OVERRUN = 1
FLAG_CLIP = 2
FLAG_RESET = 4


def crc16_ccitt_false(data: bytes, init: int = 0xFFFF) -> int:
    crc = init
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def pack_frame(ftype: int, payload: bytes) -> bytes:
    body = struct.pack("<BBH", VERSION, ftype, len(payload)) + payload
    crc = crc16_ccitt_false(body)
    return MAGIC + body + struct.pack("<H", crc)


def build_hello_frame(stream_kind: int = STREAM_REFERENCE) -> bytes:
    fs_hz = AUDIO_FS_HZ if stream_kind == STREAM_AUDIO else FS_NOMINAL_HZ
    blk = AUDIO_BLOCK_SAMPLES if stream_kind == STREAM_AUDIO else BLOCK_SAMPLES
    bits = 16 if stream_kind == STREAM_AUDIO else ADC_BITS
    payload = struct.pack(
        "<16s8sIBHB",
        DEVICE_ID[:16],
        FIRMWARE_VER[:8],
        fs_hz,
        bits,
        blk,
        stream_kind,
    )
    return pack_frame(T_HELLO, payload)


class UnwrappedClock:
    """Maintains a monotonic 64-bit microsecond counter across ticks_us() wraps."""

    def __init__(self) -> None:
        self._last = time.ticks_us()
        self._acc = 0

    def now_us(self) -> int:
        cur = time.ticks_us()
        delta = time.ticks_diff(cur, self._last)
        if delta < 0:
            delta = 0
        self._acc += delta
        self._last = cur
        return self._acc


def _init_i2s():
    if not ENABLE_I2S_AUDIO:
        return None
    try:
        from machine import I2S

        return I2S(
            0,
            sck=Pin(I2S_SCK_GPIO),
            ws=Pin(I2S_WS_GPIO),
            sd=Pin(I2S_SD_GPIO),
            mode=I2S.RX,
            bits=32,  # INMP441 delivers 24-bit data in 32-bit slots
            format=I2S.MONO,
            rate=AUDIO_FS_HZ,
            ibuf=AUDIO_BLOCK_SAMPLES * 8,
        )
    except Exception:
        return None


def _raise_stream_baud() -> None:
    """Run UART0 fast enough to carry 16 kHz audio plus the reference stream."""
    if UART_BAUD <= 115200:
        return
    try:
        from machine import UART

        UART(0, baudrate=UART_BAUD)
    except Exception:
        pass  # stream still runs, just at the old rate


def main() -> None:
    # Brief 115200-baud grace window on boot so Thonny/REPL can interrupt if needed
    # before UART0 switches to 921600 baud (still well inside SAMAY's 5s HELLO timeout).
    time.sleep_ms(2000)
    _raise_stream_baud()
    adc = ADC(Pin(ADC_GPIO))
    adc.atten(ADC.ATTN_11DB)
    try:
        adc.width(ADC.WIDTH_12BIT)
    except AttributeError:
        pass  # Newer MicroPython ESP32-S3 builds default to 12-bit with read_u16()

    led = Pin(LED_GPIO, Pin.OUT) if LED_GPIO is not None else None
    i2s = _init_i2s()
    audio_buf = bytearray(AUDIO_BLOCK_SAMPLES * 2) if i2s is not None else None
    audio_raw = bytearray(AUDIO_BLOCK_SAMPLES * 4) if i2s is not None else None

    clock = UnwrappedClock()
    boot_ms = time.ticks_ms()

    # Double-buffer for ISR sampling
    buf_a = bytearray(BLOCK_SAMPLES * 2)
    buf_b = bytearray(BLOCK_SAMPLES * 2)
    active_buf = buf_a
    ready_buf = None
    sample_idx = 0
    overrun_flag = False
    clip_flag = False
    t_start_us = clock.now_us()
    t_end_us = t_start_us

    def _sample_isr(_timer) -> None:
        nonlocal active_buf, ready_buf, sample_idx, overrun_flag, clip_flag, t_start_us, t_end_us
        raw16 = adc.read_u16()
        raw12 = raw16 >> 4  # Scale 16-bit MicroPython read_u16() to 12-bit 0..4095
        if raw12 <= 2 or raw12 >= 4093:
            clip_flag = True

        pos = sample_idx * 2
        active_buf[pos] = raw12 & 0xFF
        active_buf[pos + 1] = (raw12 >> 8) & 0xFF
        sample_idx += 1

        if sample_idx >= BLOCK_SAMPLES:
            t_end_us = clock.now_us()
            if ready_buf is not None:
                overrun_flag = True
            else:
                ready_buf = active_buf
                active_buf = buf_b if active_buf is buf_a else buf_a
            sample_idx = 0

    out = sys.stdout.buffer
    out.write(build_hello_frame(STREAM_REFERENCE))
    if i2s is not None:
        out.write(build_hello_frame(STREAM_AUDIO))

    timer = Timer(0)
    timer.init(freq=FS_NOMINAL_HZ, mode=Timer.PERIODIC, callback=_sample_isr)

    seq = 0
    total_samples = 0
    blocks_sent = 0
    overruns = 0
    first_block = True
    audio_seq = 0
    audio_samples_total = 0
    last_hb_ms = time.ticks_ms()

    try:
        while True:
            if ready_buf is not None:
                buf_to_send = ready_buf
                t0 = t_start_us
                t1 = t_end_us
                t_start_us = t1

                flags = 0
                if first_block:
                    flags |= FLAG_RESET
                    first_block = False
                if overrun_flag:
                    flags |= FLAG_OVERRUN
                    overruns += 1
                    overrun_flag = False
                if clip_flag:
                    flags |= FLAG_CLIP
                    clip_flag = False

                ready_buf = None

                header = struct.pack(
                    "<IQHBBQQ",
                    seq,
                    total_samples,
                    BLOCK_SAMPLES,
                    flags,
                    0,
                    t0,
                    t1,
                )
                out.write(pack_frame(T_REF_BLOCK, header + buf_to_send))
                seq += 1
                total_samples += BLOCK_SAMPLES
                blocks_sent += 1

                if led is not None and (blocks_sent % 5 == 0):
                    led.value(1 - led.value())

            if i2s is not None and audio_buf is not None and audio_raw is not None:
                n_read = i2s.readinto(audio_raw)
                if n_read and n_read > 0:
                    n_samp = n_read // 4
                    # 24-bit sample left-justified in a 32-bit slot -> int16.
                    vals = struct.unpack_from("<%di" % n_samp, audio_raw, 0)
                    for i in range(n_samp):
                        v = vals[i] >> 16
                        if v > 32767:
                            v = 32767
                        elif v < -32768:
                            v = -32768
                        pos = i * 2
                        audio_buf[pos] = v & 0xFF
                        audio_buf[pos + 1] = (v >> 8) & 0xFF
                    a_hdr = struct.pack(
                        "<IQHIBBQ",
                        audio_seq,
                        audio_samples_total,
                        n_samp,
                        AUDIO_FS_HZ,
                        FMT_INT16,
                        0,
                        clock.now_us(),
                    )
                    out.write(pack_frame(T_AUDIO_BLOCK, a_hdr + audio_buf[: n_samp * 2]))
                    audio_seq += 1
                    audio_samples_total += n_samp

            now_ms = time.ticks_ms()
            if time.ticks_diff(now_ms, last_hb_ms) >= 1000:
                last_hb_ms = now_ms
                uptime_ms = time.ticks_diff(now_ms, boot_ms)
                hb_payload = struct.pack("<IIIQ", uptime_ms, blocks_sent, overruns, clock.now_us())
                out.write(pack_frame(T_HEARTBEAT, hb_payload))
                out.write(build_hello_frame(STREAM_REFERENCE))

            time.sleep_ms(1)
    finally:
        timer.deinit()
        if i2s is not None:
            i2s.deinit()


if __name__ == "__main__":
    main()
