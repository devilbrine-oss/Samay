"""Advisory quality model (batch E6-Q).

The model is a **second opinion only**: it never changes ``quality_class``, the
reason codes, or the verdict. ``attach_ml_advisory`` only ever writes the
``ml_quality`` field of the quality artifact (and of ``extraction.quality``), and
it re-saves the ``final`` artifact bytes untouched.

A tampered model file is never unpickled: ``registry.load_model`` re-checks the
card's SHA-256 on every cold load.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Optional

from app.ml.features import features_from_quality_result
from app.ml.quality_model import predict_quality
from app.schemas.platform import ModelInfo
from app.schemas.science import ExtractionResult, QualityResult
from app.services.result_store import ResultNotFound, ResultStore

logger = logging.getLogger(__name__)

ADVISORY_DISCLAIMER_EN = (
    "Advisory only. This model never changes the deterministic quality class or the verdict."
)
DEFAULT_MODEL_NAME = "quality_demo"

_CACHE: dict[tuple[str, str], object] = {}
_CACHE_LOCK = threading.Lock()


def _models_dir(models_dir: Optional[Path] = None) -> Path:
    if models_dir is not None:
        return Path(models_dir)
    from app.core.paths import models_dir as default_dir

    return default_dir()


def _card_payload(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def available_models(models_dir: Optional[Path] = None) -> list[ModelInfo]:
    """Every carded model, with a verified hash flag. Never raises."""
    from app.ml.registry import CARD_SUFFIX, MODEL_SUFFIX, _sha256

    root = _models_dir(models_dir)
    if not root.is_dir():
        return []
    infos: list[ModelInfo] = []
    for card_path in sorted(root.glob(f"*{CARD_SUFFIX}")):
        name = card_path.name[: -len(CARD_SUFFIX)]
        model_path = root / f"{name}{MODEL_SUFFIX}"
        card = _card_payload(card_path)
        expected = str(card.get("file", {}).get("sha256", ""))
        notes: list[str] = []
        sha = ""
        ok = False
        try:
            sha = _sha256(model_path) if model_path.is_file() else ""
            ok = bool(expected) and sha == expected
        except OSError as exc:  # pragma: no cover - unreadable file
            notes.append(f"model file unreadable: {type(exc).__name__}")
        if not model_path.is_file():
            notes.append("model file is missing")
        elif not ok:
            notes.append("SHA-256 does not match the card — the model is not loaded")
        data_kinds: list = []
        for container in (card.get("training_data"), card.get("trained_on"), card):
            if isinstance(container, dict) and container.get("data_kinds"):
                data_kinds = list(container["data_kinds"])
                break
        if data_kinds == ["synthetic"]:
            notes.append("Trained on synthetic data only: pipeline demonstration, not real-world performance")
        infos.append(ModelInfo(
            name=name,
            kind=str(card.get("kind", "quality")),
            sha256=sha or expected,
            hash_ok=ok,
            trained_on_data_kinds=[str(k) for k in data_kinds],
            model_version=str(card.get("model_version", "unknown")),
            advisory=True,
            card_path=f"models/{card_path.name}",  # relative: never leak an absolute path
            notes=notes,
        ))
    return infos


def _load_cached(name: str, directory: Path):
    """Load once per ``(name, sha256-of-the-file)``; a changed file is reloaded and re-verified.

    The key uses the **actual** file digest, not the card's, so replacing the file
    invalidates the cache entry instead of silently serving the previous model.
    """
    from app.ml.registry import CARD_SUFFIX, MODEL_SUFFIX, _sha256, load_model

    card = _card_payload(directory / f"{name}{CARD_SUFFIX}")
    expected = str(card.get("file", {}).get("sha256", ""))
    model_path = directory / f"{name}{MODEL_SUFFIX}"
    if not model_path.is_file():
        raise FileNotFoundError(model_path)
    actual = _sha256(model_path)
    if not expected or actual != expected:
        raise ValueError(f"SHA-256 mismatch for {model_path.name}; refusing to load it")
    key = (name, actual)
    with _CACHE_LOCK:
        if key in _CACHE:
            return _CACHE[key]
    model = load_model(name, directory=directory)  # re-checks the hash, then unpickles
    with _CACHE_LOCK:
        _CACHE[key] = model
    return model


def advisory_for_quality(
    q: QualityResult,
    *,
    duration_s: Optional[float] = None,
    model_name: str = DEFAULT_MODEL_NAME,
    models_dir: Optional[Path] = None,
) -> Optional[dict]:
    """Advisory prediction for one quality artifact, or ``None`` when unusable."""
    if q is None:
        return None
    root = _models_dir(models_dir)
    try:
        model = _load_cached(model_name, root)
    except FileNotFoundError:
        return None
    except ValueError:
        logger.warning("refusing to load model %s: hash check failed", model_name)
        return None
    except Exception:  # noqa: BLE001 - any loading problem means "no advisory"
        logger.warning("could not load model %s", model_name, exc_info=True)
        return None

    features = features_from_quality_result(q, duration_s=duration_s)
    try:
        prediction = predict_quality(model, features)
    except Exception:  # noqa: BLE001
        logger.warning("advisory prediction failed", exc_info=True)
        return None

    total = prediction["p_usable"] + prediction["p_weak"] + prediction["p_unusable"]
    if total <= 0:  # pragma: no cover - a broken model
        return None
    data_kinds = [str(k) for k in prediction.get("trained_on_data_kinds", [])]
    return {
        "advisory": True,
        "p_usable": float(prediction["p_usable"]),
        "p_weak": float(prediction["p_weak"]),
        "p_unusable": float(prediction["p_unusable"]),
        "predicted": str(prediction["predicted"]),
        "model_version": str(prediction.get("model_version", "unknown")),
        "model_sha256": str(getattr(model, "extra", {}).get("sha256", "") or ""),
        "trained_on_data_kinds": data_kinds,
        "deterministic_quality_class": str(q.quality_class),
        "agrees_with_deterministic": str(prediction["predicted"]) == str(q.quality_class),
        "disclaimer": ADVISORY_DISCLAIMER_EN,
        "synthetic_only": data_kinds == ["synthetic"],
    }


def attach_ml_advisory(store: ResultStore, analysis_id: str, *,
                       model_name: str = DEFAULT_MODEL_NAME) -> bool:
    """Attach ``ml_quality`` to the stored quality artifact. Never touches the verdict."""
    try:
        quality = store.load(analysis_id, "quality", QualityResult)
    except (ResultNotFound, ValueError):
        return False
    except Exception:  # noqa: BLE001
        logger.warning("could not read the quality artifact of %s", analysis_id, exc_info=True)
        return False

    duration = None
    extraction: Optional[ExtractionResult] = None
    if store.exists(analysis_id, "extraction"):
        try:
            extraction = store.load(analysis_id, "extraction", ExtractionResult)
            duration = float(extraction.audio.duration_s) if extraction.audio.duration_s else None
        except Exception:  # noqa: BLE001 - the duration is optional
            extraction = None

    advisory = advisory_for_quality(quality, duration_s=duration, model_name=model_name)
    if advisory is None:
        return False
    try:
        updated = quality.model_copy(update={"ml_quality": advisory})
        store.save(analysis_id, "quality", updated)
        if extraction is not None and extraction.quality is not None:
            store.save(analysis_id, "extraction",
                       extraction.model_copy(update={"quality": updated}))
    except Exception:  # noqa: BLE001 - the advisory must never break a run
        logger.warning("could not store the advisory for %s", analysis_id, exc_info=True)
        return False
    return True
