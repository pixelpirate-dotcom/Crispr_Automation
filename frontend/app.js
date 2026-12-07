const API = "/api";
let runId = null;
let pipeline = null; // "Cas9" or "Cpf1"

// Refresh-restore: the browser's only memory of "which run was I on" — the
// run's own data is saved server-side (see store.py's disk persistence), but
// nothing ties a fresh page load back to a specific run_id without this.
const LAST_RUN_ID_KEY = "choptop_last_run_id";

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

// GC% target for this lab's primers is a strict 40-60% band (not the looser
// 30-70% NEB displays as a warning in the Tm Calculator — that's a different,
// separate check) — gcBadgeHtml renders a small pill flagging anything
// outside that band wherever a primer sequence is shown.
function gcPercent(seq) {
  const bases = (seq || "").toUpperCase().replace(/[^ACGTN]/g, "");
  if (!bases.length) return null;
  const gc = (bases.match(/[GC]/g) || []).length;
  return (gc / bases.length) * 100;
}
function gcBadgeHtml(seq) {
  const pct = gcPercent(seq);
  if (pct == null) return "";
  const ok = pct >= 40 && pct <= 60;
  return `<span class="gc-badge ${ok ? "gc-ok" : "gc-warn"}" title="GC content (target: 40-60%)">GC ${pct.toFixed(0)}%</span>`;
}

// ---- "Soft Pop" click sound for every button in the app — a low, rounded
// sine sweep, synthesized with Web Audio (no audio file) exactly like the
// artifact preview this was picked from (replaced "Keyboard Clack", which
// read as too sharp/clicky). One delegated listener on the document catches
// every button click, including ones rendered dynamically later (cassette
// cards, primer rows, etc.), rather than needing to wire each button
// individually.
let clickSoundAudioCtx = null;
function playSoftPop() {
  try {
    clickSoundAudioCtx = clickSoundAudioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const ctx = clickSoundAudioCtx;
    if (ctx.state === "suspended") ctx.resume();
    const t0 = ctx.currentTime;
    const dur = 0.08;

    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(220, t0);
    osc.frequency.exponentialRampToValueAtTime(90, t0 + dur);
    gain.gain.setValueAtTime(0.0001, t0);
    gain.gain.exponentialRampToValueAtTime(0.16, t0 + 0.006);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    osc.connect(gain).connect(ctx.destination);
    osc.start(t0);
    osc.stop(t0 + dur + 0.02);
  } catch (e) {
    // Web Audio unavailable — silently skip, this is a cosmetic touch only.
  }
}

document.addEventListener("click", (e) => {
  const btn = e.target.closest("button");
  if (btn && !btn.disabled) playSoftPop();
});

const btnEnterApp = el("btnEnterApp");
btnEnterApp.addEventListener("click", () => {
  hide("splashScreen");
  show("appLayout");
});

// ---- Top-level Inputs / SOP tabs. Inputs always shows the steps column
// side-by-side with the Vector Viewer (a permanent split-view, like Inputs
// and SOP used to be shown together before SOP became its own full-width
// tab); SOP needs full width to be readable as a document preview, so it
// stays separate.
document.querySelectorAll(".app-tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (btn.classList.contains("active")) return;
    document.querySelectorAll(".app-tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const tab = btn.dataset.apptab;
    document.querySelectorAll(".app-tab-panel").forEach((p) => {
      p.classList.toggle("hidden", p.dataset.apppanel !== tab);
    });
    // The Vector Viewer's dual-strand selection overlay is `position:fixed`
    // (SVG text has no background box to color directly, so it's drawn as
    // floating divs instead) — it stays pinned to the screen regardless of
    // which tab is showing unless explicitly cleared, so leaving Inputs
    // without clearing it would otherwise bleed through on top of the SOP tab.
    if (tab !== "inputs") clearVectorDualStrandOverlay();
  });
});

// ---- "Design gRNA" / "Design Homology Arm" phase tabs — same generic
// active-button / hidden-panel pattern as the Inputs/SOP tabs above, just a
// second, independent tab group nested inside the Inputs panel.
document.querySelectorAll(".phase-tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (btn.classList.contains("active")) return;
    document.querySelectorAll(".phase-tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const tab = btn.dataset.phasetab;
    document.querySelectorAll(".phase-tab-panel").forEach((p) => {
      p.classList.toggle("hidden", p.dataset.phasepanel !== tab);
    });
    if (tab === "homology") {
      prefillHomologyFromLastLocus();
      if (runId) loadDocumentGallery();
    }
  });
});

// ---- SOP tab's kind-switcher — "Design gRNA" and "Design Homology Arm"
// each produce their own SOP document; this picks which one the live
// preview/download/copy-Benchling below is currently pointed at.
let sopKind = "grna";
function goToSopTab(kind) {
  sopKind = kind;
  document.querySelectorAll(".sop-kind-btn").forEach((b) => b.classList.toggle("active", b.dataset.sopkind === kind));
  document.querySelectorAll(".app-tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.apptab === "sop"));
  document.querySelectorAll(".app-tab-panel").forEach((p) => p.classList.toggle("hidden", p.dataset.apppanel !== "sop"));
  clearVectorDualStrandOverlay(); // fixed-position — would otherwise bleed through on top of the SOP tab
  if (runId) el("btnDownloadSop").href = `${API}/runs/${runId}/sop/${sopKind}/download`;
  refreshLiveSop();
}
document.querySelectorAll(".sop-kind-btn").forEach((btn) => {
  btn.addEventListener("click", () => goToSopTab(btn.dataset.sopkind));
});

// ---- SOP project code suggestion (reads the shared Google Sheet — no
// write-back yet, that needs real Google API credentials) ----
let employeeIdByName = {};
let employeeRegistry = [];
let employeeRegistryError = null;

async function loadEmployeeRegistry() {
  try {
    const employees = await api("/sop-codes/employees");
    employeeRegistry = employees;
    employeeRegistryError = null;
    employeeIdByName = {};
    el("employeeNamesDatalist").innerHTML = employees.map((e) => {
      employeeIdByName[e.name.trim().toLowerCase()] = e.employee_id;
      return `<option value="${e.name}"></option>`;
    }).join("");
  } catch (e) {
    // Surfaced on search instead of failing silently — a misconfigured
    // sheet/tab name previously looked identical to "no matches found".
    employeeRegistryError = e.message;
  }
}
loadEmployeeRegistry();

// Same search-and-pick UX as "Search registered primers" in Step 6 — the
// registry's already fully loaded above, so this just filters it client-side
// as you type instead of requiring an exact match.
function renderEmployeeSearchResults(matches) {
  const box = el("employeeSearchResults");
  box.classList.remove("hidden");
  if (!matches.length) {
    box.innerHTML = `<p class="small-note">No registered employee matches that search.</p>`;
    return;
  }
  box.innerHTML = matches.map((e, i) => `
    <div class="primer-registry-row">
      <div class="primer-registry-info"><b>${e.name}</b></div>
      <button type="button" class="small-action-btn" data-employee-idx="${i}">Use</button>
    </div>
  `).join("");
  box.querySelectorAll("[data-employee-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      el("employeeName").value = matches[Number(btn.dataset.employeeIdx)].name;
      box.classList.add("hidden");
      box.innerHTML = "";
      scheduleMetadataPatch();
    });
  });
}

el("employeeName").addEventListener("input", () => {
  const query = el("employeeName").value.trim().toLowerCase();
  const box = el("employeeSearchResults");
  if (!query) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  if (employeeRegistryError) {
    box.classList.remove("hidden");
    box.innerHTML = `<span class="error">Couldn't load the employee registry: ${employeeRegistryError}</span>`;
    return;
  }
  const matches = employeeRegistry.filter((e) => e.name.toLowerCase().includes(query)).slice(0, 25);
  renderEmployeeSearchResults(matches);
});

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

// ---- Project code sheet-tracking check — the app can only READ the SOP
// Codes sheet (no write-back credentials, see sop_code_registry_service.py),
// so whoever runs a project has to add their own code to the sheet by
// hand or the next run's "Suggest Code" will collide/repeat. Checking the
// box actually re-reads the sheet and searches for this exact code rather
// than just trusting the tick — Step 1 can't be left until this comes back
// true for whatever code is currently in the box.
let projectCodeValidated = false;

function showProjectCodeVerifyStatus(message, kind = "info") {
  const box = el("projectCodeVerifyStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

function setProjectCodeStripValidated(validated) {
  el("projectCodeCheckStrip").classList.toggle("code-check-ok", validated);
  el("projectCodeCheckStrip").classList.toggle("code-check-pending", !validated);
}

el("projectCodeAddedCheck").addEventListener("change", async () => {
  const checkbox = el("projectCodeAddedCheck");
  if (!checkbox.checked) {
    projectCodeValidated = false;
    setProjectCodeStripValidated(false);
    el("projectCodeVerifyStatus").classList.add("hidden");
    return;
  }
  const code = el("projectCode").value.trim();
  if (!code) {
    checkbox.checked = false;
    showProjectCodeVerifyStatus("Enter a project code in 1.2 first.", "error");
    return;
  }
  showProjectCodeVerifyStatus("Checking the sheet...");
  try {
    const result = await api(`/sop-codes/verify?${new URLSearchParams({ code }).toString()}`);
    if (result.exists) {
      projectCodeValidated = true;
      setProjectCodeStripValidated(true);
      showProjectCodeVerifyStatus("Validated — found in the SOP Codes sheet.", "ok");
    } else {
      projectCodeValidated = false;
      checkbox.checked = false;
      setProjectCodeStripValidated(false);
      showProjectCodeVerifyStatus("Not found in the sheet yet — add this code there first, then check the box again.", "error");
    }
  } catch (e) {
    projectCodeValidated = false;
    checkbox.checked = false;
    setProjectCodeStripValidated(false);
    showProjectCodeVerifyStatus(e.message, "error");
  }
});

// Editing the code after it was validated invalidates that check — it was
// only ever a check of THIS exact string.
el("projectCode").addEventListener("input", () => {
  if (projectCodeValidated || el("projectCodeAddedCheck").checked) {
    projectCodeValidated = false;
    el("projectCodeAddedCheck").checked = false;
    setProjectCodeStripValidated(false);
    el("projectCodeVerifyStatus").classList.add("hidden");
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

// GenBank twin of the same build, for pushing straight into the Vector
// Viewer — seqviz can't read this app's generated .dna files, but reads
// GenBank text fine. Works for both Cas9 and Cpf1.
// Once the Primer Set is locked (Step 6), its own primers — under whatever
// name the user renamed them to — replace the template's stale saved ones
// instead of coexisting with them (see build_cas9_genbank_file); passing
// run_id only when locked is what gates that replacement.
async function fetchSnapGeneGenbankText(protospacer, guideName, antibiotic) {
  const body = { protospacer, guide_name: guideName, nuclease_family: pipeline, antibiotic };
  if (primersLocked) body.run_id = runId;
  const res = await fetch(`${API}/snapgene/build-genbank`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || "Request failed");
  }
  return res.text();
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
let currentSeqTab = "accession";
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

// The real #sequence field (what everything downstream reads) only ever gets
// written by the "Use this sequence" button inside Check in CBS 7435 — every
// other fetch/search/BLAST tab hands its result off here instead of writing
// #sequence directly, so nothing reaches the pipeline unverified.
function sendToCbsCheck(sequence, note) {
  el("cbs7435CheckSeq").value = sequence;
  document.querySelector('.seq-tab-btn[data-tab="cbs7435check"]').click();
  showSeqStatus("cbs7435CheckStatus", note);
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
    showSeqStatus("fetchAccessionStatus", `Fetched ${result.sequence.length} bp — ${result.header}`, "ok");
    sendToCbsCheck(result.sequence, `Loaded ${result.sequence.length} bp from ${result.header} — click Check, then "Use this sequence" once verified.`);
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
    el("geneFetchStatus").outerHTML = `<p class="small-note note-ok">Fetched ${result.sequence.length} bp — ${result.header}</p>`;
    sendToCbsCheck(result.sequence, `Loaded ${result.sequence.length} bp from ${result.header} — click Check, then "Use this sequence" once verified.`);
    if (result.accession) {
      el("genbankId").value = result.accession;
      scheduleMetadataPatch();
    }
  } catch (e) {
    el("geneFetchStatus").outerHTML = `<span class="error">${e.message}</span>`;
  }
  fetchAndFillProtein(geneId);
}

// 2.5's "Actual protein sequence" used to be a manual-only field — this
// looks up whatever protein NCBI has actually cross-referenced from the
// SAME gene (elink db=gene->protein, see ncbi_service.py), so it fills in
// automatically the moment a gene is picked, same as the DNA sequence
// above. Silently leaves both boxes untouched if the gene has no linked
// protein record (e.g. a pseudogene) — never fabricates one.
async function fetchAndFillProtein(geneId) {
  try {
    const result = await api(`/ncbi/protein-for-gene/${geneId}`);
    if (!result || !result.sequence) return;
    el("proteinDescription").value = result.header || "";
    el("proteinSequence").value = result.sequence;
    scheduleMetadataPatch();
  } catch (e) {
    // best-effort only — the DNA sequence fetch above is the one that matters
  }
}

// Fallback for when there's no NCBI Gene ID at all to elink from (common
// for CBS 7435 strain loci, see the CBS-check handler below) — reads a
// CDS feature's own /translation qualifier straight out of the GenBank
// record instead, using just the accession/coordinates every fetch path
// already has regardless of whether a Gene ID exists.
async function fetchAndFillProteinAtLocation(accession, start, end) {
  try {
    const result = await api(`/ncbi/protein-at-location?${new URLSearchParams({ accession, start, end }).toString()}`);
    if (!result || !result.sequence) return;
    el("proteinDescription").value = result.header || "";
    el("proteinSequence").value = result.sequence;
    scheduleMetadataPatch();
  } catch (e) {
    // best-effort only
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
    showSeqStatus("fetchGeneIdStatus", `Fetched ${result.sequence.length} bp — ${result.header}`, "ok");
    sendToCbsCheck(result.sequence, `Loaded ${result.sequence.length} bp from ${result.header} — click Check, then "Use this sequence" once verified.`);
    if (result.accession) {
      el("genbankId").value = result.accession;
      scheduleMetadataPatch();
    }
  } catch (e) {
    showSeqStatus("fetchGeneIdStatus", e.message, "error");
    return;
  }
  fetchAndFillProtein(geneId);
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
        showSeqStatus("blastStatus", `Fetched ${result.sequence.length} bp from ${accession}`, "ok");
        sendToCbsCheck(result.sequence, `Loaded ${result.sequence.length} bp from ${accession} — click Check, then "Use this sequence" once verified.`);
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
      // REPLACES (not appends) — clicking "Use this sequence" more than once
      // for the same/another region used to stack the same block of text on
      // top of itself every time, producing repeated text in the SOP.
      el("geneDescription").value = details;
      if (result.accession) el("genbankId").value = result.accession;
      scheduleMetadataPatch();
      // CBS 7435's own genome match already carries a real NCBI Gene ID
      // when one exists — same protein auto-fetch as the other two gene-ID
      // paths (fetchAndFillGene/btnFetchGeneId), just triggered here too.
      // Most CBS 7435 loci have no such Gene ID though (see the "Not
      // available" case shown above) — falls back to reading the CDS
      // feature's own translation directly off the accession/coordinates,
      // which always exist regardless of any Gene-database cross-reference.
      if (result.gene_id) {
        fetchAndFillProtein(result.gene_id);
      } else if (result.accession && result.start && result.end) {
        fetchAndFillProteinAtLocation(result.accession, result.start, result.end);
      }

      showSeqStatus("cbs7435CheckStatus", "Loaded into the Target DNA sequence box (2.3) — details added to 2.2.", "ok");
    });
  } catch (e) {
    showSeqStatus("cbs7435CheckStatus", e.message, "error");
  }
});

