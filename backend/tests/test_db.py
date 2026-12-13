from sqlalchemy import create_engine, inspect

from app.db import init_db


def test_sqlite_rekeys_legacy_test_results(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    init_db(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE test_results")
        connection.exec_driver_sql("""
            CREATE TABLE test_results (
                id VARCHAR(36) NOT NULL PRIMARY KEY,
                version_id VARCHAR(36) NOT NULL REFERENCES versions(id),
                requirement_id VARCHAR NOT NULL, expected TEXT NOT NULL, observed TEXT NOT NULL,
                status VARCHAR NOT NULL, severity VARCHAR NOT NULL, evidence_ids_json JSON NOT NULL
            )
        """)
        connection.exec_driver_sql("CREATE INDEX ix_test_results_version_id ON test_results (version_id)")
        connection.exec_driver_sql(
            "INSERT INTO test_results VALUES ('c1', 'v1', 'R1', 'e', 'o', 'passed', 'major', '[]')"
        )

    init_db(engine)
    init_db(engine)

    inspector = inspect(engine)
    assert set(inspector.get_pk_constraint("test_results")["constrained_columns"]) == {"id", "version_id"}
    assert "ix_test_results_version_id" in {index["name"] for index in inspector.get_indexes("test_results")}
    assert "test_results_v1" not in inspector.get_table_names()
    with engine.connect() as connection:
        rows = connection.exec_driver_sql("SELECT id, version_id, status FROM test_results").all()
    assert rows == [("c1", "v1", "passed")]
