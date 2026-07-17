"""Geradores de estilo native-driver pros 3 bancos relacionais com rewrite real (ver
`capabilities.py`: sqlite/postgres/mysql sao `fully_supported`)."""

from __future__ import annotations

from .base import TargetStyleGenerator, register_target_style


class SqliteTargetStyle(TargetStyleGenerator):
    database = "sqlite"

    def native_import(self, language: str) -> str | None:
        if language == "python":
            return None  # sqlite3 e stdlib — sem import extra necessario alem do proprio 'import sqlite3'.
        if language in ("javascript", "typescript"):
            return "const sqlite3 = require('better-sqlite3');"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra sqlite.")

    def native_connect_expression(self, language: str, dsn_expr_text: str) -> str:
        if language == "python":
            return f"sqlite3.connect({dsn_expr_text})"
        if language in ("javascript", "typescript"):
            return f"new sqlite3({dsn_expr_text})"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra sqlite.")


class PostgresTargetStyle(TargetStyleGenerator):
    database = "postgres"

    def native_import(self, language: str) -> str | None:
        if language == "python":
            return "import psycopg"
        if language in ("javascript", "typescript"):
            return "const { Pool } = require('pg');"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra postgres.")

    def native_connect_expression(self, language: str, dsn_expr_text: str) -> str:
        if language == "python":
            return f"psycopg.connect({dsn_expr_text})"
        if language in ("javascript", "typescript"):
            return f"new Pool({{ connectionString: {dsn_expr_text} }})"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra postgres.")


class MysqlTargetStyle(TargetStyleGenerator):
    database = "mysql"

    def native_import(self, language: str) -> str | None:
        if language == "python":
            return "import pymysql"
        if language in ("javascript", "typescript"):
            return "const mysql = require('mysql2/promise');"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra mysql.")

    def native_connect_expression(self, language: str, dsn_expr_text: str) -> str:
        if language == "python":
            # PyMySQL espera kwargs (host/user/password/database/port), nao um DSN estilo libpq —
            # a expressao abaixo e uma conversao inline SEM depender de nenhum helper externo (nada
            # de dbbridge sobra no projeto), espelhando `compat.runtime._parse_mysql_dsn` (mesmo
            # mapeamento dbname->database e conversao de `port` pra int — PyMySQL exige int em
            # `port`, uma string ali levanta TypeError na hora de abrir o socket; bug real corrigido
            # aqui, ver tests/test_eject_e2e.py::test_apply_rewrites_code_for_mysql_target_with_int_port).
            # Ainda e melhor-esforco pra chave/valor com espaco ou '=' embutido (formato DSN
            # convencionado no projeto inteiro, mesmo limite ja aceito pro parser real).
            return (
                "pymysql.connect(**{('database' if k == 'dbname' else k): (int(v) if k == 'port' else v) "
                f"for k, v in (kv.split('=', 1) for kv in ({dsn_expr_text}).split())}})"
            )
        if language in ("javascript", "typescript"):
            return f"await mysql.createConnection({dsn_expr_text})"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra mysql.")


register_target_style(SqliteTargetStyle())
register_target_style(PostgresTargetStyle())
register_target_style(MysqlTargetStyle())
