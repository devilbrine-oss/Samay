# `app.reports` — deterministic bilingual reports (batch E4-Q)

A report is a **rendering of stored artifacts**, not a new analysis. Nothing here
touches the audio, recomputes a correlation, or changes a verdict.

```
app/reports/
  templates.py   fixed EN/NE wording, reason labels, headings, TEMPLATE_VERSION = "1.0"
  builder.py     FinalResult + artifacts -> ReportDocument (+ markdown)
  service.py     generate / get / manifest, on-disk layout, artifactRefs
```

## On-disk layout

```
<data root>/reports/<analysis_id>/
  report_en.json
  report_ne.json
  manifest.json      # artifact refs (sha256, size) + manifest_sha256 over the canonical JSON
```

`ReportService.generate()` is idempotent for unchanged artifacts; `ensure()` builds
the report only when the manifest is missing, so a deleted report is always
rebuildable. A corrupt `report_*.json` is reported as `ReportNotFound`, never as a
crash, and `generate()` overwrites it.

## Rules the tests pin down

| Rule | Where |
|---|---|
| Five fixed sentences per status in both languages | `tests/reports/test_templates.py` |
| Numbers, hashes, ids and enum codes identical in EN and NE | `tests/reports/test_builder.py` |
| Prose translated; verdict, headings, labels localised | `test_builder.py` |
| Missing values print `—`, never `None` / `NaN` / `null` | `test_builder.py` |
| Every timestamp carries `± … ms (uncertainty budget estimate — uncalibrated)` | `test_builder.py` |
| Kathmandu local time is `+05:45` | `test_builder.py` |
| **All** limitations are printed, never truncated | `test_builder.py` |
| Synthetic/placeholder provenance watermarks line 1 | `test_builder.py` |
| No `fake` / `authentic` / `genuine` / `forged` / `tampered` / `proves` | `test_templates.py` |
| Backend wording equals `frontend/lib/i18n_science.ts` | `test_templates.py` |
| Manifest sha256 matches the canonical JSON of the artifact refs and the files' bytes | `test_service.py` |

Nepali strings were carried over from the dashboard translation file and are
**flagged for native review**; they are not claimed to be professionally translated.

Detail lines (per-harmonic quality, candidate rows, edit events) are generated in
English in both variants: they are technical rows, and translating half-formatted
sentences would risk changing the numbers. Only fixed prose is bilingual.

## What a report never says

* it never calls a recording fake, authentic, genuine, forged or tampered;
* it never claims a hash proves *when* or *how* a recording was made (bytes only);
* it never hides an inconclusive result — `INCONCLUSIVE` is a valid verdict;
* an edit flag is a *candidate discontinuity*, and the detector is declared
  unvalidated whenever `EditResult.detector_validated` is false.
