from Bio.Seq import Seq

from . import tm_service

# HTX1 promoter (550bp) - RNA Pol III promoter for K. phaffii
HTX1 = (
    "TGTTGTAGTTTTAATATAGTTTGAGTATGAGATGGAACTCAGAACGAAGGAATTATCACCAGTTTATATATT"
    "CTGAGGAAAGGGTGTGTCCTAAATTGGACAGTCACGATGGCAATAAACGCTCAGCCAATCAGAATGCAGGAG"
    "CCATAAATTGTTGTATTATTGCTGCAAGATTTATGTGGGTTCACATTCCACTGAATGGTTTTCACTGTAGAA"
    "TTGGTGTCCTAGTTGTTATGTTTCGAGATGTTTTCAAGAAAAACTAAAATGCACAAACTGACCAATAATGTG"
    "CCGTCGCGCTTGGTACAAACGTCAGGATTGCCACCACTTTTTTCGCACTCTGGTACAAAAGTTCGCACTTCC"
    "CACTCGTATGTAACGAAAAACAGAGCAGTCTATCCAGAACGAGACAAATTAGCGCGTACTGTCCCATTCCAT"
    "AAGGTATCATAGGAAACGAGAGTCCTCCCCCCATCACGTATATATAAACACACTGATATCCCACATCCGCTTG"
    "TCACCAAACTAATACATCCAGTTCAAGTTACCTAAACAAATCAAA"
)

# HH (Hammerhead) ribozyme fixed body (37bp) - comes after the 6bp RC linker
HH_FIXED = "CTGATGAGTCCGTGAGGACGAAACGAGTAAGCTCGTC"

# gRNA scaffold - SpCas9 tracrRNA (80bp, including its own trailing polyT
# Pol III terminator) — verified against the real "Template Cas9 gRNA.dna"
# reference file's own official feature boundaries (its "stgRNA" feature is
# annotated as exactly this 80bp span, ending in "...GGTGCTTTT"; its "HDV
# Ribozyme" feature starts immediately after, at "GGCCGGCA...", not at
# "TTTT..." as an earlier, incorrect version of this constant had it).
SCAFFOLD = "GTTTTAGAGCTAGAAATAGCAAGTTAAAATAAGGCTAGTCCGTTATCAACTTGAAAAAGTGGCACCGAGTCGGTGCTTTT"

# HDV ribozyme (68bp) - defines the precise 3' end of the gRNA
HDV = "GGCCGGCATGGTCCCAGCCTCCTCGCTGGCGCCGGCTGGGCAACATGCTTCGGCATGGCGAATGGGAC"

CASSETTE_LENGTH = len(HTX1) + 6 + len(HH_FIXED) + 20 + len(SCAFFOLD) + len(HDV)

# Direct Repeat for the Cpf1/PRISM-2 cassette (19bp) — Cpf1 processes its own
# pre-crRNA using this repeat sequence, so unlike Cas9 it needs neither the
# HH ribozyme/RC-linker trick nor a downstream tracrRNA-derived scaffold.
CPF1_DIRECT_REPEAT = "AATTTCTACTGTTGTAGAT"

CPF1_CASSETTE_LENGTH = len(HTX1) + len(CPF1_DIRECT_REPEAT) + 23 + len(HDV)


def build_grna_cassette(protospacer_20: str):
    """Builds the K. phaffii gRNA expression cassette (Cell 10).

    Structure (5' -> 3'):
    HTX1(550bp) + 6bp RC of protospacer + HH(37bp) + protospacer(20bp) + scaffold(80bp) + HDV(68bp)

    The 6bp RC is the reverse complement of the first 6bp of the protospacer;
    it base-pairs with the protospacer's 5' end so the HH ribozyme folds and
    cleaves precisely at the protospacer start. After both ribozymes
    self-cleave in vivo, a clean 20nt gRNA is released.
    """
    if len(protospacer_20) != 20:
        raise ValueError(f"Protospacer must be exactly 20bp, got {len(protospacer_20)}")

    protospacer_20 = protospacer_20.upper()
    rc_6bp = str(Seq(protospacer_20[:6]).reverse_complement())
    cassette = HTX1 + rc_6bp + HH_FIXED + protospacer_20 + SCAFFOLD + HDV
    return cassette, rc_6bp


def build_cpf1_grna_cassette(protospacer_23: str) -> str:
    """Builds the K. phaffii Cpf1 gRNA expression cassette (PRISM-2 design).

    Structure (5' -> 3'):
    HTX1(550bp) + Direct Repeat(19bp) + protospacer(23bp) + HDV(68bp)

    Same HTX1 promoter and HDV ribozyme as the Cas9 cassette. No HH ribozyme
    or scaffold: Cpf1's own direct repeat handles crRNA processing itself.
    """
    if len(protospacer_23) != 23:
        raise ValueError(f"Protospacer must be exactly 23bp, got {len(protospacer_23)}")

    protospacer_23 = protospacer_23.upper()
    return HTX1 + CPF1_DIRECT_REPEAT + protospacer_23 + HDV


# Reverse primer for the Cpf1/PRISM-2 cassette — the reverse complement of
# the HTX1-tail + Direct Repeat junction. Fixed: identical for every guide,
# since it only anneals to the constant region upstream of where the guide
# varies.
CPF1_REVERSE_PRIMER = "ATCTACAACAGTAGAAATTTTTGATTTG"

