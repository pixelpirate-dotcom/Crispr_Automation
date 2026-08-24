"""Renders the run's current state into the "Regulatory Classic" SOP
document — Times New Roman, strict black/white/grey (print-conscious light
grey fills, never solid black), matching the template the user picked from
the 10-variant type study. Every section degrades to a plain placeholder
when that step hasn't been run yet, so this can be safely called at any
point in the pipeline for a live "Preview SOP" button.
"""
import html as _html

import weasyprint

from ..services import chopchop_service

CSS = """
:root{ --ink:#000; --muted:#6b6b6b; --fill:#e2e2e2; --hair:#c9c9c9; }
*{box-sizing:border-box;}
body{
  font-family:"Times New Roman",Times,"Liberation Serif",serif;
  color:#000; background:#e6e6e6; margin:0; padding:40px 16px;
}
.paper{
  background:#fff; max-width:800px; margin:0 auto; padding:56px 60px 48px;
  border:1px solid #000; box-shadow:0 1px 2px rgba(0,0,0,.15),0 12px 28px rgba(0,0,0,.18);
}
/* The grey backdrop + border + shadow above are purely a "document on a
   desk" look for the on-screen preview (browser tab / live-preview pane).
   WeasyPrint renders under print media, so this strips all of that back
   out for the actual downloaded PDF, leaving just the clean page content. */
@media print{
  body{ background:#fff; margin:0; padding:0; }
  .paper{ border:none; box-shadow:none; max-width:none; margin:0; padding:0; }
}
.doc-head{display:flex; justify-content:space-between; align-items:flex-start; gap:24px;
  border-bottom:3px double #000; padding-bottom:14px; margin-bottom:22px;}
.doc-head img{height:52px; width:auto; display:block;}
.doc-idblock{text-align:right; font-size:11px; line-height:1.6; font-family:Georgia,serif;}
.doc-idblock .row{display:flex; gap:10px; justify-content:flex-end;}
.doc-idblock .k{color:var(--muted);}
.doc-idblock .v{font-weight:700; min-width:140px; text-align:left;}
h1.doc-title{font-size:19px; font-weight:700; text-align:center; text-transform:uppercase;
  letter-spacing:.03em; margin:6px 0 4px;}
p.doc-subtitle{text-align:center; margin:0 0 20px; color:var(--muted); font-size:13px;}
.sec{margin-bottom:20px;}
.sec h2{font-size:14px; font-weight:700; text-transform:uppercase; border-bottom:1px solid #000;
  padding-bottom:4px; margin:0 0 8px;}
.sec-num{font-weight:700; margin-right:6px;}
.sec p{margin:0 0 8px; font-size:13.5px; line-height:1.65;}
/* Preserves exactly what the user typed (line breaks, blank lines, numbered
   lists typed as plain text) instead of HTML's default whitespace collapse,
   which was flattening multi-line Strategy/Summary text into one paragraph. */
.freetext{white-space:pre-wrap;}
.placeholder{color:var(--muted); font-style:italic; font-size:13px;}
table{width:100%; border-collapse:collapse; margin:8px 0 18px; font-size:11.5px;}
th,td{border:1px solid #000; padding:5px 8px; text-align:left; vertical-align:top;}
th{background:var(--fill); color:#000; text-transform:uppercase; font-size:10px; letter-spacing:.03em;}
td.mono, .mono{font-family:"Courier New",Courier,monospace; word-break:break-all; font-size:10.5px;}
.seq-block{font-family:"Courier New",Courier,monospace; font-size:11px; border:1px solid #000;
  padding:10px; margin:6px 0 14px; word-break:break-all; background:#f7f7f7;}
.seq-block.pre-align{white-space:pre; overflow-x:auto; word-break:normal;}
.callout{border:1px solid #000; background:var(--fill); padding:10px 14px; margin:10px 0 14px; font-size:12.5px;}
.gallery{display:flex; flex-wrap:wrap; gap:12px; margin:8px 0 14px;}
.gallery figure{margin:0; width:180px; font-size:10.5px;}
.gallery img{width:100%; border:1px solid #000; display:block; margin-bottom:4px;}
.gallery-large figure{width:480px;}
.gallery-large img{image-rendering:-webkit-optimize-contrast;}
.sig-block{margin-top:30px; display:grid; grid-template-columns:1fr 1fr 1fr; gap:22px;}
.sig-cell .label{font-size:10.5px; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); margin-bottom:26px;}
.sig-cell .line{border-top:1px solid #000; padding-top:5px; font-size:11px;}
.banner{background:var(--fill); border:1px solid #000; padding:8px 14px; font-size:12px; margin-bottom:18px;}
"""


