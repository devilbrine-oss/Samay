# DEMO CHECKLIST — exhibition day

Print this. Read the "never" list before every session.

## Before the doors open
- [ ] `python scripts/preflight.py` exits **0**. Keep the printed checklist.
- [ ] Laptop on mains power; sleep/hibernate disabled; screen brightness up.
- [ ] Backend running (`scripts/run_backend.py`), frontend open, one scenario
      already examined so the first click is instant.
- [ ] `datasets/results/demo_summary.json` regenerated today.
- [ ] **Reference logger state decided and written on screen**: `LIVE` (isolated
      hardware attached), `PRERECORDED` (a real recorded trace), or `SYNTHETIC`.
      If it says SYNTHETIC, say so out loud in every session.
- [ ] Reference health visible: coverage, clock uncertainty, `fs_est`, gaps.
- [ ] No mains wiring anywhere near the table. The ESP32 only ever sees a
      certified isolated extra-low-voltage output, or a prerecorded file.

## Consent and material
- [ ] Every recording used has **explicit consent** from the speaker.
- [ ] **Never** use viral clips, public-figure speech, or anything downloaded.
- [ ] Own recordings and the labelled synthetic corpus only.
- [ ] Evidence files are never edited; hashes come from intake, not the engine.

## What we never claim
- Not an authenticity detector. Not "real vs fake".
- Not an AI-speech / deepfake detector.
- Not speaker identification, not language identification.
- Not court-ready, not certified, not a legal opinion.
- A match is a **candidate interval for expert review**, nothing more.
- Edit flags are **suspicious discontinuities**, not proof of deliberate editing.

## How to explain INCONCLUSIVE
"INCONCLUSIVE is a valid, expected result. It means the evidence does not
support a confident answer — the hum may be too weak, the clip too short, or the
reference does not cover that time. A responsible tool says 'I don't know'
instead of guessing. Look at the reason codes: they tell you exactly why."

## 5-minute script
1. **A_original** (60 s) — what ENF is, show the reference trace and the audio
   trace, show the match, the p-value and the ±uncertainty. Say: *candidate
   interval, not proof*.
2. **C_wrong_claim** (45 s) — same audio, wrong claimed time → conflict. This is
   the "never confidently wrong" demonstration.
3. **B_edited_cut / B2_edited_splice** (60 s) — show the flagged discontinuity.
   If the cut was missed, say so: period-multiple cuts are phase-preserving.
4. **D_no_enf** (45 s) — no hum → NO_USABLE_ENF, no search performed.
5. **E_weak_enf** (45 s) — weak hum → not usable → INCONCLUSIVE.
6. Close (45 s) — limitations panel, uncalibrated uncertainty, synthetic banner,
   what the tool must never be used for.

## 3-minute script
1. **A_original** (60 s) — the match, with uncertainty.
2. **C_wrong_claim** (45 s) — the conflict.
3. **D_no_enf** (30 s) — the honest "I don't know".
4. Close (45 s) — synthetic label, limitations, never authenticity.

## After every session
- [ ] Restate which reference mode was on screen.
- [ ] Close with: "experimental, not forensic-certified".
- [ ] Note any question you could not answer honestly — fix the script, not the claim.

## Platform flow (evidence → analysis → report)

Before the demo:
- [ ] `python scripts/preflight.py` passes (it now also opens the DB, checks the
      data directories and dry-runs the backup).
- [ ] `python scripts/seed_demo.py --quick` has run (idempotent).
- [ ] A backup exists (`python scripts/backup_data.py`).

During the demo:
- [ ] Upload audio **with consent ticked**; read the SHA-256 out loud with the
      "bytes only" caption.
- [ ] Pick the reference source explicitly: Simulator (synthetic) or a measured
      session. Say which one it is.
- [ ] Enter the claimed interval, start the run, and read the **state timeline**
      (the quality gate explains an early stop).
- [ ] Open the backend report tab: summary sentences, key numbers, limitations,
      provenance, hashes. Download the markdown if the reviewer asks.
- [ ] If the verdict is INCONCLUSIVE, say so — it is a valid result.

Never:
- [ ] Call a file fake, authentic, genuine, forged or tampered.
- [ ] Present the simulator as a measurement (the amber banner and the watermark
      exist for this).
- [ ] Quote a timestamp without its uncertainty.
