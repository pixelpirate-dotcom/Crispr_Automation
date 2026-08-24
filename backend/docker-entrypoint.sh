#!/bin/bash
# Idempotent environment setup, ported from the notebook's Cells 1, 3, 4 and 5.
# Runs on every container start; everything is written under $CHOPTOP_DATA_DIR
# (a mounted volume) so it only actually does work once.
set -uo pipefail

DATA_DIR="${CHOPTOP_DATA_DIR:-/data}"
GENOME_DIR="$DATA_DIR/genome"
mkdir -p "$DATA_DIR" "$GENOME_DIR"

clone_from_bitbucket() {
    local workspace=$1 repo=$2 target=$3
    mkdir -p "$target"
    for branch in master main; do
        wget -q "https://bitbucket.org/$workspace/$repo/get/$branch.zip" -O /tmp/bb_dl.zip 2>/dev/null || continue
        unzip -q /tmp/bb_dl.zip -d /tmp/bb_extract 2>/dev/null || continue
        SUBDIR=$(ls /tmp/bb_extract/ | head -1)
        cp -r "/tmp/bb_extract/$SUBDIR/." "$target/"
        rm -rf /tmp/bb_extract /tmp/bb_dl.zip
        return 0
    done
    rm -f /tmp/bb_dl.zip
    return 1
}

echo "=== [1/6] Cloning CCTop + CHOPCHOP ==="

if [ ! -d "$DATA_DIR/CCTopStandalone" ]; then
    if clone_from_bitbucket juanlmateo cctop_standalone "$DATA_DIR/CCTopStandalone"; then
        echo "  + CCTop cloned (Bitbucket official: juanlmateo/cctop_standalone)"
    else
        git clone --quiet https://github.com/nandantumu/CCTopStandalone.git "$DATA_DIR/CCTopStandalone" 2>/dev/null \
            && echo "  + CCTop cloned (unofficial GitHub mirror)" \
            || echo "  ! CCTop clone failed"
    fi
else
    echo "  + CCTop already present"
fi

for DIR in chopchop_py3 chopchop_doench; do
    if [ ! -d "$DATA_DIR/$DIR" ]; then
        if clone_from_bitbucket valenlab chopchop "$DATA_DIR/$DIR"; then
            echo "  + $DIR cloned (Bitbucket official: valenlab/chopchop)"
        else
            git clone --quiet https://github.com/Carl-labhub/chopchop-clone.git "$DATA_DIR/$DIR" 2>/dev/null \
                && echo "  + $DIR cloned (unofficial GitHub mirror)" \
                || echo "  ! $DIR clone failed"
        fi
    else
        echo "  + $DIR already present"
    fi
done

chmod +x "$DATA_DIR"/chopchop_py3/chopchop.py "$DATA_DIR"/chopchop_py3/bowtie/bowtie* \
         "$DATA_DIR"/chopchop_py3/primer3_core "$DATA_DIR"/chopchop_py3/twoBitToFa \
         "$DATA_DIR"/chopchop_py3/svm_light/svm_classify 2>/dev/null
chmod +x "$DATA_DIR"/chopchop_doench/chopchop.py "$DATA_DIR"/chopchop_doench/bowtie/bowtie* \
         "$DATA_DIR"/chopchop_doench/primer3_core "$DATA_DIR"/chopchop_doench/twoBitToFa \
         "$DATA_DIR"/chopchop_doench/svm_light/svm_classify 2>/dev/null

if [ ! -f "$DATA_DIR/chopchop_py3/.patched" ]; then
    echo "=== [2/6] Patching CHOPCHOP py3 copy for Python 3 / modern BioPython ==="
    python3 /app/scripts/patch_chopchop.py "$DATA_DIR/chopchop_py3" && touch "$DATA_DIR/chopchop_py3/.patched"
fi

if [ ! -f "$DATA_DIR/CCTopStandalone/.patched" ]; then
    echo "=== Patching CCTop for Python 3 (coreRange comparison order) ==="
    python3 /app/scripts/patch_cctop.py "$DATA_DIR/CCTopStandalone" && touch "$DATA_DIR/CCTopStandalone/.patched"
fi

echo "=== [3/6] K. phaffii genome + Bowtie index ==="
cd "$GENOME_DIR"
if [ -f kphaffii.fa ] && [ -s kphaffii.fa ]; then
    echo "  + Genome already present"
else
    curl -sL 'https://api.ncbi.nlm.nih.gov/datasets/v2/genome/accession/GCA_000223565.1/download?include_annotation_type=GENOME_FASTA' \
        -o kphaffii_api.zip && {
        unzip -o -q kphaffii_api.zip -d kphaffii_api 2>/dev/null
        FASTA_FILE=$(find kphaffii_api -name '*.fna' 2>/dev/null | head -1)
        [ -n "$FASTA_FILE" ] && [ -s "$FASTA_FILE" ] && cp "$FASTA_FILE" kphaffii.fa
        rm -rf kphaffii_api kphaffii_api.zip
    }
    if [ ! -s kphaffii.fa ]; then
        wget -q "https://ftp.ensemblgenomes.org/pub/fungi/release-57/fasta/fungi_ascomycota1_collection/komagataella_phaffii_cbs_7435_gca_000223565/dna/Komagataella_phaffii_cbs_7435_gca_000223565.ASM22356v1.dna.toplevel.fa.gz" \
            -O kphaffii.fa.gz && gunzip -f kphaffii.fa.gz
    fi
    [ -s kphaffii.fa ] && echo "  + Genome downloaded" || echo "  ! Genome download FAILED — upload manually to $GENOME_DIR/kphaffii.fa"
