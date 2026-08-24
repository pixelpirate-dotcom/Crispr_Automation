import re

import pandas as pd

from . import cctop_service, sequence


def _position_from_location(loc: str):
    m = re.search(r":(\d+)", str(loc))
    return int(m.group(1)) if m else None


def _safe_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _safe_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def merge_results(chopchop_df: pd.DataFrame, cctop_targets: list):
    """Combines CHOPCHOP's ranked candidates with CCTop's own independent
    full-sequence scan into one unified table, matched by exact guide
    sequence. Guides CCTop found that CHOPCHOP didn't rank are included too
    (found_by="cctop_only"), not hidden — the whole point of running both
    tools independently instead of only validating CHOPCHOP's picks.
    """
    cctop_by_grna = {}
    for t in cctop_targets:
        cctop_by_grna.setdefault(t["grna"], t)

    rows = []
    seen_grna = set()

    for _, r in chopchop_df.iterrows():
        grna = r.get("gRNA (20-mer)", "")
        seen_grna.add(grna)
        ct = cctop_by_grna.get(grna)
        cr_score = cctop_service.crisprater_score(grna)
        rows.append({
            "grna": grna,
            "pam": r.get("PAM", ""),
            "position": _position_from_location(r.get("Genomic location", "")),
            "strand": r.get("Strand"),
            "in_chopchop": True,
            "chopchop_rank": _safe_int(r.get("Rank")),
            "gc_percent": _safe_float(r.get("GC content (%)")),
            "self_complementarity": _safe_float(r.get("Self-complementarity")),
            "efficiency": _safe_float(r.get("Efficiency")),
            "chopchop_off_targets": _safe_int(r.get("Total OT")),
            "in_cctop": ct is not None,
            "cctop_score": ct["score"] if ct else None,
            "cctop_off_targets": len(ct["off_targets"]) if ct else None,
            "crisprater_score": cr_score,
            "crisprater_label": cctop_service.crisprater_label(cr_score),
            "found_by": "both" if ct else "chopchop_only",
        })

    for t in cctop_targets:
        if t["grna"] in seen_grna:
            continue
        cr_score = cctop_service.crisprater_score(t["grna"])
        rows.append({
            "grna": t["grna"],
            "pam": t["pam"],
            "position": t["position"],
            "strand": t.get("strand"),
            "in_chopchop": False,
            "chopchop_rank": None,
            "gc_percent": round(sequence.gc_percent(t["grna"]), 2),
            "self_complementarity": None,
            "efficiency": None,
            "chopchop_off_targets": None,
            "in_cctop": True,
            "cctop_score": t["score"],
            "cctop_off_targets": len(t["off_targets"]),
            "crisprater_score": cr_score,
            "crisprater_label": cctop_service.crisprater_label(cr_score),
            "found_by": "cctop_only",
        })

    rows.sort(key=lambda row: (row["position"] is None, row["position"]))
    return rows
