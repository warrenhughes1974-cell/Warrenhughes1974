"""Plan the in-place QuikIswl corrections. Does not write unless asked."""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from calc import (
    PREMIUM_LOAD,
    attained_age,
    death_benefit,
    era_rate,
    money,
    pick_guar_rate,
    project_month,
)
from dbfio import DbfError, DbfTable, format_num

OCTOBER = "20261001"
# close: the LifePRO fund is the ending balance of the month it belongs to.
# open: the LifePRO fund is the balance before October, and October's charges come off it.
OCTOBER_MODES = {"close", "open"}
WRITE_GROUPS = {"restarted", "premium_only"}
REPORT_ONLY = {"must_not_change", "exclude_status"}
# QLAdmin treats 0-49 as active. Paid-up, extended term, and reduced paid-up
# are not the in-force status this fix is allowed to roll forward.
NON_ACTIVE = {"41", "44", "45"}
STATUS_NAMES = {
    "22": "Active",
    "32": "Waiver",
    "41": "Paid Up",
    "42": "Special Active",
    "44": "Extended Term",
    "45": "Reduced Paid Up",
    "50": "Suspended",
    "53": "Terminated/Death",
    "54": "Lapsed",
    "55": "Surrendered",
    "56": "Expired",
    "57": "Matured",
    "90": "Cash Value",
}
MONEY = (
    "MACCTBAL", "MCASHVAL", "MPREMIUMS", "MEXP", "MINT",
    "MDB", "MNAR", "MCOI", "MSUMPREM",
)


def norm_policy(value: str) -> str:
    text = "".join((value or "").split()).upper()
    if len(text) == 10 and text.isdigit():
        return text + "C"
    return text


def ymd(text: str) -> str:
    digits = "".join(ch for ch in (text or "") if ch.isdigit())
    return digits[:8]


def parse_date(text: str):
    clean = ymd(text)
    if len(clean) != 8 or clean.startswith("0000"):
        return None
    try:
        return datetime.strptime(clean, "%Y%m%d")
    except ValueError:
        return None


def load_policies(path: Path) -> list[dict]:
    rows = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"policy", "group", "lifepro_1031_balance"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise DbfError(f"Policy file is missing columns: {', '.join(sorted(missing))}")
        for raw in reader:
            policy = norm_policy(raw.get("policy", ""))
            if not policy:
                continue
            group = (raw.get("group") or "").strip().lower()
            if group not in WRITE_GROUPS and group not in REPORT_ONLY:
                raise DbfError(f"{policy} has unknown group '{group}'")
            balance_text = (raw.get("lifepro_1031_balance") or "").strip()
            balance = float(balance_text) if balance_text else None
            if group == "restarted" and balance is None:
                raise DbfError(f"{policy} is restarted but has no 10/31 balance")
            fund_date = ymd(raw.get("lifepro_fund_date") or "")
            if fund_date and parse_date(fund_date) is None:
                raise DbfError(f"{policy} has a bad lifepro_fund_date")
            rows.append({
                "policy": policy,
                "group": group,
                "balance": balance,
                "fund_date": fund_date,
                "status_review": (raw.get("status_review") or "").strip().upper() in {"Y", "YES", "1"},
                "expected_status": (raw.get("expected_status") or "").strip(),
                "notes": (raw.get("notes") or "").strip(),
            })
    return rows


def status_label(code: str) -> str:
    text = (code or "").strip()
    name = STATUS_NAMES.get(text)
    if name:
        return f"{name} ({text})"
    if not text:
        return "blank"
    return f"status {text}"


def _terminated_or_non_active(code: str) -> bool:
    text = (code or "").strip()
    if text in NON_ACTIVE:
        return True
    try:
        return int(text) >= 50
    except ValueError:
        return False


