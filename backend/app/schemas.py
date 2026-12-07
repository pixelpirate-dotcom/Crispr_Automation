from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class LinkItem(BaseModel):
    label: str = ""
    url: str = ""


class CreateRunIn(BaseModel):
    sequence: str = Field(..., description="Raw target DNA sequence, any case/whitespace")
    sequence_name: str = "target"

    # Project/record-keeping metadata (all optional) — carried through to the
    # final SOP document. `sequence` above doubles as the "Actual Gene
    # Sequence" field: it's the same sequence submitted for gRNA design, so
    # there's no separate copy of it here.
    employee_name: str = ""
    project_code: str = ""
    project_title: str = ""
    project_summary: str = ""
    strategy: str = ""
    gene_description: str = ""
    gene_links: List[LinkItem] = []
    genbank_id: str = ""
    protein_description: str = ""
    protein_links: List[LinkItem] = []
    protein_sequence: str = ""

    # Admin/record-keeping rows the "Design gRNA" SOP template asks for that
    # the app otherwise has no computed source for — plain user-entered text.
    approver: str = ""
    reviewer: str = ""
    project_goal: str = ""
    reference_paper: str = ""
    antibiotic_marker: str = ""
    template_name: str = ""
    plasmid_name: str = ""
    glycerol_stock: str = ""
    magenta_grna_replaced: str = ""
    magenta_orientation_checked: str = ""
    magenta_six_bp_checked: str = ""
    magenta_antibiotic_marker: str = ""
    magenta_annealing_temp: str = ""
    magenta_sequencing_primer: str = ""
    hom_alignment_checked: str = ""
    hom_parent_px_strain: str = ""
    hom_antibiotic_resistance_parent: str = ""
    hom_grna_plasmid: str = ""
    hom_construct_gene: str = ""
    hom_construct_promoter: str = ""
    hom_construct_terminator: str = ""
    hom_construct_has_antibiotic_cassette: str = ""
    hom_construct_antibiotic_cassette_marker: str = ""
    hom_snapgene_file: str = ""
    hom_vector_backbone_template: str = ""
    hom_insert1_template: str = ""
    hom_insert2_template: str = ""
    hom_insert3_template: str = ""
    hom_insert4_template: str = ""
    hom_restriction_digestion_confirmation: str = ""
    hom_sequencing_primers_region: str = ""
    hom_deletion_manual: Dict[str, List[str]] = {}
    hom_strategy_description: str = ""
    hom_px_strain_amplification: str = ""
    hom_other_expected_positive: str = ""
    hom_other_expected_negative: str = ""
    hom_comment: str = ""
    hom_project_folder_link: str = ""
    hom_overexpr_manual: Dict[str, List[str]] = {}

    # Genomic provenance of `sequence` above, when it was filled by Step 2's
    # "Fetch by Accession" or "Fetch by Gene ID" tabs — lets Step 8's
    # knock-in cut-site math map a guide's local position back to an
    # absolute genomic coordinate for a fresh NCBI fetch. Left blank when the
    # sequence was pasted manually (Step 8 then slices arms out of the
    # sequence already in hand instead).
    source_accession: str = ""
    source_genomic_start: Optional[int] = None
    source_strand: str = Field("plus", pattern="^(plus|minus)$")

    # "Cas9" = Magenta 1, "Cpf1" = Magenta 2. Determines which of the
    # cas9_* / cpf1_* fields below apply.
    nuclease_family: str = Field("Cas9", pattern="^(Cas9|Cpf1)$")

    mode: str = Field(
        "knock-out",
        pattern="^(knock-out|knock-in|activation|repression|nanopore enrichment)$",
    )
    sgrna_length: int = 20
    check_self_comp: bool = True

    # Magenta 1 (Cas9) fields
    nuclease: str = Field("CRISPR/Cas9", pattern="^(CRISPR/Cas9|CRISPR/Cas9 nickase)$")
    cas9_pam: str = Field("NGG", pattern="^(NGG|NAG|NGA|NGCG)$")
    cas9_scoring: str = Field(
        "Doench 2016",
        pattern="^(Doench 2016|Xu 2015|Moreno-Mateos 2015|G_20 \\(GC content\\)|None)$",
    )

    # Magenta 2 (Cpf1/Cas12) fields
    cpf1_pam: str = Field("TTN", pattern="^(TTN|TTTN|YTN|Custom)$")
    cpf1_pam_custom: Optional[str] = None
    cpf1_scoring: str = Field("Kim 2018", pattern="^(Kim 2018|G_20 \\(GC content\\)|None)$")


