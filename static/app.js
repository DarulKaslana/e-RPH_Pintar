const state = {
  mode: "offline",
  rph: null,
  sessionId: null,
  sanitizedReflection: "",
  ilmuResult: null,
};

const els = {
  healthPills: document.getElementById("health-pills"),
  btnOffline: document.getElementById("btn-mode-offline"),
  btnIlmu: document.getElementById("btn-mode-ilmu"),
  subjek: document.getElementById("subjek"),
  tingkatan: document.getElementById("tingkatan"),
  skSelect: document.getElementById("sk-select"),
  spKod: document.getElementById("sp_kod"),
  rphForm: document.getElementById("rph-form"),
  rphOutput: document.getElementById("rph-output"),
  rphEngineBadge: document.getElementById("rph-engine-badge"),
  btnExportDocx: document.getElementById("btn-export-docx"),
  btnExportPdf: document.getElementById("btn-export-pdf"),
  btnIlmuRefine: document.getElementById("btn-ilmu-refine"),
  ilmuOutput: document.getElementById("ilmu-output"),
  tgModal: document.getElementById("telegram-modal"),
};

function animateCounters() {
  document.querySelectorAll(".impact-num[data-count]").forEach((el) => {
    const target = Number(el.dataset.count) || 0;
    const suffix = el.dataset.suffix || "";
    const duration = 700;
    const start = performance.now();
    function tick(now) {
      const p = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.round(target * eased).toLocaleString() + suffix;
      if (p < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  });
}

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

// Telegram modal
document.getElementById("btn-open-telegram").addEventListener("click", () => {
  els.tgModal.classList.add("open");
  els.tgModal.setAttribute("aria-hidden", "false");
});
document.getElementById("btn-close-telegram").addEventListener("click", () => {
  els.tgModal.classList.remove("open");
  els.tgModal.setAttribute("aria-hidden", "true");
});
els.tgModal.addEventListener("click", (e) => {
  if (e.target === els.tgModal) {
    els.tgModal.classList.remove("open");
    els.tgModal.setAttribute("aria-hidden", "true");
  }
});

async function loadHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    const ollamaPill = data.ollama?.online
      ? `<span class="pill pill-ok">Ollama: Aktif (${data.ollama.target_model})</span>`
      : `<span class="pill pill-ok">Sedia Luar Talian (Enjin DSKP)</span>`;
    const ragPill = `<span class="pill pill-ok">DSKP: ${data.dskp_chunks_indexed} | Buku Teks: ${data.textbook_chunks_indexed || 0}</span>`;
    const ilmuPill = data.ilmu_configured
      ? `<span class="pill pill-ok">ILMU Cloud: Bersedia</span>`
      : `<span class="pill pill-warn">ILMU: Mod Simulasi</span>`;
    els.healthPills.innerHTML = `${ollamaPill}${ragPill}${ilmuPill}`;
  } catch (err) {
    els.healthPills.innerHTML = `<span class="pill pill-warn">Pelayan luar talian</span>`;
  }
}

async function loadSKOptions() {
  const subjek = els.subjek.value;
  const tingkatan = els.tingkatan.value;
  els.skSelect.innerHTML = `<option value="">Memuatkan Standard Kandungan...</option>`;
  try {
    const res = await fetch(
      `/api/dskp/sk-options?subjek=${encodeURIComponent(subjek)}&tingkatan_tahun=${encodeURIComponent(tingkatan)}`
    );
    const items = await res.json();
    if (!items.length) {
      els.skSelect.innerHTML = `<option value="">(Tiada senarai SK — masukkan kod/topik di bawah)</option>`;
      return;
    }
    els.skSelect.innerHTML =
      `<option value="">-- Pilih Standard Kandungan (${items.length}) --</option>` +
      items.map((it) => `<option value="${it.sk_kod}">${it.sk_kod} — ${it.label}</option>`).join("");
  } catch (err) {
    els.skSelect.innerHTML = `<option value="">Gagal memuatkan SK</option>`;
  }
}

