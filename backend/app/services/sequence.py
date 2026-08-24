import os
import re

from .. import config

CAS9_SCORING_MAP = {
    "Doench 2016": "DOENCH_2016",
    "Xu 2015": "XU_2015",
    "Moreno-Mateos 2015": "MORENO_MATEOS_2015",
    "G_20 (GC content)": "G_20",
    "None": "G_20",
}

# CHOPCHOP's own native KIM_2018 scoring (confirmed by reading its source)
# only activates when `args.PAM in "TTTN"` (a literal Python substring check)
# and MODE == CPF1 — i.e. PAM must be one of "TTTN", "TTN", "TTT", "TT", "TN",
# "T", "N", "". Anything else silently gets no Kim 2018 score from CHOPCHOP.
KIM_2018_COMPATIBLE_PAMS = "TTTN"

CPF1_SCORING_MAP = {
    "Kim 2018": "KIM_2018",
    "G_20 (GC content)": "G_20",
    "None": "G_20",
}

# The CCTop *website* offers 17 PAM choices, but the downloadable/cloned
# CCTop.py CLI this app actually runs only accepts 7 of them (confirmed by
# reading CCTop.py's own argparse choices list):
#   NGG, NRG, TTTN, NNGRRT, NNNNGATT, NNAGAAW, NAAAAC
# Anything else (including "TTN", which the website supports but the CLI
# doesn't) would make CCTop reject the request outright. So a Cas9/Cpf1 PAM
# chosen in CHOPCHOP is mapped to the closest CCTop-CLI-valid PAM below;
# "exact" entries are a genuine match (NRG's R=A/G wildcard covers NAG),
# the rest are labeled approximations shown to the user.
CCTOP_CLI_PAMS = {"NGG", "NRG", "TTTN", "NNGRRT", "NNNNGATT", "NNAGAAW", "NAAAAC"}

CAS9_CCTOP_PAM_MAP = {
    "NGG": ("NGG", True),
    "NAG": ("NRG", True),    # NRG (R=A/G) already covers NAG exactly
    "NGA": ("NGG", False),   # no CLI equivalent for this variant PAM — approximated
    "NGCG": ("NGG", False),  # no CLI equivalent for this variant PAM — approximated
}

CPF1_CCTOP_PAM_MAP = {
    "TTN": ("TTTN", False),
    "TTTN": ("TTTN", True),
    "YTN": ("TTTN", False),
    "Custom": ("TTTN", False),
}

MODE_TARGET_TYPE = {
    "knock-out": "CODING",
    "knock-in": "CODING",
    "activation": "WHOLE",
    "repression": "WHOLE",
    "nanopore enrichment": "WHOLE",
}


def clean_sequence(raw_sequence: str) -> str:
    return re.sub(r"[^ATCGatcg]", "", raw_sequence).upper()


def gc_percent(seq: str) -> float:
    if not seq:
        return 0.0
    return (seq.count("G") + seq.count("C")) / len(seq) * 100


def build_config(nuclease_family: str, nuclease: str, mode: str, sgrna_length: int,
                  cas9_pam: str, cas9_scoring: str,
                  cpf1_pam: str = "TTN", cpf1_pam_custom: str = None, cpf1_scoring: str = "Kim 2018"):
    warning = None

    if nuclease_family == "Cpf1":
        pam = cpf1_pam_custom.strip().upper() if cpf1_pam == "Custom" and cpf1_pam_custom else cpf1_pam
        scoring = CPF1_SCORING_MAP[cpf1_scoring]

        if scoring == "KIM_2018":
            native_weights = os.path.join(config.CHOPCHOP_DOENCH_DIR, "models", "Seq_deepCpf1_weights.h5")
            pam_ok = pam in KIM_2018_COMPATIBLE_PAMS
            env_ok = os.path.exists(config.PYBIN_27) and os.path.exists(native_weights)
            if not (pam_ok and env_ok):
                scoring = "G_20"
                if not pam_ok:
                    warning = (
                        f"CHOPCHOP's native Kim 2018 scoring only supports PAM values that are substrings "
                        f"of 'TTTN' (i.e. TTTN/TTN) — '{pam}' isn't one, so falling back to G_20 (GC content) scoring"
                    )
                else:
                    warning = "Kim 2018 conda env/weights not found on server — falling back to G_20 (GC content) scoring"

        cctop_pam, cctop_pam_exact = CPF1_CCTOP_PAM_MAP.get(cpf1_pam, ("TTTN", False))
        return {
            "chopchop_t_flag": "3",
            "pam": pam,
            "pam_position": "5prime",
            "scoring_method": scoring,
            "target_size": sgrna_length,
            "cctop_supported": True,
            "cctop_pam": cctop_pam,
            "cctop_pam_exact": cctop_pam_exact,
            "chopchop_target_type": MODE_TARGET_TYPE[mode],
            "warning": warning,
        }

    scoring = CAS9_SCORING_MAP[cas9_scoring]
    t_flag = "1" if nuclease == "CRISPR/Cas9" else "2"
    cctop_pam, cctop_pam_exact = CAS9_CCTOP_PAM_MAP.get(cas9_pam, ("NGG", False))
    return {
        "chopchop_t_flag": t_flag,
        "pam": cas9_pam,
        "pam_position": "3prime",
        "scoring_method": scoring,
        "target_size": sgrna_length,
        "cctop_supported": nuclease == "CRISPR/Cas9",
        "cctop_pam": cctop_pam,
        "cctop_pam_exact": cctop_pam_exact,
        "chopchop_target_type": MODE_TARGET_TYPE[mode],
        "warning": None,
    }


def write_fasta(path: str, name: str, seq: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(f">{name}\n{seq}\n")


def prepare_cctop_fasta(run_dir: str, name: str, seq: str):
    """Mirrors Cell 6a: CCTop has a hard 500bp limit, so long sequences are
    split into overlapping windows rather than truncated."""
    plain_fasta = os.path.join(run_dir, "query.fa")
    write_fasta(plain_fasta, name, seq)

    if len(seq) <= config.CCTOP_MAX_LEN:
        return plain_fasta, 1

    chunked_fasta = os.path.join(run_dir, "query_cctop_chunked.fa")
    chunks = []
    start = 0
    while start < len(seq):
        end = min(start + config.CCTOP_MAX_LEN, len(seq))
        chunks.append((start, end, seq[start:end]))
        if end == len(seq):
            break
        start += config.CCTOP_MAX_LEN - config.CCTOP_OVERLAP

    with open(chunked_fasta, "w") as f:
        for i, (s, e, chunk) in enumerate(chunks):
            f.write(f">{name}_chunk{i}_bp{s}-{e}\n{chunk}\n")

    return chunked_fasta, len(chunks)


def extract_window(seq: str, pos: int, window_size: int):
    half = window_size // 2
    win_start = max(0, pos - half)
    win_end = min(len(seq), win_start + window_size)
    win_start = max(0, win_end - window_size)
    return win_start, win_end, seq[win_start:win_end]
