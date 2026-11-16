def test_study_db_built(study_db):
    conn, settings, study = study_db
    assert conn.execute("SELECT count(*) AS n FROM collection_runs WHERE endpoint='forecast'").fetchone()["n"] == 4 * 21
    assert conn.execute("SELECT count(*) AS n FROM later_estimates WHERE source_model='best_match'").fetchone()["n"] >= 4 * 19
