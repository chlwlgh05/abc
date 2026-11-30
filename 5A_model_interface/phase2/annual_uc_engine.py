"""One contiguous 2030 OPEN operation horizon with explicit external boundaries."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import json
import math
import resource
from pathlib import Path
from shutil import copy2
from time import perf_counter

import numpy as np
import pandas as pd
import pyomo.environ as pyo
from pyomo.repn import generate_standard_repn
import yaml

from open import Network
from open._helpers import set_active_snapshots, set_args
from open.descriptors import get_switchable_as_dense
from open.module import operation
from research.IR.coal_flex import downward_reserve
from research.IR.portfolio.bess_cyclic import hvdc_headroom, hvdc_zonal
from research.IR.uc48.solver_audit import diagnostics
from research.IR.annual_uc.session5.resource_sensitivity.parameters import apply_coal, read_overlay

REPO = Path(__file__).resolve().parents[6]
IR = REPO / "research/IR"
YEAR = pd.date_range("2030-01-01", periods=8760, freq="h")
FIRST, LAST = YEAR[0], YEAR[-1]
A0_RUN = "fef08deb73a4"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def publish(path, facts):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(facts, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    pending.replace(path)


def stage(root, report):
    """Stage only certified Legacy inputs and independently reconcile the schema load."""
    config_file = IR / "uc48/config_ir_uc48.yaml"
    config = yaml.safe_load(config_file.read_text(encoding="utf-8-sig"))
    config["snapshots"] = {"start": FIRST.date(), "end": (LAST + pd.Timedelta(hours=1)).date(), "inclusive": "left"}
    config["scenario_layers"] = ["BPLE", "end_dates", "policy_2030"]
    base = REPO / "examples/IR/202512"
    sources = {".": base, **{
        name: (config_file.parent / config["input"]["scenarios"][name]).resolve()
        for name in config["scenario_layers"]
    }}
    files = {name: {p.name: sha(p) for p in folder.glob("*.csv")} for name, folder in sources.items()}
    manifest_path = IR / f"portfolio/bess_cyclic/runs/{A0_RUN}/run_manifest.json"
    reference = json.loads(manifest_path.read_text())
    if files != reference["input_sha256"]["common"]:
        raise ValueError("A0 input fingerprints differ from the archived common inputs")
    staged = root / "input"
    staged.mkdir()
    for f in sources["."].glob("*.csv"):
        copy2(f, staged)
        if sha(staged / f.name) != files["."][f.name]:
            raise ValueError(f"Staged input differs: {f.name}")
    config["csv_folder_name"] = str(staged)
    config["scenario_name"] = "annual_a0_p0_development"
    config["input"]["scenarios"] = {name: str(sources[name]) for name in config["scenario_layers"]}
    config["clustering"]["data_folders"] = [str(staged), str(sources["BPLE"])]
    config["operation"].update(step_length=len(YEAR), opt_window_length=1)
    config["clustering"].setdefault("operation", {})["connected_length"] = 365
    config["operation"]["options"].update(reset_step_start=False,
                                           parallel=False, storage_initial_state=None)
    (root / "effective_config.yaml").write_text(yaml.safe_dump(config, allow_unicode=True))
    n = Network()
    n.config = config
    n.set_snapshots(YEAR)
    n = operation.build_ST_model(n, get_clustering=False, call_saved_files=False, skip_info=True)
    set_active_snapshots(n, mode="operation")
    if not n.snapshots.equals(YEAR) or list(n.snapshots_extendable) != [FIRST]:
        raise ValueError("Expected one continuous annual operation period")
    if int(set_args(config, "operation")["connected_length"]) * 24 != len(YEAR):
        raise ValueError("OPEN sub-period length would introduce internal resets")
    path = IR / "annual_uc/data/annual_load.csv"
    panel = pd.read_csv(path, encoding="utf-8-sig")
    timestamps = pd.DatetimeIndex(pd.to_datetime(panel.pop("target_hour_start_kst"), utc=True))
    if not timestamps.tz_convert("Asia/Seoul").tz_localize(None).equals(YEAR):
        raise ValueError("Contract load time index does not match KST annual horizon")
    demand = n.loads_t.p_set
    if len(n.buses) != 11 or set(demand) != set(n.buses.index) or not demand.index.equals(YEAR):
        raise ValueError("Unexpected demand or bus keys")
    expected = panel[[f"open_scenario_load_2030_mw__{b}" for b in demand]].to_numpy(float)
    error = float(np.max(np.abs(expected - demand.to_numpy(float))))
    if not math.isfinite(error) or error > 1e-7:
        raise ValueError(f"Legacy load differs from the contract panel by {error} MW")
    report.update(input_hashes=files, contract_load_sha256=sha(path),
                  horizon_hours=len(n.snapshots), buses=len(n.buses), operation_periods=1,
                  demand_mwh=float(demand.sum().sum()), peak_mw=float(demand.sum(axis=1).max()),
                  load_contract_max_abs_mw=error)
    return n


def active_assets(n, table, committed=False):
    """Find positive-count records with active dates."""
    assets = {}
    for name, row in getattr(n, table).iterrows():
        if row.nb_0 > 0 and len(row.active_snapshots) and (not committed or row.committable):
            assets[name] = (row, pd.DatetimeIndex(row.active_snapshots))
    return assets


def boundary_requirements(n):
    """Return normalized per-state keys for the explicitly supported P0 policy."""
    req = {}
    for table, subject in (("generators", "Generator"), ("links", "Link")):
        for name, (row, hours) in active_assets(n, table, committed=True).items():
            if hours[0] != FIRST:
                continue
            req[("initial", subject, name, "online_units")] = ("count", FIRST)
            req[("initial", subject, name, "internal_power")] = ("MW", FIRST)
            for dirn in ("up", "down"):
                minimum = math.ceil(float(row[f"min_{dirn}_time"]))
                for offset in range(max(0, minimum - 1)):
                    req[("initial", subject, name, f"{dirn}_locked_{offset}")] = ("count", FIRST)
    for name, (_, hours) in active_assets(n, "storages").items():
        req[("initial", "Storage", name, "soc")] = ("MWh", hours[0])
        req[("terminal", "Storage", name, "soc")] = ("MWh", hours[-1] + pd.Timedelta(hours=1))
    return req


def boundary_values(path, required):
    """Validate evidence, coverage, and boundary instants before building."""
    data = pd.read_csv(path, dtype=str, keep_default_na=False)
    keys = ["boundary_id", "subject_type", "subject_id", "state_name"]
    result = {}
    if data.duplicated(keys).any():
        raise ValueError("Duplicate boundary state")
    for row in data.to_dict("records"):
        key = tuple(row[k] for k in keys)
        if key not in required:
            raise ValueError(f"Unexpected boundary state: {key}")
        unit, when = required[key]
        supplied = pd.Timestamp(row["boundary_timestamp_kst"])
        if (supplied.tzinfo is None or supplied.utcoffset().total_seconds() != 32400
                or supplied.tz_localize(None) != when or row["unit"] != unit):
            raise ValueError(f"Boundary unit or timestamp mismatch: {key}")
        val = float(row["state_value"])
        if not math.isfinite(val) or val < 0 or (unit == "count" and not val.is_integer()):
            raise ValueError(f"Invalid boundary value: {key}")
        if not row["basis"].strip() or row["condition_kind"] != "fixed" or not row["policy_id"].strip():
            raise ValueError(f"Boundary evidence and fixed policy are required: {key}")
        result[key] = val
    if result.keys() != required.keys():
        raise ValueError(f"Boundary inputs missing {len(required.keys() - result.keys())} required keys")
    return result


def fix_checked(var, value):
    if ((var.lb is not None and value < var.lb - 1e-8)
            or (var.ub is not None and value > var.ub + 1e-8)
            or (var.fixed and abs(pyo.value(var) - value) > 1e-8)):
        raise ValueError(f"Boundary value violates {var.name} bounds or existing pin")
    var.fix(value)


def add_boundary_rows(n, states):
    """Replace the archived periodic boundary with fixed, non-cyclic P0 states."""
    m = n.model
    for group in ("generators", "links", "storages"):
        for var in ("status", "p", "state_of_charge"):
            for suffix in ("start_last_constraints", "start_constraints"):
                component = m.component(f"{group}_{var}_{suffix}")
                if component is not None:
                    for row in component.values():
                        if row.index()[-1] != FIRST:
                            raise ValueError("Unexpected internal start reset in annual model")
                        row.deactivate()
    m.annual_history = pyo.ConstraintList()
    for table, subject in (("generators", "Generator"), ("links", "Link")):
        status = m.component(f"{table}_status")
        if status is None:
            continue
        for name, (row, hours) in active_assets(n, table, committed=True).items():
            for scenario in next(iter(status.index_set().subsets())):
                if (scenario, name, hours[0]) not in status:
                    continue
                prefix = ("initial", subject, name)
                if hours[0] == FIRST:
                    k = (scenario, name, FIRST)
                    online = states[(*prefix, "online_units")]
                    power = states[(*prefix, "internal_power")]
                    if online > row.nb_0 or (online == 0 and power != 0):
                        raise ValueError(f"Invalid initial operating state for {name}")
                    fix_checked(m.component(f"{table}_status_start")[k], online)
                    fix_checked(m.component(f"{table}_p_start")[k], power)
                for direction, event in (("up", "status_up"), ("down", "status_down")):
                    minimum = math.ceil(float(row[f"min_{direction}_time"]))
                    events = m.component(f"{table}_{event}")
                    cap = m.component(f"{table}_number_of_operation")[name, FIRST]
                    if hours[0] == FIRST:
                        prior = online if direction == "up" else row.nb_0 - online
                        for offset, t in enumerate(hours[: max(0, minimum - 1)]):
                            locked = states[(*prefix, f"{direction}_locked_{offset}")]
                            if locked > prior:
                                raise ValueError(f"Nonmonotone or excessive initial commitments: {name}")
                            prior = locked
                            if locked:
                                recent = sum(events[scenario, name, s] for s in hours[:offset+1])
                                on = status[scenario, name, t]
                                m.annual_history.add(recent + locked <= (on if direction == "up" else cap - on))
                    if hours[-1] == LAST:
                        for t in hours[max(0, len(hours) - max(0, minimum - 1)):]:
                            fix_checked(events[scenario, name, t], 0)
    soc = m.storages_state_of_charge
    loss = get_switchable_as_dense(n, "Storage", "standing_loss", n.snapshots)
    for (scenario, name, _), start in m.storages_state_of_charge_start.items():
        if ("initial", "Storage", name, "soc") in states:
            hours = n.storages.at[name, "active_snapshots"]
            if hours[0] == FIRST:
                fix_checked(start, states["initial", "Storage", name, "soc"])
    for name, (row, hours) in active_assets(n, "storages").items():
        first, last = hours[0], hours[-1]
        start_soc = states["initial", "Storage", name, "soc"]
        end_soc = states["terminal", "Storage", name, "soc"]
        rating = float(row.p_nom * row.max_hours * row.nb_0)
        if any(not rating * row.e_head_min_pu - 1e-8 <= v <= rating * row.e_head_max_pu + 1e-8
               for v in (start_soc, end_soc)):
            raise ValueError(f"SOC boundary outside operating range: {name}")
        for scenario, asset, t in m.storages_state_of_charge_start:
            if asset != name:
                continue
            if first != FIRST:
                balance = m.storages_state_of_charge_constraints[scenario, name, first]
                balance.set_value((balance.lower, balance.body + (1 - loss.at[first, name]) * start_soc,
                                   balance.upper))
            fix_checked(soc[scenario, name, last], end_soc)


def correct_chronological_shutdown(n):
    """Use the next active hour for the pre-shutdown envelope, never wrap the year."""
    m = n.model
    next_hour = dict(zip(YEAR[:-1], YEAR[1:]))
    g = n.generators
    active = {name: set(times) for name, times in g.active_snapshots.items()}
    maximum, shut = (get_switchable_as_dense(n, "Generator", attr, YEAR)
                     for attr in ("p_max_pu", "ramp_limit_shut_down"))
    for (scenario, name, t), row in m.generators_p_upper_constraints.items():
        old_key = (scenario, name, t)
        if old_key not in m.generators_status_down or g.at[name, "min_up_time"] <= 1:
            continue
        old_var = m.generators_status_down[old_key]
        terms = generate_standard_repn(row.body, compute_values=False)
        if not terms.is_linear() or row.lower is not None or row.upper != 0:
            raise ValueError(f"Unexpected shutdown envelope at {row.name}")
        old_coef = sum(c for v, c in zip(terms.linear_vars, terms.linear_coefs) if v is old_var)
        revised = row.body - old_coef * old_var if old_coef else row.body
        next_t = next_hour.get(t)
        if next_t in active[name]:
            key = (scenario, name, next_t)
            if key not in m.generators_status_down:
                raise ValueError(f"Missing successor shutdown variable: {key}")
            coefficient = float(g.at[name, "p_nom"] * (maximum.at[t, name] - shut.at[next_t, name]))
            revised += max(0.0, coefficient) * m.generators_status_down[key]
        if old_coef or next_t in active[name]:
            row.set_value(revised <= 0)


def peak_rss_mib():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--boundaries", type=Path)
    parser.add_argument("--resource-overlay", type=Path, help="Audit an unapproved single-resource sensitivity")
    parser.add_argument("--solve", action="store_true")
    parser.add_argument("--structural-build", action="store_true",
                        help="Build the native annual structure without boundary pins or a solver")
    parser.add_argument("--solver-seconds", type=float, default=300)
    parser.add_argument("--address-limit-gib", type=int)
    args = parser.parse_args()
    if args.resource_overlay and (args.solve or args.structural_build):
        parser.error("Resource overlays are restricted to input preview pending experiment approval")
    overlay = read_overlay(args.resource_overlay)
    if args.structural_build and (args.solve or args.boundaries):
        parser.error("--structural-build cannot be combined with boundaries or a solver")
    if not math.isfinite(args.solver_seconds) or args.solver_seconds <= 0:
        parser.error("--solver-seconds must be finite and positive")
    if args.address_limit_gib:
        limit = args.address_limit_gib * 1024**3
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    args.output.mkdir(parents=True, exist_ok=False)
    report_path = args.output / "test_result.json"
    times = perf_counter()
    report = {"case": "A0-P0", "test_only": True, "solver_requested": args.solve,
              "phase": "preprocessing", "solver_called": False, "assembly_seconds": None, "variables": None,
              "constraints": None, "integer_variables": None, "solver_wall_seconds": None,
              "incumbent": None, "best_bound": None, "actual_mip_gap": None}
    try:
        n = stage(args.output, report)
        report.update(preprocessing_seconds=perf_counter()-times, peak_rss_mib=peak_rss_mib())
        if overlay is not None:
            report.update(case=f"A0-sensitivity-{overlay['experiment_id']}",
                          overlay_sha256=sha(args.resource_overlay), resource=overlay["resource"])
            if overlay["resource"] == "coal":
                report["open_coal_changes"] = apply_coal(n, overlay)
                report.update(phase="sensitivity_input_preview", reason="Experiment approval pending")
            else:
                report.update(phase="sensitivity_model_adapter_pending",
                              reason="Parameters validated; annual resource constraints not connected")
            return
        required = boundary_requirements(n)
        requirements = [{"boundary_id": key[0], "subject_type": key[1], "subject_id": key[2],
                         "state_name": key[3], "unit": unit,
                         "boundary_timestamp_kst": stamp.tz_localize("Asia/Seoul").isoformat()}
                        for key, (unit, stamp) in required.items()]
        pd.DataFrame(requirements).to_csv(args.output / "required_boundary_keys.csv", index=False)
        report["required_boundary_states"] = len(required)
        if args.boundaries is None and not args.structural_build:
            report.update(phase="preprocessed_boundary_blocked", reason="No evidenced annual boundary CSV")
            return
        states = None
        if args.boundaries:
            states = boundary_values(args.boundaries, required)
            for table in (n.generators, n.links):
                for name in ("up_time_before", "down_time_before"):
                    if name in table:
                        table[name] = 0
        report.update(phase="unconditioned_structure_build" if states is None else "assembly",
                      boundary_sha256=sha(args.boundaries) if args.boundaries else None)
        publish(report_path, report)
        begin = perf_counter()
        opts = set_args(n.config, "operation")
        operation.build_model(n, YEAR, n.snapshots_extendable, **dict(opts, mode="operation"))
        if states is not None:
            add_boundary_rows(n, states)
            correct_chronological_shutdown(n)
            downward_reserve.add_headroom(n)
            hvdc_headroom.add_link_headroom(n)
            hvdc_zonal.add_zonal_reserve(n)
        variables = n.model.component_data_objects(pyo.Var)
        counts = [0, 0]
        for var in variables:
            counts[0] += 1
            counts[1] += var.is_integer()
        report.update(phase="structural_only" if states is None else "assembled",
                      assembly_seconds=perf_counter()-begin,
                      variables=counts[0], integer_variables=counts[1],
                      constraints=sum(1 for _ in n.model.component_data_objects(pyo.Constraint, active=True)))
        publish(report_path, report)
        if args.solve:
            opts = {"threads": 6, "parallel": "on", "random_seed": 0, "time_limit": args.solver_seconds,
                    "mip_rel_gap": 0.0, "mip_abs_gap": 20.0}
            report.update(phase="solver", requested_solver_options=opts)
            publish(report_path, report)
            n.opt = pyo.SolverFactory("highs")
            if not n.opt.available(exception_flag=False):
                raise RuntimeError("HiGHS is unavailable")
            report["solver_called"] = True
            publish(report_path, report)
            begin = perf_counter()
            try:
                with (args.output / "solver.log").open("w") as log, redirect_stdout(log), redirect_stderr(log):
                    n.results = n.opt.solve(n.model, options=opts, load_solutions=False, tee=True)
            finally:
                report["solver_wall_seconds"] = perf_counter()-begin
            report.update(diagnostics(n))
            report["phase"] = "solver_finished_unverified"
    except Exception as error:
        report.update(error=type(error).__name__, reason=str(error))
        raise
    finally:
        report.update(peak_rss_mib=peak_rss_mib(), wall_seconds=perf_counter()-times)
        publish(report_path, report)


if __name__ == "__main__":
    main()
