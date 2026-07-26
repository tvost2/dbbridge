# DBBridge Quick Start

**Convert schemas and migrate data between SQL and NoSQL databases through one canonical IR —
with real validation, not mocks.**

```bash
pip install dbbridgekit
```

---

## 📊 Database Support

Levels are honest and mechanically derived — check them yourself with `dbbridge targets --json`,
or see [docs/compatibility-matrix.md](docs/compatibility-matrix.md) for the full breakdown.

- **`fully_supported`** (schema + data migration + checksum validation, proven end-to-end):
  SQLite, PostgreSQL, MySQL/MariaDB
- **`migration_supported`** (real schema + data migration tested against a live instance): DuckDB
- **`rewrite_supported`** (real execution validated against a live instance via
  simulation/checksum, no orchestrated schema+data migration yet): MongoDB, Neo4j, Cassandra,
  OpenSearch
- **`partial`** (real parser + renderer, not yet validated against a live server): SQL Server,
  Oracle, DB2, Redis, ScyllaDB, Elasticsearch, BigQuery, Redshift
- Everything else has a generic semantic blueprint only (`blueprint_only`)

---

## 🚀 Common Workflows

### 1️⃣ Analyze your project

```bash
# Scan Python code for SQL that would break migrating SQLite → PostgreSQL
dbbridge scan --from sqlite --to postgres ./src
# Same scan, exportable to a file (--out) or JSON (--json) instead of stdout
dbbridge report --from sqlite --to postgres ./src --out incompatibility.md
```

### 2️⃣ Preview a schema translation

```bash
dbbridge translate --from sqlite --to postgres schema.sql
# or, for a cross-paradigm target (SQL → document/graph/wide-column/search):
dbbridge plan --from sqlite --to mongodb schema.sql
```

Anything the parser/renderer can't translate safely is reported as `REVIEW_REQUIRED` — never a
guessed translation.

### 3️⃣ Apply schema, migrate data, and validate — in one command

```bash
dbbridge execute-plan --from sqlite --to postgres schema.sql \
    --apply-schema --target-dsn "host=localhost dbname=app" \
    --source-dsn ./app.db --tables users leads --json
```

This previews the plan, applies the DDL to the target, copies the data table by table, and
validates row counts (checksums too, for tables under the size threshold) — one call instead of
chaining `execute-plan` + `migrate-data` + `validate` by hand. Drop `--source-dsn`/`--tables` to
just apply schema; drop `--apply-schema` entirely for a pure dry-run preview.

### 4️⃣ Migrate code that still uses the old dialect

```bash
dbbridge patch --from sqlite --to postgres ./src   # dry-run, shows the plan
dbbridge apply --from sqlite --to postgres ./src   # applies with automatic backup
dbbridge rollback ./src                            # undo, restores from backup
```

Rewrites only unambiguous string-literal SQL (placeholder style, etc.) — `f-strings`,
concatenation, and anything ambiguous are left for manual review, never guessed.

### 5️⃣ Export a scan report

```bash
dbbridge report --from sqlite --to mongodb ./src --out incompatibility-report.md
dbbridge report --from sqlite --to mongodb ./src --json --out incompatibility-report.json
```

---

## 💻 Python API

```python
from pathlib import Path

from dbbridge.migration.schema_migration import render_target_ddl, apply_schema
from dbbridge.migration.data_migration import migrate_data
from dbbridge.migration.validator import validate
from dbbridge.compat.runtime import connect
from dbbridge.scanner.scanner import scan_project

# Preview a schema translation — pure text in, text out, touches no database
ddl, findings = render_target_ddl(open("schema.sql").read(), "sqlite", "postgres")
print(ddl)

# Scan a codebase for SQL that would break on the target dialect
report = scan_project(Path("./src"), "sqlite", "postgres")
for finding in report.findings:
    print(f"{finding.file}:{finding.line} [{finding.risk}] {finding.snippet} — {finding.suggestion}")

# Apply schema, migrate data, and validate against real connections
source = connect("sqlite", "sqlite", "./app.db")
target = connect("sqlite", "postgres", "host=localhost dbname=app")
apply_schema(target, ddl)
data_result = migrate_data(source, target, tables=["users", "leads"])
validation = validate(source, target, {"users": None, "leads": None})
print(f"rows migrated: {data_result.total_rows}, all_ok: {validation.all_ok}")
source.close()
target.close()
```

`connect(source_dialect, target_dialect, dsn)` is Compatibility Mode: your application keeps
writing queries in the source dialect's syntax (`?` placeholders, etc.) while the real database
underneath is the target — `?` becomes `%s` transparently, and native driver exceptions
(`psycopg.errors.UniqueViolation`, `pymysql.err.IntegrityError`, ...) are translated to the same
canonical `dbbridge.errors` hierarchy regardless of which database is actually behind the
connection.

---

## 🔒 Safety Properties (verified, not aspirational)

- **Schema migration is additive-only** — `apply_schema` never emits `DROP`/`TRUNCATE`.
- **Data migration never writes to the source** — only `SELECT`s are issued against it; the worst
  case of a failed migration is an incomplete *target* you can discard and retry, never a damaged
  source.
- **Validation compares row counts always, and checksums (SHA-256) for tables under the size
  threshold** — not just "it ran without an error."
- **Code rewrite (`patch`/`apply`) always backs up before writing**, and `rollback` restores from
  that backup.
- There is currently **no automated database snapshot/restore** — back up your source database
  yourself before running a real migration, same as you would for any schema change.

---

## 📚 Learn More

- **Detailed guide:** [docs/guide.md](docs/guide.md)
- **Compatibility matrix:** [docs/compatibility-matrix.md](docs/compatibility-matrix.md)
- **CLI reference:** [docs/cli-reference.md](docs/cli-reference.md)

---

## 🎯 Quick Reference

```bash
dbbridge scan --from X --to Y ./code                          # find incompatible SQL in your codebase
dbbridge translate --from X --to Y schema.sql                  # preview a schema translation
dbbridge plan --from X --to Y schema.sql [--ai]                # semantic plan, any target family
dbbridge execute-plan --from X --to Y schema.sql \
    [--apply-schema --target-dsn ...] \
    [--source-dsn ... --tables ...]                            # preview, apply schema, migrate data, validate
dbbridge migrate-data --from X --to Y \
    --source-dsn ... --target-dsn ... --tables ...             # data only (schema already exists)
dbbridge validate --from X --to Y \
    --source-dsn ... --target-dsn ... --tables ...             # counts + checksums only
dbbridge patch|apply --from X --to Y ./code                    # code rewrite, dry-run or applied
dbbridge rollback ./code                                       # undo the last apply
dbbridge report --from X --to Y ./code [--json] [--out report.md]  # same scan as `scan`, exportable
dbbridge targets --json                                        # real, current support matrix
```

**Ready? Start with:** `dbbridge scan --from sqlite --to postgres ./src`
