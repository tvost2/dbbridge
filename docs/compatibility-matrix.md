# Compatibility Matrix

This is the commercial support matrix for DBBridgeKit. It only lists targets we are willing to
show in the product surface today.

Experimental dialect files may exist in the repository, but they are not registered by default and
are not part of the commercial CLI/catalog until they have integration evidence.

## Commercial Targets

| Target | Model | Status | Parser | Renderer | Simulation | Apply/Data | Error translation | Commercial tier |
|---|---|---|---|---|---|---|---|---|
| SQLite | relational | production_core | yes | yes | yes | yes | yes | commercial_core |
| PostgreSQL | relational | production_core | yes | yes | yes | yes | yes | commercial_core |
| MySQL/MariaDB | relational | production_core | yes | yes | yes | yes | yes | commercial_core |
| MongoDB | document | simulation_ready | blueprint | materialized adapter | yes via PyMongo | blocked | yes | commercial_simulation |

You can inspect this matrix from the installed CLI:

```bash
dbbridge targets
dbbridge targets --json
```

## Migration-capable (real execution, not yet commercial/production-apply)

This target has a real live-connection driver (Compatibility Mode, `compat/runtime.py::connect()`)
plus real schema AND data migration (`migration/schema_migration.py`/`data_migration.py`/
`validator.py`) tested against a real instance — the step up from "schema planning only" below, but
not yet proven through the same end-to-end code-rewrite + migrate + validate pipeline that backs the
`commercial_core` tier above.

| Target | Model | Parser | Renderer | Live driver | Schema migration | Data migration | Production apply |
|---|---|---|---|---|---|---|---|
| DuckDB | relational | yes | yes | yes | yes | yes | no |
| Snowflake | relational | yes | yes | yes | yes | yes | no |

## Legacy File Source (one-way, real schema + data migration tested — never a target)

DBF (dBASE III/IV/5, Visual FoxPro) is structurally different from every dialect above: there is no
DDL to parse, because the schema lives in the same binary file as the data (the field table in the
`.dbf` header). `dialects/dbf.py`'s parser reads that header directly — via `dbfread`
(`pip install dbbridgekit[dbf]`) — into the same canonical IR every other dialect converges through,
so `dbbridge translate --from dbf --to postgres`, `plan`, `migrate-data`, and `validate` all work
against it already, with `sql_file`/`--source-dsn` treated as a file (or a folder of `.dbf` files,
one table each) instead of DDL text or a live connection string.

It is source-only by design: there is no `DBFRenderer` (nothing writes a `.dbf` back), and it never
appears as a candidate target in `recommend`/`benchmark`/the Blueprint UI (all three now filter
candidates by `name in available_renderers()` specifically because of this). `rewrite=False` in the
capability registry, since there's no application code that imports/queries a `.dbf` file live — it's
always a one-time import of a file that is already sitting still.

| Target | Model | Parser | Renderer | Schema migration | Data migration | Validation | Production apply |
|---|---|---|---|---|---|---|---|
| DBF (dBASE/FoxPro) | relational | yes | no (source-only) | yes | yes | yes (count) | no |

Tested end-to-end against a real, hand-built dBASE III file (not a synthetic schema-only case): C
(→VARCHAR), N with/without decimals (→NUMERIC(p,s) / INTEGER / BIGINT), L (→BOOLEAN), D (→DATE)
fields, applied as real `CREATE TABLE` DDL against a live local PostgreSQL 17 instance, with real
row data copied through `DBFSourceConnection` + `migration/data_migration.py` and read back to
confirm exact value equality (strings, `Decimal` balances, booleans, dates) — not just row counts.
Field types without a real fixture in the test suite yet (`F`/float, `I`/FoxPro integer, `Y`/currency,
`B`/double, `M`/memo, `G`/`P`/OLE-binary) are covered by direct unit tests of the type-mapping
function against synthetic field descriptors, not a real `.dbf` byte layout for each — see
`refactor/capabilities.py`'s `dbf` entry for the exact, per-type reasoning (and known ambiguity: `B`
means Double in Visual FoxPro but a binary memo pointer in plain dBASE IV — Visual FoxPro's meaning
was assumed, since it's the dominant real-world usage today). DBF carries no primary key in the file
itself (`.cdx`/`.mdx` index files, when present, are not read) — no column is ever guessed as PK.

