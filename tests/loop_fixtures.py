"""
Purpose: Shared builders for the lab-in-the-loop tests: a result table in the
         plate_viability format, and (further down) a temporary project with
         its record, a data root and a loop. Everything is made under a
         temporary folder; nothing here reads or writes a real data root.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A temporary folder from pytest.
Output: Files under that folder.
"""

from __future__ import annotations

import csv
from pathlib import Path

from murmurent.core import assay_format as af

HEADER = ["memo", "sample_id", "role", "dose_uM", "measure", "raw_value", "raw_unit", "value",
          "unit", "censor", "plate", "well", "run_id", "instrument", "bio_rep", "tech_rep",
          "qc", "performed_by", "performed_on", "note"]

#: Hand-worked control readings. Negative (vehicle): mean 100, sample sd 10.
#: Positive (kill): mean 10, sample sd 2. Z prime = 1 - 3 (10 + 2) / 90 = 0.6.
#: Coefficient of variation of the negative control = 10 / 100 = 0.1.
NEG = (100.0, 110.0, 90.0)
POS = (10.0, 12.0, 8.0)


def shipped(name: str = "plate_viability") -> af.AssayFormat:
    from murmurent.core.commons import commons_root
    found = af.load_format_file(commons_root() / af.SHIPPED_FORMAT_DIR / f"{name}.yaml")
    assert found.ok, found.problems
    return found.format


def row(memo: str = "C01-T1", sample_id: str = "SYNTHETIC_cmpd_01", role: str = "sample",
        dose: float = 10, raw: float | str = 50.0, value: float | str | None = None,
        plate: str = "P1", bio_rep: int = 1, tech_rep: int = 1, qc: str = "pass",
        note: str = "", censor: str = "none", **more: str) -> dict[str, str]:
    if value is None:
        value = round(float(raw) / 100.0, 4) if raw != "" else ""
    out = {
        "memo": memo, "sample_id": sample_id, "role": role, "dose_uM": str(dose),
        "measure": "viability", "raw_value": str(raw), "raw_unit": "RFU", "value": str(value),
        "unit": "fraction_viable" if value != "" else "", "censor": censor, "plate": plate,
        "well": "", "run_id": "SYNTHETIC_run", "instrument": "SYNTHETIC_reader",
        "bio_rep": str(bio_rep), "tech_rep": str(tech_rep), "qc": qc,
        "performed_by": "@bench", "performed_on": "2026-12-01", "note": note,
    }
    out.update(more)
    return out


def plate(memo: str = "C01-T1", plate_id: str = "P1", samples: tuple[str, ...] = ("SYNTHETIC_cmpd_01",),
          neg: tuple[float, ...] = NEG, pos: tuple[float, ...] = POS,
          doses: tuple[float, ...] = (1, 10)) -> list[dict[str, str]]:
    """A whole plate: every sample at every dose, and the two controls."""
    rows = [row(memo, s, dose=d, plate=plate_id, raw=60.0 - 5 * i)
            for s in samples for i, d in enumerate(doses)]
    rows += [row(memo, "SYNTHETIC_vehicle", "negative_control", dose=0, raw=v, plate=plate_id,
                 tech_rep=i) for i, v in enumerate(neg, start=1)]
    rows += [row(memo, "SYNTHETIC_kill", "positive_control", dose=10, raw=v, plate=plate_id,
                 tech_rep=i) for i, v in enumerate(pos, start=1)]
    return rows


def write_table(path: Path, rows: list[dict[str, str]], header: list[str] | None = None) -> Path:
    header = header or HEADER
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return Path(path)