class RunSummaryOut(BaseModel):
    run_id: str
    sequence_name: str
    sequence: str = ""
    nuclease_family: str
    length: int
    gc_percent: float
    pam: str
    scoring_method: str
    cctop_chunks: int
    cctop_pam: str
    cctop_pam_exact: bool
    warning: Optional[str] = None
    employee_name: str = ""
    project_code: str = ""
    project_title: str = ""
    project_summary: str = ""
    strategy: str = ""
    gene_description: str = ""
    gene_links: List[LinkItem] = []
    genbank_id: str = ""
    protein_description: str = ""
    protein_links: List[LinkItem] = []
    protein_sequence: str = ""
    approver: str = ""
    reviewer: str = ""
    project_goal: str = ""
    reference_paper: str = ""
    antibiotic_marker: str = ""
    template_name: str = ""
    plasmid_name: str = ""
    glycerol_stock: str = ""
    magenta_grna_replaced: str = ""
    magenta_orientation_checked: str = ""
    magenta_six_bp_checked: str = ""
    magenta_antibiotic_marker: str = ""
    magenta_annealing_temp: str = ""
    magenta_sequencing_primer: str = ""
    hom_alignment_checked: str = ""
    hom_parent_px_strain: str = ""
    hom_antibiotic_resistance_parent: str = ""
    hom_grna_plasmid: str = ""
    hom_construct_gene: str = ""
    hom_construct_promoter: str = ""
    hom_construct_terminator: str = ""
    hom_construct_has_antibiotic_cassette: str = ""
    hom_construct_antibiotic_cassette_marker: str = ""
    hom_snapgene_file: str = ""
    hom_vector_backbone_template: str = ""
    hom_insert1_template: str = ""
    hom_insert2_template: str = ""
    hom_insert3_template: str = ""
    hom_insert4_template: str = ""
    hom_restriction_digestion_confirmation: str = ""
    hom_sequencing_primers_region: str = ""
    hom_deletion_manual: Dict[str, List[str]] = {}
    hom_strategy_description: str = ""
    hom_px_strain_amplification: str = ""
    hom_other_expected_positive: str = ""
    hom_other_expected_negative: str = ""
    hom_comment: str = ""
    hom_project_folder_link: str = ""
    hom_overexpr_manual: Dict[str, List[str]] = {}


class RunMetadataPatchIn(BaseModel):
    """Free-text project/reference metadata only — same shape as the
    matching fields on CreateRunIn, but never touches the sequence or
    nuclease pipeline config (fixed at creation). Used for live auto-save
    from Steps 1/2 so the live SOP preview reflects edits made after the
    run already exists."""
    employee_name: str = ""
    project_code: str = ""
    project_title: str = ""
    project_summary: str = ""
    strategy: str = ""
    gene_description: str = ""
    gene_links: List[LinkItem] = []
    genbank_id: str = ""
    protein_description: str = ""
    protein_links: List[LinkItem] = []
    protein_sequence: str = ""
    approver: str = ""
    reviewer: str = ""
    project_goal: str = ""
    reference_paper: str = ""
    antibiotic_marker: str = ""
    template_name: str = ""
    plasmid_name: str = ""
    glycerol_stock: str = ""
    magenta_grna_replaced: str = ""
    magenta_orientation_checked: str = ""
    magenta_six_bp_checked: str = ""
    magenta_antibiotic_marker: str = ""
    magenta_annealing_temp: str = ""
    magenta_sequencing_primer: str = ""
    hom_alignment_checked: str = ""
    hom_parent_px_strain: str = ""
    hom_antibiotic_resistance_parent: str = ""
    hom_grna_plasmid: str = ""
    hom_construct_gene: str = ""
    hom_construct_promoter: str = ""
    hom_construct_terminator: str = ""
    hom_construct_has_antibiotic_cassette: str = ""
    hom_construct_antibiotic_cassette_marker: str = ""
    hom_snapgene_file: str = ""
    hom_vector_backbone_template: str = ""
    hom_insert1_template: str = ""
    hom_insert2_template: str = ""
    hom_insert3_template: str = ""
    hom_insert4_template: str = ""
    hom_restriction_digestion_confirmation: str = ""
    hom_sequencing_primers_region: str = ""
    hom_deletion_manual: Dict[str, List[str]] = {}
    hom_strategy_description: str = ""
    hom_px_strain_amplification: str = ""
    hom_other_expected_positive: str = ""
    hom_other_expected_negative: str = ""
    hom_comment: str = ""
    hom_project_folder_link: str = ""
    hom_overexpr_manual: Dict[str, List[str]] = {}


