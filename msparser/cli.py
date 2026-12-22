"""Command line: convert -> targets -> ingest -> extract -> analyze (+ report)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import analyze as an
from . import report as rp
from .config import load_config
from .convert import convert_all
from .describe import describe_traces
from .detect import load_detected, resolve_resolution, resolve_windows, save_detected
from .extract import compare_windows, extract_file
from .io import find_input, ingest_file, load_samples
from .targets import generate_targets, load_components


def _work(cfg) -> Path:
    p = Path(cfg["paths"]["work_dir"])
    p.mkdir(parents=True, exist_ok=True)
    return p


def cmd_convert(cfg, args):
    recursive = cfg["mode"] == "intensity"
    cmds = convert_all(cfg, dry_run=getattr(args, "dry_run", False), recursive=recursive,
                       folders=cfg["intensity"].get("folders") if recursive else None)
    if getattr(args, "dry_run", False):
        for c in cmds:
            print(" ".join(c))


def cmd_targets(cfg, args=None):
    """Write the proposed target table; edit the 'use' column to confirm."""
    out = _work(cfg) / "targets.csv"
    if out.exists() and not getattr(args, "force", False):
        print(f"{out} exists (kept; use --force to regenerate)")
        return
    t = generate_targets(load_components(cfg["paths"]["components"]), cfg["targets"]["pairs"])
    t.to_csv(out, index=False)
    print(f"{len(t)} targets written to {out}: {t['type'].value_counts().to_dict()}")


def cmd_ingest(cfg, args=None):
    work, mzml_dir = _work(cfg), Path(cfg["paths"]["mzml_dir"])
    dropped, detected = [], {}
    for f in load_samples(cfg)["file"]:
        path = find_input(mzml_dir, f)
        s, detected[f] = ingest_file(path, cfg, work)
        d = s[~s["kept"]].groupby("drop_reason").size().rename("n_scans").reset_index()
        d.insert(0, "file", f)
        dropped.append(d)
        d = detected[f]
        print(f"{f}: {int(s['kept'].sum())}/{len(s)} scans kept | {d['vendor']}, "
              f"{'+' if d['polarity'] > 0 else '-'}, {d['duration_s']:.0f} s, "
              f"{1 / d['scan_interval_s']:.1f} scans/s" if d["n_scans"] > 1 else f"{f}: no usable scan")
    save_detected(work, detected)
    pd.concat(dropped, ignore_index=True).to_csv(work / "scans_dropped.csv", index=False)


def cmd_extract(cfg, args=None):
    work = _work(cfg)
    if not (work / "targets.csv").exists():
        cmd_targets(cfg)
    targets = pd.read_csv(work / "targets.csv")
    known = set(targets["component"])
    traces, summary = [], []
    detected = load_detected(work)
    for s in load_samples(cfg).itertuples(index=False):
        injected = {c.strip() for c in s.components.split(";") if c.strip()} or None
        if injected and not injected <= known:
            raise ValueError(f"{s.file}: unknown components {sorted(injected - known)}")
        t, m = extract_file(s.file, cfg, targets, injected, work,
                            resolve_resolution(cfg, detected.get(s.file)))
        traces.append(t)
        summary.append(m)
    traces = pd.concat(traces, ignore_index=True)
    summary = pd.concat(summary, ignore_index=True)
    traces.to_parquet(work / "traces.parquet", index=False)
    summary.to_parquet(work / "trace_summary.parquet", index=False)
    compare_windows(traces, summary).to_parquet(work / "window_comparison.parquet", index=False)
    n = summary.drop_duplicates(["file", "target_id"])
    print(f"{len(n)} traces; analyzed per ppm setting: "
          f"{summary.groupby('ppm')['analyzed'].sum().astype(int).to_dict()}")


def cmd_analyze(cfg, args=None):
    work, rep = _work(cfg), Path(cfg["paths"]["report_dir"])
    rep.mkdir(parents=True, exist_ok=True)
    traces = pd.read_parquet(work / "traces.parquet")
    summary = pd.read_parquet(work / "trace_summary.parquet")
    comparison = pd.read_parquet(work / "window_comparison.parquet")
    samples = load_samples(cfg)[["file", "reaction", "run_order"]]
    detected = load_detected(work)
    used = [f for f in detected if f in set(samples["file"])]
    cfg["windows"] = resolve_windows(cfg, {f: detected[f] for f in used})
    w = cfg["windows"]
    print(f"time windows: lengths {w['lengths_s']} s, step {w['step_s']:g} s, "
          f"at least {w['min_scans']} scans" + (" (automatic)" if w["source"] else ""))
    (rep / "settings_used.json").write_text(json.dumps({
        "ppm_windows": cfg["extraction"]["ppm_windows"], "windows": w,
        "files": {f: {**detected[f], "resolution": resolve_resolution(cfg, detected[f])} for f in used},
    }, indent=2))
    info, windows = describe_traces(traces, summary, cfg)
    if windows.empty:
        raise SystemExit("no analyzable trace: see trace_summary for flags")
    ppms = cfg["extraction"]["ppm_windows"]
    tables = {k: [] for k in ("trace_results", "global_grid", "global_windows", "group_windows",
                              "validation", "fixed_window", "window_choice", "manual_window_traces",
                              "file_summary", "threshold_points")}
    thresholds = {}
    for ppm in ppms:
        tag = f"ppm{ppm:g}"
        w_raw = windows[windows["ppm"] == ppm].drop(columns="ppm")
        inf = info[info["ppm"] == ppm].drop(columns="ppm")
        tr = traces[traces["ppm"] == ppm].merge(inf[an.TRACE], on=an.TRACE)
        if w_raw.empty:
            continue
        thr = an.derive_thresholds(w_raw, cfg)
        an.set_limits(thr, cfg)
        if thr["n_traces"] < 5:
            print(f"ppm {ppm:g}: the noise model rests on only {thr['n_traces']} trace(s) and is not reliable. "
                  "Check trace_summary for undetected targets, or add acquisitions.")
        print(f"ppm {ppm:g}: RSD limit = {thr['rsd_factor']:g} x noise model ({thr['rsd_factor_source']}); "
              f"slope limit = {thr['slope_limit']:g} % per s ({thr['slope_limit_source']})")
        thresholds[tag] = thr
        win = an.apply_thresholds(w_raw, thr)
        sel = an.select_trace_windows(win)
        grid = an.window_grid(win)
        gbest = an.best_of_grid(grid)
        groups = an.group_level(win, gbest)

        el = win[(win["axis"] == "clock") & win["eligible"]]
        best_rsd = el.groupby(an.TRACE)["rsd"].min().rename("best_rsd").reset_index()
        res = (sel.merge(inf, on=an.TRACE).merge(best_rsd, on=an.TRACE, how="left")
               .merge(summary[summary["ppm"] == ppm].drop(columns="ppm"), on=an.TRACE)
               .merge(samples, on="file", how="left"))
        (rep / f"mixed_model_{tag}.txt").write_text(an.mixed_models(res[res["axis"] == "clock"]))

        manual = cfg.get("manual_windows") or {}
        choice, manual_tr = an.window_choice(tr, thr, gbest, groups, manual, cfg)
        # the points behind the RSD-versus-intensity figure: best window of each trace
        pts = an._best_per_trace(w_raw, thr["reference_length_s"])[
            an.TRACE + ["start", "length", "n", "mean", "rsd", "rel_slope"]]
        pts = pts.merge(summary.loc[summary["ppm"] == ppm, an.TRACE + ["mz"]], on=an.TRACE, how="left")
        per_file = an.file_summary(win, sel, gbest).merge(samples[["file", "reaction"]], on="file", how="left")
        for name, df in (("window_choice", choice), ("manual_window_traces", manual_tr), ("file_summary", per_file), ("threshold_points", pts),
                         ("trace_results", res), ("global_grid", grid), ("global_windows", gbest),
                         ("group_windows", groups), ("validation", an.validate(w_raw, cfg)),
                         ("fixed_window", an.fixed_window_reproducibility(win, sel, gbest))):
            if len(df):
                tables[name].append(df.assign(ppm=ppm))

        long, summ = an.scaled_profiles(tr, inf)
        if len(summ):
            summ.to_csv(rep / f"profile_{tag}.csv", index=False)
            rp.fig_profiles(long, summ, gbest, rep / f"profiles_{tag}.png", manual.get("global"))
        for axis in ("clock", "onset"):
            rp.fig_heatmap(grid, axis, rep / f"stable_pct_{axis}_{tag}.png")
        rp.fig_rsd_intensity(win, thr, rep / f"rsd_vs_intensity_{tag}.png")
        rp.fig_threshold_hists(win, thr, rep / f"threshold_histograms_{tag}.png")
        rp.fig_target_traces(tr, sel, groups, rep / f"traces_{tag}", manual)

    for name, parts in tables.items():
        if parts:
            pd.concat(parts, ignore_index=True).to_csv(rep / f"{name}.csv", index=False)
        elif (rep / f"{name}.csv").exists():
            (rep / f"{name}.csv").unlink()  # e.g. manual windows removed since the last run
    (rep / "thresholds.json").write_text(json.dumps(thresholds, indent=2))
    summary.to_csv(rep / "trace_summary.csv", index=False)
    pd.read_csv(work / "targets.csv").to_csv(rep / "targets.csv", index=False)
    if (work / "scans_dropped.csv").exists():
        pd.read_csv(work / "scans_dropped.csv").to_csv(rep / "scans_dropped.csv", index=False)
    rp.fig_mass_error(traces, ppms, rep / "mass_error.png")

    # effect of the m/z window on the stability results
    if len(comparison) and tables["trace_results"]:
        res = pd.concat(tables["trace_results"], ignore_index=True)
        res = res[res["axis"] == "clock"]
        for label, ppm in (("wide", max(ppms)), ("narrow", min(ppms))):
            r = res[res["ppm"] == ppm][an.TRACE + ["best_rsd", "rsd", "rel_slope", "no_stable_window"]]
            r = r.rename(columns={"best_rsd": f"best_rsd_{label}", "rsd": f"selected_rsd_{label}",
                                  "rel_slope": f"selected_slope_{label}",
                                  "no_stable_window": f"no_stable_window_{label}"})
            comparison = comparison.merge(r, on=an.TRACE, how="left")
        comparison.to_csv(rep / "window_comparison.csv", index=False)

    gw = pd.concat(tables["global_windows"]) if tables["global_windows"] else pd.DataFrame()
    if gw.empty:
        print("no window is stable in any trace: no window is recommended")
    for r in gw.itertuples(index=False):
        ref = "acquisition time" if r.axis == "clock" else "time after signal onset"
        print(f"ppm {r.ppm:g} | {ref}: global window {r.start:g}-{r.start + r.length:g} s, "
              f"stable in {r.pct_all:.0f}% of {r.n_traces} traces")
    print(f"report written to {rep}")


def write_intensity_outputs(cfg) -> dict:
    """Apply the choice of peaks and write the intensity tables. Uses the
    candidates saved by the last run, so it is fast."""
    from . import intensity as it

    work, rep = _work(cfg), Path(cfg["paths"]["report_dir"])
    rep.mkdir(parents=True, exist_ok=True)
    cands = pd.read_parquet(work / "intensity_candidates.parquet")
    files = pd.read_parquet(work / "intensity_files.parquet")
    sel_path = work / "peak_selection.csv"
    selection = pd.read_csv(sel_path) if sel_path.exists() else None
    cands = it.apply_selection(cands, selection, cfg) if len(cands) else cands
    # windows chosen by the user (click in the window plot) replace the most stable one
    wpath, wsel = rep / "intensity_window_means.csv", work / "window_selection.csv"
    if wpath.exists() and len(cands):
        wins = pd.read_csv(wpath)
        choice = pd.read_csv(wsel) if wsel.exists() else None
        cands, wins = it.apply_window_choice(cands, wins, choice, cfg)
        wins.to_csv(wpath, index=False)
    out = it.build_outputs(cands, files)
    cands.to_csv(rep / "intensity_peaks.csv", index=False)
    out["long"].to_csv(rep / "intensity_values.csv", index=False)
    out["matrix"].to_csv(rep / "intensity_matrix.csv", index=False)
    out["matrix_mz"].to_csv(rep / "intensity_matrix_mz_detected.csv", index=False)
    out["matrix_ppm"].to_csv(rep / "intensity_matrix_ppm_error.csv", index=False)
    out["ions"].to_csv(rep / "intensity_ions.csv", index=False)
    files.to_csv(rep / "intensity_files.csv", index=False)
    return dict(candidates=cands, files=files, **out)


def cmd_intensity(cfg, args=None, progress=None, files=None):
    """Intensity extraction: every target ion in every file below the data folder
    (or in the given `files`)."""
    from . import intensity as it

    work, rep = _work(cfg), Path(cfg["paths"]["report_dir"])
    if getattr(args, "jobs", None):
        cfg["intensity"]["jobs"] = args.jobs
    if not (work / "targets.csv").exists():
        cmd_targets(cfg)
    targets = pd.read_csv(work / "targets.csv")
    res = it.run_batch(cfg, targets, progress, files)
    res["candidates"].to_parquet(work / "intensity_candidates.parquet", index=False)
    res["files"].to_parquet(work / "intensity_files.parquet", index=False)
    res["traces"].to_parquet(work / "intensity_traces.parquet", index=False)
    rep.mkdir(parents=True, exist_ok=True)
    res["windows"].to_csv(rep / "intensity_window_means.csv", index=False)
    out = write_intensity_outputs(cfg)
    f, long = out["files"], out["long"]
    n = f["processing"].value_counts().to_dict()
    print(f"{len(f)} file(s): {n.get('processed', 0)} processed, {n.get('cached', 0)} unchanged (reused), "
          f"{n.get('failed', 0)} failed")
    for r in f[f["processing"] == "failed"].itertuples(index=False):
        print(f"  FAILED {r.file}: {r.error}")
    if len(long):
        det = long[long["status"] == "detected"]
        print(f"{len(det)} intensity value(s) for {det['target_id'].nunique()} ion(s); "
              f"{int((det['flags'] != '').sum())} flagged; "
              f"{int((long['status'] == 'not detected').sum())} not detected")
    print(f"tables written to {rep}")


def cmd_folder(args):
    """Intensity extraction of a data folder (and its subfolders): each folder
    keeps its converted files, compound list, settings and results in its own
    MSparser subfolder."""
    from . import folders as fo

    root = Path(args.folder).resolve()
    units = fo.find_units(root, not args.no_subfolders)
    if not units:
        raise SystemExit(f"no raw, mzML or CSV file found in {root}")
    settings = fo.load_settings(root)
    if args.components:  # one compound list for every folder
        for u in units:
            (u / fo.SUB).mkdir(parents=True, exist_ok=True)
            (u / fo.SUB / "components.yaml").write_text(Path(args.components).read_text())
    res = fo.run_all(root, units, settings, convert=not args.no_convert,
                     progress=lambda i, n, f, j, m, name: print(f"[{i}/{n}] {fo.label(f, root)}") if j == 0 else None)
    for r in res.itertuples(index=False):
        print(f"{r.data_folder}: {r.status}" + (f" ({r.message})" if r.message else "")
              + (f" - {r.files} file(s), {r.values} value(s), {r.flagged} flagged" if r.status == "done" else ""))
    print(f"combined tables: {root / fo.SUB / 'results_all'}")


def cmd_run(cfg, args=None):
    cmd_targets(cfg)
    cmd_ingest(cfg)
    cmd_extract(cfg)
    cmd_analyze(cfg)


def cmd_ui(args):
    import subprocess
    import sys

    app = Path(__file__).with_name("app.py")
    # localhost: the interface is reachable from this computer only
    subprocess.run([sys.executable, "-m", "streamlit", "run", str(app), "--server.address=localhost",
                    "--browser.gatherUsageStats=false", "--", args.project])


def main(argv=None):
    p = argparse.ArgumentParser(prog="msparser", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn, hlp in (
        ("convert", cmd_convert, "vendor raw -> centroided mzML"),
        ("targets", cmd_targets, "propose target ions from components"),
        ("ingest", cmd_ingest, "mzML -> Parquet, scan filtering"),
        ("extract", cmd_extract, "extract ion traces and QC flags"),
        ("analyze", cmd_analyze, "thresholds, window selection, report"),
        ("run", cmd_run, "targets + ingest + extract + analyze"),
        ("intensity", cmd_intensity, "intensity extraction of all files below the data folder"),
    ):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("-c", "--config", required=True)
        s.set_defaults(fn=fn)
        if name == "convert":
            s.add_argument("--dry-run", action="store_true", help="print commands only")
        if name == "intensity":
            s.add_argument("--jobs", type=int, default=None, help="parallel processes")
        if name == "targets":
            s.add_argument("--force", action="store_true", help="overwrite targets.csv")
    f = sub.add_parser("folder", help="intensity extraction of a data folder and its subfolders")
    f.add_argument("folder")
    f.add_argument("--no-subfolders", action="store_true")
    f.add_argument("--no-convert", action="store_true", help="use the files already converted")
    f.add_argument("--components", help="compound list (YAML) copied to every folder")
    u = sub.add_parser("ui", help="graphical interface in the browser (needs streamlit)")
    u.add_argument("project", nargs="?", default=".", help="project folder")
    args = p.parse_args(argv)
    if args.cmd == "ui":
        return cmd_ui(args)
    if args.cmd == "folder":
        return cmd_folder(args)
    args.fn(load_config(args.config), args)


if __name__ == "__main__":
    main()
