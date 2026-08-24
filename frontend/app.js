const API = "/api";
let runId = null;
let pipeline = null; // "Cas9" or "Cpf1"

// Genomic provenance of the #sequence box's current contents, captured when
// it's filled by Step 2's "Fetch by Accession" or "Fetch by Gene ID" tabs
// (Gene Name search funnels through the same gene-id fetch too) — lets Step
// 8's knock-in cut-site math map a guide's local position back to an
// absolute genomic coordinate for a fresh NCBI fetch. Cleared whenever the
// user actually types/pastes into the box themselves, since programmatic
// fills (via .value =) don't fire "input".
let sourceAccession = "";
let sourceGenomicStart = null;
let sourceStrand = "plus";

// The most recently identified locus from any of Step 2's fetch/check tabs
// (or null if the sequence was just pasted) — used to pre-fill Step 9's
// knock-out locus fields, which the user can still freely overwrite.
let lastLocus = null;

function el(id) { return document.getElementById(id); }
function show(id) { el(id).classList.remove("hidden"); }
function hide(id) { el(id).classList.add("hidden"); }

el("btnEnterApp").addEventListener("click", () => {
  hide("splashScreen");
  show("appLayout");
});

// ---- SOP project code suggestion (reads the shared Google Sheet — no
// write-back yet, that needs real Google API credentials) ----
let employeeIdByName = {};

async function loadEmployeeRegistry() {
  try {
    const employees = await api("/sop-codes/employees");
    employeeIdByName = {};
    el("employeeNamesDatalist").innerHTML = employees.map((e) => {
      employeeIdByName[e.name.trim().toLowerCase()] = e.employee_id;
      return `<option value="${e.name}"></option>`;
    }).join("");
  } catch (e) {
    // best-effort — the datalist just stays empty and Suggest Code will
    // report the lookup failure when actually clicked
  }
}
loadEmployeeRegistry();