## Real-Server Validated (real execution against a live instance, NOT yet commercial or full data migration)

This target has a real execution module that connects to a live instance, applies real schema
(constraints/indexes), loads real data, and validates by count AND content checksum — the same bar
MongoDB (in Commercial Targets above) already cleared, and explicitly the exact criterion this
project's own capability-registry docstring names as what separates `PARTIAL` from
`REWRITE_SUPPORTED`. Unlike MongoDB, this is NOT (yet) declared commercial/sellable — that is a
separate product decision this document doesn't make on its own — and unlike DuckDB/Snowflake
above, it does not support migrating into an arbitrary non-temporary target (safety-gated by
design, mirroring MongoDB's own `is_safe_simulation_uri` model, not a technical gap).

| Target | Model | Parser | Renderer | Live driver + validation | Schema/data migration | Production apply |
|---|---|---|---|---|---|---|
| Neo4j | graph | partial (Cypher) | yes | yes, via `automation/neo4j_execution.py` | no (safety-gated, see above) | no |
| OpenSearch | search | partial | yes | yes, via `automation/opensearch_execution.py` | no (safety-gated, see above) | no |
| Cassandra | wide_column | partial (CQL) | yes | yes, via `automation/cassandra_execution.py` | no (safety-gated, see above) | no |

Cassandra was validated against Apache Cassandra 3.11.19 specifically — the last release with
official native Windows scripts (`cassandra.bat`); Cassandra 4.0+ dropped Windows support entirely
(Linux/Mac only, per the official download page). ScyllaDB shares the same CQL parser/renderer but
was not validated against a real ScyllaDB server, for the same reason Elasticsearch doesn't inherit
OpenSearch's validation — protocol compatibility claims aren't assumed without testing.

OpenSearch was chosen over Elasticsearch as the real target here specifically because it is
genuinely open source (Apache 2.0) — Elasticsearch's current license (Elastic License/SSPL since
7.11) is not OSI-approved open source. `search_target.py`'s mapping generator is shared by both, so
Elasticsearch benefits from bugs this validation work found and fixed (see below), but only
OpenSearch has been validated against a real running server — recent Elastic clients block
non-Elastic servers (and vice versa) via a compatibility header, so this does not simply transfer.

## Partial Support (real, tested, NOT commercial-ready)

These targets have a genuine parser + renderer (registered the same way as the commercial ones,
via `dbbridge/dialects/`), covered by real unit tests, and `dbbridge translate`/`plan`/`scan`
produce a real schema plan for them — but none have a live-connection driver, real-server
validation, data migration, or production-apply support. Treat these as "schema planning only."

| Target | Model | Parser | Renderer | Live driver | Schema migration | Data migration | Production apply |
|---|---|---|---|---|---|---|---|
| SQL Server (T-SQL) | relational | yes | yes | no | no | no | no |
| Oracle Database | relational | yes | yes | no | no | no | no |
| IBM Db2 (LUW) | relational | yes | yes | no | no | no | no |
| Google BigQuery | relational | yes | yes | no | no | no | no |
| Amazon Redshift | relational | yes | yes | no | no | no | no |
| Cassandra/ScyllaDB | wide_column | partial (CQL) | yes | no | no | no | no |
| JanusGraph | graph | partial (Gremlin) | yes | no | no | no | no |
| Redis | key_value | yes | yes | no | no | no | no |
| DynamoDB | key_value | n/a (no query language) | yes | no | no | no | no |
| Elasticsearch/OpenSearch | search | partial | yes | no | no | no | no |
| CouchDB | document | partial (Mango) | yes | no | no | no | no |
| Firestore | document | partial (structured query) | yes | no | no | no | no |

