"""Deterministic bilingual reports (batch E4-Q).

Importing this package must stay cheap: the report builder is pure Python, and the
service only touches the filesystem when it generates or reads a report.
"""
from app.reports.builder import build_report, render_markdown
from app.reports.service import ReportNotFound, ReportService, reports_dir
from app.reports.templates import TEMPLATE_VERSION, reason_label, status_label, template_for

__all__ = [
    "TEMPLATE_VERSION",
    "ReportNotFound",
    "ReportService",
    "build_report",
    "reason_label",
    "render_markdown",
    "reports_dir",
    "status_label",
    "template_for",
]