def _e(value) -> str:
    if value is None or value == "":
        return ""
    return _html.escape(str(value))


def _ph(msg: str) -> str:
    return f'<p class="placeholder">{msg}</p>'


def _freetext(value) -> str:
    """Renders user-typed multi-line text (Summary/Strategy/descriptions)
    with its original line breaks preserved, rather than collapsed into
    one paragraph."""
    return f'<p class="freetext">{_e(value)}</p>'


def _section(num: str, title: str, body: str) -> str:
    return f'<div class="sec"><h2><span class="sec-num">{num}</span>{_e(title)}</h2>{body}</div>'


def _links_html(links: list) -> str:
    items = [l for l in (links or []) if l.get("label") or l.get("url")]
    if not items:
        return ""
    rows = "".join(
        f'<li>{_e(l.get("label") or l.get("url"))}'
        + (f' — <a href="{_e(l["url"])}">{_e(l["url"])}</a>' if l.get("label") and l.get("url") else "")
        + "</li>"
        for l in items
    )
    return f"<ul>{rows}</ul>"


def _project_overview_section(run) -> str:
    body = ""
    body += f'<p><b>Prepared by:</b> {_e(run.employee_name)}</p>' if run.employee_name else _ph(
        "Employee name not yet provided — fill in Step 1 (Project Details)."
    )
    body += "<p><b>Purpose</b></p>"
    body += _freetext(run.project_summary) if run.project_summary else _ph(
        "Not yet provided — fill in the Project Summary field in Step 1."
    )
    body += "<p><b>Strategy</b></p>"
    body += _freetext(run.strategy) if run.strategy else _ph(
        "Not yet provided — fill in the Strategy field in Step 1."
    )
    return _section("1.0", "Project Overview", body)


def _reference_section(run) -> str:
    body = "<p><b>Gene</b></p>"
    body += _freetext(run.gene_description) if run.gene_description else _ph("No gene description provided.")
    if run.genbank_id:
        body += f'<p><b>GenBank ID:</b> {_e(run.genbank_id)}</p>'
    body += _links_html(run.gene_links)
    body += f'<p><b>Sequence name:</b> {_e(run.sequence_name)} &nbsp; <b>Length:</b> {len(run.seq_clean)} bp</p>'
    body += f'<div class="seq-block">{_e(run.seq_clean)}</div>'

    body += "<p><b>Protein</b></p>"
    body += _freetext(run.protein_description) if run.protein_description else _ph("No protein description provided.")
    body += _links_html(run.protein_links)
    if run.protein_sequence:
        body += f'<p><b>Length:</b> {len(run.protein_sequence)} aa</p>'
        body += f'<div class="seq-block">{_e(run.protein_sequence)}</div>'
    else:
        body += _ph("No protein sequence provided.")

    return _section("2.0", "Reference Sequences", body)


def _guide_design_section(run) -> str:
    if run.chopchop_df is None or run.chopchop_df.empty:
        return _section("3.0", "Guide RNA Design", _ph(
            "Not yet completed — run CHOPCHOP (Step 3) and CCTop (Step 4) to populate this section."
        ))

    guides = chopchop_service.guide_dicts(run.chopchop_df)[:10]
    rows = "".join(
        f"<tr><td>{g['rank']}</td><td class='mono'>{_e(g['grna'])}</td><td>{_e(g['pam'])}</td>"
        f"<td>{_e(g['strand'])}</td><td>{_e(g['gc_content'])}</td><td>{_e(g['self_complementarity'])}</td>"
        f"<td>{_e(g['efficiency'])}</td><td>{_e(g['total_off_targets'])}</td></tr>"
        for g in guides
    )
    body = f"<p>CHOPCHOP was run using <b>{_e(run.chopchop_scoring_used)}</b> scoring. Top candidates:</p>"
    body += (
        "<table><tr><th>Rank</th><th>gRNA</th><th>PAM</th><th>Strand</th><th>GC%</th>"
        "<th>Self-comp.</th><th>Efficiency</th><th>Off-targets</th></tr>" + rows + "</table>"
    )

    if run.cctop_scan_result:
        body += f"<p>CCTop independently scanned the full sequence and found <b>{run.cctop_scan_result.get('total_guides', 0)}</b> candidate sites (PAM {_e(run.cctop_scan_result.get('cctop_pam_used'))}).</p>"

    if run.cassette_result:
        c = run.cassette_result
        rank_txt = f"Rank {c['rank']}" if c.get("rank") is not None else "CCTop-only pick"
        body += (
            f'<div class="callout"><b>Selected guide</b> ({rank_txt}): '
            f'<span class="mono">{_e(c["grna"])}</span> — PAM {_e(c["pam"])}</div>'
        )
    else:
        body += _ph("No guide has been selected yet (Step 5 — Filter & Rank / Build Cassette).")

    return _section("3.0", "Guide RNA Design", body)


