from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import CreateRunIn, RunMetadataPatchIn, RunSummaryOut
from ..services import sequence

router = APIRouter(prefix="/api/runs", tags=["runs"])


def _to_summary(run: store.Run, warning=None) -> RunSummaryOut:
    return RunSummaryOut(
        run_id=run.run_id,
        sequence_name=run.sequence_name,
        nuclease_family=run.nuclease_family,
        length=len(run.seq_clean),
        gc_percent=round(sequence.gc_percent(run.seq_clean), 2),
        pam=run.pam,
        scoring_method=run.scoring_method,
        cctop_chunks=run.cctop_chunks,
        cctop_pam=run.cctop_pam,
        cctop_pam_exact=run.cctop_pam_exact,
        warning=warning,
        employee_name=run.employee_name,
        project_code=run.project_code,
        project_title=run.project_title,
        project_summary=run.project_summary,
        strategy=run.strategy,
        gene_description=run.gene_description,
        gene_links=run.gene_links,
        genbank_id=run.genbank_id,
        protein_description=run.protein_description,
        protein_links=run.protein_links,
        protein_sequence=run.protein_sequence,
    )


@router.post("", response_model=RunSummaryOut)
def create_run(payload: CreateRunIn):
    seq_clean = sequence.clean_sequence(payload.sequence)
    if len(seq_clean) < 23:
        raise HTTPException(400, "Sequence too short after cleaning (need at least PAM + 20nt guide).")

    if payload.nuclease_family == "Cpf1" and payload.cpf1_pam == "Custom" and not (payload.cpf1_pam_custom or "").strip():
        raise HTTPException(400, "cpf1_pam_custom is required when cpf1_pam is 'Custom'")

    cfg = sequence.build_config(
        payload.nuclease_family, payload.nuclease, payload.mode, payload.sgrna_length,
        payload.cas9_pam, payload.cas9_scoring,
        payload.cpf1_pam, payload.cpf1_pam_custom, payload.cpf1_scoring,
    )

    run_id, run_dir = store.new_run_dir()
    sequence.write_fasta(f"{run_dir}/query.fa", payload.sequence_name, seq_clean)
    cctop_fasta, n_chunks = sequence.prepare_cctop_fasta(run_dir, payload.sequence_name, seq_clean)

    run = store.Run(
        run_id=run_id,
        sequence_name=payload.sequence_name,
        seq_clean=seq_clean,
        run_dir=run_dir,
        nuclease_family=payload.nuclease_family,
        target_type=cfg["chopchop_target_type"],
        nuclease_t_flag=cfg["chopchop_t_flag"],
        pam=cfg["pam"],
        pam_position=cfg["pam_position"],
        cctop_pam=cfg["cctop_pam"],
        cctop_pam_exact=cfg["cctop_pam_exact"],
        target_size=cfg["target_size"],
        scoring_method=cfg["scoring_method"],
        cctop_supported=cfg["cctop_supported"],
        cctop_fasta=cctop_fasta,
        cctop_chunks=n_chunks,
        employee_name=payload.employee_name,
        project_code=payload.project_code,
        project_title=payload.project_title,
        project_summary=payload.project_summary,
        strategy=payload.strategy,
        gene_description=payload.gene_description,
        gene_links=[l.model_dump() for l in payload.gene_links],
        genbank_id=payload.genbank_id,
        protein_description=payload.protein_description,
        protein_links=[l.model_dump() for l in payload.protein_links],
        protein_sequence=payload.protein_sequence,
        source_accession=payload.source_accession,
        source_genomic_start=payload.source_genomic_start,
        source_strand=payload.source_strand,
    )
    store.save(run)

    return _to_summary(run, warning=cfg["warning"])


@router.get("/{run_id}", response_model=RunSummaryOut)
def get_run(run_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")
    return _to_summary(run)


@router.patch("/{run_id}", response_model=RunSummaryOut)
def patch_run_metadata(run_id: str, payload: RunMetadataPatchIn):
    """Updates the free-text project/reference metadata fields only — not
    the sequence or nuclease pipeline config, which are fixed at creation.
    Used for the live SOP preview: these fields have no other action button
    that would otherwise push their latest value to the run."""
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    run.employee_name = payload.employee_name
    run.project_code = payload.project_code
    run.project_title = payload.project_title
    run.project_summary = payload.project_summary
    run.strategy = payload.strategy
    run.gene_description = payload.gene_description
    run.gene_links = [l.model_dump() for l in payload.gene_links]
    run.genbank_id = payload.genbank_id
    run.protein_description = payload.protein_description
    run.protein_links = [l.model_dump() for l in payload.protein_links]
    run.protein_sequence = payload.protein_sequence
    store.save(run)

    return _to_summary(run)
