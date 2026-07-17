"""Deteccao e transformacao de arquivos de dependencia (`requirements.txt`, `pyproject.toml`,
`Pipfile`, `package.json`) pro `eject`.

Deliberadamente NAO usa um parser TOML completo (o projeto suporta Python 3.9+, onde `tomllib` da
stdlib nao existe, e adicionar `tomli` so pra isso seria uma dependencia nova so pra deteccao) —
pra `pyproject.toml`/`Pipfile` a deteccao e por TOKEN conhecido linha a linha (suficiente pra
"esse projeto usa esse pacote?"), nunca uma reescrita estrutural do arquivo inteiro. Pra
`package.json`, que e JSON de verdade, usamos `json` da stdlib normalmente — parsing estrutural
real, sem essa limitacao.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .models import DependencyReference

_PIP_DRIVER_PACKAGES = {
    "psycopg": "postgres",
    "psycopg2": "postgres",
    "psycopg2-binary": "postgres",
    "asyncpg": "postgres",
    "pymysql": "mysql",
    "mysql-connector-python": "mysql",
    "mysqlclient": "mysql",
    "pymongo": "mongodb",
    "motor": "mongodb",
    "redis": "redis",
    "cassandra-driver": "cassandra",
    "neo4j": "neo4j",
    "elasticsearch": "elasticsearch",
    "opensearch-py": "opensearch",
    "cx_oracle": "oracle",
    "oracledb": "oracle",
    "ibm-db": "db2",
    "snowflake-connector-python": "snowflake",
    "google-cloud-bigquery": "bigquery",
    "duckdb": "duckdb",
    "google-cloud-firestore": "firestore",
    "couchdb": "couchdb",
    "pyodbc": "sqlserver",
    "pymssql": "sqlserver",
}
_PIP_ORM_PACKAGES = {"sqlalchemy": None, "django": None}
_NPM_DRIVER_PACKAGES = {
    "pg": "postgres",
    "mysql2": "mysql",
    "sqlite3": "sqlite",
    "better-sqlite3": "sqlite",
    "mongodb": "mongodb",
    "ioredis": "redis",
    "redis": "redis",
    "neo4j-driver": "neo4j",
    "@elastic/elasticsearch": "elasticsearch",
    "@opensearch-project/opensearch": "opensearch",
    "@aws-sdk/client-dynamodb": "dynamodb",
    "firebase-admin": "firestore",
    "@google-cloud/firestore": "firestore",
}
_NPM_ORM_PACKAGES = {
    "prisma": None,
    "@prisma/client": None,
    "sequelize": None,
    "typeorm": None,
    "knex": None,
    "mongoose": None,
}
_DBBRIDGE_PACKAGES = {"dbbridgekit", "dbbridge"}

# Driver recomendado por (linguagem, banco) quando o eject precisa ADICIONAR uma dependencia nova
# no estilo native-driver — ver `targets/*.py` pra quem consome isto.
RECOMMENDED_DRIVER: dict[tuple[str, str], str] = {
    ("python", "postgres"): "psycopg[binary]>=3.1",
    ("python", "mysql"): "pymysql>=1.1",
    ("python", "mongodb"): "pymongo>=4.6",
    ("javascript", "postgres"): "pg",
    ("javascript", "mysql"): "mysql2",
    ("javascript", "mongodb"): "mongodb",
    ("typescript", "postgres"): "pg",
    ("typescript", "mysql"): "mysql2",
    ("typescript", "mongodb"): "mongodb",
}


def _role_for_package(name: str, driver_map: dict, orm_map: dict) -> str | None:
    key = name.lower()
    if key in _DBBRIDGE_PACKAGES:
        return "dbbridge"
    if key in driver_map:
        return "driver"
    if key in orm_map:
        return "orm"
    return None


def _requirements_txt_deps(path: Path, text: str) -> list[DependencyReference]:
    refs = []
    for line in text.splitlines():
        stripped = line.split("#", 1)[0].strip()
        if not stripped:
            continue
        name = re.split(r"[<>=~!\[; ]", stripped, maxsplit=1)[0].strip()
        if not name:
            continue
        role = _role_for_package(name, _PIP_DRIVER_PACKAGES, _PIP_ORM_PACKAGES)
        if role is None:
            continue
        version_match = re.search(r"==\s*([\w.\-]+)", stripped)
        refs.append(DependencyReference(path, "pip", name, version_match.group(1) if version_match else None, role))
    return refs


def _token_scan_deps(path: Path, text: str, manager: str, driver_map: dict, orm_map: dict) -> list[DependencyReference]:
    refs = []
    all_names = {*driver_map, *orm_map, *_DBBRIDGE_PACKAGES}
    for line in text.splitlines():
        lowered = line.lower()
        for name in all_names:
            if re.search(rf'["\'\s]{re.escape(name.lower())}["\'\s=><~^]', f" {lowered} "):
                role = _role_for_package(name, driver_map, orm_map)
                if role:
                    refs.append(DependencyReference(path, manager, name, None, role))
    return refs


def _package_json_deps(path: Path, text: str) -> list[DependencyReference]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    refs = []
    for section in ("dependencies", "devDependencies"):
        for name, version in (data.get(section) or {}).items():
            role = _role_for_package(name, _NPM_DRIVER_PACKAGES, _NPM_ORM_PACKAGES)
            if role:
                refs.append(DependencyReference(path, "npm", name, str(version), role))
    return refs


_DEPENDENCY_FILENAMES = {
    "requirements.txt": "requirements",
    "requirements-dev.txt": "requirements",
    "pyproject.toml": "pyproject",
    "Pipfile": "pipfile",
    "package.json": "package_json",
}


def scan_dependency_files(project_root: Path, exclude_dirs: frozenset[str]) -> list[DependencyReference]:
    refs: list[DependencyReference] = []
    for path in sorted(project_root.rglob("*")):
        if not path.is_file() or path.name not in _DEPENDENCY_FILENAMES:
            continue
        if any(part in exclude_dirs for part in path.relative_to(project_root).parts):
            continue
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (UnicodeDecodeError, OSError):
            continue
        kind = _DEPENDENCY_FILENAMES[path.name]
        if kind == "requirements":
            refs.extend(_requirements_txt_deps(path, text))
        elif kind == "pyproject":
            refs.extend(_token_scan_deps(path, text, "pip", _PIP_DRIVER_PACKAGES, _PIP_ORM_PACKAGES))
        elif kind == "pipfile":
            refs.extend(_token_scan_deps(path, text, "pip", _PIP_DRIVER_PACKAGES, _PIP_ORM_PACKAGES))
        elif kind == "package_json":
            refs.extend(_package_json_deps(path, text))
    return refs


def add_dependency_to_package_json(path: Path, package: str, version: str = "^1.0.0") -> bool:
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    deps = data.setdefault("dependencies", {})
    if package in deps:
        return False
    deps[package] = version
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return True


def remove_dependency_from_package_json(path: Path, package: str) -> bool:
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    changed = False
    for section in ("dependencies", "devDependencies"):
        if section in data and package in data[section]:
            del data[section][package]
            changed = True
    if changed:
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return changed


def add_dependency_to_requirements(path: Path, requirement: str) -> bool:
    text = path.read_text(encoding="utf-8")
    name = re.split(r"[<>=~!\[]", requirement, maxsplit=1)[0].strip().lower()
    if any(re.split(r"[<>=~!\[]", line.strip(), maxsplit=1)[0].strip().lower() == name for line in text.splitlines()):
        return False
    new_text = text.rstrip("\n") + ("\n" if text.strip() else "") + requirement + "\n"
    path.write_text(new_text, encoding="utf-8")
    return True


def remove_package_lines(path: Path, package_names: set[str]) -> bool:
    text = path.read_text(encoding="utf-8")
    lowered_names = {n.lower() for n in package_names}
    kept = []
    changed = False
    for line in text.splitlines():
        name = re.split(r"[<>=~!\[; ]", line.split("#", 1)[0].strip(), maxsplit=1)[0].strip().lower()
        if name in lowered_names:
            changed = True
            continue
        kept.append(line)
    if changed:
        path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    return changed


__all__ = [
    "RECOMMENDED_DRIVER",
    "scan_dependency_files",
    "add_dependency_to_package_json",
    "remove_dependency_from_package_json",
    "add_dependency_to_requirements",
    "remove_package_lines",
]
