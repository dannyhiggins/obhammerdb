#!/usr/bin/env python3
"""Run five paired query-only comparisons, or analyze an existing run directory.

Uses only the Python standard library. No schema creation, refresh, or Q15.
"""
import argparse
import datetime as dt
import getpass
import html
import json
import math
import os
from pathlib import Path
import re
import statistics as stats
import subprocess
import sys
import tempfile

QUERIES = set(range(1, 23)) - {15}
TIMING = re.compile(r"query (\d+) completed in ([\d.]+) seconds", re.I)


def parse_log(path):
    text = path.read_text(errors="replace")
    pairs = TIMING.findall(text)
    ids = [int(q) for q, _ in pairs]
    if len(ids) != 21 or set(ids) != QUERIES:
        raise ValueError(f"{path.name}: expected exactly Q1–Q22 except Q15")
    if "Skipping Query 15" not in text or "HDB_COMPARISON_COMPLETE" not in text:
        raise ValueError(f"{path.name}: missing skip/completion marker")
    if re.search(r"Error in Virtual User|Query Error|HDB_COMPARISON_FAILED", text, re.I):
        raise ValueError(f"{path.name}: workload error")
    values = {int(q): float(t) for q, t in pairs}
    if any(not math.isfinite(t) or t <= 0 for t in values.values()):
        raise ValueError(f"{path.name}: nonpositive/invalid timing")
    return values


def analyze(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    runs = manifest["runs"]
    if len(runs) != 10 or any(r["status"] != "ok" for r in runs):
        raise ValueError("Report requires ten successful runs; inspect manifest and failed logs")
    groups = {label: {} for label in ("rows", "cols")}
    for run in runs:
        if run["pair"] in groups[run["label"]]:
            raise ValueError("Duplicate pair/endpoint")
        groups[run["label"]][run["pair"]] = parse_log(folder / run["log"])
    if any(set(g) != set(range(1, 6)) for g in groups.values()):
        raise ValueError("Expected five runs per endpoint")
    totals = {k: [sum(g[i].values()) for i in range(1, 6)] for k, g in groups.items()}
    med = {k: stats.median(v) for k, v in totals.items()}
    lines = ["# OceanBase rowstore versus columnstore — five paired runs", "",
             f"Median summed query time: rowstore **{med['rows']:.3f} s**, columnstore **{med['cols']:.3f} s**. "
             f"Ratio of medians: **{med['rows']/med['cols']:.2f}×**; columnstore time reduction: "
             f"**{100*(1-med['cols']/med['rows']):.1f}%**.", "",
             "One VU, one 21-query set per process. Q15 skipped and refresh disabled. "
             "Five pairs use matched seeds with alternating endpoint order. No automatic warm-up; "
             "these are observed endpoint differences, not proof that storage format alone caused them.", "",
             "## Run totals (sum of query timings)", "",
             "| Pair | Rowstore seconds | Columnstore seconds | Row ÷ column |",
             "|---|---:|---:|---:|"]
    for i in range(5):
        lines.append(f"| {i+1} | {totals['rows'][i]:.3f} | {totals['cols'][i]:.3f} | {totals['rows'][i]/totals['cols'][i]:.2f}× |")
    lines += ["", "## Per-query median and range", "",
              "Ratios above 1 favor columnstore. Ranges show min–max across five runs. Median query times need not sum to the median run total.", "",
              "| Query | Row median s | Col median s | Row ÷ col | Row range s | Col range s |",
              "|---|---:|---:|---:|---:|---:|"]
    results = []
    for q in sorted(QUERIES):
        rv = [groups['rows'][i][q] for i in range(1, 6)]
        cv = [groups['cols'][i][q] for i in range(1, 6)]
        r, c = stats.median(rv), stats.median(cv)
        results.append((q, r, c))
        lines.append(f"| Q{q} | {r:.3f} | {c:.3f} | {r/c:.2f}× | {min(rv):.3f}–{max(rv):.3f} | {min(cv):.3f}–{max(cv):.3f} |")
    lines += ["", "## Interpretation", "",
              f"Columnstore has the lower median in {sum(c < r for _, r, c in results)} of 21 queries. "
              f"Rowstore run totals range {min(totals['rows']):.3f}–{max(totals['rows']):.3f} s; "
              f"columnstore totals range {min(totals['cols']):.3f}–{max(totals['cols']):.3f} s.", "",
              "Check replica routing, CPU/RAM, query plans, parallelism, data equality and compaction state before attributing differences to storage. "
              "Five runs are descriptive evidence; this modified workload is not an official TPC-H score. "
              "SQL result equality and actual replica/storage access paths are not validated by these logs.", "",
              "Configuration and execution order are recorded in manifest.json; credentials are excluded."]
    markdown = '\n'.join(lines) + '\n'
    (folder / "report.md").write_text(markdown)
    # Standalone, dependency-free chart plus an escaped copy of the exact table/report.
    maxval = max(max(r, c) for _, r, c in results)
    bars = []
    for q, r, c in results:
        bars.append(f'<div class="query"><strong>Q{q}</strong><div>'
                    f'<div class="bar row" style="width:{100*r/maxval:.3f}%"></div>Row {r:.3f} s'
                    f'<div class="bar col" style="width:{100*c/maxval:.3f}%"></div>Col {c:.3f} s</div></div>')
    (folder / "report.html").write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        '<title>OceanBase TPROC-H comparison</title><style>body{font:16px system-ui;max-width:1000px;margin:30px auto;padding:16px;color:#17212b;background:#fff}'
        '.query{display:grid;grid-template-columns:50px 1fr;gap:12px;margin:12px 0}.bar{height:10px;margin:5px 0}.row{background:#337ab7}.col{background:#bd5b10}'
        'pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px monospace}</style>'
        '<h1>Median query time across five runs</h1><p>Blue: rowstore. Orange: columnstore. Common linear scale; lower is faster. Q15 excluded.</p>'
        + ''.join(bars) + '<h2>Results and comparison table</h2><pre>' + html.escape(markdown) + '</pre>')
    print(f"Reports: {folder / 'report.html'} and {folder / 'report.md'}")