class ChopchopGuide(BaseModel):
    rank: int
    grna: str
    pam: str
    genomic_location: Optional[str] = None
    strand: Optional[str] = None
    gc_content: Optional[float] = None
    self_complementarity: Optional[float] = None
    efficiency: Optional[float] = None
    mm0: Optional[int] = None
    mm1: Optional[int] = None
    mm2: Optional[int] = None
    mm3: Optional[int] = None
    total_off_targets: Optional[int] = None


class ChopchopRunOut(BaseModel):
    run_id: str
    scoring_used: str
    total_guides: int
    guides: List[ChopchopGuide]
    warning: Optional[str] = None


class CctopScanIn(BaseModel):
    """Runs CCTop independently across the whole sequence (its own chunked
    scan, not just checking guides CHOPCHOP already picked)."""
    total_mm: int = 4
    core_length: int = 12
    core_mm: int = 2
    five_prime_limitation: str = Field("NN", pattern="^[ACGTNRYSWKMBDHV]{2}$")
    three_prime_limitation: str = Field("NN", pattern="^[ACGTNRYSWKMBDHV]{2}$")
    # Optional: run CCTop against a different sequence than the run's own
    # target (e.g. a single <=500bp slice), to directly compare against a
    # manual submission to the real CCTop website without its chunking.
    sequence_override: Optional[str] = None


class CctopOligo(BaseModel):
    label: str  # e.g. "adding fwd", "substituting rev" — whatever CCTop itself labels it
    sequence: str


class CctopOffTarget(BaseModel):
    coordinates: str
    strand: str
    mm: str
    target_seq: str
    pam: str
    alignment: str = ""
    distance: str = ""
    position: str = ""
    gene_name: str
    gene_id: str


class CctopScanGuide(BaseModel):
    grna: str
    pam: str
    position: Optional[int] = None
    strand: Optional[str] = None
    gc_percent: Optional[float] = None
    cctop_score: Optional[int] = None
    cctop_off_targets: Optional[int] = None
    crisprater_score: Optional[float] = None
    crisprater_label: str
    oligos: List[CctopOligo] = []
    off_target_details: List[CctopOffTarget] = []


class CctopScanOut(BaseModel):
    run_id: str
    total_guides: int
    cctop_pam_used: str
    cctop_pam_exact: bool
    # Header info mirroring the real CCTop.py output file's own header block
    species: str
    input_length: int
    target_site_length: int
    five_prime_limitation: str
    three_prime_limitation: str
    core_length: int
    core_mm: int
    total_mm: int
    guides: List[CctopScanGuide]


class AnalyzeIn(BaseModel):
    """Runs CHOPCHOP and CCTop independently across the whole sequence, then
    merges both into one unified table (see analysis_service.merge_results)."""
    window_size: int = 500  # unused now that CCTop scans the whole sequence, kept for compatibility
    total_mm: int = 4
    core_length: int = 12
    core_mm: int = 2
    five_prime_limitation: str = Field("NN", pattern="^[ACGTNRYSWKMBDHV]{2}$")
    three_prime_limitation: str = Field("NN", pattern="^[ACGTNRYSWKMBDHV]{2}$")


class UnifiedGuide(BaseModel):
    grna: str
    pam: str
    position: Optional[int] = None
    strand: Optional[str] = None
    in_chopchop: bool
    chopchop_rank: Optional[int] = None
    gc_percent: Optional[float] = None
    self_complementarity: Optional[float] = None
    efficiency: Optional[float] = None
    chopchop_off_targets: Optional[int] = None
    in_cctop: bool
    cctop_score: Optional[int] = None
    cctop_off_targets: Optional[int] = None
    crisprater_score: Optional[float] = None
    crisprater_label: str
    found_by: str  # "both" | "chopchop_only" | "cctop_only"


