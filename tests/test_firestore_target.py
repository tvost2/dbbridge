"""Testes do renderer real de modelagem Firestore (`automation/firestore_target.py`) -- mirror do
estilo de `TestKeyValueTarget` em `tests/test_nosql_target_renderers.py`: `UniversalBlueprint` real
via `plan_schema_transition(sql, "sqlite", target, target_model).blueprint`, alimentado no renderer.
Cobre sugestao de indice composto (a partir de indice multi-coluna real da origem), a nota
collection vs subcollection por foreign key, e a disciplina de nunca aplicar nada automaticamente.
"""

import json

from dbbridge import dialects  # noqa: F401
from dbbridge.automation.firestore_target import render_firestore_schema
from dbbridge.automation.planner import plan_schema_transition


def _blueprint_for(sql, target="firestore", model="document"):
    return plan_schema_transition(sql, "sqlite", target, target_model=model).blueprint


class TestCollections:
    def test_generates_one_collection_per_entity(self):
        sql = "CREATE TABLE users(id INTEGER PRIMARY KEY); CREATE TABLE orders(id INTEGER PRIMARY KEY)"
        bp = _blueprint_for(sql)
        r = render_firestore_schema(bp)
        assert set(r.collections) == {"users", "orders"}

    def test_entity_without_any_signal_still_becomes_a_plain_collection(self):
        bp = _blueprint_for("CREATE TABLE widgets(note TEXT)")
        r = render_firestore_schema(bp)
        assert "widgets" in r.collections

    def test_blueprint_without_entities_warns(self):
        # Schema vazio (sem CREATE TABLE) -- nao deve gerar excecao, so um aviso claro.
        bp = _blueprint_for("SELECT 1")
        r = render_firestore_schema(bp)
        assert r.collections == []
        assert any("sem entidades" in w for w in r.warnings)


class TestUniqueConstraintHonesty:
    def test_unique_non_primary_key_field_flags_no_native_unique_constraint(self):
        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT UNIQUE)")
        r = render_firestore_schema(bp)
        assert any("users.email" in w and "nao tem constraint de unicidade nativa" in w for w in r.warnings)

    def test_primary_key_alone_does_not_trigger_unique_warning(self):
        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")
        r = render_firestore_schema(bp)
        assert not any("nao tem constraint de unicidade nativa" in w for w in r.warnings)


class TestCompositeIndexSuggestions:
    def test_multi_column_index_generates_composite_index_suggestion(self):
        sql = (
            "CREATE TABLE events(id INTEGER PRIMARY KEY, site_id INTEGER, created_at TEXT); "
            "CREATE INDEX idx_site_created ON events(site_id, created_at)"
        )
        bp = _blueprint_for(sql)
        r = render_firestore_schema(bp)
        suggestion = next(s for s in r.composite_index_suggestions if s.collection == "events")
        assert suggestion.fields == ["site_id", "created_at"]
        assert "indice composto" in suggestion.reason

    def test_single_column_index_does_not_generate_composite_suggestion(self):
        sql = "CREATE TABLE events(id INTEGER PRIMARY KEY, site_id INTEGER); CREATE INDEX idx_site ON events(site_id)"
        bp = _blueprint_for(sql)
        r = render_firestore_schema(bp)
        assert not any(s.collection == "events" for s in r.composite_index_suggestions)

    def test_no_multi_column_index_in_source_produces_no_suggestion_but_warns(self):
        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")
        r = render_firestore_schema(bp)
        assert r.composite_index_suggestions == []
        assert any("Nenhum indice/constraint multi-coluna" in w for w in r.warnings)

    def test_composite_index_reason_flags_storage_cost_and_field_order_caveat(self):
        sql = (
            "CREATE TABLE t(id INTEGER PRIMARY KEY, a INTEGER, b INTEGER); "
            "CREATE UNIQUE INDEX idx_ab ON t(a, b)"
        )
        bp = _blueprint_for(sql)
        r = render_firestore_schema(bp)
        suggestion = next(s for s in r.composite_index_suggestions if s.collection == "t")
        assert "custo real de armazenamento" in suggestion.reason
        assert "ponto de partida" in suggestion.reason


class TestRelationshipModeling:
    def test_single_parent_foreign_key_suggests_subcollection(self):
        sql = (
            "CREATE TABLE sites(id INTEGER PRIMARY KEY); "
            "CREATE TABLE pages(id INTEGER PRIMARY KEY, site_id INTEGER, FOREIGN KEY(site_id) REFERENCES sites(id))"
        )
        bp = _blueprint_for(sql)
        r = render_firestore_schema(bp)
        note = next(n for n in r.relationship_notes if n.child_collection == "pages")
        assert note.strategy == "subcollection"
        assert note.parent_collection == "sites"
        assert "sites/{id}/pages" in note.reason

    def test_child_referencing_two_distinct_parents_suggests_root_level_reference(self):
        # Tabela de juncao classica muitos-para-muitos: aponta pra DUAS tabelas-pai distintas.
        sql = (
            "CREATE TABLE students(id INTEGER PRIMARY KEY); "
            "CREATE TABLE courses(id INTEGER PRIMARY KEY); "
            "CREATE TABLE enrollments("
            "id INTEGER PRIMARY KEY, student_id INTEGER, course_id INTEGER, "
            "FOREIGN KEY(student_id) REFERENCES students(id), "
            "FOREIGN KEY(course_id) REFERENCES courses(id))"
        )
        bp = _blueprint_for(sql)
        r = render_firestore_schema(bp)
        notes = [n for n in r.relationship_notes if n.child_collection == "enrollments"]
        assert len(notes) == 2
        assert all(n.strategy == "root_level_reference" for n in notes)
        assert any("muitos-para-muitos" in n.reason for n in notes)

    def test_subcollection_reason_warns_about_no_cascade_delete(self):
        sql = (
            "CREATE TABLE rooms(id INTEGER PRIMARY KEY); "
            "CREATE TABLE messages(id INTEGER PRIMARY KEY, room_id INTEGER, FOREIGN KEY(room_id) REFERENCES rooms(id))"
        )
        bp = _blueprint_for(sql)
        r = render_firestore_schema(bp)
        note = next(n for n in r.relationship_notes if n.child_collection == "messages")
        assert "NAO apaga a subcollection" in note.reason


class TestOutputDiscipline:
    def test_output_is_always_manual_review_never_final(self):
        bp = _blueprint_for("CREATE TABLE t(id INTEGER PRIMARY KEY)")
        r = render_firestore_schema(bp)
        assert any("manual_review" in w for w in r.warnings)

    def test_to_dict_serializes_cleanly(self):
        sql = (
            "CREATE TABLE sites(id INTEGER PRIMARY KEY); "
            "CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT UNIQUE, site_id INTEGER, "
            "FOREIGN KEY(site_id) REFERENCES sites(id)); "
            "CREATE INDEX idx_site_email ON users(site_id, email)"
        )
        bp = _blueprint_for(sql)
        r = render_firestore_schema(bp)
        assert json.dumps(r.to_dict())