Real, documented limitations of the underlying databases themselves (not gaps in DBBridge) are
called out in code comments where they apply — e.g. Oracle has no native `TIME` type and no `ON
UPDATE` clause on foreign keys; SQL Server has no `RESTRICT` foreign-key action; Db2's `ON UPDATE`
foreign-key clause only accepts `RESTRICT`/`NO ACTION`; Snowflake/Redshift/BigQuery accept
`PRIMARY KEY`/`FOREIGN KEY`/`UNIQUE` syntax but do not enforce them at the engine level (metadata
only — for Snowflake this is now confirmed empirically against a real account, not just vendor
docs: inserting a duplicate primary key raises no exception at all; `NOT NULL` IS enforced for
real); BigQuery additionally has no `CHECK` constraint and no `CREATE INDEX` (uses `PARTITION
BY`/`CLUSTER BY` instead), and Redshift has no `CHECK` constraint at all in `CREATE TABLE` (uses
`DISTKEY`/`SORTKEY` instead of indexes); DuckDB actually enforces `PRIMARY KEY`/`UNIQUE`/`FOREIGN
KEY` (unlike the three cloud warehouses above) but its `FOREIGN KEY` grammar has no `ON
DELETE`/`ON UPDATE` clause at all, and it has no `SERIAL`/`IDENTITY` keyword (auto-increment
requires an explicit `CREATE SEQUENCE` + `DEFAULT nextval(...)`). These surface as
`RenderFinding`s (never a silent guess) rather than being hidden.

Snowflake's live driver (`snowflake-connector-python`) defaults to `autocommit=True` — unlike
DuckDB, where an uncommitted-transaction mistake fails loudly (`TransactionException`), Snowflake's
`.rollback()` is a **silent no-op** once autocommit has already committed the statement, which is a
more dangerous failure mode. Compatibility Mode disables autocommit once at connect time
(`raw.autocommit(False)`) so `.rollback()` behaves like every other target — verified with a
dedicated test (`test_snowflake_target_rollback_actually_rolls_back`). Snowflake also normalizes
unquoted identifiers to UPPERCASE (its `DictCursor` returns e.g. `NAME`, not `name`) — the shared
`Row` wrapper (`compat/runtime.py`) does case-insensitive column lookup for this reason, mirroring
the real, documented behavior of Python's own `sqlite3.Row`.

Neo4j **Community Edition** (unlike Enterprise) does not support multiple databases per instance —
`CREATE DATABASE` raises `Neo.ClientError.Statement.UnsupportedAdministrationCommand` (confirmed
empirically). `automation/neo4j_execution.py` therefore isolates each real-server run with a
per-execution marker property instead of dropping a temporary database like MongoDB does, and drops
exactly the constraints/nodes that execution created. Node/relationship property values are also
more restricted than a document store's: Neo4j only accepts primitive types or arrays of primitives
(confirmed empirically: `Property values can only be of primitive types or arrays thereof`), so a
nested dict value is serialized to a JSON string rather than silently dropped, and `Decimal` has no
native representation at all (`ValueError: Values of type <class 'decimal.Decimal'> are not
supported`) and is converted to `float` with an explicit, documented precision-loss warning.

Building `automation/opensearch_execution.py` surfaced a **real, pre-existing bug in
`search_target.py`** that had gone unnoticed since no test previously applied a generated mapping
against a real server: `NUMERIC` columns were mapped to OpenSearch/Elasticsearch's `scaled_float`
type without the `scaling_factor` parameter, which that type requires — index creation failed
outright (`mapper_parsing_exception: Field [scaling_factor] is required`) the first time it was
actually attempted. Fixed by deriving `scaling_factor` from the source `NUMERIC(p, s)`'s real
`scale` (now threaded through `automation/blueprint.py`'s field-dict construction, previously
dropped entirely), defaulting to 2 decimal places with an explicit warning when scale isn't
declared. OpenSearch itself is far more permissive than Neo4j at the value-type level — `Decimal`,
`datetime`, and nested dicts are all accepted natively over JSON — but `Decimal` is still silently
downgraded to `float` by the JSON serializer regardless, so it's coerced explicitly here too with
the same documented precision-loss warning, for the same transparency reason as Neo4j.

Cassandra 4.0+ **dropped official Windows support entirely** (Linux/Mac only, per the official
download page — no `.bat` scripts). `automation/cassandra_execution.py` was validated against
Apache Cassandra 3.11.19, the last release with a working `cassandra.bat`. Getting a real instance
running on Windows surfaced its own environment issues, unrelated to DBBridge: 3.11.19's bundled
JVM options (`UseParNewGC`, removed in Java 9+) require JDK 8 specifically (JDK 21, already used
for Neo4j/OpenSearch, fails immediately with `Unrecognized VM option`), and Cassandra's bundled
SIGAR native library (for system-metric reporting) crashes the JVM outright on this machine
(`EXCEPTION_ACCESS_VIOLATION` in `sigar-amd64-winnt.dll`) — worked around by removing the native
`sigar-bin` library (SIGAR is optional instrumentation, not core functionality; Cassandra starts
cleanly without it, just with `NoClassDefFoundError` logged and caught internally instead of
crashing). Separately, the official Python driver (`cassandra-driver`) fails to import at all on
Python 3.12+ (its default connection-class auto-detection only tries `gevent`, `eventlet`, `libev`,
and `asyncore` — the last of which was removed from the stdlib in 3.12 — with no built-in fallback
to `asyncio`); worked around with the `pyasyncore` backport package. None of this affects the
DBBridge code itself — it's Windows/Python-version environment friction specific to a fairly old
(2019-era) driver and server release, documented here for anyone reproducing this locally.

