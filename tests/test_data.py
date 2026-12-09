from finagent.tools import sec
from finagent.tools.fundamentals import get_company_metrics, get_history


def test_fiscal_label_uses_period_end_not_filing_year():
    assert sec.fiscal_label("2026-01-25") == 2026  # NVIDIA calls this FY2026
    assert sec.fiscal_label("2024-09-28") == 2024  # Apple
    assert sec.fiscal_label("2023-01-01") == 2022  # 53-week year ending in the first days of January


def test_restated_years_keep_one_value_per_period():
    _, years = sec.fiscal_years("AAPL", n=10)
    labels = [y.fiscal_year for y in years]
    assert labels == sorted(set(labels))
    fy24 = next(y for y in years if y.fiscal_year == 2024)
    assert fy24.revenue == 391035.0  # Apple FY2024 10-K


def test_untagged_debt_is_none_not_a_partial_sum():
    # Coca-Cola stopped tagging long-term debt; we must not report commercial paper alone as "debt".
    _, years = sec.fiscal_years("KO", n=10)
    for y in years:
        if y.total_debt is not None:
            assert y.total_debt > 10_000


def test_metrics_are_internally_consistent():
    m = get_company_metrics("MSFT")
    assert m.operating_margin_pct < m.gross_margin_pct
    assert m.market_cap and m.pe_ratio and m.price
    assert abs(m.pe_ratio - m.price / m.eps_diluted) < 0.1


def test_history_cagr():
    h = get_history("NVDA")
    assert len(h.years) == 6
    assert h.revenue_cagr_3y_pct is not None and h.revenue_cagr_3y_pct > 0