function showSuggestCodeStatus(message, kind = "info") {
  const box = el("suggestCodeStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

el("btnSuggestProjectCode").addEventListener("click", async () => {
  const name = el("employeeName").value.trim();
  if (!name) {
    showSuggestCodeStatus("Enter your name in 1.1 first.", "error");
    return;
  }
  const employeeId = employeeIdByName[name.toLowerCase()];
  if (!employeeId) {
    showSuggestCodeStatus("That name isn't in the employee registry sheet — check the spelling, or enter a code manually.", "error");
    return;
  }
  showSuggestCodeStatus("Looking up the last code used...");
  try {
    const result = await api(`/sop-codes/suggest?${new URLSearchParams({ employee_id: employeeId }).toString()}`);
    el("projectCode").value = result.suggested_code;
    showSuggestCodeStatus(`Suggested — edit if you want something different.`, "ok");
  } catch (e) {
    showSuggestCodeStatus(e.message, "error");
  }
});

async function api(path, method = "GET", body = null) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (body) opts.body = JSON.stringify(body);
  const res = await fetch(`${API}${path}`, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Request failed");
  return data;
}

// ---- Sequence-box "highlighter" overlay: a transparent textarea sits in
// front of a same-font/same-padding div whose <mark> wraps the same text, so
// the yellow only ever appears directly behind the actual characters, not
// the whole box. Must be resynced after every programmatic .value change,
// since setting .value from JS doesn't fire "input".
function escapeHtmlForHighlight(text) {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function syncSeqHighlight(textareaId, layerId) {
  const textarea = el(textareaId);
  const layer = el(layerId);
  layer.innerHTML = textarea.value ? `<mark>${escapeHtmlForHighlight(textarea.value)}</mark>` : "";
  layer.scrollTop = textarea.scrollTop;
  layer.scrollLeft = textarea.scrollLeft;
}

el("sequence").addEventListener("input", () => syncSeqHighlight("sequence", "sequenceHighlightLayer"));
el("sequence").addEventListener("scroll", () => syncSeqHighlight("sequence", "sequenceHighlightLayer"));
el("proteinSequence").addEventListener("input", () => syncSeqHighlight("proteinSequence", "proteinSequenceHighlightLayer"));
el("proteinSequence").addEventListener("scroll", () => syncSeqHighlight("proteinSequence", "proteinSequenceHighlightLayer"));
el("cctopValidationSeq").addEventListener("input", () => syncSeqHighlight("cctopValidationSeq", "cctopValidationSeqHighlightLayer"));
el("cctopValidationSeq").addEventListener("scroll", () => syncSeqHighlight("cctopValidationSeq", "cctopValidationSeqHighlightLayer"));

async function downloadSnapGeneFile(protospacer, guideName) {
  const res = await fetch(`${API}/snapgene/build`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ protospacer, guide_name: guideName }),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || "Download failed");
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${guideName}.dna`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function addLinkRow(containerId) {
  const container = el(containerId);
  const row = document.createElement("div");
  row.className = "row link-row";
  row.innerHTML = `
    <label>Label <input class="link-label" placeholder="e.g. NCBI"></label>
    <label>URL <input class="link-url" placeholder="https://..."></label>
    <button type="button" class="remove-link-btn">Remove</button>
  `;
  row.querySelector(".remove-link-btn").addEventListener("click", () => row.remove());
  container.appendChild(row);
}

function collectLinks(containerId) {
  return [...el(containerId).querySelectorAll(".link-row")]
    .map((row) => ({
      label: row.querySelector(".link-label").value.trim(),
      url: row.querySelector(".link-url").value.trim(),
    }))
    .filter((l) => l.label || l.url);
}

el("btnAddGeneLink").addEventListener("click", () => addLinkRow("geneLinksContainer"));
el("btnAddProteinLink").addEventListener("click", () => addLinkRow("proteinLinksContainer"));

// ---- Step 2: sequence-source tabs (Paste / Fetch by GenBank ID / Search by
// Gene Name / Fetch by NCBI Gene ID / BLAST Lookup / Check in CBS 7435) —
// every tab ultimately just fills the same #sequence textarea. Each tab
// clears it when you leave, UNLESS that tab is locked — a locked tab
// snapshots whatever's currently in the box when you leave it, and restores
// that exact snapshot when you come back to it. Unlocked tabs always start
// blank when you (re-)visit them.
let currentSeqTab = "paste";
const lockedSeqTabs = new Set();
const seqTabSnapshots = {}; // { [tab]: {sequence, sourceAccession, sourceGenomicStart, sourceStrand, lastLocus} }

function updateLockButtonForTab(tab) {
  const locked = lockedSeqTabs.has(tab);
  el("btnLockSequence").textContent = locked ? "Unlock sequence" : "Lock sequence";
  el("btnLockSequence").classList.toggle("active", locked);
}

el("btnLockSequence").addEventListener("click", () => {
  if (lockedSeqTabs.has(currentSeqTab)) {
    lockedSeqTabs.delete(currentSeqTab);
    delete seqTabSnapshots[currentSeqTab];
  } else {
    lockedSeqTabs.add(currentSeqTab);
  }
  updateLockButtonForTab(currentSeqTab);
});

document.querySelectorAll(".seq-tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (btn.classList.contains("active")) return;

    if (lockedSeqTabs.has(currentSeqTab)) {
      seqTabSnapshots[currentSeqTab] = {
        sequence: el("sequence").value,
        sourceAccession, sourceGenomicStart, sourceStrand, lastLocus,
      };
    }

    document.querySelectorAll(".seq-tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const tab = btn.dataset.tab;
    document.querySelectorAll(".seq-tab-panel").forEach((p) => {
      p.classList.toggle("hidden", p.dataset.panel !== tab);
    });

    currentSeqTab = tab;
    const saved = lockedSeqTabs.has(tab) ? seqTabSnapshots[tab] : null;
    if (saved) {
      el("sequence").value = saved.sequence;
      sourceAccession = saved.sourceAccession;
      sourceGenomicStart = saved.sourceGenomicStart;
      sourceStrand = saved.sourceStrand;
      lastLocus = saved.lastLocus;
    } else {
      el("sequence").value = "";
      sourceAccession = "";
      sourceGenomicStart = null;
      sourceStrand = "plus";
      lastLocus = null;
    }
    syncSeqHighlight("sequence", "sequenceHighlightLayer");
    updateLockButtonForTab(tab);
  });
});

el("sequence").addEventListener("input", () => {
  sourceAccession = "";
  sourceGenomicStart = null;
  sourceStrand = "plus";
  lastLocus = null;
});

function showSeqStatus(elId, message, kind = "info") {
  const box = el(elId);
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

el("btnFetchAccession").addEventListener("click", async () => {
  const accession = el("fetchAccession").value.trim();
  if (!accession) {
    showSeqStatus("fetchAccessionStatus", "Enter a GenBank ID.", "error");
    return;
  }
  showSeqStatus("fetchAccessionStatus", "Fetching...");
  try {
    const params = new URLSearchParams({ accession });
    const start = el("fetchSeqStart").value.trim();
    const stop = el("fetchSeqStop").value.trim();
    if (start) params.set("seq_start", start);
    if (stop) params.set("seq_stop", stop);
    const result = await api(`/ncbi/fetch?${params.toString()}`);
    el("sequence").value = result.sequence;
    syncSeqHighlight("sequence", "sequenceHighlightLayer");
    sourceAccession = result.accession || "";
    sourceGenomicStart = result.seq_start ?? null;
    sourceStrand = result.strand || "plus";
    lastLocus = {
      accession: result.accession || null,
      geneStart: start ? Number(start) : null,
      geneEnd: stop ? Number(stop) : null,
      strand: "plus",
      geneId: null,
    };
    showSeqStatus("fetchAccessionStatus", `Fetched ${result.sequence.length} bp — ${result.header}`, "ok");
    lookUpGeneIdForAccession(accession);
  } catch (e) {
    showSeqStatus("fetchAccessionStatus", e.message, "error");
  }
});

async function lookUpGeneIdForAccession(accession) {
  showSeqStatus("fetchAccessionGeneIdStatus", "Looking up NCBI Gene ID...");
  try {
    const { gene_id } = await api(`/ncbi/gene-id-for-accession?${new URLSearchParams({ accession }).toString()}`);
    if (gene_id) {
      showSeqStatus("fetchAccessionGeneIdStatus", `NCBI Gene ID: ${gene_id}`, "ok");
    } else {
      showSeqStatus("fetchAccessionGeneIdStatus", "No linked NCBI Gene ID found for this record.");
    }
  } catch (e) {
    showSeqStatus("fetchAccessionGeneIdStatus", e.message, "error");
  }
}

el("btnSearchGene").addEventListener("click", async () => {
  const term = el("searchGeneName").value.trim();
  const organism = el("searchOrganism").value.trim();
  const out = el("geneSearchResults");
  if (!term) {
    out.innerHTML = `<span class="error">Enter a gene name.</span>`;
    return;
  }
  out.innerHTML = "Searching...";
  try {
    const params = new URLSearchParams({ term });
    if (organism) params.set("organism", organism);
    const candidates = await api(`/ncbi/search?${params.toString()}`);
    renderGeneCandidates(candidates);
  } catch (e) {
    out.innerHTML = `<span class="error">${e.message}</span>`;
  }
});

function renderGeneCandidates(candidates) {
  const out = el("geneSearchResults");
  if (!candidates.length) {
    out.innerHTML = `<p class="small-note">No matching genes found.</p>`;
    return;
  }
  out.innerHTML = candidates.map((c) => `
    <div class="gene-candidate-row" data-gene-id="${c.gene_id}">
      <div><b>${c.symbol || "(no symbol)"}</b> — ${c.description || ""}</div>
      <div class="small-note-inline">${c.organism || ""} · Gene ID ${c.gene_id}</div>
      <button type="button" class="use-gene-candidate-btn" data-gene-id="${c.gene_id}">Use this gene</button>
    </div>
  `).join("");
  out.querySelectorAll(".use-gene-candidate-btn").forEach((btn) => {
    btn.addEventListener("click", () => fetchAndFillGene(btn.dataset.geneId));
  });
}

async function fetchAndFillGene(geneId, flankBp) {
  const out = el("geneSearchResults");
  out.insertAdjacentHTML("beforeend", `<p class="small-note" id="geneFetchStatus">Fetching sequence...</p>`);
  try {
    const params = new URLSearchParams();
    if (flankBp) params.set("flank_bp", flankBp);
    const qs = params.toString();
    const result = await api(`/ncbi/gene/${geneId}${qs ? "?" + qs : ""}`);
    el("sequence").value = result.sequence;
    syncSeqHighlight("sequence", "sequenceHighlightLayer");
    sourceAccession = result.accession || "";
    sourceGenomicStart = result.seq_start ?? null;
    sourceStrand = result.strand || "plus";
    lastLocus = { accession: result.accession || null, geneStart: null, geneEnd: null, strand: result.strand || "plus", geneId };
    el("geneFetchStatus").outerHTML = `<p class="small-note note-ok">Fetched ${result.sequence.length} bp — ${result.header}</p>`;
  } catch (e) {
    el("geneFetchStatus").outerHTML = `<span class="error">${e.message}</span>`;
  }
}

el("btnFetchGeneId").addEventListener("click", async () => {
  const geneId = el("fetchGeneId").value.trim();
  const flank = el("fetchGeneFlank").value.trim();
  if (!geneId) {
    showSeqStatus("fetchGeneIdStatus", "Enter a Gene ID.", "error");
    return;
  }
  showSeqStatus("fetchGeneIdStatus", "Fetching...");
  try {
    const params = new URLSearchParams();
    if (flank) params.set("flank_bp", flank);
    const qs = params.toString();
    const result = await api(`/ncbi/gene/${geneId}${qs ? "?" + qs : ""}`);
    el("sequence").value = result.sequence;
    syncSeqHighlight("sequence", "sequenceHighlightLayer");
    sourceAccession = result.accession || "";
    sourceGenomicStart = result.seq_start ?? null;
    sourceStrand = result.strand || "plus";
    lastLocus = { accession: result.accession || null, geneStart: null, geneEnd: null, strand: result.strand || "plus", geneId };
    showSeqStatus("fetchGeneIdStatus", `Fetched ${result.sequence.length} bp — ${result.header}`, "ok");
  } catch (e) {
    showSeqStatus("fetchGeneIdStatus", e.message, "error");
  }
});

el("btnBlastSubmit").addEventListener("click", async () => {
  const seq = el("blastQuery").value.trim();
  if (!seq) {
    showSeqStatus("blastStatus", "Paste a sequence to BLAST.", "error");
    return;
  }
  el("blastResults").innerHTML = "";
  showSeqStatus("blastStatus", "Submitting to NCBI BLAST...");
  try {
    const submit = await api("/ncbi/blast/submit", "POST", { sequence: seq });
    showSeqStatus("blastStatus", `Submitted (RID ${submit.rid}) — estimated ~${submit.rtoe || "?"}s. Waiting for results...`);
    pollBlast(submit.rid);
  } catch (e) {
    showSeqStatus("blastStatus", e.message, "error");
  }
});

async function pollBlast(rid) {
  try {
    const { status } = await api(`/ncbi/blast/status/${rid}`);
    if (status === "WAITING") {
      showSeqStatus("blastStatus", `Still running (RID ${rid})...`);
      setTimeout(() => pollBlast(rid), 8000);
      return;
    }
    if (status !== "READY") {
      showSeqStatus("blastStatus", `BLAST search ${status.toLowerCase()}.`, "error");
      return;
    }
    showSeqStatus("blastStatus", "Done — pick a hit below.", "ok");
    const hits = await api(`/ncbi/blast/results/${rid}`);
    renderBlastHits(hits);
  } catch (e) {
    showSeqStatus("blastStatus", e.message, "error");
  }
}

function renderBlastHits(hits) {
  const out = el("blastResults");
  if (!hits.length) {
    out.innerHTML = `<p class="small-note">No hits found.</p>`;
    return;
  }
  out.innerHTML = hits.map((h) => `
    <div class="gene-candidate-row" data-accession="${h.accession}">
      <div><b>${h.accession}</b> — ${h.description || ""}</div>
      <div class="small-note-inline">E-value ${h.e_value ?? "-"} · Bit score ${h.bit_score ?? "-"}</div>
      <button type="button" class="use-blast-hit-btn" data-accession="${h.accession}">Use this hit</button>
    </div>
  `).join("");
  out.querySelectorAll(".use-blast-hit-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const accession = btn.dataset.accession;
      btn.disabled = true;
      btn.textContent = "Fetching...";
      try {
        const result = await api(`/ncbi/fetch?${new URLSearchParams({ accession }).toString()}`);
        el("sequence").value = result.sequence;
        syncSeqHighlight("sequence", "sequenceHighlightLayer");
        showSeqStatus("blastStatus", `Fetched ${result.sequence.length} bp from ${accession}`, "ok");
      } catch (e) {
        btn.disabled = false;
        btn.textContent = "Use this hit";
        showSeqStatus("blastStatus", e.message, "error");
      }
    });
  });
}

el("btnCheckCbs7435").addEventListener("click", async () => {
  const seq = el("cbs7435CheckSeq").value.trim();
  const out = el("cbs7435CheckResult");
  out.innerHTML = "";
  if (!seq) {
    showSeqStatus("cbs7435CheckStatus", "Paste a sequence to check.", "error");
    return;
  }
  showSeqStatus("cbs7435CheckStatus", "Searching CBS 7435's genome (first search caches it locally — may take a bit longer)...");
  try {
    const result = await api("/cbs7435/search", "POST", { sequence: seq });
    if (!result.found) {
      showSeqStatus("cbs7435CheckStatus", "Not found in CBS 7435's genome.", "error");
      return;
    }
    showSeqStatus("cbs7435CheckStatus", `Found — ${result.identity_pct}% identity, ${result.coverage_pct}% coverage.`, "ok");
    out.innerHTML = `
      <p><b>Chromosome:</b> ${result.chromosome}</p>
      <p><b>GenBank ID:</b> ${result.accession}</p>
      <p><b>Coordinates:</b> ${result.start}-${result.end} (${result.strand} strand)</p>
      <p><b>Gene symbol:</b> ${result.gene_symbol ?? "-"}</p>
      <p><b>Locus tag:</b> ${result.locus_tag ?? "-"}</p>
      <p><b>NCBI Gene ID:</b> ${result.gene_id ?? "Not available in NCBI's Gene database for this strain"}</p>
      <button type="button" id="btnUseCbs7435Region">Use this sequence as the Target DNA sequence</button>
    `;
    el("btnUseCbs7435Region").addEventListener("click", () => {
      el("sequence").value = seq;
      syncSeqHighlight("sequence", "sequenceHighlightLayer");
      sourceAccession = result.accession;
      sourceGenomicStart = result.start;
      sourceStrand = result.strand;
      lastLocus = { accession: result.accession, geneStart: result.start, geneEnd: result.end, strand: result.strand, geneId: null };

      const details = [
        `Chromosome: ${result.chromosome}`,
        `GenBank ID: ${result.accession}`,
        `Coordinates: ${result.start}-${result.end} (${result.strand} strand)`,
        `Gene symbol: ${result.gene_symbol ?? "-"}`,
        `Locus tag: ${result.locus_tag ?? "-"}`,
        `NCBI Gene ID: ${result.gene_id ?? "Not available in NCBI's Gene database for this strain"}`,
      ].join("\n");
      const descField = el("geneDescription");
      const existing = descField.value.trim();
      descField.value = existing ? `${existing}\n\n${details}` : details;

      showSeqStatus("cbs7435CheckStatus", "Loaded into the Target DNA sequence box (2.3) — details added to 2.1.", "ok");
    });
  } catch (e) {
    showSeqStatus("cbs7435CheckStatus", e.message, "error");
  }
});

function selectPipeline(family) {
  pipeline = family;
  const badge = el("pipelineBadge");
  if (family === "Cas9") {
    badge.textContent = "Magenta 1 — Cas9";
    show("cas9Fields");
    hide("cpf1Fields");
    hide("cpf1Note");
  } else {
    badge.textContent = "Magenta 2 — Cpf1";
    hide("cas9Fields");
    show("cpf1Fields");
    show("cpf1Note");
  }
  hide("step-landing");
  show("step-project");
}

el("btnMagenta1").addEventListener("click", () => selectPipeline("Cas9"));
el("btnMagenta2").addEventListener("click", () => selectPipeline("Cpf1"));

el("btnContinueProject").addEventListener("click", () => show("step-target"));

// ---- Live SOP Preview (right-hand pane) ----
let sopLivePollTimer = null;

function showSopLivePlaceholder(message) {
  el("sopLivePlaceholder").textContent = message;
  el("sopLivePlaceholder").classList.remove("hidden");
  el("sopLiveFrame").classList.add("hidden");
}

async function refreshLiveSop() {
  if (!runId) {
    showSopLivePlaceholder("Create a run in Step 2 to start seeing the SOP update live here as you fill in the app.");
    return;
  }
  try {
    const res = await fetch(`${API}/runs/${runId}/sop/preview`);
    if (!res.ok) throw new Error("Preview failed");
    const html = await res.text();
    el("sopLiveFrame").srcdoc = html;
    el("sopLiveFrame").classList.remove("hidden");
    el("sopLivePlaceholder").classList.add("hidden");
    el("sopLiveUpdatedAt").textContent = `Updated ${new Date().toLocaleTimeString()}`;
  } catch (e) {
    showSopLivePlaceholder("Couldn't load the live preview — try Refresh now.");
  }
}

function startSopLivePolling() {
  if (sopLivePollTimer) clearInterval(sopLivePollTimer);
  sopLivePollTimer = setInterval(refreshLiveSop, 5000);
}

el("btnRefreshLiveSop").addEventListener("click", refreshLiveSop);


// ---- Live-metadata auto-save (Step 1/2 free-text fields) — debounced push
// to the run so the live SOP preview reflects edits without a save button.
let metadataPatchTimer = null;

function collectMetadataPayload() {
  return {
    employee_name: el("employeeName").value.trim(),
    project_code: el("projectCode").value.trim(),
    project_title: el("projectTitle").value.trim(),
    project_summary: el("projectSummary").value.trim(),
    strategy: el("strategy").value.trim(),
    gene_description: el("geneDescription").value.trim(),
    gene_links: collectLinks("geneLinksContainer"),
    protein_description: el("proteinDescription").value.trim(),
    protein_links: collectLinks("proteinLinksContainer"),
    protein_sequence: el("proteinSequence").value.trim(),
  };
}

function scheduleMetadataPatch() {
  if (!runId) return;
  clearTimeout(metadataPatchTimer);
  metadataPatchTimer = setTimeout(async () => {
    try {
      await api(`/runs/${runId}`, "PATCH", collectMetadataPayload());
      refreshLiveSop();
    } catch (e) {
      // best-effort — the next successful edit will retry
    }
  }, 600);
}

["employeeName", "projectCode", "projectTitle", "projectSummary", "strategy",
 "geneDescription", "proteinDescription", "proteinSequence"].forEach((id) => {
  el(id).addEventListener("input", scheduleMetadataPatch);
});
el("geneLinksContainer").addEventListener("input", scheduleMetadataPatch);
el("geneLinksContainer").addEventListener("click", scheduleMetadataPatch);
el("proteinLinksContainer").addEventListener("input", scheduleMetadataPatch);
el("proteinLinksContainer").addEventListener("click", scheduleMetadataPatch);
el("btnAddGeneLink").addEventListener("click", scheduleMetadataPatch);
el("btnAddProteinLink").addEventListener("click", scheduleMetadataPatch);

el("cpf1Scoring").addEventListener("change", () => {
  el("cpf1Note").style.display = el("cpf1Scoring").value === "Kim 2018" ? "" : "none";
});

el("btnCreateRun").addEventListener("click", async () => {
  const out = el("runSummary");
  out.innerHTML = "Creating run...";
  primerSetOptions = [];
  primersLocked = false;
  el("primerSetList").innerHTML = "";
  el("primerSetDatalist").innerHTML = "";
  el("lockedPrimersOutput").innerHTML = "";
  setAddPrimerFormLocked(false);
  try {
    const payload = {
      sequence: el("sequence").value,
      sequence_name: el("seqName").value || "target",
      nuclease_family: pipeline,
      check_self_comp: true,
      employee_name: el("employeeName").value.trim(),
      project_code: el("projectCode").value.trim(),
      project_title: el("projectTitle").value.trim(),
      project_summary: el("projectSummary").value.trim(),
      strategy: el("strategy").value.trim(),
      gene_description: el("geneDescription").value.trim(),
      gene_links: collectLinks("geneLinksContainer"),
      protein_description: el("proteinDescription").value.trim(),
      protein_links: collectLinks("proteinLinksContainer"),
      protein_sequence: el("proteinSequence").value.trim(),
      source_accession: sourceAccession,
      source_genomic_start: sourceGenomicStart,
      source_strand: sourceStrand,
    };
    if (pipeline === "Cas9") {
      Object.assign(payload, {
        nuclease: el("nuclease").value,
        mode: el("mode").value,
        sgrna_length: parseInt(el("sgrnaLength").value, 10),
        cas9_pam: el("pam").value,
        cas9_scoring: el("scoring").value,
      });
    } else {
      Object.assign(payload, {
        mode: "knock-out",
        sgrna_length: parseInt(el("cpf1GuideLength").value, 10),
        cpf1_pam: el("cpf1Pam").value,
        cpf1_pam_custom: el("cpf1PamCustom").value || null,
        cpf1_scoring: el("cpf1Scoring").value,
      });
    }
    const run = await api("/runs", "POST", payload);
    runId = run.run_id;
    refreshLiveSop();
    startSopLivePolling();
    out.innerHTML = `
      <b>Run ${run.run_id}</b> — ${run.length} bp, GC ${run.gc_percent}%,
      PAM ${run.pam}, scoring ${run.scoring_method}
      ${run.warning ? `<br><span class="error">${run.warning}</span>` : ""}
      ${run.cctop_chunks > 1 ? `<br>Split into ${run.cctop_chunks} overlapping windows for CCTop (>500bp)` : ""}
    `;

    const pamNote = el("cctopPamNote");
    if (run.cctop_pam_exact) {
      pamNote.textContent = `CCTop will scan using PAM ${run.cctop_pam} (exact match with CHOPCHOP's ${run.pam}).`;
      pamNote.className = "small-note note-ok";
    } else {
      pamNote.textContent =
        `CHOPCHOP's PAM (${run.pam}) isn't one of the 7 PAMs the CCTop CLI tool actually supports ` +
        `(NGG, NRG, TTTN, NNGRRT, NNNNGATT, NNAGAAW, NAAAAC), so CCTop will scan using the ` +
        `closest supported PAM instead: ${run.cctop_pam}. This is an approximation, not an exact match.`;
      pamNote.className = "small-note";
    }

    // Reveal steps one at a time — CCTop's section only appears once
    // CHOPCHOP has actually been run, not just because it's possible to run.
    show("step-chopchop");
  } catch (e) {
    out.innerHTML = `<span class="error">${e.message}</span>`;
  }
});

