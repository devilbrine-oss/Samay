"""SAMAY Reference ENF Logger — MicroPython Firmware for ESP32-S3-WROOM-1 CAM.

Implements SAMAY serial/TCP binary frame protocol v1 (CONTRACT v1.1):
  - HELLO (type 4) on startup and periodically
  - REF_BLOCK (type 1): 200 x uint16 LE 12-bit ADC samples @ 2000 Hz
  - HEARTBEAT (type 2): every 1.0 s
  - CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF)

Pinout for ESP32-S3-WROOM-1 CAM (e.g. N16R8 / Freenove / Goouuu):
  - ADC1_CH0 = GPIO 1  (Safe analog input; avoids Camera DVP, Octal PSRAM GPIO 35-37,
                        USB D-/D+ GPIO 19-20, SD_MMC GPIO 38-40, and strapping pins)
  - LED_PIN  = GPIO 2  (Optional status LED; set to None if unused)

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
FIRMWARE_VER = b"0.2.0-s3"          # 8 bytes

FS_NOMINAL_HZ = 2000
BLOCK_SAMPLES = 200   # 100 ms per block at 2000 Hz
ADC_BITS = 12

# --- SAMAY Protocol v1 constants ---
MAGIC = b"SM"
VERSION = 1
T_REF_BLOCK = 1
T_HEARTBEAT = 2
T_HELLO = 4
STREAM_REFERENCE = 1

FLAG_OVERRUN = 1
FLAG_CLIP = 2
FLAG_RESET = 4

_HDR_STRUCT = struct.Struct("<2sBBH")
_REF_STRUCT = struct.Struct("<IQHBBQQ")
_HB_STRUCT = struct.Struct("<IIIQ")
_HELLO_STRUCT = struct.Struct("<16s8sIBHB")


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


def build_hello_frame() -> bytes:
    payload = _HELLO_STRUCT.pack(
        DEVICE_ID[:16],
        FIRMWARE_VER[:8],
        FS_NOMINAL_HZ,
        ADC_BITS,
        BLOCK_SAMPLES,
        STREAM_REFERENCE,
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


def main() -> None:
    adc = ADC(Pin(ADC_GPIO))
    adc.atten(ADC.ATTN_11DB)  # Full 0 .. ~3.1-3.3 V range on ESP32-S3
    adc.width(ADC.WIDTH_12BIT)

    led = Pin(LED_GPIO, Pin.OUT) if LED_GPIO is not None else None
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

    # Write frames over raw USB-CDC / UART stdout buffer
    out = sys.stdout.buffer
    out.write(build_hello_frame())

    timer = Timer(0)
    timer.init(freq=FS_NOMINAL_HZ, mode=Timer.PERIODIC, callback=_sample_isr)

    seq = 0
    total_samples = 0
    blocks_sent = 0
    overruns = 0
    first_block = True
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

                header = _REF_STRUCT.pack(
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

            now_ms = time.ticks_ms()
            if time.ticks_diff(now_ms, last_hb_ms) >= 1000:
                last_hb_ms = now_ms
                uptime_ms = time.ticks_diff(now_ms, boot_ms)
                hb_payload = _HB_STRUCT.pack(uptime_ms, blocks_sent, overruns, clock.now_us())
                out.write(pack_frame(T_HEARTBEAT, hb_payload))
                out.write(build_hello_frame())

            time.sleep_ms(1)
    finally:
        timer.deinit()


if __name__ == "__main__":
    main()
