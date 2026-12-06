const state = {
  mode: "offline",
  rph: null,
  sessionId: null,
  sanitizedReflection: "",
  ilmuResult: null,
  mediaRecorder: null,
  recordingChunks: [],
};

const els = {
  healthPills: document.getElementById("health-pills"),
  btnOffline: document.getElementById("btn-mode-offline"),
  btnIlmu: document.getElementById("btn-mode-ilmu"),
  rphForm: document.getElementById("rph-form"),
  rphOutput: document.getElementById("rph-output"),
  rphEngineBadge: document.getElementById("rph-engine-badge"),
  btnExportDocx: document.getElementById("btn-export-docx"),
  btnExportPdf: document.getElementById("btn-export-pdf"),
  rawReflection: document.getElementById("raw-reflection"),
  sanitizedOutput: document.getElementById("sanitized-output"),
  pdpaMatches: document.getElementById("pdpa-matches"),
  pdpaCountBadge: document.getElementById("pdpa-count-badge"),
  voiceStatus: document.getElementById("voice-status"),
  btnRecord: document.getElementById("btn-record"),
  btnDemoVoice: document.getElementById("btn-demo-voice"),
  btnSanitize: document.getElementById("btn-sanitize"),
  btnIlmuRefine: document.getElementById("btn-ilmu-refine"),
  ilmuOutput: document.getElementById("ilmu-output"),
};

function setMode(mode) {
  state.mode = mode;
  if (mode === "offline") {
    els.btnOffline.classList.add("active");
    els.btnIlmu.classList.remove("active", "ilmu");
  } else {
    els.btnOffline.classList.remove("active");
    els.btnIlmu.classList.add("active", "ilmu");
  }
}

els.btnOffline.addEventListener("click", () => setMode("offline"));
els.btnIlmu.addEventListener("click", () => setMode("ilmu"));

async function loadHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    const ollamaPill = data.ollama?.online
      ? `<span class="pill pill-ok">Ollama: Online (${data.ollama.target_model})</span>`
      : `<span class="pill pill-warn">Ollama: Offline (DSKP Engine Aktif)</span>`;
    const ragPill = `<span class="pill pill-ok">DSKP: ${data.dskp_chunks_indexed} | Buku Teks: ${data.textbook_chunks_indexed || 0}</span>`;
    const whisperPill = data.whisper_available
      ? `<span class="pill pill-ok">Whisper: ${data.whisper_model}</span>`
      : `<span class="pill pill-muted">STT: Edge Demo</span>`;
    const ilmuPill = data.ilmu_configured
      ? `<span class="pill pill-ok">ILMU API: Configured</span>`
      : `<span class="pill pill-warn">ILMU: Demo Simulation</span>`;
    els.healthPills.innerHTML = `${ollamaPill}${ragPill}${whisperPill}${ilmuPill}`;
  } catch (err) {
    els.healthPills.innerHTML = `<span class="pill pill-warn">Backend tidak dapat dicapai</span>`;
  }
}

function renderRPH(rph) {
  els.rphOutput.classList.remove("empty-state");
  els.rphEngineBadge.textContent = `Enjin: ${rph.engine}`;
  els.btnExportDocx.disabled = false;
  els.btnExportPdf.disabled = false;

  const list = (items) => `<ul>${items.map((i) => `<li>${i}</li>`).join("")}</ul>`;
  els.rphOutput.innerHTML = `
    <table class="rph-table">
      <tr><th>Subjek / Tingkatan</th><td>${rph.subjek} (${rph.tingkatan_tahun}) — Kelas ${rph.kelas}</td></tr>
      <tr><th>Tema &amp; Tajuk</th><td>${rph.tema} — <strong>${rph.tajuk}</strong></td></tr>
      <tr><th>Standard Kandungan</th><td><strong>${rph.sk_kod}</strong>: ${rph.sk_teks}</td></tr>
      <tr><th>Standard Pembelajaran</th><td><strong>${rph.sp_kod}</strong>: ${rph.sp_teks}</td></tr>
      <tr><th>Objektif Pembelajaran</th><td>${list(rph.objektif_pembelajaran)}</td></tr>
      <tr><th>Kriteria Kejayaan</th><td>${list(rph.kriteria_kejayaan)}</td></tr>
      <tr><th>Aktiviti PdP</th><td>
        <strong>Permulaan:</strong>${list(rph.aktiviti_pdp.permulaan)}
        <strong>Perkembangan:</strong>${list(rph.aktiviti_pdp.perkembangan)}
        <strong>Penutup:</strong>${list(rph.aktiviti_pdp.penutup)}
      </td></tr>
      <tr><th>BBM / EMK / KBAT</th><td>
        <div><strong>BBM:</strong> ${rph.bbm.join(", ")}</div>
        <div><strong>EMK:</strong> ${rph.emk.join(", ")}</div>
        <div><strong>KBAT:</strong> ${rph.kbat.join(" | ")}</div>
      </td></tr>
      <tr><th>PAK 21 &amp; Mod</th><td>
        <div><strong>Mod Pembelajaran:</strong> ${(rph.mod_pembelajaran || []).join(", ")}</div>
        <div><strong>PAK 21 (6K):</strong> ${(rph.pak21_6k || []).join(", ")}</div>
        <div><strong>Strategi PAK 21:</strong> ${(rph.strategi_pak21 || []).join(", ")}</div>
      </td></tr>
      <tr><th>Penilaian &amp; PBD</th><td>
        <div><strong>Kaedah:</strong> ${(rph.penilaian_jenis || []).join(", ")}</div>
        <div>TP1–2: ${rph.pentaksiran_pbd.tp1_tp2} | TP3–4: ${rph.pentaksiran_pbd.tp3_tp4} | TP5–6: ${rph.pentaksiran_pbd.tp5_tp6}</div>
      </td></tr>
    </table>
  `;
}