els.subjek.addEventListener("change", loadSKOptions);
els.tingkatan.addEventListener("change", () => {
  loadSKOptions();
  const kelasEl = document.getElementById("kelas");
  const m = els.tingkatan.value.match(/\d+/);
  if (kelasEl && m) {
    const yr = m[0];
    const cur = kelasEl.value.trim();
    if (!cur || /^\d+$/.test(cur) || cur === "5 Ibnu Sina") {
      kelasEl.value = `${yr} `;
    } else if (/^\d+\s+/.test(cur)) {
      kelasEl.value = cur.replace(/^\d+/, yr);
    } else {
      kelasEl.value = `${yr} ${cur}`;
    }
  }
});
els.skSelect.addEventListener("change", () => {
  if (els.skSelect.value) {
    els.spKod.value = els.skSelect.value;
  }
});

function hasMark(arr, keyword) {
  return (arr || []).some((item) => item.toLowerCase().includes(keyword.toLowerCase())) ? "/" : "";
}

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function renderRPH(rph) {
  els.rphOutput.classList.remove("empty-state");
  els.rphEngineBadge.textContent = `Enjin: ${rph.engine}`;
  els.btnExportDocx.disabled = false;
  els.btnExportPdf.disabled = false;

  const isEn = ["bahasa inggeris", "english"].includes((rph.subjek || "").trim().toLowerCase());
  const L = isEn
    ? {
        year: "Year / Class", time: "Time", day: "Day", date: "Date",
        mode: "Learning Mode", disc: "Discussion", ict: "ICT", grp: "Group Work",
        out: "Outdoor Learning", hots: "HOTS", others: "Others :",
        sk: "Content Standard", sp: "Learning Standard", c6: "21st Century Skills (6C)",
        comm: "Communication", creat: "Creativity", collab: "Collaboration",
        crit: "Critical Thinking", citz: "Citizenship", char: "Character",
        obj: "Learning Objectives", kk: "Success Criteria",
        mv: "21st Century (Moral Values)", strat: "21st Century Strategy",
        akt: "Teaching & Learning Activities", emk: "Cross-Curricular Elements (EMK)",
        assess: "Assessment", bbm: "Teaching Aids", tb: "Textbook", web: "Website",
        cd: "Interactive CD", pbd: "PBD (Observation)", hw: "Homework",
        ex: "Written Exercise", prac: "Practical", ref: "Reflection / Notes", att: "Attendance",
        pre: "Set Induction:", mid: "Steps 1 & 2 (Development):", end: "Closure:",
      }
    : {
        year: "Darjah / Tahun", time: "Masa", day: "Hari", date: "Tarikh",
        mode: "Mod Pembelajaran", disc: "Perbincangan", ict: "TMK", grp: "Kerja Kumpulan",
        out: "Luar bilik darjah", hots: "KBAT", others: "Lain-lain :",
        sk: "Standard Kandungan", sp: "Standard Pembelajaran", c6: "Pembelajaran Abad ke 21 (6K)",
        comm: "Komunikasi", creat: "Kreativiti", collab: "Kolaborasi",
        crit: "Kritis", citz: "Kewarganegaraan", char: "Karakter",
        obj: "Objektif Pembelajaran", kk: "Kriteria Kejayaan",
        mv: "PAK 21 (1N-Nilai Murni)", strat: "Strategi PAK 21",
        akt: "Aktiviti PdPc", emk: "EMK (Elemen Merentas Kurikulum)",
        assess: "Penilaian", bbm: "Media Bantu Mengajar", tb: "Buku Teks", web: "Laman Web",
        cd: "CD Interaktif", pbd: "PBD (Pemerhatian)", hw: "Kerja Rumah",
        ex: "Latihan Bertulis", prac: "Amali", ref: "Refleksi / Catatan", att: "Kehadiran",
        pre: "Set Induksi:", mid: "Langkah 1 & 2 (Perkembangan):", end: "Penutup:",
      };

  const tick = (group, key, fallback = false) => {
    const arr =
      group === "mod" ? rph.mod_pembelajaran :
      group === "6k" ? rph.pak21_6k :
      rph.penilaian_jenis;
    const mark = hasMark(arr, key) || (fallback ? "/" : "");
    return `<td class="tick-cell" data-group="${group}" data-key="${escapeHtml(key)}">${mark}</td>`;
  };

  const linesHtml = (items) => items.map((x) => `• ${escapeHtml(x)}`).join("<br/>");
  const otherBbm = (rph.bbm || []).filter(
    (b) => !b.toLowerCase().includes("buku teks") && !b.toLowerCase().includes("textbook")
  );
  const hadirText = rph.kehadiran_hadir != null ? `${rph.kehadiran_hadir} / ${rph.bil_murid}` : `____ / ${rph.bil_murid}`;

  els.rphOutput.innerHTML = `
    <table class="borang-sheet">
      <tr><td colspan="8" class="borang-banner-1">${escapeHtml(rph.subjek.toUpperCase())}</td></tr>
      <tr><td colspan="8" class="borang-banner-2">${escapeHtml(rph.tema.toUpperCase())} : ${escapeHtml(rph.tajuk.toUpperCase())}</td></tr>
      <tr>
        <td class="borang-label">${L.year}</td>
        <td>${escapeHtml(rph.tingkatan_tahun)} (${escapeHtml(rph.kelas)})</td>
        <td class="borang-label">${L.time}</td>
        <td>${escapeHtml(rph.masa)}</td>
        <td colspan="4" class="borang-subhead">${L.mode}</td>
      </tr>
      <tr>
        <td class="borang-label">${L.day}</td>
        <td>${escapeHtml(rph.hari || "")}</td>
        <td class="borang-label">${L.date}</td>
        <td>${escapeHtml(rph.tarikh)}</td>
        <td>${L.disc}</td>${tick("mod", isEn ? "Discussion" : "Perbincangan")}
        <td>${L.ict}</td>${tick("mod", isEn ? "ICT" : "TMK")}
      </tr>
      <tr>
        <td rowspan="2" class="borang-label">${L.sk}</td>
        <td rowspan="2" colspan="3"><strong>${escapeHtml(rph.sk_kod)}</strong> ${escapeHtml(rph.sk_teks)}</td>
        <td>${L.grp}</td>${tick("mod", isEn ? "Group" : "Kerja Kumpulan")}
        <td>iThink</td>${tick("mod", "iThink")}
      </tr>
      <tr>
        <td>${L.out}</td>${tick("mod", isEn ? "Outdoor" : "Luar")}
        <td>${L.hots}</td>${tick("mod", isEn ? "HOTS" : "KBAT")}
      </tr>
      <tr>
        <td rowspan="2" class="borang-label">${L.sp}</td>
        <td rowspan="2" colspan="3">${
          rph.sp_teks.startsWith("Murid boleh:") || rph.sp_teks.startsWith("Pupils can:")
            ? escapeHtml(rph.sp_teks).replaceAll("\n", "<br/>")
            : `<strong>${escapeHtml(rph.sp_kod)}</strong> ${escapeHtml(rph.sp_teks)}`
        }</td>
        <td colspan="4">${L.others}</td>
      </tr>
      <tr><td colspan="4" class="borang-subhead">${L.c6}</td></tr>
      <tr>
        <td rowspan="3" class="borang-label">${L.obj}</td>
        <td rowspan="3" colspan="3" contenteditable="true" data-edit="obj">${linesHtml(rph.objektif_pembelajaran)}</td>
        <td>${L.comm}</td>${tick("6k", isEn ? "Communication" : "Komunikasi")}
        <td>${L.creat}</td>${tick("6k", isEn ? "Creativity" : "Kreativiti")}
      </tr>
      <tr>
        <td>${L.collab}</td>${tick("6k", isEn ? "Collaboration" : "Kolaborasi")}
        <td>${L.crit}</td>${tick("6k", isEn ? "Critical" : "Kritis")}
      </tr>
      <tr>
        <td>${L.citz}</td>${tick("6k", isEn ? "Citizenship" : "Kewarganegaraan")}
        <td>${L.char}</td>${tick("6k", isEn ? "Character" : "Karakter")}
      </tr>
      <tr>
        <td rowspan="4" class="borang-label">${L.kk}</td>
        <td rowspan="4" colspan="3" contenteditable="true" data-edit="kk">${linesHtml(rph.kriteria_kejayaan)}</td>
        <td colspan="4" class="borang-subhead">${L.mv}</td>
      </tr>
      <tr><td colspan="4">${escapeHtml((rph.nilai_murni || []).join(", "))}</td></tr>
      <tr><td colspan="4" class="borang-subhead">${L.strat}</td></tr>
      <tr><td colspan="4">${escapeHtml((rph.strategi_pak21 || []).join(", "))}</td></tr>
      <tr>
        <td rowspan="3" class="borang-label">${L.akt}</td>
        <td rowspan="3" colspan="3">
          <strong>${L.pre}</strong><div contenteditable="true" data-edit="permulaan">${linesHtml(rph.aktiviti_pdp.permulaan)}</div>
          <strong>${L.mid}</strong><div contenteditable="true" data-edit="perkembangan">${linesHtml(rph.aktiviti_pdp.perkembangan)}</div>
          <strong>${L.end}</strong><div contenteditable="true" data-edit="penutup">${linesHtml(rph.aktiviti_pdp.penutup)}</div>
        </td>
        <td colspan="4" class="borang-subhead">${L.emk}</td>
      </tr>
      <tr><td colspan="4">${escapeHtml((rph.emk || []).join(", "))}</td></tr>
      <tr><td colspan="4" class="borang-subhead">${L.assess}</td></tr>
      <tr>
        <td rowspan="2" class="borang-label">${L.bbm}</td>
        <td>${L.tb}</td><td class="tick-cell">/</td><td>${L.web}</td>
        <td>${L.pbd}</td>${tick("penilaian", "PBD", true)}
        <td>${L.hw}</td>${tick("penilaian", isEn ? "Homework" : "Kerja Rumah")}
      </tr>
      <tr>
        <td>${L.cd}</td><td class="tick-cell"></td><td>${escapeHtml(otherBbm.slice(0, 2).join(", "))}</td>
        <td>${L.ex}</td>${tick("penilaian", isEn ? "Written" : "Latihan")}
        <td>${L.prac}</td>${tick("penilaian", isEn ? "Practical" : "Amali")}
      </tr>
      <tr>
        <td class="borang-label">${L.ref}</td>
        <td colspan="3" style="height: 44px;"></td>
        <td colspan="2" class="borang-subhead">${L.att}</td>
        <td colspan="2"><strong>${hadirText}</strong></td>
      </tr>
    </table>
  `;

  // Interactive '/' toggles
  els.rphOutput.querySelectorAll(".tick-cell[data-group]").forEach((td) => {
    td.addEventListener("click", () => {
      const grp = td.dataset.group;
      const key = td.dataset.key;
      const list =
        grp === "mod" ? state.rph.mod_pembelajaran :
        grp === "6k" ? state.rph.pak21_6k :
        state.rph.penilaian_jenis;
      const idx = list.findIndex((x) => x.toLowerCase().includes(key.toLowerCase()));
      if (idx >= 0) {
        list.splice(idx, 1);
        td.textContent = "";
      } else {
        list.push(key);
        td.textContent = "/";
      }
      td.classList.remove("pop");
      void td.offsetWidth;
      td.classList.add("pop");
    });
  });

  // Sync inline edits back to state.rph before export
  const parseLines = (el) =>
    el.innerText
      .split("\n")
      .map((s) => s.replace(/^•\s*/, "").trim())
      .filter(Boolean);

  els.rphOutput.querySelectorAll("[data-edit]").forEach((el) => {
    el.addEventListener("input", () => {
      const kind = el.dataset.edit;
      const lines = parseLines(el);
      if (kind === "obj") state.rph.objektif_pembelajaran = lines;
      else if (kind === "kk") state.rph.kriteria_kejayaan = lines;
      else if (kind === "permulaan") state.rph.aktiviti_pdp.permulaan = lines;
      else if (kind === "perkembangan") state.rph.aktiviti_pdp.perkembangan = lines;
      else if (kind === "penutup") state.rph.aktiviti_pdp.penutup = lines;
    });
  });
}