def _account_zeroed(rows: list[dict]) -> bool:
    """QLAdmin's status close-out: surrender equals the prior balance and the account is blank."""
    if len(rows) < 2:
        return False
    prior = rows[-2]["values"]["MACCTBAL"]
    last = rows[-1]
    if abs(last["values"]["MACCTBAL"]) > 0.005:
        return False
    if abs(last["surr"]) <= 0.005:
        return False
    return abs(last["surr"] - prior) <= 0.05


def _status_hold_reason(spec: dict, rows: list[dict]) -> str:
    """Skip a target whose status changed, is terminated, or whose account was zeroed.

    Returns "" when the policy can still be corrected. An empty current status
    means the caller did not load the policy master, and the check stays quiet
    so a unit test without a master file still plans the month.
    """
    if spec["group"] not in WRITE_GROUPS:
        return ""
    current = (spec.get("current_status") or "").strip()
    expected = (spec.get("expected_status") or "").strip()
    # plan_policy tests do not load a master. Stay quiet unless the test sets a status.
    if "on_master" not in spec and not current:
        return ""
    zeroed = _account_zeroed(rows)
    if spec.get("on_master") is False:
        return "Policy is not on the policy master. Not changed."
    if "on_master" in spec and not current:
        return "Status on the policy master is blank. Not changed."
    if expected and current and current != expected:
        reason = (
            f"Status changed from {status_label(expected)} to {status_label(current)} "
            "since this list was built."
        )
        if zeroed:
            reason += " The account was zeroed by that status change."
        return reason + " Not changed."
    if _terminated_or_non_active(current):
        reason = (
            f"Status is {status_label(current)}. "
            "This program does not change a terminated or non-active policy."
        )
        if zeroed:
            reason += " The account was zeroed by that status change."
        return reason + " Not changed."
    if zeroed:
        return "The account was zeroed by a status change. Not changed."
    return ""


def _num(table: DbfTable, index: int, name: str) -> float:
    if name not in table.fields:
        return 0.0
    return table.get_num(index, name)


def load_riders(path: Path) -> dict[str, dict]:
    table = DbfTable(path)
    out: dict[str, dict] = {}
    for index in range(table.nrec):
        if table.deleted(index):
            continue
        if int(_num(table, index, "MPHASE")) != 1:
            continue
        policy = norm_policy(table.get(index, "MPOLICY"))
        out[policy] = {
            "plan": table.get(index, "MPLAN").strip(),
            "age": int(_num(table, index, "MAGE")),
            "gender": table.get(index, "MSEX").strip(),
            "uw": table.get(index, "MUWCLASS").strip(),
            "face": _num(table, index, "MUNIT") * _num(table, index, "MVPU"),
            "annl": _num(table, index, "MANNLFEE"),
            "eff": ymd(table.get(index, "MEFFDATE")),
        }
    return out


def load_coi(path: Path) -> dict[tuple, dict[int, list[float]]]:
    table = DbfTable(path)
    out: dict[tuple, dict[int, list[float]]] = {}
    for index in range(table.nrec):
        if table.deleted(index):
            continue
        key = (
            table.get(index, "PLAN").strip(),
            table.get(index, "GENDER").strip(),
            table.get(index, "UWCLASS").strip(),
            int(_num(table, index, "AGE")),
        )
        control = int(_num(table, index, "CNTL"))
        rates = [_num(table, index, f"QX{digit}") for digit in range(10)]
        out.setdefault(key, {})[control] = rates
    return out


def load_premiums(path: Path) -> dict[tuple, float]:
    table = DbfTable(path)
    policy_field = "POLICY" if "POLICY" in table.fields else "MPOLICY"
    out: dict[tuple, float] = {}
    for index in range(table.nrec):
        if table.deleted(index):
            continue
        when = parse_date(table.get(index, "MISWL"))
        if when is None:
            continue
        policy = norm_policy(table.get(index, policy_field))
        key = (policy, when.year, when.month)
        out[key] = round(out.get(key, 0.0) + _num(table, index, "PREMIUM"), 2)
    return out