def run(args):
    home = Path(args.hammerdb).resolve()
    executable = home / "hammerdbcli"
    if not executable.is_file():
        raise ValueError(f"Missing {executable}")
    folder = Path(tempfile.mkdtemp(prefix="hammerdb-tpch-", dir="/tmp"))
    folder.chmod(0o700)
    password = os.environ.get("OB_PASSWORD") or getpass.getpass("OceanBase password (both endpoints): ")
    manifest = {"created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "scale_factor": args.scale, "query15": "skipped", "refresh": False,
                "warmup": "none", "runs": []}
    driver = Path(__file__).with_name("compare_run.tcl").resolve()
    env = dict(os.environ, HDB_USER=args.user, HDB_PASSWORD=password,
               HDB_DATABASE=args.database, HDB_SCALE=str(args.scale), TMP=str(folder), TMPDIR=str(folder))
    print(f"Logs and manifest: {folder}", flush=True)
    for pair in range(1, 6):
        for label in (("rows", "cols") if pair % 2 else ("cols", "rows")):
            host = getattr(args, label + '_host')
            port = getattr(args, label + '_port')
            seed = 1000 + pair
            env.update(HDB_HOST=host, HDB_PORT=str(port), HDB_SEED=str(seed))
            name = f"{label}-{pair:02d}.log"
            entry = dict(pair=pair, label=label, host=host, port=port, seed=seed, log=name, status="running")
            manifest['runs'].append(entry)
            (folder / 'manifest.json').write_text(json.dumps(manifest, indent=2))
            print(f"Pair {pair}/5: {label} → {host}:{port}", flush=True)
            try:
                # Pipe output so echoed configuration/error messages can be redacted.
                result = subprocess.run([str(executable), 'auto', str(driver)], cwd=home,
                    env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=args.timeout, text=True, errors='replace')
                output = result.stdout
                entry['exit_code'] = result.returncode
            except subprocess.TimeoutExpired as exc:
                output = exc.stdout or b''
                if isinstance(output, bytes):
                    output = output.decode(errors='replace')
                output += '\nHDB_COMPARISON_FAILED: process timeout\n'
                entry['exit_code'] = -1
            # diset can echo stored credentials; redact raw and quotemeta forms.
            for secret in (password, re.sub(r'([\[\]#$;{}])', r'\\\1', password)):
                if secret:
                    output = output.replace(secret, '[REDACTED]')
            (folder / name).write_text(output)
            try:
                if entry['exit_code'] != 0:
                    raise ValueError(f"CLI exit code {entry['exit_code']}")
                parse_log(folder / name)
                entry['status'] = 'ok'
            except ValueError as exc:
                entry.update(status='failed', error=str(exc))
            (folder / 'manifest.json').write_text(json.dumps(manifest, indent=2))
            if entry['status'] != 'ok':
                raise ValueError(f"Stopped on failed run; inspect {folder / name}")
    analyze(folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('run')
    p.add_argument('--hammerdb', required=True, help='Installed HammerDB directory')
    for label in ('rows', 'cols'):
        p.add_argument('--' + label + '-host', required=True)
        p.add_argument('--' + label + '-port', type=int, default=2883)
    p.add_argument('--user', required=True, help='Exact endpoint username, including tenant/cluster if required')
    p.add_argument('--database', default='tpch')
    p.add_argument('--scale', type=int, required=True)
    p.add_argument('--timeout', type=int, default=7200, help='Maximum seconds per run')
    p = sub.add_parser('analyze')
    p.add_argument('directory', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'run':
            if args.scale <= 0 or args.timeout <= 0 or any(not 1 <= getattr(args, k + '_port') <= 65535 for k in ('rows', 'cols')):
                raise ValueError('Scale/timeout must be positive and ports must be 1–65535')
            run(args)
        else:
            analyze(args.directory)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == '__main__':
    main()