let lastChopchopResult = null;
let lastCctopScanResult = null;

function maybeShowFilterStep() {
  if (lastChopchopResult && lastCctopScanResult) show("step-filter");
}

function showScanningStatus(containerId, message, sequenceText) {
  const out = el(containerId);
  const raw = (sequenceText || "").replace(/\s+/g, "").toUpperCase().slice(0, 140);
  const snippet = escapeHtmlForHighlight(raw || "ATCGATCGATCGATCGATCGATCGATCGATCGATCGATCGATCGATCGATCGATCG");
  out.innerHTML = `
    <p>${message}</p>
    <div class="scan-wrap">
      <span class="scan-seq">${snippet}</span>
      <div class="scan-line"></div>
    </div>
  `;
}

function showChopchopScanningStatus() {
  showScanningStatus(
    "chopchopOutput",
    "Running CHOPCHOP against the K. phaffii genome… this can take a minute.",
    el("sequence").value
  );
}

el("btnRunChopchop").addEventListener("click", async () => {
  const out = el("chopchopOutput");
  showChopchopScanningStatus();
  try {
    const result = await api(`/runs/${runId}/chopchop`, "POST");
    lastChopchopResult = result;
    renderChopchopTable(result);
    show("step-cctop-scan");
    maybeShowFilterStep();
  } catch (e) {
    out.innerHTML = `<span class="error">${e.message}</span>`;
  }
});

function renderChopchopTable(result) {
  const out = el("chopchopOutput");
  let html = "";
  if (result.warning) html += `<p class="error">${result.warning}</p>`;
  html += `<p>${result.total_guides} candidate guides (scored by ${result.scoring_used}).</p>`;
  html += `<table><thead><tr>
    <th>Rank</th><th>gRNA (20-mer)</th><th>PAM</th><th>Location</th><th>Strand</th>
    <th>GC%</th><th>Self-comp</th><th>Efficiency</th><th>MM0</th><th>MM1</th><th>MM2</th><th>MM3</th><th>Off-targets</th>
  </tr></thead><tbody>`;
  for (const g of result.guides) {
    html += `<tr>
      <td>${g.rank}</td><td>${g.grna}</td><td>${g.pam}</td>
      <td>${g.genomic_location ?? "-"}</td><td>${g.strand ?? "-"}</td>
      <td>${g.gc_content ?? "-"}</td><td>${g.self_complementarity ?? "-"}</td>
      <td>${g.efficiency ?? "-"}</td>
      <td>${g.mm0 ?? "-"}</td><td>${g.mm1 ?? "-"}</td><td>${g.mm2 ?? "-"}</td><td>${g.mm3 ?? "-"}</td>
      <td>${g.total_off_targets ?? "-"}</td>
    </tr>`;
  }
  html += "</tbody></table>";
  out.innerHTML = html;
}

el("btnRunCctopScan").addEventListener("click", async () => {
  const out = el("cctopScanOutput");
  const override = el("cctopValidationSeq").value.trim();
  showScanningStatus(
    "cctopScanOutput",
    override
      ? "Running CCTop against your pasted validation sequence…"
      : "Running CCTop independently across the whole sequence… this can take a while for longer sequences.",
    override || el("sequence").value
  );
  try {
    const payload = {
      total_mm: parseInt(el("totalMm").value, 10),
      core_length: parseInt(el("coreLength").value, 10),
      core_mm: parseInt(el("coreMm").value, 10),
      five_prime_limitation: el("fivePrime").value.toUpperCase(),
      three_prime_limitation: el("threePrime").value.toUpperCase(),
      sequence_override: override || null,
    };
    const result = await api(`/runs/${runId}/cctop/scan`, "POST", payload);
    lastCctopScanResult = result;
    renderCctopScanTable(result, override);
    maybeShowFilterStep();
  } catch (e) {
    out.innerHTML = `<span class="error">${e.message}</span>`;
  }
});