def load_iswl(path: Path, wanted: set[str] | None) -> dict[str, list[dict]]:
    table = DbfTable(path)
    chains: dict[str, list[dict]] = {}
    for index in range(table.nrec):
        if table.deleted(index):
            continue
        policy = norm_policy(table.get(index, "MPOLICY"))
        if wanted is not None and policy not in wanted:
            continue
        chains.setdefault(policy, []).append({
            "index": index,
            "ann": ymd(table.get(index, "MLASTANNV")),
            "month": int(_num(table, index, "MMONTH")),
            "values": {name: _num(table, index, name) for name in MONEY},
            "loan": _num(table, index, "MLOANBAL"),
            "surr": _num(table, index, "MSURR"),
        })
    for rows in chains.values():
        rows.sort(key=lambda item: (item["ann"], item["index"]))
    return chains


def _premium_for(premiums: dict, policy: str, ann: str, stored: float) -> tuple[float, float]:
    """Return (premium to store, amount newly credited). October and November only."""
    when = parse_date(ann)
    if when is None or (when.year, when.month) not in {(2026, 10), (2026, 11)}:
        return stored, 0.0
    paid = premiums.get((policy, when.year, when.month), 0.0)
    if paid > stored + 0.005:
        return round(paid, 2), round(paid - stored, 2)
    return stored, 0.0


def _blank_plan(spec: dict, rows: list[dict]) -> dict:
    result = {
        "policy": spec["policy"],
        "group": spec["group"],
        "status_review": spec["status_review"],
        "notes": spec["notes"],
        "fund_date": spec.get("fund_date") or "",
        "anchor": "",
        "action": "skip",
        "reason": "",
        "changes": [],
        "premium_credited": 0.0,
        "premium_oct": 0.0,
        "premium_nov": 0.0,
        "flags": [],
        "latest_before": None,
        "latest_after": None,
        "expected_status": spec.get("expected_status") or "",
        "current_status": spec.get("current_status") or "",
        "status_hold": False,
    }
    if rows:
        result["latest_before"] = rows[-1]["values"]["MACCTBAL"]
        result["latest_after"] = rows[-1]["values"]["MACCTBAL"]
    return result


def _credit(result: dict, ann: str, credited: float) -> None:
    if credited <= 0:
        return
    result["premium_credited"] = round(result["premium_credited"] + credited, 2)
    when = parse_date(ann)
    if when is None:
        return
    if (when.year, when.month) == (2026, 10):
        result["premium_oct"] = round(result["premium_oct"] + credited, 2)
    elif (when.year, when.month) == (2026, 11):
        result["premium_nov"] = round(result["premium_nov"] + credited, 2)


def _append_changes(result: dict, row: dict, projected: dict) -> None:
    for name in MONEY:
        before = row["values"][name]
        after = projected[name]
        if abs(after - before) > 0.005:
            result["changes"].append({
                "index": row["index"],
                "ann": row["ann"],
                "field": name,
                "old": before,
                "new": after,
            })


def _finish(result: dict, rows: list[dict], running_prior: float | None) -> dict:
    last = rows[-1]
    result["latest_before"] = last["values"]["MACCTBAL"]
    result["latest_after"] = running_prior if running_prior is not None else last["values"]["MACCTBAL"]
    if not result["changes"]:
        result["action"] = "unchanged"
        result["reason"] = "Already matches the corrected roll-forward."
    else:
        result["action"] = "update"
        result["reason"] = f"{len(result['changes'])} field changes."
    return result


