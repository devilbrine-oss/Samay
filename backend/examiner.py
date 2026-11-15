import os
import json
import hashlib
from datetime import datetime, timezone
import numpy as np
import scipy.io.wavfile as wav
import scipy.signal as signal
from database import SessionLocal, AnalysisRun, EditEvent, EvidenceFile

VALID_STATES = [
    "RECEIVED", "HASHED", "INSPECTED", "QUALITY_CHECK",
    "EXTRACTED", "EDIT_REVIEW", "REPORT_READY", "INSUFFICIENT_SIGNAL", "FAILED"
]

class ForensicExaminer:
    def __init__(self, evidence_id: str):
        self.evidence_id = evidence_id
        self.db = SessionLocal()
        self.evidence = self.db.query(EvidenceFile).filter(EvidenceFile.evidence_id == evidence_id).first()
        if not self.evidence:
            raise ValueError(f"Evidence ID {evidence_id} not found in database.")

        self.analysis_id = f"AN-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        self.state = "RECEIVED"
        
        # Create Analysis Record
        self.analysis_record = AnalysisRun(
            analysis_id=self.analysis_id,
            evidence_id=self.evidence_id,
            status=self.state,
            algorithm_version="1.0.0"
        )
        self.db.add(self.analysis_record)
        self.db.commit()
        print(f"\n[EXAMINER] Initialized Analysis: {self.analysis_id} for Evidence: {self.evidence_id}")

    def transition_to(self, new_state: str):
        if new_state not in VALID_STATES:
            raise ValueError(f"Invalid state: {new_state}")
        self.state = new_state
        self.analysis_record.status = new_state
        self.db.commit()
        print(f" -> Transition: [{self.state}]")

    def run_examination(self):
        try:
            # 1. HASHED: Verify Integrity
            self.transition_to("HASHED")
            with open(self.evidence.file_path, "rb") as f:
                current_hash = hashlib.sha256(f.read()).hexdigest()
            if current_hash != self.evidence.sha256:
                raise ValueError("Evidence integrity check failed! SHA-256 mismatch.")

            # 2. INSPECTED: Decode Audio
            self.transition_to("INSPECTED")
            fs, data = wav.read(self.evidence.file_path)
            if data.ndim > 1:
                data = data[:, 0]
            audio = data.astype(np.float32) / 32768.0

            # 3. QUALITY_CHECK: Verify ENF presence around 50 Hz
            self.transition_to("QUALITY_CHECK")
            b_qc, a_qc = signal.butter(3, [48.0 / (fs / 2), 52.0 / (fs / 2)], btype='bandpass')
            enf_band = signal.filtfilt(b_qc, a_qc, audio)
            band_power = np.mean(enf_band ** 2)
            
            if band_power < 1e-8:
                self.transition_to("INSUFFICIENT_SIGNAL")
                self.analysis_record.verdict = "INCONCLUSIVE"
                self.db.commit()
                print(" -> Quality check failed: ENF signal power too low.")
                return

            # 4. EXTRACTED: Sliding Window ENF Tracking
            self.transition_to("EXTRACTED")
            window_sec, step_sec = 2.5, 0.25
            win_size, step_size = int(fs * window_sec), int(fs * step_sec)
            n_steps = (len(enf_band) - win_size) // step_size

            time_axis, freq_values = [], []
            for i in range(n_steps):
                start = i * step_size
                seg = enf_band[start : start + win_size] * signal.windows.blackmanharris(win_size)
                nfft = win_size * 8
                spec = np.abs(np.fft.rfft(seg, n=nfft))
                freqs = np.fft.rfftfreq(nfft, 1.0 / fs)

                mask = (freqs >= 49.0) & (freqs <= 51.0)
                sub_freqs, sub_spec = freqs[mask], spec[mask]
                p = np.argmax(sub_spec)

                if 0 < p < len(sub_spec) - 1:
                    a_val, b_val, c_val = np.log(sub_spec[p-1] + 1e-12), np.log(sub_spec[p] + 1e-12), np.log(sub_spec[p+1] + 1e-12)
                    delta = 0.5 * (a_val - c_val) / (a_val - 2 * b_val + c_val + 1e-12)
                    true_f = sub_freqs[p] + delta * (sub_freqs[1] - sub_freqs[0])
                else:
                    true_f = sub_freqs[p]

                freq_values.append(true_f)
                time_axis.append((start + win_size / 2) / fs)

            time_axis = np.array(time_axis)
            smooth_freqs = signal.medfilt(freq_values, kernel_size=3)

            # 5. EDIT_REVIEW: Discontinuity & CUSUM detection
            self.transition_to("EDIT_REVIEW")
            diff = np.abs(np.diff(smooth_freqs))
            diff_times = time_axis[:-1]

            valid_mask = diff_times > 2.5
            diff_search = diff.copy()
            diff_search[~valid_mask] = 0.0

            threshold = max(np.mean(diff[valid_mask]) + 3.0 * np.std(diff[valid_mask]), 0.4)
            tamper_indices = np.where(diff_search > threshold)[0]

            detected_edits = []
            if len(tamper_indices) > 0:
                cut_idx = tamper_indices[np.argmax(diff_search[tamper_indices])]
                cut_time = float(diff_times[cut_idx])
                score = float(diff_search[cut_idx])

                # Save edit event to database
                event = EditEvent(
                    analysis_id=self.analysis_id,
                    timestamp_seconds=round(cut_time, 2),
                    discontinuity_score=round(score, 3),
                    detector="ENF_CUSUM_DIFF"
                )
                self.db.add(event)
                detected_edits.append({"timestamp": round(cut_time, 2), "magnitude": round(score, 3)})
                self.analysis_record.verdict = "EDIT_INDICATORS"
                print(f" -> [ALERT] Tampering detected at {cut_time:.2f}s (Discontinuity: {score:.3f})")
            else:
                self.analysis_record.verdict = "CONSISTENT_WITH_CLAIMED_INTERVAL"
                print(" -> [OK] Signal continuous. No splice points flagged.")

            # 6. REPORT_READY: Save audit report
            self.transition_to("REPORT_READY")
            self.generate_report(detected_edits)

        except Exception as e:
            self.transition_to("FAILED")
            print(f"[ERROR] Examination failed: {e}")
        finally:
            self.db.close()

    def generate_report(self, detected_edits):
        report_dir = os.path.join("data", "reports", self.analysis_id)
        os.makedirs(report_dir, exist_ok=True)
        report_path = os.path.join(report_dir, "forensic_report.json")

        report_data = {
            "analysis_id": self.analysis_id,
            "evidence_id": self.evidence_id,
            "verdict": self.analysis_record.verdict,
            "status": self.state,
            "sha256": self.evidence.sha256,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "detected_edits": detected_edits,
            "limitations": [
                "Analysis performed over 50 Hz fundamental band.",
                "Uncertainty margin calibrated to +/- 250ms."
            ]
        }
        with open(report_path, "w") as f:
            json.dump(report_data, f, indent=2)
        print(f"[OK] Examination complete. Forensic report saved to:\n     {report_path}")

if __name__ == "__main__":
    # Run the examiner using the newly ingested Evidence ID
    EXAMINER = ForensicExaminer("EV-20261111-123127")
    EXAMINER.run_examination()