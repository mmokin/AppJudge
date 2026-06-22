"""Shared helpers for the views package.

Previously each view module defined its own local ``_esc`` function. This
module centralises those so there is a single place to audit HTML-escaping
behaviour for user-controlled text (LLM output, element descriptions, app
metadata). Each view imports ``esc`` from here rather than rolling its own.
"""

from __future__ import annotations

import html as _html


def esc(text) -> str:
    """HTML-escape ``text`` for safe insertion into the report.

    Accepts any value; ``None`` is rendered as the empty string. All other
    values are coerced to ``str`` and passed through ``html.escape`` so
    ``<``, ``>``, ``&`` and both quote characters become entities. Using
    this on every LLM-produced string is the primary defence against the
    report mis-rendering due to angle brackets or ampersands in observations,
    theme descriptions, Play Store reviews, and similar free-text fields.
    """
    if text is None:
        return ""
    return _html.escape(str(text))