def _anchor_position(rows: list[dict], fund_date: str) -> tuple[int | None, str]:
    """Row whose month the LifePRO fund belongs to. One row in that month is required."""
    month = (fund_date or "20261001")[:6]
    label = f"{month[:4]}-{month[4:]}" if len(month) == 6 else fund_date
    positions = [pos for pos, row in enumerate(rows) if row["ann"][:6] == month]
    if not positions:
        shown = fund_date or label
        return None, f"No ISWL row in the month of the LifePRO fund ({shown}). Not changed."
    if len(fund_date) == 8:
        exact = [pos for pos in positions if rows[pos]["ann"] == fund_date]
        if exact:
            return exact[-1], ""
        if len(positions) == 1:
            kept = rows[positions[0]]["ann"]
            return positions[0], (
                f"LifePRO fund date {fund_date} is not on the file. "
                f"The {kept} row in that month is set to the LifePRO fund."
            )
        return None, (
            f"LifePRO fund date {fund_date} is not on the file and {len(positions)} rows share {label}. Not changed."
        )
    if len(positions) != 1:
        return None, f"More than one ISWL row in {label} and no LifePRO fund date to choose one. Not changed."
    return positions[0], ""


def _load_adjusted_expense(stored_exp: float, old_premium: float, new_premium: float) -> float:
    new_exp = money(stored_exp + money(new_premium * PREMIUM_LOAD) - money(old_premium * PREMIUM_LOAD))
    if new_exp < 0:
        return 0.0
    return new_exp


def _fit_guar(rows: list[dict], rider: dict, spec: dict, start: int) -> float:
    guar = era_rate(rider["eff"])
    for row_pos in range(max(start, 1), len(rows)):
        stored_prior = rows[row_pos - 1]["values"]["MACCTBAL"]
        stored_db = rows[row_pos]["values"]["MDB"]
        stored_nar = rows[row_pos]["values"]["MNAR"]
        fund = stored_prior if stored_prior > 0 else 0.0
        funds = [fund]
        if spec["group"] == "restarted" and spec["balance"] is not None:
            funds.append(spec["balance"] if spec["balance"] > 0 else 0.0)
        fitted = None
        for fund_try in funds:
            fitted = pick_guar_rate(stored_db, fund_try, stored_nar)
            if fitted is not None:
                break
        if fitted is not None:
            return fitted
    return guar


def _roll_months(
    result: dict,
    rows: list[dict],
    start: int,
    spec: dict,
    premiums: dict,
    rider: dict,
    guar: float,
    running_prior: float | None,
    *,
    use_lifepro_as_prior: bool,
) -> float | None:
    """Roll start..end. use_lifepro_as_prior is the round-1 opening-balance behaviour."""
    premium_carry = result["_carry"]
    for row_pos in range(start, len(rows)):
        row = rows[row_pos]
        prev = rows[row_pos - 1]
        corrected_prior = prev["values"]["MACCTBAL"] if running_prior is None else running_prior
        if use_lifepro_as_prior and row_pos == start and spec["group"] == "restarted":
            corrected_prior = spec["balance"]
        stored_prior = prev["values"]["MACCTBAL"]
        prev_day = parse_date(prev["ann"])
        this_day = parse_date(row["ann"])
        if prev_day is None or this_day is None:
            raise DbfError(f"Bad anniversary date at {row['ann']}. Not changed.")
        days = (this_day - prev_day).days
        stored = row["values"]
        new_prem, credited = _premium_for(premiums, spec["policy"], row["ann"], stored["MPREMIUMS"])
        premium_carry = round(premium_carry + (new_prem - stored["MPREMIUMS"]), 2)
        projected = project_month(
            old_prior=stored_prior,
            new_prior=corrected_prior,
            old_premium=stored["MPREMIUMS"],
            new_premium=new_prem,
            stored_exp=stored["MEXP"],
            stored_db=stored["MDB"],
            stored_nar=stored["MNAR"],
            stored_coi=stored["MCOI"],
            stored_interest=stored["MINT"],
            loan=row["loan"],
            surrender=row["surr"],
            stored_sum=stored["MSUMPREM"],
            days=days,
            face=rider["face"],
            issue_age=rider["age"],
            month_num=row["month"],
            guar_rate=guar,
        )
        projected["MSUMPREM"] = round(stored["MSUMPREM"] + premium_carry, 2)
        if abs(max(corrected_prior, 0.0) - max(stored_prior, 0.0)) > 0.005:
            predicted = death_benefit(rider["face"], max(stored_prior, 0.0), attained_age(rider["age"], row["month"]))
            if abs(predicted - stored["MDB"]) > 0.02:
                result["flags"].append(
                    f"{row['ann']} death benefit left as stored; corridor formula does not match this row"
                )
        running_prior = projected["MACCTBAL"]
        _credit(result, row["ann"], credited)
        _append_changes(result, row, projected)
    result["_carry"] = premium_carry
    return running_prior