async function generateRPH(e) {
  if (e) e.preventDefault();
  els.rphOutput.innerHTML = "Menjana Borang RPH berpandukan DSKP tempatan...";
  const payload = {
    subjek: document.getElementById("subjek").value,
    tingkatan_tahun: document.getElementById("tingkatan").value,
    kelas: document.getElementById("kelas").value,
    bil_murid: Number(document.getElementById("bil_murid").value) || 30,
    sp_kod: document.getElementById("sp_kod").value.trim() || null,
    topik_fokus: document.getElementById("topik_fokus").value.trim(),
    mode: state.mode,
  };
  const res = await fetch("/api/rph/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  state.rph = data;
  renderRPH(data);
  loadHistory();
}

async function loadHistory() {
  try {
    const res = await fetch("/api/rph/history?limit=15");
    const items = await res.json();
    const sel = document.getElementById("rph-history-select");
    if (!sel) return;
    sel.innerHTML = `<option value="">-- Sejarah RPH Tersimpan (${items.length}) --</option>` +
      items.map((it) => `<option value="${it.id}">${it.tarikh} | ${it.subjek} (${it.tingkatan_tahun}) — ${it.sp_kod} ${it.tajuk}</option>`).join("");
  } catch (err) {
    // ignore offline/startup race
  }
}

document.getElementById("btn-load-history").addEventListener("click", async () => {
  const id = document.getElementById("rph-history-select").value;
  if (!id) return;
  const res = await fetch(`/api/rph/${id}`);
  if (!res.ok) return;
  const data = await res.json();
  state.rph = data;
  renderRPH(data);
});

els.rphForm.addEventListener("submit", generateRPH);

document.getElementById("textbook-file").addEventListener("change", async (ev) => {
  const file = ev.target.files?.[0];
  if (!file) return;
  els.rphEngineBadge.textContent = `Mengindeks Buku Teks: ${file.name}...`;
  const form = new FormData();
  form.append("file", file);
  form.append("subjek", document.getElementById("subjek").value);
  form.append("tingkatan_tahun", document.getElementById("tingkatan").value);
  const res = await fetch("/api/textbook/ingest-pdf", { method: "POST", body: form });
  const data = await res.json();
  els.rphEngineBadge.textContent = `Buku Teks diindeks (${data.ingested_chunks} bahagian)`;
  loadHealth();
loadHistory();
});

async function runSanitizer() {
  const text = els.rawReflection.value;
  const res = await fetch("/api/pdpa/sanitize", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, session_id: state.sessionId }),
  });
  const data = await res.json();
  state.sessionId = data.session_id;
  state.sanitizedReflection = data.sanitized_text;
  els.sanitizedOutput.textContent = data.sanitized_text;
  els.pdpaCountBadge.textContent = `${data.pii_count} PII Ditokenkan`;
  els.pdpaMatches.innerHTML = data.matches
    .map((m) => `<span class="token-chip">${m.token} ← ${m.original} (${m.entity_type})</span>`)
    .join("");
  return data;
}

els.btnSanitize.addEventListener("click", runSanitizer);

els.btnDemoVoice.addEventListener("click", async () => {
  els.voiceStatus.textContent = "Memproses audio Rojak tempatan...";
  const form = new FormData();
  form.append(
    "demo_text",
    "Kelas 2 Bestari hari ni 25 orang faham, 5 orang lagi macam Ahmad Zulkifli masih keliru tajuk ketumpatan."
  );
  if (state.sessionId) form.append("session_id", state.sessionId);
  const res = await fetch("/api/voice/transcribe", { method: "POST", body: form });
  const data = await res.json();
  state.sessionId = data.session_id;
  state.sanitizedReflection = data.sanitized_transcript;
  els.rawReflection.value = data.transcript;
  els.sanitizedOutput.textContent = data.sanitized_transcript;
  els.pdpaCountBadge.textContent = `${data.matches.length} PII Ditokenkan`;
  els.pdpaMatches.innerHTML = data.matches
    .map((m) => `<span class="token-chip">${m.token} ← ${m.original} (${m.entity_type})</span>`)
    .join("");
  els.voiceStatus.textContent = `Selesai (${data.engine})`;
});