# Fixed 3' tail on the Cpf1 forward primer — the first 15bp of HDV, anchoring
# the primer just past the guide into the cassette's constant region again.
CPF1_FWD_PRIMER_SUFFIX = "GGCCGGCATGGTCCC"


def build_cpf1_primers(protospacer_23: str):
    """Builds the three primers used for the Cpf1/PRISM-2 cassette: a
    forward/reverse pair to PCR out the variable region (Direct Repeat +
    guide + start of HDV), plus a guide-specific primer.

    Forward (5' -> 3'): Direct Repeat(19bp) + protospacer(23bp) + HDV start(15bp)
    Reverse (5' -> 3'): fixed CPF1_REVERSE_PRIMER, same for every guide.
    gRNA specific primer (5' -> 3'): reverse complement of the guide itself.
    """
    if len(protospacer_23) != 23:
        raise ValueError(f"Protospacer must be exactly 23bp, got {len(protospacer_23)}")

    protospacer_23 = protospacer_23.upper()
    forward = CPF1_DIRECT_REPEAT + protospacer_23 + CPF1_FWD_PRIMER_SUFFIX
    grna_specific = str(Seq(protospacer_23).reverse_complement())
    return forward, CPF1_REVERSE_PRIMER, grna_specific, None


# Fixed flanks for the Cas9/PRISM-1 primer trio (H576/H577/H578-style, lab's
# own real design) — unlike Cpf1, BOTH the forward and reverse primers vary
# per guide here, because the guide-dependent 6bp RC linker sits right at
# the HTX1/HH-ribozyme junction the reverse primer must span.
CAS9_FWD_HH_ANCHOR_LEN = 20   # last 20bp of HH_FIXED, just before the protospacer
CAS9_FWD_SCAFFOLD_ANCHOR_LEN = 23  # first 23bp of SCAFFOLD, just after the protospacer
CAS9_REV_HTX1_ANCHOR_LEN = 25      # last 25bp of HTX1, just before the RC-6bp linker
CAS9_CONFIRM_HH_ANCHOR_LEN = 3     # last 3bp of HH_FIXED, just before the protospacer


# Confirmation primer's 5' anchor can grow at most this far into HH_FIXED —
# its whole 37bp body, the entire constant region between the guide-
# dependent rc_6bp/HTX1 upstream and the protospacer itself. Growing further
# would mean reading into rc_6bp, which varies per guide.
_CAS9_CONFIRM_MAX_ANCHOR_LEN = len(HH_FIXED)


def build_cas9_primers(protospacer_20: str, target_tm_min: float = None, target_tm_max: float = None,
                        polymerase: str = "q5", primer_conc_nM: float = None):
    """Builds the three primers used for the Cas9/PRISM-1 cassette (corrected
    lab design — an earlier example SOP used shorter anchors, 15/27/28bp,
    which was itself flawed):

    Forward (5' -> 3', 63bp): HH_FIXED tail(20bp) + protospacer(20bp) + SCAFFOLD start(23bp)
    Reverse (5' -> 3', 68bp): reverse complement of
        HTX1 tail(25bp) + rc_6bp(6bp, guide-dependent) + HH_FIXED(37bp, whole thing)
    Confirmation/colony-PCR primer (5' -> 3'): HH_FIXED tail + protospacer(20bp)
        — binds directly to the protospacer itself, unlike Cpf1's reverse-complement version.
        Its 3' end is always the protospacer's own last base (so it never reads past the guide
        into the scaffold, which would defeat its purpose as a guide-specific primer) — the
        HH_FIXED tail is a fixed 3bp anchor by default, or (when target_tm_min/target_tm_max are
        both given) instead grown from the 5' end until its Tm lands in that range.
    """
    if len(protospacer_20) != 20:
        raise ValueError(f"Protospacer must be exactly 20bp, got {len(protospacer_20)}")

    protospacer_20 = protospacer_20.upper()
    rc_6bp = str(Seq(protospacer_20[:6]).reverse_complement())

    forward = HH_FIXED[-CAS9_FWD_HH_ANCHOR_LEN:] + protospacer_20 + SCAFFOLD[:CAS9_FWD_SCAFFOLD_ANCHOR_LEN]
    reverse_sense_window = HTX1[-CAS9_REV_HTX1_ANCHOR_LEN:] + rc_6bp + HH_FIXED
    reverse = str(Seq(reverse_sense_window).reverse_complement())

    confirm_tm = None
    if target_tm_min is not None and target_tm_max is not None:
        conc = primer_conc_nM if primer_conc_nM is not None else tm_service.POLYMERASES[polymerase]["conc"]
        anchor_len, confirm_tm, _ = tm_service.find_length_for_tm(
            lambda n: HH_FIXED[-n:] + protospacer_20,
            CAS9_CONFIRM_HH_ANCHOR_LEN, _CAS9_CONFIRM_MAX_ANCHOR_LEN,
            polymerase, conc, target_tm_min, target_tm_max, require_gc_clamp=True,
        )
    else:
        anchor_len = CAS9_CONFIRM_HH_ANCHOR_LEN
    confirmation = HH_FIXED[-anchor_len:] + protospacer_20
    return forward, reverse, confirmation, confirm_tm
