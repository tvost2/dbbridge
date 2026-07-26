"""Fixtures compartilhadas. Testes puros (IR, sql_lex, dialetos, scanner, codemod) não precisam de
banco nenhum. Testes de integração (compat/runtime, migration) usam `pg_conn`/`sqlite_conn` —
pulados graciosamente se Postgres não estiver acessível."""

import os

import pytest


def _pg_dsn() -> str:
    dsn = os.environ.get("DBBRIDGE_TEST_DSN")
    if dsn:
        return dsn
    password = os.environ.get("DBBRIDGE_TEST_PASSWORD", "")
    pw_part = f" password={password}" if password else ""
    return f"host=localhost dbname=dbbridge_test user=site_factory_app{pw_part}"


@pytest.fixture()
def pg_dsn():
    return _pg_dsn()


@pytest.fixture()
def pg_raw_conn():
    """Conexão psycopg CRUA (não wrapper compat) — usada quando o teste precisa limpar tabelas
    antes de rodar, ou testar o compat.runtime.connect() de fora."""
    try:
        import psycopg
    except ImportError:
        pytest.skip("psycopg não instalado")
    try:
        # `connect_timeout` explicito -- sem isso, psycopg nao tem timeout default nenhum e uma
        # tentativa contra um Postgres desligado/inacessivel pode travar por VARIOS MINUTOS (timeout
        # TCP do proprio SO) em vez de falhar rapido e pular graciosamente, como os outros fixtures
        # de banco (MySQL/Snowflake) ja fazem. Achado de verdade rodando a suite num ambiente onde o
        # servico do Postgres estava parado.
        conn = psycopg.connect(_pg_dsn(), connect_timeout=5)
    except Exception as e:
        pytest.skip(f"Postgres não acessível: {e}")
        return
    tables = [
        r[0]
        for r in conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public'").fetchall()
    ]
    for t in tables:
        conn.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture()
def sqlite_path(tmp_path):
    return str(tmp_path / "test.db")


def _redis_uri() -> str:
    # DB numerado 15 (não o 0 default) de propósito: isola de qualquer dado real que já exista no
    # Redis de desenvolvimento — permite `FLUSHDB` seguro na limpeza (só esvazia o DB 15, nunca o
    # 0) em vez de rastrear/filtrar chave por chave, e evita qualquer colisão entre o prefixo de
    # tabela usado nos testes (ex: "user:1") e um prefixo reservado de teste.
    return os.environ.get("DBBRIDGE_TEST_REDIS_URI", "redis://localhost:6379/15")


@pytest.fixture()
def redis_client():
    """Cliente `redis.Redis` cru contra um Redis de verdade, conectado a um DB NUMERADO isolado
    (15 por padrão, não o 0 default) — pulado graciosamente se o pacote `redis` não estiver
    instalado ou nenhum Redis estiver acessível (mesmo padrão de `mysql_raw_conn`/
    `snowflake_raw_conn`). Limpeza faz `FLUSHDB` (seguro aqui porque é um DB numerado dedicado a
    teste, nunca o DB 0 onde dado real de desenvolvimento poderia estar)."""
    try:
        import redis
    except ImportError:
        pytest.skip("redis não instalado (extra opcional dbbridgekit[redis])")
    try:
        client = redis.Redis.from_url(_redis_uri(), decode_responses=True, socket_connect_timeout=2)
        client.ping()
    except Exception as e:
        pytest.skip(f"Redis não acessível: {e}")
        return
    client.flushdb()
    yield client
    client.flushdb()
    client.close()


@pytest.fixture()
def redis_uri() -> str:
    return _redis_uri()


def _mysql_dsn() -> str:
    dsn = os.environ.get("DBBRIDGE_TEST_MYSQL_DSN")
    if dsn:
        return dsn
    password = os.environ.get("DBBRIDGE_TEST_MYSQL_PASSWORD", "")
    pw_part = f" password={password}" if password else ""
    return f"host=localhost dbname=dbbridge_test user=root{pw_part} port=3306"


@pytest.fixture()
def mysql_dsn():
    return _mysql_dsn()


@pytest.fixture()
def mysql_raw_conn():
    """Conexão PyMySQL crua — mesmo papel de `pg_raw_conn`, pulado graciosamente se PyMySQL não
    estiver instalado ou MySQL não estiver acessível (nenhum dos dois é esperado neste ambiente de
    desenvolvimento; existe pra rodar de verdade em CI/máquina com MySQL disponível)."""
    try:
        import pymysql
    except ImportError:
        pytest.skip("pymysql não instalado (extra opcional dbbridgekit[mysql])")
    from dbbridge.compat.runtime import _parse_mysql_dsn

    try:
        conn = pymysql.connect(**_parse_mysql_dsn(_mysql_dsn()))
    except Exception as e:
        pytest.skip(f"MySQL não acessível: {e}")
        return
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES")
        tables = [row[0] for row in cur.fetchall()]
        for t in tables:
            cur.execute(f"DROP TABLE IF EXISTS `{t}`")
    conn.commit()
    yield conn
    conn.close()


