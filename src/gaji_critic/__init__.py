"""gaji-critic — open-source design critic & Korean/English UI slop audit engine.

Public API::

    from gaji_critic import audit_file, compare_ui, score_report
    findings = audit_file("examples/good-editorial/index.html")   # static
    report = score_report(findings, target="examples/good-editorial/index.html")
    cmp = compare_ui("before.html", "after.html", locked_selectors=[".brand-logo"])
"""

from __future__ import annotations

__version__ = "0.3.0"

from .audit_html import (  # noqa: E402
    Evidence,
    Findings,
    audit_html_file,
    audit_html_source,
    audit_url_static,
)
from .compare import audit_target, compare_ui  # noqa: E402
from .preset import (  # noqa: E402
    UnknownPresetError,
    evaluate_preset,
    list_presets,
    load_preset,
)
from .scorer import evaluate_gates, load_rubric, score_findings  # noqa: E402


def audit_file(path, *, brief: dict | None = None, static: bool = True, viewports=None) -> Findings:
    """Audit a local HTML file. ``static=True`` never touches a browser."""

    if static:
        return audit_html_file(path, brief=brief)
    from .audit_dom import audit_dom

    return audit_dom(str(path), viewports=viewports or (390, 768, 1280), brief=brief)


def score_report(
    findings: Findings,
    *,
    target: str = "",
    mode: str | None = None,
    viewports=None,
    preset: str | None = None,
) -> dict:
    """Score ``findings`` against the bundled rubric and return the report dict."""

    return score_findings(
        findings, rubric=load_rubric(), target=target, mode=mode, viewports=viewports or [], preset=preset
    )


__all__ = [
    "__version__",
    "Evidence",
    "Findings",
    "UnknownPresetError",
    "audit_file",
    "audit_html_file",
    "audit_html_source",
    "audit_target",
    "audit_url_static",
    "compare_ui",
    "evaluate_gates",
    "evaluate_preset",
    "list_presets",
    "load_preset",
    "load_rubric",
    "score_findings",
    "score_report",
]
