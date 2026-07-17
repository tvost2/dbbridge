from __future__ import annotations

import re

from .base import FrameworkInfo, register_framework

register_framework(
    FrameworkInfo(
        "knex",
        "javascript",
        "query_builder",
        re.compile(r"require\(['\"]knex['\"]\)|knex\(\{|knex\.schema\."),
        ("postgres", "mysql", "sqlite"),
    )
)
