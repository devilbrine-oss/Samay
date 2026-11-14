# Legacy Engineer-01 evidence fixtures (LEGACY FORMAT — do not treat as SAMAY evidence)

Small copies of the sample evidence and report produced by Engineer 01's
prototype, kept so the platform can be tested against data that does **not**
follow the CONTRACTS v1.1 layout.

```
evidence/EV-20261111-111238/{metadata.json, original.sha256, original.wav}
evidence/EV-20261111-123127/{metadata.json, original.sha256, original.wav}
reports/AN-20261111-123540/forensic_report.json
samay_prototype.db                # the prototype's SQLite database
```

These folders have **no `manifest.json`** and no `original/` + `working/` split.
`app.evidence.service.EvidenceService.list()` must skip them with a logged
warning instead of crashing; nothing here is a SAMAY evidence record.

The audio is short (≈15 s, 8 kHz mono) and is legacy demonstration material, not
a measurement of the Nepali grid.
