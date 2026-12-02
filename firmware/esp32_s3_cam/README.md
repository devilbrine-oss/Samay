# ESP32-S3-WROOM-1 CAM Reference Logger Firmware

MicroPython firmware for **ESP32-S3-WROOM-1 CAM** (e.g. N16R8 / Freenove / Goouuu) implementing SAMAY serial binary frame protocol v1 (`CONTRACT v1.1`).

## GPIO Pin Mapping (ESP32-S3-WROOM-1 CAM)

| Signal | GPIO | Notes |
|---|---|---|
| **ENF Analog Input (`ADC1_CH0`)** | **GPIO 1** | Safe ADC1 pin; does not conflict with Camera DVP (`GPIO 4–18`), Octal PSRAM (`GPIO 35–37`), SD_MMC (`GPIO 38–40`), USB-CDC (`GPIO 19–20`), or strapping pins (`GPIO 0, 3, 45, 46`). |
| **Status LED** | **GPIO 2** | Toggles every 0.5 s while streaming (set `LED_GPIO = None` in `main.py` if unused). |
| **USB Serial Data** | **USB-CDC (`GPIO 19/20`)** or **UART0 (`GPIO 43/44`)** | Streams via `sys.stdout.buffer` at `2000 Hz` (`200` samples/block). |

> **Electrical Safety:** Never connect mains AC directly to `GPIO 1`. Always use an isolated, certified extra-low-voltage (ELV) AC step-down + 1.65 V DC-biased conditioning circuit clamped strictly to `0.0 V – 3.3 V`.

## Flashing & Running

1. Flash **MicroPython for ESP32-S3** (with Octal PSRAM support if your board is N8R8/N16R8) onto the board.
2. Copy `firmware/esp32_s3_cam/main.py` to the board root as `main.py` (using Thonny, `mpremote cp firmware/esp32_s3_cam/main.py :main.py`, or `ampy`).
3. Reboot the ESP32-S3 and connect the USB port to your PC.
4. In SAMAY, select the new COM port in the **Live Acquisition** tab (`/live`) or via `POST /api/reference/connect`.
