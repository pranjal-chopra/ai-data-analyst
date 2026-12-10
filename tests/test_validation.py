import pytest

from app.data.validation import CSVValidationError, clean_column_names, sanitize_table_name, validate_csv

BIG = 10_000_000


def load(name, text, enc="utf-8"):
    return validate_csv(name, text.encode(enc), BIG, 1_000_000)


def test_valid_csv_and_date_parsing():
    out = load("a.csv", "Order Date,Amount\n2024-01-01,5\n2024-02-01,7\n")
    assert list(out.frame.columns) == ["order_date", "amount"]
    assert str(out.frame["order_date"].dtype).startswith("datetime64")
    assert any("dates" in w for w in out.warnings)


def test_rejects_wrong_extension_empty_and_header_only():
    with pytest.raises(CSVValidationError, match="only .csv"):
        load("a.txt", "x\n1\n")
    with pytest.raises(CSVValidationError, match="empty"):
        load("a.csv", "   \n")
    with pytest.raises(CSVValidationError):
        load("a.csv", "a,b\n")


def test_rejects_oversized_file():
    with pytest.raises(CSVValidationError, match="larger"):
        validate_csv("a.csv", b"a,b\n" + b"1,2\n" * 100, 50, 1000)


def test_latin1_fallback():
    out = load("a.csv", "name,city\nJosé,Zürich\n", enc="latin-1")
    assert out.frame["city"][0] == "Zürich"
    assert any("Latin-1" in w for w in out.warnings)


def test_semicolon_delimiter():
    out = load("a.csv", "a;b\n1;2\n3;4\n")
    assert list(out.frame.columns) == ["a", "b"]


def test_duplicate_and_odd_column_names():
    assert clean_column_names(["Total $", "total $", "", "1st"]) == ["total", "total_2", "col_3", "c_1st"]


def test_table_names_are_unique_and_safe():
    assert sanitize_table_name("My Sales (2024).csv", set()) == "my_sales_2024"
    assert sanitize_table_name("order.csv", set()) == "order_data"
    assert sanitize_table_name("sales.csv", {"sales"}) == "sales_2"