Cassandra itself is the most type-permissive AND most precise of the four real targets validated
this round: `decimal`, `blob`, and `timestamp` are all native, exact CQL types — no float/JSON
coercion needed for any of them (confirmed empirically), unlike Neo4j/OpenSearch's `Decimal`→`float`
downgrade. The one real behavioral difference worth calling out: Cassandra's `INSERT` is an
**upsert** — a duplicate primary key never raises an exception, it silently overwrites the existing
row (confirmed empirically: row count stays the same, last write wins). This is standard, documented
Cassandra behavior, not a DBBridge gap — there is deliberately no "unique violation" test for
Cassandra, since claiming one would invent a guarantee the database doesn't provide.

Same discipline applies to the NoSQL/graph/key-value targets: Snowflake/Redshift/BigQuery-style
"declared but not enforced" constraints have a real parallel here too — CouchDB has no uniqueness
enforcement on any field except its own `_id`, and Firestore is schemaless by design (Security Rules
control access, not schema/type validation). DynamoDB has no query language to parse at all (its
"schema" is its access-pattern-driven table design — partition/sort key + secondary indexes — so its
renderer works directly from the source schema with no dedicated parser, the same situation Redis is
already in). JanusGraph's real schema management API (property keys/vertex labels/edge
labels/composite index) is structurally nothing like Neo4j's Cypher `CREATE CONSTRAINT`, so it has
its own dedicated renderer; its "mixed index" (text/range/geospatial) requires an external indexing
backend (Elasticsearch/Solr/Lucene) not configured by default, so the renderer only ever emits
composite (exact-match) indexes. Firestore's real modeling risk is the composite index requirement:
any multi-field filter/sort combination that isn't backed by an explicit composite index fails
outright at query time, not just slowly — a fact this project's Firestore support verifies query
shapes against, never guesses.

## What Is Sellable Now

- SQLite <-> PostgreSQL <-> MySQL: schema planning, schema apply, data copy/validation,
  scanner/codemod, rollback and Compatibility Mode (`from dbbridge import connect`) — the same
  application code runs against any of the three, including error handling (see below).
- MongoDB: semantic blueprint, materialized collection/index/validator plan, in-memory simulation
  and real temporary-database simulation via PyMongo. Production apply remains blocked.

## Error Translation (all four targets)

Compatibility Mode already translated query SYNTAX across dialects (`?` vs `%s`,
`last_insert_rowid()` vs `lastval()`). It now also translates the native EXCEPTION each driver
raises into one canonical hierarchy (`dbbridge.errors`), so application code that catches
`UniqueViolationError`/`ForeignKeyViolationError`/`DeadlockError`/etc. keeps working unchanged when
the target is swapped — no transition, no broken `except` clauses:

```python
from dbbridge import connect
from dbbridge.errors import UniqueViolationError

db = connect(source_dialect="sqlite", target_dialect="postgres", dsn="host=... dbname=...")
try:
    db.execute("INSERT INTO users(email) VALUES (?)", (email,))
except UniqueViolationError:
    ...  # same code path regardless of whether target is sqlite, postgres, mysql or mongodb
```

The original native exception is always preserved (`err.original`, and via `raise ... from`), for
callers who need driver-specific detail. Unrecognized native exceptions never get guessed into a
specific category — they surface as `UnknownDatabaseError` (same "never invent a dangerous
translation" principle as the rest of the IR). Full per-dialect mapping table:
[docs/guide.md](guide.md#error-translation).

## Safety Policy

- Anything outside SQLite, PostgreSQL, MySQL and MongoDB is roadmap, not product surface.
- NoSQL production apply is blocked until the target-specific adapter has simulation, validation
  and rollback semantics.
- AI suggestions can enrich a migration plan, but deterministic gates decide whether a migration is
  ready.