def _cassette_section(run) -> str:
    c = run.cassette_result
    if not c:
        return _section("4.0", "Expression Cassette", _ph(
            "Not yet completed — select a guide and build the cassette in Step 5."
        ))

    if c.get("direct_repeat") is not None:
        comp = (
            f"HTX1 promoter ({len(c['htx1'])} bp) + Direct Repeat ({len(c['direct_repeat'])} bp) + "
            f"protospacer ({len(c['protospacer'])} bp) + HDV ribozyme ({len(c['hdv_ribozyme'])} bp)"
        )
    else:
        comp = (
            f"HTX1 promoter ({len(c['htx1'])} bp) + RC linker ({len(c.get('rc_6bp') or '')} bp) + "
            f"HH ribozyme ({len(c.get('hh_ribozyme') or '')} bp) + protospacer ({len(c['protospacer'])} bp) + "
            f"scaffold ({len(c.get('scaffold') or '')} bp) + HDV ribozyme ({len(c['hdv_ribozyme'])} bp)"
        )

    body = f"<p><b>{c['cassette_length']} bp total</b> — {comp}.</p>"
    body += f'<div class="seq-block">{_e(c["cassette_sequence"])}</div>'

    if run.snapgene_screenshots:
        figs = "".join(
            f'<figure><img src="/api/runs/{run.run_id}/cassette-screenshots/{s["id"]}" alt="Plasmid map">'
            f'<figcaption>{_e(s["caption"]) or "Plasmid map"}</figcaption></figure>'
            for s in run.snapgene_screenshots
        )
        body += f'<p><b>Plasmid map:</b></p><div class="gallery gallery-large">{figs}</div>'

    return _section("4.0", "Expression Cassette", body)


def _primers_section(run) -> str:
    body = ""
    if run.primer_result:
        p = run.primer_result
        body += (
            "<p><b>Primers designed for the selected guide:</b></p>"
            f'<table><tr><th>Name</th><th>Sequence (5\'&rarr;3\')</th></tr>'
            f'<tr><td>Forward Primer</td><td class="mono">{_e(p["forward_primer"])}</td></tr>'
            f'<tr><td>Reverse Primer</td><td class="mono">{_e(p["reverse_primer"])}</td></tr>'
            f'<tr><td>gRNA Specific Primer</td><td class="mono">{_e(p["grna_specific_primer"])}</td></tr>'
            "</table>"
        )

    if run.primer_set:
        rows = "".join(
            f"<tr><td>{_e(pr['name'])}</td><td class='mono'>{_e(pr['sequence'])}</td>"
            f"<td>{len(pr['sequence'])} nt</td><td>{_e(pr['source'])}</td></tr>"
            for pr in run.primer_set
        )
        body += (
            "<p><b>Full primer set for this run:</b></p>"
            "<table><tr><th>Name</th><th>Sequence (5'&rarr;3')</th><th>Length</th><th>Source</th></tr>"
            + rows + "</table>"
        )
    elif not body:
        body = _ph("Not yet completed — design primers in Step 6 (Cpf1/Magenta 2 only).")

    return _section("5.0", "Primers", body)


