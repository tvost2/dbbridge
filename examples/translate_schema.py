"""Exemplo: traduzir um schema SQLite pra PostgreSQL via a API Python (sem passar pela CLI).

Rodar: python examples/translate_schema.py
"""

from dbbridge import translate

SQLITE_SCHEMA = """
CREATE TABLE sites(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(160) NOT NULL,
    created_at DATETIME NOT NULL
);
CREATE TABLE leads(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id INTEGER NOT NULL,
    email TEXT NOT NULL,
    price NUMERIC(10,2),
    FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE
);
CREATE INDEX idx_leads_site ON leads(site_id);
"""


def main():
    result = translate(SQLITE_SCHEMA, source_dialect="sqlite", target_dialect="postgres")

    print("--- SQL traduzido (PostgreSQL) ---")
    print(result.sql)

    if result.review_required:
        print("\n--- Precisa de revisão manual ---")
        for f in result.parse_findings:
            print(f"  [parse] {f.statement!r}: {f.reason}")
        for f in result.render_findings:
            print(f"  [render] {f.target}: {f.reason}")
    else:
        print("\nTradução completa, nada precisou de revisão manual.")


if __name__ == "__main__":
    main()
