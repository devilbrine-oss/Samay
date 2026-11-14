"""Report routes (batch E5-Q): read, manifest, download, regenerate."""
from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import get_report_service, require_token
from app.api.errors import ApiError
from app.api.ids import safe_id
from app.reports.service import ReportNotFound
from app.schemas.platform import ReportDocument, ReportManifest

router = APIRouter(prefix="/api/reports", tags=["reports"])

Lang = Literal["en", "ne"]
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _lang(lang: str) -> Lang:
    if lang not in ("en", "ne"):
        raise ApiError(422, "INVALID_REQUEST", "lang must be 'en' or 'ne'")
    return lang  # type: ignore[return-value]


def _filename(analysis_id: str, lang: str, ext: str) -> str:
    """A safe generated name: no client text reaches the header."""
    return f"SAMAY-{_SAFE.sub('', analysis_id)}-{lang}.{ext}"


@router.get("/{analysis_id}", response_model=ReportDocument)
def get_report(analysis_id: str, lang: str = Query("en"), service=Depends(get_report_service)
               ) -> ReportDocument:
    try:
        return service.get(safe_id(analysis_id, "analysis id"), _lang(lang))
    except ReportNotFound as exc:
        raise ApiError(404, "REPORT_NOT_READY", "the report has not been generated yet") from exc


@router.get("/{analysis_id}/manifest", response_model=ReportManifest)
def get_manifest(analysis_id: str, service=Depends(get_report_service)) -> ReportManifest:
    try:
        return service.manifest(safe_id(analysis_id, "analysis id"))
    except ReportNotFound as exc:
        raise ApiError(404, "REPORT_NOT_READY", "the report has not been generated yet") from exc


@router.get("/{analysis_id}/download")
def download(analysis_id: str, lang: str = Query("en"), format: str = Query("md"),
             service=Depends(get_report_service)) -> Response:
    analysis_id = safe_id(analysis_id, "analysis id")
    language = _lang(lang)
    if format not in ("md", "json"):
        raise ApiError(422, "INVALID_REQUEST", "format must be 'md' or 'json'")
    try:
        if format == "md":
            payload = service.markdown(analysis_id, language)
            media, ext = "text/markdown; charset=utf-8", "md"
        else:
            payload = service.as_json(analysis_id, language)
            media, ext = "application/json", "json"
    except ReportNotFound as exc:
        raise ApiError(404, "REPORT_NOT_READY", "the report has not been generated yet") from exc
    return Response(
        content=payload.encode("utf-8"), media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{_filename(analysis_id, language, ext)}"'},
    )


@router.post("/{analysis_id}/regenerate", response_model=ReportManifest,
             dependencies=[Depends(require_token)])
def regenerate(analysis_id: str, service=Depends(get_report_service)) -> ReportManifest:
    try:
        return service.generate(safe_id(analysis_id, "analysis id"))
    except ReportNotFound as exc:
        raise ApiError(404, "ANALYSIS_NOT_FOUND", "no final result for that analysis") from exc
