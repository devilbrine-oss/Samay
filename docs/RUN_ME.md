# RUN ME — SAMAY

Everything shipped in `datasets/synthetic` is **SYNTHETIC**. It is a pipeline
demonstration, not a SAMAY measurement. SAMAY is experimental and **not
forensic-certified**. It runs fully offline.

## 1. Create the environment

**Windows PowerShell**
```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend\requirements.txt
