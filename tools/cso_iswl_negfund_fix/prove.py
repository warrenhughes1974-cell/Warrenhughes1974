"""Score the monthly formula against rows QLAdmin already wrote.

Read only. A miss here means we do not understand that row, so the fix
must not guess it.
"""
from __future__ import annotations

from pathlib import Path

from calc import (
    attained_age,
    cost_of_insurance,
    death_benefit,
    discount,
    era_rate,
    expense,
    interest,
    monthly_fee,
    money,
    net_amount_at_risk,
    pick_guar_rate,
)
from dbfio import DbfTable
from engine import load_coi, load_riders, norm_policy, parse_date, ymd


def _score() -> dict:
    return {"n": 0, "exact": 0, "within_cent": 0}


def _add(bucket: dict, actual: float, predicted: float) -> None:
    bucket["n"] += 1
    gap = abs(actual - predicted)
    if gap <= 0.005:
        bucket["exact"] += 1
    if gap <= 0.015:
        bucket["within_cent"] += 1


def _line(name: str, bucket: dict) -> str:
    if not bucket["n"]:
        return f"{name}: no rows"
    exact = 100.0 * bucket["exact"] / bucket["n"]
    close = 100.0 * bucket["within_cent"] / bucket["n"]
    return (
        f"{name}: {bucket['exact']}/{bucket['n']} exact ({exact:.2f}%), "
        f"{bucket['within_cent']}/{bucket['n']} within one cent ({close:.2f}%)"
    )


def prove(data_dir: Path, groups: dict[str, str] | None = None) -> str:
    """groups maps policy -> restarted / must_not_change / exclude_status / premium_only."""
    riders = load_riders(data_dir / "quikridr.dbf")
    coi = load_coi(data_dir / "QuikCoi.dbf")
    table = DbfTable(data_dir / "QuikIswl.dbf")
    chains: dict[str, list[dict]] = {}
    for index in range(table.nrec):
        if table.deleted(index):
            continue
        policy = norm_policy(table.get(index, "MPOLICY"))
        chains.setdefault(policy, []).append({
            "ann": ymd(table.get(index, "MLASTANNV")),
            "proc": ymd(table.get(index, "MPROCDATE")),
            "month": int(table.get_num(index, "MMONTH")),
            "bal": table.get_num(index, "MACCTBAL"),
            "cash": table.get_num(index, "MCASHVAL"),
            "prem": table.get_num(index, "MPREMIUMS"),
            "exp": table.get_num(index, "MEXP"),
            "mint": table.get_num(index, "MINT"),
            "db": table.get_num(index, "MDB"),
            "nar": table.get_num(index, "MNAR"),
            "coi": table.get_num(index, "MCOI"),
            "loan": table.get_num(index, "MLOANBAL"),
            "surr": table.get_num(index, "MSURR"),
        })
    for rows in chains.values():
        rows.sort(key=lambda item: item["ann"])

    labels = ("restarted", "must_not_change", "positive", "all")
    fields = ("identity", "cash", "db", "nar", "coi", "exp", "interest")
    stats = {label: {field: _score() for field in fields} for label in labels}
    misses: list[str] = []

    for policy, rows in chains.items():
        rider = riders.get(policy)
        if rider is None:
            continue
        group = (groups or {}).get(policy, "")
        label = group if group in {"restarted", "must_not_change"} else ""
        key = (rider["plan"], rider["gender"], rider["uw"], rider["age"])
        grid = coi.get(key, {})
        fee = monthly_fee(rider["annl"])
        for pos in range(1, len(rows)):
            cur = rows[pos]
            prev = rows[pos - 1]
            if cur["ann"] < "20261001" or cur["proc"] < "20261101":
                continue
            prior = prev["bal"]
            fund = prior if prior > 0 else 0.0
            end = money(prior + cur["prem"] - cur["exp"] - cur["coi"] + cur["mint"] - cur["surr"])
            age = attained_age(rider["age"], cur["month"])
            db = death_benefit(rider["face"], fund, age)
            guar = pick_guar_rate(cur["db"], fund, cur["nar"]) or era_rate(rider["eff"])
            nar = net_amount_at_risk(cur["db"], fund, guar)
            duration = (cur["month"] - 1) // 12 if cur["month"] > 0 else 0
            per_thousand = 0.0
            band = grid.get(duration // 10)
            if band is not None:
                per_thousand = band[duration % 10]
            coi_amt = cost_of_insurance(cur["nar"], per_thousand) if per_thousand else None
            fee_used = fee if fee > 0 else 2.08
            exp_amt = expense(fee_used, cur["prem"])
            this_day = parse_date(cur["ann"])
            prev_day = parse_date(prev["ann"])
            days = (this_day - prev_day).days if this_day and prev_day else 0
            base = prior + cur["prem"] - cur["exp"] - cur["coi"] - max(cur["loan"], prev["loan"])
            credited = interest(base, days)
            row_labels = ["all"]
            if label:
                row_labels.append(label)
            elif fund > 0 or prior > 0:
                row_labels.append("positive")
            pairs = {
                "identity": (cur["bal"], end),
                "cash": (cur["cash"], cur["bal"]),
                "db": (cur["db"], db),
                "nar": (cur["nar"], nar),
                "exp": (cur["exp"], exp_amt),
                "interest": (cur["mint"], credited),
            }
            if coi_amt is not None:
                pairs["coi"] = (cur["coi"], coi_amt)
            for name, (actual, predicted) in pairs.items():
                for row_label in row_labels:
                    _add(stats[row_label][name], actual, predicted)
            if label == "restarted" and len(misses) < 40:
                for name, (actual, predicted) in pairs.items():
                    if abs(actual - predicted) > 0.015:
                        misses.append(
                            f"{policy} {cur['ann']} {name} stored {actual:.2f} formula {predicted:.2f}"
                        )

    lines = [
        "QLAdmin monthly ISWL formula check (rows dated October 2026 or later, processed on or after 11/7/2026).",
        "Exact means to the cent. Within one cent is the rounding tolerance.",
        "",
    ]
    for label in labels:
        lines.append(label)
        for field in fields:
            lines.append("  " + _line(field, stats[label][field]))
        lines.append("")
    if misses:
        lines.append("Restarted rows off by more than one cent:")
        lines.extend(misses)
    else:
        lines.append("Restarted rows: no field off by more than one cent.")
    lines.append("")
    lines.append(
        "Discount used for net amount at risk is whichever of 11, 9, 5, and 4.5 percent "
        "reproduces the stored net amount. Cost of insurance uses the QuikCoi duration rate. "
        f"One-month 11 percent discount factor is {discount(0.11):.6f}."
    )
    return "\n".join(lines) + "\n"