fi

if [ -s kphaffii.fa ] && [ ! -f kphaffii.1.ebwt ]; then
    echo "  Building Bowtie index..."
    bowtie-build -q kphaffii.fa kphaffii && echo "  + Bowtie index built"
fi

if [ ! -f kphaffii.gff ]; then
    echo "  Downloading gene annotations (GFF)..."
    curl -sL 'https://api.ncbi.nlm.nih.gov/datasets/v2/genome/accession/GCA_000223565.1/download?include_annotation_type=GENOME_GFF' \
        -o gff_download.zip && \
        unzip -o -q gff_download.zip -d gff_tmp && \
        find gff_tmp -name '*.gff' -exec cp {} kphaffii.gff \; && \
        rm -rf gff_tmp gff_download.zip
    [ -f kphaffii.gff ] && echo "  + GFF downloaded" || echo "  ! GFF download failed — gene annotation will be unavailable"
fi

if [ -f kphaffii.gff ] && [ ! -f kphaffii_exons.bed ]; then
    echo "  Building exon/gene bed files for CCTop's gene annotation..."
    python3 /app/scripts/build_gene_beds.py kphaffii.gff kphaffii_exons.bed kphaffii_genes.bed
fi

echo "=== [4/6] Python 2.7 conda env (Doench 2016 scoring) ==="
MINICONDA_DIR="$DATA_DIR/miniconda"
if [ ! -d "$MINICONDA_DIR" ]; then
    wget -q https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh -O /tmp/miniconda.sh
    bash /tmp/miniconda.sh -b -p "$MINICONDA_DIR" > /dev/null 2>&1
fi
export PATH="$MINICONDA_DIR/bin:$PATH"
conda config --set always_yes yes --set changeps1 no 2>/dev/null
conda tos accept --override-channels --channel https://repo.anaconda.com/pkgs/main 2>/dev/null || true
conda tos accept --override-channels --channel https://repo.anaconda.com/pkgs/r 2>/dev/null || true

if [ ! -d "$MINICONDA_DIR/envs/chopchop_py27" ]; then
    conda create -n chopchop_py27 python=2.7 -q
    "$MINICONDA_DIR/envs/chopchop_py27/bin/pip" install -q \
        scikit-learn==0.18.1 biopython==1.76 pandas==0.24.2 numpy==1.16.6 scipy==1.2.3
    echo "  + Python 2.7 env created"
else
    echo "  + Python 2.7 env already present"
fi

echo "=== [5/6] Theano + Keras for Kim 2018 (Seq-deepCpf1) scoring ==="
IMPORT_LOG=$(KERAS_BACKEND=theano "$MINICONDA_DIR/envs/chopchop_py27/bin/python" -c "import keras" 2>&1)
IMPORT_OK=$?
if [ "$IMPORT_OK" -ne 0 ]; then
    PIP_LOG=$("$MINICONDA_DIR/envs/chopchop_py27/bin/pip" install theano==1.0.5 keras==2.2.4 h5py==2.10.0 2>&1)
    IMPORT_LOG=$(KERAS_BACKEND=theano "$MINICONDA_DIR/envs/chopchop_py27/bin/python" -c "import keras" 2>&1)
    IMPORT_OK=$?
    if [ "$IMPORT_OK" -eq 0 ]; then
        echo "  + Theano + Keras installed"
    else
        echo "  ! Theano/Keras install failed — Kim 2018 scoring will fall back to G_20"
        echo "  --- pip output (last 20 lines) ---"
        echo "$PIP_LOG" | tail -20
        echo "  --- import error (exit $IMPORT_OK) ---"
        echo "$IMPORT_LOG" | tail -30
    fi
else
    echo "  + Theano + Keras already present"
fi

echo "=== [6/6] Writing CHOPCHOP config ==="
for CHOPCHOP_DIR in "$DATA_DIR/chopchop_doench" "$DATA_DIR/chopchop_py3"; do
    cat > "$CHOPCHOP_DIR/config_local.json" <<EOF
{
  "PATH": {
    "PRIMER3": "$CHOPCHOP_DIR/primer3_core",
    "BOWTIE": "$CHOPCHOP_DIR/bowtie/bowtie",
    "TWOBITTOFA": "$CHOPCHOP_DIR/twoBitToFa",
    "TWOBIT_INDEX_DIR": "$GENOME_DIR",
    "BOWTIE_INDEX_DIR": "$GENOME_DIR",
    "ISOFORMS_INDEX_DIR": "$GENOME_DIR",
    "ISOFORMS_MT_DIR": "$GENOME_DIR",
    "GENE_TABLE_INDEX_DIR": "$GENOME_DIR"
  },
  "THREADS": 1
}
EOF
done
echo "  + Config written"

echo "=== Setup complete — starting API server ==="
cd /app
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