function renderCctopScanTable(result, overrideSeq) {
  const out = el("cctopScanOutput");
  let html = overrideSeq
    ? `<p class="small-note note-ok">Scanned your pasted validation sequence (${overrideSeq.replace(/[^ACGTacgt]/g, "").length} bp after cleaning), not the run's full sequence.</p>`
    : "";

  // Header block, mirroring the real CCTop output file's own header rows.
  html += `<table class="kv-table"><tbody>
    <tr><th>Species</th><td>${result.species}</td></tr>
    <tr><th>Input length</th><td>${result.input_length} bp</td></tr>
    <tr><th>PAM</th><td>${result.cctop_pam_used}${result.cctop_pam_exact ? "" : " (approximated)"}</td></tr>
    <tr><th>Target site length</th><td>${result.target_site_length}</td></tr>
    <tr><th>Target site 5' limitation</th><td>${result.five_prime_limitation}</td></tr>
    <tr><th>Target site 3' limitation</th><td>${result.three_prime_limitation}</td></tr>
    <tr><th>Core length</th><td>${result.core_length}</td></tr>
    <tr><th>Core MM</th><td>${result.core_mm}</td></tr>
    <tr><th>Total MM</th><td>${result.total_mm}</td></tr>
  </tbody></table>`;

  html += `<p>${result.total_guides} gRNA hits found by CCTop.</p>`;
  html += `<table><thead><tr>
    <th></th><th>Position</th><th>gRNA</th><th>PAM</th><th>Strand</th><th>GC%</th>
    <th>CCTop Score</th><th>CCTop Off-targets</th><th>CRISPRater</th>
  </tr></thead><tbody>`;
  result.guides.forEach((g, i) => {
    html += `<tr class="pick-row" data-idx="${i}">
      <td><button class="detail-toggle" data-idx="${i}">Details</button></td>
      <td>${g.position ?? "-"}</td><td>${g.grna}</td><td>${g.pam}</td><td>${g.strand ?? "-"}</td>
      <td>${g.gc_percent ?? "-"}</td><td>${g.cctop_score ?? "-"}</td><td>${g.cctop_off_targets ?? "-"}</td>
      <td>${g.crisprater_score ?? "-"} (${g.crisprater_label})</td>
    </tr>
    <tr class="detail-row hidden" id="detail-${i}"><td colspan="9"></td></tr>`;
  });
  html += "</tbody></table>";
  out.innerHTML = html;

  out.querySelectorAll(".detail-toggle").forEach(btn => {
    btn.addEventListener("click", () => {
      const idx = btn.dataset.idx;
      const row = el(`detail-${idx}`);
      const cell = row.querySelector("td");
      if (row.classList.contains("hidden")) {
        cell.innerHTML = renderGuideDetail(result.guides[idx]);
        row.classList.remove("hidden");
        btn.textContent = "Hide";
      } else {
        row.classList.add("hidden");
        btn.textContent = "Details";
      }
    });
  });
}

function renderGuideDetail(g) {
  let html = "";

  if (g.oligos.length) {
    html += `<div class="detail-section"><b>Cloning oligos</b><table class="kv-table">`;
    for (const o of g.oligos) {
      html += `<tr><th>${o.label}</th><td class="mono">${o.sequence}</td></tr>`;
    }
    html += `</table></div>`;
  } else {
    html += `<p class="small-note">No cloning oligos reported for this guide.</p>`;
  }

  if (g.off_target_details.length) {
    html += `<div class="detail-section"><b>Off-target sites (${g.off_target_details.length})</b>
      <table><thead><tr>
        <th>Coordinates</th><th>Strand</th><th>MM</th><th>PAM</th><th>Target seq</th>
        <th>Alignment</th><th>Distance</th><th>Position</th><th>Gene name</th><th>Gene ID</th>
      </tr></thead><tbody>`;
    for (const ot of g.off_target_details) {
      html += `<tr>
        <td>${ot.coordinates}</td><td>${ot.strand}</td><td>${ot.mm}</td><td>${ot.pam}</td>
        <td class="mono">${ot.target_seq}</td><td class="mono">${ot.alignment}</td>
        <td>${ot.distance}</td><td>${ot.position}</td><td>${ot.gene_name}</td><td>${ot.gene_id}</td>
      </tr>`;
    }
    html += `</tbody></table></div>`;
  } else {
    html += `<p class="small-note note-ok">No off-target sites found — clean guide.</p>`;
  }

  return html;
}

function mergeChopchopAndCctop(chopchopGuides, cctopGuides) {
  const cctopByGrna = new Map();
  for (const g of cctopGuides) cctopByGrna.set(g.grna.toUpperCase(), g);

  const matchedCctopGrnas = new Set();
  const merged = [];

  for (const cc of chopchopGuides) {
    const key = cc.grna.toUpperCase();
    const ct = cctopByGrna.get(key);
    if (ct) matchedCctopGrnas.add(key);
    merged.push({
      rank: cc.rank,
      grna: cc.grna,
      pam: cc.pam,
      location: cc.genomic_location ?? (ct ? ct.position : null),
      strand: cc.strand ?? (ct ? ct.strand : null),
      gc_percent: cc.gc_content ?? (ct ? ct.gc_percent : null),
      self_complementarity: cc.self_complementarity,
      efficiency: cc.efficiency,
      chopchop_off_targets: cc.total_off_targets,
      cctop_score: ct ? ct.cctop_score : null,
      cctop_off_targets: ct ? ct.cctop_off_targets : null,
      crisprater_label: ct ? ct.crisprater_label : null,
      off_target_details: ct ? ct.off_target_details : [],
      found_by: ct ? "both" : "chopchop_only",
    });
  }

  for (const ct of cctopGuides) {
    const key = ct.grna.toUpperCase();
    if (matchedCctopGrnas.has(key)) continue;
    merged.push({
      rank: null,
      grna: ct.grna,
      pam: ct.pam,
      location: ct.position,
      strand: ct.strand,
      gc_percent: ct.gc_percent,
      self_complementarity: null,
      efficiency: null,
      chopchop_off_targets: null,
      cctop_score: ct.cctop_score,
      cctop_off_targets: ct.cctop_off_targets,
      crisprater_label: ct.crisprater_label,
      off_target_details: ct.off_target_details,
      found_by: "cctop_only",
    });
  }

  return merged;
}

const CRISPRATER_RANK = { LOW: 0, MEDIUM: 1, HIGH: 2 };

function applyFiltersAndSort(merged) {
  const minEfficiency = parseFloat(el("filterMinEfficiency").value);
  const minGc = parseFloat(el("filterMinGc").value);
  const maxGc = parseFloat(el("filterMaxGc").value);
  const maxChopchopOt = parseFloat(el("filterMaxChopchopOt").value);
  const maxCctopOt = parseFloat(el("filterMaxCctopOt").value);
  const minCrisprater = el("filterMinCrisprater").value;
  const excludeSelfComp = el("filterExcludeSelfComp").checked;
  const excludeExonicOt = el("filterExcludeExonicOt").checked;
  const bothOnly = el("filterBothOnly").checked;
  const sortBy = el("filterSortBy").value;

  let rows = merged.filter((r) => {
    if (bothOnly && r.found_by !== "both") return false;
    if (!isNaN(minEfficiency) && (r.efficiency ?? -Infinity) < minEfficiency) return false;
    if (!isNaN(minGc) && (r.gc_percent ?? -Infinity) < minGc) return false;
    if (!isNaN(maxGc) && (r.gc_percent ?? Infinity) > maxGc) return false;
    if (!isNaN(maxChopchopOt) && r.chopchop_off_targets != null && r.chopchop_off_targets > maxChopchopOt) return false;
    if (!isNaN(maxCctopOt) && r.cctop_off_targets != null && r.cctop_off_targets > maxCctopOt) return false;
    if (minCrisprater) {
      const rank = CRISPRATER_RANK[(r.crisprater_label || "").toUpperCase()];
      if (rank === undefined || rank < CRISPRATER_RANK[minCrisprater]) return false;
    }
    if (excludeSelfComp && (r.self_complementarity ?? 0) > 0) return false;
    if (excludeExonicOt && (r.off_target_details || []).some((ot) => ot.position === "Exonic")) return false;
    return true;
  });

  rows.sort((a, b) => {
    if (sortBy === "cctop_score") return (b.cctop_score ?? -Infinity) - (a.cctop_score ?? -Infinity);
    if (sortBy === "off_targets") {
      const aTotal = (a.chopchop_off_targets ?? 0) + (a.cctop_off_targets ?? 0);
      const bTotal = (b.chopchop_off_targets ?? 0) + (b.cctop_off_targets ?? 0);
      return aTotal - bTotal;
    }
    return (b.efficiency ?? -Infinity) - (a.efficiency ?? -Infinity);
  });

  return rows;
}

let lastFilteredRows = [];
let selectedFilterRow = null;

function renderFilteredTable(rows, totalCount) {
  lastFilteredRows = rows;
  selectedFilterRow = null;
  hideSelectedGuideBar();

  const out = el("filterOutput");
  let html = `<p>${rows.length} of ${totalCount} candidates match your filters. Click a row to select it.</p>`;
  html += `<table><thead><tr>
    <th>Found by</th><th>gRNA</th><th>PAM</th><th>Location</th><th>Strand</th><th>GC%</th>
    <th>Efficiency</th><th>CHOPCHOP OT</th><th>CCTop score</th><th>CCTop OT</th><th>CRISPRater</th>
  </tr></thead><tbody>`;
  rows.forEach((r, i) => {
    html += `<tr class="pick-row" data-idx="${i}">
      <td><span class="badge ${r.found_by}">${r.found_by.replace("_", " ")}</span></td>
      <td>${r.grna}</td><td>${r.pam ?? "-"}</td><td>${r.location ?? "-"}</td><td>${r.strand ?? "-"}</td>
      <td>${r.gc_percent ?? "-"}</td><td>${r.efficiency ?? "-"}</td><td>${r.chopchop_off_targets ?? "-"}</td>
      <td>${r.cctop_score ?? "-"}</td><td>${r.cctop_off_targets ?? "-"}</td><td>${r.crisprater_label ?? "-"}</td>
    </tr>`;
  });
  html += "</tbody></table>";
  out.innerHTML = html;

  out.querySelectorAll("tr.pick-row").forEach((tr) => {
    tr.addEventListener("click", () => selectFilterRow(parseInt(tr.dataset.idx, 10)));
  });
}

function selectFilterRow(idx) {
  selectedFilterRow = lastFilteredRows[idx];
  el("filterOutput").querySelectorAll("tr.pick-row").forEach((tr) => {
    tr.classList.toggle("selected", parseInt(tr.dataset.idx, 10) === idx);
  });

  const bar = el("selectedGuideBar");
  bar.classList.remove("hidden");
  el("selectedGuideSummary").textContent =
    `Selected: ${selectedFilterRow.grna} (${selectedFilterRow.pam ?? "-"}, ${selectedFilterRow.location ?? "-"})`;
  el("cassetteOutput").innerHTML = "";

  if (pipeline === "Cpf1") {
    show("step-primer");
    el("primerOutput").innerHTML = "";
  } else {
    hide("step-primer");
  }
  hide("step-tm");
  el("tmOutput").innerHTML = "";
  hide("step-idt");
  el("idtOutput").innerHTML = "";
  lastPrimerResult = null;
}

