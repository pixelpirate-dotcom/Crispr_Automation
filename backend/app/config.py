import os

DATA_DIR = os.environ.get("CHOPTOP_DATA_DIR", "/data")

GENOME_DIR = os.path.join(DATA_DIR, "genome")
GENOME_FASTA = os.path.join(GENOME_DIR, "kphaffii.fa")
GENOME_GFF = os.path.join(GENOME_DIR, "kphaffii.gff")
EXONS_BED = os.path.join(GENOME_DIR, "kphaffii_exons.bed")
GENES_BED = os.path.join(GENOME_DIR, "kphaffii_genes.bed")
BOWTIE_INDEX = os.path.join(GENOME_DIR, "kphaffii")

# CCTop.py's own --bowtie argument defaults to "./" (relative to wherever it's
# launched from) and silently no-ops its off-target search if bowtie isn't
# found there (via os.popen, which doesn't surface a missing-binary error) —
# must point it at the real system bowtie explicitly.
BOWTIE_BIN_DIR = "/usr/bin"

CHOPCHOP_PY3_DIR = os.path.join(DATA_DIR, "chopchop_py3")
CHOPCHOP_DOENCH_DIR = os.path.join(DATA_DIR, "chopchop_doench")
CCTOP_DIR = os.path.join(DATA_DIR, "CCTopStandalone")

MINICONDA_DIR = os.path.join(DATA_DIR, "miniconda")
PYBIN_27 = os.path.join(MINICONDA_DIR, "envs", "chopchop_py27", "bin", "python")

# Absolute path, not "python3" via PATH: the entrypoint script prepends
# Miniconda's bin dir to PATH for the conda setup step and that PATH change
# persists into this process (it exec's uvicorn right after), so a bare
# "python3" subprocess call would resolve to Miniconda's bare base env
# (no pandas/biopython installed there) instead of the system interpreter
# where requirements.txt was actually pip-installed.
SYSTEM_PYTHON3 = "/usr/bin/python3"

RUNS_DIR = os.path.join(DATA_DIR, "runs")

# Cache dir for CBS 7435's own chromosome/mitochondrion sequences, fetched
# from NCBI once and reused — see services/cbs7435_service.py for why (its
# genome isn't part of NCBI's public "nt" BLAST database).
CBS7435_DIR = os.path.join(DATA_DIR, "cbs7435_genome")

CHOPCHOP_MAX_MM = 3
MAX_TOTAL_MISMATCHES = 4
CORE_LENGTH = 12
MAX_CORE_MISMATCHES = 2

CCTOP_MAX_LEN = 500
CCTOP_OVERLAP = 50

# Reverse-engineered backbone the CHOPCHOP website passes via -BB so that
# locally-computed self-complementarity scores match the hosted tool.
CHOPCHOP_BACKBONE = "AGGCTAGTCCGT"

os.makedirs(RUNS_DIR, exist_ok=True)