class AnalyzeOut(BaseModel):
    run_id: str
    scoring_used: str
    total_guides: int
    both_tools_count: int
    chopchop_only_count: int
    cctop_only_count: int
    cctop_pam_used: str
    cctop_pam_exact: bool
    guides: List[UnifiedGuide]
    warning: Optional[str] = None


class CctopDetailIn(BaseModel):
    rank: int
    window_size: int = 500
    # CCTop.py's own --pam choices (confirmed from its argparse source) — the
    # live CCTop website offers more PAM options than the downloadable CLI
    # this app runs actually supports.
    pam: str = Field("NGG", pattern="^(NGG|NRG|TTTN|NNGRRT|NNNNGATT|NNAGAAW|NAAAAC)$")
    target_length: int = 20
    total_mm: int = 4
    core_length: int = 12
    core_mm: int = 2
    five_prime_limitation: str = Field("NN", pattern="^[ACGTNRYSWKMBDHV]{2}$")
    three_prime_limitation: str = Field("NN", pattern="^[ACGTNRYSWKMBDHV]{2}$")
    in_vitro_tx: str = Field("T7", pattern="^(T7|U6|Custom)$")


class CctopDetailOut(BaseModel):
    run_id: str
    rank: int
    grna: str
    pam: str
    found_in_window: bool
    cctop_rank_in_window: Optional[int] = None
    total_targets_in_window: Optional[int] = None
    cctop_score: Optional[int] = None
    crisprater_score: Optional[float] = None
    crisprater_label: Optional[str] = None
    genomic_coordinates: Optional[str] = None
    gene_name: Optional[str] = None
    oligo_fwd: Optional[str] = None
    oligo_rev: Optional[str] = None
    off_targets: List[CctopOffTarget] = []


class CassetteBuildIn(BaseModel):
    ranks: Optional[str] = None  # comma-separated rank numbers, or "all"
    sequence: Optional[str] = None  # build directly from a guide (e.g. a CCTop-only pick with no CHOPCHOP rank)
    pam: Optional[str] = None  # only used alongside `sequence`, for display


class CassetteOut(BaseModel):
    rank: Optional[int] = None
    grna: str
    pam: str
    cassette_length: int
    cassette_sequence: str
    htx1: str
    protospacer: str
    hdv_ribozyme: str
    # Cas9 only (SpCas9 tracrRNA scaffold design)
    rc_6bp: Optional[str] = None
    hh_ribozyme: Optional[str] = None
    scaffold: Optional[str] = None
    # Cpf1 only (Cas12a direct-repeat design)
    direct_repeat: Optional[str] = None


class CassetteBuildOut(BaseModel):
    run_id: str
    cassettes: List[CassetteOut]


class PrimerBuildIn(BaseModel):
    sequence: str  # 23nt Cpf1 protospacer, no PAM (20nt for Cas9)
    # Auto-length-by-Tm for Cas9's (Magenta 1) Confirmation Primer only. Its
    # 3' end is always pinned at the protospacer's own last base (so it
    # never reads past the guide into the scaffold) — when both given, its
    # 5' anchor into the HH ribozyme body grows/shrinks instead of staying a
    # fixed 3bp, until its Tm (NEB nearest-neighbor math, same engine as
    # Step 7/Outer/Junction/Confirmation Primers) lands inside
    # [target_tm_min, target_tm_max]. No effect for Cpf1 (Magenta 2) — its
    # third primer (reverse complement of the guide) has no anchor to grow.
    target_tm_min: Optional[float] = None
    target_tm_max: Optional[float] = None
    polymerase: str = "phusion_hf"
    primer_conc_nM: Optional[float] = None


