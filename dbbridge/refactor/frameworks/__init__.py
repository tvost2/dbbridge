"""Importar este pacote registra todos os frameworks/drivers conhecidos em `base.FRAMEWORK_REGISTRY`
— mesmo padrao de `dbbridge/dialects/__init__.py`."""

from . import (  # noqa: F401
    django,
    knex,
    mongoose,
    native_drivers,
    prisma,
    sequelize,
    sqlalchemy,
    typeorm,
)
from .base import FrameworkInfo, detect_frameworks, known_frameworks, register_framework

__all__ = ["FrameworkInfo", "detect_frameworks", "known_frameworks", "register_framework"]
