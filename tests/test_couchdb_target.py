"""Testes do renderer real de CouchDB (indices Mango + esqueleto validate_doc_update) — mirror do
estilo de `TestKeyValueTarget` em `tests/test_nosql_target_renderers.py`: `UniversalBlueprint` real
via `plan_schema_transition(sql, "sqlite", target, target_model).blueprint`, alimentado no renderer.
"""

from dbbridge import dialects  # noqa: F401
from dbbridge.automation.couchdb_target import render_couchdb_schema
from dbbridge.automation.planner import plan_schema_transition


def _blueprint_for(sql, target="couchdb", model="document"):
    return plan_schema_transition(sql, "sqlite", target, target_model=model).blueprint


class TestCouchDBMangoIndexes:
    def test_primary_key_generates_mango_index(self):
        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")
        r = render_couchdb_schema(bp)
        idx = next(i for i in r.indexes if i.entity == "users" and i.fields == ["id"])
        assert idx.ddoc == "_design/idx_users_id"
        assert "Chave primaria" in idx.reason

    def test_unique_field_generates_index_but_reason_says_not_a_real_constraint(self):
        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT UNIQUE)")
        r = render_couchdb_schema(bp)
        idx = next(i for i in r.indexes if i.fields == ["email"])
        # CouchDB nao tem uniqueness enforcement nativo pra campo nenhum alem do _id — o renderer
        # NUNCA deve alegar que o indice Mango gerado "garante" unicidade.
        assert "NAO reproduz a constraint UNIQUE" in idx.reason
        assert "_id" in idx.reason

    def test_foreign_key_generates_index_with_no_native_join_reason(self):
        sql = (
            "CREATE TABLE sites(id INTEGER PRIMARY KEY); "
            "CREATE TABLE users(id INTEGER PRIMARY KEY, site_id INTEGER, FOREIGN KEY(site_id) REFERENCES sites(id))"
        )
        bp = _blueprint_for(sql)
        r = render_couchdb_schema(bp)
        idx = next(i for i in r.indexes if i.entity == "users" and i.fields == ["site_id"])
        assert "JOIN" in idx.reason

    def test_explicit_source_index_replicated_in_same_field_order(self):
        sql = "CREATE TABLE events(id INTEGER PRIMARY KEY, site_id INTEGER, created_at TEXT); CREATE INDEX idx_site_created ON events(site_id, created_at)"
        bp = _blueprint_for(sql)
        r = render_couchdb_schema(bp)
        idx = next(i for i in r.indexes if i.fields == ["site_id", "created_at"])
        assert "mesma ordem" in idx.reason

    def test_entity_without_any_signal_gets_no_index_but_no_block_either(self):
        bp = _blueprint_for("CREATE TABLE widgets(note TEXT)")
        r = render_couchdb_schema(bp)
        assert not any(i.entity == "widgets" for i in r.indexes)
        assert any("widgets" in w and "sem" in w.lower() for w in r.warnings)
        # Diferente de Cassandra (wide_column_target bloqueia tabela sem PK): CouchDB nao tem
        # nenhum requisito estrutural equivalente — a entidade ainda gera um validate_doc_update.
        assert any(v.entity == "widgets" for v in r.validations)

    def test_no_duplicate_index_when_pk_also_explicitly_indexed(self):
        sql = "CREATE TABLE t(id INTEGER PRIMARY KEY); CREATE INDEX idx_id ON t(id)"
        bp = _blueprint_for(sql)
        r = render_couchdb_schema(bp)
        matching = [i for i in r.indexes if i.entity == "t" and i.fields == ["id"]]
        assert len(matching) == 1


class TestCouchDBValidateDocUpdate:
    def test_not_null_field_becomes_required_field_check(self):
        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        r = render_couchdb_schema(bp)
        v = next(v for v in r.validations if v.entity == "users")
        assert "name" in v.required_fields
        assert "campo obrigatorio ausente: 'name'" in v.javascript
        assert "typeof newDoc.name !== 'string'" in v.javascript

    def test_nullable_field_is_not_required(self):
        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY, nickname TEXT)")
        r = render_couchdb_schema(bp)
        v = next(v for v in r.validations if v.entity == "users")
        assert "nickname" not in v.required_fields

    def test_validate_doc_update_is_real_javascript_skeleton(self):
        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY, age INTEGER NOT NULL)")
        r = render_couchdb_schema(bp)
        v = next(v for v in r.validations if v.entity == "users")
        assert v.javascript.startswith("function (newDoc, oldDoc, userCtx, secObj) {")
        assert v.design_document == "_design/validate_users"
        assert "typeof newDoc.age !== 'number'" in v.javascript

    def test_unmapped_column_type_never_invents_type_check(self):
        bp = _blueprint_for("CREATE TABLE files(id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
        r = render_couchdb_schema(bp)
        v = next(v for v in r.validations if v.entity == "files")
        assert "payload" in v.required_fields
        assert "campo obrigatorio ausente: 'payload'" in v.javascript
        # tipo 'binary' nao tem checagem 'typeof' conhecida — nunca inventamos uma.
        assert "typeof newDoc.payload" not in v.javascript
        assert any("binary" in w and "files" in w for w in r.warnings)


class TestCouchDBOutputDiscipline:
    def test_output_is_always_manual_review_never_final(self):
        bp = _blueprint_for("CREATE TABLE t(id INTEGER PRIMARY KEY)")
        r = render_couchdb_schema(bp)
        assert any("manual_review" in w for w in r.warnings)

    def test_output_warns_about_collection_modeling_ambiguity(self):
        bp = _blueprint_for("CREATE TABLE t(id INTEGER PRIMARY KEY)")
        r = render_couchdb_schema(bp)
        assert any("discriminador" in w or "database CouchDB por entidade" in w for w in r.warnings)

    def test_to_dict_serializes_cleanly(self):
        import json

        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE)")
        r = render_couchdb_schema(bp)
        assert json.dumps(r.to_dict())