class PrimerBuildOut(BaseModel):
    grna: str
    forward_primer: str
    reverse_primer: str
    grna_specific_primer: str
    grna_specific_tm: Optional[float] = None
    # Cas9 (Magenta 1) only: the forward primer's 5' portion (HH ribozyme
    # tail + protospacer) is a non-binding overhang introducing the new
    # guide — only its 3' end (a slice of the fixed scaffold, already
    # present in the destination vector) actually anneals to template, so
    # that's the part Tm should be computed on. None for Cpf1 (Magenta 2).
    forward_tail: Optional[str] = None
    forward_binding: Optional[str] = None
    # Same idea, mirrored for the reverse primer: its OWN 3' end (the last
    # 25bp of the actual oligo — the reverse complement of the HTX1 tail,
    # since reverse-complementing flips which end is which) anneals to the
    # already-present HTX1 promoter; its 5' end (revcomp of the RC-linker +
    # HH ribozyme) is the non-binding overhang.
    reverse_tail: Optional[str] = None
    reverse_binding: Optional[str] = None
    warnings: List[str] = []


class PrimerSetItem(BaseModel):
    id: str
    name: str
    sequence: str
    source: str  # "auto" (from Step 4's pipeline) | "manual" (user-added)
    # Which auto-designer produced this entry ("cassette" | "outer" |
    # "junction" | "confirmation"), so re-running one designer only replaces
    # its OWN previous entries — not "auto" entries from a different one.
    # Empty for manually-added primers.
    category: str = ""
    # Stable per-role tag ("forward", "outer_fwd", "junction_fwd_0", ...) —
    # survives renaming, so a consumer (e.g. the Step 9 donor GenBank
    # builder) can still find "the outer forward primer" by role after the
    # user's renamed it, rather than by its now-changed display name.
    role: str = ""


class HomologyArmPatchIn(BaseModel):
    """Renames and/or edits an already-built arm in place — same rename/
    edit-sequence flexibility as a Primer Set entry, without rebuilding the
    whole donor (no fresh NCBI fetch)."""
    upstream_arm_name: Optional[str] = None
    downstream_arm_name: Optional[str] = None
    upstream_arm: Optional[str] = None
    downstream_arm: Optional[str] = None


class AddPrimerIn(BaseModel):
    name: str
    sequence: str


class RenamePrimerIn(BaseModel):
    name: Optional[str] = None
    sequence: Optional[str] = None


class PrimerRegistryEntryOut(BaseModel):
    name: str
    sequence: str
    direction: Optional[str] = None
    target: Optional[str] = None
    supplier: Optional[str] = None
    site: str  # which sheet tab it came from, e.g. "Hyderabad"


class PolymeraseOption(BaseModel):
    key: str
    description: str
    group: str
    primer_conc_nM: float


class TmBuildIn(BaseModel):
    primer1: str
    primer2: str
    polymerase: str = "phusion_hf"
    primer_conc_nM: Optional[float] = None
    # Primer Set names, if primer1/primer2 came from picking a dropdown entry
    # rather than free typing — purely for labeling the stored result.
    primer1_label: Optional[str] = None
    primer2_label: Optional[str] = None
    # Identifies which "Calculation N" box on Step 7 this came from. Recalculating
    # the same box replaces its own stored result instead of appending a new one;
    # omitting it (or a never-seen key) always appends.
    slot_key: Optional[str] = None


class TmBuildOut(BaseModel):
    id: str
    anneal_at: float
    primer1_length: int
    primer1_gc: float
    primer1_tm: float
    primer2_length: int
    primer2_gc: float
    primer2_tm: float
    compatible: bool
    warnings: List[str]
    primer_conc_nM: float
    polymerase_description: str = ""
    primer1_label: Optional[str] = None
    primer2_label: Optional[str] = None
    slot_key: Optional[str] = None


class IdtAnalyzeIn(BaseModel):
    primer1: str
    primer2: str


class IdtPrimerResult(BaseModel):
    sequence: str
    length: Optional[int] = None
    gc_content: Optional[float] = None
    tm: Optional[float] = None
    hairpin_tm: Optional[float] = None
    hairpin_dg: Optional[float] = None
    self_dimer_dg: Optional[float] = None
    self_dimer_bp: Optional[int] = None


class IdtAnalyzeOut(BaseModel):
    primer1: IdtPrimerResult
    primer2: IdtPrimerResult
    hetero_dimer_dg: Optional[float] = None
    hetero_dimer_bp: Optional[int] = None


class ScreenshotOut(BaseModel):
    id: str
    caption: str
    url: str


class DocumentOut(BaseModel):
    id: str
    caption: str
    source_filename: str
    url: str
    has_idt_data: bool = False
    primer_slot: str = ""