// Custom (non-genomic) target sequence — open to all users, skips the CBS 7435 check.
el("btnUseCustomSeq").addEventListener("click", () => {
  const seq = el("customSeqInput").value.replace(/\s+/g, "").toUpperCase();
  if (!seq) {
    showSeqStatus("customSeqStatus", "Paste a sequence first.", "error");
    return;
  }
  if (!/^[ACGTN]+$/.test(seq)) {
    showSeqStatus("customSeqStatus", "Only A, C, G, T (and N) characters are allowed.", "error");
    return;
  }
  el("sequence").value = seq;
  syncSeqHighlight("sequence", "sequenceHighlightLayer");
  sourceAccession = "";
  sourceGenomicStart = null;
  sourceStrand = "plus";
  lastLocus = null;
  showSeqStatus("customSeqStatus", `Loaded ${seq.length} bp into the Target DNA sequence box (2.3).`, "ok");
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

// Admin bypass of the SOP Codes sheet check. Client-side only — a convenience
// gate, not real security.
const ADMIN_BYPASS_PASSWORD = "0000";
let adminBypassActive = false;

el("btnAdminBypass").addEventListener("click", () => {
  const entered = window.prompt("Admin password:");
  if (entered === null) return;
  if (entered !== ADMIN_BYPASS_PASSWORD) {
    showProjectCodeVerifyStatus("Incorrect admin password.", "error");
    return;
  }
  adminBypassActive = true;
  setProjectCodeStripValidated(true);
  showProjectCodeVerifyStatus("Admin bypass active — sheet check skipped.", "ok");
});

el("btnContinueProject").addEventListener("click", () => {
  if (!projectCodeValidated && !adminBypassActive) {
    showProjectCodeVerifyStatus("Check “I've added this project code to the SOP Codes sheet” above before continuing.", "error");
    return;
  }
  show("step-target");
});

// ---- Live SOP Preview (right-hand pane) ----

function showSopLivePlaceholder(message) {
  el("sopLivePlaceholder").textContent = message;
  el("sopLivePlaceholder").classList.remove("hidden");
  el("sopLiveFrame").classList.add("hidden");
}

async function refreshLiveSop() {
  if (!runId) {
    showSopLivePlaceholder("Create a run to start seeing the SOP update live here as you fill in the app.");
    return;
  }
  try {
    const res = await fetch(`${API}/runs/${runId}/sop/${sopKind}/preview`);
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

el("btnRefreshLiveSop").addEventListener("click", refreshLiveSop);


// ---- Live-metadata auto-save (Step 1/2 free-text fields) — debounced push
// to the run so the live SOP preview reflects edits without a save button.
let metadataPatchTimer = null;

function collectMetadataPayload() {
  return {
    employee_name: el("employeeName").value.trim(),
    project_code: el("projectCode").value.trim(),
    project_title: el("projectTitle").value.trim(),
    gene_description: el("geneDescription").value.trim(),
    gene_links: collectLinks("geneLinksContainer"),
    genbank_id: el("genbankId").value.trim(),
    protein_description: el("proteinDescription").value.trim(),
    protein_links: collectLinks("proteinLinksContainer"),
    protein_sequence: el("proteinSequence").value.trim(),
    approver: el("approver").value.trim(),
    reviewer: el("reviewer").value.trim(),
    project_goal: el("projectGoal").value.trim(),
    project_summary: el("projectSummary").value.trim(),
    strategy: el("strategy").value.trim(),
    reference_paper: el("referencePaper").value.trim(),
    antibiotic_marker: el("antibioticMarker").value.trim(),
    template_name: el("templateName").value.trim(),
    plasmid_name: el("plasmidName").value.trim(),
    glycerol_stock: el("glycerolStock").value.trim(),
    magenta_grna_replaced: el("magentaGrnaReplaced").value.trim(),
    magenta_orientation_checked: el("magentaOrientationChecked").value.trim(),
    magenta_six_bp_checked: el("magentaSixBpChecked").value.trim(),
    magenta_antibiotic_marker: el("magentaAntibioticMarker").value.trim(),
    magenta_annealing_temp: el("magentaAnnealingTemp").value.trim(),
    magenta_sequencing_primer: el("magentaSequencingPrimer").value.trim(),
    hom_alignment_checked: el("homAlignmentChecked").value.trim(),
    hom_parent_px_strain: el("homParentPxStrain").value.trim(),
    hom_antibiotic_resistance_parent: el("homAntibioticResistanceParent").value.trim(),
    hom_grna_plasmid: el("homGrnaPlasmid").value.trim(),
    hom_construct_gene: el("homConstructGene").value.trim(),
    hom_construct_promoter: el("homConstructPromoter").value.trim(),
    hom_construct_terminator: el("homConstructTerminator").value.trim(),
    hom_construct_has_antibiotic_cassette: el("homConstructHasAntibioticCassette").value.trim(),
    hom_construct_antibiotic_cassette_marker: el("homConstructAntibioticCassetteMarker").value.trim(),
    hom_deletion_manual: homDeletionManual,
    hom_strategy_description: el("homStrategyDescription").value.trim(),
    hom_px_strain_amplification: el("homPxStrainAmplification").value.trim(),
    hom_other_expected_positive: el("homOtherExpectedPositive").value.trim(),
    hom_other_expected_negative: el("homOtherExpectedNegative").value.trim(),
    hom_restriction_digestion_confirmation: el("homRestrictionDigestionConfirmation").value.trim(),
    hom_sequencing_primers_region: el("homSequencingPrimersRegion").value.trim(),
    hom_comment: el("homComment").value.trim(),
    hom_project_folder_link: el("homProjectFolderLink").value.trim(),
    hom_overexpr_manual: homOverexprManual,
  };
}

function scheduleMetadataPatch() {
  if (!runId) return;
  clearTimeout(metadataPatchTimer);
  metadataPatchTimer = setTimeout(async () => {
    try {
      await api(`/runs/${runId}`, "PATCH", collectMetadataPayload());
    } catch (e) {
      // best-effort — the next successful edit will retry
    }
  }, 600);
}

["employeeName", "projectCode", "projectTitle",
 "geneDescription", "genbankId", "proteinDescription", "proteinSequence",
 "approver", "reviewer", "projectGoal", "projectSummary", "strategy", "referencePaper", "antibioticMarker",
 "templateName", "plasmidName", "glycerolStock",
 "magentaAntibioticMarker", "magentaAnnealingTemp", "magentaSequencingPrimer",
 "homParentPxStrain", "homAntibioticResistanceParent", "homGrnaPlasmid",
 "homConstructGene", "homConstructPromoter", "homConstructTerminator", "homConstructAntibioticCassetteMarker",
 "homStrategyDescription",
 "homPxStrainAmplification", "homOtherExpectedPositive", "homOtherExpectedNegative",
 "homRestrictionDigestionConfirmation", "homSequencingPrimersRegion",
 "homComment", "homProjectFolderLink"].forEach((id) => {
  el(id).addEventListener("input", scheduleMetadataPatch);
});
["magentaGrnaReplaced", "magentaOrientationChecked", "magentaSixBpChecked",
 "homAlignmentChecked", "homConstructHasAntibioticCassette"].forEach((id) => {
  el(id).addEventListener("change", scheduleMetadataPatch);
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
  insertParts = [];
  lastHomologyArms = null;
  lastJunctionPrimersResult = null;
  homDeletionManual = {};
  homOverexprManual = {};
  el("insertPartsList").innerHTML = "";
  hide("btnPlugDonorToViewer");
  updatePlugButtonsEnabled();
  hide("donorSnapGeneNote");
  hide("armSetSection");
  el("armSetList").innerHTML = "";
  el("primerSetList").innerHTML = "";
  el("homPrimerSetList").innerHTML = "";
  el("primerSetDatalist").innerHTML = "";
  el("lockedPrimersOutput").innerHTML = "";
  el("lockedHomPrimersOutput").innerHTML = "";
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
      gene_description: el("geneDescription").value.trim(),
      gene_links: collectLinks("geneLinksContainer"),
      genbank_id: el("genbankId").value.trim(),
      protein_description: el("proteinDescription").value.trim(),
      protein_links: collectLinks("proteinLinksContainer"),
      protein_sequence: el("proteinSequence").value.trim(),
      approver: el("approver").value.trim(),
      reviewer: el("reviewer").value.trim(),
      project_goal: el("projectGoal").value.trim(),
      project_summary: el("projectSummary").value.trim(),
      strategy: el("strategy").value.trim(),
      reference_paper: el("referencePaper").value.trim(),
      antibiotic_marker: el("antibioticMarker").value.trim(),
      template_name: el("templateName").value.trim(),
      plasmid_name: el("plasmidName").value.trim(),
      glycerol_stock: el("glycerolStock").value.trim(),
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
    try { localStorage.setItem(LAST_RUN_ID_KEY, runId); } catch (e) { /* private-mode/blocked storage — refresh-restore just won't work */ }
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

  show("step-primer");
  el("cas9ConfirmTmSection").classList.toggle("hidden", pipeline !== "Cas9");
  el("primerOutput").innerHTML = "";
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
  } catch (e) {
    out.innerHTML = `<span class="error">${e.message}</span>`;
  }
});

function snapGeneSectionHtml() {
  return `
    <label>Name this gRNA <input type="text" class="snapgene-name-input"></label>
    <label>Resistance marker
      <select class="snapgene-antibiotic-select">
        <option value="kanamycin">Kanamycin (template default)</option>
        <option value="zeocin">Zeocin</option>
        <option value="hygromycin">Hygromycin</option>
      </select>
    </label>
    <button type="button" class="btn-download-snapgene">Plug</button>
    <p class="snapgene-download-status small-note hidden"></p>
  `;
}

function wireSnapGeneSection(out, c, defaultName) {
  const btn = out.querySelector(".btn-download-snapgene");
  const status = out.querySelector(".snapgene-download-status");
  const nameInput = out.querySelector(".snapgene-name-input");
  const antibioticSelect = out.querySelector(".snapgene-antibiotic-select");
  nameInput.value = defaultName;
  btn.addEventListener("click", async () => {
    const guideName = nameInput.value.trim() || defaultName;
    btn.disabled = true;
    const original = btn.textContent;
    btn.textContent = "Building...";
    status.classList.add("hidden");
    try {
      // Pushes the built cassette straight into the always-visible Vector
      // Viewer (as GenBank text — seqviz can't read this app's .dna files)
      // instead of producing a download.
      resetVectorSearchState();
      el("vectorTemplateSelect").value = "";
      const gbText = await fetchSnapGeneGenbankText(c.protospacer, guideName, antibioticSelect.value);
      renderVectorInPanel(gbText, guideName);
    } catch (e) {
      status.classList.remove("hidden");
      status.innerHTML = `<span class="error">${e.message}</span>`;
    } finally {
      btn.disabled = false;
      btn.textContent = original;
    }
  });
}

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
        ${snapGeneSectionHtml()}
      </div>`;
    wireSnapGeneSection(out, c, c.grna || `Rank ${c.rank ?? ""} gRNA`);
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
      <p class="small-note">
        Drops this protospacer into the same "Template Cas9 gRNA" plasmid template
        (everything else in the plasmid stays identical, including the "gRNA ironman" feature
        name) — for opening directly in SnapGene.
      </p>
      ${snapGeneSectionHtml()}
    </div>`;
  wireSnapGeneSection(out, c, c.grna || `Rank ${c.rank ?? ""} gRNA`);
}

let lastPrimerResult = null;
let polymeraseOptions = [];
let primerSetOptions = [];
let grnaSpecificPrimerId = null;
let grnaSpecificMode = "rc"; // "rc" (reverse complement) | "straight" (guide as-is)
let primersLocked = false;

el("cas9ConfirmUseTmTarget").addEventListener("change", async () => {
  const useTm = el("cas9ConfirmUseTmTarget").checked;
  el("cas9ConfirmTmTargetFields").classList.toggle("hidden", !useTm);
  el("cas9ConfirmPolyFields").classList.toggle("hidden", !useTm);
  await populateCas9ConfirmPolymeraseSelect();
});

async function populateCas9ConfirmPolymeraseSelect() {
  const select = el("cas9ConfirmPolymerase");
  if (select.options.length) return;
  if (!polymeraseOptions.length) polymeraseOptions = await api("/tm/polymerases");
  select.innerHTML = polymeraseOptions.map((o) => `<option value="${o.key}">${o.description}</option>`).join("");
  select.value = "phusion_hf";
  resetCas9ConfirmConc();
}

// Every "Primer Concentration (nM)" control in the app is a plain 250/500
// dropdown now (the lab only ever actually uses one of these two) — a
// polymerase's own NEB-recommended concentration can be some other value,
// so this snaps it to whichever of the two options is closest instead of
// trying to set the dropdown to a value it doesn't have.
function nearestPrimerConc(nM) {
  return Number(nM) <= 375 ? "250" : "500";
}

function resetCas9ConfirmConc() {
  const kit = polymeraseOptions.find((o) => o.key === el("cas9ConfirmPolymerase").value);
  if (kit) el("cas9ConfirmPrimerConc").value = nearestPrimerConc(kit.primer_conc_nM);
}

el("cas9ConfirmPolymerase").addEventListener("change", resetCas9ConfirmConc);
el("btnResetCas9ConfirmConc").addEventListener("click", resetCas9ConfirmConc);

el("btnDesignPrimers").addEventListener("click", async () => {
  const out = el("primerOutput");
  if (!selectedFilterRow) {
    out.innerHTML = `<span class="error">Select a guide from Step 5 first.</span>`;
    return;
  }
  out.innerHTML = "Designing primers...";
  try {
    const useTm = pipeline === "Cas9" && el("cas9ConfirmUseTmTarget").checked;
    if (useTm) await populateCas9ConfirmPolymeraseSelect();
    const concRaw = useTm ? el("cas9ConfirmPrimerConc").value.trim() : "";
    const payload = {
      sequence: selectedFilterRow.grna,
      ...(useTm
        ? {
            target_tm_min: Number(el("cas9ConfirmTmMin").value.trim() || 58),
            target_tm_max: Number(el("cas9ConfirmTmMax").value.trim() || 63),
            polymerase: el("cas9ConfirmPolymerase").value || "phusion_hf",
            primer_conc_nM: concRaw ? Number(concRaw) : null,
          }
        : {}),
    };
    const result = await api(`/runs/${runId}/primer`, "POST", payload);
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

function renderWarningsHtml(warnings) {
  return (warnings && warnings.length) ? `<p class="small-note">${warnings.join("<br>")}</p>` : "";
}

function renderPrimerResult(r) {
  const isCas9 = pipeline === "Cas9";
  const reverseNote = isCas9 ? "changes per guide" : "fixed";
  const thirdLabel = isCas9 ? "Confirmation Primer" : "gRNA Specific Primer";
  const thirdModeLabel = isCas9 ? "binds directly to the protospacer" : "reverse complement of the guide";
  el("primerOutput").innerHTML = `
    <div class="cassette-card">
      <p><b>Forward Primer</b> (5' → 3', changes per guide) ${gcBadgeHtml(r.forward_primer)}</p>
      <div class="cassette-seq mono">${r.forward_primer}</div>
      <p><b>Reverse Primer</b> (5' → 3', ${reverseNote}) ${gcBadgeHtml(r.reverse_primer)}</p>
      <div class="cassette-seq mono">${r.reverse_primer}</div>
      <p><b>${thirdLabel}</b> (5' → 3', <span id="grnaSpecificModeLabel">${thirdModeLabel}</span>${r.grna_specific_tm != null ? `, Tm ${r.grna_specific_tm}&deg;C` : ""})
        <span id="grnaSpecificGcBadge">${gcBadgeHtml(r.grna_specific_primer)}</span>
        <button type="button" id="btnToggleGrnaSpecific" ${primersLocked ? "disabled" : ""}>Use straightforward gRNA</button>
      </p>
      <div class="cassette-seq mono" id="grnaSpecificValue">${r.grna_specific_primer}</div>
      ${renderWarningsHtml(r.warnings)}
    </div>`;
  el("btnToggleGrnaSpecific").addEventListener("click", toggleGrnaSpecific);
}

async function toggleGrnaSpecific() {
  if (primersLocked) return;
  const isCas9 = pipeline === "Cas9";
  const defaultModeLabel = isCas9 ? "binds directly to the protospacer" : "reverse complement of the guide";
  grnaSpecificMode = grnaSpecificMode === "rc" ? "straight" : "rc";
  const newSeq = grnaSpecificMode === "rc" ? lastPrimerResult.grna_specific_primer : lastPrimerResult.grna;
  el("grnaSpecificValue").textContent = newSeq;
  el("grnaSpecificModeLabel").textContent =
    grnaSpecificMode === "rc" ? defaultModeLabel : "straightforward guide sequence";
  el("btnToggleGrnaSpecific").textContent =
    grnaSpecificMode === "rc" ? "Use straightforward gRNA" : "Use reverse complement";
  el("grnaSpecificGcBadge").innerHTML = gcBadgeHtml(newSeq);
  checkPrimerOrientationWarning();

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
  checkPrimerOrientationWarning();
  prefillHomIdtBoxes();
}

// Keeps the Homology IDT step's 6 boxes in sync with whatever's actually
// been designed so far — same idea as gRNA's Step 8 auto-filling from
// lastPrimerResult, but matched by each primer's stable `role` tag (see
// homPrimerByRole) since these boxes exist before the Primer Set is locked
// and a design can be re-run at any point. Only overwrites a box when a
// matching primer actually exists; never clears one that's already filled
// with something the user typed by hand.
const HOM_IDT_BOX_ROLES = [
  ["homIdtPrimer1", "outer_fwd", false],
  ["homIdtPrimer2", "outer_rev", false],
  ["homIdtPrimer3", "junction_fwd", true],
  ["homIdtPrimer4", "junction_rev", false],
  ["homIdtPrimer5", "confirmation_fwd", false],
  ["homIdtPrimer6", "confirmation_rev", false],
];
function prefillHomIdtBoxes() {
  HOM_IDT_BOX_ROLES.forEach(([id, rolePrefix, last]) => {
    const box = el(id);
    if (!box) return;
    const match = homPrimerByRole(rolePrefix, last);
    if (match) box.value = match.sequence;
  });
}

// Step 9's Outer/Junction/Confirmation primers register into this same
// shared run.primer_set list (see homology.py's _replace_auto_primers) so
// both steps get the exact same rename/lock UI/state instead of a second,
// separate implementation — but each still only DISPLAYS its own: Step 9 is
// purely what Step 9 itself designed (outer/junction/confirmation), nothing
// from Step 6's cassette trio or its manually-added/registry primers —
// those are gRNA-cassette concerns, not this construct's. Step 6 keeps
// showing manual entries too, since its own "Add Primer"/registry-search
// form is where they're actually added. Locking is still one shared toggle
// — it applies to the whole list either way.
const STEP9_PRIMER_CATEGORIES = ["outer", "junction", "confirmation"];

function renderPrimerSetList() {
  const step6 = el("primerSetList");
  if (step6) renderPrimerSetListInto(step6, (p) => !STEP9_PRIMER_CATEGORIES.includes(p.category));
  const step9 = el("homPrimerSetList");
  if (step9) renderPrimerSetListInto(step9, (p) => STEP9_PRIMER_CATEGORIES.includes(p.category));
}

function renderPrimerSetListInto(container, filterFn) {
  const items = primerSetOptions.filter(filterFn);
  if (!items.length) {
    container.innerHTML = `<p class="small-note">No primers yet.</p>`;
    return;
  }
  const dis = primersLocked ? "disabled" : "";
  container.innerHTML = items.map((p) => `
    <div class="primer-set-row" data-id="${p.id}">
      <input type="text" class="primer-set-name-input" data-id="${p.id}" value="${p.name}" title="Click to rename" ${dis}>
      <div class="primer-set-seq-wrap">
        <input type="text" class="primer-set-seq-input mono" data-id="${p.id}" value="${p.sequence}" title="Click the pencil to edit the sequence" readonly ${dis}>
        <button type="button" class="edit-seq-btn" data-id="${p.id}" title="Edit sequence" ${dis}>&#9998;</button>
      </div>
      <span class="badge">${p.source}</span>
      ${gcBadgeHtml(p.sequence)}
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

  container.querySelectorAll(".edit-seq-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = container.querySelector(`.primer-set-seq-input[data-id="${btn.dataset.id}"]`);
      input.readOnly = false;
      input.focus();
      input.select();
    });
  });

  container.querySelectorAll(".primer-set-seq-input").forEach((input) => {
    input.addEventListener("change", async () => {
      const id = input.dataset.id;
      const newSeq = input.value.trim().toUpperCase();
      const current = primerSetOptions.find((p) => p.id === id);
      if (!newSeq || newSeq === current.sequence) {
        input.value = current.sequence;
        input.readOnly = true;
        return;
      }
      try {
        await api(`/runs/${runId}/primers/${id}`, "PATCH", { sequence: newSeq });
        clearPrimerSetError();
        await loadPrimerSet();
      } catch (e) {
        input.value = current.sequence;
        input.readOnly = true;
        showPrimerSetError(e.message);
      }
    });
    input.addEventListener("blur", () => { input.readOnly = true; });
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
  const step6 = el("lockedPrimersOutput");
  if (step6) renderLockedSummaryInto(step6, (p) => !STEP9_PRIMER_CATEGORIES.includes(p.category));
  const step9 = el("lockedHomPrimersOutput");
  if (step9) renderLockedSummaryInto(step9, (p) => STEP9_PRIMER_CATEGORIES.includes(p.category));
}

function renderLockedSummaryInto(container, filterFn) {
  const items = primerSetOptions.filter(filterFn);
  const rows = items.map((p) => `
    <tr><td>${p.name}</td><td class="mono">${p.sequence}</td><td>${p.source}</td><td>${gcBadgeHtml(p.sequence)}</td></tr>
  `).join("");
  container.innerHTML = `
    <p class="small-note note-ok">Locked — these ${items.length} primers will be used going forward.
      Renaming, adding, removing, and the gRNA-specific reverse-complement toggle are disabled until unlocked.</p>
    <table><tr><th>Name</th><th>Sequence (5' → 3')</th><th>Source</th><th>GC%</th></tr>${rows}</table>
    <button type="button" class="btn-unlock-primers">Unlock</button>
  `;
  container.querySelector(".btn-unlock-primers").addEventListener("click", () => {
    primersLocked = false;
    setAddPrimerFormLocked(false);
    renderPrimerSetList();
    [el("lockedPrimersOutput"), el("lockedHomPrimersOutput")].forEach((c) => { if (c) c.innerHTML = ""; });
    if (lastPrimerResult) renderPrimerResult(lastPrimerResult);
    updatePlugButtonsEnabled();
  });
}

// Plug pushes whatever's in the Primer Set into the Vector Viewer under
// each primer's current name — doing that before Lock risks pushing names
// that get renamed/removed a moment later, so Plug stays disabled until
// the set is locked.
function updatePlugButtonsEnabled() {
  [el("btnPlugPrimersToViewer"), el("btnPlugDonorToViewer")].forEach((btn) => {
    if (!btn) return;
    btn.disabled = !primersLocked;
    btn.title = primersLocked ? "" : "Lock the Primer Set first";
  });
}

function lockPrimerSet() {
  if (!primerSetOptions.length) {
    showPrimerSetError("No primers to lock yet.");
    return;
  }
  primersLocked = true;
  setAddPrimerFormLocked(true);
  renderPrimerSetList();
  renderLockedSummary();
  updatePlugButtonsEnabled();
  checkPrimerOrientationWarning();
  if (homPrimersList().length && el("homTmBlocksContainer")) {
    initHomTmCalculator();
  }
}
el("btnLockPrimers").addEventListener("click", lockPrimerSet);
el("btnLockHomPrimers").addEventListener("click", lockPrimerSet);

el("btnPlugPrimersToViewer").addEventListener("click", async () => {
  const btn = el("btnPlugPrimersToViewer");
  const status = el("plugPrimersStatus");
  status.classList.add("hidden");
  if (!selectedFilterRow) {
    status.classList.remove("hidden");
    status.innerHTML = `<span class="error">Select a guide and design primers first.</span>`;
    return;
  }
  // Reuses whatever guide name/antibiotic the Step 5 cassette card already
  // has set, if it's on the page (same source Plug there reads from) —
  // falling back to defaults if Step 5's card was never rendered.
  const cassetteCard = el("cassetteOutput");
  const guideName = cassetteCard.querySelector(".snapgene-name-input")?.value.trim() || selectedFilterRow.grna;
  const antibiotic = cassetteCard.querySelector(".snapgene-antibiotic-select")?.value || "kanamycin";

  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Building...";
  try {
    resetVectorSearchState();
    el("vectorTemplateSelect").value = "";
    const gbText = await fetchSnapGeneGenbankText(selectedFilterRow.grna, guideName, antibiotic);
    renderVectorInPanel(gbText, guideName);
  } catch (e) {
    status.classList.remove("hidden");
    status.innerHTML = `<span class="error">${e.message}</span>`;
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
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
  tmResultCardsBySlot = new Map();
  // Cas9's forward/reverse primers each have a non-binding overhang
  // introducing the new guide (forward: 5' HH-ribozyme-tail+protospacer;
  // reverse: 5' RC-linker+HH-ribozyme) — only the OTHER end of each
  // actually anneals to already-present template, so that's what Tm should
  // default to here. Falls back to the full primer for Cpf1, which has no
  // such split.
  addTmBlock(
    lastPrimerResult.forward_binding || lastPrimerResult.forward_primer,
    lastPrimerResult.reverse_binding || lastPrimerResult.reverse_primer,
  );

  const history = await api(`/runs/${runId}/tm`);
  history.forEach(renderTmResult);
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
      <label>Primer Concentration (nM) <select class="tmPrimerConc"><option value="250">250</option><option value="500">500</option></select></label>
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
    if (kit) concInput.value = nearestPrimerConc(kit.primer_conc_nM);
  }

  groupSelect.value = "Phusion";
  populateKit();
  groupSelect.addEventListener("change", populateKit);
  kitSelect.addEventListener("change", resetConc);
  block.querySelector(".btnResetConc").addEventListener("click", resetConc);

  const calcBtn = block.querySelector(".btnCalculateTm");
  calcBtn.addEventListener("click", async () => {
    if (calcBtn.disabled) return; // guards against double-clicks appending duplicate result cards
    const primer1 = block.querySelector(".tmPrimer1").value.trim();
    const primer2 = block.querySelector(".tmPrimer2").value.trim();
    if (!primer1 || !primer2) {
      showTmBlockError(block, "Enter both Primer 1 and Primer 2 sequences.");
      return;
    }
    clearTmBlockError(block);
    calcBtn.disabled = true;
    try {
      const primerConcRaw = concInput.value;
      const payload = {
        primer1,
        primer2,
        polymerase: kitSelect.value,
        primer_conc_nM: primerConcRaw ? Number(primerConcRaw) : null,
        primer1_label: findPrimerLabel(primer1),
        primer2_label: findPrimerLabel(primer2),
        slot_key: String(blockId),
      };
      const result = await api(`/runs/${runId}/tm`, "POST", payload);
      renderTmResult(result);
    } catch (e) {
      showTmBlockError(block, e.message);
    } finally {
      calcBtn.disabled = false;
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

// Keyed by slot_key (one per "Calculation N" box) so recalculating a box
// updates its own card in place instead of piling up a duplicate.
let tmResultCardsBySlot = new Map();

function renderTmResult(r) {
  const label1 = r.primer1_label || "Custom";
  const label2 = r.primer2_label || "Custom";
  const cardHtml = `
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

  const existing = r.slot_key ? tmResultCardsBySlot.get(r.slot_key) : null;
  if (existing) {
    existing.innerHTML = cardHtml;
    return;
  }
  const card = document.createElement("div");
  card.className = "tm-result-card";
  card.innerHTML = cardHtml;
  el("tmOutput").prepend(card);
  if (r.slot_key) tmResultCardsBySlot.set(r.slot_key, card);
}

// ---- Homology Arm Tm Calculator — same NEB math/endpoint as gRNA's Step 7,
// but sourced from the locked Homology Primer Set via dropdowns (rather than
// freeform sequence inputs), and keyed by each primer's stable `role` tag
// (not name, which the user can rename) so the 3 real PCR pairs stay
// correctly pre-filled/re-findable regardless of renaming. Kept in its own
// slot_key namespace ("hom_...") so it never collides with gRNA's numeric
// Step 7 slots in the same shared run.tm_results list.
let homTmBlockCounter = 0;
let homTmResultCardsBySlot = new Map();

function homPrimersList() {
  return primerSetOptions.filter((p) => STEP9_PRIMER_CATEGORIES.includes(p.category));
}

// Exact match for a plain role ("outer_fwd"), or the LAST numbered role
// sharing this prefix ("junction_fwd_0", "junction_fwd_1", ... picks the
// highest index) — "last junction pair" is exactly Downstream's own seam
// per sop_service.py's up/down primer-pairing rule.
function homPrimerByRole(rolePrefix, last = false) {
  const exact = homPrimersList().find((p) => p.role === rolePrefix);
  if (exact) return exact;
  const numbered = homPrimersList()
    .filter((p) => p.role.startsWith(rolePrefix + "_"))
    .sort((a, b) => (parseInt(a.role.split("_").pop(), 10) || 0) - (parseInt(b.role.split("_").pop(), 10) || 0));
  if (!numbered.length) return null;
  return last ? numbered[numbered.length - 1] : numbered[0];
}

// Junction Primers' own raw result (not the Primer Set, which only stores
// each junction primer's full tail+binding sequence) — kept so the Tm
// Calculator's default pairs can prefill just the BINDING portion (Tm is
// only thermodynamically meaningful there, same reasoning as gRNA's Step 7
// splitting off its own primers' non-binding tail). Set once Junction
// Primers is (re)designed; null until then.
let lastJunctionPrimersResult = null;

// Binding-only sequence for one junction pair's forward/reverse side — the
// FIRST pair (jp[0]) for reverse (Upstream's own seam), the LAST pair
// (jp[-1]) for forward (Downstream's own seam), matching sop_service.py's
// up/down primer-pairing rule. Returns null if Junction Primers hasn't been
// designed yet this page load.
function homJunctionBindingSeq(side, last) {
  const pairs = lastJunctionPrimersResult?.pairs;
  if (!pairs || !pairs.length) return null;
  const pair = last ? pairs[pairs.length - 1] : pairs[0];
  const seq = side === "forward" ? pair.forward_binding : pair.reverse_binding;
  return seq ? { sequence: seq } : null;
}

// roleB here is the FIRST junction pair's reverse (jp[0], same as
// sop_service.py's up_rev) — only differs from "last" when there's more
// than one seam (a multi-insert build), so this was silently wrong before.
const HOM_TM_DEFAULT_PAIRS = [
  { slotKey: "hom_up", title: "Upstream arm (Outer Forward × Junction Reverse binding region)",
    roleA: () => homPrimerByRole("outer_fwd"),
    roleB: () => homJunctionBindingSeq("reverse", false) || homPrimerByRole("junction_rev") },
  { slotKey: "hom_down", title: "Downstream arm (Junction Forward binding region × Outer Reverse)",
    roleA: () => homJunctionBindingSeq("forward", true) || homPrimerByRole("junction_fwd", true),
    roleB: () => homPrimerByRole("outer_rev") },
  { slotKey: "hom_conf", title: "Locus Specific / colony PCR confirmation",
    roleA: () => homPrimerByRole("confirmation_fwd"), roleB: () => homPrimerByRole("confirmation_rev") },
];

function addHomTmBlock(prefillSeq1 = "", prefillSeq2 = "", slotKey = null, title = null) {
  homTmBlockCounter += 1;
  const blockId = homTmBlockCounter;
  const effectiveSlotKey = slotKey || `hom_extra_${blockId}`;
  const groups = [...new Set(polymeraseOptions.map((o) => o.group))];
  const removable = !slotKey; // the 3 real PCR pairs are permanent; extra ones are removable

  const block = document.createElement("div");
  block.className = "tm-block";
  block.innerHTML = `
    <div class="tm-block-header">
      <span class="tm-block-title">${title || `Calculation ${blockId}`}</span>
      ${removable ? `<button type="button" class="remove-tm-block-btn">Remove</button>` : ""}
    </div>
    <label>Primer 1 <input class="tmPrimer1" placeholder="Primer 1 sequence" list="primerSetDatalist" value="${prefillSeq1}"></label>
    <label>Primer 2 <input class="tmPrimer2" placeholder="Primer 2 sequence" list="primerSetDatalist" value="${prefillSeq2}"></label>
    <div class="row">
      <label>Product Group <select class="tmProductGroup">${groups.map((g) => `<option value="${g}">${g}</option>`).join("")}</select></label>
      <label>Polymerase/Kit <select class="tmPolymeraseKit"></select></label>
    </div>
    <div class="row">
      <label>Primer Concentration (nM) <select class="tmPrimerConc"><option value="250">250</option><option value="500">500</option></select></label>
      <button type="button" class="btnResetConc">Reset concentration</button>
    </div>
    <button type="button" class="btnCalculateTm">Calculate Tm</button>
  `;
  el("homTmBlocksContainer").appendChild(block);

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
    if (kit) concInput.value = nearestPrimerConc(kit.primer_conc_nM);
  }

  groupSelect.value = "Phusion";
  populateKit();
  groupSelect.addEventListener("change", populateKit);
  kitSelect.addEventListener("change", resetConc);
  block.querySelector(".btnResetConc").addEventListener("click", resetConc);

  const calcBtn = block.querySelector(".btnCalculateTm");
  calcBtn.addEventListener("click", async () => {
    if (calcBtn.disabled) return;
    const primer1 = block.querySelector(".tmPrimer1").value.trim();
    const primer2 = block.querySelector(".tmPrimer2").value.trim();
    if (!primer1 || !primer2) {
      showTmBlockError(block, "Enter both Primer 1 and Primer 2 sequences.");
      return;
    }
    clearTmBlockError(block);
    calcBtn.disabled = true;
    try {
      const primerConcRaw = concInput.value;
      const payload = {
        primer1,
        primer2,
        polymerase: kitSelect.value,
        primer_conc_nM: primerConcRaw ? Number(primerConcRaw) : null,
        primer1_label: findPrimerLabel(primer1),
        primer2_label: findPrimerLabel(primer2),
        slot_key: effectiveSlotKey,
      };
      const result = await api(`/runs/${runId}/tm`, "POST", payload);
      renderHomTmResult(result);
    } catch (e) {
      showTmBlockError(block, e.message);
    } finally {
      calcBtn.disabled = false;
    }
  });

  if (removable) {
    block.querySelector(".remove-tm-block-btn").addEventListener("click", () => block.remove());
  }
}

function renderHomTmResult(r) {
  const label1 = r.primer1_label || "Custom";
  const label2 = r.primer2_label || "Custom";
  const cardHtml = `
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

  const existing = r.slot_key ? homTmResultCardsBySlot.get(r.slot_key) : null;
  if (existing) {
    existing.innerHTML = cardHtml;
    return;
  }
  const card = document.createElement("div");
  card.className = "tm-result-card";
  card.innerHTML = cardHtml;
  el("homTmOutput").prepend(card);
  if (r.slot_key) homTmResultCardsBySlot.set(r.slot_key, card);
}

el("btnAddHomTmBlock").addEventListener("click", () => addHomTmBlock());

// Builds the 3 default PCR-pair blocks fresh (called once Homology primers
// are locked) and replays any previously-computed hom_ results from
// run.tm_results — mirrors showTmStep()'s own history-replay for gRNA.
async function initHomTmCalculator() {
  el("homTmBlocksContainer").innerHTML = "";
  el("homTmOutput").innerHTML = "";
  homTmBlockCounter = 0;
  homTmResultCardsBySlot = new Map();
  if (polymeraseOptions.length === 0) {
    polymeraseOptions = await api("/tm/polymerases");
  }
  HOM_TM_DEFAULT_PAIRS.forEach((pair) => {
    const p1 = pair.roleA();
    const p2 = pair.roleB();
    addHomTmBlock(p1 ? p1.sequence : "", p2 ? p2.sequence : "", pair.slotKey, pair.title);
  });
  el("btnAddHomTmBlock").disabled = false;
  el("btnAddHomTmBlock").title = "";
  const history = await api(`/runs/${runId}/tm`);
  history.filter((r) => String(r.slot_key || "").startsWith("hom_")).forEach(renderHomTmResult);
}

function showIdtStep() {
  show("step-idt");
  el("idtOutput").innerHTML = "";
  el("idtPrimer1").value = lastPrimerResult.forward_primer;
  el("idtPrimer2").value = lastPrimerResult.reverse_primer;
  loadDocumentGallery();
  checkPrimerOrientationWarning();
}

// The lab's two fixed confirmation-PCR lab primers each need the Cas9
// Confirmation Primer (Step 6's "third primer", toggled via
// btnToggleGrnaSpecific between "rc" and "straight" — see grnaSpecificMode
// above) in one specific orientation to actually pair up: B-14 needs it
// straight/forward, B-945 needs it reverse-complement. Matched by SUBSTRING
// against every registered primer's name (not just whatever's typed into
// Step 8's Primer 4 field) since lab primers are usually locked in under a
// lab-specific name like "DIPS B-14", not the bare "B-14".
function findLabPrimerOrientationRule() {
  for (const p of primerSetOptions || []) {
    const name = (p.name || "").toUpperCase();
    if (name.includes("B-945")) return { label: p.name, expectedMode: "rc" };
    if (name.includes("B-14")) return { label: p.name, expectedMode: "straight" };
  }
  return null;
}

function checkPrimerOrientationWarning() {
  // Shown in two places — right on Step 6's locked Primer Set (where a lab
  // primer like "DIPS B-14" actually gets added/locked) and again in Step
  // 8's IDT step — since the rule matters as soon as the primer's locked in,
  // not only once the user happens to scroll down to Step 8.
  const boxes = ["idtOrientationWarningStep6", "idtOrientationWarning"].map(el).filter(Boolean);
  const rule = pipeline === "Cas9" && grnaSpecificMode ? findLabPrimerOrientationRule() : null;
  if (!rule || grnaSpecificMode === rule.expectedMode) {
    boxes.forEach((box) => { box.classList.add("hidden"); box.innerHTML = ""; });
    return;
  }
  const modeName = (m) => (m === "straight" ? "straight/forward" : "reverse-complement");
  const html = `<span class="error">Warning: lab primer "${rule.label}" expects the Confirmation Primer in `
    + `${modeName(rule.expectedMode)} orientation, but it's currently set to ${modeName(grnaSpecificMode)}. `
    + `Use the orientation toggle on the Confirmation Primer back in Step 6 to fix this.</span>`;
  boxes.forEach((box) => { box.classList.remove("hidden"); box.innerHTML = html; });
}

el("idtPrimer4").addEventListener("input", checkPrimerOrientationWarning);

el("btnContinueMagentaConstruction").addEventListener("click", () => {
  show("step-final-grna-sop");
});

el("btnSkipIdt").addEventListener("click", () => {
  show("step-magenta-construction");
});

el("btnGoToGrnaSop").addEventListener("click", () => goToSopTab("grna"));
el("btnGoToDesignHomologyArms").addEventListener("click", () => {
  document.querySelector('[data-phasetab="homology"]').click();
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
  // Rarely used for a plain knock-out (per the lab's own usage), so it stays
  // collapsed by default there — but knock-in actually requires this
  // section (the insert IS the gene being knocked in), so open it
  // automatically rather than leaving a required field hidden.
  el("homInsertSection").open = isKnockIn;
  // The "Construct making for pUC19 ... overexpression" fields only make
  // sense for an actual knock-in/overexpression build — hidden for a
  // knock-out so the SOP-only section doesn't ask questions that don't
  // apply to what you're actually building.
  el("homConstructMakingFields").classList.toggle("hidden", !isKnockIn);
  // Step 11's two manual-fill grids are each specific to one strategy's own
  // primer table (deletion cassette = knock-out only, overexpression
  // primers = knock-in only) — same reasoning as Construct-making above.
  el("homDeletionManualSection").classList.toggle("hidden", isKnockIn);
  el("homOverexprManualSection").classList.toggle("hidden", !isKnockIn);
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
  // convention). `row.location` is reported by CHOPCHOP/CCTop as the start
  // of the matched PAM+guide block, not necessarily the guide's own start —
  // verified live (embedding a known guide+PAM in both orientations and
  // running the real pipeline): for Cpf1 (5'-PAM) on the PLUS strand, that
  // reported position is the PAM's own start (PAM precedes the guide there),
  // so the guide's true start is `pam.length` further in; on the MINUS
  // strand it's already the guide's own start (the PAM sits on the far
  // side). Cas9 (3'-PAM) never needs this adjustment — its reported
  // position is already the guide's own start on either strand.
  let position = row.location;
  if (typeof position === "string") {
    const m = position.match(/(\d+)/);
    position = m ? parseInt(m[1], 10) : null;
  }
  if (position == null || !row.grna) return null;
  if (pipeline === "Cpf1" && row.strand !== "-" && row.pam) {
    position += row.pam.length;
  }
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

let insertParts = [];
let lastHomologyArms = null; // full result from the last saved (non-preview) build — feeds the Arm Set list

function renderInsertPartsList() {
  const container = el("insertPartsList");
  if (!insertParts.length) {
    container.innerHTML = "";
    return;
  }
  container.innerHTML = insertParts.map((p, i) => `
    <div class="primer-set-row">
      <b>${escapeHtmlForHighlight(p.name)}</b>
      <span class="primer-set-seq mono">${escapeHtmlForHighlight(p.sequence)}</span>
      <span class="badge">${p.sequence.length} bp</span>
      <button type="button" class="remove-primer-btn" data-idx="${i}">Remove</button>
    </div>
  `).join("");
  container.querySelectorAll(".remove-primer-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      insertParts.splice(Number(btn.dataset.idx), 1);
      renderInsertPartsList();
    });
  });
}

el("btnAddInsertPart").addEventListener("click", () => {
  const name = el("newInsertPartName").value.trim();
  const sequence = el("newInsertPartSeq").value.trim().toUpperCase();
  if (!name || !sequence) {
    window.alert("Enter both a part name and its sequence.");
    return;
  }
  insertParts.push({ name, sequence });
  el("newInsertPartName").value = "";
  el("newInsertPartSeq").value = "";
  renderInsertPartsList();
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
  if (buildFullDonor) {
    payload.insert_sequence = insertSeq || null;
    if (insertParts.length) payload.insert_parts = insertParts;
    payload.vector_backbone_sequence = el("homVectorBackboneSeq").value.trim().toUpperCase() || null;
  }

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
    if (buildFullDonor && !insertSeq && !insertParts.length) {
      throw new Error("An insert/marker sequence (or at least one insert part) is required for knock-in.");
    }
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
    const hasBackbone = !!result.vector_backbone_sequence;
    el("outerVectorTailNote").classList.toggle("hidden", !hasBackbone);
    el("outerVectorTailFields").classList.toggle("hidden", !hasBackbone);
    show("btnPlugDonorToViewer");
    show("donorSnapGeneNote");
    lastHomologyArms = result;
    show("armSetSection");
    renderArmSetList();
  } catch (e) {
    showHomologyDonorStatus(e.message, "error");
  }
});

// Exactly two fixed rows (there's never a third arm to add, nor a reason to
// remove one) — same rename/edit-sequence interaction as a Primer Set row,
// just backed by a PATCH to the arms themselves instead of the primer list.
function renderArmSetList() {
  const container = el("armSetList");
  if (!lastHomologyArms) {
    container.innerHTML = `<p class="small-note">Build the full donor construct above first.</p>`;
    return;
  }
  const arms = [
    { key: "upstream", label: lastHomologyArms.upstream_arm_name || "Upstream homology arm", sequence: lastHomologyArms.upstream_arm },
    { key: "downstream", label: lastHomologyArms.downstream_arm_name || "Downstream homology arm", sequence: lastHomologyArms.downstream_arm },
  ];
  container.innerHTML = arms.map((a) => `
    <div class="primer-set-row" data-arm="${a.key}">
      <input type="text" class="arm-set-name-input" data-arm="${a.key}" value="${a.label}" title="Click to rename">
      <div class="primer-set-seq-wrap">
        <input type="text" class="primer-set-seq-input mono" data-arm="${a.key}" value="${a.sequence}" title="Click the pencil to edit the sequence" readonly>
        <button type="button" class="edit-seq-btn" data-arm="${a.key}" title="Edit sequence">&#9998;</button>
      </div>
      <span class="badge">${a.sequence.length} bp</span>
    </div>
  `).join("");

  container.querySelectorAll(".arm-set-name-input").forEach((input) => {
    input.addEventListener("change", async () => {
      const key = input.dataset.arm;
      const newName = input.value.trim();
      const current = key === "upstream" ? lastHomologyArms.upstream_arm_name : lastHomologyArms.downstream_arm_name;
      if (!newName || newName === current) { input.value = current; return; }
      try {
        lastHomologyArms = await api(`/runs/${runId}/homology-arms`, "PATCH", { [`${key}_arm_name`]: newName });
        renderArmSetList();
      } catch (e) {
        input.value = current;
        showHomologyDonorStatus(e.message, "error");
      }
    });
  });

  container.querySelectorAll(".edit-seq-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = container.querySelector(`.primer-set-seq-input[data-arm="${btn.dataset.arm}"]`);
      input.readOnly = false;
      input.focus();
      input.select();
    });
  });

  container.querySelectorAll(".primer-set-seq-input").forEach((input) => {
    input.addEventListener("change", async () => {
      const key = input.dataset.arm;
      const newSeq = input.value.trim().toUpperCase();
      const current = key === "upstream" ? lastHomologyArms.upstream_arm : lastHomologyArms.downstream_arm;
      if (!newSeq || newSeq === current) { input.value = current; input.readOnly = true; return; }
      try {
        lastHomologyArms = await api(`/runs/${runId}/homology-arms`, "PATCH", { [`${key}_arm`]: newSeq });
        renderArmSetList();
      } catch (e) {
        input.value = current;
        input.readOnly = true;
        showHomologyDonorStatus(e.message, "error");
      }
    });
    input.addEventListener("blur", () => { input.readOnly = true; });
  });
}