function hideSelectedGuideBar() {
  el("selectedGuideBar").classList.add("hidden");
  el("cassetteOutput").innerHTML = "";
  hide("step-primer");
  el("primerOutput").innerHTML = "";
  hide("step-tm");
  el("tmOutput").innerHTML = "";
  hide("step-idt");
  el("idtOutput").innerHTML = "";
  lastPrimerResult = null;
}

el("btnApplyFilters").addEventListener("click", () => {
  if (!lastChopchopResult || !lastCctopScanResult) {
    el("filterOutput").innerHTML = `<span class="error">Run both 3 (CHOPCHOP) and 4 (CCTop) first.</span>`;
    return;
  }
  const merged = mergeChopchopAndCctop(lastChopchopResult.guides, lastCctopScanResult.guides);
  const rows = applyFiltersAndSort(merged);
  renderFilteredTable(rows, merged.length);
  if (el("homStrategy").value === "knock-in") populateHomGuideSelect();
});

el("btnBuildCassette").addEventListener("click", async () => {
  const out = el("cassetteOutput");
  if (!selectedFilterRow) {
    out.innerHTML = `<span class="error">Select a guide from the table first.</span>`;
    return;
  }
  out.innerHTML = "Building cassette...";
  try {
    const payload = selectedFilterRow.rank != null
      ? { ranks: String(selectedFilterRow.rank) }
      : { sequence: selectedFilterRow.grna, pam: selectedFilterRow.pam };
    const result = await api(`/runs/${runId}/cassette`, "POST", payload);
    renderCassetteResult(result.cassettes[0]);
    refreshLiveSop();
  } catch (e) {
    out.innerHTML = `<span class="error">${e.message}</span>`;
  }
});

function renderCassetteResult(c) {
  const out = el("cassetteOutput");

  if (c.direct_repeat != null) {
    out.innerHTML = `
      <div class="cassette-card">
        <p><b>Cpf1 gRNA expression cassette</b> — ${c.cassette_length} bp total</p>
        <div class="cassette-seq">
          <span class="seg-htx1">${c.htx1}</span
          ><span class="seg-dr">${c.direct_repeat}</span
          ><span class="seg-proto">${c.protospacer}</span
          ><span class="seg-hdv">${c.hdv_ribozyme}</span>
        </div>
        <p class="small-note">
          <span class="seg-htx1">HTX1 promoter</span> ·
          <span class="seg-dr">direct repeat</span> ·
          <span class="seg-proto">protospacer</span> ·
          <span class="seg-hdv">HDV ribozyme</span>
        </p>
        <p class="small-note">
          Drops this protospacer into the same "Int1 gRNA cpf1 final" plasmid template
          (everything else in the plasmid stays identical) — for opening directly in SnapGene.
        </p>
        <label>File name <input type="text" class="snapgene-filename-input" value="${c.grna || `Rank ${c.rank ?? ""} gRNA`}"></label>
        <button type="button" class="btn-download-snapgene">Download SnapGene (.dna)</button>
        <p class="snapgene-download-status small-note hidden"></p>

        <p class="small-note">
          Opened the downloaded file in SnapGene? Screenshot its plasmid map, click below, and
          paste it (Ctrl+V) — it's saved with this run and embedded in the SOP.
        </p>
        <div class="paste-zone snapgene-paste-zone" tabindex="0">
          Click here, then paste a screenshot (Ctrl+V)
        </div>
        <div class="snapgene-screenshot-gallery screenshot-gallery"></div>
      </div>`;
    const btn = out.querySelector(".btn-download-snapgene");
    const status = out.querySelector(".snapgene-download-status");
    const filenameInput = out.querySelector(".snapgene-filename-input");
    btn.addEventListener("click", async () => {
      const guideName = filenameInput.value.trim() || c.grna || "gRNA";
      btn.disabled = true;
      const original = btn.textContent;
      btn.textContent = "Building...";
      status.classList.add("hidden");
      try {
        await downloadSnapGeneFile(c.protospacer, guideName);
      } catch (e) {
        status.classList.remove("hidden");
        status.innerHTML = `<span class="error">${e.message}</span>`;
      } finally {
        btn.disabled = false;
        btn.textContent = original;
      }
    });

    const pasteZone = out.querySelector(".snapgene-paste-zone");
    const gallery = out.querySelector(".snapgene-screenshot-gallery");
    loadSnapGeneScreenshotGallery(gallery);
    pasteZone.addEventListener("paste", async (e) => {
      const items = e.clipboardData?.items || [];
      const imageItem = [...items].find((item) => item.type.startsWith("image/"));
      if (!imageItem) return;

      const blob = imageItem.getAsFile();
      const caption = window.prompt("Caption for this screenshot (optional):", "Plasmid map") || "";

      const formData = new FormData();
      formData.append("file", blob, "screenshot.png");
      formData.append("caption", caption);

      const original = pasteZone.textContent;
      pasteZone.textContent = "Uploading...";
      try {
        const res = await fetch(`${API}/runs/${runId}/cassette-screenshots`, { method: "POST", body: formData });
        if (!res.ok) throw new Error((await res.json()).detail || "Upload failed");
        await loadSnapGeneScreenshotGallery(gallery);
        refreshLiveSop();
      } catch (err) {
        gallery.innerHTML = `<span class="error">${err.message}</span>`;
      } finally {
        pasteZone.textContent = original;
      }
    });
    return;
  }

  out.innerHTML = `
    <div class="cassette-card">
      <p><b>Cas9 gRNA expression cassette</b> — ${c.cassette_length} bp total</p>
      <div class="cassette-seq">
        <span class="seg-htx1">${c.htx1}</span
        ><span class="seg-rc6">${c.rc_6bp}</span
        ><span class="seg-hh">${c.hh_ribozyme}</span
        ><span class="seg-proto">${c.protospacer}</span
        ><span class="seg-scaffold">${c.scaffold}</span
        ><span class="seg-hdv">${c.hdv_ribozyme}</span>
      </div>
      <p class="small-note">
        <span class="seg-htx1">HTX1 promoter</span> ·
        <span class="seg-rc6">RC linker</span> ·
        <span class="seg-hh">HH ribozyme</span> ·
        <span class="seg-proto">protospacer</span> ·
        <span class="seg-scaffold">scaffold</span> ·
        <span class="seg-hdv">HDV ribozyme</span>
      </p>
    </div>`;
}

let lastPrimerResult = null;
let polymeraseOptions = [];
let primerSetOptions = [];
let grnaSpecificPrimerId = null;
let grnaSpecificMode = "rc"; // "rc" (reverse complement) | "straight" (guide as-is)
let primersLocked = false;

el("btnDesignPrimers").addEventListener("click", async () => {
  const out = el("primerOutput");
  if (!selectedFilterRow) {
    out.innerHTML = `<span class="error">Select a guide from Step 5 first.</span>`;
    return;
  }
  out.innerHTML = "Designing primers...";
  try {
    const result = await api(`/runs/${runId}/primer`, "POST", { sequence: selectedFilterRow.grna });
    lastPrimerResult = result;
    grnaSpecificMode = "rc";
    renderPrimerResult(result);
    await loadPrimerSet();
    // Cache the fresh auto entry's id for the gRNA Specific Primer slot, by
    // exact sequence match at creation time — stays correct even if the
    // user renames it afterward (ids don't change, only names do).
    const gSpecific = primerSetOptions.find((p) => p.source === "auto" && p.sequence === result.grna_specific_primer);
    grnaSpecificPrimerId = gSpecific ? gSpecific.id : null;
    await showTmStep();
    showIdtStep();
  } catch (e) {
    out.innerHTML = `<span class="error">${e.message}</span>`;
  }
});

function renderPrimerResult(r) {
  el("primerOutput").innerHTML = `
    <div class="cassette-card">
      <p><b>Forward Primer</b> (5' → 3', changes per guide)</p>
      <div class="cassette-seq mono">${r.forward_primer}</div>
      <p><b>Reverse Primer</b> (5' → 3', fixed)</p>
      <div class="cassette-seq mono">${r.reverse_primer}</div>
      <p><b>gRNA Specific Primer</b> (5' → 3', <span id="grnaSpecificModeLabel">reverse complement of the guide</span>)
        <button type="button" id="btnToggleGrnaSpecific" ${primersLocked ? "disabled" : ""}>Use straightforward gRNA</button>
      </p>
      <div class="cassette-seq mono" id="grnaSpecificValue">${r.grna_specific_primer}</div>
    </div>`;
  el("btnToggleGrnaSpecific").addEventListener("click", toggleGrnaSpecific);
}

async function toggleGrnaSpecific() {
  if (primersLocked) return;
  grnaSpecificMode = grnaSpecificMode === "rc" ? "straight" : "rc";
  const newSeq = grnaSpecificMode === "rc" ? lastPrimerResult.grna_specific_primer : lastPrimerResult.grna;
  el("grnaSpecificValue").textContent = newSeq;
  el("grnaSpecificModeLabel").textContent =
    grnaSpecificMode === "rc" ? "reverse complement of the guide" : "straightforward guide sequence";
  el("btnToggleGrnaSpecific").textContent =
    grnaSpecificMode === "rc" ? "Use straightforward gRNA" : "Use reverse complement";

  if (grnaSpecificPrimerId) {
    try {
      await api(`/runs/${runId}/primers/${grnaSpecificPrimerId}`, "PATCH", { sequence: newSeq });
      await loadPrimerSet();
    } catch (e) {
      el("primerOutput").insertAdjacentHTML("beforeend", `<span class="error">${e.message}</span>`);
    }
  }
}

async function loadPrimerSet() {
  primerSetOptions = await api(`/runs/${runId}/primers`);
  renderPrimerSetList();
  populatePrimerSetDatalist();
}

