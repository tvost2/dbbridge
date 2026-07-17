"""Drivers nativos (DB-API e clientes nativos de Node) — registrados na importacao, mesmo padrao
de `dialects/__init__.py` (importar o pacote `frameworks` registra tudo)."""

from __future__ import annotations

import re

from .base import FrameworkInfo, register_framework

_PY_DRIVERS = [
    ("sqlite3", "python", "driver", r"\bimport\s+sqlite3\b|\bfrom\s+sqlite3\b", ("sqlite",)),
    ("psycopg", "python", "driver", r"\bimport\s+psycopg\b(?!2)|\bfrom\s+psycopg\b(?!2)", ("postgres",)),
    ("psycopg2", "python", "driver", r"\bimport\s+psycopg2\b|\bfrom\s+psycopg2\b", ("postgres",)),
    ("asyncpg", "python", "driver", r"\bimport\s+asyncpg\b|\bfrom\s+asyncpg\b", ("postgres",)),
    (
        "mysql-connector-python",
        "python",
        "driver",
        r"\bimport\s+mysql\.connector\b|\bfrom\s+mysql\.connector\b",
        ("mysql",),
    ),
    ("pymysql", "python", "driver", r"\bimport\s+pymysql\b|\bfrom\s+pymysql\b", ("mysql",)),
    ("pymongo", "python", "driver", r"\bimport\s+pymongo\b|\bfrom\s+pymongo\b|\bMongoClient\b", ("mongodb",)),
    ("motor", "python", "driver", r"\bimport\s+motor\b|\bfrom\s+motor\b", ("mongodb",)),
    ("redis-py", "python", "driver", r"\bimport\s+redis\b|\bfrom\s+redis\b", ("redis",)),
    (
        "cassandra-driver",
        "python",
        "driver",
        r"\bfrom\s+cassandra\.cluster\b|\bimport\s+cassandra\b",
        ("cassandra", "scylladb"),
    ),
    (
        "neo4j-python-driver",
        "python",
        "driver",
        r"\bfrom\s+neo4j\b|\bimport\s+neo4j\b|\bGraphDatabase\.driver\b",
        ("neo4j",),
    ),
    (
        "elasticsearch-python-client",
        "python",
        "driver",
        r"\bfrom\s+elasticsearch\b|\bimport\s+elasticsearch\b",
        ("elasticsearch",),
    ),
    (
        "opensearch-python-client",
        "python",
        "driver",
        r"\bfrom\s+opensearchpy\b|\bimport\s+opensearchpy\b",
        ("opensearch",),
    ),
    ("cx_Oracle", "python", "driver", r"\bimport\s+cx_Oracle\b|\bimport\s+oracledb\b", ("oracle",)),
    ("ibm_db", "python", "driver", r"\bimport\s+ibm_db\b", ("db2",)),
    (
        "snowflake-connector-python",
        "python",
        "driver",
        r"\bimport\s+snowflake\.connector\b",
        ("snowflake",),
    ),
    ("google-cloud-bigquery", "python", "driver", r"\bfrom\s+google\.cloud\s+import\s+bigquery\b", ("bigquery",)),
    ("boto3-dynamodb", "python", "driver", r"boto3\.resource\(\s*['\"]dynamodb['\"]", ("dynamodb",)),
    ("duckdb", "python", "driver", r"\bimport\s+duckdb\b", ("duckdb",)),
    ("google-cloud-firestore", "python", "driver", r"\bfrom\s+google\.cloud\s+import\s+firestore\b", ("firestore",)),
    ("pycouchdb", "python", "driver", r"\bimport\s+couchdb\b|\bimport\s+pycouchdb\b", ("couchdb",)),
    ("pyodbc", "python", "driver", r"\bimport\s+pyodbc\b", ("sqlserver",)),
    ("pymssql", "python", "driver", r"\bimport\s+pymssql\b", ("sqlserver",)),
    ("dbbridge", "python", "driver", r"\bfrom\s+dbbridge\b|\bimport\s+dbbridge\b", ()),
]

_JS_DRIVERS = [
    ("pg", "javascript", "driver", r"require\(['\"]pg['\"]\)|from\s+['\"]pg['\"]|new\s+(Pool|Client)\s*\(", ("postgres",)),
    ("mysql2", "javascript", "driver", r"require\(['\"]mysql2['\"]\)|from\s+['\"]mysql2['\"]", ("mysql",)),
    ("sqlite3-node", "javascript", "driver", r"require\(['\"]sqlite3['\"]\)|from\s+['\"]sqlite3['\"]", ("sqlite",)),
    (
        "better-sqlite3",
        "javascript",
        "driver",
        r"require\(['\"]better-sqlite3['\"]\)|from\s+['\"]better-sqlite3['\"]",
        ("sqlite",),
    ),
    (
        "mongodb-node-driver",
        "javascript",
        "driver",
        r"require\(['\"]mongodb['\"]\)|from\s+['\"]mongodb['\"]|new\s+MongoClient\s*\(",
        ("mongodb",),
    ),
    ("ioredis", "javascript", "driver", r"require\(['\"]ioredis['\"]\)|from\s+['\"]ioredis['\"]|new\s+Redis\s*\(", ("redis",)),
    ("node-redis", "javascript", "driver", r"require\(['\"]redis['\"]\)|from\s+['\"]redis['\"]", ("redis",)),
    (
        "dynamodb-aws-sdk",
        "javascript",
        "driver",
        r"require\(['\"]@aws-sdk/client-dynamodb['\"]\)|DynamoDBClient",
        ("dynamodb",),
    ),
    (
        "firestore-sdk",
        "javascript",
        "driver",
        r"require\(['\"]firebase-admin['\"]\)|require\(['\"]@google-cloud/firestore['\"]\)",
        ("firestore",),
    ),
    ("neo4j-driver-js", "javascript", "driver", r"require\(['\"]neo4j-driver['\"]\)|neo4j\.driver\(", ("neo4j",)),
    (
        "elasticsearch-js-client",
        "javascript",
        "driver",
        r"require\(['\"]@elastic/elasticsearch['\"]\)",
        ("elasticsearch",),
    ),
    (
        "opensearch-js-client",
        "javascript",
        "driver",
        r"require\(['\"]@opensearch-project/opensearch['\"]\)",
        ("opensearch",),
    ),
]

for _name, _eco, _cat, _pat, _dbs in [*_PY_DRIVERS, *_JS_DRIVERS]:
    register_framework(FrameworkInfo(_name, _eco, _cat, re.compile(_pat), _dbs))
