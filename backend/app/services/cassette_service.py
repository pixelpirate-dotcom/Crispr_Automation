from Bio.Seq import Seq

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

# gRNA scaffold - SpCas9 tracrRNA (76bp)
SCAFFOLD = "GTTTTAGAGCTAGAAATAGCAAGTTAAAATAAGGCTAGTCCGTTATCAACTTGAAAAAGTGGCACCGAGTCGGTGC"

# HDV ribozyme (72bp) - defines the precise 3' end of the gRNA
HDV = "TTTTGGCCGGCATGGTCCCAGCCTCCTCGCTGGCGCCGGCTGGGCAACATGCTTCGGCATGGCGAATGGGAC"

CASSETTE_LENGTH = len(HTX1) + 6 + len(HH_FIXED) + 20 + len(SCAFFOLD) + len(HDV)

# Direct Repeat for the Cpf1/PRISM-2 cassette (19bp) — Cpf1 processes its own
# pre-crRNA using this repeat sequence, so unlike Cas9 it needs neither the
# HH ribozyme/RC-linker trick nor a downstream tracrRNA-derived scaffold.
CPF1_DIRECT_REPEAT = "AATTTCTACTGTTGTAGAT"

CPF1_CASSETTE_LENGTH = len(HTX1) + len(CPF1_DIRECT_REPEAT) + 23 + len(HDV)


def build_grna_cassette(protospacer_20: str):
    """Builds the K. phaffii gRNA expression cassette (Cell 10).

    Structure (5' -> 3'):
    HTX1(550bp) + 6bp RC of protospacer + HH(37bp) + protospacer(20bp) + scaffold(76bp) + HDV(72bp)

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
    HTX1(550bp) + Direct Repeat(19bp) + protospacer(23bp) + HDV(72bp)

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
    return forward, CPF1_REVERSE_PRIMER, grna_specific