function renderPrimerSetList() {
  const container = el("primerSetList");
  if (!primerSetOptions.length) {
    container.innerHTML = `<p class="small-note">No primers yet.</p>`;
    return;
  }
  const dis = primersLocked ? "disabled" : "";
  container.innerHTML = primerSetOptions.map((p) => `
    <div class="primer-set-row" data-id="${p.id}">
      <input type="text" class="primer-set-name-input" data-id="${p.id}" value="${p.name}" title="Click to rename" ${dis}>
      <span class="primer-set-seq mono">${p.sequence}</span>
      <span class="badge">${p.source}</span>
      ${p.source === "manual"
        ? `<button type="button" class="remove-primer-btn" data-id="${p.id}" ${dis}>Remove</button>`
        : `<button type="button" class="rename-primer-btn" data-id="${p.id}" ${dis}>Rename</button>`}
    </div>
  `).join("");

  if (primersLocked) return; // no point wiring up interactions that are all disabled

  container.querySelectorAll(".remove-primer-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(`/runs/${runId}/primers/${btn.dataset.id}`, "DELETE");
      await loadPrimerSet();
    });
  });

  container.querySelectorAll(".rename-primer-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = container.querySelector(`.primer-set-name-input[data-id="${btn.dataset.id}"]`);
      input.focus();
      input.select();
    });
  });

  container.querySelectorAll(".primer-set-name-input").forEach((input) => {
    input.addEventListener("change", async () => {
      const id = input.dataset.id;
      const newName = input.value.trim();
      const current = primerSetOptions.find((p) => p.id === id);
      if (!newName || newName === current.name) {
        input.value = current.name;
        return;
      }
      try {
        await api(`/runs/${runId}/primers/${id}`, "PATCH", { name: newName });
        clearPrimerSetError();
        await loadPrimerSet();
      } catch (e) {
        input.value = current.name;
        showPrimerSetError(e.message);
      }
    });
  });
}

function populatePrimerSetDatalist() {
  el("primerSetDatalist").innerHTML = primerSetOptions
    .map((p) => `<option value="${p.sequence}">${p.name}</option>`)
    .join("");
}

function showPrimerSetError(message) {
  const el2 = el("addPrimerError");
  el2.innerHTML = `<span class="error">${message}</span>`;
  el2.classList.remove("hidden");
}

function clearPrimerSetError() {
  const el2 = el("addPrimerError");
  el2.innerHTML = "";
  el2.classList.add("hidden");
}

let primerRegistrySearchTimer = null;

el("primerRegistrySearch").addEventListener("input", () => {
  clearTimeout(primerRegistrySearchTimer);
  const query = el("primerRegistrySearch").value.trim();
  const resultsBox = el("primerRegistryResults");
  if (!query) {
    resultsBox.classList.add("hidden");
    resultsBox.innerHTML = "";
    return;
  }
  primerRegistrySearchTimer = setTimeout(async () => {
    try {
      const matches = await api(`/primer-registry/search?${new URLSearchParams({ q: query, limit: 25 }).toString()}`);
      renderPrimerRegistryResults(matches);
    } catch (e) {
      resultsBox.classList.remove("hidden");
      resultsBox.innerHTML = `<span class="error">${e.message}</span>`;
    }
  }, 350);
});

function renderPrimerRegistryResults(matches) {
  const resultsBox = el("primerRegistryResults");
  resultsBox.classList.remove("hidden");
  if (!matches.length) {
    resultsBox.innerHTML = `<p class="small-note">No registered primers match that search.</p>`;
    return;
  }
  resultsBox.innerHTML = matches.map((p, i) => `
    <div class="primer-registry-row">
      <div class="primer-registry-info">
        <b>${escapeHtmlForHighlight(p.name)}</b>
        <div class="primer-registry-seq">${escapeHtmlForHighlight(p.sequence)}</div>
      </div>
      <button type="button" class="small-action-btn" data-registry-idx="${i}">Use</button>
    </div>
  `).join("");
  resultsBox.querySelectorAll("[data-registry-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = matches[Number(btn.dataset.registryIdx)];
      el("newPrimerName").value = p.name;
      el("newPrimerSeq").value = p.sequence;
      clearPrimerSetError();
    });
  });
}

el("btnAddPrimer").addEventListener("click", async () => {
  const name = el("newPrimerName").value.trim();
  const sequence = el("newPrimerSeq").value.trim();
  if (!name || !sequence) {
    showPrimerSetError("Enter both a name and a sequence (5' → 3').");
    return;
  }
  try {
    await api(`/runs/${runId}/primers`, "POST", { name, sequence });
    el("newPrimerName").value = "";
    el("newPrimerSeq").value = "";
    clearPrimerSetError();
    await loadPrimerSet();
  } catch (e) {
    showPrimerSetError(e.message);
  }
});

function setAddPrimerFormLocked(locked) {
  el("newPrimerName").disabled = locked;
  el("newPrimerSeq").disabled = locked;
  el("btnAddPrimer").disabled = locked;
}

function renderLockedSummary() {
  const rows = primerSetOptions.map((p) => `
    <tr><td>${p.name}</td><td class="mono">${p.sequence}</td><td>${p.source}</td></tr>
  `).join("");
  el("lockedPrimersOutput").innerHTML = `
    <p class="small-note note-ok">Locked — these ${primerSetOptions.length} primers will be used going forward.
      Renaming, adding, removing, and the gRNA-specific reverse-complement toggle are disabled until unlocked.</p>
    <table><tr><th>Name</th><th>Sequence (5' → 3')</th><th>Source</th></tr>${rows}</table>
    <button type="button" id="btnUnlockPrimers">Unlock</button>
  `;
  el("btnUnlockPrimers").addEventListener("click", () => {
    primersLocked = false;
    setAddPrimerFormLocked(false);
    renderPrimerSetList();
    el("lockedPrimersOutput").innerHTML = "";
    if (lastPrimerResult) renderPrimerResult(lastPrimerResult);
  });
}

el("btnLockPrimers").addEventListener("click", () => {
  if (!primerSetOptions.length) {
    showPrimerSetError("No primers to lock yet.");
    return;
  }
  primersLocked = true;
  setAddPrimerFormLocked(true);
  renderPrimerSetList();
  renderLockedSummary();
});

function findPrimerLabel(sequence) {
  const match = primerSetOptions.find((p) => p.sequence.toUpperCase() === sequence.trim().toUpperCase());
  return match ? match.name : null;
}

let tmBlockCounter = 0;

async function showTmStep() {
  show("step-tm");
  el("tmOutput").innerHTML = "";
  if (polymeraseOptions.length === 0) {
    polymeraseOptions = await api("/tm/polymerases");
  }
  el("tmBlocksContainer").innerHTML = "";
  tmBlockCounter = 0;
  addTmBlock(lastPrimerResult.forward_primer, lastPrimerResult.reverse_primer);

  const history = await api(`/runs/${runId}/tm`);
  history.forEach(appendTmResult);
}

function addTmBlock(prefill1 = "", prefill2 = "") {
  tmBlockCounter += 1;
  const blockId = tmBlockCounter;
  const groups = [...new Set(polymeraseOptions.map((o) => o.group))];

  const block = document.createElement("div");
  block.className = "tm-block";
  block.innerHTML = `
    <div class="tm-block-header">
      <span class="tm-block-title">Calculation ${blockId}</span>
      ${blockId > 1 ? `<button type="button" class="remove-tm-block-btn">Remove</button>` : ""}
    </div>
    <label>Primer 1 <input class="tmPrimer1" placeholder="Primer 1 sequence" list="primerSetDatalist" value="${prefill1}"></label>
    <label>Primer 2 <input class="tmPrimer2" placeholder="Primer 2 sequence" list="primerSetDatalist" value="${prefill2}"></label>
    <div class="row">
      <label>Product Group <select class="tmProductGroup">${groups.map((g) => `<option value="${g}">${g}</option>`).join("")}</select></label>
      <label>Polymerase/Kit <select class="tmPolymeraseKit"></select></label>
    </div>
    <div class="row">
      <label>Primer Concentration (nM) <input class="tmPrimerConc" type="number" min="1" step="1"></label>
      <button type="button" class="btnResetConc">Reset concentration</button>
    </div>
    <button type="button" class="btnCalculateTm">Calculate Tm</button>
  `;
  el("tmBlocksContainer").appendChild(block);

  const groupSelect = block.querySelector(".tmProductGroup");
  const kitSelect = block.querySelector(".tmPolymeraseKit");
  const concInput = block.querySelector(".tmPrimerConc");

  function populateKit() {
    const kits = polymeraseOptions.filter((o) => o.group === groupSelect.value);
    kitSelect.innerHTML = kits.map((o) => `<option value="${o.key}">${o.description}</option>`).join("");
    resetConc();
  }
  function resetConc() {
    const kit = polymeraseOptions.find((o) => o.key === kitSelect.value);
    if (kit) concInput.value = kit.primer_conc_nM;
  }

  groupSelect.value = "Q5";
  populateKit();
  groupSelect.addEventListener("change", populateKit);
  kitSelect.addEventListener("change", resetConc);
  block.querySelector(".btnResetConc").addEventListener("click", resetConc);

  block.querySelector(".btnCalculateTm").addEventListener("click", async () => {
    const primer1 = block.querySelector(".tmPrimer1").value.trim();
    const primer2 = block.querySelector(".tmPrimer2").value.trim();
    if (!primer1 || !primer2) {
      showTmBlockError(block, "Enter both Primer 1 and Primer 2 sequences.");
      return;
    }
    clearTmBlockError(block);
    try {
      const primerConcRaw = concInput.value;
      const payload = {
        primer1,
        primer2,
        polymerase: kitSelect.value,
        primer_conc_nM: primerConcRaw ? Number(primerConcRaw) : null,
        primer1_label: findPrimerLabel(primer1),
        primer2_label: findPrimerLabel(primer2),
      };
      const result = await api(`/runs/${runId}/tm`, "POST", payload);
      appendTmResult(result);
      refreshLiveSop();
    } catch (e) {
      showTmBlockError(block, e.message);
    }
  });

  if (blockId > 1) {
    block.querySelector(".remove-tm-block-btn").addEventListener("click", () => block.remove());
  }
}

function showTmBlockError(block, message) {
  let err = block.querySelector(".tm-block-error");
  if (!err) {
    err = document.createElement("p");
    err.className = "tm-block-error";
    block.appendChild(err);
  }
  err.innerHTML = `<span class="error">${message}</span>`;
}

function clearTmBlockError(block) {
  const err = block.querySelector(".tm-block-error");
  if (err) err.remove();
}

el("btnAddTmBlock").addEventListener("click", () => addTmBlock());