async function generateRPH(e) {
  if (e) e.preventDefault();
  els.rphOutput.classList.remove("empty-state");
  els.rphOutput.innerHTML = `<div class="skeleton-loading"></div>`;
  const payload = {
    subjek: els.subjek.value,
    tingkatan_tahun: els.tingkatan.value,
    kelas: document.getElementById("kelas").value,
    tarikh: document.getElementById("tarikh").value || new Date().toISOString().slice(0, 10),
    masa: document.getElementById("masa").value.trim() || "08:00 - 09:00",
    bil_murid: Number(document.getElementById("bil_murid").value) || 30,
    kehadiran_hadir: document.getElementById("kehadiran_hadir").value.trim()
      ? Number(document.getElementById("kehadiran_hadir").value)
      : null,
    sp_kod: els.spKod.value.trim() || null,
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

els.rphForm.addEventListener("submit", generateRPH);

async function loadHistory() {
  try {
    const res = await fetch("/api/rph/history?limit=15");
    const items = await res.json();
    const sel = document.getElementById("rph-history-select");
    if (!sel) return;
    sel.innerHTML = `<option value="">-- Sejarah RPH Tersimpan (${items.length}) --</option>` +
      items.map((it) => `<option value="${it.id}">${it.tarikh} | ${it.subjek} (${it.tingkatan_tahun}) — ${it.sp_kod} ${it.tajuk}</option>`).join("");
  } catch (err) {
    // ignore startup race
  }
}

async function loadRphById(id) {
  const res = await fetch(`/api/rph/${id}`);
  if (!res.ok) return;
  const data = await res.json();
  state.rph = data;
  renderRPH(data);
}

document.getElementById("btn-load-history").addEventListener("click", () => {
  const id = document.getElementById("rph-history-select").value;
  if (id) loadRphById(id);
});

document.getElementById("textbook-file").addEventListener("change", async (ev) => {
  const file = ev.target.files?.[0];
  if (!file) return;
  els.rphEngineBadge.textContent = `Mengindeks Buku Teks: ${file.name}...`;
  const form = new FormData();
  form.append("file", file);
  form.append("subjek", els.subjek.value);
  form.append("tingkatan_tahun", els.tingkatan.value);
  const res = await fetch("/api/textbook/ingest-pdf", { method: "POST", body: form });
  const data = await res.json();
  els.rphEngineBadge.textContent = `Buku Teks diindeks (${data.ingested_chunks} bahagian)`;
  loadHealth();
});

async function runIlmuRefine() {
  const subjek = state.rph?.subjek || els.subjek.value;
  const tajuk = state.rph?.tajuk || document.getElementById("topik_fokus").value;
  if (!state.sanitizedReflection) {
    state.sanitizedReflection = `PdP ${subjek} ([KELAS_01]) bagi tajuk ${tajuk} berjalan lancar; 5 orang murid ([MURID_01]) memerlukan latihan pemulihan.`;
  }
  els.ilmuOutput.classList.remove("empty-state");
  els.ilmuOutput.innerHTML = `<div class="skeleton-loading"></div>`;
  const payload = {
    sanitized_reflection: state.sanitizedReflection,
    subjek,
    tingkatan_tahun: state.rph?.tingkatan_tahun || els.tingkatan.value,
    tajuk,
    sk_kod: state.rph?.sk_kod || "5.1",
    sp_kod: state.rph?.sp_kod || "5.1.1",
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
    <div class="muted-text">Enjin: <strong>${escapeHtml(data.engine)}</strong> • PDPA Verified: <strong>${data.pdpa_verified_clean ? "YA" : "TIDAK"}</strong></div>
    <div class="worksheet-card">
      <h4>Refleksi Rasmi Guru Besar (Output ILMU Cloud)</h4>
      <p>${escapeHtml(data.refleksi_rasmi_guru_besar)}</p>
      <h4>Cadangan PBD</h4>
      <p>${escapeHtml(data.cadangan_pbd)}</p>
    </div>
    <div class="worksheet-card">
      <h4>Latihan Pemulihan Berfokus (${data.latihan_pemulihan.length} Soalan)</h4>
      ${data.latihan_pemulihan
        .map((q) => `<p><strong>${q.no}.</strong> ${escapeHtml(q.soalan)}<br/><span class="muted-text">Panduan: ${escapeHtml(q.panduan_guru)}</span></p>`)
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

// Quick Action Buttons (follow current form inputs)
document.getElementById("demo-step-1").addEventListener("click", async () => {
  setMode("offline");
  await generateRPH();
});

document.getElementById("demo-step-3").addEventListener("click", async () => {
  setMode("ilmu");
  await runIlmuRefine();
});

const tarikhInput = document.getElementById("tarikh");
if (tarikhInput && !tarikhInput.value) {
  tarikhInput.value = new Date().toISOString().slice(0, 10);
}

animateCounters();
loadHealth();
loadSKOptions();
loadHistory();
