# CLAUDE.md

## What this is
ChopTop ("CRISPR Automation") — Phyx44 Labs web app for designing and validating CRISPR gRNAs in *Komagataella phaffii* (CBS 7435). Port of `Copy_of_ChopTop_DevTools_v1.ipynb`.

- **Magenta 1**: Cas9/nickase, CHOPCHOP + CCTop, 761bp expression cassette.
- **Magenta 2**: Cpf1/Cas12, 664bp PRISM-2 cassette; Kim 2018 scoring only for TTN/TTTN 5'-PAM, else GC-content fallback.
- Also: primers/Tm, homology arms, donor constructs, SnapGene/GenBank export, auto-generated SOPs.

## Layout
- `backend/app/main.py` — FastAPI app; registers all routers; reloads saved runs from disk on startup.
- `backend/app/routers/` — thin HTTP layer (`/api/...`); most are scoped to `/api/runs/{run_id}/...`.
- `backend/app/services/` — business logic (chopchop, cctop, cassette, homology, ncbi, idt, snapgene, donor_snapgene, sop, tm, registries).
- `backend/app/schemas.py` — Pydantic models. `store.py` — in-memory run store persisted to `/data`.
- `backend/app/assets/` — SnapGene/GenBank templates and chromosome files.
- `backend/docker-entrypoint.sh` — first-start setup (CHOPCHOP, CCTop, genome + Bowtie index, Miniconda py2.7 env).
- `frontend/` — plain HTML/CSS/JS (no build step); `app.js` is ~5k lines.

## Run
```bash
docker compose up --build        # then http://localhost:8001
```
- Docker is required (Bowtie and the Python 2.7 env are Linux-only). First start takes several minutes; data is cached in the `choptop-data` volume.
- Host port is **8001** (compose maps 8001→8000); 8000 may be used by something else.
- IDT credentials come from env: `IDT_CLIENT_ID`, `IDT_CLIENT_SECRET`, `IDT_USERNAME`, `IDT_PASSWORD` (use a git-ignored `.env`).

## External dependencies
- NCBI E-utilities + BLAST, IDT OligoAnalyzer API, two public Google Sheets (primer registry, SOP codes/employees) — need internet.
- CHOPCHOP/CCTop run locally as subprocesses; they work offline.

## Conventions / gotchas
- Never commit secrets, `.env`, or proprietary lab files (`.dna`, zips, `PRISM-SOPs.pdf`, IDT files) — the repo may go public.
- CHOPCHOP is patched for Python 3, but Kim 2018 scoring needs the unpatched copy under the Python 2.7 conda env.
- Project lives on Google Drive, which creates `desktop.ini` files (even a broken `refs/heads/desktop.ini` git ref); ignore them.
- Rebuild the image to pick up backend changes; the running container may be older than the working tree.