def _snowflake_dsn() -> str:
    # Nunca lido de um valor hard-coded -- só de variáveis de ambiente reais (credenciais de conta
    # de nuvem de verdade, nunca commitadas em lugar nenhum). `account` é obrigatório pro Snowflake
    # (não tem host/porta como os outros dialetos) -- ver
    # docs.snowflake.com/en/user-guide/admin-account-identifier.
    dsn = os.environ.get("DBBRIDGE_TEST_SNOWFLAKE_DSN")
    if dsn:
        return dsn
    account = os.environ.get("DBBRIDGE_TEST_SNOWFLAKE_ACCOUNT", "")
    user = os.environ.get("DBBRIDGE_TEST_SNOWFLAKE_USER", "")
    password = os.environ.get("DBBRIDGE_TEST_SNOWFLAKE_PASSWORD", "")
    database = os.environ.get("DBBRIDGE_TEST_SNOWFLAKE_DATABASE", "DBBRIDGE_TEST")
    schema = os.environ.get("DBBRIDGE_TEST_SNOWFLAKE_SCHEMA", "PUBLIC")
    return f"account={account} user={user} password={password} database={database} schema={schema}"


@pytest.fixture()
def snowflake_dsn():
    return _snowflake_dsn()


@pytest.fixture()
def snowflake_raw_conn():
    """Conexão snowflake-connector-python CRUA — mesmo papel de `pg_raw_conn`/`mysql_raw_conn`,
    pulado graciosamente se o driver não estiver instalado ou a conta não estiver acessível
    (credenciais reais de conta de nuvem, não esperadas em toda máquina/CI)."""
    try:
        import snowflake.connector
    except ImportError:
        pytest.skip("snowflake-connector-python não instalado (extra opcional dbbridgekit[snowflake])")
    from dbbridge.compat.runtime import _parse_snowflake_dsn

    dsn = _snowflake_dsn()
    if not dsn.split("account=", 1)[1].split()[0]:
        pytest.skip("DBBRIDGE_TEST_SNOWFLAKE_ACCOUNT/DSN não configurada neste ambiente")
    try:
        conn = snowflake.connector.connect(**_parse_snowflake_dsn(dsn), login_timeout=15)
        conn.autocommit(False)
    except Exception as e:
        pytest.skip(f"Snowflake não acessível: {e}")
        return
    cur = conn.cursor()
    cur.execute("SHOW TABLES")
    tables = [row[1] for row in cur.fetchall()]
    for t in tables:
        cur.execute(f"DROP TABLE IF EXISTS {t}")
    conn.commit()
    yield conn
    conn.close()


def _neo4j_uri() -> str:
    return os.environ.get("DBBRIDGE_TEST_NEO4J_URI", "bolt://localhost:7687")


def _neo4j_auth() -> tuple[str, str]:
    user = os.environ.get("DBBRIDGE_TEST_NEO4J_USER", "neo4j")
    # Senha de dev LOCAL fixa (convenção já usada por `_pg_dsn`/`_mysql_dsn` neste arquivo pra
    # usuário/banco de teste local) — nunca uma credencial de conta de nuvem real.
    password = os.environ.get("DBBRIDGE_TEST_NEO4J_PASSWORD", "dbbridge_dev_local")
    return user, password


@pytest.fixture()
def neo4j_uri():
    return _neo4j_uri()


@pytest.fixture()
def neo4j_auth():
    return _neo4j_auth()


@pytest.fixture()
def neo4j_raw_driver():
    """Driver `neo4j` oficial CRU — mesmo papel de `pg_raw_conn`/`mysql_raw_conn`/
    `snowflake_raw_conn`, pulado graciosamente se o driver não estiver instalado ou o servidor não
    estiver acessível. Neo4j COMMUNITY EDITION não suporta múltiplos bancos por instância (ver
    `automation/neo4j_execution.py`), então a limpeza aqui é uma varredura ampla de qualquer nó/
    constraint remanescente de uma execução anterior, não um "drop database" cirúrgico."""
    try:
        import neo4j
    except ImportError:
        pytest.skip("neo4j não instalado (extra opcional dbbridgekit[neo4j])")
    try:
        driver = neo4j.GraphDatabase.driver(_neo4j_uri(), auth=_neo4j_auth())
        driver.verify_connectivity()
    except Exception as e:
        pytest.skip(f"Neo4j não acessível: {e}")
        return
    with driver.session(database="neo4j") as session:
        session.run("MATCH (n) DETACH DELETE n").consume()
        for record in list(session.run("SHOW CONSTRAINTS YIELD name")):
            session.run(f"DROP CONSTRAINT `{record['name']}` IF EXISTS").consume()
    yield driver
    driver.close()


