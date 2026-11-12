# SAMAY (समय) — experimental ENF audio-forensics prototype

SAMAY compares the 50 Hz mains-frequency wander hidden in an audio recording against a
timestamped reference trace. **Experimental, not forensic-certified.** Output is evidence
for expert review — never a "fake/real" badge. Runs offline on a laptop CPU (no cloud/GPU).

## Quick start (Python 3.11+)
```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
pytest -q                          # run from repo root (pythonpath = backend)
