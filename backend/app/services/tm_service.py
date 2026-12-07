"""Wraps the `polymerase-tm` PyPI package (MIT licensed), which reproduces
NEB's own Tm Calculator (tmcalculator.neb.com) — same nearest-neighbor
thermodynamics plus NEB's per-polymerase buffer/salt corrections, verified
locally against real primer pairs before integrating.
"""
from polymerase_tm import (
    POLYMERASES,
    BUFFERS,
    calc_nn_raw,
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


def gc_clamp_ok(seq: str, last_n: int = 5, min_gc_pct: float = 30.0, from_start: bool = False) -> bool:
    """GC-clamp rule: the primer's 3' base must be G/C, and its last `last_n`
    bases must be >= min_gc_pct GC. `seq` is expected to already be in the
    primer's own 5'->3' orientation (pass the actual primer string) — unless
    from_start=True, for checking a TEMPLATE window that still needs
    reverse-complementing to become the actual primer (e.g. `arm[-n:]` for a
    reverse primer): complementing preserves G<->C membership but flips
    which physical end becomes the primer's 3' end, so the check flips to
    the window's start instead of computing the reverse complement just to
    check a percentage that doesn't care about order.
    """
    if not seq:
        return False
    edge_base = seq[0] if from_start else seq[-1]
    if edge_base not in "GC":
        return False
    tail = seq[:last_n] if from_start else seq[-last_n:]
    if not tail:
        return False
    return (sum(1 for b in tail if b in "GC") / len(tail)) * 100 >= min_gc_pct


def find_length_for_tm(get_window, min_len: int, max_len: int, polymerase: str,
                        primer_conc_nM: float, tm_min: float, tm_max: float,
                        require_gc_clamp: bool = False, clamp_from_start: bool = False):
    """Grows a primer length from min_len to max_len — `get_window(length)`
    returns the bp window to Tm-check at that length (e.g. an arm's first N
    bases) — until its Tm lands inside [tm_min, tm_max]. Tm is the same for
    a window and its reverse complement (same duplex), so callers needing
    the actual reverse-primer sequence do that conversion themselves; this
    only searches for the right length. Falls back to whichever length
    lands closest to the range's midpoint if none land inside it exactly
    (e.g. a GC-content jump skips straight over the window between lengths).

    When require_gc_clamp is set, prefers the shortest in-range length that
    also passes gc_clamp_ok (see clamp_from_start there) over one that
    merely lands in the Tm range — but still returns a Tm-range match (or
    the closest-to-midpoint fallback) rather than nothing if no length
    manages both at once. Returns (length, tm, gc_clamp_ok_for_that_length)
    so the caller can warn when the clamp couldn't actually be satisfied.
    """
    if polymerase not in POLYMERASES:
        raise ValueError(f"Unknown polymerase '{polymerase}'")
    if max_len < min_len:
        raise ValueError(f"Source region is too short for a {min_len}bp+ primer")

    mid = (tm_min + tm_max) / 2
    best_in_range = None
    best_in_range_clamped = None
    best_overall = None
    for length in range(min_len, max_len + 1):
        window = get_window(length)
        tm = _tm_at_conc(window, polymerase, primer_conc_nM)
        clamp_ok = gc_clamp_ok(window, from_start=clamp_from_start)
        in_range = tm_min <= tm <= tm_max
        if in_range:
            if best_in_range is None:
                best_in_range = (length, tm, clamp_ok)
            if clamp_ok and best_in_range_clamped is None:
                best_in_range_clamped = (length, tm, clamp_ok)
        dist = abs(tm - mid)
        if best_overall is None or dist < best_overall[3]:
            best_overall = (length, tm, clamp_ok, dist)

    if require_gc_clamp and best_in_range_clamped is not None:
        return best_in_range_clamped
    if best_in_range is not None:
        return best_in_range
    return best_overall[0], best_overall[1], best_overall[2]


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
    }


def compute_tm(primer1: str, primer2: str, polymerase: str, primer_conc_nM: float = None):
    """primer_conc_nM=None falls back to the polymerase's own default
    concentration (POLYMERASES[polymerase]["conc"]), then always runs the
    concentration-aware reimplementation above — rather than the library's
    own check_pair(), which pulls in primer3's calc_hairpin() and throws for
    any primer over 60bp (real Cas9 junction primers routinely exceed that).
    """
    fwd = primer1.strip()
    rev = primer2.strip()
    conc = primer_conc_nM if primer_conc_nM is not None else POLYMERASES[polymerase]["conc"]
    return _check_pair_at_conc(fwd, rev, polymerase, conc)
