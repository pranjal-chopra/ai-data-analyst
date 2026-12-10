import numpy as np
import pandas as pd

from app.analysis.anomaly import detect_anomalies
from app.analysis.quality import quality_report


def frame():
    rng = np.random.default_rng(0)
    df = pd.DataFrame({"order_id": range(100), "revenue": rng.normal(100, 10, 100).round(2), "region": ["A", "B"] * 50})
    df.loc[10, "revenue"] = 5000.0
    df.loc[20, "revenue"] = -400.0
    return df


def test_flags_extremes_with_explanations():
    report = detect_anomalies(frame(), "sales")
    assert report["columns_checked"] == ["revenue"]  # id column skipped
    finding = report["findings"][0]
    assert finding["flagged"] == 2
    rows = {e["row"] for e in finding["examples"]}
    assert rows == {11, 21}
    assert "fence" in finding["examples"][0]["reason"]


def test_clean_data_has_no_findings():
    df = pd.DataFrame({"x": np.linspace(1, 10, 50)})
    assert detect_anomalies(df)["total_flagged"] == 0


def test_quality_report_finds_issues():
    df = pd.DataFrame({"quantity": [1, 2, -3, 4], "city": ["a", "A ", None, "b"]})
    df = pd.concat([df, df.iloc[[0]]])
    kinds = {i["type"] for i in quality_report(df)["issues"]}
    assert {"duplicate_rows", "missing_values", "negative_values", "inconsistent_text"} <= kinds


def test_skewed_column_does_not_flood_with_false_positives():
    rng = np.random.default_rng(1)
    values = np.exp(rng.normal(5, 1.0, 500))  # naturally right-skewed, like revenue
    df = pd.DataFrame({"amount": values})
    df.loc[0, "amount"] = 5_000_000.0
    report = detect_anomalies(df)
    finding = report["findings"][0]
    assert finding["scale"] == "log"
    assert finding["flagged"] <= 3
    assert finding["examples"][0]["row"] == 1
