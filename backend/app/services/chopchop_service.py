import os
import shutil
import subprocess

import pandas as pd

from .. import config


def _select_binary(scoring_method: str):
    # Doench 2016 and Kim 2018 are both computed natively by CHOPCHOP itself,
    # but only under the unpatched Python 2.7 copy (which has Keras/Theano
    # installed for exactly this purpose) — the patched Python 3 copy is used
    # for everything else.
    needs_py27 = scoring_method in ("DOENCH_2016", "KIM_2018")
    if os.path.exists(config.PYBIN_27) and needs_py27:
        return config.PYBIN_27, config.CHOPCHOP_DOENCH_DIR, scoring_method, None
    warning = None
    if needs_py27:
        warning = f"{scoring_method} conda env not found on server — fell back to G_20 (GC content) scoring"
    return config.SYSTEM_PYTHON3, config.CHOPCHOP_PY3_DIR, "G_20", warning


def run_chopchop(run_dir: str, target_fasta: str, target_type: str, nuclease_t_flag: str,
                  pam: str, target_size: int, scoring_method: str):
    pybin, chopchop_dir, scoring, warning = _select_binary(scoring_method)

    out_dir = os.path.join(run_dir, "chopchop_output")
    if os.path.exists(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)

    cmd = [
        pybin, os.path.join(chopchop_dir, "chopchop.py"),
        "-F",
        "-Target", target_fasta,
        "-G", "kphaffii",
        "-o", out_dir,
        "-T", nuclease_t_flag,
        "-v", str(config.CHOPCHOP_MAX_MM),
        "-g", str(target_size),
        "-scoringMethod", scoring,
        "-t", target_type,
        "-rm1perfOff",
        "-BB", config.CHOPCHOP_BACKBONE,
    ]
    if pam != "NGG":
        cmd.extend(["-M", pam])

    result = subprocess.run(cmd, capture_output=True, text=True, cwd=chopchop_dir)

    tsv_path = os.path.join(out_dir, "results_stdout.tsv")
    with open(tsv_path, "w") as f:
        f.write(result.stdout)

    if result.returncode != 0:
        raise RuntimeError(f"CHOPCHOP failed: {result.stderr[-2000:]}")

    return tsv_path, scoring, warning


def parse_chopchop_output(tsv_path: str, pam_length: int = 3, pam_position: str = "3prime") -> pd.DataFrame:
    if not os.path.exists(tsv_path) or os.path.getsize(tsv_path) <= 10:
        return pd.DataFrame()

    df = pd.read_csv(tsv_path, sep="\t")
    if "Target sequence" in df.columns:
        seqs = df["Target sequence"].str.upper()
        if pam_position == "5prime":
            # Cpf1/Cas12: PAM sits before the guide (e.g. TTN + 23nt guide)
            df["PAM"] = seqs.str[:pam_length]
            df["gRNA (20-mer)"] = seqs.str[pam_length:]
        else:
            # Cas9: PAM sits after the guide (e.g. 20nt guide + NGG)
            df["gRNA (20-mer)"] = seqs.str[:-pam_length]
            df["PAM"] = seqs.str[-pam_length:]

    mm_cols = [c for c in df.columns if c.startswith("MM")]
    if mm_cols:
        df["Total OT"] = df[mm_cols].sum(axis=1) - 1

    if "Rank" not in df.columns:
        df.insert(0, "Rank", range(1, len(df) + 1))

    return df


def guide_dicts(df: pd.DataFrame):
    guides = []
    for _, row in df.iterrows():
        guides.append({
            "rank": int(row.get("Rank", 0)),
            "grna": row.get("gRNA (20-mer)", ""),
            "pam": row.get("PAM", ""),
            "genomic_location": row.get("Genomic location"),
            "strand": row.get("Strand"),
            "gc_content": _safe_float(row.get("GC content (%)")),
            "self_complementarity": _safe_float(row.get("Self-complementarity")),
            "efficiency": _safe_float(row.get("Efficiency")),
            "mm0": _safe_int(row.get("MM0")),
            "mm1": _safe_int(row.get("MM1")),
            "mm2": _safe_int(row.get("MM2")),
            "mm3": _safe_int(row.get("MM3")),
            "total_off_targets": _safe_int(row.get("Total OT")),
        })
    return guides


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
