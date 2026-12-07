from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import CreateRunIn, RunMetadataPatchIn, RunSummaryOut
from ..services import sequence

router = APIRouter(prefix="/api/runs", tags=["runs"])


def _to_summary(run: store.Run, warning=None) -> RunSummaryOut:
    return RunSummaryOut(
        run_id=run.run_id,
        sequence_name=run.sequence_name,
        sequence=run.seq_clean,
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
        approver=run.approver,
        reviewer=run.reviewer,
        project_goal=run.project_goal,
        reference_paper=run.reference_paper,
        antibiotic_marker=run.antibiotic_marker,
        template_name=run.template_name,
        plasmid_name=run.plasmid_name,
        glycerol_stock=run.glycerol_stock,
        magenta_grna_replaced=run.magenta_grna_replaced,
        magenta_orientation_checked=run.magenta_orientation_checked,
        magenta_six_bp_checked=run.magenta_six_bp_checked,
        magenta_antibiotic_marker=run.magenta_antibiotic_marker,
        magenta_annealing_temp=run.magenta_annealing_temp,
        magenta_sequencing_primer=run.magenta_sequencing_primer,
        hom_alignment_checked=run.hom_alignment_checked,
        hom_parent_px_strain=run.hom_parent_px_strain,
        hom_antibiotic_resistance_parent=run.hom_antibiotic_resistance_parent,
        hom_grna_plasmid=run.hom_grna_plasmid,
        hom_construct_gene=run.hom_construct_gene,
        hom_construct_promoter=run.hom_construct_promoter,
        hom_construct_terminator=run.hom_construct_terminator,
        hom_construct_has_antibiotic_cassette=run.hom_construct_has_antibiotic_cassette,
        hom_construct_antibiotic_cassette_marker=run.hom_construct_antibiotic_cassette_marker,
        hom_snapgene_file=run.hom_snapgene_file,
        hom_vector_backbone_template=run.hom_vector_backbone_template,
        hom_insert1_template=run.hom_insert1_template,
        hom_insert2_template=run.hom_insert2_template,
        hom_insert3_template=run.hom_insert3_template,
        hom_insert4_template=run.hom_insert4_template,
        hom_restriction_digestion_confirmation=run.hom_restriction_digestion_confirmation,
        hom_sequencing_primers_region=run.hom_sequencing_primers_region,
        hom_deletion_manual=run.hom_deletion_manual,
        hom_strategy_description=run.hom_strategy_description,
        hom_px_strain_amplification=run.hom_px_strain_amplification,
        hom_other_expected_positive=run.hom_other_expected_positive,
        hom_other_expected_negative=run.hom_other_expected_negative,
        hom_comment=run.hom_comment,
        hom_project_folder_link=run.hom_project_folder_link,
        hom_overexpr_manual=run.hom_overexpr_manual,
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
        approver=payload.approver,
        reviewer=payload.reviewer,
        project_goal=payload.project_goal,
        reference_paper=payload.reference_paper,
        antibiotic_marker=payload.antibiotic_marker,
        template_name=payload.template_name,
        plasmid_name=payload.plasmid_name,
        glycerol_stock=payload.glycerol_stock,
        magenta_grna_replaced=payload.magenta_grna_replaced,
        magenta_orientation_checked=payload.magenta_orientation_checked,
        magenta_six_bp_checked=payload.magenta_six_bp_checked,
        magenta_antibiotic_marker=payload.magenta_antibiotic_marker,
        magenta_annealing_temp=payload.magenta_annealing_temp,
        magenta_sequencing_primer=payload.magenta_sequencing_primer,
        hom_alignment_checked=payload.hom_alignment_checked,
        hom_parent_px_strain=payload.hom_parent_px_strain,
        hom_antibiotic_resistance_parent=payload.hom_antibiotic_resistance_parent,
        hom_grna_plasmid=payload.hom_grna_plasmid,
        hom_construct_gene=payload.hom_construct_gene,
        hom_construct_promoter=payload.hom_construct_promoter,
        hom_construct_terminator=payload.hom_construct_terminator,
        hom_construct_has_antibiotic_cassette=payload.hom_construct_has_antibiotic_cassette,
        hom_construct_antibiotic_cassette_marker=payload.hom_construct_antibiotic_cassette_marker,
        hom_snapgene_file=payload.hom_snapgene_file,
        hom_vector_backbone_template=payload.hom_vector_backbone_template,
        hom_insert1_template=payload.hom_insert1_template,
        hom_insert2_template=payload.hom_insert2_template,
        hom_insert3_template=payload.hom_insert3_template,
        hom_insert4_template=payload.hom_insert4_template,
        hom_restriction_digestion_confirmation=payload.hom_restriction_digestion_confirmation,
        hom_sequencing_primers_region=payload.hom_sequencing_primers_region,
        hom_deletion_manual=payload.hom_deletion_manual,
        hom_strategy_description=payload.hom_strategy_description,
        hom_px_strain_amplification=payload.hom_px_strain_amplification,
        hom_other_expected_positive=payload.hom_other_expected_positive,
        hom_other_expected_negative=payload.hom_other_expected_negative,
        hom_comment=payload.hom_comment,
        hom_project_folder_link=payload.hom_project_folder_link,
        hom_overexpr_manual=payload.hom_overexpr_manual,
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
    run.approver = payload.approver
    run.reviewer = payload.reviewer
    run.project_goal = payload.project_goal
    run.reference_paper = payload.reference_paper
    run.antibiotic_marker = payload.antibiotic_marker
    run.template_name = payload.template_name
    run.plasmid_name = payload.plasmid_name
    run.glycerol_stock = payload.glycerol_stock
    run.magenta_grna_replaced = payload.magenta_grna_replaced
    run.magenta_orientation_checked = payload.magenta_orientation_checked
    run.magenta_six_bp_checked = payload.magenta_six_bp_checked
    run.magenta_antibiotic_marker = payload.magenta_antibiotic_marker
    run.magenta_annealing_temp = payload.magenta_annealing_temp
    run.magenta_sequencing_primer = payload.magenta_sequencing_primer
    run.hom_alignment_checked = payload.hom_alignment_checked
    run.hom_parent_px_strain = payload.hom_parent_px_strain
    run.hom_antibiotic_resistance_parent = payload.hom_antibiotic_resistance_parent
    run.hom_grna_plasmid = payload.hom_grna_plasmid
    run.hom_construct_gene = payload.hom_construct_gene
    run.hom_construct_promoter = payload.hom_construct_promoter
    run.hom_construct_terminator = payload.hom_construct_terminator
    run.hom_construct_has_antibiotic_cassette = payload.hom_construct_has_antibiotic_cassette
    run.hom_construct_antibiotic_cassette_marker = payload.hom_construct_antibiotic_cassette_marker
    run.hom_snapgene_file = payload.hom_snapgene_file
    run.hom_vector_backbone_template = payload.hom_vector_backbone_template
    run.hom_insert1_template = payload.hom_insert1_template
    run.hom_insert2_template = payload.hom_insert2_template
    run.hom_insert3_template = payload.hom_insert3_template
    run.hom_insert4_template = payload.hom_insert4_template
    run.hom_restriction_digestion_confirmation = payload.hom_restriction_digestion_confirmation
    run.hom_sequencing_primers_region = payload.hom_sequencing_primers_region
    run.hom_deletion_manual = payload.hom_deletion_manual
    run.hom_strategy_description = payload.hom_strategy_description
    run.hom_px_strain_amplification = payload.hom_px_strain_amplification
    run.hom_other_expected_positive = payload.hom_other_expected_positive
    run.hom_other_expected_negative = payload.hom_other_expected_negative
    run.hom_comment = payload.hom_comment
    run.hom_project_folder_link = payload.hom_project_folder_link
    run.hom_overexpr_manual = payload.hom_overexpr_manual
    store.save(run)

    return _to_summary(run)
