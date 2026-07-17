from __future__ import annotations

import re

from .base import FrameworkInfo, register_framework

register_framework(
    FrameworkInfo(
        "typeorm",
        "typescript",
        "orm",
        re.compile(r"require\(['\"]typeorm['\"]\)|new\s+DataSource\(|@Entity\(|EntityRepository"),
        ("postgres", "mysql", "sqlite"),
    )
)
