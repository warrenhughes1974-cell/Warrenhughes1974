"""Simulate one more day of QLAdmin processing on a scratch data folder.

Policy numbers come from --policies or from the scratch files. This script
does not contain a real policy number. It refuses to write a read-only backup.
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
if str(TOOL) not in sys.path:
    sys.path.insert(0, str(TOOL))

from calc import (  # noqa: E402
    attained_age,
    cost_of_insurance,
    death_benefit,
    ending_balance,
    era_rate,
    expense,
    interest,
    money,
    monthly_fee,
    net_amount_at_risk,
    pick_guar_rate,
)
from dbfio import DbfError, DbfTable, assert_writable, format_num  # noqa: E402
from engine import (  # noqa: E402
    load_coi,
    load_policies,
    load_riders,
    norm_policy,
    parse_date,
    ymd,
)

PROCESS_DATE = "20261217"
BLANK_ON_CLOSEOUT = (
    "MACCTBAL", "MSURRCHG", "MCASHVAL", "MGTDCSV", "MLOANBAL", "MPREMIUMS",
    "MINT", "MEXP", "MDB", "MNAR", "MCOI", "MSPRCOI", "MCTRCOI", "MWPRCOI",
    "MADBCOI", "MGIOCOI", "MSUSPENSE", "MUNALLOC",
)


def next_anniversary(yyyymmdd: str) -> str:
    year = int(yyyymmdd[:4])
    month = int(yyyymmdd[4:6]) + 1
    day = int(yyyymmdd[6:8])
    if month == 13:
        month = 1
        year += 1
    while day > 28:
        try:
            datetime(year, month, day)
            break
        except ValueError:
            day -= 1
    return f"{year:04d}{month:02d}{day:02d}"


def _stamp(table: DbfTable, yyyymmdd: str) -> None:
    table.data[1] = int(yyyymmdd[:4]) - 1900
    table.data[2] = int(yyyymmdd[4:6])
    table.data[3] = int(yyyymmdd[6:8])


def _put(table: DbfTable, record: bytearray, name: str, value, kind: str) -> None:
    pos, length, _ftype, decimals = table.fields[name]
    if kind == "num":
        raw = format_num(float(value), length, decimals).encode("ascii")
    elif kind == "date":
        raw = str(value).encode("ascii")
        if len(raw) != length:
            raise DbfError(f"{name} date {value} is not {length} characters")
    elif kind == "char":
        raw = str(value).encode("ascii")[:length].ljust(length)
    elif kind == "blank":
        raw = b" " * length
    else:
        raise DbfError(f"unknown field kind {kind}")
    record[pos:pos + length] = raw


def _append(table: DbfTable, record: bytes, yyyymmdd: str) -> None:
    if len(record) != table.rec:
        raise DbfError(f"{table.path.name} record length {len(record)} is not {table.rec}")
    body = table.data[:-1] if table.data[-1:] == b"\x1a" else table.data
    table.data = bytearray(body) + bytearray(record) + b"\x1a"
    table.nrec += 1
    struct.pack_into("<I", table.data, 4, table.nrec)
    _stamp(table, yyyymmdd)


def _write_existing(table: DbfTable, index: int, updates: list[tuple], yyyymmdd: str) -> None:
    record = bytearray(table.record_bytes(index))
    for name, value, kind in updates:
        _put(table, record, name, value, kind)
    start = table.record_offset(index)
    table.data[start:start + table.rec] = record
    _stamp(table, yyyymmdd)


def _row_values(table: DbfTable, index: int) -> dict:
    out = {"index": index}
    for name in (
        "MLASTANNV", "MPROCDATE", "MLOB",
    ):
        out[name] = table.get(index, name).strip()
    out["ann"] = ymd(out["MLASTANNV"])
    for name in (
        "MMONTH", "MACCTBAL", "MCASHVAL", "MGTDCSV", "MLOANBAL", "MPREMIUMS",
        "MINT", "MEXP", "MDB", "MNAR", "MCOI", "MSURR", "MSUMPREM",
    ):
        out[name] = table.get_num(index, name)
    return out


def _qladmin_month(prior: dict, new_ann: str, new_month: int, premium: float, rider: dict, grid: dict) -> dict:
    """One new month from the stored prior, the way the formula check describes it."""
    fund = prior["MACCTBAL"] if prior["MACCTBAL"] > 0 else 0.0
    age = attained_age(rider["age"], new_month)
    db = death_benefit(rider["face"], fund, age)
    guar = pick_guar_rate(prior["MDB"], fund, prior["MNAR"]) or era_rate(rider["eff"])
    nar = net_amount_at_risk(db, fund, guar)
    duration = (new_month - 1) // 12 if new_month > 0 else 0
    per_thousand = 0.0
    band = grid.get(duration // 10)
    if band is not None:
        per_thousand = band[duration % 10]
    if per_thousand <= 0 and prior["MNAR"] > 1.0 and prior["MCOI"] > 0:
        per_thousand = prior["MCOI"] / prior["MNAR"] * 1000.0
    coi = cost_of_insurance(nar, per_thousand) if per_thousand > 0 else prior["MCOI"]
    fee = monthly_fee(rider["annl"])
    if fee <= 0:
        fee = 2.08
    exp = expense(fee, premium)
    this_day = parse_date(new_ann)
    prev_day = parse_date(prior["ann"])
    if this_day is None or prev_day is None:
        raise DbfError(f"Bad anniversary {prior['ann']} -> {new_ann}")
    days = (this_day - prev_day).days
    loan = prior["MLOANBAL"]
    base = prior["MACCTBAL"] + premium - exp - coi - loan
    credited = interest(base, days)
    balance = ending_balance(prior["MACCTBAL"], premium, exp, coi, credited, 0.0)
    gtd = prior["MGTDCSV"]
    return {
        "MACCTBAL": balance,
        "MCASHVAL": balance,
        "MGTDCSV": gtd,
        "MLOANBAL": loan,
        "MPREMIUMS": money(premium),
        "MINT": credited,
        "MEXP": exp,
        "MDB": db,
        "MNAR": nar,
        "MCOI": coi,
        "MSURR": 0.0,
        "MSUMPREM": money(prior["MSUMPREM"] + premium),
        "MMONTH": new_month,
    }


def _gtd_step(chain: list[dict], calculated: dict) -> None:
    if len(chain) < 2:
        return
    last = chain[-1]["MGTDCSV"]
    prev = chain[-2]["MGTDCSV"]
    delta = money(last - prev)
    if last > 0 and prev > 0 and 0 < delta < 10000:
        calculated["MGTDCSV"] = money(last + delta)


def _last_premium(chain: list[dict]) -> float:
    for row in reversed(chain):
        if row["MPREMIUMS"] > 0.005:
            return row["MPREMIUMS"]
    return 0.0


def _closeout(chain: list[dict]) -> bool:
    if len(chain) < 2:
        return False
    prior = chain[-2]["MACCTBAL"]
    last = chain[-1]
    return abs(last["MACCTBAL"]) <= 0.005 and abs(last["MSURR"]) > 0.005 and abs(last["MSURR"] - prior) <= 0.05


def _take(pool: list[dict], picked: list[dict]):
    chosen = {item["policy"] for item in picked}
    for item in pool:
        if item["policy"] not in chosen:
            picked.append(item)
            return item
    return None


def _select(candidates: list[dict]) -> tuple[list[dict], list[dict]]:
    day17 = [item for item in candidates if item["next_ann"] == PROCESS_DATE]
    with_premium = [item for item in candidates if item["premium"] > 0.005 and item["status"] == "22"]
    without = [item for item in candidates if item["status"] == "22"]
    review = [item for item in candidates if item["status_review"]]
    picked: list[dict] = []
    roles: dict[str, str] = {}
    first = _take(day17, picked)
    if first is None:
        raise DbfError("No restarted policy has its next monthiversary on the process date.")
    roles[first["policy"]] = "next monthiversary is the process date"
    paid = _take(with_premium, picked)
    if paid is None:
        raise DbfError("No restarted policy has a premium to post on the new month.")
    roles[paid["policy"]] = "premium paid"
    # A month with no premium. Do not reuse the policy that is being charged.
    quiet_pool = [item for item in without if item is not paid]
    quiet = _take(quiet_pool, picked)
    if quiet is None:
        raise DbfError("No restarted policy is left for a month with no premium.")
    roles[quiet["policy"]] = "no premium"
    flagged = _take(review, picked)
    if flagged is None:
        raise DbfError("No status-review restarted policy is available.")
    roles[flagged["policy"]] = "status review"
    filler = [item for item in candidates if item["status"] == "22" and not item["status_review"]]
    while len(picked) < 5:
        extra = _take(filler, picked)
        if extra is None:
            raise DbfError("Fewer than 5 restarted policies were available.")
        roles[extra["policy"]] = "extra restarted month"
    for item in picked:
        item["roles"] = [roles[item["policy"]]]
        item["charge"] = item["premium"] if item["policy"] == paid["policy"] else 0.0
    used = {item["policy"] for item in picked}
    status_pool = [
        item for item in candidates
        if item["policy"] not in used and item["status"] == "22" and not item["status_review"]
    ]
    if len(status_pool) < 2:
        raise DbfError("Need two active restarted policies for the status-change simulation.")
    death, reduced = status_pool[0], status_pool[1]
    death["new_status"] = "53"
    reduced["new_status"] = "45"
    return picked, [death, reduced]


def _load_chains(table: DbfTable, wanted: set[str]) -> dict[str, list[dict]]:
    chains: dict[str, list[dict]] = {policy: [] for policy in wanted}
    for index in range(table.nrec):
        if table.deleted(index):
            continue
        policy = norm_policy(table.get(index, "MPOLICY"))
        if policy not in wanted:
            continue
        chains[policy].append(_row_values(table, index))
    for rows in chains.values():
        rows.sort(key=lambda item: (item["ann"], item["index"]))
    return chains


def _find_master(table: DbfTable, wanted: set[str]) -> dict[str, int]:
    found = {}
    for index in range(table.nrec):
        if table.deleted(index):
            continue
        policy = norm_policy(table.get(index, "MPOLICY"))
        if policy in wanted and policy not in found:
            found[policy] = index
    return found


def _find_phase1(table: DbfTable, wanted: set[str]) -> dict[str, int]:
    found = {}
    for index in range(table.nrec):
        if table.deleted(index):
            continue
        if int(table.get_num(index, "MPHASE")) != 1:
            continue
        policy = norm_policy(table.get(index, "MPOLICY"))
        if policy in wanted and policy not in found:
            found[policy] = index
    return found


def _last_premium_row(table: DbfTable, wanted: set[str]) -> dict[str, int]:
    found = {}
    for index in range(table.nrec):
        if table.deleted(index):
            continue
        policy = norm_policy(table.get(index, "MPOLICY"))
        if policy in wanted:
            found[policy] = index
    return found


def _append_month(table: DbfTable, chain: list[dict], calculated: dict, new_ann: str, process_date: str) -> None:
    record = bytearray(table.record_bytes(chain[-1]["index"]))
    _put(table, record, "MLASTANNV", new_ann, "date")
    _put(table, record, "MPROCDATE", process_date, "date")
    for name, value in calculated.items():
        _put(table, record, name, value, "num")
    _append(table, record, process_date)


def _append_closeout(table: DbfTable, chain: list[dict], new_ann: str, process_date: str) -> None:
    prior = chain[-1]
    record = bytearray(table.record_bytes(prior["index"]))
    _put(table, record, "MLASTANNV", new_ann, "date")
    _put(table, record, "MPROCDATE", process_date, "date")
    _put(table, record, "MMONTH", prior["MMONTH"] + 1, "num")
    for name in BLANK_ON_CLOSEOUT:
        _put(table, record, name, "", "blank")
    _put(table, record, "MSURR", prior["MACCTBAL"], "num")
    _append(table, record, process_date)


def _append_premium(table: DbfTable, policy: str, source_index: int | None, amount: float, ann: str, process_date: str) -> None:
    if source_index is None:
        record = bytearray(b" " * table.rec)
        _put(table, record, "MPOLICY", policy, "char")
        _put(table, record, "RENEWAL", "R", "char")
        _put(table, record, "MSOURCE", "PAC", "char")
    else:
        record = bytearray(table.record_bytes(source_index))
    _put(table, record, "DATEPAID", process_date, "date")
    _put(table, record, "MPOSTDATE", process_date, "date")
    _put(table, record, "MISWL", ann, "date")
    _put(table, record, "MPAIDTO", ann, "date")
    _put(table, record, "PREMIUM", amount, "num")
    _put(table, record, "MLIFE", amount, "num")
    for name in ("MTERM", "MSUPP", "MANN", "MHEALTH", "XS"):
        _put(table, record, name, 0.0, "num")
    _append(table, record, process_date)


def _check_table(path: Path, expected_rows: int) -> None:
    table = DbfTable(path)
    if table.nrec != expected_rows:
        raise DbfError(f"{path.name} header count {table.nrec} != {expected_rows}")
    if table.data[-1:] != b"\x1a":
        raise DbfError(f"{path.name} is missing the end-of-file marker")
    expected_len = table.hdr + table.nrec * table.rec + 1
    if len(table.data) != expected_len:
        raise DbfError(f"{path.name} length {len(table.data)} != {expected_len}")


def simulate(data: Path, policies_path: Path, out: Path, process_date: str) -> dict:
    assert_writable(data)
    global PROCESS_DATE
    PROCESS_DATE = process_date
    policies = load_policies(policies_path)
    restarted = [item for item in policies if item["group"] == "restarted"]
    wanted = {item["policy"] for item in restarted}
    review = {item["policy"] for item in restarted if item["status_review"]}
    iswl = DbfTable(data / "QuikIswl.dbf")
    master = DbfTable(data / "quikmstr.dbf")
    riders_table = DbfTable(data / "quikridr.dbf")
    premiums = DbfTable(data / "quikprmh.dbf")
    master_index = _find_master(master, wanted)
    chains = _load_chains(iswl, wanted)
    riders = load_riders(data / "quikridr.dbf")
    coi = load_coi(data / "QuikCoi.dbf")
    candidates = []
    for spec in sorted(restarted, key=lambda item: item["policy"]):
        chain = chains.get(spec["policy"]) or []
        if len(chain) < 2 or _closeout(chain):
            continue
        last = chain[-1]
        nxt = next_anniversary(last["ann"])
        if not nxt or nxt in {row["ann"] for row in chain}:
            continue
        if spec["policy"] not in riders or spec["policy"] not in master_index:
            continue
        candidates.append({
            "policy": spec["policy"],
            "status": master.get(master_index[spec["policy"]], "MSTATUS").strip(),
            "status_review": spec["policy"] in review,
            "next_ann": nxt,
            "premium": _last_premium(chain),
            "chain": chain,
        })
    months, status_changes = _select(candidates)
    iswl_before = iswl.nrec
    premium_before = premiums.nrec
    premium_policies = {item["policy"] for item in months if item["charge"] > 0.005}
    premium_rows = _last_premium_row(premiums, premium_policies)
    month_report = []
    for item in months:
        rider = riders[item["policy"]]
        key = (rider["plan"], rider["gender"], rider["uw"], rider["age"])
        calculated = _qladmin_month(
            item["chain"][-1], item["next_ann"], int(item["chain"][-1]["MMONTH"]) + 1,
            item["charge"], rider, coi.get(key, {}),
        )
        _gtd_step(item["chain"], calculated)
        _append_month(iswl, item["chain"], calculated, item["next_ann"], process_date)
        if item["charge"] > 0.005:
            _append_premium(
                premiums, item["policy"], premium_rows.get(item["policy"]),
                item["charge"], item["next_ann"], process_date,
            )
        month_report.append({
            "policy": item["policy"],
            "roles": item["roles"],
            "anniversary": item["next_ann"],
            "process_date": process_date,
            "premium": item["charge"],
            "prior_balance": item["chain"][-1]["MACCTBAL"],
            "balance_before": calculated["MACCTBAL"],
            "status": item["status"],
        })
    phase1 = _find_phase1(riders_table, {item["policy"] for item in status_changes})
    status_report = []
    for item in status_changes:
        if item["policy"] not in phase1:
            raise DbfError(f"{item['policy']} has no phase-1 rider to update")
        _write_existing(master, master_index[item["policy"]], [
            ("MSTATUS", item["new_status"], "char"),
            ("MSTATDATE", process_date, "date"),
        ], process_date)
        _write_existing(riders_table, phase1[item["policy"]], [
            ("MPHSTAT", item["new_status"], "char"),
        ], process_date)
        _append_closeout(iswl, item["chain"], item["next_ann"], process_date)
        status_report.append({
            "policy": item["policy"],
            "from_status": item["status"],
            "to_status": item["new_status"],
            "anniversary": item["next_ann"],
            "process_date": process_date,
            "prior_balance": item["chain"][-1]["MACCTBAL"],
            "account_zeroed": True,
        })
    iswl.save()
    premiums.save()
    master.save()
    riders_table.save()
    _check_table(data / "QuikIswl.dbf", iswl_before + len(months) + len(status_changes))
    _check_table(data / "quikprmh.dbf", premium_before + len(premium_policies))
    report = {
        "process_date": process_date,
        "iswl_rows_appended": len(months) + len(status_changes),
        "premium_rows_appended": len(premium_policies),
        "ntx": (
            "Not rebuilt. The fix reads QuikIswl.dbf directly, so the scratch "
            "index is stale and does not affect this test."
        ),
        "months": month_report,
        "status_changes": status_report,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Simulate one extra QLAdmin processing day on a scratch copy.")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--policies", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--process-date", default=PROCESS_DATE)
    args = parser.parse_args(argv)
    report = simulate(args.data.resolve(), args.policies.resolve(), args.out.resolve(), args.process_date)
    print(f"Appended {report['iswl_rows_appended']} ISWL rows and {report['premium_rows_appended']} premium rows.")
    print(report["ntx"])
    for item in report["months"]:
        print(
            f"month {item['policy']} {item['anniversary']} premium {item['premium']:.2f} "
            f"balance {item['balance_before']:.2f} ({', '.join(item['roles'])})"
        )
    for item in report["status_changes"]:
        print(f"status {item['policy']} {item['from_status']} -> {item['to_status']} {item['anniversary']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
