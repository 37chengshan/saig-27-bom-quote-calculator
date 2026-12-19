from decimal import Decimal

import pytest

from engine.quotation import calculate_quote, normalize_tax_rate


def test_percent_and_decimal_inputs_agree() -> None:
    assert normalize_tax_rate("6%") == normalize_tax_rate(6) == normalize_tax_rate("0.06") == Decimal("0.06")


def test_out_of_range_tax_rate_is_rejected() -> None:
    for rate in ("-1%", "101%"):
        with pytest.raises(ValueError):
            normalize_tax_rate(rate)


def test_round_half_cent_before_tax() -> None:
    result = calculate_quote([{"name": "桌牌", "unit": "件", "qty": 1, "unit_price": "10.005"}], tax_rate="0%")
    assert result["grand_total"] == 10.01
    assert result["tax_amount"] == 0