class NcbiFetchOut(BaseModel):
    header: str
    sequence: str
    accession: Optional[str] = None
    seq_start: Optional[int] = None
    strand: Optional[str] = None


class NcbiGeneIdForAccessionOut(BaseModel):
    gene_id: Optional[str] = None


class NcbiProteinForGeneOut(BaseModel):
    header: Optional[str] = None
    sequence: Optional[str] = None
    protein_id: Optional[str] = None


class NcbiSearchCandidate(BaseModel):
    gene_id: str
    symbol: Optional[str] = None
    description: Optional[str] = None
    organism: Optional[str] = None


class NcbiBlastSubmitIn(BaseModel):
    sequence: str
    entrez_query: Optional[str] = None


class NcbiBlastSubmitOut(BaseModel):
    rid: str
    rtoe: Optional[int] = None


class NcbiBlastStatusOut(BaseModel):
    status: str


class NcbiBlastHit(BaseModel):
    accession: Optional[str] = None
    description: Optional[str] = None
    e_value: Optional[str] = None
    bit_score: Optional[str] = None
    hit_from: Optional[int] = None
    hit_to: Optional[int] = None


class GeneAtLocationOut(BaseModel):
    accession: str
    chromosome: Optional[str] = None
    gene_symbol: Optional[str] = None
    locus_tag: Optional[str] = None
    gene_id: Optional[str] = None


class SnapGeneBuildIn(BaseModel):
    protospacer: str
    guide_name: str = "New gRNA"
    nuclease_family: str = Field("Cpf1", pattern="^(Cas9|Cpf1)$")
    # Swaps the template's own KanR resistance marker for a different one —
    # "kanamycin" (default) is the template's own marker, no swap needed.
    antibiotic: str = "kanamycin"
    # /build-genbank only: when given, replaces the template's own stale
    # saved primers with this run's locked Primer Set instead (see
    # snapgene_service.build_cas9_genbank_file). Ignored by /build.
    run_id: Optional[str] = None


class OuterPrimersIn(BaseModel):
    forward_length_bp: int = 27
    reverse_length_bp: int = 19
    # Auto-length-by-Tm: when both given, the lengths above are ignored and
    # the shortest length landing inside [target_tm_min, target_tm_max] is
    # found instead (falls back to whichever length lands closest to the
    # range's midpoint if none land inside it exactly), using NEB's own
    # nearest-neighbor Tm math (same engine as Step 7's Tm Calculator).
    target_tm_min: Optional[float] = None
    target_tm_max: Optional[float] = None
    polymerase: str = "phusion_hf"
    primer_conc_nM: Optional[float] = None
    # Only used when the run has a vector_backbone_sequence saved (from
    # Step 9's "Build Full Donor Construct") — how much of the backbone's
    # own end to copy as each outer primer's non-binding tail, so the donor
    # PCR product and the backbone PCR product can be fused by Gibson
    # Assembly / overlap-extension. Tm/Ta below are for the binding portion
    # only (the tail doesn't anneal in the first PCR cycle).
    vector_tail_length_bp: int = 20


class OuterPrimersOut(BaseModel):
    forward_primer: str
    reverse_primer: str
    forward_length_bp: int
    reverse_length_bp: int
    forward_tm: float
    reverse_tm: float
    anneal_at: float
    primer_conc_nM: float
    polymerase_description: str = ""
    forward_tail: Optional[str] = None
    forward_binding: Optional[str] = None
    reverse_tail: Optional[str] = None
    reverse_binding: Optional[str] = None
    warnings: List[str] = []


class JunctionPrimersIn(BaseModel):
    # Independently user-chosen per side — the real reference primers this
    # was modeled on have a 25bp forward binding region and a 26bp reverse
    # one, so these were never actually equal.
    forward_tail_length_bp: int = 10
    forward_binding_length_bp: int = 25
    reverse_tail_length_bp: int = 10
    reverse_binding_length_bp: int = 26
    # Auto-length-by-Tm: when both given, the binding lengths above are
    # ignored and each seam's binding length is instead grown until its own
    # Tm (NEB's nearest-neighbor math, same engine as Step 7/Outer Primers)
    # lands inside [target_tm_min, target_tm_max] — same idea as Outer
    # Primers' own target-Tm mode, just run once per seam instead of once.
    # Tail lengths are never Tm-targeted: a tail is a non-binding overlap
    # copied from the other segment's end, not something that anneals here.
    target_tm_min: Optional[float] = None
    target_tm_max: Optional[float] = None
    polymerase: str = "phusion_hf"
    primer_conc_nM: Optional[float] = None


