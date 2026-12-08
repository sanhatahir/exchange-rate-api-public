from copy import deepcopy

import pytest


@pytest.fixture
def snapshot():
    return deepcopy({
        "version": 1, "captured_at": "2026-01-06T12:00:00+00:00",
        "countries": [
            {"alpha3Code": "USA", "name": "United States", "currencies": [{"code": "USD"}]},
            {"alpha3Code": "PER", "name": "Peru", "currencies": [{"code": "PEN"}]},
            {"alpha3Code": "AUS", "name": "Australia", "currencies": [{"code": "AUD"}]},
            {"alpha3Code": "ZZZ", "name": "Test country", "currencies": [{"code": "AAA"}, {"code": "BBB"}]},
        ],
        "rates": [
            {"date": "2026-01-02", "base": "USD", "quote": "PEN", "rate": 3.5},
            {"date": "2026-01-02", "base": "USD", "quote": "AUD", "rate": 1.4},
            {"date": "2026-01-05", "base": "USD", "quote": "PEN", "rate": 3.6},
        ],
    })
