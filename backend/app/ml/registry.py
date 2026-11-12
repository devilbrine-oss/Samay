"""Model registry (B8): joblib + card + SHA-256, hash-verified loading.

A joblib file is an EXECUTABLE PICKLE. ``load_model`` therefore refuses to
unpickle anything whose SHA-256 does not match the card written at save time.
Never load a model file from an untrusted source, even with a card.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import joblib
import sklearn

from app.core.paths import MODELS_DIR
from app.ml.model_card import build_model_card, render_markdown

logger = logging.getLogger(__name__)

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MODEL_SUFFIX = ".joblib"
CARD_SUFFIX = ".card.json"
CARD_MD_SUFFIX = ".card.md"


def _validate_name(name: str) -> str:
    if not isinstance(name, str) or not _NAME_RE.match(name) or ".." in name:
        raise ValueError(f"invalid model name {name!r} (use letters, digits, '.', '_', '-')")
    return name


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _paths(name: str, directory: Optional[Path] = None) -> tuple[Path, Path, Path]:
    root = Path(directory) if directory is not None else Path(MODELS_DIR)
    return (root / f"{name}{MODEL_SUFFIX}", root / f"{name}{CARD_SUFFIX}", root / f"{name}{CARD_MD_SUFFIX}")


def save_model(model: Any, name: str, *, directory: Optional[Path] = None) -> Path:
    """Persist the model, its JSON card (with SHA-256) and a markdown card.

    Returns:
        Path to the ``.joblib`` file.

    Raises:
        ValueError: invalid name. OSError: filesystem failure.
    """
    _validate_name(name)
    model_path, card_path, md_path = _paths(name, directory)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, model_path)
    card = build_model_card(model, model_name=name)
    card["file"] = {"name": model_path.name, "sha256": _sha256(model_path),
                    "size_bytes": model_path.stat().st_size}
    card["saved_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    card["loader_policy"] = ("joblib is an executable pickle; load only if SHA-256 matches this card")
    card_path.write_text(json.dumps(card, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(card), encoding="utf-8")
    logger.info("saved model %s (%s)", name, card["file"]["sha256"][:12])
    return model_path


def load_model(name: str, *, expected_sklearn_version_check: bool = True,
               directory: Optional[Path] = None) -> Any:
    """Load a model ONLY after its SHA-256 matches the card.

    Raises:
        FileNotFoundError: model or card missing.
        ValueError: hash mismatch (tampered/corrupted file), or a scikit-learn
            version mismatch when ``expected_sklearn_version_check`` is True.
    """
    _validate_name(name)
    model_path, card_path, _ = _paths(name, directory)
    if not model_path.is_file():
        raise FileNotFoundError(f"model file not found: {model_path}")
    if not card_path.is_file():
        raise FileNotFoundError(f"model card not found (refusing to load an uncarded pickle): {card_path}")
    card = json.loads(card_path.read_text(encoding="utf-8"))
    expected = str(card.get("file", {}).get("sha256", ""))
    actual = _sha256(model_path)
    if not expected or actual != expected:
        raise ValueError(
            f"SHA-256 mismatch for {model_path.name}: card={expected[:12]}… actual={actual[:12]}… "
            "— refusing to unpickle a tampered or corrupted model file"
        )
    trained_sklearn = card.get("versions", {}).get("sklearn_version")
    if expected_sklearn_version_check and trained_sklearn and trained_sklearn != sklearn.__version__:
        raise ValueError(
            f"model {name} was trained with scikit-learn {trained_sklearn} but this environment has "
            f"{sklearn.__version__}; retrain or pass expected_sklearn_version_check=False"
        )
    if not expected_sklearn_version_check:
        logger.warning("sklearn version check disabled for %s", name)
    return joblib.load(model_path)


def list_models(*, directory: Optional[Path] = None) -> list[dict]:
    """Every carded model in the registry, with hash and headline metrics."""
    root = Path(directory) if directory is not None else Path(MODELS_DIR)
    if not root.is_dir():
        return []
    out: list[dict] = []
    for model_path in sorted(root.glob(f"*{MODEL_SUFFIX}")):
        name = model_path.name[: -len(MODEL_SUFFIX)]
        card_path = root / f"{name}{CARD_SUFFIX}"
        if not card_path.is_file():
            continue
        card = json.loads(card_path.read_text(encoding="utf-8"))
        out.append({
            "name": name, "path": str(model_path),
            "sha256": card.get("file", {}).get("sha256", ""),
            "hash_ok": _sha256(model_path) == card.get("file", {}).get("sha256", ""),
            "kind": card.get("kind"), "model_version": card.get("model_version"),
            "data_kinds": card.get("training_data", {}).get("data_kinds", []),
            "sklearn_version": card.get("versions", {}).get("sklearn_version"),
            "saved_utc": card.get("saved_utc"),
        })
    return out
