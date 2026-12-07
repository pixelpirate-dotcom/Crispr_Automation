"""Renders the run's current state into one of two Benchling-matching SOP
documents — "Design gRNA" and "Design Homology Arm" — each reproducing its
lab notebook template's exact sections/rows/columns. Only cells the app can
actually compute get auto-filled; every other row renders as a blank cell,
same as an untouched row in the real Benchling entry (filled in by hand once
pasted in), rather than guessing or fabricating a value.
"""
import base64
import datetime
import html as _html
import os

import weasyprint

from ..services import chopchop_service

_LOGO_CACHE: dict = {}


def _logo_data_uri() -> str:
    """Embeds the Phyx44 logo directly as a base64 data URI instead of the
    old relative "/phyx44-logo.png" path — a relative path only resolves
    against the page's own origin, and even an absolute localhost URL isn't
    reachable from Benchling/Google Docs' own servers once the SOP is
    copied out of the app, so the logo silently failed to render in either
    paste. A data URI needs no fetch at all, so it survives both. Read
    once and cached — this file never changes at runtime.
    """
    if "uri" not in _LOGO_CACHE:
        frontend_dir = os.environ.get("CHOPTOP_FRONTEND_DIR", "/app/frontend")
        path = os.path.join(frontend_dir, "phyx44-logo.png")
        try:
            with open(path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("ascii")
            _LOGO_CACHE["uri"] = f"data:image/png;base64,{b64}"
        except OSError:
            _LOGO_CACHE["uri"] = "/phyx44-logo.png"
    return _LOGO_CACHE["uri"]

CSS = """
:root{ --ink:#000; --muted:#6b6b6b; --fill:#e2e2e2; --hair:#c9c9c9; }
*{box-sizing:border-box;}
body{
  font-family:"Times New Roman",Times,"Liberation Serif",serif;
  color:#000; background:#e6e6e6; margin:0; padding:40px 16px;
}
.paper{
  background:#fff; max-width:900px; margin:0 auto; padding:56px 60px 48px;
  border:1px solid #000; box-shadow:0 1px 2px rgba(0,0,0,.15),0 12px 28px rgba(0,0,0,.18);
}
@media print{
  body{ background:#fff; margin:0; padding:0; }
  .paper{ border:none; box-shadow:none; max-width:none; margin:0; padding:0; }
}
.doc-head{display:flex; justify-content:space-between; align-items:flex-start; gap:24px;
  border-bottom:3px double #000; padding-bottom:14px; margin-bottom:6px;}
.doc-head img{height:52px; width:auto; display:block;}
.doc-idblock{text-align:right; font-size:11px; line-height:1.6; font-family:Georgia,serif;}
.doc-idblock .row{display:flex; gap:10px; justify-content:flex-end;}
.doc-idblock .k{color:var(--muted); white-space:nowrap;}
.doc-idblock .v{font-weight:700; min-width:140px; text-align:left;}
h1.doc-title{font-size:19px; font-weight:700; margin:6px 0 4px;}
p.doc-subtitle{margin:0 0 20px; color:var(--muted); font-size:13px;}
.sec{margin-bottom:20px; page-break-inside:avoid; break-inside:avoid;}
.sec h3{font-size:13px; font-weight:700; background:var(--fill); border:1px solid #000;
  padding:5px 10px; margin:0; text-align:center;}
.freetext{white-space:pre-wrap; margin:6px 0; font-size:13px;}
table{width:100%; table-layout:fixed; border-collapse:collapse; margin:0 0 18px; font-size:11px;
  page-break-inside:avoid; break-inside:avoid;}
tr{page-break-inside:avoid; break-inside:avoid;}
th,td{border:1px solid #000; padding:5px 8px; text-align:left; vertical-align:top; word-break:break-word; overflow-wrap:anywhere;}
th{background:var(--fill); color:#000; text-transform:uppercase; font-size:9.5px; letter-spacing:.03em;}
td.row-label{background:var(--fill); font-weight:700;}
td.mono, .mono{font-family:"Courier New",Courier,monospace; word-break:break-all; font-size:10px;}
.gallery{display:flex; flex-wrap:wrap; gap:12px; margin:8px 0 14px;}
.gallery figure{margin:0; width:180px; font-size:10.5px;}
.gallery img{width:100%; border:1px solid #000; display:block; margin-bottom:4px;}
.banner{background:var(--fill); border:1px solid #000; padding:8px 14px; font-size:12px; margin-bottom:18px;}
"""


def _e(value) -> str:
    if value is None or value == "":
        return ""
    return _html.escape(str(value))


def _freetext_or_blank(value) -> str:
    return f'<p class="freetext">{_e(value)}</p>' if value else ""


def _attach_reminder() -> str:
    """A file attachment can never be created by a paste (see the "Snapgene
    files" sections below) — a person always has to drag/upload the real
    file into Benchling themselves. This is just a visible nudge sitting
    right where that attachment belongs, so it isn't forgotten; it carries
    no data and reads nothing from `run`.

    Plain italic text, no background/table — wrapping it in a table cell to
    force a reliable highlight color turned it into an actual Benchling
    Table object (its own "Table6"/"Table7" widget with row numbers and an
    "Add rows" control), which is worse clutter than just skipping the
    highlight. A blank spacer paragraph and a real <hr> tag both get
    stripped by Benchling's paste sanitizer (only the plain italic text
    survives there), so the separator has to be plain text too: a dashed
    line inside its own paragraph, which Benchling can't strip since it's
    just characters.
    """
    return f'<p style="font-style:italic;">Insert attachment here</p>{_section_sep()}'


def _section_sep() -> str:
    """A visible break between one top-level section and the next (e.g.
    above "Project details", "gRNA details", etc). Same reasoning as the
    attach-reminder separator above: Benchling's paste strips both <hr> and
    blank/whitespace-only paragraphs, so the only thing that reliably shows
    up as a line is real text — a dashed line inside its own paragraph.
    """
    return '<p>&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;&#8213;</p>'


def _grid(title: str, rows: list, col_headers: list = None) -> str:
    """One Benchling-style grid: title bar, optional header row, then one row
    per `rows` entry — `rows[i]` is (label, *values), values left blank
    (rendered as an empty cell) wherever the app has nothing to fill in.

    Column widths are set via an explicit <colgroup> (not just the
    stylesheet's table-layout:fixed) because a "Copy Benchling"/"Copy for
    Google Docs" paste only ever carries this function's own returned HTML,
    never the <style> block in <head> — a width that lived only in the
    stylesheet vanished on paste and let Google Docs' own layout guesser
    crush the label column. <colgroup> is real markup, so it survives.
    """
    head = ""
    if col_headers:
        head = "<tr><th></th>" + "".join(f"<th>{_e(h)}</th>" for h in col_headers) + "</tr>"
    body = "".join(
        "<tr><td class='row-label'>" + _e(r[0]) + "</td>"
        + "".join(f"<td>{_e(v)}</td>" for v in r[1:]) + "</tr>"
        for r in rows
    )
    n_value_cols = max((len(r) - 1 for r in rows), default=1) or 1
    label_pct = 22
    value_pct = (100 - label_pct) / n_value_cols
    colgroup = (
        f'<colgroup><col style="width:{label_pct}%">'
        + f'<col style="width:{value_pct:.2f}%">' * n_value_cols
        + "</colgroup>"
    )
    # Visually hidden (not display:none — that risks being stripped by a
    # paste sanitizer) — the .sec h3 above is this table's real, visible
    # title. This <caption> exists only so a Benchling/Google Docs paste,
    # which turns each <table> into its own named object, has a real name
    # to read instead of always defaulting to "Table1"/"Table2"/etc — not
    # guaranteed either destination actually uses it, but costs nothing to
    # include.
    caption = (
        '<caption style="position:absolute;width:1px;height:1px;overflow:hidden;'
        f'clip:rect(0,0,0,0);white-space:nowrap;">{_e(title)}</caption>'
    )
    # Inline style (not just the .sec h3 stylesheet rule) — a Benchling/
    # Google Docs paste never carries the <style> block, so this needs to
    # travel with the tag itself. #dce8f7 matches the app's own banner
    # strips/th color fix, kept consistent everywhere.
    h3_style = "background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;"
    return f'<div class="sec"><h3 style="{h3_style}">{_e(title)}</h3><table>{caption}{colgroup}{head}{body}</table></div>'


def _guide_row_for(run) -> dict:
    """The CHOPCHOP row matching the currently-selected guide (Step 5's
    cassette_result), if both exist — carries GC%/strand/self-complementarity/
    mismatch-bucket/efficiency for that one guide.
    """
    if run.chopchop_df is None or run.chopchop_df.empty or not run.cassette_result:
        return {}
    target = run.cassette_result.get("grna")
    for g in chopchop_service.guide_dicts(run.chopchop_df):
        if g.get("grna") == target:
            return g
    return {}


def _cctop_off_target_note(run) -> str:
    """CCTop's own off-target count for the specific SELECTED guide (matched
    by sequence in run.cctop_scan_result["guides"]) — not the scan's overall
    total_guides count, which is unrelated (how many candidate sites CCTop
    found in total, not off-targets for this one guide).
    """
    if not run.cctop_scan_result or not run.cassette_result:
        return ""
    target = run.cassette_result.get("grna")
    for g in run.cctop_scan_result.get("guides") or []:
        if g.get("grna") == target:
            n = g.get("cctop_off_targets", 0)
            return "No" if n == 0 else f"Yes ({n} off-target{'s' if n != 1 else ''})"
    return ""


def _current_primer_label(run, seq):
    """The primer's CURRENT registered name in the Primer Set — may have
    been renamed away from its original default (e.g. "Forward Primer" ->
    a lab ID like "DIPS B-945"). Only used for display (the SOP's "Name"
    row); Tm matching can't rely on this — see `_forward_reverse_tm`.
    """
    seq_u = (seq or "").upper().strip()
    for p in run.primer_set or []:
        if (p.get("sequence") or "").upper().strip() == seq_u:
            return p.get("name")
    return None


def _forward_reverse_tm(run):
    """Step 7 always auto-fills its first calculation block (slot_key "1")
    with the Forward/Reverse primer's own BINDING region — the non-annealing
    5' tail (ribozyme/linker sequence introducing the new guide) is excluded,
    since only the binding region's Tm is thermodynamically meaningful. That
    binding-region substring is a different, shorter string than the full
    registered "Forward Primer"/"Reverse Primer" sequence though, so neither
    a sequence match nor a label match (it typically comes back labeled
    "Custom", since the shorter substring doesn't match anything registered)
    can find it — slot_key "1" is the only reliable, deterministic way to
    identify this specific calculation regardless of how it got labeled.
    """
    for r in run.tm_results or []:
        if r.get("slot_key") == "1":
            return r.get("primer1_tm"), r.get("primer2_tm")
    return None, None


def _tm_by_label(run, label):
    """Unlike Forward/Reverse (see `_forward_reverse_tm`), the confirmation
    and lab primers are used as-is with no separate binding-region split, so
    a plain label match against Step 7's results is reliable here.
    """
    if not label:
        return None
    for r in run.tm_results or []:
        if r.get("primer1_label") == label:
            return r.get("primer1_tm")
        if r.get("primer2_label") == label:
            return r.get("primer2_tm")
    return None


def _seq_for_primer_slot(run, slot: str) -> str:
    """The sequence for a Step 8 upload slot (1-4), identified by the
    structural primer_slot tag sent with that upload — not by caption/name,
    which is free text the user can set to anything (e.g. slot 3 might be
    named "Confirmation Primer", slot 4 "DIPS B-14"). Pulled from that
    document's own extracted IDT "analyze.sequence" (cleaned), since that's
    the actual sequence IDT analyzed for that upload.
    """
    for d in run.documents or []:
        if d.get("primer_slot") == slot:
            seq = ((d.get("idt_data") or {}).get("analyze") or {}).get("sequence")
            if seq:
                return _clean_seq_for_match(seq)
    return ""


def _clean_seq_for_match(s) -> str:
    """IDT's own extracted "sequence" field is formatted for display, e.g.
    "5'- ACG AAA CGA ... -3'" (prime marks + codon-grouped spacing) — strip
    everything but the actual bases so it can be compared against our own
    plain primer strings.
    """
    return "".join(c for c in str(s).upper() if c in "ACGTUN")


def _idt_lookup(run) -> dict:
    """Maps an exact primer sequence (bases only, uppercased) to whatever IDT
    OligoAnalyzer data (hairpin/self-dimer) was extracted from an uploaded
    .mhtml page for that sequence in Step 8 — the live IDT API this could
    otherwise call is currently blocked account-side (see Step 8's own note),
    so document-derived data is the only real source available today.
    """
    lookup = {}
    for d in run.documents or []:
        idt = d.get("idt_data") or {}
        seq = (idt.get("analyze") or {}).get("sequence")
        if seq:
            lookup[_clean_seq_for_match(seq)] = idt
    return lookup


def _last_hetero_dimer_dg(run):
    """Hetero-dimer ΔG is inherently a per-pair value, not per-sequence, and
    IDT's extracted data doesn't carry which two primers were paired — so
    (same limitation the old prose SOP had) this just surfaces the most
    recently uploaded hetero-dimer result as this run's one pairwise figure,
    rather than guessing which primer pair it belonged to.
    """
    for d in reversed(run.documents or []):
        hd = (d.get("idt_data") or {}).get("hetero_dimer")
        if hd:
            return hd.get("delta_g")
    return None


def _hom_anneal_at(run, slot_key):
    """Annealing temperature for one of the Homology Arm's own Tm Calculator
    pairs ("hom_up"/"hom_down"/"hom_conf", see app.js's
    HOM_TM_DEFAULT_PAIRS/initHomTmCalculator) — a dedicated slot_key
    namespace in the same shared run.tm_results list gRNA's Step 7 uses, so
    this never collides with gRNA's own numeric slots there.
    """
    for r in run.tm_results or []:
        if r.get("slot_key") == slot_key:
            return r.get("anneal_at")
    return None


def _today_str() -> str:
    d = datetime.date.today()
    return f"{d.day:02d}/{d.month:02d}/{d.year}"


def _gc_pct(seq) -> str:
    seq = (seq or "").upper()
    bases = [c for c in seq if c in "ACGT"]
    if not bases:
        return ""
    gc = sum(1 for c in bases if c in "GC")
    return f"{gc / len(bases) * 100:.0f}%"


def _primer_col(seq, run, idt_lookup, hetero_dg, tm=None) -> list:
    """One filled-in primer column for a Primer-details table: Sequence/bp/
    GC/Tm/Self-dimer ΔG/Hetero-dimer ΔG/Hairpin ΔG/Hairpin Tm.

    Tm is always passed in explicitly by the caller (homology-arm primer
    dicts carry their own forward_tm/reverse_tm; the gRNA cassette's Forward/
    Reverse primers get theirs from `_forward_reverse_tm`'s slot_key lookup)
    rather than derived here, since matching a Tm result back to "which
    primer is this" can't reliably be done by sequence or label alone (see
    `_forward_reverse_tm`'s docstring). Hairpin/self-dimer/hetero-dimer all
    come from a Step 8 IDT upload of this exact sequence — hetero-dimer is
    inherently a pairwise value, but each primer's own uploaded page already
    reports the ΔG of that primer against whichever partner it was actually
    run against, so matching by this sequence (same as hairpin/self-dimer)
    surfaces the correct pair-specific figure instead of a run-wide guess
    (`hetero_dg` is the caller's old single-value fallback, kept only for
    when this exact sequence has no IDT upload of its own). Every field
    stays blank when there's no real source, never fabricated.
    """
    if not seq:
        return ["", "", "", "", "", "", "", ""]
    seq_u = _clean_seq_for_match(seq)
    idt = idt_lookup.get(seq_u, {})
    hairpin = idt.get("hairpin") or {}
    top = hairpin.get("top") or {}
    self_dimer = idt.get("self_dimer") or {}
    own_hetero_dg = (idt.get("hetero_dimer") or {}).get("delta_g")
    return [
        seq, len(seq), _gc_pct(seq), (tm if tm is not None else ""),
        self_dimer.get("delta_g", ""),
        own_hetero_dg if own_hetero_dg is not None else (hetero_dg if hetero_dg is not None else ""),
        top.get("delta_g", ""), top.get("tm", ""),
    ]


def render_grna_sop_html(run, for_pdf: bool = False) -> str:
    guide = _guide_row_for(run)
    idt_lookup = _idt_lookup(run)
    hetero_dg = _last_hetero_dimer_dg(run)
    pr = run.primer_result or {}

    general_info = _grid("General Info", [
        ("Title of the project", run.project_title),
        ("Date", _today_str()),
        ("Lead", run.employee_name),
        ("Approver", run.approver),
    ])

    # "Project Title"/"Owner" dropped here — same info as General Info's
    # "Title of the project"/"Lead" just above. Reviewer stays — it's a
    # distinct role from Approver (employee who reviews vs. the manager
    # who signs off), not a duplicate.
    project_details = _grid("Project details", [
        ("Project code", run.project_code),
        ("Project Goal", run.project_goal),
        ("Reviewer", run.reviewer),
        ("Description", run.project_summary),
        ("Reference paper for gRNA, if any", run.reference_paper),
        ("Antibiotic marker", run.antibiotic_marker),
        ("Template", run.template_name),
        ("Plasmid", run.plasmid_name),
        ("Glycerol stock", run.glycerol_stock),
    ])

    guide_details = _grid("gRNA details", [
        ("Gene/Locus targeted", run.sequence_name or run.gene_description),
        ("Accession number of the gene (Attach link)", run.genbank_id),
        ("Input sequence given", run.seq_clean),
        ("Tool used to choose gRNA sequence", run.chopchop_scoring_used),
        ("20 bp gRNA sequence chosen", run.cassette_result.get("grna") if run.cassette_result else ""),
        ("PAM sequence present? (Y/N)", ("Y" if run.cassette_result.get("pam") else "N") if run.cassette_result else ""),
        ("Strand (+/-)", guide.get("strand", "")),
        ("GC content", guide.get("gc_content", "")),
        ("Self-complimentary", guide.get("self_complementarity", "")),
        ("Mismatches- MM0", guide.get("mm0", "")),
        ("Mismatches- MM1", guide.get("mm1", "")),
        ("Mismatches- MM2", guide.get("mm2", "")),
        ("Mismatches- MM3", guide.get("mm3", "")),
        ("gRNA efficiency (%)", guide.get("efficiency", "")),
        ("Any off-target mention in CCTOP?", _cctop_off_target_note(run)),
    ])

    snapgene_files = '<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Snapgene files</h3>'
    snapgene_files += '<p class="freetext">1. Template plasmid used in Snapgene/benchling</p>'
    snapgene_files += _attach_reminder()
    if run.snapgene_screenshots:
        figs = "".join(
            f'<figure><img src="/api/runs/{run.run_id}/cassette-screenshots/{s["id"]}" alt="Plasmid map">'
            f'<figcaption>{_e(s.get("caption")) or "Plasmid map"}</figcaption></figure>'
            for s in run.snapgene_screenshots
        )
        snapgene_files += f'<div class="gallery">{figs}</div>'
    snapgene_files += '<p class="freetext">2. New gRNA plasmid Snapgene file</p>'
    snapgene_files += _attach_reminder()
    snapgene_files += "</div>"

    construction_details = _grid("Magenta plasmid construction details", [
        ("New gRNA sequence replaced? (Y/N)", run.magenta_grna_replaced),
        ("Orientation checked? (Y/N)", run.magenta_orientation_checked),
        ("6 bp complimentary to first 6 bp of gRNA (5' to 3' of bottom strand) checked (Y/N)", run.magenta_six_bp_checked),
        ("Antibiotic resistance marker for Magenta plasmid", run.magenta_antibiotic_marker),
        ("Outward PCR Annealing Temperature", run.magenta_annealing_temp),
        ("Sequencing primer to be used", run.magenta_sequencing_primer),
    ])

    fwd = pr.get("forward_primer", "")
    rev = pr.get("reverse_primer", "")
    # The Primer Set lets primers be renamed (e.g. to a lab ID like "DIPS
    # B-945") — Step 7's Tm results are labeled with whatever that CURRENT
    # name was at calculation time, not the original "Forward Primer"/
    # "Reverse Primer" default, so look that current name up rather than
    # assuming it's still the default.
    fwd_label = _current_primer_label(run, fwd) or "Forward Primer"
    rev_label = _current_primer_label(run, rev) or "Reverse Primer"
    # Step 8's Primer 3 (confirmation) + Primer 4 (lab primer) together form
    # the colony PCR confirmation pair — identified by their structural
    # primer_slot tag on the upload, not by name (either can be renamed to
    # anything, e.g. a lab ID like "DIPS B-14").
    conf_seq = _seq_for_primer_slot(run, "3")
    lab_seq = _seq_for_primer_slot(run, "4")
    conf_label = _current_primer_label(run, conf_seq) or "Confirmation Primer"
    lab_label = _current_primer_label(run, lab_seq) or "Lab Primer"
    primer_rows = [
        ("Name", fwd_label if fwd else "", rev_label if rev else "",
         conf_label if conf_seq else "", lab_label if lab_seq else ""),
    ]
    # _primer_col returns [seq, bp, gc, tm, self_dimer_dg, hetero_dg, hairpin_dg, hairpin_tm].
    # "Self dimer Tm" / "hetero dimer Tm" are a naming quirk in the template —
    # confirmed with the lab that ΔG is the actual intended value for those
    # rows (IDT never reports a literal Tm for a dimer, only ΔG), so they
    # reuse the same ΔG figures as "Self dimer delta G".
    fwd_tm, rev_tm = _forward_reverse_tm(run)
    fwd_col = _primer_col(fwd, run, idt_lookup, hetero_dg, tm=fwd_tm)
    rev_col = _primer_col(rev, run, idt_lookup, hetero_dg, tm=rev_tm)
    conf_col = _primer_col(conf_seq, run, idt_lookup, hetero_dg, tm=_tm_by_label(run, conf_label))
    lab_col = _primer_col(lab_seq, run, idt_lookup, hetero_dg, tm=_tm_by_label(run, lab_label))
    row_specs = [
        ("Sequence (5'-3')", 0), ("No. of base pair", 1), ("GC content", 2),
        ("Tm for the binding region", 3), ("Self dimer Tm", 4), ("hetero dimer Tm", 5),
        ("Hairpin loop delta G", 6), ("Hairpin loop Tm", 7), ("Self dimer delta G", 4),
        ("Expected amplicon size", None),
    ]
    for label, idx in row_specs:
        fwd_v = fwd_col[idx] if idx is not None else ""
        rev_v = rev_col[idx] if idx is not None else ""
        conf_v = conf_col[idx] if idx is not None else ""
        lab_v = lab_col[idx] if idx is not None else ""
        primer_rows.append((label, fwd_v, rev_v, conf_v, lab_v))
    primer_details = _grid(
        "Primer details", primer_rows,
        ["Forward primer", "Reverse primer", "Forward primer for colony PCR confirmation", "Reverse primer for colony PCR confirmation"],
    )

    body = (
        general_info + project_details + guide_details
        + primer_details + construction_details + snapgene_files
    )
    return _wrap_html(run, "Design gRNA", body, for_pdf=for_pdf)


def render_homology_sop_html(run, for_pdf: bool = False) -> str:
    arms = run.homology_arms or {}
    idt_lookup = _idt_lookup(run)
    hetero_dg = _last_hetero_dimer_dg(run)
    is_knockout = arms.get("arm_strategy") == "knock-out"

    general_info = _grid("General Info", [
        ("Title of the project", run.project_title),
        ("Date", _today_str()),
        ("Lead", run.employee_name),
        ("Approver", run.approver),
    ])

    # "Project Title"/"Owner" dropped here — same info as General Info's
    # "Title of the project"/"Lead" just above. Reviewer stays — it's a
    # distinct role from Approver (employee who reviews vs. the manager
    # who signs off), not a duplicate.
    project_details = _grid("Project details", [
        ("Project code", run.project_code),
        ("Project Goal", run.project_goal),
        ("Reviewer", run.reviewer),
        ("Description/Hypothesis", run.project_summary),
        ("Reference paper if any", run.reference_paper),
    ])

    # "Locus chosen" — Gene symbol + GenBank ID + Coordinates + Locus tag,
    # same combined-detail format the CBS 7435 check already shows
    # elsewhere in the app — built from whatever of those 4 pieces the
    # homology-arms build actually resolved (gene_symbol/locus_tag come
    # from a real NCBI feature-table lookup, knock-out only; missing pieces
    # are skipped rather than left as empty separators).
    locus_parts = []
    if arms.get("gene_symbol"):
        locus_parts.append(arms["gene_symbol"])
    if arms.get("accession"):
        locus_parts.append(arms["accession"])
    if is_knockout and arms.get("gene_start") and arms.get("gene_end"):
        locus_parts.append(f"{arms['gene_start']}-{arms['gene_end']}")
    if arms.get("locus_tag"):
        locus_parts.append(arms["locus_tag"])
    locus = " | ".join(locus_parts)

    # Same accession the "Locus chosen" row above uses, but with its own
    # coordinates appended here too — this row is specifically about WHERE
    # the gene sequence came from, so the bare accession alone (no
    # coordinates) doesn't actually pin down which gene on that record.
    accession_with_coords = arms.get("accession", "")
    if is_knockout and arms.get("gene_start") and arms.get("gene_end") and accession_with_coords:
        accession_with_coords = f"{accession_with_coords} ({arms['gene_start']}-{arms['gene_end']})"

    general_details = _grid("General details", [
        # Derived rather than separately asked for: the strategy the user
        # already picked in Step 9, the gene's own real symbol (falling
        # back to Step 2's free-text description when NCBI couldn't
        # resolve one — e.g. a knock-in with no Gene ID anchor), and the
        # gene's own sequence already fetched from NCBI when the arms were
        # built (knock-out only — a knock-in's arms flank a guide's cut
        # site, not a gene body, so there's no single "gene sequence" to
        # show there).
        ("Overexpression or Deletion?", "Deletion" if is_knockout else "Overexpression"),
        ("Gene targeted for overexpression/deletion", arms.get("gene_symbol") or run.gene_description),
        ("Gene sequence", arms.get("gene_sequence", "") if is_knockout else ""),
        ("Source of Gene sequence (eg: literature/KEGG/NCBI) and accession number", accession_with_coords),
        ("Gene for overexpression/deletion checked for alignment with correct PX chromosomes?", run.hom_alignment_checked),
        ("Parent PX strain to be used", run.hom_parent_px_strain),
        ("Antibiotic resistance in parent strain", run.hom_antibiotic_resistance_parent),
        ("Locus chosen", locus),
        ("gRNA to be used", run.cassette_result.get("grna") if run.cassette_result else ""),
        ("gRNA plasmid to be used", run.hom_grna_plasmid),
        ("Antibiotic marker in gRNA", run.antibiotic_marker),
    ])

    cloning_strategy = f'<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Brief description of cloning strategy</h3><p class="freetext">{_e(run.hom_strategy_description)}</p></div>'

    construct_making = _grid("Construct making for pUC19 Homology Arm plasmid for overexpression", [
        ("Gene for overexpression", run.hom_construct_gene),
        ("Promoter for overexpression gene", run.hom_construct_promoter),
        ("Terminator for overexpression gene", run.hom_construct_terminator),
        ("Has internal antibiotic cassette? (Y/N)", run.hom_construct_has_antibiotic_cassette),
        ("If yes for (4), which antibiotic?", run.hom_construct_antibiotic_cassette_marker),
    ])

    # A knock-out donor has no vector backbone and no separate insert parts
    # (it's just the two arms) — those 5 file sections would just be
    # clutter with nothing to ever fill in, so only knock-in gets them.
    files_sections = [
        f'<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Snapgene/benchling file for newly designed construct</h3>{_freetext_or_blank(run.hom_snapgene_file)}{_attach_reminder()}</div>'
    ]
    if not is_knockout:
        files_sections += [
            f'<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Plasmid template for vector backbone</h3>{_freetext_or_blank(run.hom_vector_backbone_template)}{_attach_reminder()}</div>',
            f'<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Template for Insert 1</h3>{_freetext_or_blank(run.hom_insert1_template)}{_attach_reminder()}</div>',
            f'<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Template for Insert 2</h3>{_freetext_or_blank(run.hom_insert2_template)}{_attach_reminder()}</div>',
            f'<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Template for Insert 3</h3>{_freetext_or_blank(run.hom_insert3_template)}{_attach_reminder()}</div>',
            f'<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Template for Insert 4</h3>{_freetext_or_blank(run.hom_insert4_template)}{_attach_reminder()}</div>',
        ]

    op = arms.get("outer_primers") or {}
    cp = arms.get("confirmation_primers") or {}
    # This run's own Confirmation Primer sequences — needed unconditionally
    # below for the DELETION table (which fills its own confirmation columns
    # only for a knock-out build), independent of whatever the overexpression
    # table below decides to show.
    cp_fwd_raw = cp.get("forward_primer", "")
    cp_rev_raw = cp.get("reverse_primer", "")

    overexpr_cols = [
        "Forward primer for Insert 1", "Reverse primer for Insert 1",
        "Forward Primer for Insert 2", "Reverse primer for Insert 2",
        "Forward Primer for Insert 3", "Reverse primer for Insert 3",
        "Forward primer for Insert 4", "Reverse primer for Insert 4",
        "Forward primer for vector backbone", "Reverse primer for vector backbone",
        "Forward primer for colony PCR confirmation", "Reverse primer for colony PCR confirmation",
        "Forward short primer", "Reverse Short primer", "P", "Q",
    ]
    # This whole table is specifically for an overexpression/knock-in build —
    # a knock-out also designs Outer/Confirmation primers (for the deletion
    # cassette table further down instead), so without this gate they used
    # to leak into this table too even for a plain knock-out.
    if is_knockout:
        vb_fwd = vb_rev = cp_fwd = cp_rev = ""
        vb_fwd_tm = vb_rev_tm = vb_anneal = None
    else:
        # Only the two columns with a confident, non-guessed mapping get
        # filled — this app's multi-part-insert model doesn't map cleanly
        # onto fixed Insert 1-4 slots, so those stay blank rather than
        # forced into place.
        vb_fwd = op.get("forward_tail") or op.get("forward_primer") or ""
        vb_rev = op.get("reverse_tail") or op.get("reverse_primer") or ""
        cp_fwd = cp_fwd_raw
        cp_rev = cp_rev_raw
        vb_fwd_tm = op.get("forward_tm")
        vb_rev_tm = op.get("reverse_tm")
        vb_anneal = op.get("anneal_at")
    overexpr_seqs = ["", "", "", "", "", "", "", "", vb_fwd, vb_rev, cp_fwd, cp_rev, "", "", "", ""]
    # Tm for the two columns with a real source (outer/vector-backbone primers
    # carry their own forward_tm/reverse_tm directly; confirmation primers
    # don't store one anywhere, so that pair's Tm stays blank).
    overexpr_tms = [None, None, None, None, None, None, None, None,
                     vb_fwd_tm, vb_rev_tm, None, None,
                     None, None, None, None]
    overexpr_anneal = [None, None, None, None, None, None, None, None,
                        vb_anneal, vb_anneal, None, None,
                        None, None, None, None]

    overexpr_rows = [("Name", *["" for _ in overexpr_cols])]
    metric_labels = ["Template details", "Sequence (5'-3')", "No. of base pair", "GC content",
                      "Tm for binding region", "Hairpin loop Tm", "Self dimer (ΔG (kcal/mol)",
                      "hetero dimer ΔG (kcal/mol)", "Annealing temperature",
                      "Recommended additions (GC enhancer/glycerol)",
                      "Expected size for positive clones for E.coli",
                      "Expected sizes for negative clones for E. coli",
                      "Expected size for positive clones for PX",
                      "Expected sizes for negative clones PX"]
    # The 3 "Expected size" rows above have no computed source at all —
    # Step 11's manual-fill grid (see app.js) is the only way they're ever
    # populated, one value per overexpr_cols column (16 of them).
    overexpr_manual = run.hom_overexpr_manual or {}

    def _overexpr_manual_cell(row_key, ci):
        vals = overexpr_manual.get(row_key) or []
        return vals[ci] if ci < len(vals) else ""

    overexpr_manual_row_keys = {
        "Expected sizes for negative clones for E. coli": "expected_neg_ecoli",
        "Expected size for positive clones for PX": "expected_pos_px",
        "Expected sizes for negative clones PX": "expected_neg_px",
    }
    cols_data = [
        _primer_col(s, run, idt_lookup, hetero_dg, tm=overexpr_tms[i]) if s else ["", "", "", "", "", "", "", ""]
        for i, s in enumerate(overexpr_seqs)
    ]
    for label in metric_labels:
        row = [label]
        for ci in range(len(overexpr_cols)):
            if label == "Template details":
                row.append("")
            elif label == "Sequence (5'-3')":
                row.append(overexpr_seqs[ci])
            elif label == "No. of base pair":
                row.append(cols_data[ci][1])
            elif label == "GC content":
                row.append(cols_data[ci][2])
            elif label == "Tm for binding region":
                row.append(cols_data[ci][3])
            elif label == "Hairpin loop Tm":
                row.append(cols_data[ci][7])
            elif label.startswith("Self dimer"):
                row.append(cols_data[ci][4])
            elif label.startswith("hetero dimer"):
                row.append(cols_data[ci][5])
            elif label == "Annealing temperature":
                row.append(overexpr_anneal[ci] if overexpr_anneal[ci] is not None else "")
            elif label in overexpr_manual_row_keys:
                row.append(_overexpr_manual_cell(overexpr_manual_row_keys[label], ci))
            else:
                row.append("")
        overexpr_rows.append(tuple(row))
    # Split into two 8-column tables instead of one 16-column table — 16
    # columns squeezed onto an A4-width page (or a Google Docs/Benchling
    # paste) leaves each one too narrow to hold even short values without
    # wrapping letter-by-letter; two 8-column halves fit comfortably.
    overexpr_cols_a, overexpr_cols_b = overexpr_cols[:8], overexpr_cols[8:]
    overexpr_rows_a = [(r[0], *r[1:9]) for r in overexpr_rows]
    overexpr_rows_b = [(r[0], *r[9:17]) for r in overexpr_rows]
    overexpr_primers = (
        _grid("Primer details for homology arms of overexpression Construct (1/2)", overexpr_rows_a, overexpr_cols_a)
        + _grid("Primer details for homology arms of overexpression Construct (2/2)", overexpr_rows_b, overexpr_cols_b)
    )

    other_details = _grid("Other details", [
        ("Restriction digestion confirmation and expected sizes (if needed)", run.hom_restriction_digestion_confirmation),
        ("Sequencing primers and the region to be covered", run.hom_sequencing_primers_region),
    ])

    annotated_files = f'<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Snapgene files for homology arms with primers annotated</h3>{_attach_reminder()}</div>'

    jp = (arms.get("junction_primers") or {}).get("pairs") or []
    # Each "arm" column pairs an OUTER primer (the arm's own far/outer end)
    # with a JUNCTION primer (the arm's near end, at the fusion seam) — that
    # pair is what actually amplifies just that one arm, e.g. via overlap-
    # extension PCR. Upstream = Outer Forward + (first seam's) Junction
    # Reverse; Downstream = (last seam's) Junction Forward + Outer Reverse.
    # With exactly one seam (a plain 2-arm knockout, no insert) "first" and
    # "last" are the same junction pair, but its forward and reverse sides
    # are still two different sequences, so nothing gets duplicated. Only
    # the junction side stays blank if no junction primers were designed —
    # the outer side still fills in on its own from the Outer primers.
    up_fwd = up_rev = down_fwd = down_rev = ""
    up_fwd_tm = up_rev_tm = down_fwd_tm = down_rev_tm = None
    if is_knockout:
        up_fwd = op.get("forward_tail") or op.get("forward_primer") or ""
        up_fwd_tm = op.get("forward_tm")
        down_rev = op.get("reverse_tail") or op.get("reverse_primer") or ""
        down_rev_tm = op.get("reverse_tm")
        if jp:
            up_rev, up_rev_tm = jp[0].get("reverse_primer", ""), jp[0].get("reverse_tm")
            down_fwd, down_fwd_tm = jp[-1].get("forward_primer", ""), jp[-1].get("forward_tm")
    del_cols = [
        "Forward primer for up-stream homology arms", "Reverse primer for up-stream homology arms",
        "Forward primer for downstream homology arms", "Reverse primer for downstream homology arms",
        "Forward primer for colony PCR confirmation for deletion", "Reverse primer for colony PCR confirmation for deletion",
    ]
    del_seqs = [up_fwd, up_rev, down_fwd, down_rev, cp_fwd_raw if is_knockout else "", cp_rev_raw if is_knockout else ""]
    del_tms = [up_fwd_tm, up_rev_tm, down_fwd_tm, down_rev_tm, None, None]
    del_cols_data = [
        _primer_col(s, run, idt_lookup, hetero_dg, tm=del_tms[i]) if s else ["", "", "", "", "", "", "", ""]
        for i, s in enumerate(del_seqs)
    ]
    del_metric_labels = ["Sequence (5'-3')", "No. of base pair", "GC content", "Hairpin loop Tm",
                         "Self dimer Tm", "hetero dimer Tm", "Annealing temperature",
                         "Recommended additions (GC enhancer/glycerol)",
                         "Expected size for positive clones for E.coli", "Expected size for negative clones for E.coli",
                         "Expected size for positive clones for PX", "Expected size for negative clones for E.coli",
                         "Amplicon size"]
    # Each column's own PCR pair, matching app.js's HOM_TM_DEFAULT_PAIRS
    # slot_keys — Upstream Fwd/Rev share the Upstream-arm pair's annealing
    # temp, Downstream Fwd/Rev share Downstream-arm's, Locus Specific Fwd/Rev
    # share the colony-PCR-confirmation pair's (one Tm calculation per PAIR,
    # not per individual primer, same as gRNA's Outer Primers PCR-conditions
    # block below already does).
    del_anneal_slot = ["hom_up", "hom_up", "hom_down", "hom_down", "hom_conf", "hom_conf"]
    # These 6 rows have no computed source at all — Step 11's manual-fill
    # grid (see app.js) is the only way they're ever populated, keyed by
    # POSITION (not label text: "Expected size for negative clones for
    # E.coli" appears twice in del_metric_labels, and each occurrence needs
    # its own independent row_key).
    manual = run.hom_deletion_manual or {}

    def _manual_cell(row_key, ci):
        vals = manual.get(row_key) or []
        return vals[ci] if ci < len(vals) else ""

    del_manual_row_keys = {
        7: "recommended_additions", 8: "expected_pos_ecoli", 9: "expected_neg_ecoli_1",
        10: "expected_pos_px", 11: "expected_neg_ecoli_2", 12: "amplicon_size",
    }
    del_rows = [("Name", "", "", "", "", "", "")]
    for idx, label in enumerate(del_metric_labels):
        row = [label]
        for ci in range(len(del_cols)):
            if label == "Sequence (5'-3')":
                row.append(del_seqs[ci])
            elif label == "No. of base pair":
                row.append(del_cols_data[ci][1])
            elif label == "GC content":
                row.append(del_cols_data[ci][2])
            elif label == "Hairpin loop Tm":
                row.append(del_cols_data[ci][7])
            # "...Tm" is a naming quirk here too — same ΔG figures as the
            # overexpression table's "Self dimer (ΔG" row (see there).
            elif label == "Self dimer Tm":
                row.append(del_cols_data[ci][4])
            elif label == "hetero dimer Tm":
                row.append(del_cols_data[ci][5])
            elif label == "Annealing temperature":
                row.append((_hom_anneal_at(run, del_anneal_slot[ci]) or "") if del_seqs[ci] else "")
            elif idx in del_manual_row_keys:
                row.append(_manual_cell(del_manual_row_keys[idx], ci))
            else:
                row.append("")
        del_rows.append(tuple(row))
    deletion_primers = _grid("Primer details for deletion cassette of homology arms", del_rows, del_cols)

    donor_len = len(arms.get("full_donor_sequence") or "") or ""
    # A SEPARATE section from the earlier plain "Other details" (restriction
    # digestion/sequencing primers) — this one sits after the deletion-
    # cassette primer table in the real Benchling template.
    other_details_hom = _grid("Other details for homology arms", [
        ("Px strain to be used for amplification of upstream and downstream homology arms", run.hom_px_strain_amplification),
        ("Expected size for positive clones", run.hom_other_expected_positive),
        ("Expected size for negative clones", run.hom_other_expected_negative),
    ])

    pcr_conditions = _grid("PCR conditions for generating Linear fragment for transformation", [
        ("Forward Primer", op.get("forward_tail") or op.get("forward_primer", "")),
        ("Reverse Primer", op.get("reverse_tail") or op.get("reverse_primer", "")),
        ("Annealing temperature", op.get("anneal_at", "")),
        ("Recommended additions (GC enhancer/glycerol)", ""),
        ("Expected amplicon size", donor_len),
    ])

    # NCBI links render as real anchors — bypass _e()'s escaping for this one
    # static row by building it directly instead of through _grid.
    px_links = (
        '<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Link for PX chromosomes</h3>'
        '<table><tr><th>Chr1</th><th>Chr2</th><th>Chr3</th><th>Chr4</th></tr>'
        '<tr><td><a href="https://www.ncbi.nlm.nih.gov/nuccore/FN392319.1">FN392319.1</a></td>'
        '<td><a href="https://www.ncbi.nlm.nih.gov/nuccore/FN392320.1">FN392320.1</a></td>'
        '<td><a href="https://www.ncbi.nlm.nih.gov/nuccore/FN392321.1">FN392321.1</a></td>'
        '<td><a href="https://www.ncbi.nlm.nih.gov/nuccore/FN392322.1">FN392322.1</a></td></tr>'
        "</table></div>"
    )

    comment_sec = f'<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Comment</h3>{_freetext_or_blank(run.hom_comment)}</div>'
    folder_sec = f'<div class="sec"><h3 style="background:#dce8f7;color:#000;text-align:center;padding:5px 10px;font-weight:700;">Link to folder for the project</h3>{_freetext_or_blank(run.hom_project_folder_link)}</div>'

    body = (
        general_info + project_details + general_details + cloning_strategy
        + construct_making + overexpr_primers + other_details
        + deletion_primers + other_details_hom + pcr_conditions + px_links
        + comment_sec + folder_sec + "".join(files_sections) + annotated_files
    )
    return _wrap_html(run, "Design Homology Arm", body, for_pdf=for_pdf)


def _wrap_html(run, kind_label: str, body: str, for_pdf: bool = False) -> str:
    # Only meaningful on-screen (a reminder to re-open the live preview once
    # more rows are computed) — never belongs in a printed/downloaded copy,
    # which is a snapshot the reader already has in hand.
    banner = "" if for_pdf else (
        '<div class="banner">This is a <b>live preview</b> — rows the app hasn\'t computed yet render '
        "blank below, to be filled in directly once pasted into Benchling. Re-open this preview any "
        "time to see the latest state.</div>"
    )
    doc_head = f"""
    <div class="doc-head">
      <img src="{_logo_data_uri()}" alt="Phyx44" width="53" height="52" style="height:52px;width:53px;display:block;">
      <div class="doc-idblock">
        <div class="row"><span class="k">Doc No.</span><span class="v">{_e(run.project_code) or "&mdash;"}</span></div>
      </div>
    </div>
    <h1 class="doc-title">{_e(run.project_title) or kind_label}</h1>
    <p class="doc-subtitle">{kind_label} &mdash; Standard Operating Procedure</p>
    """
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{kind_label} SOP Preview — {_e(run.project_code) or run.run_id}</title>
<style>{CSS}</style>
</head>
<body>
<div class="paper">{banner}{doc_head}{body}</div>
</body>
</html>"""


def render_sop_pdf(run, kind: str, base_url: str) -> bytes:
    html = render_grna_sop_html(run, for_pdf=True) if kind == "grna" else render_homology_sop_html(run, for_pdf=True)
    return weasyprint.HTML(string=html, base_url=base_url).write_pdf()