def _tm_section(run) -> str:
    if not run.tm_results:
        return _section("6.0", "Tm Calculator Results", _ph(
            "Not yet completed — run the Tm Calculator in Step 7."
        ))

    rows = "".join(
        f"<tr><td>{_e(r.get('primer1_label') or 'Custom')} &times; {_e(r.get('primer2_label') or 'Custom')}</td>"
        f"<td>{_e(r.get('polymerase_description'))}</td><td>{_e(r.get('primer_conc_nM'))} nM</td>"
        f"<td>{_e(r.get('primer1_tm'))}&deg;C</td><td>{_e(r.get('primer2_tm'))}&deg;C</td>"
        f"<td>{_e(r.get('anneal_at'))}&deg;C</td><td>{'Yes' if r.get('compatible') else 'See warnings'}</td></tr>"
        for r in run.tm_results
    )
    body = (
        "<table><tr><th>Primer Pair</th><th>Polymerase</th><th>Conc.</th><th>Tm 1</th><th>Tm 2</th>"
        "<th>Anneal At</th><th>Compatible</th></tr>" + rows + "</table>"
    )
    return _section("6.0", "Tm Calculator Results", body)


def _idt_analyze_table(a: dict) -> str:
    rows = [
        ("Sequence", a.get("sequence")), ("Complement", a.get("complement")),
        ("Length", a.get("length")), ("GC Content", a.get("gc_content")),
        ("Melt Temp", a.get("melt_temp")), ("Molecular Weight", a.get("molecular_weight")),
        ("Extinction Coefficient", a.get("ext_coefficient")),
        ("nmole/OD260", a.get("nmole_od")), ("µg/OD260", a.get("ug_od")),
    ]
    trs = "".join(f"<tr><td><b>{_e(k)}</b></td><td>{_e(v)}</td></tr>" for k, v in rows if v)
    settings = [
        ("Target Type", a.get("target_type")), ("Oligo Conc", a.get("oligo_conc")),
        ("Na⁺ Conc", a.get("na_conc")), ("Mg⁺⁺ Conc", a.get("mg_conc")),
        ("dNTPs Conc", a.get("dntps_conc")),
    ]
    settings_trs = "".join(f"<tr><td><b>{_e(k)}</b></td><td>{_e(v)}</td></tr>" for k, v in settings if v)
    html = f"<table>{trs}</table>"
    if settings_trs:
        html += f"<p><i>Melting Temperature Settings</i></p><table>{settings_trs}</table>"
    return html


def _idt_hairpin_table(h: dict) -> str:
    top = h["top"]
    html = f"<p><b>Hairpin Loop:</b> Tm {_e(top['tm'])}°C, ΔG {_e(top['delta_g'])} kcal/mole</p>"
    rows = "".join(
        f"<tr><td>{_e(s['structure'])}</td><td>{_e(s['delta_g'])}</td><td>{_e(s['tm'])}</td>"
        f"<td>{_e(s['delta_h'])}</td><td>{_e(s['delta_s'])}</td></tr>"
        for s in h["structures"]
    )
    html += (
        "<table><tr><th>Structure</th><th>ΔG (kcal/mole)</th><th>Tm (°C)</th>"
        "<th>ΔH (kcal/mole)</th><th>ΔS (cal/K·mole)</th></tr>" + rows + "</table>"
    )
    return html


def _idt_dimer_block(label: str, d: dict) -> str:
    html = f"<p><b>{label}:</b> Max ΔG {_e(d['max_delta_g'])} &mdash; strongest candidate ΔG {_e(d['delta_g'])}"
    if d.get("base_pairs"):
        html += f", {_e(d['base_pairs'])} bp"
    html += "</p>"
    if d.get("alignment"):
        html += f'<div class="seq-block pre-align">{_e(d["alignment"])}</div>'
    return html


