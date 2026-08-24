# CRISPR Automation

A web app version of the `Copy_of_ChopTop_DevTools_v1.ipynb` pipeline: paste a
target DNA sequence, get **CHOPCHOP**-ranked gRNA candidates, cross-validate
the best ones with **CCTop** + CRISPRater, then auto-build the final
761bp expression cassette for *Komagataella phaffii* (CBS 7435).

Two pipelines, picked from a landing screen:
- **Magenta 1** — CRISPR/Cas9 & nickase, full pipeline incl. cassette builder.
- **Magenta 2** — CRISPR/Cpf1 (Cas12), CHOPCHOP + CCTop, plus its own
  664bp PRISM-2 cassette design (HTX1 + Direct Repeat + 23nt protospacer +
  HDV — no HH ribozyme or scaffold, since Cpf1 processes its own crRNA via
  the direct repeat). Efficiency scoring uses
  **Kim 2018 (Seq-deepCpf1)** computed natively by CHOPCHOP itself (it already
  bundles the official model weights from Kim et al. 2018, *Nature
  Biotechnology*, 10.1038/nbt.4061) — same code CHOPCHOP's own website runs,
  so scores match it exactly rather than approximating it with a separate
  reimplementation. Only works when 5'-PAM is TTN/TTTN (CHOPCHOP's own
  restriction); other PAMs fall back to G_20 (GC content) scoring.

Same tools, same logic, same official upstream sources
(`bitbucket.org/valenlab/chopchop`, `bitbucket.org/juanlmateo/cctop_standalone`)
as the notebook — just running behind an API + browser UI instead of Colab
form cells.

## Requirements

- **Docker Desktop** (with WSL2 backend on Windows) — Bowtie, the CHOPCHOP/CCTop
  toolchain and the Python 2.7 conda env they need are Linux-native, so this
  cannot run directly on Windows/PowerShell without a container.

## Run it

```bash
docker compose up --build
```

Then open **http://localhost:8000**.

### What happens on first start

The container's entrypoint script (`backend/docker-entrypoint.sh`) reproduces
the notebook's Cells 1–5 automatically:

1. Clones CHOPCHOP (official Bitbucket, `valenlab/chopchop`) and patches it
   for Python 3 / modern BioPython.
2. Clones CCTop (official Bitbucket, `juanlmateo/cctop_standalone`).
3. Downloads the *K. phaffii* CBS 7435 genome + GFF annotations and builds
   the Bowtie index.
4. Installs Miniconda with a pinned Python 2.7 env for Doench 2016 scoring.
5. Installs Theano + Keras (legacy versions) into that same env — CHOPCHOP's
   own bundled Kim 2018 (Seq-deepCpf1) code needs them, and only runs under
   this unpatched Python 2.7 copy of CHOPCHOP.

This can take **several minutes** the first time (genome download + conda
env build) and needs internet access. Everything is written to the `/data`
Docker volume, so restarts after the first run are instant.

## Using it

1. **Target Sequence** — paste your DNA, name it, pick nuclease/mode/PAM/scoring.
2. **Run Analysis** — runs CHOPCHOP and CCTop **independently** across the
   whole sequence (CCTop in overlapping ≤500bp chunks, since that's its input
   limit, reassembled and deduplicated afterward), then merges both tools'
   candidates into one unified table — including guides only one tool found,
   not just CHOPCHOP's top picks.
3. **Filter & Narrow Down** — live client-side filters (GC range, max
   self-complementarity, min efficiency, min CRISPRater, max off-targets,
   "found by both tools only") narrow the unified table down to a shortlist
   without extra server round-trips.
4. **Cassette Builder** — assembles the final HTX1 + ribozyme + protospacer +
   scaffold + HDV cassette for your chosen guide(s) (CHOPCHOP-ranked guides
   only, since the endpoint keys off CHOPCHOP's Rank), ready to order/clone.

## Project layout

```
backend/
  app/
    services/        # sequence prep, CHOPCHOP, CCTop, cassette, tool-merge logic
    routers/          # /api/runs, /chopchop, /cctop (detail only), /analyze, /cassette
    config.py, schemas.py, store.py, main.py
  scripts/patch_chopchop.py   # py2->py3 patch, ported from Cell 2
  docker-entrypoint.sh        # env setup, ported from Cells 1/3/4/5
  Dockerfile
frontend/            # plain HTML/JS/CSS, no build step
docker-compose.yml
```

## Known limitations of this first pass

- **In-memory run store** — runs live in server RAM, keyed by `run_id`.
  Fine for local/single-user use; restarting the container loses in-progress
  runs (finished FASTA/output files persist under `/data/runs`, but nothing
  is currently re-loaded from disk on boot). Add a DB if you need run history
  or multi-user support.
- **Synchronous requests** — `/analyze` runs CHOPCHOP, then CCTop across every
  chunk of the sequence, in one blocking HTTP request. Fine for single
  sequences; for very long sequences (many CCTop chunks), consider moving
  this to a background task with a job-status endpoint.
- **CCTop PAM cross-validation is an approximation for some PAMs** — the
  downloadable CCTop.py CLI (confirmed by reading its argparse source) only
  accepts 7 PAM values: `NGG, NRG, TTTN, NNGRRT, NNNNGATT, NNAGAAW, NAAAAC`.
  The live CCTop website supports more (17 total, e.g. "TTN" for Cpf1), but
  those extra ones would make the CLI reject the request outright. So a
  CHOPCHOP PAM outside that set (e.g. Cpf1's `TTN`, or Cas9's `NGA`/`NGCG`)
  is mapped to the closest CLI-supported PAM for CCTop's step, and the UI
  labels this clearly as an approximation (`NAG`→`NRG` is a genuine exact
  match since `NRG`'s R=A/G wildcard covers it; the rest aren't).
- **Kim 2018 (Seq-deepCpf1) scoring** depends on a legacy Theano 1.0.5 +
  Keras 2.2.4 stack installed at container first-start (see step 5 above).
  If that install fails on your machine, or the chosen PAM isn't TTN/TTTN
  (CHOPCHOP's own native scoring restriction), Magenta 2 runs automatically
  fall back to G_20 (GC content) scoring with a warning shown in the UI —
  they don't error out.
- **Not yet tested end-to-end** — Docker isn't available in this environment,
  so this hasn't been built/run here. Please run `docker compose up --build`
  and report anything that breaks (most likely spot: CHOPCHOP's exact CLI
  flags/output columns, since those depend on the exact upstream revision
  cloned at build time).
