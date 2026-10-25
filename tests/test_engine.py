from datetime import date
from decimal import Decimal

from dio_hcm.catalog import PARAM_DEFAULTS, Params
from dio_hcm.engine import Employment, liquidate


def params(**overrides) -> Params:
    raw = dict(PARAM_DEFAULTS)
    raw.update(overrides)
    return Params.from_mapping(raw)


def person(
    salary: str,
    hire: date = date(2026, 1, 1),
    end: date | None = None,
    vacation_days: Decimal = Decimal("0"),
) -> Employment:
    return Employment(
        employee_id="emp",
        employee_master_id="master",
        salary_base=Decimal(salary),
        hire_date=hire,
        termination_date=end,
        contract_start=hire,
        contract_end=None,
        vacation_days=vacation_days,
    )


def codes(result) -> dict[str, Decimal]:
    assert len(result.slips) == 1
    return {line.code: line.amount for line in result.slips[0].lines}


def test_full_month_above_transport_cap():
    result = liquidate(
        [person("5000000")],
        date(2026, 1, 1),
        date(2026, 1, 31),
        params(),
    )
    got = codes(result)
    assert "TRANSPORT" not in got
    assert got["BASIC"] == Decimal("5000000")
    assert got["HEALTH_EE"] == Decimal("200000")
    assert got["PENSION_EE"] == Decimal("200000")
    assert got["HEALTH_ER"] == Decimal("425000")
    assert got["PENSION_ER"] == Decimal("600000")
    assert got["SENA_ER"] == Decimal("100000")
    assert got["ICBF_ER"] == Decimal("150000")
    assert got["CAJA_ER"] == Decimal("200000")
    assert got["NET_PAY"] == Decimal("4600000")
    assert result.employee_net == Decimal("4600000")
    assert result.employer_cost == Decimal("6475000")


def test_minimum_wage_includes_transport_and_rounds_health():
    result = liquidate(
        [person("1750905")],
        date(2026, 1, 1),
        date(2026, 1, 31),
        params(),
    )
    got = codes(result)
    assert got["TRANSPORT"] == Decimal("249095")
    assert got["HEALTH_EE"] == Decimal("70036.20")
    assert got["HEALTH_ER"] == Decimal("148826.93")


def test_transport_stops_above_two_minimum_wages():
    included = liquidate([person("3501810")], date(2026, 1, 1), date(2026, 1, 31), params())
    excluded = liquidate([person("3501811")], date(2026, 1, 1), date(2026, 1, 31), params())
    assert "TRANSPORT" in codes(included)
    assert "TRANSPORT" not in codes(excluded)


def test_overtime_increases_ibc_and_not_transport():
    result = liquidate(
        [person("2200000")],
        date(2026, 1, 1),
        date(2026, 1, 31),
        params(ordinary_hours_month="220"),
        inputs={("emp", "OVERTIME"): Decimal("2")},
    )
    got = codes(result)
    assert got["OVERTIME"] == Decimal("25000")
    assert got["TRANSPORT"] == Decimal("249095")
    assert got["HEALTH_EE"] == Decimal("89000")


def test_withholding_uses_the_client_table():
    table = [
        {"from": "0", "to": "4000000", "rate": "0", "subtract": "0"},
        {"from": "4000000", "to": None, "rate": "0.1", "subtract": "0"},
    ]
    result = liquidate(
        [person("5000000")],
        date(2026, 1, 1),
        date(2026, 1, 31),
        params(retefuente_brackets=table),
    )
    got = codes(result)
    assert got["RETE_FUENTE"] == Decimal("500000")
    assert result.employee_net == Decimal("4100000")
    assert result.employer_cost == Decimal("6475000")


def test_prima_cesantias_and_final_use_the_360_divisor():
    window = (date(2026, 1, 1), date(2026, 1, 30))
    prima = liquidate([person("3600000")], *window, params(), run_kind="prima")
    cesantias = liquidate([person("3600000")], *window, params(), run_kind="cesantias")
    final = liquidate(
        [person("3600000", vacation_days=Decimal("15"))],
        *window,
        params(),
        run_kind="final",
    )
    assert codes(prima)["PRIMA"] == Decimal("300000")
    assert codes(cesantias)["CESANTIAS"] == Decimal("300000")
    assert codes(cesantias)["INTERES_CESANTIAS"] == Decimal("3000")
    got = codes(final)
    assert got["PRIMA"] == Decimal("300000")
    assert got["CESANTIAS"] == Decimal("300000")
    assert got["VACACIONES"] == Decimal("1800000")
    assert "BASIC" not in got


def test_prorates_a_mid_month_hire():
    result = liquidate(
        [person("3100000", hire=date(2026, 1, 16))],
        date(2026, 1, 1),
        date(2026, 1, 31),
        params(),
    )
    assert codes(result)["BASIC"] == Decimal("1600000")


def test_exemption_skips_health_employer_sena_and_icbf():
    result = liquidate(
        [person("1750905")],
        date(2026, 1, 1),
        date(2026, 1, 31),
        params(parafiscal_exempt=True),
    )
    got = codes(result)
    assert "HEALTH_ER" not in got
    assert "SENA_ER" not in got
    assert "ICBF_ER" not in got
    assert "CAJA_ER" in got
    assert "PENSION_ER" in got


def test_terminated_before_the_period_is_excluded():
    result = liquidate(
        [person("5000000", end=date(2025, 12, 31))],
        date(2026, 1, 1),
        date(2026, 1, 31),
        params(),
    )
    assert result.slips == []
    assert result.employee_net == Decimal("0")
