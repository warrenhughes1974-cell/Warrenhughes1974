# CSO ISWL negative-fund fix

Standalone program that corrects QLAdmin ISWL history in place. It is for the
case where an earlier month was stored as $0.00 and QLAdmin then rolled the
later months forward from that zero.

Copy `cso_iswl_negfund_fix.exe` into the QLAdmin data folder, next to
`QuikIswl.dbf`. Put `negfund_fix_policies.csv` in that same folder. The sample
file in this folder uses fake policy numbers. Build the real list separately
and do not commit it.

## What it changes

Only `QuikIswl.dbf`, and only on policies in the CSV whose group is
`restarted` or `premium_only`.

- `restarted`, default `--october-mode close`: the row in the month of
  `lifepro_fund_date` ends at the signed `lifepro_1031_balance`. That is the
  go-live balance. Cash value is set equal to it. If the fund date is blank,
  the month is October 2026. If that exact day is no longer on the file and
  exactly one row remains in the month, that row is used and the report says
  so. If the date falls in another month, that month is the one that ends at
  the fund, and every later row is rolled from it. A missing month, or several
  rows in the month with no exact date, is left unchanged and named in the
  report.
- On that ending row, cost of insurance, net amount at risk, death benefit,
  and interest stay at the amounts QLAdmin already calculated. A missing
  October or November premium is still credited from premium history, and the
  expense moves by the 3.5 percent load on the premium that was added. The
  converted go-live history is not copied onto the row: its balance matches
  the LifePRO fund, but its cost of insurance and net amount are not the
  QLAdmin amounts.
- `restarted` with `--october-mode open`: the previous behaviour. The LifePRO
  fund is treated as the balance before October, and October's own charges
  are taken off it. Later months chain from that. The fund date is ignored.
- `premium_only`: the prior balance is left as stored, in either mode. A
  missing October or November premium is credited from premium history, and
  later months chain from the new balance.
- `must_not_change` and `exclude_status` are listed in the report and not written.
- At run time the program reads `quikmstr.MSTATUS` and compares it with
  `expected_status` on the policy list. A target is skipped entirely, and
  named in the summary, the log, and `policies.csv`, when its status is
  terminated or otherwise not in force (paid-up, extended term, reduced
  paid-up, or 50 and above), when the status is no longer the one recorded
  on the list, or when the latest ISWL row is a status close-out that
  zeroed the account. It does not guess a surrender, death, or paid-up
  treatment.

Rows before the fund month are not rewritten. In the usual case that leaves
September at the stored zero. No rows are added or deleted. Policy number
and anniversary date are not changed, so the ISWL index key stays valid.
Valuation files (`QuikValf`, the dated valuation copies, `QuikRval`, `QuikTval`)
are not touched. After the history is corrected, rerun valuation in QLAdmin.

The cash value on the ISWL row is set equal to the account balance, which is
how QLAdmin stored it, including when the balance is negative.

## How to run

Dry run (default). Writes a report and does not change data:

```text
cso_iswl_negfund_fix.exe --data C:\path\to\qladmin --policies C:\path\to\negfund_fix_policies.csv --out C:\path\to\report
```

The report folder contains `summary.txt`, `policies.csv`, `changes.csv`
(every changed field, old and new), and `run.log`.

Apply. This refuses to run unless both flags are present. It copies
`QuikIswl.dbf` to `_negfund_backup_YYYYMMDD_HHMMSS` under the data folder,
checks the copy's size and hash, then writes:

```text
cso_iswl_negfund_fix.exe --data C:\path\to\qladmin --policies C:\path\to\negfund_fix_policies.csv --apply --yes
```

The same command with `--october-mode open` uses the LifePRO fund as October's
opening balance instead of its ending balance.

Run the same apply again. It recomputes the rows and should report 0 changes.

Put the backup back:

```text
cso_iswl_negfund_fix.exe --data C:\path\to\qladmin --restore C:\path\to\_negfund_backup_YYYYMMDD_HHMMSS
```

Check the formula against rows QLAdmin already wrote, without changing anything:

```text
cso_iswl_negfund_fix.exe --data C:\path\to\qladmin --policies C:\path\to\negfund_fix_policies.csv --prove
```

If `QuikIswl.dbf` is open in QLAdmin, apply stops and writes nothing.

## Policy file

```text
policy,group,lifepro_1031_balance,lifepro_fund_date,status_review,expected_status,notes
1000000001,restarted,-1000.00,20261014,N,22,Example only
```

`policy` may be 10 digits. The program adds the trailing C used on the ISWL row.
`lifepro_fund_date` is the date on the LifePRO 10/31 fund. The row in that
month ends at `lifepro_1031_balance`. Leave the date blank to use October 2026.
`status_review` Y means the policy is still corrected, and the report flags it,
as long as the policy master still shows `expected_status`.
`expected_status` is the `quikmstr.MSTATUS` value at the time the list was
built. The program reads the master again when it runs.