function appendTmResult(r) {
  const label1 = r.primer1_label || "Custom";
  const label2 = r.primer2_label || "Custom";
  const card = document.createElement("div");
  card.className = "tm-result-card";
  card.innerHTML = `
    <p><b>${label1} × ${label2}</b> — ${r.polymerase_description}</p>
    <div class="row">
      <div class="tm-box"><div class="tm-label">Anneal at</div><div class="tm-value">${r.anneal_at}°C</div></div>
      <div class="tm-box">
        <div class="tm-label">Primer 1 (${label1})</div>
        <div>${r.primer1_length} nt</div><div>${r.primer1_gc}% GC</div><div>Tm: ${r.primer1_tm}°C</div>
      </div>
      <div class="tm-box">
        <div class="tm-label">Primer 2 (${label2})</div>
        <div>${r.primer2_length} nt</div><div>${r.primer2_gc}% GC</div><div>Tm: ${r.primer2_tm}°C</div>
      </div>
    </div>
    <p class="small-note">Calculated at ${r.primer_conc_nM} nM primer concentration.</p>
    ${r.warnings.length
      ? `<p class="small-note">${r.warnings.join("<br>")}</p>`
      : `<p class="small-note note-ok">Primer pair looks compatible.</p>`}
  `;
  el("tmOutput").prepend(card);
}

function showIdtStep() {
  show("step-idt");
  el("idtOutput").innerHTML = "";
  el("idtPrimer1").value = lastPrimerResult.forward_primer;
  el("idtPrimer2").value = lastPrimerResult.reverse_primer;
  loadScreenshotGallery();
  loadDocumentGallery();
}

el("btnSkipIdt").addEventListener("click", () => {
  show("step-homology");
  prefillHomologyFromLastLocus();
});

function prefillHomologyFromLastLocus() {
  if (!lastLocus) return;
  const geneIdField = el("homGeneId");
  const accessionField = el("homAccession");
  if (geneIdField.value.trim() || accessionField.value.trim()) return; // don't clobber anything already entered

  if (lastLocus.geneId) {
    geneIdField.value = lastLocus.geneId;
    showHomologyStatus("Pre-filled from Step 2 — edit if you want a different locus.", "ok");
  } else if (lastLocus.accession && lastLocus.geneStart && lastLocus.geneEnd) {
    accessionField.value = lastLocus.accession;
    el("homGeneStart").value = lastLocus.geneStart;
    el("homGeneEnd").value = lastLocus.geneEnd;
    el("homStrand").value = lastLocus.strand || "plus";
    showHomologyStatus("Pre-filled from Step 2 — edit if you want a different locus.", "ok");
  }
}

function showHomologyStatus(message, kind = "info") {
  const box = el("homologyStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

function showHomologyDonorStatus(message, kind = "info") {
  const box = el("homologyDonorStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

function renderHomologyArms(r) {
  let html = "";
  if (r.arm_strategy === "knock-in") {
    html += `<p><b>Strategy:</b> Knock-in${r.guide_grna ? ` — anchor guide ${r.guide_grna} (${r.guide_pam ?? "-"})` : ""}</p>`;
    html += `<p><b>Locus:</b> ${r.accession} (${r.strand} strand), cut site at ${r.cut_site}</p>`;
  } else {
    html += `<p><b>Strategy:</b> Knock-out</p>`;
    html += `<p><b>Locus:</b> ${r.accession} (${r.strand} strand), gene span ${r.gene_start}-${r.gene_end}</p>`;
  }
  html += `
    <p><b>Upstream Homology Arm</b> (${r.upstream_len} bp)</p>
    <div class="cassette-seq mono">${r.upstream_arm}</div>
    <p><b>Downstream Homology Arm</b> (${r.downstream_len} bp)</p>
    <div class="cassette-seq mono">${r.downstream_arm}</div>
  `;
  if (r.full_donor_sequence) {
    html += `
      <p><b>Full donor construct</b> (Upstream Arm + Insert + Downstream Arm, ${r.full_donor_sequence.length} bp)</p>
      <div class="cassette-seq mono">${r.full_donor_sequence}</div>
    `;
  }
  el("homologyOutput").innerHTML = html;
}

el("homStrategy").addEventListener("change", () => {
  const isKnockIn = el("homStrategy").value === "knock-in";
  el("homKnockoutFields").classList.toggle("hidden", isKnockIn);
  el("homKnockinFields").classList.toggle("hidden", !isKnockIn);
  el("homInsertOptionalNote").textContent = isKnockIn
    ? "(required for knock-in — the sequence being inserted at the cut site)"
    : "(optional — to preview the full donor construct)";
  if (isKnockIn) populateHomGuideSelect();
});

function populateHomGuideSelect() {
  const sel = el("homGuideSelect");
  const rows = lastFilteredRows || [];
  if (!rows.length) {
    sel.innerHTML = `<option value="">Run Step 5's filters first to pick a guide</option>`;
    el("homGuideNote").textContent = "";
    return;
  }
  sel.innerHTML = `<option value="">Select a guide...</option>` + rows.map((r, i) =>
    `<option value="${i}">${r.grna} (${r.pam ?? "-"}, ${r.location ?? "-"}, ${r.strand ?? "-"})</option>`
  ).join("");
}

function computeCutSiteLocalOffset(row) {
  // Cas9/Cas12 cuts 3bp upstream of the PAM — i.e. between base 17 and 18 of
  // the protospacer, counted from its own 5' end (the lab's own stated
  // convention). `row.location` is the guide's start position as reported
  // by CHOPCHOP/CCTop within the run's own target sequence (Step 2's box,
  // either "target:N" or a bare number); `row.strand` tells us which end of
  // that range is the protospacer's 5' end.
  let position = row.location;
  if (typeof position === "string") {
    const m = position.match(/(\d+)/);
    position = m ? parseInt(m[1], 10) : null;
  }
  if (position == null || !row.grna) return null;
  const cutFromFivePrime = 17;
  return row.strand === "-" ? position + (row.grna.length - cutFromFivePrime) : position + cutFromFivePrime;
}

el("homGuideSelect").addEventListener("change", () => {
  const idx = el("homGuideSelect").value;
  const note = el("homGuideNote");
  if (idx === "") {
    note.textContent = "";
    return;
  }
  const row = lastFilteredRows[parseInt(idx, 10)];
  const offset = computeCutSiteLocalOffset(row);
  note.textContent = offset != null
    ? `Cut site at local position ${offset} in the target sequence.`
    : `Could not determine this guide's position — pick another one.`;
});

function collectHomologyPayload(buildFullDonor) {
  const strategy = el("homStrategy").value;
  const upstreamBp = el("homUpstreamBp").value.trim();
  const downstreamBp = el("homDownstreamBp").value.trim();
  const insertSeq = el("homInsertSeq").value.trim();
  const payload = {
    arm_strategy: strategy,
    upstream_bp: upstreamBp ? Number(upstreamBp) : 1000,
    downstream_bp: downstreamBp ? Number(downstreamBp) : 1000,
    build_full_donor: buildFullDonor,
  };
  if (buildFullDonor) payload.insert_sequence = insertSeq || null;

  if (strategy === "knock-in") {
    const idx = el("homGuideSelect").value;
    if (idx === "") throw new Error("Pick a guide from Step 5 first.");
    const row = lastFilteredRows[parseInt(idx, 10)];
    const offset = computeCutSiteLocalOffset(row);
    if (offset == null) throw new Error("Could not determine that guide's cut site position.");
    payload.cut_site_local_offset = offset;
    payload.guide_grna = row.grna;
    payload.guide_pam = row.pam;
    payload.guide_strand = row.strand;
    if (buildFullDonor && !insertSeq) throw new Error("An insert/marker sequence is required for knock-in.");
  } else {
    const geneId = el("homGeneId").value.trim();
    const accession = el("homAccession").value.trim();
    if (geneId) {
      payload.gene_id = geneId;
    } else if (accession) {
      const gs = el("homGeneStart").value.trim();
      const ge = el("homGeneEnd").value.trim();
      if (!gs || !ge) throw new Error("Enter both Gene start and Gene end along with the GenBank ID.");
      payload.accession = accession;
      payload.gene_start = Number(gs);
      payload.gene_end = Number(ge);
      payload.strand = el("homStrand").value;
    } else {
      throw new Error("Enter an NCBI Gene ID, or a GenBank ID with coordinates.");
    }
  }
  return payload;
}

el("btnBuildHomologyArms").addEventListener("click", async () => {
  showHomologyStatus("Fetching...");
  try {
    const payload = collectHomologyPayload(false);
    const result = await api(`/runs/${runId}/homology-arms`, "POST", payload);
    renderHomologyArms(result);
    const summary = result.arm_strategy === "knock-in"
      ? `Preview — ${result.upstream_len}bp upstream + ${result.downstream_len}bp downstream of the cut site (not yet saved).`
      : `Preview — ${result.upstream_len}bp upstream + ${result.gene_len}bp gene + ${result.downstream_len}bp downstream (not yet saved).`;
    showHomologyStatus(summary, "ok");
  } catch (e) {
    showHomologyStatus(e.message, "error");
  }
});

el("btnBuildFullDonor").addEventListener("click", async () => {
  showHomologyDonorStatus("Building...");
  try {
    const payload = collectHomologyPayload(true);
    const result = await api(`/runs/${runId}/homology-arms`, "POST", payload);
    renderHomologyArms(result);
    showHomologyDonorStatus("Full donor construct built — saved and included in the SOP.", "ok");
    el("armPrimersLockedNote").classList.add("hidden");
    ["btnBuildOuterPrimers", "btnBuildJunctionPrimers", "btnBuildConfirmationPrimers"].forEach((id) => {
      el(id).disabled = false;
    });
    refreshLiveSop();
  } catch (e) {
    showHomologyDonorStatus(e.message, "error");
  }
});

function showOuterPrimersStatus(message, kind = "info") {
  const box = el("outerPrimersStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

el("btnBuildOuterPrimers").addEventListener("click", async () => {
  showOuterPrimersStatus("Designing...");
  try {
    const fwdLen = el("outerForwardLenBp").value.trim();
    const revLen = el("outerReverseLenBp").value.trim();
    const result = await api(`/runs/${runId}/homology-arms/outer-primers`, "POST", {
      forward_length_bp: fwdLen ? Number(fwdLen) : 27,
      reverse_length_bp: revLen ? Number(revLen) : 19,
    });
    el("outerPrimersOutput").innerHTML = `
      <p><b>Forward (outer)</b> — ${result.forward_length_bp} bp</p>
      <div class="cassette-seq mono">${result.forward_primer}</div>
      <p><b>Reverse (outer)</b> — ${result.reverse_length_bp} bp</p>
      <div class="cassette-seq mono">${result.reverse_primer}</div>
    `;
    showOuterPrimersStatus("Built — included in the SOP.", "ok");
    refreshLiveSop();
  } catch (e) {
    showOuterPrimersStatus(e.message, "error");
  }
});

function showJunctionPrimersStatus(message, kind = "info") {
  const box = el("junctionPrimersStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

el("btnBuildJunctionPrimers").addEventListener("click", async () => {
  showJunctionPrimersStatus("Designing...");
  try {
    const fwdTailLen = el("junctionFwdTailLenBp").value.trim();
    const fwdBindLen = el("junctionFwdBindLenBp").value.trim();
    const revTailLen = el("junctionRevTailLenBp").value.trim();
    const revBindLen = el("junctionRevBindLenBp").value.trim();
    const result = await api(`/runs/${runId}/homology-arms/junction-primers`, "POST", {
      forward_tail_length_bp: fwdTailLen ? Number(fwdTailLen) : 10,
      forward_binding_length_bp: fwdBindLen ? Number(fwdBindLen) : 25,
      reverse_tail_length_bp: revTailLen ? Number(revTailLen) : 10,
      reverse_binding_length_bp: revBindLen ? Number(revBindLen) : 26,
    });
    el("junctionPrimersOutput").innerHTML = `
      <p><b>Forward (junction)</b> — ${result.forward_tail_length_bp}bp tail + ${result.forward_binding_length_bp}bp binding</p>
      <div class="cassette-seq mono"><span class="seg-dr">${result.forward_tail}</span>${result.forward_binding}</div>
      <p><b>Reverse (junction)</b> — ${result.reverse_tail_length_bp}bp tail + ${result.reverse_binding_length_bp}bp binding</p>
      <div class="cassette-seq mono"><span class="seg-dr">${result.reverse_tail}</span>${result.reverse_binding}</div>
      <p class="small-note">(highlighted portion is the non-binding overlap tail, copied from the other arm's end)</p>
    `;
    showJunctionPrimersStatus("Built — included in the SOP.", "ok");
    refreshLiveSop();
  } catch (e) {
    showJunctionPrimersStatus(e.message, "error");
  }
});

function showConfirmationPrimersStatus(message, kind = "info") {
  const box = el("confirmationPrimersStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

el("btnBuildConfirmationPrimers").addEventListener("click", async () => {
  showConfirmationPrimersStatus("Designing...");
  try {
    const fwdOffsetBp = el("confirmFwdOffsetBp").value.trim();
    const fwdLenBp = el("confirmFwdLenBp").value.trim();
    const revOffsetBp = el("confirmRevOffsetBp").value.trim();
    const revLenBp = el("confirmRevLenBp").value.trim();
    const result = await api(`/runs/${runId}/homology-arms/confirmation-primers`, "POST", {
      forward_offset_bp: fwdOffsetBp ? Number(fwdOffsetBp) : 200,
      forward_primer_length_bp: fwdLenBp ? Number(fwdLenBp) : 21,
      reverse_offset_bp: revOffsetBp ? Number(revOffsetBp) : 200,
      reverse_primer_length_bp: revLenBp ? Number(revLenBp) : 21,
    });
    el("confirmationPrimersOutput").innerHTML = `
      <p><b>Forward (confirmation)</b> — ${result.forward_primer_length_bp} bp, ${result.forward_offset_bp} bp outside the upstream arm</p>
      <div class="cassette-seq mono">${result.forward_primer}</div>
      <p><b>Reverse (confirmation)</b> — ${result.reverse_primer_length_bp} bp, ${result.reverse_offset_bp} bp outside the downstream arm</p>
      <div class="cassette-seq mono">${result.reverse_primer}</div>
    `;
    showConfirmationPrimersStatus("Built — included in the SOP.", "ok");
    refreshLiveSop();
  } catch (e) {
    showConfirmationPrimersStatus(e.message, "error");
  }
});

el("btnContinueHomology").addEventListener("click", () => {
  el("btnDownloadSop").href = `${API}/runs/${runId}/sop/download`;
  show("step-final-sop");
});

async function loadSnapGeneScreenshotGallery(container) {
  try {
    const screenshots = await api(`/runs/${runId}/cassette-screenshots`);
    renderSnapGeneScreenshotGallery(container, screenshots);
  } catch (e) {
    container.innerHTML = `<span class="error">${e.message}</span>`;
  }
}

function renderSnapGeneScreenshotGallery(container, screenshots) {
  container.innerHTML = screenshots.map((s) => `
    <div class="screenshot-card" data-id="${s.id}">
      <img src="${s.url}" alt="Plasmid map screenshot">
      <div class="caption">${s.caption || "(no caption)"}</div>
      <button type="button" class="remove-btn" data-remove-id="${s.id}">Remove</button>
    </div>
  `).join("");

  container.querySelectorAll(".remove-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(`/runs/${runId}/cassette-screenshots/${btn.dataset.removeId}`, "DELETE");
      loadSnapGeneScreenshotGallery(container);
      refreshLiveSop();
    });
  });
}

async function loadScreenshotGallery() {
  try {
    const screenshots = await api(`/runs/${runId}/screenshots`);
    renderScreenshotGallery(screenshots);
  } catch (e) {
    el("screenshotGallery").innerHTML = `<span class="error">${e.message}</span>`;
  }
}

function renderScreenshotGallery(screenshots) {
  const gallery = el("screenshotGallery");
  gallery.innerHTML = screenshots.map((s) => `
    <div class="screenshot-card" data-id="${s.id}">
      <img src="${s.url}" alt="Screenshot">
      <div class="caption">${s.caption || "(no caption)"}</div>
      <button type="button" class="remove-btn" data-remove-id="${s.id}">Remove</button>
    </div>
  `).join("");

  gallery.querySelectorAll(".remove-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(`/runs/${runId}/screenshots/${btn.dataset.removeId}`, "DELETE");
      loadScreenshotGallery();
    });
  });
}

function defaultIdtCaption() {
  const p1 = el("idtPrimer1").value.trim();
  const p2 = el("idtPrimer2").value.trim();
  const label1 = (p1 && findPrimerLabel(p1)) || null;
  const label2 = (p2 && findPrimerLabel(p2)) || null;
  if (label1 && label2) return `${label1} × ${label2}`;
  return label1 || label2 || "";
}

el("screenshotPasteZone").addEventListener("paste", async (e) => {
  const items = e.clipboardData?.items || [];
  const imageItem = [...items].find((item) => item.type.startsWith("image/"));
  if (!imageItem) return;

  const blob = imageItem.getAsFile();
  const caption = window.prompt("Caption for this screenshot (optional):", defaultIdtCaption()) || "";

  const formData = new FormData();
  formData.append("file", blob, "screenshot.png");
  formData.append("caption", caption);

  const zone = el("screenshotPasteZone");
  const original = zone.textContent;
  zone.textContent = "Uploading...";
  try {
    const res = await fetch(`${API}/runs/${runId}/screenshots`, { method: "POST", body: formData });
    if (!res.ok) throw new Error((await res.json()).detail || "Upload failed");
    await loadScreenshotGallery();
  } catch (err) {
    el("screenshotGallery").innerHTML = `<span class="error">${err.message}</span>`;
  } finally {
    zone.textContent = original;
  }
});

el("btnOpenIdt").addEventListener("click", () => {
  window.open("https://www.idtdna.com/pages/tools/oligoanalyzer", "_blank", "noopener");
});

document.querySelectorAll(".copy-btn").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const target = el(btn.dataset.copyTarget);
    try {
      await navigator.clipboard.writeText(target.value);
      const original = btn.textContent;
      btn.textContent = "Copied!";
      setTimeout(() => { btn.textContent = original; }, 1500);
    } catch (e) {
      el("idtOutput").innerHTML = `<span class="error">Couldn't copy — select and copy the sequence manually.</span>`;
    }
  });
});