function showDonorSnapGeneStatus(message, kind = "info") {
  const box = el("donorSnapGeneStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

// ---- Vector Viewer (Panel C) — an embedded seqviz plasmid-map viewer. Fed
// from the same generated .dna/.gb bytes the download buttons already
// produce (just rendered instead of downloaded), or from any external file
// the user picks. Only one seqviz instance is ever live at a time — each
// render call replaces whatever was there before.
let vectorViewerInstance = null;

function showVectorViewerStatus(message, kind = "info") {
  const box = el("vectorViewerStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

// Every enzyme seqviz ships a built-in recognition-site definition for
// (its own src/enzymes.ts, ~NEB's catalog), as [name, recognitionSeq] pairs
// — recognitionSeq uses IUPAC ambiguity codes, and a handful of methylation-
// sensitive enzymes (DpnI, MspJI, ...) prefix a base with a lowercase
// modifier (e.g. DpnI's "GmATC") that isn't a real sequence position, just
// an unverifiable-from-plain-sequence methylation requirement on the base
// that follows — stripped before matching, same as the rest of this file
// treats them.
const VECTOR_VIEWER_ENZYME_DEFS = [
  ["AatII","GACGTC"], ["AbaSI","hmCNNNNNNNNNNN"], ["Acc65I","GGTACC"], ["AccI","GTMKAC"], ["AciI","CCGC"],
  ["AclI","AACGTT"], ["AcuI","CTGAAGNNNNNNNNNNNNNNNN"], ["AfeI","AGCGCT"], ["AflII","CTTAAG"], ["AflIII","ACRYGT"],
  ["AgeI","ACCGGT"], ["AhdI","GACNNNNNGTC"], ["AleI","CACNNNNGTG"], ["AluI","AGCT"], ["AlwI","GGATCNNNNN"],
  ["AlwNI","CAGNNNCTG"], ["ApaI","GGGCCC"], ["ApaLI","GTGCAC"], ["ApeKI","GCWGC"], ["ApoI","RAATTY"],
  ["AscI","GGCGCGCC"], ["AseI","ATTAAT"], ["AsiSI","GCGATCGC"], ["AvaI","CYCGRG"], ["AvaII","GGWCC"],
  ["AvrII","CCTAGG"], ["BaeGI","GKGCMC"], ["BaeI","NNNNNNNNNNNNNNNACNNNNGTAYCNNNNNNNNNNNN"], ["BamHI","GGATCC"], ["BanI","GGYRCC"],
  ["BanII","GRGCYC"], ["BbsI","GAAGACNNNNNN"], ["BbvCI","CCTCAGC"], ["BbvI","GCAGCNNNNNNNNNNNN"], ["BccI","CCATCNNNNN"],
  ["BceAI","ACGGCNNNNNNNNNNNNNN"], ["BcgI","NNNNNNNNNNNNCGANNNNNNTGCNNNNNNNNNNNN"], ["BciVI","GTATCCNNNNNN"], ["BclI","TGATCA"], ["BcoDI","GTCTCNNNNN"],
  ["BfaI","CTAG"], ["BfuAI","ACCTGCNNNNNNNN"], ["BglI","GCCNNNNNGGC"], ["BglII","AGATCT"], ["BlpI","GCTNAGC"],
  ["BmgBI","CACGTC"], ["BmrI","ACTGGGNNNNN"], ["BmtI","GCTAGC"], ["BpmI","CTGGAGNNNNNNNNNNNNNNNN"], ["Bpu10I","CCTNAGC"],
  ["BpuEI","CTTGAGNNNNNNNNNNNNNNNN"], ["BsaAI","YACGTR"], ["BsaBI","GATNNNNATC"], ["BsaHI","GRCGYC"], ["BsaI","GGTCTCNNNNN"],
  ["BsaJI","CCNNGG"], ["BsaWI","WCCGGW"], ["BsaXI","NNNNNNNNNNNNACNNNNNCTCCNNNNNNNNNN"], ["BseRI","GAGGAGNNNNNNNNNN"], ["BseYI","CCCAGC"],
  ["BsgI","GTGCAGNNNNNNNNNNNNNNNN"], ["BsiEI","CGRYCG"], ["BsiHKAI","GWGCWC"], ["BsiWI","CGTACG"], ["BslI","CCNNNNNNNGG"],
  ["BsmAI","GTCTCNNNNN"], ["BsmBI","CGTCTCNNNNN"], ["BsmFI","GGGACNNNNNNNNNNNNNN"], ["BsmI","GAATGCN"], ["BsoBI","CYCGRG"],
  ["Bsp1286I","GDGCHC"], ["BspCNI","CTCAGNNNNNNNNN"], ["BspDI","ATCGAT"], ["BspEI","TCCGGA"], ["BspHI","TCATGA"],
  ["BspMI","ACCTGCNNNNNNNN"], ["BspQI","GCTCTTCNNNN"], ["BsrBI","CCGCTC"], ["BsrDI","GCAATGNN"], ["BsrFI","RCCGGY"],
  ["BsrGI","TGTACA"], ["BsrI","ACTGGN"], ["BssHII","GCGCGC"], ["BssSI","CACGAG"], ["BstAPI","GCANNNNNTGC"],
  ["BstBI","TTCGAA"], ["BstEII","GGTNACC"], ["BstNI","CCWGG"], ["BstUI","CGCG"], ["BstXI","CCANNNNNNTGG"],
  ["BstYI","RGATCY"], ["BstZ17I","GTATAC"], ["Bsu36I","CCTNAGG"], ["BtgI","CCRYGG"], ["BtgZI","GCGATGNNNNNNNNNNNNNN"],
  ["BtsCI","GGATGNN"], ["BtsI","GCAGTGNN"], ["BtsIMutI","CAGTGNN"], ["Cac8I","GCNNGC"], ["ClaI","ATCGAT"],
  ["CspCI","NNNNNNNNNNNNNCAANNNNNGTGGNNNNNNNNNNNN"], ["CviAII","CATG"], ["CviKI-1","RGCY"], ["CviQI","GTAC"], ["DdeI","CTNAG"],
  ["DpnI","GmATC"], ["DpnII","GATC"], ["DraI","TTTAAA"], ["DraIII","CACNNNGTG"], ["DrdI","GACNNNNNNGTC"],
  ["EaeI","YGGCCR"], ["EagI","CGGCCG"], ["EarI","CTCTTCNNNN"], ["EciI","GGCGGANNNNNNNNNNN"], ["Eco53kI","GAGCTC"],
  ["EcoNI","CCTNNNNNAGG"], ["EcoO109I","RGGNCCY"], ["EcoRI","GAATTC"], ["EcoRV","GATATC"], ["Esp3I","CGTCTCNNNNN"],
  ["FatI","CATG"], ["FauI","CCCGCNNNNNN"], ["Fnu4HI","GCNGC"], ["FokI","GGATGNNNNNNNNNNNNN"], ["FseI","GGCCGGCC"],
  ["FspEI","CmCNNNNNNNNNNNNNNNN"], ["FspI","TGCGCA"], ["HaeII","RGCGCY"], ["HaeIII","GGCC"], ["HgaI","GACGCNNNNNNNNNN"],
  ["HhaI","GCGC"], ["HincII","GTYRAC"], ["HindIII","AAGCTT"], ["HinfI","GANTC"], ["HinP1I","GCGC"],
  ["HpaI","GTTAAC"], ["HpaII","CCGG"], ["HphI","GGTGANNNNNNNN"], ["Hpy166II","GTNNAC"], ["Hpy188I","TCNGA"],
  ["Hpy188III","TCNNGA"], ["Hpy99I","CGWCG"], ["HpyAV","CCTTCNNNNNN"], ["HpyCH4III","ACNGT"], ["HpyCH4IV","ACGT"],
  ["HpyCH4V","TGCA"], ["I-CeuI","TAACTATAACGGTCCTAAGGTAGCGAA"], ["I-SceI","TAGGGATAACAGGGTAAT"], ["KasI","GGCGCC"], ["KpnI","GGTACC"],
  ["LpnPI","CmCDGNNNNNNNNNNNNNN"], ["MboI","GATC"], ["MboII","GAAGANNNNNNNN"], ["MfeI","CAATTG"], ["MluCI","AATT"],
  ["MluI","ACGCGT"], ["MlyI","GAGTCNNNNN"], ["MmeI","TCCRACNNNNNNNNNNNNNNNNNNNN"], ["MnlI","CCTCNNNNNNN"], ["MscI","TGGCCA"],
  ["MseI","TTAA"], ["MslI","CAYNNNNRTG"], ["MspA1I","CMGCKG"], ["MspI","CCGG"], ["MspJI","mCNNRNNNNNNNNNNNNN"],
  ["MwoI","GCNNNNNNNGC"], ["NaeI","GCCGGC"], ["NarI","GGCGCC"], ["NciI","CCSGG"], ["NcoI","CCATGG"],
  ["NdeI","CATATG"], ["NgoMIV","GCCGGC"], ["NheI","GCTAGC"], ["NlaIII","CATG"], ["NlaIV","GGNNCC"],
  ["NmeAIII","GCCGAGNNNNNNNNNNNNNNNNNNNN"], ["NotI","GCGGCCGC"], ["NruI","TCGCGA"], ["NsiI","ATGCAT"], ["NspI","RCATGY"],
  ["PacI","TTAATTAA"], ["PaeR7I","CTCGAG"], ["PciI","ACATGT"], ["PflFI","GACNNNGTC"], ["PflMI","CCANNNNNTGG"],
  ["PI-PspI","TGGCAAACAGCTATTATGGGTATTATGGGT"], ["PI-SceI","ATCTATGTCGGGTGCGGAGAAAGAGGTAATGAAATGG"], ["PleI","GAGTCNNNNN"], ["PluTI","GGCGCC"], ["PmeI","GTTTAAAC"],
  ["PmlI","CACGTG"], ["PpuMI","RGGWCCY"], ["PshAI","GACNNNNGTC"], ["PsiI","TTATAA"], ["PspGI","CCWGG"],
  ["PspOMI","GGGCCC"], ["PspXI","VCTCGAGB"], ["PstI","CTGCAG"], ["PvuI","CGATCG"], ["PvuII","CAGCTG"],
  ["RsaI","GTAC"], ["RsrII","CGGWCCG"], ["SacI","GAGCTC"], ["SacII","CCGCGG"], ["SalI","GTCGAC"],
  ["SapI","GCTCTTCNNNN"], ["Sau3AI","GATC"], ["Sau96I","GGNCC"], ["SbfI","CCTGCAGG"], ["ScaI","AGTACT"],
  ["ScrFI","CCNGG"], ["SexAI","ACCWGGT"], ["SfaNI","GCATCNNNNNNNNN"], ["SfcI","CTRYAG"], ["SfiI","GGCCNNNNNGGCC"],
  ["SfoI","GGCGCC"], ["SgrAI","CRCCGGYG"], ["SmaI","CCCGGG"], ["SmlI","CTYRAG"], ["SnaBI","TACGTA"],
  ["SpeI","ACTAGT"], ["SphI","GCATGC"], ["SrfI","GCCCGGGC"], ["SspI","AATATT"], ["StuI","AGGCCT"],
  ["StyD4I","CCNGG"], ["StyI","CCWWGG"], ["SwaI","ATTTAAAT"], ["TaqI","TCGA"], ["TfiI","GAWTC"],
  ["TseI","GCWGC"], ["Tsp45I","GTSAC"], ["TspMI","CCCGGG"], ["TspRI","NNCASTGNN"], ["Tth111I","GACNNNGTC"],
  ["XbaI","TCTAGA"], ["XcmI","CCANNNNNNNNNTGG"], ["XhoI","CTCGAG"], ["XmaI","CCCGGG"], ["XmnI","GAANNNNTTC"],
  ["ZraI","GACGTC"],
];

const IUPAC_REGEX_CLASS = {
  A: "A", C: "C", G: "G", T: "T",
  R: "[AG]", Y: "[CT]", S: "[GC]", W: "[AT]", K: "[GT]", M: "[AC]",
  B: "[CGT]", D: "[AGT]", H: "[ACT]", V: "[ACG]", N: "[ACGT]",
};
const IUPAC_COMPLEMENT = {
  A: "T", T: "A", C: "G", G: "C",
  R: "Y", Y: "R", S: "S", W: "W", K: "M", M: "K",
  B: "V", V: "B", D: "H", H: "D", N: "N",
};

function iupacToRegexSource(rseq) {
  return rseq.replace(/[a-z]/g, "").toUpperCase().split("").map((c) => IUPAC_REGEX_CLASS[c] || "N").join("");
}

function iupacRevComp(rseq) {
  return rseq.replace(/[a-z]/g, "").toUpperCase().split("").reverse()
    .map((c) => IUPAC_COMPLEMENT[c] || "N").join("");
}

// Counts DISTINCT cut positions for one enzyme's recognition site, treating
// the sequence as linear and searching both strands (a non-palindromic site
// can occur on either one; a Set of match-start positions naturally avoids
// double-counting a palindromic site found by both searches at the same spot).
function countEnzymeSites(seqUpper, rseq) {
  const positions = new Set();
  for (const pattern of [iupacToRegexSource(rseq), iupacToRegexSource(iupacRevComp(rseq))]) {
    const re = new RegExp(pattern, "g");
    let m;
    while ((m = re.exec(seqUpper))) {
      positions.add(m.index);
      if (re.lastIndex === m.index) re.lastIndex += 1;
    }
  }
  return positions.size;
}

// Pulls the bare A/C/G/T sequence out of a GenBank or FASTA file's text —
// seqviz parses these internally but doesn't expose the result back to the
// caller, so this app computes cut-site filtering independently.
function extractBareSequence(text) {
  const originIdx = text.search(/^ORIGIN/m);
  if (originIdx !== -1) {
    let body = text.slice(originIdx);
    const endIdx = body.indexOf("//");
    if (endIdx !== -1) body = body.slice(0, endIdx);
    return body.replace(/^ORIGIN.*$/m, "").replace(/[^A-Za-z]/g, "").toUpperCase();
  }
  return text.split("\n").filter((line) => !line.startsWith(">")).join("")
    .replace(/[^A-Za-z]/g, "").toUpperCase();
}

// Parses a GenBank file's own FEATURES table into raw {type, locationRaw,
// qualifierLines} blocks — plain regex/line parsing rather than a full
// GenBank grammar, since every consumer here only needs name + location +
// a couple of qualifiers. Shared by extractPrimerFeatures (Primers tab) and
// featuresToSeqvizAnnotations (re-showing a file's own features when
// seqviz's `annotations` prop is used, since that prop replaces rather than
// merges with whatever a `file` prop would have parsed on its own).
function parseGenbankFeatureBlocks(genbankText) {
  const featStart = genbankText.search(/^FEATURES/m);
  if (featStart === -1) return [];
  const originStart = genbankText.search(/^ORIGIN/m);
  const block = genbankText.slice(featStart, originStart !== -1 ? originStart : undefined);
  const lines = block.split("\n").slice(1);

  const features = [];
  let current = null;
  for (const line of lines) {
    if (/^ {5}\S/.test(line)) {
      if (current) features.push(current);
      const m = line.match(/^ {5}(\S+)\s+(.+)$/);
      current = m ? { type: m[1], locationRaw: m[2].trim(), qualifierLines: [] } : null;
    } else if (current && /^ {21}/.test(line)) {
      const trimmed = line.trim();
      if (trimmed.startsWith("/")) {
        current.qualifierLines.push(trimmed);
      } else if (current.qualifierLines.length) {
        current.qualifierLines[current.qualifierLines.length - 1] += " " + trimmed;
      } else {
        current.locationRaw += trimmed;
      }
    }
  }
  if (current) features.push(current);
  return features;
}

function parseGenbankQualifiers(feature) {
  const qualifiers = {};
  for (const qLine of feature.qualifierLines) {
    const m = qLine.match(/^\/(\w+)=(?:"([\s\S]*)"|(.+))$/);
    if (m) qualifiers[m[1]] = (m[2] !== undefined ? m[2] : m[3]).trim();
  }
  return qualifiers;
}

function parseGenbankLocation(locationRaw) {
  const reverse = /complement/.test(locationRaw);
  const nums = [...locationRaw.matchAll(/(\d+)\.\.>?(\d+)/g)].map((mm) => [Number(mm[1]), Number(mm[2])]);
  const start = nums.length ? Math.min(...nums.map((n) => n[0])) : null;
  const end = nums.length ? Math.max(...nums.map((n) => n[1])) : null;
  return { start, end, reverse };
}

// Scans a GenBank file's own FEATURES table for primer_bind entries. Handles
// both this app's own donor-construct exports (sequence/Tm baked into the
// /note qualifier as plain text) and a real SnapGene-exported file (name
// only in /label, sequence derived from the primer's own location).
function extractPrimerFeatures(genbankText, bareSeq) {
  return parseGenbankFeatureBlocks(genbankText)
    .filter((f) => /primer/i.test(f.type))
    .map((f) => {
      const qualifiers = parseGenbankQualifiers(f);
      const { start, end, reverse } = parseGenbankLocation(f.locationRaw);

      const note = qualifiers.note || "";
      const seqMatch = note.match(/sequence:\s*([ACGTUacgtu]+)/i);
      const tmMatch = note.match(/Tm:\s*([\d.]+)/i);
      let sequence = seqMatch ? seqMatch[1].toUpperCase() : null;
      if (!sequence && start != null && end != null && bareSeq) {
        const raw = bareSeq.slice(start - 1, end);
        sequence = reverse ? iupacRevComp(raw) : raw;
      }

      return {
        name: qualifiers.label || note || f.type,
        sequence: sequence || "(unknown)",
        start, end,
        strand: reverse ? -1 : 1,
        tm: tmMatch ? tmMatch[1] : null,
      };
    });
}

// seqviz's `annotations` prop is the only way to overlay ad-hoc regions on
// top of a `seq`-only render, but (verified) it doesn't merge with whatever
// a `file` prop's own FEATURES table would have contributed — passing
// `annotations` alongside `file` silently drops them, and switching to
// `seq` instead loses the file's own native features. This recovers those
// natively-parsed features as seqviz Annotation objects so they can be
// merged back in alongside custom ones instead of just disappearing.
function featuresToSeqvizAnnotations(genbankText) {
  return parseGenbankFeatureBlocks(genbankText)
    .map((f) => {
      const qualifiers = parseGenbankQualifiers(f);
      const { start, end, reverse } = parseGenbankLocation(f.locationRaw);
      if (start == null || end == null || f.type === "source") return null;
      const name = qualifiers.label || (qualifiers.note || "").split(";")[0].trim() || f.type;
      return { start: start - 1, end, name, direction: reverse ? -1 : 1 };
    })
    .filter(Boolean);
}

function renderVectorPrimersPanel() {
  el("vectorViewerRoot").classList.add("hidden");
  const panel = el("vectorPrimersPanel");
  panel.classList.remove("hidden");
  if (!vectorViewerLastFile) {
    panel.innerHTML = "";
    return;
  }
  const primers = extractPrimerFeatures(vectorViewerLastFile, vectorViewerSequence);
  if (!primers.length) {
    panel.innerHTML = `<p class="small-note">No primers annotated in this file.</p>`;
    return;
  }
  panel.innerHTML = `
    <table class="vector-primers-table">
      <thead><tr><th>Name</th><th>Sequence</th><th>Length</th><th>Position</th><th>Strand</th><th>Tm</th></tr></thead>
      <tbody>
        ${primers.map((p) => `
          <tr>
            <td>${p.name}</td>
            <td class="mono">${p.sequence}</td>
            <td>${p.sequence === "(unknown)" ? "—" : p.sequence.length}</td>
            <td>${p.start != null ? `${p.start}-${p.end}` : "—"}</td>
            <td>${p.strand === -1 ? "reverse" : "forward"}</td>
            <td>${p.tm != null ? p.tm + "°C" : "—"}</td>
          </tr>
        `).join("")}
      </tbody>
    </table>
  `;
}

let vectorViewerSequence = "";
let vectorViewerCutCounts = null; // Map<name, count>, computed lazily per loaded sequence

function getVectorViewerCutCounts() {
  if (!vectorViewerCutCounts) {
    vectorViewerCutCounts = new Map();
    for (const [name, rseq] of VECTOR_VIEWER_ENZYME_DEFS) {
      vectorViewerCutCounts.set(name, countEnzymeSites(vectorViewerSequence, rseq));
    }
  }
  return vectorViewerCutCounts;
}

function enzymeRecognitionLength(rseq) {
  return rseq.replace(/[a-z]/g, "").length;
}

// Builds the enzyme name list to actually pass to seqviz, per the current
// filter mode (mirrors SnapGene's Unique/6+Cutter presets, computed from
// the currently-loaded sequence — plus a fully custom picker). Off by
// default (the toggle) so a large uploaded file never pays for the
// 241-enzyme scan (and seqviz's own cut-site rendering) unless asked for.
function currentVectorEnzymeSelection() {
  if (!el("vectorEnzymesToggle").checked) return [];
  const mode = el("vectorEnzymeFilterMode").value;
  if (mode === "custom") {
    return [...el("vectorEnzymeChooser").querySelectorAll("input[type=checkbox]:checked")]
      .map((cb) => cb.value);
  }
  if (mode === "all") {
    return VECTOR_VIEWER_ENZYME_DEFS.map(([name]) => name);
  }
  const counts = getVectorViewerCutCounts();
  return VECTOR_VIEWER_ENZYME_DEFS
    .filter(([name, rseq]) => {
      const unique = counts.get(name) === 1;
      const sixPlus = enzymeRecognitionLength(rseq) >= 6;
      if (mode === "unique") return unique;
      if (mode === "sixplus") return sixPlus;
      if (mode === "unique-sixplus") return unique && sixPlus;
      return true;
    })
    .map(([name]) => name);
}

function populateVectorEnzymeChooser() {
  const container = el("vectorEnzymeChooser");
  if (container.childElementCount) return;
  container.innerHTML = VECTOR_VIEWER_ENZYME_DEFS.map(([name]) =>
    `<label class="enzyme-chooser-item"><input type="checkbox" value="${name}">${name}</label>`
  ).join("");
}

function rerenderVectorEnzymes() {
  // seqviz's setState() on an existing instance reliably breaks the render
  // (verified: throws a React "maximum update depth" error and blanks the
  // panel) — recreating the Viewer from scratch with the same file/name is
  // the reliable way to change which enzymes are shown.
  if (!vectorViewerLastFile) return;
  renderVectorInPanel(vectorViewerLastFile, vectorViewerLastName);
}

el("vectorEnzymesToggle").addEventListener("change", () => {
  el("vectorEnzymeControls").classList.toggle("hidden", !el("vectorEnzymesToggle").checked);
  rerenderVectorEnzymes();
});

el("vectorEnzymeFilterMode").addEventListener("change", () => {
  const isCustom = el("vectorEnzymeFilterMode").value === "custom";
  el("vectorEnzymeChooser").classList.toggle("hidden", !isCustom);
  el("vectorEnzymeChooserControls").classList.toggle("hidden", !isCustom);
  if (isCustom) populateVectorEnzymeChooser();
  rerenderVectorEnzymes();
});

el("vectorEnzymeChooser").addEventListener("change", (e) => {
  if (e.target.matches("input[type=checkbox]")) rerenderVectorEnzymes();
});

el("btnVectorEnzymeSelectAll").addEventListener("click", () => {
  el("vectorEnzymeChooser").querySelectorAll("input[type=checkbox]").forEach((cb) => { cb.checked = true; });
  rerenderVectorEnzymes();
});
el("btnVectorEnzymeClearAll").addEventListener("click", () => {
  el("vectorEnzymeChooser").querySelectorAll("input[type=checkbox]").forEach((cb) => { cb.checked = false; });
  rerenderVectorEnzymes();
});

let vectorViewerLastFile = null;
let vectorViewerLastName = null;

el("btnDownloadVectorFile").addEventListener("click", () => {
  if (!vectorViewerLastFile) return;
  let filename = el("vectorDownloadFilename").value.trim() || vectorViewerLastName || "sequence";
  if (!/\.[A-Za-z0-9]+$/.test(filename)) {
    filename += `.${guessVectorFileExtension(vectorViewerLastFile)}`;
  }
  const blob = new Blob([vectorViewerLastFile], { type: "text/plain" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
});

// SnapGene shows the plasmid map and the sequence view as separate tabs
// rather than side-by-side (seqviz's default "both" crams both into a
// narrow panel) — mirror that with a Map/Sequence toggle driving seqviz's
// own "circular"/"linear" viewer prop.
let vectorViewerMode = "circular";

// Above this many bp, Sequence view stops handing seqviz the whole
// sequence (rendering every base as text across a whole chromosome is what
// actually freezes the tab, independent of the enzyme-scan toggle) and
// instead renders a small scrollable window at a time. Circular Map view is
// unaffected — it only draws a ring + proportional feature arcs, cheap
// regardless of length.
const VECTOR_LARGE_SEQ_THRESHOLD = 50000;
const VECTOR_WINDOW_SIZE = 4000;
let vectorWindowStart = 0; // 0-based, only meaningful once windowed mode kicks in

function vectorIsWindowed() {
  return vectorViewerMode === "linear" && vectorViewerSequence.length > VECTOR_LARGE_SEQ_THRESHOLD;
}

// Whatever the currently-loaded file's own LOCUS line says — kept in sync
// by renderVectorInPanel whenever a new file loads (see detectFileTopology
// there).
let vectorViewerTopology = "circular";

// True only when the currently-loaded file is the Homology Arm's own
// donor-construct Plug push (identified by its hardcoded "Donor_Construct"
// name) — the one specific case the schematic linear map exists for. Every
// other file keeps the normal circular Map view regardless of its own real
// topology, same as before that feature existed.
let vectorViewerIsDonorConstruct = false;

document.querySelectorAll(".vector-view-toggle-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (btn.classList.contains("active")) return;
    document.querySelectorAll(".vector-view-toggle-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    vectorViewerMode = btn.dataset.viewmode;
    rerenderVectorEnzymes();
  });
});

// ---- Watch-tick sound effect while rotating the circular plasmid map.
// seqviz doesn't expose a rotation event (only onSelection, which fires
// after a drag/click completes, not during it), so this listens for the
// same raw drag/scroll interactions the circular view already responds to
// (rotateOnScroll is on by default) directly on the pane itself — a stable
// element that survives every re-render, unlike #vectorViewerRoot's own
// contents, which get wiped on every render.
let vectorTickAudioCtx = null;
function playWatchTick() {
  try {
    vectorTickAudioCtx = vectorTickAudioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const ctx = vectorTickAudioCtx;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "square";
    osc.frequency.value = 3000;
    gain.gain.setValueAtTime(0.07, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.03);
    osc.connect(gain).connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.03);
  } catch (e) {
    // Web Audio unavailable — silently skip, this is a cosmetic touch only.
  }
}

let vectorTickLastAt = 0;
function maybeVectorTick() {
  const now = performance.now();
  if (now - vectorTickLastAt < 60) return; // throttled so a fast drag/scroll doesn't machine-gun ticks
  vectorTickLastAt = now;
  playWatchTick();
}

const vectorViewerPane = document.querySelector(".vector-viewer-pane");
vectorViewerPane.addEventListener("wheel", (e) => {
  if (vectorViewerMode === "circular" && e.target.closest("#vectorViewerRoot")) maybeVectorTick();
}, { passive: true });

let vectorTickDragging = false;
let vectorTickDragLastX = 0;
let vectorTickDragAccumPx = 0;
vectorViewerPane.addEventListener("mousedown", (e) => {
  if (vectorViewerMode !== "circular" || !e.target.closest("#vectorViewerRoot")) return;
  vectorTickDragging = true;
  vectorTickDragLastX = e.clientX;
  vectorTickDragAccumPx = 0;
});
window.addEventListener("mousemove", (e) => {
  if (!vectorTickDragging) return;
  vectorTickDragAccumPx += Math.abs(e.clientX - vectorTickDragLastX);
  vectorTickDragLastX = e.clientX;
  if (vectorTickDragAccumPx > 12) { // ~12px of drag per tick, like turning a watch crown
    vectorTickDragAccumPx = 0;
    maybeVectorTick();
  }
});
window.addEventListener("mouseup", () => { vectorTickDragging = false; });

// Last-searched query — kept so a filter/mode change (which re-renders from
// scratch) doesn't silently drop an active search highlight.
let vectorSearchQuery = "";

// Ad-hoc {start, end, name, direction} annotations laid on top of whatever
// file is currently loaded (see btnAnnotateLoadedFile below) — cleared
// whenever a genuinely new file loads, since they're only meaningful
// against the sequence they were located in.
let vectorCustomAnnotations = [];

// The most recent successful search's match — {start, end, direction}, both
// 0-based/half-open in vectorViewerSequence's own (unwindowed) coordinates —
// feeds the Copy Top/Bottom Strand buttons and Annotate, both of which act
// on "whatever you just found" rather than needing real click-drag text
// selection over seqviz's own rendering (which it doesn't expose an API for).
let vectorLastSearchMatch = null;

function plainComplement(rseq) {
  return (rseq || "").replace(/[a-z]/g, "").toUpperCase().split("").map((c) => IUPAC_COMPLEMENT[c] || "N").join("");
}

// Vector Viewer's "Template / My File / Search / Annotate" source tabs — same
// generic active-button / hidden-panel pattern as the phase tabs elsewhere.
// Annotate starts disabled (see the HTML's `disabled` attribute) until a file
// is actually loaded into the viewer — enabled from renderVectorInPanel.
document.querySelectorAll(".vector-source-tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (btn.classList.contains("active") || btn.disabled) return;
    document.querySelectorAll(".vector-source-tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const tab = btn.dataset.sourcetab;
    document.querySelectorAll(".vector-source-tab-panel").forEach((p) => {
      p.classList.toggle("hidden", p.dataset.sourcepanel !== tab);
    });
  });
});

// SnapGene-compatible Tm estimate for the match-info readout: SantaLucia
// (1998) nearest-neighbor thermodynamics + Owczarzy (2004) monovalent-salt
// correction, fixed at SnapGene's own documented assumptions — 50 mM Na+,
// 0.25 uM oligo — https://support.snapgene.com/hc/en-us/articles/10242720294036
// NOT the same calculation as the polymerase-aware Tm Calculator (Step 7),
// which is NEB-buffer-specific and needs a real backend round-trip; this
// just needs to be instant and to match what a SnapGene file shows.
const NN_PARAMS = {
  AA: [-7.9, -22.2], TT: [-7.9, -22.2],
  AT: [-7.2, -20.4], TA: [-7.2, -21.3],
  CA: [-8.5, -22.7], TG: [-8.5, -22.7],
  GT: [-8.4, -22.4], AC: [-8.4, -22.4],
  CT: [-7.8, -21.0], AG: [-7.8, -21.0],
  GA: [-8.2, -22.2], TC: [-8.2, -22.2],
  CG: [-10.6, -27.2], GC: [-9.8, -24.4],
  GG: [-8.0, -19.9], CC: [-8.0, -19.9],
};
const NN_TERMINAL = { A: [2.3, 4.1], T: [2.3, 4.1], G: [0.1, -2.8], C: [0.1, -2.8] };
const NN_R = 1.987; // gas constant, cal/(mol*K)
const SNAPGENE_SALT_MM = 50; // Na+, mM
const SNAPGENE_OLIGO_NM = 250; // 0.25 uM, per-strand PCR primer default

function quickTm(seq) {
  const bases = (seq || "").toUpperCase().replace(/[^ACGT]/g, "");
  const n = bases.length;
  if (n < 2) return null; // needs at least one nearest-neighbor step

  let dH = 0, dS = 0;
  for (let i = 0; i < n - 1; i++) {
    const [h, s] = NN_PARAMS[bases.slice(i, i + 2)];
    dH += h;
    dS += s;
  }
  dH += NN_TERMINAL[bases[0]][0] + NN_TERMINAL[bases[n - 1]][0];
  dS += NN_TERMINAL[bases[0]][1] + NN_TERMINAL[bases[n - 1]][1];

  const concM = SNAPGENE_OLIGO_NM * 1e-9;
  const tmRaw = (dH * 1000) / (dS + NN_R * Math.log(concM)) - 273.15;

  const fgc = (bases.match(/[GC]/g) || []).length / n;
  const saltM = SNAPGENE_SALT_MM / 1000;
  const lnS = Math.log(saltM);
  const corr = (4.29e-5 * fgc - 3.95e-5) * lnS + 9.4e-6 * lnS * lnS;
  return 1 / (1 / (tmRaw + 273.15) + corr) - 273.15;
}

function showVectorMatchActions(query, absStart, absEnd, direction) {
  vectorLastSearchMatch = { query, start: absStart, end: absEnd, direction };
  const tm = quickTm(query);
  const gc = gcPercent(query);
  el("vectorMatchInfo").textContent =
    `${(absStart + 1).toLocaleString()} .. ${absEnd.toLocaleString()}  =  ${query.length} bp` +
    (gc != null ? `   GC = ${gc.toFixed(0)}%` : "") +
    (tm != null ? `   Tm = ${tm.toFixed(0)}°C` : "");
  // Prefills the Annotate tab's own sequence box with whatever was just
  // found/selected — so switching to Annotate after a Search or drag-select
  // already has it filled in, without forcing that as the only way in (you
  // can still just paste straight into that box instead).
  el("vectorAnnotateSeq").value = query.toUpperCase();
  el("vectorAnnotateName").value = "";
  el("vectorAnnotateStatus").classList.add("hidden");
  show("vectorMatchActions");
}

// The classed element sits a variable number of ancestors above the actual
// text node depending on render path (a plain tspan vs. an extra nested
// tspan wrapper for windowed/large files) — walk up to whichever ancestor
// actually carries the strand class instead of assuming a fixed depth.
function vectorStrandClassOf(node, root) {
  let cur = node.nodeType === 3 ? node.parentElement : node;
  while (cur && cur !== root) {
    const c = cur.getAttribute && cur.getAttribute("class");
    if (c === "la-vz-seq" || c === "la-vz-comp-seq") return c;
    cur = cur.parentElement;
  }
  return null;
}

// All rendered single-base glyph text nodes for one strand, in document
// (left-to-right, top-to-bottom) order — the Nth entry is column N of that
// strand within whatever's currently rendered (a window, for large files).
function vectorCollectStrandNodes(root, strandClass) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes = [];
  let node;
  while ((node = walker.nextNode())) {
    if (!/^[A-Za-z]$/.test(node.textContent)) continue;
    if (vectorStrandClassOf(node, root) !== strandClass) continue;
    nodes.push(node);
  }
  return nodes;
}

