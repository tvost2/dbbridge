from __future__ import annotations

import re

from .base import FrameworkInfo, register_framework

register_framework(
    FrameworkInfo(
        "mongoose",
        "javascript",
        "odm",
        re.compile(r"require\(['\"]mongoose['\"]\)|mongoose\.connect\(|new\s+Schema\(|mongoose\.model\("),
        ("mongodb",),
    )
)