def _pin_anchor(row: dict, policy: str, premiums: dict, target: float, carry: float) -> tuple[dict, float, float]:
    """Ending balance is the LifePRO fund. QLAdmin's own charges stay on the row.

    Premium is restored from premium history when October or November is short,
    and the expense moves by the 3.5 percent load on that premium. Cost of
    insurance, net amount at risk, death benefit, and interest are left as
    QLAdmin calculated them.
    """
    stored = row["values"]
    new_prem, credited = _premium_for(premiums, policy, row["ann"], stored["MPREMIUMS"])
    carry = round(carry + (new_prem - stored["MPREMIUMS"]), 2)
    projected = {
        "MACCTBAL": money(target),
        "MCASHVAL": money(target),
        "MPREMIUMS": money(new_prem),
        "MEXP": _load_adjusted_expense(stored["MEXP"], stored["MPREMIUMS"], new_prem),
        "MINT": stored["MINT"],
        "MDB": stored["MDB"],
        "MNAR": stored["MNAR"],
        "MCOI": stored["MCOI"],
        "MSUMPREM": round(stored["MSUMPREM"] + carry, 2),
    }
    return projected, credited, carry


def plan_policy(
    spec: dict,
    rows: list[dict],
    rider: dict | None,
    premiums: dict,
    october_mode: str = "close",
) -> dict:
    """Decide the new field values. Nothing here touches a file."""
    if october_mode not in OCTOBER_MODES:
        raise DbfError(f"Unknown october mode '{october_mode}'")
    policy = spec["policy"]
    result = _blank_plan(spec, rows)
    hold = _status_hold_reason(spec, rows)
    if hold:
        result["reason"] = hold
        result["status_hold"] = True
        return result
    result["_carry"] = 0.0
    if spec["group"] in REPORT_ONLY:
        result["reason"] = (
            "Left unchanged. This policy already carries its negative fund."
            if spec["group"] == "must_not_change"
            else "Left unchanged for manual review. Status change zeroed the account."
        )
        shorts = []
        for row in rows or []:
            _new_prem, credited = _premium_for(premiums, policy, row["ann"], row["values"]["MPREMIUMS"])
            if credited:
                shorts.append((row["ann"], credited))
        if shorts:
            result["flags"].append(
                "premium shortfall not applied: " + ", ".join(f"{ann} {amt:.2f}" for ann, amt in shorts)
            )
        return result
    if not rows:
        result["reason"] = "No live ISWL rows."
        return result
    if rider is None:
        result["reason"] = "No phase-1 rider. Not changed."
        return result

    use_close = october_mode == "close" and spec["group"] == "restarted"
    if use_close:
        anchor, note = _anchor_position(rows, spec.get("fund_date") or "")
        if anchor is None:
            result["reason"] = note
            return result
        if note:
            result["flags"].append(note)
        if anchor > 0:
            span = [row["ann"] for row in rows[anchor - 1:]]
        else:
            span = [row["ann"] for row in rows]
        if len(span) != len(set(span)):
            result["reason"] = "Two live rows share an anniversary date. Not changed, because the index key would be ambiguous."
            return result
        result["anchor"] = rows[anchor]["ann"]
        pinned, credited, carry = _pin_anchor(
            rows[anchor], policy, premiums, spec["balance"], 0.0,
        )
        result["_carry"] = carry
        _credit(result, rows[anchor]["ann"], credited)
        _append_changes(result, rows[anchor], pinned)
        running_prior = pinned["MACCTBAL"]
        roll_from = anchor + 1
        use_lifepro_as_prior = False
    else:
        start = next((pos for pos, row in enumerate(rows) if row["ann"] >= OCTOBER), None)
        if start is None:
            result["reason"] = "No row from October 2026 onward. Not changed."
            return result
        if start == 0:
            result["reason"] = "October row has no prior month to roll from. Not changed."
            return result
        relevant = [row["ann"] for row in rows[start - 1:]]
        if len(relevant) != len(set(relevant)):
            result["reason"] = "Two live rows share an anniversary date. Not changed, because the index key would be ambiguous."
            return result
        running_prior = None
        roll_from = start
        use_lifepro_as_prior = True
        anchor = start

    guar = _fit_guar(rows, rider, spec, anchor if anchor > 0 else 1)
    try:
        running_prior = _roll_months(
            result, rows, roll_from, spec, premiums, rider, guar, running_prior,
            use_lifepro_as_prior=use_lifepro_as_prior,
        )
    except DbfError as exc:
        result["changes"] = []
        result["premium_credited"] = 0.0
        result["premium_oct"] = 0.0
        result["premium_nov"] = 0.0
        result["reason"] = str(exc)
        return result
    result.pop("_carry", None)
    return _finish(result, rows, running_prior)