// Draws a highlight over the given strand's glyphs at [relStart, relStart +
// relLength) — used to also light up the OTHER strand's matching span when
// you drag-select on just one of them, like SnapGene's double-stranded
// selection. Fixed-position overlay divs (not a real text selection), since
// SVG <tspan>/<text> have no background box to color directly.
let vectorDualStrandOverlays = [];
function clearVectorDualStrandOverlay() {
  vectorDualStrandOverlays.forEach((d) => d.remove());
  vectorDualStrandOverlays = [];
}
function renderVectorDualStrandOverlay(root, strandClass, relStart, relLength) {
  const nodes = vectorCollectStrandNodes(root, strandClass);
  const slice = nodes.slice(Math.max(0, relStart), relStart + relLength);
  if (!slice.length) return;
  let runStart = 0;
  for (let i = 1; i <= slice.length; i++) {
    const atEnd = i === slice.length;
    const sameRow = !atEnd &&
      slice[i].parentElement.getBoundingClientRect().top === slice[runStart].parentElement.getBoundingClientRect().top;
    if (!sameRow) {
      const firstRect = slice[runStart].parentElement.getBoundingClientRect();
      const lastRect = slice[i - 1].parentElement.getBoundingClientRect();
      const div = document.createElement("div");
      div.className = "vector-dual-strand-highlight";
      div.style.left = `${firstRect.left}px`;
      div.style.top = `${firstRect.top}px`;
      div.style.width = `${lastRect.right - firstRect.left}px`;
      div.style.height = `${firstRect.height}px`;
      document.body.appendChild(div);
      vectorDualStrandOverlays.push(div);
      runStart = i;
    }
  }
}

