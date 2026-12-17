"""Calculator tests. No client data."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "cso_iswl_negfund_fix"
sys.path.insert(0, str(TOOL))

from calc import (  # noqa: E402
    cost_of_insurance,
    death_benefit,
    ending_balance,
    expense,
    interest,
    money,
    net_amount_at_risk,
    project_month,
)
from dbfio import DbfError, DbfTable, backup_files, format_num, restore_files, sha256_file  # noqa: E402
from engine import plan_policy  # noqa: E402


def test_negative_fund_does_not_raise_nar_or_interest():
    nar = net_amount_at_risk(100000.0, -800000.0, 0.11)
    assert nar == net_amount_at_risk(100000.0, 0.0, 0.11)
    assert interest(-800000.0, 30) == 0.0


def test_eleven_percent_discount_on_a_zero_fund():
    # 100000 * 1.11 ** (-1/12), to the cent.
    assert net_amount_at_risk(100000.0, 0.0, 0.11) == 99134.10


def test_coi_is_monthly_rate_times_nar():
    assert cost_of_insurance(99134.10, 22.25396) == 2206.13


def test_expense_is_fee_plus_three_and_a_half_percent():
    assert expense(2.08, 172.30) == 8.11


def test_corridor_above_face_uses_105_percent():
    # Age 86 is in the 105 percent band. Fund is large enough to bind.
    assert death_benefit(10000.0, 25658.73, 86) == money(25658.73 * 1.05)


def test_named_restart_month_uses_the_negative_as_the_opening():
    # Prior stored as 0, premium was dropped, charges are the ones QLAdmin
    # computed from a zero fund. Opening is the signed fund.
    projected = project_month(
        old_prior=0.0,
        new_prior=-800000.0,
        old_premium=0.0,
        new_premium=172.30,
        stored_exp=2.08,
        stored_db=100000.0,
        stored_nar=99134.10,
        stored_coi=2206.13,
        stored_interest=0.0,
        loan=0.0,
        surrender=0.0,
        stored_sum=1000.0,
        days=30,
        face=100000.0,
        issue_age=52,
        month_num=502,
        guar_rate=0.11,
    )
    assert projected["MINT"] == 0.0
    assert projected["MNAR"] == 99134.10
    assert projected["MCOI"] == 2206.13
    assert projected["MEXP"] == 8.11
    assert projected["MACCTBAL"] == -802041.94
    assert projected["MCASHVAL"] == projected["MACCTBAL"]
    assert projected["MSUMPREM"] == 1172.30


def test_positive_interest_uses_actual_days():
    # 10000 for 30 days at 4.5 percent compound, 365-day year.
    base = 10000.0
    expected = money(base * ((1.045) ** (30 / 365.0) - 1.0))
    assert interest(base, 30) == expected
    assert interest(base, 30) > 0


def test_same_inputs_project_the_same_month():
    kwargs = dict(
        old_prior=0.0, new_prior=-1000.0, old_premium=0.0, new_premium=40.0,
        stored_exp=2.08, stored_db=10000.0, stored_nar=9900.0, stored_coi=20.0,
        stored_interest=0.0, loan=0.0, surrender=0.0, stored_sum=500.0, days=31, face=10000.0,
        issue_age=40, month_num=100, guar_rate=0.045,
    )
    assert project_month(**kwargs) == project_month(**kwargs)


def test_field_wider_than_the_value_raises():
    with pytest.raises(DbfError):
        format_num(-100000000.00, 10, 2)


def test_negative_amount_keeps_the_sign_and_the_width():
    assert format_num(-2208.21, 10, 2) == "  -2208.21"
    assert format_num(-999999.99, 10, 2) == "-999999.99"


def _row(index, ann, bal, prem=0.0, exp=2.08, coi=20.0, nar=9900.0, db=10000.0, sumprem=0.0, surr=0.0):
    return {
        "index": index,
        "ann": ann,
        "month": 100,
        "loan": 0.0,
        "surr": surr,
        "values": {
            "MACCTBAL": bal, "MCASHVAL": bal, "MPREMIUMS": prem, "MEXP": exp,
            "MINT": 0.0, "MDB": db, "MNAR": nar, "MCOI": coi, "MSUMPREM": sumprem,
        },
    }


def _apply(rows, plan):
    updated = []
    for row in rows:
        values = dict(row["values"])
        for change in plan["changes"]:
            if change["index"] == row["index"]:
                values[change["field"]] = change["new"]
        updated.append({**row, "values": values})
    return updated


def _by_ann(plan, ann):
    return {change["field"]: change["new"] for change in plan["changes"] if change["ann"] == ann}


def test_close_mode_pins_october_and_rolls_november():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 10000.0, "annl": 25.0, "eff": "19850101"}
    spec = {
        "policy": "1000000001C", "group": "restarted", "balance": -1000.0,
        "fund_date": "20261014", "status_review": False, "notes": "",
    }
    rows = [
        _row(0, "20260914", 0.0),
        _row(1, "20261014", -22.08, prem=0.0, exp=2.08, coi=20.0),
        _row(2, "20261114", -44.16, prem=0.0, exp=2.08, coi=20.0),
    ]
    premiums = {("1000000001C", 2026, 10): 40.0}
    first = plan_policy(spec, rows, rider, premiums)
    assert first["action"] == "update"
    assert first["premium_credited"] == 40.0
    assert first["premium_oct"] == 40.0
    october = _by_ann(first, "20261014")
    assert october["MACCTBAL"] == -1000.0
    assert october["MCASHVAL"] == -1000.0
    assert october["MPREMIUMS"] == 40.0
    assert october["MEXP"] == 3.48
    assert "MCOI" not in october
    assert "MNAR" not in october
    assert all(change["ann"] != "20260914" for change in first["changes"])
    assert _by_ann(first, "20261114")["MACCTBAL"] == -1022.08
    second = plan_policy(spec, _apply(rows, first), rider, premiums)
    assert second["action"] == "unchanged"
    assert second["changes"] == []


def test_open_mode_takes_october_charges_off_the_fund():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 10000.0, "annl": 25.0, "eff": "19850101"}
    spec = {"policy": "1000000001C", "group": "restarted", "balance": -1000.0, "status_review": False, "notes": ""}
    rows = [
        _row(0, "20260914", 0.0),
        _row(1, "20261014", -22.08, prem=0.0, exp=2.08, coi=20.0),
        _row(2, "20261114", -44.16, prem=0.0, exp=2.08, coi=20.0),
    ]
    premiums = {("1000000001C", 2026, 10): 40.0}
    first = plan_policy(spec, rows, rider, premiums, october_mode="open")
    assert _by_ann(first, "20261014")["MACCTBAL"] == -983.48
    assert _by_ann(first, "20261114")["MACCTBAL"] == -1005.56
    second = plan_policy(spec, _apply(rows, first), rider, premiums, october_mode="open")
    assert second["changes"] == []


def test_fund_date_in_september_pins_september_and_rolls_october():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 25000.0, "annl": 25.0, "eff": "19850101"}
    spec = {
        "policy": "1000000001C", "group": "restarted", "balance": -1690.85,
        "fund_date": "20260928", "status_review": False, "notes": "",
    }
    rows = [
        _row(0, "20260928", -1690.85, prem=11.11, exp=3.04, coi=73.60),
        _row(1, "20261028", -1761.46, prem=0.0, exp=2.08, coi=68.53, nar=24783.53),
    ]
    premiums = {("1000000001C", 2026, 10): 11.11}
    plan = plan_policy(spec, rows, rider, premiums)
    assert all(change["ann"] != "20260928" for change in plan["changes"])
    october = _by_ann(plan, "20261028")
    assert october["MPREMIUMS"] == 11.11
    assert october["MEXP"] == 2.47
    assert october["MACCTBAL"] == -1750.74
    assert "MCOI" not in october


def test_missing_fund_day_uses_the_only_row_in_that_month():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 10000.0, "annl": 25.0, "eff": "19850101"}
    spec = {
        "policy": "1000000001C", "group": "restarted", "balance": -500.0,
        "fund_date": "20261012", "status_review": False, "notes": "",
    }
    rows = [
        _row(0, "20260911", 0.0),
        _row(1, "20261011", -22.08, prem=0.0, exp=2.08, coi=20.0),
    ]
    plan = plan_policy(spec, rows, rider, {})
    assert plan["anchor"] == "20261011"
    assert any("20261012" in flag and "20261011" in flag for flag in plan["flags"])
    assert _by_ann(plan, "20261011")["MACCTBAL"] == -500.0


def test_several_rows_in_the_fund_month_are_left_alone():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 10000.0, "annl": 25.0, "eff": "19850101"}
    spec = {
        "policy": "1000000001C", "group": "restarted", "balance": -500.0,
        "fund_date": "20261012", "status_review": False, "notes": "",
    }
    rows = [
        _row(0, "20261001", 0.0),
        _row(1, "20261011", -22.08),
    ]
    plan = plan_policy(spec, rows, rider, {})
    assert plan["action"] == "skip"
    assert plan["changes"] == []


def test_premium_only_ignores_the_lifepro_fund():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 10000.0, "annl": 25.0, "eff": "19850101"}
    spec = {
        "policy": "1000000002C", "group": "premium_only", "balance": -5000.0,
        "fund_date": "20261014", "status_review": False, "notes": "",
    }
    rows = [
        _row(0, "20260914", 100.0, prem=0.0, exp=2.08, coi=20.0),
        _row(1, "20261014", 50.0, prem=0.0, exp=2.08, coi=20.0),
    ]
    plan = plan_policy(spec, rows, rider, {("1000000002C", 2026, 10): 40.0})
    # Prior stays 100. The signed fund is not used. Interest is credited because the base is positive.
    base = 100.0 + 40.0 - 3.48 - 20.0
    expected = ending_balance(100.0, 40.0, 3.48, 20.0, interest(base, 30), 0.0)
    assert _by_ann(plan, "20261014")["MACCTBAL"] == expected
    assert expected > 0
    assert _by_ann(plan, "20261014")["MPREMIUMS"] == 40.0


def test_small_positive_prior_is_not_applied_twice():
    # September fund is a few dollars, so October's net amount was a bit lower.
    # The corrected opening is negative, so the net amount moves once, to the
    # zero-fund amount, and a second pass leaves it there.
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 70000.0, "annl": 25.0, "eff": "19850101"}
    spec = {"policy": "1000000001C", "group": "restarted", "balance": -534.25, "status_review": False, "notes": ""}
    rows = [
        _row(0, "20260911", 23.86, prem=26.10, exp=2.25, coi=0.0, nar=0.0, db=70000.0),
        _row(1, "20261011", -119.82, prem=26.10, exp=2.99, coi=166.79, nar=69370.01, db=70000.0),
    ]
    first = plan_policy(spec, rows, rider, {}, october_mode="open")
    assert first["action"] == "update"
    updated = []
    for row in rows:
        values = dict(row["values"])
        for change in first["changes"]:
            if change["index"] == row["index"]:
                values[change["field"]] = change["new"]
        updated.append({**row, "values": values})
    second = plan_policy(spec, updated, rider, {}, october_mode="open")
    assert second["changes"] == []


def test_close_mode_keeps_the_stored_net_amount_when_it_pins_the_ending():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 70000.0, "annl": 25.0, "eff": "19850101"}
    spec = {
        "policy": "1000000001C", "group": "restarted", "balance": -534.25,
        "fund_date": "20261011", "status_review": False, "notes": "",
    }
    rows = [
        _row(0, "20260911", 23.86, prem=26.10, exp=2.25, coi=0.0, nar=0.0, db=70000.0),
        _row(1, "20261011", -119.82, prem=26.10, exp=2.99, coi=166.79, nar=69370.01, db=70000.0),
    ]
    plan = plan_policy(spec, rows, rider, {})
    october = _by_ann(plan, "20261011")
    assert october["MACCTBAL"] == -534.25
    assert "MNAR" not in october
    assert "MCOI" not in october
    second = plan_policy(spec, _apply(rows, plan), rider, {})
    assert second["changes"] == []


def test_must_not_change_lists_a_short_premium_and_writes_nothing():
    spec = {"policy": "1000000003C", "group": "must_not_change", "balance": -50.0, "status_review": True, "notes": ""}
    rows = [_row(0, "20260901", -50.0), _row(1, "20261001", -70.0, prem=0.0)]
    plan = plan_policy(spec, rows, None, {("1000000003C", 2026, 10): 25.0})
    assert plan["action"] == "skip"
    assert plan["changes"] == []
    assert plan["flags"]


def _tiny_dbf(path: Path, balance: str) -> None:
    fields = [("MPOLICY", "C", 11, 0), ("MACCTBAL", "N", 10, 2)]
    header_len = 32 + 32 * len(fields) + 1
    rec_len = 1 + sum(item[2] for item in fields)
    header = bytearray(header_len)
    header[0] = 0x03
    struct.pack_into("<I", header, 4, 1)
    struct.pack_into("<H", header, 8, header_len)
    struct.pack_into("<H", header, 10, rec_len)
    for pos, (name, ftype, length, decimals) in enumerate(fields):
        slot = 32 + pos * 32
        header[slot:slot + 11] = name.encode().ljust(11, b"\x00")
        header[slot + 11] = ord(ftype)
        header[slot + 16] = length
        header[slot + 17] = decimals
    header[-1] = 0x0D
    record = b" " + b"1000000001C" + balance.encode().ljust(10)
    path.write_bytes(bytes(header) + record)


def test_backup_and_restore_round_trip(tmp_path: Path):
    source = tmp_path / "QuikIswl.dbf"
    _tiny_dbf(source, "     1.00")
    original = sha256_file(source)
    backup = tmp_path / "backup"
    backup_files([source], backup)
    table = DbfTable(source)
    table.set_num(0, "MACCTBAL", -5.5)
    table.save()
    assert sha256_file(source) != original
    restore_files(backup, tmp_path)
    assert sha256_file(source) == original
    assert DbfTable(source).get_num(0, "MACCTBAL") == 1.0


def test_unchanged_base_keeps_stored_interest():
    projected = project_month(
        old_prior=10000.0, new_prior=10000.0, old_premium=0.0, new_premium=0.0,
        stored_exp=2.08, stored_db=10000.0, stored_nar=9000.0, stored_coi=15.0,
        stored_interest=36.52, loan=0.0, surrender=0.0, stored_sum=100.0, days=30,
        face=10000.0, issue_age=50, month_num=120, guar_rate=0.045,
    )
    assert projected["MINT"] == 36.52


def test_ending_balance_identity():
    assert ending_balance(-1000, 40, 3.48, 20, 0, 0) == money(-1000 + 40 - 3.48 - 20)


def _active_spec(**extra):
    spec = {
        "policy": "1000000001C", "group": "restarted", "balance": -1000.0,
        "fund_date": "20261014", "status_review": False, "notes": "",
        "expected_status": "22", "current_status": "22",
    }
    spec.update(extra)
    return spec


def _october_chain():
    return [
        _row(0, "20260914", 0.0),
        _row(1, "20261014", -22.08, prem=0.0, exp=2.08, coi=20.0),
        _row(2, "20261114", -44.16, prem=0.0, exp=2.08, coi=20.0),
    ]


def test_status_change_to_death_skips_the_policy():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 10000.0, "annl": 25.0, "eff": "19850101"}
    spec = _active_spec(current_status="53")
    plan = plan_policy(spec, _october_chain(), rider, {})
    assert plan["action"] == "skip"
    assert plan["status_hold"] is True
    assert plan["changes"] == []
    assert "22" in plan["reason"] and "53" in plan["reason"]
    assert "Not changed" in plan["reason"]


def test_status_change_to_reduced_paid_up_skips_the_policy():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 10000.0, "annl": 25.0, "eff": "19850101"}
    spec = _active_spec(current_status="45")
    plan = plan_policy(spec, _october_chain(), rider, {("1000000001C", 2026, 10): 40.0})
    assert plan["action"] == "skip"
    assert plan["changes"] == []
    assert plan["premium_credited"] == 0.0
    assert "Reduced Paid Up" in plan["reason"]


def test_status_still_surrendered_is_not_rewritten():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 10000.0, "annl": 25.0, "eff": "19850101"}
    spec = _active_spec(group="premium_only", expected_status="55", current_status="55", balance=None)
    rows = [
        _row(0, "20260914", 100.0),
        _row(1, "20261014", 80.0, prem=0.0),
    ]
    plan = plan_policy(spec, rows, rider, {("1000000001C", 2026, 10): 40.0})
    assert plan["action"] == "skip"
    assert plan["changes"] == []
    assert "Surrendered" in plan["reason"]


def test_in_force_status_change_is_not_guessed():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 10000.0, "annl": 25.0, "eff": "19850101"}
    spec = _active_spec(current_status="32")
    plan = plan_policy(spec, _october_chain(), rider, {})
    assert plan["action"] == "skip"
    assert "Waiver" in plan["reason"]
    assert plan["changes"] == []


def test_zeroed_account_skips_even_when_status_matches():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 10000.0, "annl": 25.0, "eff": "19850101"}
    rows = [
        _row(0, "20261114", -100.0),
        _row(1, "20261214", 0.0, surr=-100.0, prem=0.0, exp=0.0, coi=0.0),
    ]
    plan = plan_policy(_active_spec(), rows, rider, {})
    assert plan["action"] == "skip"
    assert plan["changes"] == []
    assert "zeroed" in plan["reason"]


def test_later_month_uses_the_corrected_chain_and_does_not_double_credit():
    rider = {"plan": "TEST", "age": 40, "gender": "M", "uw": "PR", "face": 10000.0, "annl": 25.0, "eff": "19850101"}
    # December was calculated from the uncorrected November balance, and the
    # premium is already on the row. Premium history for December carries the
    # same amount. It must not be added a second time.
    rows = _october_chain() + [
        _row(3, "20261217", -37.29, prem=30.0, exp=3.13, coi=20.0),
    ]
    premiums = {("1000000001C", 2026, 12): 30.0}
    plan = plan_policy(_active_spec(), rows, rider, premiums)
    assert plan["action"] == "update"
    december = _by_ann(plan, "20261217")
    assert december["MPREMIUMS"] == 30.0 if "MPREMIUMS" in december else True
    assert "MPREMIUMS" not in december
    assert december["MACCTBAL"] == -1015.21
    second = plan_policy(_active_spec(), _apply(rows, plan), rider, premiums)
    assert second["action"] == "unchanged"
    assert second["changes"] == []
