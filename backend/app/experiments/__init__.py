"""SAMAY experiment runners (B5-Q).

Every artifact produced by this package is labelled ``data_kind="synthetic"``.
Import the runners explicitly (``from app.experiments import identifiability``);
this ``__init__`` stays import-light so no matplotlib/engine import happens on
package import.
"""
from __future__ import annotations

__all__ = ["identifiability", "edit_study"]