def _opensearch_hosts() -> list[dict]:
    host = os.environ.get("DBBRIDGE_TEST_OPENSEARCH_HOST", "localhost")
    port = int(os.environ.get("DBBRIDGE_TEST_OPENSEARCH_PORT", "9200"))
    return [{"host": host, "port": port}]


def _opensearch_auth() -> tuple[str, str]:
    user = os.environ.get("DBBRIDGE_TEST_OPENSEARCH_USER", "admin")
    # Senha de dev LOCAL fixa (mesma convenção do neo4j_auth acima) — nunca uma credencial real.
    # OpenSearch exige política de senha forte (maiúscula/minúscula/dígito/especial), diferente
    # do Neo4j — por isso o valor aqui é mais complexo que "dbbridge_dev_local".
    password = os.environ.get("DBBRIDGE_TEST_OPENSEARCH_PASSWORD", "Dbbridge_2026_Local!")
    return user, password


@pytest.fixture()
def opensearch_hosts():
    return _opensearch_hosts()


@pytest.fixture()
def opensearch_auth():
    return _opensearch_auth()


@pytest.fixture()
def opensearch_raw_client():
    """Cliente `opensearch-py` oficial CRU — mesmo papel de `neo4j_raw_driver`, pulado
    graciosamente se o cliente não estiver instalado ou o servidor não estiver acessível. Limpeza
    é apagar qualquer índice `dbbridge_sim_*` remanescente de uma execução anterior (mesmo prefixo
    usado por `automation/opensearch_execution.py`)."""
    try:
        import opensearchpy
    except ImportError:
        pytest.skip("opensearch-py não instalado (extra opcional dbbridgekit[opensearch])")
    try:
        client = opensearchpy.OpenSearch(
            hosts=_opensearch_hosts(),
            http_auth=_opensearch_auth(),
            use_ssl=True,
            verify_certs=False,
            ssl_show_warn=False,
        )
        client.info()
    except Exception as e:
        pytest.skip(f"OpenSearch não acessível: {e}")
        return
    client.indices.delete(index="dbbridge_sim_*", ignore=[404])
    yield client
    client.indices.delete(index="dbbridge_sim_*", ignore=[404])
    client.close()


def _cassandra_contact_points() -> list[str]:
    points = os.environ.get("DBBRIDGE_TEST_CASSANDRA_CONTACT_POINTS", "127.0.0.1")
    return [p.strip() for p in points.split(",") if p.strip()]


def _cassandra_port() -> int:
    return int(os.environ.get("DBBRIDGE_TEST_CASSANDRA_PORT", "9042"))


@pytest.fixture()
def cassandra_contact_points():
    return _cassandra_contact_points()


@pytest.fixture()
def cassandra_port():
    return _cassandra_port()


@pytest.fixture()
def cassandra_raw_session():
    """Sessão `cassandra-driver` oficial CRUA — mesmo papel de `opensearch_raw_client`, pulada
    graciosamente se o driver não estiver instalado ou o servidor não estiver acessível. Este
    ambiente de desenvolvimento está sob carga real (vários servidores de banco reais rodando ao
    mesmo tempo), por isso um `connect_timeout`/`default_timeout` mais generoso que o padrão do
    driver (~10s) evita falso-timeout em operação que teve sucesso no servidor. Limpeza é apagar
    qualquer keyspace `dbbridge_sim_*` remanescente de uma execução anterior (mesmo prefixo usado
    por `automation/cassandra_execution.py`)."""
    try:
        from cassandra.cluster import Cluster
    except ImportError:
        pytest.skip("cassandra-driver não instalado (extra opcional dbbridgekit[cassandra])")
    try:
        cluster = Cluster(_cassandra_contact_points(), port=_cassandra_port(), connect_timeout=20)
        session = cluster.connect()
        session.default_timeout = 20
    except Exception as e:
        pytest.skip(f"Cassandra não acessível: {e}")
        return
    rows = session.execute("SELECT keyspace_name FROM system_schema.keyspaces")
    for row in rows:
        if row.keyspace_name.startswith("dbbridge_sim_"):
            session.execute(f"DROP KEYSPACE {row.keyspace_name}")
    yield session
    cluster.shutdown()


def _duckdb_path(tmp_path) -> str:
    return str(tmp_path / "test.duckdb")


@pytest.fixture()
def duckdb_path(tmp_path):
    """Caminho para um arquivo DuckDB temporário — DuckDB é um banco em arquivo (embedded), não
    precisa de servidor rodando. Usado nos testes de compat/eject que precisam de um destino real."""
    return _duckdb_path(tmp_path)