class JunctionPrimerPair(BaseModel):
    # One pair per seam along [upstream arm] -> [insert part(s), if any] ->
    # [downstream arm] — a single-piece (or no) insert has exactly one seam;
    # a multi-part insert (e.g. promoter + gene + terminator) has one seam
    # per boundary, matching how a real multi-part donor is actually built
    # and confirmed (verified against a real "C11 ERV29 ... Homology for
    # rad52" plasmid's own primer set).
    seam_name: str
    forward_primer: str
    forward_tail: str
    forward_binding: str
    forward_tail_length_bp: int
    forward_binding_length_bp: int
    forward_tm: Optional[float] = None
    reverse_primer: str
    reverse_tail: str
    reverse_binding: str
    reverse_tail_length_bp: int
    reverse_binding_length_bp: int
    reverse_tm: Optional[float] = None
    warnings: List[str] = []


class JunctionPrimersOut(BaseModel):
    # Per-seam lengths/Tm live on each pair now, not here — in target-Tm mode
    # each seam's own sequence composition can land on a different binding
    # length, so a single global "the" length no longer means anything.
    pairs: List[JunctionPrimerPair]
    primer_conc_nM: Optional[float] = None
    polymerase_description: str = ""


class ConfirmationPrimersIn(BaseModel):
    # Fixed-offset-and-length mode (used when target_tm_min/max below are
    # omitted): each primer sits exactly forward/reverse_offset_bp outside
    # its arm, exactly forward/reverse_primer_length_bp long.
    forward_offset_bp: int = 200
    reverse_offset_bp: int = 200
    forward_primer_length_bp: int = 21
    reverse_primer_length_bp: int = 21
    # Auto-offset-and-length-by-Tm: when target_tm_min/max are both given,
    # the fixed values above are ignored. BOTH the offset (searched across
    # [*_offset_min_bp, *_offset_max_bp]) and the length (searched the same
    # way Outer/Junction/fixed-offset Confirmation Primers already do, 15-45bp)
    # are free to vary — every combination in that 2D space is a candidate —
    # until one is found whose Tm (NEB nearest-neighbor math, same engine as
    # Step 7/Outer/Junction Primers) lands inside [target_tm_min,
    # target_tm_max] AND passes the GC-clamp rule. Offsets are tried from
    # *_offset_max_bp down to *_offset_min_bp (preferring the safer, further-
    # from-the-edit distance first, only shrinking if needed); if nothing in
    # the whole space satisfies both conditions, falls back to whichever
    # (offset, length) landed closest to the middle of the Tm range.
    forward_offset_min_bp: int = 150
    forward_offset_max_bp: int = 200
    reverse_offset_min_bp: int = 150
    reverse_offset_max_bp: int = 200
    target_tm_min: Optional[float] = None
    target_tm_max: Optional[float] = None
    polymerase: str = "phusion_hf"
    primer_conc_nM: Optional[float] = None


class ConfirmationPrimersOut(BaseModel):
    forward_primer: str
    reverse_primer: str
    forward_offset_bp: int
    forward_primer_length_bp: int
    forward_tm: Optional[float] = None
    reverse_offset_bp: int
    reverse_primer_length_bp: int
    reverse_tm: Optional[float] = None
    anneal_at: Optional[float] = None
    primer_conc_nM: Optional[float] = None
    polymerase_description: str = ""
    warnings: List[str] = []


class SopCodeEmployeeOut(BaseModel):
    name: str
    employee_id: str


class SopCodeSuggestionOut(BaseModel):
    suggested_code: str
    employee_id: str
    sequence: int
    year: int


class SopCodeVerifyOut(BaseModel):
    exists: bool


class Cbs7435SearchIn(BaseModel):
    sequence: str
    min_identity_pct: float = 80.0


