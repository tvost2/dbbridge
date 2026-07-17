from __future__ import annotations

import re

from .base import FrameworkInfo, register_framework

register_framework(
    FrameworkInfo(
        "sqlalchemy_core",
        "python",
        "query_builder",
        re.compile(r"\bsqlalchemy\b.*\b(Table|MetaData|select\()\b|\bcreate_engine\(", re.IGNORECASE | re.DOTALL),
        ("sqlite", "postgres", "mysql"),
    )
)
register_framework(
    FrameworkInfo(
        "sqlalchemy_orm",
        "python",
        "orm",
        re.compile(r"\bdeclarative_base\(\)|\bsession\.query\(|\bMapped\[|\bDeclarativeBase\b"),
        ("sqlite", "postgres", "mysql"),
    )
)
