from decimal import Decimal

import pytest

pytest.importorskip("google.cloud.storage")

from exchange_rates.ingestion.transform import prepare
from exchange_rates.ingestion.snapshots import read_snapshot, save_snapshot


def test_usd_identity_and_exact_decimal(snapshot):
    snapshot["rates"][0]["rate"] = "3.1234567890123456789"
    result = prepare(snapshot)
    values = {key[2]: key[3] for key in result.rates if key[0].isoformat() == "2026-01-02"}
    assert values["USD"] == 1
    assert values["PEN"] == Decimal("3.1234567890123456789")


@pytest.mark.parametrize("value", [0, -1, "NaN", "Infinity", True, "bad"])
def test_rejects_invalid_rates(snapshot, value):
    snapshot["rates"][0]["rate"] = value
    with pytest.raises(ValueError):
        prepare(snapshot)


@pytest.mark.parametrize("field", ["countries", "rates"])
def test_empty_data_cannot_clear_database(snapshot, field):
    snapshot[field] = []
    with pytest.raises(ValueError):
        prepare(snapshot)


def test_invalid_reference_data_fails_whole_snapshot(snapshot):
    snapshot["countries"][0]["population"] = -1
    with pytest.raises(ValueError):
        prepare(snapshot)


def test_conflicting_rates_rejected(snapshot):
    snapshot["rates"].append({**snapshot["rates"][0], "rate": 9})
    with pytest.raises(ValueError):
        prepare(snapshot)


@pytest.mark.parametrize("annotated,expected", [("IMP[G]", "IMP"), ("JEP[G]", "JEP"), ("TVD[G]", "TVD")])
def test_source_currency_footnotes_are_not_currency_aliases(snapshot, annotated, expected):
    snapshot["countries"][0]["currencies"] = [{"code": annotated}]
    result = prepare(snapshot)
    assert ("USA", expected) in result.mappings
    assert ("USA", "GBP") not in result.mappings


def test_extended_asset_symbols_do_not_break_currency_ingestion(snapshot):
    snapshot["rates"].append({"date": "2026-01-02", "base": "USD", "quote": "USDT", "rate": 1})
    assert all(row[2] != "USDT" for row in prepare(snapshot).rates)


def test_only_unsupported_symbols_cannot_publish(snapshot):
    snapshot["rates"] = [{"date": "2026-01-02", "base": "USD", "quote": "USDT", "rate": 1}]
    with pytest.raises(ValueError, match="No supported"):
        prepare(snapshot)


def test_snapshot_roundtrip_is_immutable(snapshot, tmp_path):
    uri = str(tmp_path / "snapshot.json")
    save_snapshot(snapshot, uri)
    assert read_snapshot(uri) == snapshot
    with pytest.raises(FileExistsError):
        save_snapshot(snapshot, uri)