class Cbs7435SearchOut(BaseModel):
    found: bool
    accession: Optional[str] = None
    chromosome: Optional[str] = None
    strand: Optional[str] = None
    start: Optional[int] = None
    end: Optional[int] = None
    identity_pct: Optional[float] = None
    coverage_pct: Optional[float] = None
    gene_symbol: Optional[str] = None
    locus_tag: Optional[str] = None
    gene_id: Optional[str] = None


class InsertPart(BaseModel):
    # One named piece of a multi-part insert (e.g. "C11 promoter", "ERV29",
    # "AOX1 terminator") — concatenated in order between the two arms.
    # Junction primers are then designed at every boundary, not just one.
    name: str
    sequence: str


class HomologyArmsIn(BaseModel):
    # "knock-out": arms flank a gene body (Gene ID, or Accession + explicit
    # gene_start/gene_end), nothing in between.
    # "knock-in": arms flank a guide's Cas9/Cas12 cut site instead, with the
    # insert going in between — needs cut_site_local_offset (computed by the
    # frontend from the guide picked in Step 4).
    arm_strategy: str = Field("knock-out", pattern="^(knock-out|knock-in)$")

    # Knock-out: locus identification — either a Gene ID, or an Accession
    # with explicit coordinates.
    gene_id: Optional[str] = None
    accession: Optional[str] = None
    gene_start: Optional[int] = None
    gene_end: Optional[int] = None
    strand: Optional[str] = Field(None, pattern="^(plus|minus)$")

    # Knock-in: the guide whose cut site anchors the arms, plus its local
    # offset within the run's own target sequence (0-based, computed
    # frontend-side from the guide's reported position + strand).
    cut_site_local_offset: Optional[int] = None
    guide_grna: Optional[str] = None
    guide_pam: Optional[str] = None
    guide_strand: Optional[str] = None

    upstream_bp: int = 1000
    downstream_bp: int = 1000

    # False ("Build Homology Arms"): pure preview of the two arms, not saved
    # to the run/SOP. True ("Build Full Donor Construct"): combines them —
    # upstream + downstream for knock-out (nothing in between, unless a
    # marker-replacement insert is given too), upstream + insert +
    # downstream for knock-in (insert required) — and persists to the run.
    build_full_donor: bool = False
    insert_sequence: Optional[str] = None
    # Multi-part insert (e.g. promoter + gene + terminator) — when given,
    # takes precedence over insert_sequence for both the full donor sequence
    # and where Junction Primers puts each seam.
    insert_parts: Optional[List[InsertPart]] = None
    # The vector you're cloning the donor into (e.g. pUC19), linearized at
    # the insertion site — its own END sits against the upstream arm's
    # start, its own START sits against the downstream arm's end (same
    # backbone plays both outer seams, since a plasmid is circular). When
    # given, Outer Primers gets a homologous tail copied from this backbone
    # instead of being a plain slice off the arm — verified against a real
    # donor's own primers (176/177 amplify the pUC19 backbone; the outer
    # primers carry a matching tail so the two PCR products can be fused by
    # Gibson Assembly / overlap-extension).
    vector_backbone_sequence: Optional[str] = None

    # Display names for the two arms in the donor GenBank's own features —
    # same "user can rename it" flexibility as the Primer Set, just simpler
    # (there's only ever one of each, so no separate lock step) — defaults
    # to "Upstream/Downstream homology arm" when left blank.
    upstream_arm_name: Optional[str] = None
    downstream_arm_name: Optional[str] = None


class HomologyArmsOut(BaseModel):
    arm_strategy: str = "knock-out"
    accession: str
    strand: str
    gene_start: Optional[int] = None
    gene_end: Optional[int] = None
    gene_symbol: Optional[str] = None
    locus_tag: Optional[str] = None
    gene_sequence: Optional[str] = None
    gene_len: Optional[int] = None
    cut_site: Optional[int] = None
    guide_grna: Optional[str] = None
    guide_pam: Optional[str] = None
    upstream_arm: str
    downstream_arm: str
    upstream_len: int
    downstream_len: int
    insert_sequence: Optional[str] = None
    insert_parts: Optional[List[InsertPart]] = None
    full_donor_sequence: Optional[str] = None
    vector_backbone_sequence: Optional[str] = None
    upstream_arm_name: Optional[str] = None
    downstream_arm_name: Optional[str] = None