// A plain mouse selection of sequence text in the Sequence view triggers the
// same match-actions panel Search does — lets the user drag-select a span
// directly (like SnapGene) instead of having to type/paste it into Search
// first. Attached once to the (stable) root element rather than re-wired on
// every re-render, since seqviz replaces vectorViewerRoot's children (not
// the element itself) on each render.
el("vectorViewerRoot").addEventListener("mouseup", () => {
  if (vectorViewerMode !== "linear") return;
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) { clearVectorDualStrandOverlay(); return; }
  const root = el("vectorViewerRoot");
  if (!root.contains(sel.anchorNode)) return;
  const cleaned = sel.toString().replace(/\s+/g, "").toUpperCase();
  if (!cleaned || !/^[ACGTUNRYSWKMBDHV]+$/.test(cleaned)) return;

  // Map the selection back to a position by locating rendered glyph nodes —
  // NOT by searching vectorViewerSequence for the selected text, which would
  // resolve every drag over a repetitive motif to its FIRST occurrence
  // anywhere in the file, "sticking" the reported position regardless of
  // where you actually dragged.
  const range = sel.getRangeAt(0);
  const isComp = vectorStrandClassOf(range.startContainer, root) === "la-vz-comp-seq";
  const strandClass = isComp ? "la-vz-comp-seq" : "la-vz-seq";

  // Snap to the nearest glyph at-or-after the selection start, via the
  // Range's own comparePoint(), instead of requiring the start container to
  // be exactly one specific text node: a drag that starts/ends in the gap
  // between the tightly-packed top/bottom rows (or lands on a node/element
  // boundary the browser resolves slightly differently) still has a well
  // defined nearest base, so it registers instead of silently doing nothing.
  const strandNodes = vectorCollectStrandNodes(root, strandClass);
  const domIdx = strandNodes.findIndex((n) => range.comparePoint(n, 0) >= 0);
  if (domIdx === -1) { clearVectorDualStrandOverlay(); return; } // selection start is after every rendered glyph of this strand

  const windowed = !el("vectorWindowNav").classList.contains("hidden");
  const idx = (windowed ? vectorWindowStart : 0) + domIdx;
  // showVectorMatchActions always stores the actual TOP-STRAND sequence at
  // this span as `query` (Copy Top Strand / Copy Bottom buttons both assume
  // that) — a bottom-row drag reads its own letters directly under the top
  // strand, same left-to-right order (just the plain complement, not
  // reversed), so convert back to the top strand's own letters here rather
  // than storing the bottom row's letters as if they were the top strand.
  const topStrandSeq = isComp ? plainComplement(cleaned) : cleaned;
  showVectorMatchActions(topStrandSeq, idx, idx + cleaned.length, isComp ? -1 : 1);

  // Both strands get the same overlay now — native text selection renders
  // invisible (see style.css), so the dragged strand needs its own overlay
  // too, not just the mirrored one on the opposite strand.
  clearVectorDualStrandOverlay();
  renderVectorDualStrandOverlay(root, strandClass, domIdx, cleaned.length);
  const oppositeStrandClass = isComp ? "la-vz-seq" : "la-vz-comp-seq";
  renderVectorDualStrandOverlay(root, oppositeStrandClass, domIdx, cleaned.length);
});

function hideVectorMatchActions() {
  vectorLastSearchMatch = null;
  hide("vectorMatchActions");
  clearVectorDualStrandOverlay();
}