async function loadDocumentGallery() {
  try {
    const documents = await api(`/runs/${runId}/documents`);
    renderDocumentGallery(documents);
  } catch (e) {
    el("documentGallery").innerHTML = `<span class="error">${e.message}</span>`;
  }
}

function renderDocumentGallery(documents) {
  const gallery = el("documentGallery");
  gallery.innerHTML = documents.map((d) => `
    <div class="document-card" data-id="${d.id}">
      <div class="doc-name">${d.source_filename}</div>
      <div class="caption">${d.caption || "(no caption)"}</div>
      ${d.has_idt_data ? `<span class="badge">IDT data extracted</span>` : ""}
      <div class="doc-actions">
        <a class="view-pdf-link" href="${d.url}" target="_blank" rel="noopener">View PDF</a>
        <button type="button" class="remove-doc-btn" data-remove-id="${d.id}">Remove</button>
      </div>
    </div>
  `).join("");

  gallery.querySelectorAll(".remove-doc-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(`/runs/${runId}/documents/${btn.dataset.removeId}`, "DELETE");
      loadDocumentGallery();
    });
  });
}

async function uploadDocumentFile(file) {
  if (!file) return;
  const caption = window.prompt("Caption for this document (optional):", defaultIdtCaption()) || "";
  const formData = new FormData();
  formData.append("file", file, file.name);
  formData.append("caption", caption);

  const btn = el("btnUploadDocument");
  const original = btn.textContent;
  btn.textContent = "Uploading and converting...";
  btn.disabled = true;
  try {
    const res = await fetch(`${API}/runs/${runId}/documents`, { method: "POST", body: formData });
    if (!res.ok) throw new Error((await res.json()).detail || "Upload failed");
    await loadDocumentGallery();
  } catch (err) {
    el("documentGallery").innerHTML = `<span class="error">${err.message}</span>`;
  } finally {
    btn.textContent = original;
    btn.disabled = false;
  }
}

el("btnUploadDocument").addEventListener("click", async () => {
  if ("showOpenFilePicker" in window) {
    try {
      const [handle] = await window.showOpenFilePicker({
        types: [{ description: "MHTML page snapshot", accept: { "application/x-mimearchive": [".mhtml", ".mht"] } }],
      });
      const file = await handle.getFile();
      await uploadDocumentFile(file);
      return;
    } catch (e) {
      if (e.name === "AbortError") return; // user cancelled the picker
      // any other failure (e.g. API unsupported at runtime) falls through
    }
  }
  el("documentFileInput").click();
});

el("documentFileInput").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  await uploadDocumentFile(file);
  e.target.value = "";
});
