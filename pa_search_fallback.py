"""Simulate a missing IHP operating point and cache converged rows on the board."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
from shlex import quote
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np

from pa_load_pull.dataset import evaluate, load
from pa_load_pull.ngspice_pa import NgspicePA
from pa_load_pull.search import constraint_mask, load_points, rank_loads
from pa_load_pull.surrogate import Surrogate
from pa_load_pull.sweep import impedance, in_domain


def simulate(root, operating_point, minimum):
    results = root / "pa_load_pull/results"
    saved, _, _, metadata = load(results / "ihp_load_pull.h5")
    domain = metadata["domain"]
    gamma_max = domain["gamma_max"]
    simulator = NgspicePA(
        str(root / "work/ngspice-build/install/bin/ngspice"),
        root / "work/pa/ihp-models",
        workers=6,
    )
    if simulator.provenance != metadata["provenance"]:
        raise ValueError("The ngspice setup must match the IHP sweep simulator and model files.")

    sampled = np.unique(saved[:, 3:], axis=0)
    broad_pool = load_points(operating_point, gamma_max, pool_power=7)[:, 3:]
    pools = [sampled, broad_pool]
    method = "direct ngspice search"
    checkpoint = results / "ihp_surrogate.pt"
    if checkpoint.is_file() and in_domain([*operating_point, 0, 0], domain)[0]:
        model = Surrogate.read(checkpoint)
        if model.metadata["dataset_id"] != metadata["dataset_id"]:
            raise ValueError("The IHP ensemble must match the saved sweep.")
        pool = load_points(operating_point, gamma_max, pool_power=10)
        candidates = rank_loads(model, pool, 8, "pae_pct", 1.5, minimum, None)
        candidates += rank_loads(model, pool, 4, "output_power_dbm", 1.5, None, None)
        if candidates:
            pools.append(np.array([[c["point"]["gamma_real"], c["point"]["gamma_imag"]] for c in candidates]))
            method = "ensemble-guided ngspice search"

    gammas = np.unique(np.vstack(pools), axis=0)
    points = np.column_stack((np.tile(operating_point, (len(gammas), 1)), gammas))
    values, _, errors = evaluate(simulator, points)
    feasible = np.flatnonzero(constraint_mask(values, minimum, None))
    if len(feasible):
        best = feasible[np.argmax(values[feasible, 1])]
        gamma = complex(*gammas[best])
        angles = np.angle(gamma) + np.deg2rad(np.arange(-8, 9))
        radii = np.unique(np.clip(np.r_[abs(gamma) + 0.005 * np.arange(-4, 5), gamma_max], 0, gamma_max))
        refined = (radii[:, None] * np.exp(1j * angles)).ravel()
        existing = gammas[:, 0] + 1j * gammas[:, 1]
        refined = refined[np.min(abs(refined[:, None] - existing), axis=1) > 1e-10]
        if len(refined):
            new_points = np.column_stack((np.tile(operating_point, (len(refined), 1)), refined.real, refined.imag))
            new_values, _, new_errors = evaluate(simulator, new_points)
            points = np.vstack((points, new_points))
            values = np.vstack((values, new_values))
            errors += new_errors

    valid = np.isfinite(values).all(axis=1)
    if not valid.any():
        reason = next((error.splitlines()[0] for error in errors if error), "Invalid simulation outputs.")
        raise ValueError(f"No loads converged for this operating point. {reason}")
    loads = impedance(points[valid, 3] + 1j * points[valid, 4])
    rows = [
        (*operating_point.tolist(), float(load_z.real), float(load_z.imag), *target.tolist())
        for load_z, target in zip(loads, values[valid], strict=True)
    ]
    report = {
        "operating_point": operating_point.tolist(),
        "search_minimum_output_dbm": minimum,
        "method": method,
        "reference_ohm": domain["reference_ohm"],
        "gamma_max": gamma_max,
        "simulator": simulator.provenance,
        "tested": len(points),
        "converged": len(rows),
    }
    return metadata["dataset_id"], report, rows


def append_rows(database, base_id, report, rows):
    with closing(sqlite3.connect(database)) as db, db:
        parent, simulator, reference = db.execute(
            "SELECT dataset_id, simulator, reference_ohm FROM source"
        ).fetchone()
        db.execute("""
            CREATE TABLE IF NOT EXISTS sweep_extension (
                original_id TEXT NOT NULL, report_sha256 TEXT NOT NULL, metadata_json TEXT NOT NULL
            )
        """)
        first_extension = db.execute(
            "SELECT original_id FROM sweep_extension ORDER BY rowid LIMIT 1"
        ).fetchone()
        if (first_extension[0] if first_extension else parent) != base_id or (
            simulator != report["simulator"]["backend"] or reference != report["reference_ohm"]
        ):
            raise ValueError("The board's cache does not match the Falcomm IHP sweep.")

        if db.execute(
            """SELECT 1 FROM sweep WHERE ABS(frequency_ghz - ?) <= 1e-9
                   AND ABS(input_power_dbm - ?) <= 1e-9 AND ABS(supply_v - ?) <= 1e-9 LIMIT 1""",
            report["operating_point"],
        ).fetchone():
            return None

        next_id = db.execute("SELECT COALESCE(MAX(point_id), -1) + 1 FROM sweep").fetchone()[0]
        db.executemany(
            "INSERT INTO sweep VALUES (?,?,?,?,?,?,?,?,?)",
            ((point_id, *row) for point_id, row in enumerate(rows, start=next_id)),
        )
        body = json.dumps({"report": report, "rows": rows}, allow_nan=False, sort_keys=True)
        digest = sha256(body.encode()).hexdigest()
        db.execute(
            "INSERT INTO sweep_extension VALUES (?, ?, ?)",
            (parent, digest, json.dumps(report, allow_nan=False)),
        )
        db.execute("UPDATE source SET dataset_id = ?", (sha256(f"{parent}:{digest}".encode()).hexdigest(),))
        return parent


def cache_on_board(board, script, base_id, report, rows):
    adb = ["adb", "-s", board]
    directory = PurePosixPath(script).parent
    active = str(directory / "ihp_load_pull.sqlite")
    staged = str(directory / f"ihp-load-pull-{uuid4().hex}.sqlite")
    lock = str(directory / ".ihp-load-pull-update")
    with TemporaryDirectory(prefix="rf-pa-cache-") as scratch:
        snapshot = Path(scratch) / "sweep.sqlite"
        for _ in range(2):
            subprocess.run([*adb, "pull", active, snapshot], check=True, capture_output=True, timeout=15)
            parent = append_rows(snapshot, base_id, report, rows)
            if parent is None:
                return
            try:
                subprocess.run([*adb, "push", snapshot, staged], check=True, capture_output=True, timeout=15)
                command = f"""
                    set -e
                    active={quote(active)}
                    staged={quote(staged)}
                    lock={quote(lock)}
                    mkdir "$lock"
                    trap 'rmdir "$lock"' EXIT
                    test "$(sqlite3 "$active" 'SELECT dataset_id FROM source;')" = {quote(parent)}
                    test "$(sqlite3 "$staged" 'PRAGMA quick_check;')" = ok
                    mv "$staged" "$active"
                    printf 'RF_CACHE_UPDATED\n'
                """
                updated = subprocess.run([*adb, "shell", command], capture_output=True, text=True, timeout=15)
                if "RF_CACHE_UPDATED" in updated.stdout.splitlines():
                    return
            finally:
                subprocess.run([*adb, "shell", "rm -f " + quote(staged)], capture_output=True, timeout=10)
    raise ValueError("Could not safely update the board cache. The saved dataset was preserved.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--falcomm-root", type=Path, required=True)
    parser.add_argument("--board", required=True)
    parser.add_argument("--board-script", required=True)
    parser.add_argument("values", type=float, nargs=4)
    args = parser.parse_args()
    point, minimum = np.array(args.values[:3]), args.values[3]
    if not np.isfinite(args.values).all() or min(point[0], point[2]) <= 0:
        parser.error("Frequency and supply must be positive with finite values.")
    try:
        base_id, report, rows = simulate(args.falcomm_root, point, minimum)
        cache_on_board(args.board, args.board_script, base_id, report, rows)
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({key: report[key] for key in ("method", "tested", "converged")}))


if __name__ == "__main__":
    main()
