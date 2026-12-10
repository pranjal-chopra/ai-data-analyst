import pytest

from app.analysis.sql_guard import SQLGuardError, validate_select


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM sales",
        "select region, sum(revenue) from sales group by 1;",
        "WITH t AS (SELECT 1 AS a) SELECT * FROM t",
        "SELECT 'drop table x' AS note",
        "SELECT last_update FROM sales -- harmless comment",
        'SELECT "delete" FROM sales',
    ],
)
def test_allows_read_only(sql):
    assert validate_select(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE sales",
        "SELECT 1; DROP TABLE sales",
        "INSERT INTO sales VALUES (1)",
        "SELECT * FROM read_csv('/etc/passwd')",
        "COPY sales TO 'x.csv'",
        "ATTACH 'x.db'",
        "/* sneaky */ DELETE FROM sales",
        "PRAGMA database_list",
        "",
    ],
)
def test_blocks_everything_else(sql):
    with pytest.raises(SQLGuardError):
        validate_select(sql)
