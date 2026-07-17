from __future__ import annotations

import re

from .base import FrameworkInfo, register_framework

register_framework(
    FrameworkInfo(
        "prisma",
        "typescript",
        "orm",
        re.compile(r"@prisma/client|new\s+PrismaClient\(|prisma\.\w+\.(find|create|update|delete)"),
        ("sqlite", "postgres", "mysql", "mongodb"),
    )
)
