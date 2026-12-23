(() => {
  const cfg = window.APP_DOWNLOAD_CONFIG || {};

  // Populate configured metadata & links
  const versionEl = document.getElementById("header-version");
  if (versionEl && cfg.version) versionEl.textContent = cfg.version;

  const heroExeSize = document.getElementById("hero-exe-size");
  const cardExeSize = document.getElementById("card-exe-size");
  if (cfg.exeSize) {
    if (heroExeSize) heroExeSize.textContent = cfg.exeSize;
    if (cardExeSize) cardExeSize.textContent = cfg.exeSize;
  }

  const shaEl = document.getElementById("exe-sha256");
  if (shaEl && cfg.exeSha256) shaEl.textContent = cfg.exeSha256;

  const portableSize = document.getElementById("card-portable-size");
  if (portableSize && cfg.portableSize) {
    portableSize.textContent = cfg.portableSize;
  }

  for (const id of ["hero-download-exe", "card-download-exe"]) {
    const link = document.getElementById(id);
    if (link && cfg.exeUrl) {
      link.setAttribute("href", cfg.exeUrl);
    }
  }

  // Portable ZIP button & modal
  const modal = document.getElementById("info-modal");
  const modalClose = document.getElementById("modal-close");
  const portableBtn = document.getElementById("card-download-portable");

  if (portableBtn) {
    portableBtn.addEventListener("click", () => {
      if (cfg.portableZipUrl) {
        window.location.href = cfg.portableZipUrl;
      } else if (modal) {
        modal.hidden = false;
      }
    });
  }

  if (modalClose && modal) {
    modalClose.addEventListener("click", () => {
      modal.hidden = true;
    });
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.hidden = true;
    });
  }

  // Copy buttons
  document.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const targetId = btn.getAttribute("data-copy-target");
      const target = targetId ? document.getElementById(targetId) : null;
      if (!target) return;

      const text = target.textContent.trim();
      try {
        await navigator.clipboard.writeText(text);
        const orig = btn.textContent;
        btn.textContent = "Copied!";
        setTimeout(() => {
          btn.textContent = orig;
        }, 1500);
      } catch {
        // Fallback selection if clipboard API is unavailable
        const range = document.createRange();
        range.selectNodeContents(target);
        const sel = window.getSelection();
        if (sel) {
          sel.removeAllRanges();
          sel.addRange(range);
        }
      }
    });
  });

  // Interactive Hero Desktop App Preview
  const sampleVideos = [
    { pos: 1, title: "01. Course Introduction & Setup", dur: "06:14", available: true },
    { pos: 2, title: "02. Variables, Types & Strings", dur: "14:40", available: true },
    { pos: 3, title: "03. [Private video]", dur: "--:--", available: false },
    { pos: 4, title: "04. Functions & Modules", dur: "18:05", available: true },
    { pos: 5, title: "05. Building a Real CLI Project", dur: "24:12", available: true }
  ];

  const checklistEl = document.getElementById("demo-checklist");
  const countInput = document.getElementById("demo-count");
  const detailsBtn = document.getElementById("demo-details-btn");
  const selectedCountEl = document.getElementById("demo-selected-count");
  const downloadBtn = document.getElementById("demo-download-btn");
  const progressFill = document.getElementById("demo-progress-fill");
  const progressText = document.getElementById("demo-progress-text");
  const qualitySelect = document.getElementById("demo-quality");

  let demoTimer = null;

  function parseDemoSelection(raw) {
    const cleaned = (raw || "all").trim().toLowerCase();
    if (cleaned === "all" || cleaned === "") {
      return new Set([1, 2, 4, 5]);
    }
    if (/^\d+$/.test(cleaned)) {
      const n = Math.min(5, Math.max(1, parseInt(cleaned, 10)));
      const s = new Set();
      for (let i = 1; i <= n; i++) s.add(i);
      return s;
    }
    const result = new Set();
    cleaned.split(",").forEach((part) => {
      const tok = part.trim();
      if (tok.includes("-")) {
        const [a, b] = tok.split("-").map((x) => parseInt(x.trim(), 10));
        if (a >= 1 && b >= a) {
          for (let i = a; i <= Math.min(5, b); i++) result.add(i);
        }
      } else if (/^\d+$/.test(tok)) {
        result.add(parseInt(tok, 10));
      }
    });
    return result;
  }

  function updateSelectedSummary() {
    if (!checklistEl || !selectedCountEl) return;
    const boxes = checklistEl.querySelectorAll('input[type="checkbox"]:not(:disabled)');
    const checked = Array.from(boxes).filter((b) => b.checked).length;
    selectedCountEl.textContent = `${checked} / ${boxes.length} available selected`;
    if (downloadBtn) downloadBtn.disabled = checked === 0;
  }

  function renderChecklist(preselectedSet) {
    if (!checklistEl) return;
    checklistEl.innerHTML = "";
    sampleVideos.forEach((v) => {
      const row = document.createElement("div");
      row.className = "mock-video-item" + (v.available ? "" : " unavailable");

      const label = document.createElement("label");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.disabled = !v.available;
      cb.checked = v.available && preselectedSet.has(v.pos);
      cb.addEventListener("change", updateSelectedSummary);

      const titleSpan = document.createElement("span");
      titleSpan.textContent = v.available
        ? v.title
        : `${v.title} (Skipped automatically)`;

      label.appendChild(cb);
      label.appendChild(titleSpan);

      const durSpan = document.createElement("span");
      durSpan.className = "mock-dur";
      durSpan.textContent = v.dur;

      row.appendChild(label);
      row.appendChild(durSpan);
      checklistEl.appendChild(row);
    });
    updateSelectedSummary();
  }

  if (detailsBtn) {
    detailsBtn.addEventListener("click", () => {
      const preselected = parseDemoSelection(countInput ? countInput.value : "all");
      renderChecklist(preselected);
      if (progressFill) progressFill.style.width = "0%";
      if (progressText) progressText.textContent = "Details refreshed — ready to download";
    });
  }

  if (downloadBtn) {
    downloadBtn.addEventListener("click", () => {
      if (demoTimer) clearInterval(demoTimer);
      const quality = qualitySelect ? qualitySelect.value : "1080p";
      const checkedCount = checklistEl
        ? checklistEl.querySelectorAll('input[type="checkbox"]:checked').length
        : 0;
      if (checkedCount === 0) return;

      let pct = 0;
      if (progressFill) progressFill.style.width = "0%";
      if (progressText) progressText.textContent = `[1/${checkedCount}] Downloading (${quality})...`;

      demoTimer = setInterval(() => {
        pct += 14;
        if (pct >= 100) {
          clearInterval(demoTimer);
          demoTimer = null;
          if (progressFill) progressFill.style.width = "100%";
          if (progressText) {
            progressText.textContent = `Done! ${checkedCount} MP4(s) verified with ffprobe.`;
          }
        } else {
          if (progressFill) progressFill.style.width = `${pct}%`;
          if (progressText) {
            progressText.textContent = `[1/${checkedCount}] ${pct}% • 8.4 MB/s • ETA 00:0${Math.max(1, Math.ceil((100 - pct) / 20))}`;
          }
        }
      }, 180);
    });
  }

  renderChecklist(new Set([1, 2, 4, 5]));
})();
