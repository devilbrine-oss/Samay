# `record.wav` / `tampered.wav` — PROVENANCE (incomplete: placeholders must be filled by hand)

Both files came from Engineer 01's prototype clone (`Samay/record.wav`,
`Samay/tampered.wav`) and were moved here unchanged. **Nothing about how they
were recorded is documented in the repository.** Fill in the placeholders before
these files are used for anything other than a smoke test.

| Field | `record.wav` | `tampered.wav` |
|---|---|---|
| Recorder device | _TODO: make/model_ | _TODO: make/model_ |
| Sample rate (Hz) | 8000 (read from file) | 8000 (read from file) |
| Channels | 1 (read from file) | 1 (read from file) |
| Bit depth / subtype | see `soundfile.info` (read from file) | see `soundfile.info` (read from file) |
| Duration (s) | see `soundfile.info` (read from file) | see `soundfile.info` (read from file) |
| Recording date/time (UTC) | _TODO_ | _TODO_ |
| Recording location | _TODO_ | _TODO_ |
| Distance to hum source | _TODO_ | _TODO_ |
| Edit that was made | none claimed | _TODO: operation and the time it was applied_ |
| Clock accuracy / uncertainty | _TODO_ | _TODO_ |
| Who supplied it / consent | _TODO_ | _TODO_ |

Facts that can be read from the file with `soundfile.info` are safe to rely on
(format, duration, channels). Everything in `_TODO_` is **unknown**, and an
unknown provenance means these recordings cannot support a timestamp claim:
without a documented recording time and a reference session covering it, the
correct platform outcome is `INCONCLUSIVE`.

Neither file is a measurement of the Nepali grid made by this project, so they
must not be presented as such.
