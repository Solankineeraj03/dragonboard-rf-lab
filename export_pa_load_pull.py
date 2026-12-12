"""Export validated Falcomm simulation rows for the DragonBoard's SQLite CLI."""

import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile

import h5py

from pa_load_pull.dataset import load
from pa_load_pull.sweep import impedance


def export(source: Path, output: Path) -> tuple[str, int]:
    if source.resolve() == output.resolve():
        raise ValueError("Use a separate path for the SQLite export")
    points, targets, _, metadata = load(source)
    with h5py.File(source, "r") as dataset:
        point_ids = dataset["point_id"][:][dataset["converged"][:]]

    loads = impedance(points[:, 3] + 1j * points[:, 4])
    dataset_id = metadata["dataset_id"]
    with NamedTemporaryFile(dir=output.parent, delete=False) as temporary:
        staging = Path(temporary.name)
    try:
        with closing(sqlite3.connect(staging)) as db, db:
            db.executescript("""
                CREATE TABLE source (
                    dataset_id TEXT NOT NULL,
                    simulator TEXT NOT NULL,
                    reference_ohm REAL NOT NULL
                );
                CREATE TABLE sweep (
                    point_id INTEGER PRIMARY KEY,
                    frequency_ghz REAL NOT NULL,
                    input_power_dbm REAL NOT NULL,
                    supply_v REAL NOT NULL,
                    load_r_ohm REAL NOT NULL,
                    load_x_ohm REAL NOT NULL,
                    gain_db REAL NOT NULL,
                    pae_pct REAL NOT NULL,
                    output_power_dbm REAL NOT NULL
                );
                CREATE INDEX operating_point ON sweep (frequency_ghz, input_power_dbm, supply_v);
            """)
            db.execute(
                "INSERT INTO source VALUES (?, ?, ?)",
                (dataset_id, metadata["provenance"]["backend"], metadata["domain"]["reference_ohm"]),
            )
            db.executemany(
                "INSERT INTO sweep VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    (int(point_id), *point[:3], load_z.real, load_z.imag, *target)
                    for point_id, point, load_z, target in zip(point_ids, points, loads, targets, strict=True)
                ),
            )
        staging.replace(output)
    finally:
        staging.unlink(missing_ok=True)
    return dataset_id, len(points)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Falcomm HDF5 dataset")
    parser.add_argument("output", type=Path, help="SQLite export path")
    args = parser.parse_args()
    try:
        dataset_id, rows = export(args.source, args.output)
    except (OSError, KeyError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Export failed: {error}\n")
    print(f"Exported {rows} converged simulation rows from {dataset_id} to {args.output}")


if __name__ == "__main__":
    main()