els.btnRecord.addEventListener("click", async () => {
  if (state.mediaRecorder && state.mediaRecorder.state === "recording") {
    state.mediaRecorder.stop();
    els.btnRecord.textContent = "Rakam Suara (Mic)";
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    state.recordingChunks = [];
    const recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (ev) => {
      if (ev.data.size > 0) state.recordingChunks.push(ev.data);
    };
    recorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      const blob = new Blob(state.recordingChunks, { type: "audio/webm" });
      const form = new FormData();
      form.append("audio", blob, "reflection.webm");
      if (state.sessionId) form.append("session_id", state.sessionId);
      els.voiceStatus.textContent = "Transkripsi tempatan...";
      const res = await fetch("/api/voice/transcribe", { method: "POST", body: form });
      const data = await res.json();
      state.sessionId = data.session_id;
      state.sanitizedReflection = data.sanitized_transcript;
      els.rawReflection.value = data.transcript;
      els.sanitizedOutput.textContent = data.sanitized_transcript;
      els.pdpaMatches.innerHTML = data.matches
        .map((m) => `<span class="token-chip">${m.token} ← ${m.original} (${m.entity_type})</span>`)
        .join("");
      els.voiceStatus.textContent = `Selesai (${data.engine})`;
    };
    state.mediaRecorder = recorder;
    recorder.start();
    els.btnRecord.textContent = "Henti Rakaman";
    els.voiceStatus.textContent = "Sedang merakam...";
  } catch (err) {
    els.voiceStatus.textContent = "Mikrofon tiada akses — guna Uji Klip Rojak Demo.";
  }
});

async function runIlmuRefine() {
  if (!state.sanitizedReflection) {
    await runSanitizer();
  }
  els.ilmuOutput.classList.remove("empty-state");
  els.ilmuOutput.innerHTML = "Menyegerak muatan PDPA-selamat ke ILMU Sovereign Cloud...";
  const payload = {
    sanitized_reflection: state.sanitizedReflection,
    subjek: state.rph?.subjek || document.getElementById("subjek").value,
    tingkatan_tahun: state.rph?.tingkatan_tahun || document.getElementById("tingkatan").value,
    tajuk: state.rph?.tajuk || document.getElementById("topik_fokus").value,
    sk_kod: state.rph?.sk_kod || "1.2",
    sp_kod: state.rph?.sp_kod || "1.2.1",
    session_id: state.sessionId,
    allow_cloud: state.mode === "ilmu",
    bil_murid_pemulihan: 5,
  };
  const res = await fetch("/api/ilmu/refine", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  state.ilmuResult = data;

  els.ilmuOutput.innerHTML = `
    <div class="muted-text">Enjin: <strong>${data.engine}</strong> • PDPA Verified: <strong>${data.pdpa_verified_clean ? "YA" : "TIDAK"}</strong></div>
    <div class="worksheet-card">
      <h4>Refleksi Rasmi Guru Besar (Output ILMU Cloud)</h4>
      <p>${data.refleksi_rasmi_guru_besar}</p>
      <h4>Paparan Tempatan (Nyah-Token di PC Guru)</h4>
      <p>${data.refleksi_tempatan_nyah_token || ""}</p>
      <h4>Cadangan PBD</h4>
      <p>${data.cadangan_pbd}</p>
    </div>
    <div class="worksheet-card">
      <h4>Latihan Pemulihan Berfokus (${data.latihan_pemulihan.length} Soalan)</h4>
      ${data.latihan_pemulihan
        .map((q) => `<p><strong>${q.no}.</strong> ${q.soalan}<br/><span class="muted-text">Panduan: ${q.panduan_guru}</span></p>`)
        .join("")}
    </div>
  `;
}

els.btnIlmuRefine.addEventListener("click", runIlmuRefine);

async function downloadExport(format) {
  if (!state.rph) return;
  const res = await fetch(`/api/export/${format}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rph: state.rph, ilmu_result: state.ilmuResult }),
  });
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `RPH_${state.rph.subjek}_${state.rph.sp_kod}.${format}`;
  a.click();
  URL.revokeObjectURL(url);
}

els.btnExportDocx.addEventListener("click", () => downloadExport("docx"));
els.btnExportPdf.addEventListener("click", () => downloadExport("pdf"));

// 3-Minute Live Demo Buttons
document.getElementById("demo-step-1").addEventListener("click", async () => {
  setMode("offline");
  document.getElementById("subjek").value = "Sains";
  document.getElementById("tingkatan").value = "Tingkatan 2";
  document.getElementById("sp_kod").value = "1.2.1";
  document.getElementById("topik_fokus").value = "Ketumpatan";
  await generateRPH();
});

document.getElementById("demo-step-2").addEventListener("click", async () => {
  setMode("offline");
  els.btnDemoVoice.click();
});

document.getElementById("demo-step-3").addEventListener("click", async () => {
  setMode("ilmu");
  await runIlmuRefine();
});

loadHealth();
loadHistory();
