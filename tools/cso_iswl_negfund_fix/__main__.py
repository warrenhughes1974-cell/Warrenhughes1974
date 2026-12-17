"""Correct CSO ISWL rows that were recalculated from a zero fund.

Default is a dry run: it writes a report and does not touch the data.
Writing requires both --apply and --yes, and it backs up QuikIswl.dbf first.
"""
from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from dbfio import (  # noqa: E402
    DbfError,
    assert_writable,
    backup_files,
    backup_stamp,
    file_in_use,
    restore_files,
    sha256_file,
)
from engine import apply_plans, load_policies, plan_all  # noqa: E402
from prove import prove  # noqa: E402

TOOL_VERSION = "1.2.0"


def _log(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for line in lines:
            handle.write(line.rstrip() + "\n")


def _write_reports(out: Path, plans: list[dict], mode: str, october_mode: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with (out / "changes.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["policy", "group", "anniversary", "field", "old", "new"])
        for plan in plans:
            for change in plan["changes"]:
                writer.writerow([
                    plan["policy"], plan["group"], change["ann"], change["field"],
                    f"{change['old']:.2f}", f"{change['new']:.2f}",
                ])
    with (out / "policies.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "policy", "group", "action", "status_review", "premium_credited",
            "premium_oct", "premium_nov", "latest_before", "latest_after",
            "anchor", "fund_date", "reason", "flags", "notes",
            "expected_status", "current_status",
        ])
        for plan in plans:
            before = "" if plan["latest_before"] is None else f"{plan['latest_before']:.2f}"
            after = "" if plan["latest_after"] is None else f"{plan['latest_after']:.2f}"
            writer.writerow([
                plan["policy"], plan["group"], plan["action"],
                "Y" if plan["status_review"] else "N",
                f"{plan['premium_credited']:.2f}",
                f"{plan.get('premium_oct', 0.0):.2f}",
                f"{plan.get('premium_nov', 0.0):.2f}",
                before, after,
                plan.get("anchor") or "",
                plan.get("fund_date") or "",
                plan["reason"], " | ".join(plan["flags"]), plan["notes"],
                plan.get("expected_status") or "",
                plan.get("current_status") or "",
            ])
    updates = [plan for plan in plans if plan["action"] == "update"]
    restarted = [plan for plan in updates if plan["group"] == "restarted"]
    before_total = sum(plan["latest_before"] or 0 for plan in restarted)
    after_total = sum(plan["latest_after"] or 0 for plan in restarted)
    premium = sum(plan["premium_credited"] for plan in updates)
    lines = [
        f"Mode: {mode}",
        f"October mode: {october_mode}",
        f"Policies listed: {len(plans)}",
        f"Policies with changes: {len(updates)}",
        f"Field changes: {sum(len(plan['changes']) for plan in plans)}",
        f"Restarted policies changed: {len(restarted)}",
        f"Restarted latest balance before: {before_total:.2f}",
        f"Restarted latest balance after: {after_total:.2f}",
        f"Restarted latest balance change: {after_total - before_total:.2f}",
        f"Premium credited on policies that will change: {premium:.2f}",
        f"Left unchanged on purpose: {sum(1 for plan in plans if plan['group'] in {'must_not_change', 'exclude_status'})}",
        f"Already correct: {sum(1 for plan in plans if plan['action'] == 'unchanged')}",
        f"Skipped: {sum(1 for plan in plans if plan['action'] == 'skip')}",
    ]
    held = [plan for plan in plans if plan.get("status_hold")]
    lines.append(f"Skipped on status or a zeroed account: {len(held)}")
    for plan in held:
        lines.append(f"  {plan['policy']}: {plan['reason']}")
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Correct ISWL rows that were rolled forward from a zero fund. Dry run unless --apply --yes."
    )
    parser.add_argument("--data", type=Path, default=Path.cwd(), help="QLAdmin data folder")
    parser.add_argument("--policies", type=Path, default=None, help="Policy list CSV")
    parser.add_argument("--out", type=Path, default=None, help="Report folder")
    parser.add_argument("--apply", action="store_true", help="Write QuikIswl.dbf after a verified backup")
    parser.add_argument("--yes", action="store_true", help="Required with --apply")
    parser.add_argument("--restore", type=Path, default=None, help="Copy a backup folder back into --data")
    parser.add_argument("--prove", action="store_true", help="Score the formula against production rows. Writes nothing.")
    parser.add_argument(
        "--october-mode",
        choices=("close", "open"),
        default="close",
        help="close (default): the LifePRO fund is the ending balance of its month. "
        "open: that fund is the balance before October, and October's charges come off it.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    data = args.data.resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = (args.out or (data / f"negfund_fix_out_{stamp}")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    log_path = out / "run.log"
    _log(log_path, [
        f"{datetime.now().isoformat(timespec='seconds')} version {TOOL_VERSION} "
        f"october-mode {args.october_mode} data {data}"
    ])
    try:
        if args.restore:
            assert_writable(data)
            names = restore_files(args.restore.resolve(), data)
            _log(log_path, [f"Restored {', '.join(names)} from {args.restore}"])
            print(f"Restored {', '.join(names)} into {data}")
            return 0
        if args.prove:
            groups = {}
            policy_path = args.policies or (data / "negfund_fix_policies.csv")
            if policy_path.exists():
                for item in load_policies(policy_path):
                    groups[item["policy"]] = item["group"]
            text = prove(data, groups)
            (out / "prove.txt").write_text(text, encoding="utf-8")
            _log(log_path, ["Prove finished. No data files written.", str(out / "prove.txt")])
            print(text)
            return 0
        policy_path = args.policies or (data / "negfund_fix_policies.csv")
        if not policy_path.exists():
            raise DbfError(f"Policy list not found: {policy_path}")
        policies = load_policies(policy_path)
        iswl = data / "QuikIswl.dbf"
        if not iswl.exists():
            raise DbfError(f"QuikIswl.dbf not found in {data}")
        before_hash = sha256_file(iswl)
        table, plans = plan_all(data, policies, args.october_mode)
        mode = "apply" if args.apply else "dry-run"
        _write_reports(out, plans, mode, args.october_mode)
        updates = sum(1 for plan in plans if plan["action"] == "update")
        fields = sum(len(plan["changes"]) for plan in plans)
        held = [plan for plan in plans if plan.get("status_hold")]
        _log(log_path, [f"{mode}: {updates} policies, {fields} fields. Report in {out}"])
        _log(log_path, [f"Skipped on status or a zeroed account: {len(held)}"])
        for plan in held:
            _log(log_path, [f"SKIP {plan['policy']}: {plan['reason']}"])
        if not args.apply:
            after_hash = sha256_file(iswl)
            if after_hash != before_hash:
                raise DbfError("Dry run changed QuikIswl.dbf. That should be impossible.")
            print(f"Dry run. {updates} policies would change, {fields} fields. Nothing written.")
            print(f"Report: {out}")
            return 0
        if fields == 0:
            after_hash = sha256_file(iswl)
            if after_hash != before_hash:
                raise DbfError("No-change apply rewrote QuikIswl.dbf.")
            print("Already correct. 0 changes. Nothing written.")
            print(f"Report: {out}")
            return 0
        if not args.yes:
            raise DbfError("Refusing to write. Pass --apply and --yes together.")
        assert_writable(data)
        busy = file_in_use(iswl)
        if busy:
            raise DbfError(busy)
        backup = data / f"_negfund_backup_{backup_stamp()}"
        hashes = backup_files([iswl], backup)
        _log(log_path, [f"Backup {backup} sha256 {hashes['QuikIswl.dbf']}"])
        written = apply_plans(table, plans)
        table.save()
        _log(log_path, [f"Wrote {written} fields to {iswl}"])
        print(f"Applied {written} field changes to {iswl.name}. Backup: {backup}")
        print(f"Report: {out}")
        return 0
    except DbfError as exc:
        _log(log_path, [f"ERROR: {exc}"])
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
