"""Extracts real IDT OligoAnalyzer values out of an uploaded .mhtml snapshot,
instead of just converting the page to a PDF/screenshot. Verified directly
against a real IDT OligoAnalyzer .mhtml capture: the page is a Knockout.js
app with four tool panels (Analyze / Hairpin / Self Dimer / Hetero Dimer)
toggled by a `visible: tool() === 'x'` binding — but critically, all four
panels' underlying observables are already computed and present in the
saved DOM regardless of which one was "active" (visible) when the page was
saved, since IDT's API returns all of them together. Only Hetero Dimer can
end up genuinely empty, since it needs a second primer sequence entered and
"Calculate" clicked explicitly.
"""
from bs4 import BeautifulSoup

from .mhtml_service import parse_mhtml_to_soup


def _bind_text(el, needle: str):
    """Finds the first descendant whose data-bind attribute contains `needle`
    and returns its text, or None if not found."""
    found = el.find(attrs={"data-bind": lambda v: v and needle in v})
    return found.get_text(strip=True) if found else None


def _tool_panels(soup: BeautifulSoup):
    results = soup.find(id="OAResults")
    if results is None:
        return None
    inner = results.find("div", attrs={"data-bind": lambda v: v and "isLoading" in v and "hasErrors" in v})
    if inner is None:
        return None
    panels = inner.find_all("div", recursive=False)
    # Order confirmed against the real page: analyze, hairpin, selfDimer, heteroDimer, tmMismatch
    if len(panels) < 4:
        return None
    return {"analyze": panels[0], "hairpin": panels[1], "selfDimer": panels[2], "heteroDimer": panels[3]}


def _extract_analyze(panel) -> dict:
    return {
        "sequence": _bind_text(panel, "+ sequence()"),
        "complement": _bind_text(panel, "+ complement()"),
        "length": _bind_text(panel, "text: length"),
        "gc_content": _bind_text(panel, "GCContent()"),
        "melt_temp": _bind_text(panel, "meltTemp()"),
        "molecular_weight": _bind_text(panel, "molecularWeight()"),
        "ext_coefficient": _bind_text(panel, "extCoefficient()"),
        "nmole_od": _bind_text(panel, "text: nmoleOD"),
        "ug_od": _bind_text(panel, "text: ugOD"),
        "target_type": _bind_text(panel, "text: targetType"),
        "oligo_conc": _bind_text(panel, "oligoConc()"),
        "na_conc": _bind_text(panel, "naConc()"),
        "mg_conc": _bind_text(panel, "mgConc()"),
        "dntps_conc": _bind_text(panel, "dNTPsConc()"),
    }


def _extract_hairpin(panel):
    table = panel.find("table")
    if table is None:
        return None
    rows = table.find_all("tr")[1:]  # skip the header row (structure/Image/dG/Tm/dH/dS/Output)
    structures = []
    for row in rows:
        cells = row.find_all("td")
        if len(cells) < 6:
            continue
        structures.append({
            "structure": cells[0].get_text(strip=True),
            "delta_g": cells[2].get_text(strip=True),
            "tm": cells[3].get_text(strip=True),
            "delta_h": cells[4].get_text(strip=True),
            "delta_s": cells[5].get_text(strip=True),
        })
    if not structures:
        return None
    return {"top": structures[0], "structures": structures}


def _extract_dimer(panel):
    """Self-dimer and hetero-dimer panels share the same layout: a
    `maxDeltaG` summary followed by individual candidate alignments, each
    with its own deltaG/basePairs/dimer(alignment text). The first
    candidate is the strongest (most negative deltaG) and is what the real
    doc's own "Homodimer:"/"Hetero dimer:" headline reports.
    """
    max_dg = _bind_text(panel, "maxDeltaG()")
    if not max_dg or not max_dg.strip():
        return None

    wells = panel.find_all("div", class_="well")
    # First well is the sequence/maxDeltaG summary box; the next one (if any)
    # is the strongest candidate alignment.
    if len(wells) < 2:
        return None
    candidate = wells[1]
    delta_g = _bind_text(candidate, "text: deltaG")
    base_pairs = _bind_text(candidate, "text: basePairs")
    alignment_el = candidate.find(attrs={"data-bind": lambda v: v and v.strip() == "text: dimer"})
    alignment = alignment_el.get_text("\n", strip=True) if alignment_el else None

    if not delta_g:
        return None
    return {"max_delta_g": max_dg, "delta_g": delta_g, "base_pairs": base_pairs, "alignment": alignment}


def extract_idt_data(mhtml_bytes: bytes) -> dict:
    """Returns whatever IDT OligoAnalyzer sections were actually present and
    computed in this .mhtml snapshot. Keys with no data are omitted rather
    than included as blank/misleading placeholders."""
    try:
        soup = parse_mhtml_to_soup(mhtml_bytes)
    except ValueError:
        return {}

    panels = _tool_panels(soup)
    if panels is None:
        return {}

    data = {}
    analyze = _extract_analyze(panels["analyze"])
    if analyze.get("sequence"):
        data["analyze"] = analyze

    hairpin = _extract_hairpin(panels["hairpin"])
    if hairpin:
        data["hairpin"] = hairpin

    self_dimer = _extract_dimer(panels["selfDimer"])
    if self_dimer:
        data["self_dimer"] = self_dimer

    hetero_dimer = _extract_dimer(panels["heteroDimer"])
    if hetero_dimer:
        data["hetero_dimer"] = hetero_dimer

    return data