function showVectorAnnotateStatus(message, kind = "info") {
  const box = el("vectorAnnotateStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

// ---- Baking a real GenBank feature into the currently-loaded file's own
// text, so Annotate's result is present when the file is downloaded — not
// just a seqviz overlay (see vectorCustomAnnotations above, which is visual
// only and never touches the underlying file text).
function formatGenbankSequenceBlock(seq) {
  const lines = [];
  for (let i = 0; i < seq.length; i += 60) {
    const chunk = seq.slice(i, i + 60).toLowerCase();
    const groups = (chunk.match(/.{1,10}/g) || []).join(" ");
    lines.push(`${String(i + 1).padStart(9)} ${groups}`);
  }
  return lines.join("\n");
}

function buildMinimalGenbankWrapper(seq, name) {
  const locusName = (name || "Sequence").replace(/[^A-Za-z0-9_.-]/g, "_").slice(0, 16) || "Sequence";
  return `LOCUS       ${locusName}      ${seq.length} bp    DNA     linear   SYN 01-JAN-2026
DEFINITION  .
ACCESSION   .
VERSION     .
KEYWORDS    .
SOURCE      .
FEATURES             Location/Qualifiers
ORIGIN
${formatGenbankSequenceBlock(seq)}
//
`;
}

function buildGenbankFeatureBlock(start, end, name, direction) {
  const loc = direction === -1 ? `complement(${start + 1}..${end})` : `${start + 1}..${end}`;
  const safeName = (name || "annotation").replace(/"/g, "'");
  return `     misc_feature    ${loc}\n                     /label="${safeName}"\n`;
}

// Inserts right after the FEATURES header line — wraps into a minimal
// GenBank record first if the loaded file is plain FASTA (no FEATURES table
// to insert into at all).
function insertGenbankFeature(fileText, { start, end, name, direction }) {
  let text = fileText;
  if (!/^FEATURES/m.test(text)) {
    text = buildMinimalGenbankWrapper(vectorViewerSequence, vectorViewerLastName);
  }
  const featureBlock = buildGenbankFeatureBlock(start, end, name, direction);
  return text.replace(/^(FEATURES.*\r?\n)/m, `$1${featureBlock}`);
}

// Clears any active search/jump/annotation state — called whenever a
// genuinely new sequence is about to be loaded, so stale state from
// whatever was in the viewer before doesn't silently carry over.
function resetVectorSearchState() {
  vectorSearchQuery = "";
  vectorCustomAnnotations = [];
  el("vectorSearchQuery").value = "";
  el("vectorSearchStatus").classList.add("hidden");
  el("vectorAnnotateSeq").value = "";
  el("vectorAnnotateName").value = "";
  el("vectorAnnotateStatus").classList.add("hidden");
  hideVectorMatchActions();
}

// seqviz already highlights a search match on its own (verified — a clean
// yellow highlight, no extra work needed) but never scrolls the linear view
// there itself, so a match outside the current scroll position is easy to
// miss. seqviz's own React "selection" prop doesn't move the scroll
// position either (confirmed), and it renders every seqblock up front
// rather than virtualizing them, so a plain proportional scrollTop — the
// match's own position as a fraction of the full sequence length — lands
// in the right seqblock every time without needing seqviz's own coordinate
// math. Circular view shows the whole plasmid at once, so there's nothing
// to scroll there.
function scrollVectorViewerToPosition(pos, seqLen, attempt = 0) {
  const scroller = el("vectorViewerRoot").querySelector(".la-vz-linear-scroller");
  if (!scroller || !seqLen) return;
  const heightBefore = scroller.scrollHeight;
  const frac = pos / seqLen;
  scroller.scrollTop = Math.max(0, frac * (scroller.scrollHeight - scroller.clientHeight));
  // With every restriction enzyme shown, the cut-site annotation rows keep
  // growing the scroller's own height for a while after mount (verified —
  // scrollHeight still changing well after the first paint), which
  // invalidates a scrollTop set too early. Re-applies while the height is
  // still moving, up to ~1s, then leaves it alone once it settles.
  if (attempt < 6) {
    setTimeout(() => {
      if (scroller.scrollHeight !== heightBefore) scrollVectorViewerToPosition(pos, seqLen, attempt + 1);
    }, 150);
  }
}

function showVectorSearchStatus(message, kind = "info") {
  const box = el("vectorSearchStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

function guessVectorFileExtension(text) {
  return (text || "").trimStart().startsWith(">") ? "fasta" : "gb";
}

// The "Map" tab always draws a closed ring regardless of what the loaded
// molecule actually is — fine for a real plasmid, misleading for a linear
// fragment (a donor construct with no vector backbone, a plain chromosome
// record, a FASTA paste). Reads the file's own LOCUS line rather than
// guessing from content, same source SnapGene/NCBI themselves use to mark
// a record linear or circular.
function detectFileTopology(text) {
  if (!text || text.trimStart().startsWith(">")) return "linear"; // FASTA carries no topology of its own
  const m = text.match(/^LOCUS\s+.*$/m);
  return m && /\blinear\b/i.test(m[0]) ? "linear" : "circular";
}

// "Nice" tick spacing (1/2/5 x 10^n) targeting roughly `targetCount` ticks
// across the whole ruler — same convention any axis/ruler uses so the
// numbers round cleanly instead of landing on arbitrary values.
function _niceTickInterval(range, targetCount) {
  const raw = range / targetCount || 1;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const norm = raw / mag;
  const mult = norm < 1.5 ? 1 : norm < 3.5 ? 2 : norm < 7.5 ? 5 : 10;
  return Math.max(1, mult * mag);
}

// A compact, to-scale schematic for a genuinely linear molecule — a single
// ruler line spanning the whole sequence with position ticks, plus each of
// the file's own named FEATURES as a small tick + label off the line
// (staggered into rows so nearby labels don't overlap). Deliberately shows
// no individual bases — at this zoom level (the whole molecule, however
// large) there's no room to render them meaningfully, same reason a real
// genome browser's overview track drops to just tick marks. Built by hand
// (not seqviz) since seqviz has no "circular ring, but for a linear thing"
// equivalent — its own linear mode is the base-by-base Sequence view.
function renderVectorLinearSchematicMap() {
  const root = el("vectorViewerRoot");
  const len = vectorViewerSequence.length;
  const width = Math.max(900, root.clientWidth || 900);
  const marginX = 60;
  const lineY = 70;
  const scaleX = (pos) => marginX + (pos / len) * (width - marginX * 2);

  // A real annotated chromosome can carry thousands of gene/mRNA/CDS
  // features — drawing a leader line + label for every one of them just
  // collapses into a solid unreadable black mass at this scale. Capped to
  // the largest (most substantial) features instead of an arbitrary
  // first-N, then put back in position order for the ruler.
  const MAX_SCHEMATIC_FEATURES = 30;
  let features = (featuresToSeqvizAnnotations(vectorViewerLastFile) || [])
    .filter((f) => f.name)
    .sort((a, b) => a.start - b.start);
  const totalFeatureCount = features.length;
  const wasTruncated = features.length > MAX_SCHEMATIC_FEATURES;
  if (wasTruncated) {
    features = features
      .slice()
      .sort((a, b) => (b.end - b.start) - (a.end - a.start))
      .slice(0, MAX_SCHEMATIC_FEATURES)
      .sort((a, b) => a.start - b.start);
  }

  // Assign each feature a row (0, 1, 2...) so its label never overlaps the
  // previous one already placed in that row — packed by each label's own
  // (estimated) rendered width, not a flat pixel gap, since labels here
  // range from a couple of characters to a long sentence.
  const rows = []; // rows[n] = rightmost x already claimed in that row
  const featureRows = features.map((f) => {
    const x = scaleX(f.start);
    const halfWidth = (String(f.name).length * 6.2) / 2 + 8;
    let row = 0;
    while (rows[row] !== undefined && x - halfWidth < rows[row]) row++;
    rows[row] = x + halfWidth;
    return { ...f, x, row };
  });
  const rowCount = rows.length;
  const rowHeight = 24;
  const featuresTop = lineY + 34;
  const height = featuresTop + rowCount * rowHeight + (wasTruncated ? 70 : 50);

  const esc = (s) => escapeHtmlForHighlight(String(s));
  let svg = `<svg viewBox="0 0 ${width} ${height}" width="100%" height="${height}" style="font-family:Georgia,'Times New Roman',serif;">`;

  // Baseline + Start/End anchors.
  svg += `<line x1="${scaleX(0)}" y1="${lineY}" x2="${scaleX(len)}" y2="${lineY}" stroke="#000" stroke-width="2"/>`;
  svg += `<line x1="${scaleX(0)}" y1="${lineY - 7}" x2="${scaleX(0)}" y2="${lineY + 7}" stroke="#000" stroke-width="2"/>`;
  svg += `<text x="${scaleX(0)}" y="${lineY - 12}" font-style="italic" font-weight="bold" font-size="12">Start (0)</text>`;
  svg += `<line x1="${scaleX(len)}" y1="${lineY - 7}" x2="${scaleX(len)}" y2="${lineY + 7}" stroke="#000" stroke-width="2"/>`;
  svg += `<text x="${scaleX(len)}" y="${lineY - 12}" text-anchor="end" font-style="italic" font-weight="bold" font-size="12">End (${len.toLocaleString()})</text>`;

  // Position ticks along the ruler.
  const interval = _niceTickInterval(len, 6);
  for (let p = interval; p < len; p += interval) {
    const x = scaleX(p);
    svg += `<line x1="${x}" y1="${lineY}" x2="${x}" y2="${lineY + 8}" stroke="#000"/>`;
    svg += `<text x="${x}" y="${lineY + 22}" text-anchor="middle" font-size="11">${Math.round(p).toLocaleString()}</text>`;
  }

  // Each named feature: a short vertical lead line down from the ruler to
  // its own row, then its label centered under that.
  featureRows.forEach(({ name, x, row }) => {
    const y = featuresTop + row * rowHeight;
    svg += `<line x1="${x}" y1="${lineY}" x2="${x}" y2="${y - 6}" stroke="#000"/>`;
    svg += `<text x="${x}" y="${y + 8}" text-anchor="middle" font-size="11">${esc(name)}</text>`;
  });

  // Title, same convention as the circular map's own centered name/bp label.
  const titleY = height - (wasTruncated ? 50 : 30);
  svg += `<text x="${width / 2}" y="${titleY}" text-anchor="middle" font-weight="bold" font-size="18">${esc(vectorViewerLastName || "")}</text>`;
  svg += `<text x="${width / 2}" y="${titleY + 18}" text-anchor="middle" font-size="12" fill="#555">${len.toLocaleString()} bp</text>`;
  if (wasTruncated) {
    svg += `<text x="${width / 2}" y="${titleY + 36}" text-anchor="middle" font-size="11" fill="#a15c00">Showing the ${MAX_SCHEMATIC_FEATURES} largest of ${totalFeatureCount} features — see the Primers tab for the full list.</text>`;
  }
  svg += "</svg>";

  root.innerHTML = svg;
}

function renderVectorInPanel(fileOrText, name) {
  el("vectorViewerPlaceholder").classList.add("hidden");
  if (el("vectorAnnotateTabBtn").disabled) {
    el("vectorAnnotateTabBtn").disabled = false;
    el("vectorAnnotateTabBtn").title = "";
  }
  clearVectorDualStrandOverlay(); // re-render replaces the DOM — any overlay would point at now-stale positions
  const isNewFile = fileOrText !== vectorViewerLastFile;
  if (isNewFile) {
    // Only re-extract/re-count when it's actually a different file being
    // loaded — an enzyme-filter change re-renders the same file repeatedly.
    vectorViewerSequence = extractBareSequence(fileOrText);
    vectorViewerCutCounts = null;
    vectorWindowStart = 0;
    vectorViewerTopology = detectFileTopology(fileOrText);
    // The schematic linear map (below) is only for the one specific case it
    // was built for — Homology Arm's own donor-construct Plug, pushed under
    // this exact hardcoded name — never for templates/uploads/gRNA's own
    // Plug, which all keep the normal circular Map view regardless of their
    // own real topology, same as before this feature existed.
    vectorViewerIsDonorConstruct = name === "Donor_Construct";
  }
  vectorViewerLastFile = fileOrText;
  vectorViewerLastName = name;
  el("vectorViewerUpdatedAt").textContent = `Updated ${new Date().toLocaleTimeString()}`;
  if (isNewFile) {
    el("btnDownloadVectorFile").disabled = false;
    el("btnDownloadVectorFile").title = "";
    el("vectorDownloadFilename").value = `${name}.${guessVectorFileExtension(fileOrText)}`;
  }

  // "Primers" isn't a seqviz viewer mode — it's our own table, built by
  // scanning the loaded file's own FEATURES table, so it skips seqviz
  // entirely rather than passing an invalid `viewer` value through.
  if (vectorViewerMode === "primers") {
    el("vectorWindowNav").classList.add("hidden");
    renderVectorPrimersPanel();
    return;
  }
  el("vectorPrimersPanel").classList.add("hidden");
  el("vectorViewerRoot").classList.remove("hidden");
  el("vectorViewerRoot").innerHTML = "";

  // "Map" on the Homology Arm's own linear donor construct (no vector
  // backbone) skips seqviz's circular renderer — a closed ring would
  // misrepresent something that was never circular in the first place.
  // Scoped to exactly that one case (see vectorViewerIsDonorConstruct
  // above) — every other file (templates, uploads, gRNA's own Plug) always
  // keeps the normal circular Map view, even when it's genuinely linear
  // too (e.g. a plain chromosome record), same as before this existed.
  if (vectorViewerMode === "circular" && vectorViewerTopology === "linear" && vectorViewerIsDonorConstruct) {
    el("vectorWindowNav").classList.add("hidden");
    renderVectorLinearSchematicMap();
    return;
  }

  const windowed = vectorIsWindowed();
  el("vectorWindowNav").classList.toggle("hidden", !windowed);

  // Windowed mode feeds seqviz just a small slice of the full sequence so it
  // only ever has to render a plasmid-sized amount of text, never the whole
  // chromosome. Map/Primers, and Sequence view under the threshold, keep
  // passing the real file/name straight through, unchanged.
  let seqLenForScroll = vectorViewerSequence.length;
  let windowSeq = null;
  if (windowed) {
    const total = vectorViewerSequence.length;
    vectorWindowStart = Math.max(0, Math.min(vectorWindowStart, total - 1));
    windowSeq = vectorViewerSequence.slice(vectorWindowStart, vectorWindowStart + VECTOR_WINDOW_SIZE);
    seqLenForScroll = windowSeq.length;
    el("vectorWindowRangeLabel").textContent = `${vectorWindowStart + 1}-${vectorWindowStart + windowSeq.length} of ${total} bp`;
    el("vectorWindowGoto").value = vectorWindowStart + 1;
  }

  const opts = {
    name,
    enzymes: currentVectorEnzymeSelection(),
    viewer: vectorViewerMode,
    style: { height: "100%", width: "100%" },
  };
  // In windowed mode, positions need to be re-based to the window's own
  // local coordinates (and anything outside the window dropped) since
  // seqviz only ever sees that small slice, not the full sequence.
  function rebaseAnnotationsToWindow(annotations) {
    return annotations
      .filter((a) => a.end > vectorWindowStart && a.start < vectorWindowStart + seqLenForScroll)
      .map((a) => ({
        ...a,
        start: Math.max(0, a.start - vectorWindowStart),
        end: Math.min(seqLenForScroll, a.end - vectorWindowStart),
      }));
  }

  if (windowed || vectorCustomAnnotations.length) {
    // seqviz's own `annotations` prop overlays these on top of a render —
    // exact fit for "show Step 9's arms/primers on the file that's already
    // open" instead of only ever building a separate donor-construct
    // plasmid — but (verified) it doesn't merge with whatever a `file`
    // prop's own FEATURES table would otherwise contribute; passing both
    // silently drops the file's native ones. So this path switches to the
    // plain `seq` prop and recovers the file's native features itself
    // (featuresToSeqvizAnnotations) to merge back in alongside the custom
    // ones, rather than just losing them. Windowed mode always takes this
    // path too now — otherwise a file's own FEATURES (including anything
    // added via the Annotate tab) would only ever show up unwindowed.
    const nativeAnnotations = featuresToSeqvizAnnotations(fileOrText);
    const nativeForThisView = windowed ? rebaseAnnotationsToWindow(nativeAnnotations) : nativeAnnotations;
    const customForThisView = windowed ? rebaseAnnotationsToWindow(vectorCustomAnnotations) : vectorCustomAnnotations;
    opts.seq = windowed ? windowSeq : vectorViewerSequence;
    opts.annotations = [...nativeForThisView, ...customForThisView];
  } else {
    opts.file = fileOrText;
  }
  if (vectorSearchQuery) {
    opts.search = { query: vectorSearchQuery, mismatch: 0 };
    opts.onSearch = (results) => {
      if (!results.length) {
        showVectorSearchStatus(`Not found — "${vectorSearchQuery}" doesn't appear in this ${windowed ? "window" : "sequence"}.`, "error");
        hideVectorMatchActions();
        return;
      }
      const at = results.map((r) => `${(windowed ? vectorWindowStart : 0) + r.start + 1}${r.direction === -1 ? " (rev)" : ""}`).join(", ");
      showVectorSearchStatus(`Found ${results.length} match${results.length === 1 ? "" : "es"}, at position ${at}.`, "ok");
      const absStart = (windowed ? vectorWindowStart : 0) + results[0].start;
      // A reverse-direction hit means the typed query matches the BOTTOM
      // strand's 5'->3' reading here, not the top strand — so what actually
      // sits on the top strand at this span is its reverse complement, same
      // "always store the true top strand" rule as the drag-select fix above.
      const topStrandSeq = results[0].direction === -1 ? iupacRevComp(vectorSearchQuery) : vectorSearchQuery;
      showVectorMatchActions(topStrandSeq, absStart, absStart + vectorSearchQuery.length, results[0].direction);
      // onSearch fires before seqviz has actually committed the new DOM
      // (verified — the linear scroller doesn't exist yet at this point),
      // so the scroll has to wait a tick for it to exist.
      setTimeout(() => scrollVectorViewerToPosition(results[0].start, seqLenForScroll), 50);
    };
  }
  vectorViewerInstance = window.seqviz.Viewer("vectorViewerRoot", opts);
  vectorViewerInstance.render();
}

el("btnVectorSearch").addEventListener("click", () => {
  const query = el("vectorSearchQuery").value.trim().toUpperCase();
  if (!query) return;
  if (!vectorViewerLastFile) {
    showVectorSearchStatus("Load a file into the viewer first.", "error");
    return;
  }
  vectorSearchQuery = query;

  if (vectorViewerSequence.length > VECTOR_LARGE_SEQ_THRESHOLD) {
    // Above the windowing threshold, seqviz's own search only ever sees
    // whatever small window is currently loaded — so the match has to be
    // found here first, against the full in-memory sequence (cheap: plain
    // string search, not rendering), and the window chosen around it.
    let idx = vectorViewerSequence.indexOf(query);
    if (idx === -1) idx = vectorViewerSequence.indexOf(iupacRevComp(query));
    if (idx === -1) {
      showVectorSearchStatus(`Not found — "${query}" doesn't appear in this sequence.`, "error");
      return;
    }
    if (vectorViewerMode !== "linear") {
      document.querySelectorAll(".vector-view-toggle-btn").forEach((b) => b.classList.toggle("active", b.dataset.viewmode === "linear"));
      vectorViewerMode = "linear";
    }
    vectorWindowStart = Math.max(0, idx - Math.floor((VECTOR_WINDOW_SIZE - query.length) / 2));
  }
  rerenderVectorEnzymes();
});
el("vectorSearchQuery").addEventListener("keydown", (e) => {
  if (e.key === "Enter") el("btnVectorSearch").click();
});

el("btnCopyTopStrand").addEventListener("click", async () => {
  if (!vectorLastSearchMatch) return;
  await copyTextToClipboard(vectorLastSearchMatch.query.toUpperCase());
});
el("btnCopyBottomStrand53").addEventListener("click", async () => {
  if (!vectorLastSearchMatch) return;
  await copyTextToClipboard(iupacRevComp(vectorLastSearchMatch.query));
});
el("btnCopyBottomStrand35").addEventListener("click", async () => {
  if (!vectorLastSearchMatch) return;
  await copyTextToClipboard(plainComplement(vectorLastSearchMatch.query));
});

// Self-contained: paste a sequence + a name + Save. Doesn't depend on a
// prior Search or drag-select — it does its own forward-then-reverse-
// complement lookup against the full loaded sequence, same as Search does
// (drag-select/Search still work too — they just prefill this box, see
// showVectorMatchActions).
el("btnVectorAnnotate").addEventListener("click", () => {
  if (!vectorViewerLastFile) {
    showVectorAnnotateStatus("Load a file into the Vector Viewer first.", "error");
    return;
  }
  const query = el("vectorAnnotateSeq").value.trim().toUpperCase().replace(/\s+/g, "");
  const name = el("vectorAnnotateName").value.trim();
  if (!query) {
    showVectorAnnotateStatus("Paste a sequence first (or drag-select bases in the Sequence view).", "error");
    return;
  }
  if (!name) {
    showVectorAnnotateStatus("Enter a name first.", "error");
    return;
  }
  let start = vectorViewerSequence.indexOf(query);
  let direction = 1;
  if (start === -1) {
    start = vectorViewerSequence.indexOf(iupacRevComp(query));
    direction = -1;
  }
  if (start === -1) {
    showVectorAnnotateStatus(`Not found — "${query}" doesn't appear in this file.`, "error");
    return;
  }
  const end = start + query.length;
  vectorViewerLastFile = insertGenbankFeature(vectorViewerLastFile, { start, end, name, direction });
  if (!el("vectorDownloadFilename").value.trim()) {
    el("vectorDownloadFilename").value = `${vectorViewerLastName}.${guessVectorFileExtension(vectorViewerLastFile)}`;
  }
  showVectorAnnotateStatus(`Added "${name}" at position ${start + 1} — included when you download this file.`, "ok");
  rerenderVectorEnzymes();
});

el("btnVectorWindowPrev").addEventListener("click", () => {
  vectorWindowStart = Math.max(0, vectorWindowStart - VECTOR_WINDOW_SIZE);
  rerenderVectorEnzymes();
});
el("btnVectorWindowNext").addEventListener("click", () => {
  vectorWindowStart = Math.min(Math.max(0, vectorViewerSequence.length - 1), vectorWindowStart + VECTOR_WINDOW_SIZE);
  rerenderVectorEnzymes();
});
el("btnVectorWindowGoto").addEventListener("click", () => {
  const pos = parseInt(el("vectorWindowGoto").value, 10);
  if (!pos || pos < 1) return;
  vectorWindowStart = Math.max(0, Math.min(vectorViewerSequence.length - 1, pos - 1));
  rerenderVectorEnzymes();
});

el("btnPlugDonorToViewer").addEventListener("click", async () => {
  const btn = el("btnPlugDonorToViewer");
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Building...";
  showDonorSnapGeneStatus("");
  el("donorSnapGeneStatus").classList.add("hidden");
  showVectorViewerStatus("");
  el("vectorViewerStatus").classList.add("hidden");
  resetVectorSearchState();
  el("vectorTemplateSelect").value = "";
  try {
    const res = await fetch(`${API}/runs/${runId}/homology-arms/snapgene`);
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.detail || "Load failed");
    }
    const text = await res.text();
    renderVectorInPanel(text, "Donor_Construct");
  } catch (e) {
    showDonorSnapGeneStatus(e.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
});

// Lets a template be viewed on its own, independent of building a cassette
// first — populated from the backend's own registry so the option list
// never drifts out of sync with what's actually available.
(async () => {
  try {
    const templates = await api("/snapgene/templates");
    const select = el("vectorTemplateSelect");
    select.insertAdjacentHTML("beforeend", templates.map((t) =>
      `<option value="${t.key}">${t.label}</option>`
    ).join(""));
  } catch (e) {
    // Non-fatal — the template picker just stays empty; file upload and
    // "View in Vector Panel" still work.
  }
})();

el("vectorTemplateSelect").addEventListener("change", async (e) => {
  const key = e.target.value;
  if (!key) return;
  const label = e.target.selectedOptions[0].textContent;
  showVectorViewerStatus("");
  el("vectorViewerStatus").classList.add("hidden");
  resetVectorSearchState();
  try {
    const res = await fetch(`${API}/snapgene/templates/${key}`);
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.detail || "Load failed");
    }
    const text = await res.text();
    renderVectorInPanel(text, label);
  } catch (err) {
    showVectorViewerStatus(err.message, "error");
  }
});

el("vectorFileUpload").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  showVectorViewerStatus("");
  el("vectorViewerStatus").classList.add("hidden");
  resetVectorSearchState();
  el("vectorTemplateSelect").value = "";
  try {
    // Passing seqviz a raw File object doesn't work reliably (verified) —
    // read it as text first (fine for GenBank/FASTA/plain-text; a real
    // binary SnapGene .dna file's own bundled parser doesn't handle these
    // generated files correctly either way, so that format isn't offered
    // here — GenBank is this app's own primary export format regardless).
    const text = await file.text();
    renderVectorInPanel(text, file.name);
  } catch (err) {
    showVectorViewerStatus(err.message, "error");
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

el("outerUseTmTarget").addEventListener("change", async () => {
  const useTm = el("outerUseTmTarget").checked;
  el("outerFixedLenFields").classList.toggle("hidden", useTm);
  el("outerTmTargetFields").classList.toggle("hidden", !useTm);
  await populateOuterPolymeraseSelect();
});

async function populateOuterPolymeraseSelect() {
  const select = el("outerPolymerase");
  if (select.options.length) return;
  if (!polymeraseOptions.length) polymeraseOptions = await api("/tm/polymerases");
  select.innerHTML = polymeraseOptions.map((o) => `<option value="${o.key}">${o.description}</option>`).join("");
  select.value = "phusion_hf";
  resetOuterConc();
}

function resetOuterConc() {
  const kit = polymeraseOptions.find((o) => o.key === el("outerPolymerase").value);
  if (kit) el("outerPrimerConc").value = nearestPrimerConc(kit.primer_conc_nM);
}

el("outerPolymerase").addEventListener("change", resetOuterConc);
el("btnResetOuterConc").addEventListener("click", resetOuterConc);

el("btnBuildOuterPrimers").addEventListener("click", async () => {
  showOuterPrimersStatus("Designing...");
  try {
    await populateOuterPolymeraseSelect();
    const useTm = el("outerUseTmTarget").checked;
    const concRaw = el("outerPrimerConc").value.trim();
    const vectorTailLen = el("outerVectorTailLenBp").value.trim();
    const payload = {
      polymerase: el("outerPolymerase").value || "phusion_hf",
      primer_conc_nM: concRaw ? Number(concRaw) : null,
      vector_tail_length_bp: vectorTailLen ? Number(vectorTailLen) : 20,
      ...(useTm
        ? {
            target_tm_min: Number(el("outerTmMin").value.trim() || 58),
            target_tm_max: Number(el("outerTmMax").value.trim() || 63),
          }
        : {
            forward_length_bp: Number(el("outerForwardLenBp").value.trim() || 27),
            reverse_length_bp: Number(el("outerReverseLenBp").value.trim() || 19),
          }),
    };
    const result = await api(`/runs/${runId}/homology-arms/outer-primers`, "POST", payload);
    const hasTail = result.forward_tail || result.reverse_tail;
    el("outerPrimersOutput").innerHTML = hasTail
      ? `
        <p><b>Upstream Forward</b> — ${result.forward_length_bp} bp total, Tm ${result.forward_tm}&deg;C (binding region only)</p>
        <div class="cassette-seq mono"><span class="seg-dr">${result.forward_tail}</span>${result.forward_binding}</div>
        <p><b>Downstream Reverse</b> — ${result.reverse_length_bp} bp total, Tm ${result.reverse_tm}&deg;C (binding region only)</p>
        <div class="cassette-seq mono"><span class="seg-dr">${result.reverse_tail}</span>${result.reverse_binding}</div>
        <p class="small-note">(highlighted portion is the non-binding vector-homologous tail, copied from the backbone's end)</p>
        <p><b>Anneal at:</b> ${result.anneal_at}&deg;C</p>
        <p class="small-note">Calculated for ${result.polymerase_description} at ${result.primer_conc_nM} nM primer concentration.</p>
        ${renderWarningsHtml(result.warnings)}
      `
      : `
        <p><b>Upstream Forward</b> — ${result.forward_length_bp} bp, Tm ${result.forward_tm}&deg;C</p>
        <div class="cassette-seq mono">${result.forward_primer}</div>
        <p><b>Downstream Reverse</b> — ${result.reverse_length_bp} bp, Tm ${result.reverse_tm}&deg;C</p>
        <div class="cassette-seq mono">${result.reverse_primer}</div>
        <p><b>Anneal at:</b> ${result.anneal_at}&deg;C</p>
        <p class="small-note">Calculated for ${result.polymerase_description} at ${result.primer_conc_nM} nM primer concentration.</p>
        ${renderWarningsHtml(result.warnings)}
      `;
    showOuterPrimersStatus("Built — included in the SOP.", "ok");
    await loadPrimerSet();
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

el("junctionUseTmTarget").addEventListener("change", async () => {
  const useTm = el("junctionUseTmTarget").checked;
  el("junctionFwdBindLenField").classList.toggle("hidden", useTm);
  el("junctionRevBindLenField").classList.toggle("hidden", useTm);
  el("junctionTmTargetFields").classList.toggle("hidden", !useTm);
  await populateJunctionPolymeraseSelect();
});

async function populateJunctionPolymeraseSelect() {
  const select = el("junctionPolymerase");
  if (select.options.length) return;
  if (!polymeraseOptions.length) polymeraseOptions = await api("/tm/polymerases");
  select.innerHTML = polymeraseOptions.map((o) => `<option value="${o.key}">${o.description}</option>`).join("");
  select.value = "phusion_hf";
  resetJunctionConc();
}

function resetJunctionConc() {
  const kit = polymeraseOptions.find((o) => o.key === el("junctionPolymerase").value);
  if (kit) el("junctionPrimerConc").value = nearestPrimerConc(kit.primer_conc_nM);
}

el("junctionPolymerase").addEventListener("change", resetJunctionConc);
el("btnResetJunctionConc").addEventListener("click", resetJunctionConc);

el("btnBuildJunctionPrimers").addEventListener("click", async () => {
  showJunctionPrimersStatus("Designing...");
  try {
    await populateJunctionPolymeraseSelect();
    const useTm = el("junctionUseTmTarget").checked;
    const fwdTailLen = el("junctionFwdTailLenBp").value.trim();
    const revTailLen = el("junctionRevTailLenBp").value.trim();
    const concRaw = el("junctionPrimerConc").value.trim();
    const payload = {
      forward_tail_length_bp: fwdTailLen ? Number(fwdTailLen) : 10,
      reverse_tail_length_bp: revTailLen ? Number(revTailLen) : 10,
      polymerase: el("junctionPolymerase").value || "phusion_hf",
      primer_conc_nM: concRaw ? Number(concRaw) : null,
      ...(useTm
        ? {
            target_tm_min: Number(el("junctionTmMin").value.trim() || 58),
            target_tm_max: Number(el("junctionTmMax").value.trim() || 63),
          }
        : {
            forward_binding_length_bp: Number(el("junctionFwdBindLenBp").value.trim() || 25),
            reverse_binding_length_bp: Number(el("junctionRevBindLenBp").value.trim() || 26),
          }),
    };
    const result = await api(`/runs/${runId}/homology-arms/junction-primers`, "POST", payload);
    lastJunctionPrimersResult = result;
    el("junctionPrimersOutput").innerHTML = result.pairs.map((pair) => `
      <div class="junction-pair-block">
        <p class="fill-details-banner">${escapeHtmlForHighlight(pair.seam_name)}</p>
        <p><b>Downstream Forward</b> — ${pair.forward_tail_length_bp}bp tail + ${pair.forward_binding_length_bp}bp binding${pair.forward_tm != null ? `, Tm ${pair.forward_tm}&deg;C` : ""}</p>
        <div class="cassette-seq mono"><span class="seg-dr">${pair.forward_tail}</span>${pair.forward_binding}</div>
        <p><b>Upstream Reverse</b> — ${pair.reverse_tail_length_bp}bp tail + ${pair.reverse_binding_length_bp}bp binding${pair.reverse_tm != null ? `, Tm ${pair.reverse_tm}&deg;C` : ""}</p>
        <div class="cassette-seq mono"><span class="seg-dr">${pair.reverse_tail}</span>${pair.reverse_binding}</div>
        ${renderWarningsHtml(pair.warnings)}
      </div>
    `).join("") +
      `<p class="small-note">(highlighted portion is the non-binding overlap tail, copied from the other segment's end)</p>` +
      `<p class="small-note">Calculated for ${result.polymerase_description} at ${result.primer_conc_nM} nM primer concentration.</p>`;
    showJunctionPrimersStatus("Built — included in the SOP.", "ok");
    await loadPrimerSet();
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

el("confirmUseTmTarget").addEventListener("change", async () => {
  const useTm = el("confirmUseTmTarget").checked;
  el("confirmFixedLenFields").classList.toggle("hidden", useTm);
  el("confirmFixedLenFields2").classList.toggle("hidden", useTm);
  el("confirmTmTargetFields").classList.toggle("hidden", !useTm);
  el("confirmTmTargetFields2").classList.toggle("hidden", !useTm);
  await populateConfirmPolymeraseSelect();
});

async function populateConfirmPolymeraseSelect() {
  const select = el("confirmPolymerase");
  if (select.options.length) return;
  if (!polymeraseOptions.length) polymeraseOptions = await api("/tm/polymerases");
  select.innerHTML = polymeraseOptions.map((o) => `<option value="${o.key}">${o.description}</option>`).join("");
  select.value = "phusion_hf";
  resetConfirmConc();
}

function resetConfirmConc() {
  const kit = polymeraseOptions.find((o) => o.key === el("confirmPolymerase").value);
  if (kit) el("confirmPrimerConc").value = nearestPrimerConc(kit.primer_conc_nM);
}

el("confirmPolymerase").addEventListener("change", resetConfirmConc);
el("btnResetConfirmConc").addEventListener("click", resetConfirmConc);

el("btnBuildConfirmationPrimers").addEventListener("click", async () => {
  showConfirmationPrimersStatus("Designing...");
  try {
    await populateConfirmPolymeraseSelect();
    const useTm = el("confirmUseTmTarget").checked;
    const concRaw = el("confirmPrimerConc").value.trim();
    const payload = {
      polymerase: el("confirmPolymerase").value || "phusion_hf",
      primer_conc_nM: concRaw ? Number(concRaw) : null,
      ...(useTm
        ? {
            forward_offset_min_bp: Number(el("confirmFwdOffsetMinBp").value.trim() || 150),
            forward_offset_max_bp: Number(el("confirmFwdOffsetMaxBp").value.trim() || 200),
            reverse_offset_min_bp: Number(el("confirmRevOffsetMinBp").value.trim() || 150),
            reverse_offset_max_bp: Number(el("confirmRevOffsetMaxBp").value.trim() || 200),
            target_tm_min: Number(el("confirmTmMin").value.trim() || 58),
            target_tm_max: Number(el("confirmTmMax").value.trim() || 63),
          }
        : {
            forward_offset_bp: Number(el("confirmFwdOffsetBp").value.trim() || 200),
            reverse_offset_bp: Number(el("confirmRevOffsetBp").value.trim() || 200),
            forward_primer_length_bp: Number(el("confirmFwdLenBp").value.trim() || 21),
            reverse_primer_length_bp: Number(el("confirmRevLenBp").value.trim() || 21),
          }),
    };
    const result = await api(`/runs/${runId}/homology-arms/confirmation-primers`, "POST", payload);
    el("confirmationPrimersOutput").innerHTML = `
      <p><b>Locus Specific Forward</b> — ${result.forward_primer_length_bp} bp, ${result.forward_offset_bp} bp outside the upstream arm, Tm ${result.forward_tm}&deg;C</p>
      <div class="cassette-seq mono">${result.forward_primer}</div>
      <p><b>Locus Specific Reverse</b> — ${result.reverse_primer_length_bp} bp, ${result.reverse_offset_bp} bp outside the downstream arm, Tm ${result.reverse_tm}&deg;C</p>
      <div class="cassette-seq mono">${result.reverse_primer}</div>
      <p><b>Anneal at:</b> ${result.anneal_at}&deg;C</p>
      <p class="small-note">Calculated for ${result.polymerase_description} at ${result.primer_conc_nM} nM primer concentration.</p>
      ${renderWarningsHtml(result.warnings)}
    `;
    showConfirmationPrimersStatus("Built — included in the SOP.", "ok");
    await loadPrimerSet();
  } catch (e) {
    showConfirmationPrimersStatus(e.message, "error");
  }
});

el("btnContinueHomology").addEventListener("click", () => {
  renderHomDeletionManualGrid();
  renderHomOverexprManualGrid();
  show("step-hom-details2");
});
el("btnContinueHomDetails2").addEventListener("click", () => {
  show("step-hom-final-sop");
});
el("btnGoToHomologySop").addEventListener("click", () => goToSopTab("homology"));

// ---- Step 11's manual-fill grid — the deletion-cassette table's rows with
// no computed source (Recommended additions, Expected sizes, Amplicon
// size). Kept as one nested object (not 36 separate top-level fields) since
// it's really one compound piece of state, same idea as run.homology_arms
// itself; saved via the same debounced metadata PATCH as every other
// hom_* field (see collectMetadataPayload/scheduleMetadataPatch).
let homDeletionManual = {};

const HOM_DELETION_MANUAL_ROWS = [
  ["recommended_additions", "Recommended additions (GC enhancer/glycerol)"],
  ["expected_pos_ecoli", "Expected size for positive clones for E.coli"],
  ["expected_neg_ecoli_1", "Expected size for negative clones for E.coli"],
  ["expected_pos_px", "Expected size for positive clones for PX"],
  ["expected_neg_ecoli_2", "Expected size for negative clones for E.coli"],
  ["amplicon_size", "Amplicon size"],
];
// Matches del_cols' order in sop_service.py exactly.
const HOM_DELETION_MANUAL_COLS = [
  "Upstream Forward", "Upstream Reverse", "Downstream Forward", "Downstream Reverse",
  "Locus Specific Forward", "Locus Specific Reverse",
];

function renderHomDeletionManualGrid() {
  const container = el("homDeletionManualGrid");
  if (!container) return;
  const headCols = HOM_DELETION_MANUAL_COLS.map((c) => `<th>${c}</th>`).join("");
  const rowsHtml = HOM_DELETION_MANUAL_ROWS.map(([key, label]) => {
    const vals = homDeletionManual[key] || [];
    const cells = HOM_DELETION_MANUAL_COLS.map((_, ci) =>
      `<td><input type="text" class="hom-manual-cell" data-row="${key}" data-col="${ci}" value="${vals[ci] || ""}"></td>`
    ).join("");
    return `<tr><td class="row-label">${label}</td>${cells}</tr>`;
  }).join("");
  container.innerHTML = `<table><tr><th></th>${headCols}</tr>${rowsHtml}</table>`;
  container.querySelectorAll(".hom-manual-cell").forEach((input) => {
    input.addEventListener("input", () => {
      const rowKey = input.dataset.row;
      const ci = Number(input.dataset.col);
      if (!homDeletionManual[rowKey]) homDeletionManual[rowKey] = ["", "", "", "", "", ""];
      homDeletionManual[rowKey][ci] = input.value;
      scheduleMetadataPatch();
    });
  });
}

// The overexpression primer table's own manual-fill rows — same idea as
// homDeletionManual above, just against its 16 columns (overexpr_cols in
// sop_service.py) instead of the deletion table's 6.
let homOverexprManual = {};

const HOM_OVEREXPR_MANUAL_ROWS = [
  ["expected_neg_ecoli", "Expected sizes for negative clones for E. coli"],
  ["expected_pos_px", "Expected size for positive clones for PX"],
  ["expected_neg_px", "Expected sizes for negative clones PX"],
];
// Matches overexpr_cols' order in sop_service.py exactly.
const HOM_OVEREXPR_MANUAL_COLS = [
  "Fwd Insert 1", "Rev Insert 1", "Fwd Insert 2", "Rev Insert 2",
  "Fwd Insert 3", "Rev Insert 3", "Fwd Insert 4", "Rev Insert 4",
  "Fwd vector backbone", "Rev vector backbone",
  "Fwd colony PCR confirmation", "Rev colony PCR confirmation",
  "Fwd short primer", "Rev short primer", "P", "Q",
];

function renderHomOverexprManualGrid() {
  const container = el("homOverexprManualGrid");
  if (!container) return;
  const headCols = HOM_OVEREXPR_MANUAL_COLS.map((c) => `<th>${c}</th>`).join("");
  const rowsHtml = HOM_OVEREXPR_MANUAL_ROWS.map(([key, label]) => {
    const vals = homOverexprManual[key] || [];
    const cells = HOM_OVEREXPR_MANUAL_COLS.map((_, ci) =>
      `<td><input type="text" class="hom-manual-cell" data-row="${key}" data-col="${ci}" value="${vals[ci] || ""}"></td>`
    ).join("");
    return `<tr><td class="row-label">${label}</td>${cells}</tr>`;
  }).join("");
  container.innerHTML = `<table><tr><th></th>${headCols}</tr>${rowsHtml}</table>`;
  container.querySelectorAll(".hom-manual-cell").forEach((input) => {
    input.addEventListener("input", () => {
      const rowKey = input.dataset.row;
      const ci = Number(input.dataset.col);
      if (!homOverexprManual[rowKey]) homOverexprManual[rowKey] = new Array(HOM_OVEREXPR_MANUAL_COLS.length).fill("");
      homOverexprManual[rowKey][ci] = input.value;
      scheduleMetadataPatch();
    });
  });
}

function showCopyBenchlingStatus(message, kind = "info") {
  const box = el("copyBenchlingStatus");
  box.classList.remove("hidden", "note-ok");
  if (kind === "error") {
    box.innerHTML = `<span class="error">${message}</span>`;
  } else {
    box.textContent = message;
    if (kind === "ok") box.classList.add("note-ok");
  }
}

// Selects `node`'s contents and runs the browser's built-in copy command —
// works over plain HTTP on a LAN address, unlike navigator.clipboard.write()
// which Chrome blocks outside secure contexts (https:// or literal localhost).
function copyNodeRichText(node) {
  node.style.position = "fixed";
  node.style.left = "-9999px";
  node.style.top = "0";
  node.setAttribute("contenteditable", "true");
  document.body.appendChild(node);

  const range = document.createRange();
  range.selectNodeContents(node);
  const selection = window.getSelection();
  selection.removeAllRanges();
  selection.addRange(range);

  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch (e) {
    ok = false;
  }
  selection.removeAllRanges();
  document.body.removeChild(node);
  return ok;
}

// Shortened metric-row labels for the Google-Docs-only transposed table —
// once transposed these become the new table's HEADER ROW, sitting in a
// column only a little wider than the primer-name column, so the full
// wording ("Recommended additions (GC enhancer/glycerol)") wraps letter by
// letter the same way the primer columns used to. Matched by exact text
// against the original _grid()-rendered label; anything not listed here
// (including "Name") keeps its original wording untouched. This ONLY
// affects the Google Docs copy's transposed table — Benchling's copy and
// the on-screen preview/PDF still render the real _grid() HTML verbatim,
// full labels included, per explicit request to leave Benchling alone.
const HOM_TRANSPOSED_LABEL_ABBREV = {
  "Template details": "Templ",
  "Sequence (5'-3')": "Seq",
  "No. of base pair": "Bp",
  "GC content": "GC%",
  "Tm for binding region": "Tm",
  "Hairpin loop Tm": "Hp Tm",
  "Self dimer (ΔG (kcal/mol)": "Self ΔG",
  "hetero dimer ΔG (kcal/mol)": "Het ΔG",
  "Annealing temperature": "Anneal",
  "Recommended additions (GC enhancer/glycerol)": "Add.",
  "Expected size for positive clones for E.coli": "Exp",
};

// Google-Docs-only: the Homology Arm SOP's overexpression primer table
// (backend already splits it into two 8-column tables — "(1/2)"/"(2/2)" —
// shared with Benchling and everything else) gets re-split into THREE
// tables instead, purely for this one copy destination. Benchling keeps
// the backend's own 2-table version untouched. Finds the two matching
// `.sec` blocks by their title, merges their row data back into one 16-
// column dataset (dropping table B's own duplicate label/corner column),
// then re-slices into 3 near-equal column groups (16 -> 6+5+5) and
// replaces the original two `.sec` blocks with three new ones.
function splitHomologyOverexprTableIntoThree(doc) {
  const secs = [...doc.querySelectorAll(".sec")];
  const parts = secs.filter((sec) => {
    const h3 = sec.querySelector("h3");
    return h3 && /Primer details for homology arms of overexpression Construct \(\d\/2\)/.test(h3.textContent);
  });
  if (parts.length !== 2) return; // not this SOP, or the shape changed — leave everything alone

  parts.sort((a, b) => {
    const na = a.querySelector("h3").textContent.includes("(1/2)") ? 0 : 1;
    const nb = b.querySelector("h3").textContent.includes("(1/2)") ? 0 : 1;
    return na - nb;
  });

  const tables = parts.map((sec) => sec.querySelector("table"));
  const rowsPerTable = tables.map((t) =>
    [...t.querySelectorAll("tr")].map((tr) => [...tr.children].map((c) => c.innerHTML)));
  const nRows = rowsPerTable[0].length;

  // Table B's row 0 is [corner, header9..header16] and row r>0 is
  // [rowLabel, val9..val16] — its own first cell duplicates table A's,
  // so it's dropped when merging the two back into one row.
  const merged = [];
  for (let r = 0; r < nRows; r++) {
    const rowA = rowsPerTable[0][r] || [];
    const rowB = (rowsPerTable[1][r] || []).slice(1);
    merged.push([...rowA, ...rowB]);
  }
  const totalDataCols = merged[0].length - 1;
  const base = Math.floor(totalDataCols / 3);
  const rem = totalDataCols % 3;
  const splitSizes = [0, 1, 2].map((i) => base + (i < rem ? 1 : 0));

  const baseTitle = parts[0].querySelector("h3").textContent.replace(/\s*\(1\/2\)\s*$/, "").trim();
  const h3Style = parts[0].querySelector("h3").getAttribute("style") || "";

  let colOffset = 0;
  const newSecs = splitSizes.map((size, idx) => {
    const labelPct = 22;
    const valuePct = size > 0 ? (100 - labelPct) / size : 100;
    const colgroup = doc.createElement("colgroup");
    const col0 = doc.createElement("col");
    col0.setAttribute("style", `width:${labelPct}%`);
    colgroup.appendChild(col0);
    for (let i = 0; i < size; i++) {
      const col = doc.createElement("col");
      col.setAttribute("style", `width:${valuePct.toFixed(2)}%`);
      colgroup.appendChild(col);
    }

    const newTable = doc.createElement("table");
    newTable.appendChild(colgroup);
    for (let r = 0; r < nRows; r++) {
      const tr = doc.createElement("tr");
      const cellTag = r === 0 ? "th" : "td";
      const labelCell = doc.createElement(cellTag);
      labelCell.innerHTML = merged[r][0];
      tr.appendChild(labelCell);
      for (let c = 0; c < size; c++) {
        const cell = doc.createElement(cellTag);
        cell.innerHTML = merged[r][1 + colOffset + c] ?? "";
        tr.appendChild(cell);
      }
      newTable.appendChild(tr);
    }
    colOffset += size;

    const newSec = doc.createElement("div");
    newSec.className = "sec";
    const h3 = doc.createElement("h3");
    if (h3Style) h3.setAttribute("style", h3Style);
    h3.textContent = `${baseTitle} (${idx + 1}/3)`;
    newSec.appendChild(h3);
    newSec.appendChild(newTable);
    return newSec;
  });

  parts[0].replaceWith(...newSecs);
  parts[1].remove();
}

// A wide primer-details table (e.g. the 16-primer overexpression table)
// squeezes every data column down to an unreadable sliver no matter the
// page width — the real fix is putting primers on rows and metrics on
// columns instead, which stays readable regardless of primer count. New
// row 0 (c===0, from the original table's column 0) and new column 0
// (r===0, from the original header row) become the transposed table's own
// header row/column. Explicit <colgroup> widths (same mechanism as
// _grid()'s own) so the layout survives the paste instead of falling back
// to Google Docs' own column-width guess, which is what crushed this
// table's columns down in the first place. Returns {table, usedAbbrev} —
// usedAbbrev is only the entries actually applied to THIS table, so the
// legend inserted after it doesn't list codes for metrics this particular
// table doesn't even have.
function transposeTable(table, ownerDoc = document) {
  const rows = [...table.querySelectorAll("tr")].map((tr) =>
    [...tr.children].map((cell) => ({ html: cell.innerHTML, text: cell.textContent.trim() })));
  const nRows = rows.length;
  const nCols = Math.max(0, ...rows.map((r) => r.length));
  const newTable = ownerDoc.createElement("table");
  const usedAbbrev = {};

  // After transpose the new table has `nRows` columns (one per original
  // row) — column 0 (from the original header row) holds the primer
  // names, the rest hold each metric's value per primer.
  const labelPct = 22;
  const valuePct = nRows > 1 ? (100 - labelPct) / (nRows - 1) : 100;
  const colgroup = ownerDoc.createElement("colgroup");
  for (let i = 0; i < nRows; i++) {
    const col = ownerDoc.createElement("col");
    col.setAttribute("style", `width:${(i === 0 ? labelPct : valuePct).toFixed(2)}%`);
    colgroup.appendChild(col);
  }
  newTable.appendChild(colgroup);

  for (let c = 0; c < nCols; c++) {
    const tr = ownerDoc.createElement("tr");
    for (let r = 0; r < nRows; r++) {
      const cell = ownerDoc.createElement(c === 0 || r === 0 ? "th" : "td");
      const src = rows[r][c];
      if (!src) {
        // leave empty
      } else if (c === 0 && HOM_TRANSPOSED_LABEL_ABBREV[src.text]) {
        const abbrev = HOM_TRANSPOSED_LABEL_ABBREV[src.text];
        cell.textContent = abbrev;
        usedAbbrev[abbrev] = src.text;
      } else {
        cell.innerHTML = src.html;
      }
      tr.appendChild(cell);
    }
    newTable.appendChild(tr);
  }
  return { table: newTable, usedAbbrev };
}

// Shared by both "Copy Benchling" and "Copy for Google Docs" — both targets
// accept the same rich-text clipboard payload (text/html + text/plain),
// since both parse a pasted HTML table into their own native table/format.
// `destinationLabel` only changes the success/error wording shown to the
// user, never the actual copy mechanism. `transposeWide` is Google-Docs-only
// (per explicit request — Benchling's own template must keep its original
// primers-as-columns shape untouched): any table wider than 8 total columns
// gets flipped to primers-as-rows before copying, purely for that paste.
async function copySopRichText(destinationLabel, transposeWide = false) {
  if (!runId) {
    showCopyBenchlingStatus("Create a run in Step 2 first.", "error");
    return;
  }
  let plainText = "";
  let htmlFragment = "";
  try {
    let html = el("sopLiveFrame").srcdoc;
    if (!html) {
      const res = await fetch(`${API}/runs/${runId}/sop/${sopKind}/preview`);
      if (!res.ok) throw new Error("Couldn't load the SOP");
      html = await res.text();
    }
    const doc = new DOMParser().parseFromString(html, "text/html");
    const banner = doc.querySelector(".banner");
    if (banner) banner.remove();
    const paper = doc.querySelector(".paper") || doc.body;
    if (transposeWide) {
      splitHomologyOverexprTableIntoThree(doc);
      paper.querySelectorAll("table").forEach((table) => {
        const headerRow = table.querySelector("tr");
        const nCols = headerRow ? headerRow.children.length : 0;
        if (nCols <= 8) return;
        const { table: transposed, usedAbbrev } = transposeTable(table, doc);
        table.replaceWith(transposed);
        const codes = Object.keys(usedAbbrev);
        if (codes.length) {
          const legend = doc.createElement("p");
          legend.style.fontSize = "11px";
          legend.style.color = "#6b6b6b";
          legend.innerHTML = "<i>" + codes.map((k) => `${k} = ${usedAbbrev[k]}`).join(" &nbsp;·&nbsp; ") + "</i>";
          transposed.insertAdjacentElement("afterend", legend);
        }
      });
    }
    // th{background:var(--fill)} lives only in the <style> block, which
    // never survives a raw-HTML clipboard paste (same root cause as the
    // <colgroup> fix above) — Benchling and Google Docs both then fall back
    // to their own default (black) header styling. Inlining the same light
    // blue used for the app's own banner strips fixes both destinations at
    // once, applied AFTER any transpose above so the newly-built table's
    // own <th> cells get it too.
    paper.querySelectorAll("th").forEach((th) => {
      th.setAttribute("style", (th.getAttribute("style") || "") + ";background:#dce8f7;color:#000");
    });
    htmlFragment = paper.innerHTML;
    plainText = paper.innerText || paper.textContent || "";
  } catch (e) {
    showCopyBenchlingStatus("Couldn't load the SOP — try Download SOP instead.", "error");
    return;
  }

  if (navigator.clipboard && navigator.clipboard.write && window.isSecureContext) {
    try {
      await navigator.clipboard.write([
        new ClipboardItem({
          "text/html": new Blob([htmlFragment], { type: "text/html" }),
          "text/plain": new Blob([plainText], { type: "text/plain" }),
        }),
      ]);
      showCopyBenchlingStatus(`Copied — paste directly into ${destinationLabel}.`, "ok");
      return;
    } catch (e) {
      // fall through to the execCommand fallback below
    }
  }

  const container = document.createElement("div");
  container.innerHTML = htmlFragment;
  if (copyNodeRichText(container)) {
    showCopyBenchlingStatus(`Copied — paste directly into ${destinationLabel}.`, "ok");
  } else {
    showCopyBenchlingStatus("Couldn't copy the SOP — try Download SOP instead.", "error");
  }
}

el("btnCopyBenchling").addEventListener("click", () => copySopRichText("a Benchling Notebook Entry"));
el("btnCopyGoogleDocs").addEventListener("click", () => copySopRichText("a Google Doc", true));

el("btnOpenIdt").addEventListener("click", () => {
  window.open("https://www.idtdna.com/pages/tools/oligoanalyzer", "_blank", "noopener");
});

async function copyTextToClipboard(text) {
  if (window.isSecureContext && navigator.clipboard) {
    await navigator.clipboard.writeText(text);
    return;
  }
  // navigator.clipboard only exists in secure contexts (https, or
  // http://localhost) — everyone else on the LAN/Tailscale hits this app
  // over plain http://<ip>:8000, where it's undefined entirely. Fall back
  // to the old execCommand trick, which still works over plain HTTP.
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.focus();
  textarea.select();
  try {
    if (!document.execCommand("copy")) throw new Error("execCommand copy failed");
  } finally {
    document.body.removeChild(textarea);
  }
}

document.querySelectorAll(".copy-btn").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const target = el(btn.dataset.copyTarget);
    const original = btn.textContent;
    // A sequence box's own value can carry embedded line breaks/whitespace
    // straight through from whatever was originally pasted into it (e.g. a
    // FASTA source wrapped at ~70 characters) — .seq-copy-btn marks the
    // handful of buttons that copy an actual DNA/protein sequence, where
    // that should always collapse back into one continuous string, unlike
    // a free-text field's copy button (e.g. a description), which must
    // keep its real line breaks as typed.
    const text = btn.classList.contains("seq-copy-btn")
      ? target.value.replace(/\s+/g, "")
      : target.value;
    try {
      await copyTextToClipboard(text);
      btn.textContent = "Copied!";
    } catch (e) {
      btn.textContent = "Couldn't copy";
    }
    setTimeout(() => { btn.textContent = original; }, 1500);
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
  // The gRNA IDT step and the Homology Arm IDT step each only show THEIR
  // OWN uploads now — split by the structural primer_slot tag (Homology's
  // own slots are always "hom1".."hom6", gRNA's are plain "1".."4"), not
  // the same shared list rendered twice into both galleries like before.
  const cardHtml = (d) => `
    <div class="document-card" data-id="${d.id}">
      <div class="doc-name">${d.source_filename}</div>
      <div class="caption">${d.caption || "(no caption)"}</div>
      ${d.has_idt_data ? `<span class="badge">IDT data extracted</span>` : ""}
      <div class="doc-actions">
        <a class="view-pdf-link" href="${d.url}" target="_blank" rel="noopener">View PDF</a>
        <button type="button" class="remove-doc-btn" data-remove-id="${d.id}">Remove</button>
      </div>
    </div>
  `;
  const isHom = (d) => String(d.primer_slot || "").startsWith("hom");
  const galleries = [
    { id: "documentGallery", docs: documents.filter((d) => !isHom(d)) },
    { id: "homDocumentGallery", docs: documents.filter(isHom) },
  ];

  galleries.forEach(({ id, docs }) => {
    const gallery = el(id);
    if (!gallery) return;
    gallery.innerHTML = docs.map(cardHtml).join("");
    gallery.querySelectorAll(".remove-doc-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/runs/${runId}/documents/${btn.dataset.removeId}`, "DELETE");
        loadDocumentGallery();
      });
    });
  });
}

// One upload button per primer (8.1/8.2/8.3) instead of a single shared
// button + caption prompt — each tags its own upload with that primer's own
// registered name (or "Primer N" as a fallback), so there's no ambiguity
// about which .mhtml result belongs to which primer.
function captionForPrimerSlot(n) {
  const seq = el(`idtPrimer${n}`).value.trim();
  const label = seq && findPrimerLabel(seq);
  return label || `Primer ${n}`;
}

async function uploadDocumentFile(file, caption, btn, slot) {
  if (!file) return;
  const formData = new FormData();
  formData.append("file", file, file.name);
  formData.append("caption", caption || "");
  // Structural slot number (1-4), independent of the display caption/name —
  // that's how the SOP reliably tells "Primer 3 (confirmation)" apart from
  // "Primer 4 (lab primer)" regardless of what either is actually named.
  formData.append("primer_slot", slot != null ? String(slot) : "");

  const original = btn.textContent;
  btn.textContent = "Uploading and converting...";
  btn.disabled = true;
  let succeeded = false;
  try {
    const res = await fetch(`${API}/runs/${runId}/documents`, { method: "POST", body: formData });
    if (!res.ok) throw new Error((await res.json()).detail || "Upload failed");
    await loadDocumentGallery();
    succeeded = true;
  } catch (err) {
    el("documentGallery").innerHTML = `<span class="error">${err.message}</span>`;
  } finally {
    // Once a slot's first upload succeeds, relabel it "Reupload..." instead
    // of "Upload..." — so re-visiting this step later makes it obvious at a
    // glance which slots already have a file, instead of looking identical
    // to an empty slot (both only ever differed by the disabled/greyed-out
    // state during the upload itself, which is easy to miss).
    btn.textContent = succeeded ? original.replace(/^Upload\b/, "Reupload") : original;
    btn.disabled = false;
  }
}

let pendingUploadCaption = "";
let pendingUploadBtn = null;
let pendingUploadSlot = null;
async function triggerDocumentUpload(caption, btn, slot) {
  pendingUploadCaption = caption;
  pendingUploadBtn = btn;
  pendingUploadSlot = slot;
  if ("showOpenFilePicker" in window) {
    try {
      const [handle] = await window.showOpenFilePicker({
        types: [{ description: "MHTML page snapshot", accept: { "application/x-mimearchive": [".mhtml", ".mht"] } }],
      });
      const file = await handle.getFile();
      await uploadDocumentFile(file, caption, btn, slot);
      return;
    } catch (e) {
      if (e.name === "AbortError") return; // user cancelled the picker
      // any other failure (e.g. API unsupported at runtime) falls through
    }
  }
  el("documentFileInput").click();
}

[1, 2, 3, 4].forEach((n) => {
  el(`btnUploadDocumentP${n}`).addEventListener("click", () => {
    triggerDocumentUpload(captionForPrimerSlot(n), el(`btnUploadDocumentP${n}`), n);
  });
});

// Same pattern as the gRNA IDT step's 4 upload slots above, for the
// Homology Arm's own primers — 6 slots (Outer Fwd/Rev, Junction Fwd/Rev,
// Confirmation Fwd/Rev), one per primer actually generated in Step 9,
// tagged with a "hom1".."hom6" primer_slot (distinct from the gRNA step's
// plain "1".."4") purely so the two sets of uploads never collide; the SOP
// itself matches IDT data back to a primer by exact sequence (see
// sop_service.py's _idt_lookup), not by slot, for both phases, so this
// distinction is just bookkeeping, not something the SOP reads.
const HOM_PRIMER_SLOT_LABELS = {
  1: "Upstream Forward", 2: "Downstream Reverse",
  3: "Downstream Forward", 4: "Upstream Reverse",
  5: "Locus Specific Forward", 6: "Locus Specific Reverse",
};

function captionForHomPrimerSlot(n) {
  const seq = el(`homIdtPrimer${n}`).value.trim();
  const label = seq && findPrimerLabel(seq);
  return label || HOM_PRIMER_SLOT_LABELS[n] || `Homology Primer ${n}`;
}

[1, 2, 3, 4, 5, 6].forEach((n) => {
  el(`btnUploadHomDocumentP${n}`).addEventListener("click", () => {
    triggerDocumentUpload(captionForHomPrimerSlot(n), el(`btnUploadHomDocumentP${n}`), `hom${n}`);
  });
});

el("btnOpenHomIdt").addEventListener("click", () => {
  window.open("https://www.idtdna.com/pages/tools/oligoanalyzer", "_blank", "noopener");
});

el("documentFileInput").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  await uploadDocumentFile(file, pendingUploadCaption, pendingUploadBtn, pendingUploadSlot);
  e.target.value = "";
});

// ---- Refresh-restore: reconnect to the last run this browser created
// instead of always starting from the blank landing page. The run's own
// data survives a deploy/restart server-side (see store.py's disk
// persistence) — this is just the missing other half, remembering WHICH
// run to ask for. Scope: restores Step 1's project/reference fields, the
// pasted sequence, and the pipeline choice, then loads the Primer Set and
// document gallery in the background so Steps 6/8 are already correct if
// you jump back to them. It does NOT replay guide search/selection (Steps
// 3-5) or the Homology Arm builder — there's no re-playable snapshot of
// those to rebuild that UI from, only this run's final computed results
// (used by the SOP) — so that part of the flow gets redone against the
// SAME run rather than starting a new one.
function restoreLinks(containerId, links) {
  (links || []).forEach((l) => {
    if (!l.label && !l.url) return;
    addLinkRow(containerId);
    const row = el(containerId).lastElementChild;
    row.querySelector(".link-label").value = l.label || "";
    row.querySelector(".link-url").value = l.url || "";
  });
}

async function tryRestoreLastRun() {
  let savedId;
  try {
    savedId = localStorage.getItem(LAST_RUN_ID_KEY);
  } catch (e) {
    return; // storage blocked (private mode etc.) — nothing to restore from
  }
  if (!savedId) return;

  let run;
  try {
    run = await api(`/runs/${savedId}`);
  } catch (e) {
    // Run no longer exists server-side (e.g. its disk state never saved,
    // or was cleaned up) — drop the stale reference so this doesn't keep
    // failing silently on every future load.
    try { localStorage.removeItem(LAST_RUN_ID_KEY); } catch (e2) { /* ignore */ }
    return;
  }

  runId = savedId;
  hide("splashScreen");
  show("appLayout");
  selectPipeline(run.nuclease_family);
  show("step-target");

  el("employeeName").value = run.employee_name || "";
  el("projectCode").value = run.project_code || "";
  el("projectTitle").value = run.project_title || "";
  el("geneDescription").value = run.gene_description || "";
  restoreLinks("geneLinksContainer", run.gene_links);
  el("genbankId").value = run.genbank_id || "";
  el("proteinDescription").value = run.protein_description || "";
  restoreLinks("proteinLinksContainer", run.protein_links);
  el("proteinSequence").value = run.protein_sequence || "";
  el("approver").value = run.approver || "";
  el("reviewer").value = run.reviewer || "";
  el("projectGoal").value = run.project_goal || "";
  el("projectSummary").value = run.project_summary || "";
  el("strategy").value = run.strategy || "";
  el("referencePaper").value = run.reference_paper || "";
  el("antibioticMarker").value = run.antibiotic_marker || "";
  el("templateName").value = run.template_name || "";
  el("plasmidName").value = run.plasmid_name || "";
  el("glycerolStock").value = run.glycerol_stock || "";
  el("magentaGrnaReplaced").value = run.magenta_grna_replaced || "";
  el("magentaOrientationChecked").value = run.magenta_orientation_checked || "";
  el("magentaSixBpChecked").value = run.magenta_six_bp_checked || "";
  el("magentaAntibioticMarker").value = run.magenta_antibiotic_marker || "";
  el("magentaAnnealingTemp").value = run.magenta_annealing_temp || "";
  el("magentaSequencingPrimer").value = run.magenta_sequencing_primer || "";
  el("homAlignmentChecked").value = run.hom_alignment_checked || "";
  el("homParentPxStrain").value = run.hom_parent_px_strain || "";
  el("homAntibioticResistanceParent").value = run.hom_antibiotic_resistance_parent || "";
  el("homGrnaPlasmid").value = run.hom_grna_plasmid || "";
  el("homConstructGene").value = run.hom_construct_gene || "";
  el("homConstructPromoter").value = run.hom_construct_promoter || "";
  el("homConstructTerminator").value = run.hom_construct_terminator || "";
  el("homConstructHasAntibioticCassette").value = run.hom_construct_has_antibiotic_cassette || "";
  el("homConstructAntibioticCassetteMarker").value = run.hom_construct_antibiotic_cassette_marker || "";
  homDeletionManual = run.hom_deletion_manual || {};
  renderHomDeletionManualGrid();
  el("homStrategyDescription").value = run.hom_strategy_description || "";
  el("homPxStrainAmplification").value = run.hom_px_strain_amplification || "";
  el("homOtherExpectedPositive").value = run.hom_other_expected_positive || "";
  el("homOtherExpectedNegative").value = run.hom_other_expected_negative || "";
  el("homRestrictionDigestionConfirmation").value = run.hom_restriction_digestion_confirmation || "";
  el("homSequencingPrimersRegion").value = run.hom_sequencing_primers_region || "";
  el("homComment").value = run.hom_comment || "";
  el("homProjectFolderLink").value = run.hom_project_folder_link || "";
  homOverexprManual = run.hom_overexpr_manual || {};
  renderHomOverexprManualGrid();

  el("seqName").value = run.sequence_name || "target";
  el("sequence").value = run.sequence || "";

  const banner = el("restoredRunBanner");
  banner.innerHTML =
    `Restored your previous run (${run.run_id}) — continue from here, or
      <button type="button" id="btnStartNewRun" class="small-action-btn">Start a New Run</button> instead.`;
  banner.classList.remove("hidden");
  el("btnStartNewRun").addEventListener("click", () => {
    try { localStorage.removeItem(LAST_RUN_ID_KEY); } catch (e) { /* ignore */ }
    location.reload();
  });

  try { await loadPrimerSet(); } catch (e) { /* run may not have primers yet */ }
  try { await loadDocumentGallery(); } catch (e) { /* run may not have documents yet */ }
  refreshLiveSop();
}

tryRestoreLastRun();