def _idt_section(run) -> str:
    body = ""

    for d in run.documents:
        idt = d.get("idt_data") or {}
        if not idt:
            continue
        label = _e(d.get("caption") or d["source_filename"])
        body += f'<div class="callout"><b>{label}</b></div>'
        if idt.get("analyze"):
            body += _idt_analyze_table(idt["analyze"])
        if idt.get("hairpin"):
            body += _idt_hairpin_table(idt["hairpin"])
        if idt.get("self_dimer"):
            body += _idt_dimer_block("Self-Dimer (Homodimer)", idt["self_dimer"])
        if idt.get("hetero_dimer"):
            body += _idt_dimer_block("Hetero-Dimer", idt["hetero_dimer"])

    if run.idt_screenshots:
        figs = "".join(
            f'<figure><img src="/api/runs/{run.run_id}/screenshots/{s["id"]}" alt="IDT screenshot">'
            f'<figcaption>{_e(s.get("caption") or "(no caption)")}</figcaption></figure>'
            for s in run.idt_screenshots
        )
        body += f'<p><b>Screenshots:</b></p><div class="gallery">{figs}</div>'

    if run.documents:
        rows = "".join(
            f'<li>{_e(d.get("caption") or d["source_filename"])} — '
            f'<a href="/api/runs/{run.run_id}/documents/{d["id"]}">view original converted PDF</a></li>'
            for d in run.documents
        )
        body += f"<p><b>Converted documents:</b></p><ul>{rows}</ul>"

    if not body:
        body = _ph("No IDT OligoAnalyzer screenshots or documents uploaded yet (Step 8).")
    return _section("7.0", "IDT OligoAnalyzer Documentation", body)


def _homology_arms_section(run) -> str:
    arms = run.homology_arms
    if not arms:
        return _section("8.0", "Homology Arms", _ph(
            "Not yet completed — build the homology arms in Step 9."
        ))

    strategy = arms.get("arm_strategy", "knock-out")
    if strategy == "knock-in":
        body = f"<p><b>Strategy:</b> Knock-in — arms flank the Cas9/Cas12 cut site</p>"
        if arms.get("guide_grna"):
            body += (
                f"<p><b>Anchor guide:</b> {_e(arms['guide_grna'])} "
                f"({_e(arms.get('guide_pam') or '-')})</p>"
            )
        body += (
            f"<p><b>Locus:</b> {_e(arms['accession'])} ({_e(arms['strand'])} strand), "
            f"cut site at {arms.get('cut_site', '-')}</p>"
        )
    else:
        body = (
            f"<p><b>Strategy:</b> Knock-out — arms flank the gene body</p>"
            f"<p><b>Locus:</b> {_e(arms['accession'])} ({_e(arms['strand'])} strand), "
            f"gene span {arms['gene_start']}-{arms['gene_end']}</p>"
        )
    body += (
        f"<p><b>Upstream Homology Arm</b> ({arms['upstream_len']} bp)</p>"
        f'<div class="seq-block">{_e(arms["upstream_arm"])}</div>'
    )
    body += (
        f"<p><b>Downstream Homology Arm</b> ({arms['downstream_len']} bp)</p>"
        f'<div class="seq-block">{_e(arms["downstream_arm"])}</div>'
    )
    if arms.get("insert_sequence"):
        body += f"<p><b>Insert/marker sequence</b> ({len(arms['insert_sequence'])} bp)</p>"
        body += f'<div class="seq-block">{_e(arms["insert_sequence"])}</div>'
    if arms.get("full_donor_sequence"):
        body += (
            f"<p><b>Full donor construct</b> (Upstream Arm + Insert + Downstream Arm, "
            f"{len(arms['full_donor_sequence'])} bp)</p>"
        )
        body += f'<div class="seq-block">{_e(arms["full_donor_sequence"])}</div>'

    op = arms.get("outer_primers")
    if op:
        body += (
            f"<p><b>Outer primers</b> — span the full arm-to-arm region "
            f"({op['forward_length_bp']}bp / {op['reverse_length_bp']}bp), used to amplify/build "
            f"the donor construct itself.</p>"
        )
        body += (
            '<table><tr><th>Primer</th><th>Sequence (5\'&rarr;3\')</th></tr>'
            f'<tr><td>Forward (outer)</td><td class="mono">{_e(op["forward_primer"])}</td></tr>'
            f'<tr><td>Reverse (outer)</td><td class="mono">{_e(op["reverse_primer"])}</td></tr>'
            "</table>"
        )

    jp = arms.get("junction_primers")
    if jp:
        body += (
            f"<p><b>Junction/overlap primers</b> — forward: {jp['forward_tail_length_bp']}bp tail + "
            f"{jp['forward_binding_length_bp']}bp binding; reverse: {jp['reverse_tail_length_bp']}bp tail + "
            f"{jp['reverse_binding_length_bp']}bp binding — for fusing the upstream arm directly to the "
            f"downstream arm (overlap-extension PCR / Gibson Assembly).</p>"
        )
        body += (
            '<table><tr><th>Primer</th><th>Tail (5\'&rarr;3\')</th><th>Binding region</th></tr>'
            f'<tr><td>Forward (junction)</td><td class="mono">{_e(jp["forward_tail"])}</td>'
            f'<td class="mono">{_e(jp["forward_binding"])}</td></tr>'
            f'<tr><td>Reverse (junction)</td><td class="mono">{_e(jp["reverse_tail"])}</td>'
            f'<td class="mono">{_e(jp["reverse_binding"])}</td></tr>'
            "</table>"
        )

    cp = arms.get("confirmation_primers")
    if cp:
        body += (
            f"<p><b>Confirmation/genotyping primers</b> — forward: {cp['forward_offset_bp']}bp outside "
            f"the upstream arm, {cp['forward_primer_length_bp']}bp long; reverse: {cp['reverse_offset_bp']}bp "
            f"outside the downstream arm, {cp['reverse_primer_length_bp']}bp long. Sit in native genomic "
            f"sequence unaffected by the edit, so the amplicon size differs between the WT and edited allele.</p>"
        )
        body += (
            '<table><tr><th>Primer</th><th>Sequence (5\'&rarr;3\')</th></tr>'
            f'<tr><td>Forward (confirmation)</td><td class="mono">{_e(cp["forward_primer"])}</td></tr>'
            f'<tr><td>Reverse (confirmation)</td><td class="mono">{_e(cp["reverse_primer"])}</td></tr>'
            "</table>"
        )

    return _section("8.0", "Homology Arms", body)


