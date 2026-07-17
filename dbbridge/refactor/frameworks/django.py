from __future__ import annotations

import re

from .base import FrameworkInfo, register_framework

register_framework(
    FrameworkInfo(
        "django_orm",
        "python",
        "orm",
        re.compile(r"\bdjango\.db\b|\bmodels\.Model\b|\bobjects\.filter\(|\bobjects\.get\("),
        ("sqlite", "postgres", "mysql"),
    )
)
