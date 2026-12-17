# Five paired OceanBase TPROC-H runs

Requires Python 3.8+ and an installed HammerDB CLI with the MySQL TPROC-H
driver. Copy `compare_tpch.py` and `compare_run.tcl` together to the load
generator. No rebuild is required. Stop other HammerDB jobs using the same
installation/configuration before starting: CLI options are persisted by
HammerDB. Existing SSL settings are inherited from that installation.

This uses the MySQL-compatible driver, not the separate OceanBase category.
Supply the exact login accepted by each Cloud endpoint, including
`@tenant#cluster` if needed. Both endpoints must accept the same credentials
and expose the same database/data. Password is prompted without echo, or read
from `OB_PASSWORD`; it is never supplied in a process argument. HammerDB may
persist connection credentials in its own settings; use a dedicated test
installation/account and do not distribute its configuration database.

Build/load data separately on the primary, and wait for replicas and column
conversion/compaction to catch up. This runner never builds/deletes a schema,
executes refresh functions, or executes Q15. It does not force routing or
columnstore access: configure the endpoints and verify actual execution plans
and servers separately. Session/autocommit behavior remains the native driver
behavior. Use a read-only account where supported.

```bash
python3 compare_tpch.py run \
  --hammerdb /home/admin/tools/HammerDB-6.0 \
  --rows-host ROWSTORE_ENDPOINT --rows-port 2883 \
  --cols-host COLUMNSTORE_ENDPOINT --cols-port 2883 \
  --user 'YOUR_EXACT_LOGIN' --database tpch --scale 10
```

Replace every placeholder and use the actual loaded scale factor. Port 2883
is only a default; use each endpoint's real port. Each CLI process has a
two-hour timeout, adjustable with `--timeout SECONDS`.

Five pairs run sequentially: rows/cols, cols/rows, rows/cols, cols/rows,
rows/cols. Each pair uses the same seed, reset in the VU before query
generation. One VU executes one 21-query set per run. There are exactly ten
measured runs and no extra warm-up; warm both endpoints separately beforehand
if measuring warm-cache behavior. Alternating order does not remove all cache
or background-load effects.

Output is a new private `/tmp/hammerdb-tpch-XXXX/` directory, printed at launch:

- `rows-01.log` through `rows-05.log`
- `cols-01.log` through `cols-05.log`
- `manifest.json`: endpoints, scale, seeds, execution order, status
- `report.md`: totals, medians, min/max and per-query ratios
- `report.html`: standalone bar charts and report/table text

CLI output is collected at the end of each run, or on timeout. The runner
stops on an invalid/failed run and does not report a misleading partial result.
Each successful log must contain exactly 21 positive query timings, the Q15
skip message and completion marker. The standard HammerDB temp VU log is
disabled to avoid duplicate logs; the wrapper captures stdout and stderr.

Reanalyze a completed directory:

```bash
python3 compare_tpch.py analyze /tmp/hammerdb-tpch-XXXX
```

Collect the complete directory (review logs for sensitive content first):

```bash
tar -czf /tmp/tpch-comparison.tar.gz -C /tmp hammerdb-tpch-XXXX
```

Provide that archive for a detailed comparison report. All ten real logs are
required. Medians summarize five observations, not statistical certainty;
query-result equivalence is not checked. Q15 is excluded, so results are not
an official full TPC-H benchmark score.