def render_sop_html(run) -> str:
    if run.project_title:
        title = _e(run.project_title)
    else:
        title = (
            f"gRNA Design and Cassette Assembly for CRISPR/{_e(run.nuclease_family)}-Mediated "
            f"Editing of {_e(run.sequence_name)} in <i>Komagataella phaffii</i> (CBS 7435)"
        )
    doc_head = f"""
    <div class="doc-head">
      <img src="/phyx44-logo.png" alt="Phyx44">
      <div class="doc-idblock">
        <div class="row"><span class="k">Doc No.</span><span class="v">{_e(run.project_code) or "&mdash;"}</span></div>
        <div class="row"><span class="k">Version</span><span class="v">___________</span></div>
        <div class="row"><span class="k">Effective Date</span><span class="v">___________</span></div>
        <div class="row"><span class="k">Page</span><span class="v">1 of 1</span></div>
      </div>
    </div>
    <h1 class="doc-title">{title}</h1>
    <p class="doc-subtitle">Standard Operating Procedure — Molecular Biology / Strain Engineering</p>
    """

    banner = (
        '<div class="banner">This is a <b>live preview</b> — sections you haven\'t reached yet in the '
        "pipeline show as placeholders below. Re-open this preview any time to see the latest state.</div>"
    )

    prepared_line = f"{_e(run.employee_name)} / Date" if run.employee_name else "Name / Date"

    body = (
        banner
        + doc_head
        + _project_overview_section(run)
        + _reference_section(run)
        + _guide_design_section(run)
        + _cassette_section(run)
        + _primers_section(run)
        + _tm_section(run)
        + _idt_section(run)
        + _homology_arms_section(run)
        + f"""
        <div class="sig-block">
          <div class="sig-cell"><div class="label">Prepared by</div><div class="line">{prepared_line}</div></div>
          <div class="sig-cell"><div class="label">Reviewed by</div><div class="line">Name / Date</div></div>
          <div class="sig-cell"><div class="label">Approved by</div><div class="line">Name / Date</div></div>
        </div>
        """
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>SOP Preview — {_e(run.project_code) or run.run_id}</title>
<style>{CSS}</style>
</head>
<body>
<div class="paper">{body}</div>
</body>
</html>"""


def render_sop_pdf(run, base_url: str) -> bytes:
    """Renders the same SOP HTML to a downloadable PDF. `base_url` (the
    running server's own origin, e.g. request.base_url) lets WeasyPrint
    resolve the page's relative asset URLs (the logo, screenshots, uploaded
    document links) the same way a browser would.
    """
    html = render_sop_html(run)
    return weasyprint.HTML(string=html, base_url=base_url).write_pdf()
