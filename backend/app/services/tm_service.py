"""Wraps the `polymerase-tm` PyPI package (MIT licensed), which reproduces
NEB's own Tm Calculator (tmcalculator.neb.com) — same nearest-neighbor
thermodynamics plus NEB's per-polymerase buffer/salt corrections, verified
locally against real primer pairs before integrating.
"""
from polymerase_tm import (
    POLYMERASES,
    BUFFERS,
    additive_recommendation,
    calc_nn_raw,
    check_pair,
    list_polymerases,
    owczarzy_correction,
)
from polymerase_tm.core import schildkraut_correction

# The library's own "taq" description is just "Taq DNA Polymerase" — verified
# against a real NEB Tm Calculator screenshot that the actual product name
# NEB displays for that exact buffer (buffer_salt_mM=51, i.e. "standard_taq")
# is "Taq DNA Polymerase with Standard Taq Buffer". Override for display only;
# the underlying `polymerase` key/calculation is unaffected.
DISPLAY_NAME_OVERRIDES = {
    "taq": "Taq DNA Polymerase with Standard Taq Buffer",
}

# NEB's site groups its 22 polymerase products under a handful of "Product
# Group" families before letting you pick the specific kit — mirrored here
# from the library's flat key list so the UI can offer the same two-tier
# Product Group -> Polymerase/Kit selection.
PRODUCT_GROUPS = {
    "q5": "Q5",
    "q5_hot_start": "Q5",
    "q5_master_mix": "Q5",
    "q5u_hot_start": "Q5",
    "q5_blood_direct": "Q5",
    "phusion_hf": "Phusion",
    "phusion_gc": "Phusion",
    "phusion_flex_hf": "Phusion",
    "phusion_flex_gc": "Phusion",
    "taq": "Taq",
    "hot_start_taq": "Taq",
    "crimson_taq": "Taq",
    "hemo_klentaq": "Taq",
    "epimark": "Taq",
    "onetaq": "OneTaq",
    "onetaq_gc": "OneTaq",
    "onetaq_hot_start": "OneTaq",
    "longamp": "LongAmp",
    "longamp_hot_start": "LongAmp",
    "vent": "Vent",
    "deep_vent": "Vent",
    "multiplex": "Multiplex",
}


def polymerase_options():
    """Returns the polymerase list with each entry tagged with its Product
    Group, for the UI's two-tier dropdown."""
    options = []
    for entry in list_polymerases():
        options.append({
            "key": entry["key"],
            "description": DISPLAY_NAME_OVERRIDES.get(entry["key"], entry["description"]),
            "group": PRODUCT_GROUPS.get(entry["key"], "Other"),
            "primer_conc_nM": entry["primer_conc_nM"],
        })
    return options


def _tm_at_conc(seq: str, polymerase: str, primer_conc_nM: float) -> int:
    """Recomputes Tm for a custom primer concentration. The library's public
    `tm()` hardcodes each polymerase's default concentration and has no
    parameter to override it, so this reimplements its few lines of logic
    (same NN model + same per-polymerase salt-correction method) with
    `primer_conc_nM` left as an open input instead of fixed.
    """
    poly = POLYMERASES[polymerase]
    salt = BUFFERS[poly["buffer"]]
    if poly.get("tm_method") == "schildkraut":
        # NEB divides primer concentration by 4 for Phusion (see library's tm()).
        raw = calc_nn_raw(seq, primer_conc_nM / 4)
        return round(schildkraut_correction(raw, salt))
    raw = calc_nn_raw(seq, primer_conc_nM)
    return round(owczarzy_correction(raw, seq, salt))


def _ta_at_conc(seq1: str, seq2: str, polymerase: str, primer_conc_nM: float, dmso_pct: float = 0):
    """Reimplements the library's `ta()` using our concentration-aware Tm."""
    t1 = _tm_at_conc(seq1, polymerase, primer_conc_nM)
    t2 = _tm_at_conc(seq2, polymerase, primer_conc_nM)
    poly = POLYMERASES[polymerase]
    min_tm = min(t1, t2)
    min_len = min(len(seq1.strip()), len(seq2.strip()))

    if poly["ta_rule"] == "phusion":
        result = 0.93 * min_tm + 7.5
    elif min_len >= poly.get("min_len", 8):
        result = min_tm + poly.get("ta_offset", 0)
    else:
        result = min_tm

    result = min(result, poly["ta_cap"])
    result -= 0.6 * dmso_pct
    return round(result), t1, t2


def _check_pair_at_conc(fwd: str, rev: str, polymerase: str, primer_conc_nM: float):
    """Reimplements the library's `check_pair()` (warnings, GC%, compatibility)
    on top of our concentration-aware Tm/Ta, since `check_pair()` itself has
    no way to accept a custom primer concentration either.
    """
    fwd = fwd.strip().upper()
    rev = rev.strip().upper()

    result_ta, t1, t2 = _ta_at_conc(fwd, rev, polymerase, primer_conc_nM)
    diff = abs(t1 - t2)
    gc_f = (fwd.count("G") + fwd.count("C")) / len(fwd) * 100
    gc_r = (rev.count("G") + rev.count("C")) / len(rev) * 100

    warnings = []
    if diff > 5:
        warnings.append(
            f"Tm difference is {diff} degC (> 5 degC). A touchdown protocol "
            f"is strongly recommended."
        )
    elif diff > 3:
        warnings.append(
            f"Tm difference is {diff} degC (> 3 degC). Consider a touchdown "
            f"protocol for better specificity."
        )
    if diff > 2 and diff <= 3:
        warnings.append(
            f"Tm difference is {diff} degC (> 2 degC). Minor mismatch in "
            f"annealing efficiency possible."
        )
    if len(fwd) < 15:
        warnings.append(f"Forward primer is short ({len(fwd)} nt). Risk of non-specific binding.")
    if len(rev) < 15:
        warnings.append(f"Reverse primer is short ({len(rev)} nt). Risk of non-specific binding.")
    if gc_f < 30 or gc_f > 70:
        warnings.append(f"Forward primer GC content ({gc_f:.0f}%) is outside ideal range (30-70%).")
    if gc_r < 30 or gc_r > 70:
        warnings.append(f"Reverse primer GC content ({gc_r:.0f}%) is outside ideal range (30-70%).")

    additive = additive_recommendation(fwd, rev, polymerase=polymerase)

    return {
        "fwd_seq": fwd,
        "rev_seq": rev,
        "fwd_length": len(fwd),
        "rev_length": len(rev),
        "fwd_tm": t1,
        "rev_tm": t2,
        "tm_diff": diff,
        "ta": result_ta,
        "gc_fwd": round(gc_f, 1),
        "gc_rev": round(gc_r, 1),
        "polymerase": polymerase,
        "dmso_pct": 0,
        "compatible": len(warnings) == 0 or all("minor" in w.lower() for w in warnings),
        "warnings": warnings,
        "additive": additive,
    }


def compute_tm(primer1: str, primer2: str, polymerase: str, primer_conc_nM: float = None):
    """primer_conc_nM=None uses the library's own default check_pair() path
    (unchanged, already verified against real NEB output). Passing a value
    switches to the concentration-aware reimplementation above.
    """
    fwd = primer1.strip()
    rev = primer2.strip()
    if primer_conc_nM is None:
        return check_pair(fwd, rev, polymerase=polymerase)
    return _check_pair_at_conc(fwd, rev, polymerase, primer_conc_nM)
