from __future__ import annotations

import re

from .base import FrameworkInfo, register_framework

register_framework(
    FrameworkInfo(
        "sequelize",
        "javascript",
        "orm",
        re.compile(r"require\(['\"]sequelize['\"]\)|new\s+Sequelize\(|Model\.init\("),
        ("postgres", "mysql", "sqlite"),
    )
)