def load_master_status(path: Path) -> dict[str, str]:
    table = DbfTable(path)
    out: dict[str, str] = {}
    for index in range(table.nrec):
        if table.deleted(index):
            continue
        policy = norm_policy(table.get(index, "MPOLICY"))
        out[policy] = table.get(index, "MSTATUS").strip()
    return out


def plan_all(data_dir: Path, policies: list[dict], october_mode: str = "close") -> tuple[DbfTable, list[dict]]:
    wanted = {item["policy"] for item in policies}
    riders = load_riders(data_dir / "quikridr.dbf")
    premiums = load_premiums(data_dir / "quikprmh.dbf")
    chains = load_iswl(data_dir / "QuikIswl.dbf", wanted)
    master_path = data_dir / "quikmstr.dbf"
    if not master_path.exists():
        raise DbfError(f"quikmstr.dbf not found in {data_dir}")
    master = load_master_status(master_path)
    table = DbfTable(data_dir / "QuikIswl.dbf")
    plans = []
    for spec in policies:
        item = dict(spec)
        item["on_master"] = spec["policy"] in master
        item["current_status"] = master.get(spec["policy"], "")
        plans.append(plan_policy(
            item, chains.get(spec["policy"], []), riders.get(spec["policy"]), premiums, october_mode,
        ))
    return table, plans


def apply_plans(table: DbfTable, plans: list[dict]) -> int:
    """Patch planned numeric fields. Returns the number of fields written."""
    original_header = bytes(table.data[:table.hdr])
    original = bytes(table.data)
    touched: set[int] = set()
    written = 0
    for plan in plans:
        if plan["action"] != "update":
            continue
        for change in plan["changes"]:
            _pos, length, _ftype, decimals = table.fields[change["field"]]
            format_num(change["new"], length, decimals)
    for plan in plans:
        if plan["action"] != "update":
            continue
        for change in plan["changes"]:
            table.set_num(change["index"], change["field"], change["new"])
            touched.add(change["index"])
            written += 1
    if bytes(table.data[:table.hdr]) != original_header:
        raise DbfError("Header changed. That is not allowed.")
    for index in range(table.nrec):
        if index in touched:
            continue
        start = table.record_offset(index)
        if bytes(table.data[start:start + table.rec]) != original[start:start + table.rec]:
            raise DbfError("A non-target record changed. Nothing will be written.")
    return written
