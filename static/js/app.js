/* Legacy — Frontend Application (Meus Cursos + Telegram Nuvem + Agente IA) */

const state = {
  profiles: [],
  profile: null,
  currentView: "dashboard",
  courses: [],
  modules: [],
  lessons: [],
  selectedCourseId: null,
  courseSearch: "",
  courseFilter: "all",
  courseViewMode: "grid",
  courseNavMode: "hierarchy", // 'hierarchy' | 'all'
  courseHierarchy: null,
  courseNavCourseId: null,
  courseNavFrenteId: null,
  courseNavSubtopicId: null,
  courseNavModuleId: null,
  schedule: [],
  // Telegram state
  tgDialogs: [],
  tgDialogFilter: "all",
  tgTopicSearch: "",
  tgTopicsCollapsed: false,
  tgImportedRefs: { courses: [], imported_messages: {}, progress_memory: {} },
  tgSelectedDialog: null,
  tgTopics: [],
  tgSelectedTopic: null, // null = canal inteiro, or { topic_id, title, ... }
  tgMedia: [],
  tgSelectedMsgIds: new Set(),
  // Player state
  activeLesson: null,
  playerCourseLessons: [],
  autoCompletedThisSession: false,
  previousView: "dashboard",
  pdfDoc: null,
  pdfPage: 1,
  pdfScale: 1.2,
  pdfPageText: "",
  videoSaveTimer: null,
  notesSaveTimer: null,
};

const WEEKDAYS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];
const COLOR_PALETTE = [
  { hex: "#10b981", name: "Verde Esmeralda" },
  { hex: "#22c55e", name: "Verde Vibrante" },
  { hex: "#14b8a6", name: "Verde Água" },
  { hex: "#1e3a8a", name: "Azul Escuro" },
  { hex: "#2563eb", name: "Azul Royal" },
  { hex: "#8b5cf6", name: "Lilás" },
  { hex: "#a855f7", name: "Roxo Suave" },
  { hex: "#eab308", name: "Amarelo Dourado" },
  { hex: "#f59e0b", name: "Âmbar" },
  { hex: "#ec4899", name: "Rosa" },
  { hex: "#ef4444", name: "Vermelho" },
  { hex: "#f8fafc", name: "Branco Gelo" },
];

// Crisp inline SVG avatars so they render cleanly on every OS (no missing emoji fonts)
const AVATAR_OPTIONS = [
  {
    id: "stethoscope",
    label: "Medicina",
    svg: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4.8 2.3A.3.3 0 1 0 5 2H4a2 2 0 0 0-2 2v5a6 6 0 0 0 6 6v0a6 6 0 0 0 6-6V4a2 2 0 0 0-2-2h-1a.2.2 0 1 0 .3.3"/><path d="M8 15v1a6 6 0 0 0 6 6v0a6 6 0 0 0 6-6v-4"/><circle cx="20" cy="10" r="2"/></svg>`,
  },
  {
    id: "initials",
    label: "Iniciais",
    svg: null, // Dynamically renders user initials
  },
  {
    id: "pulse",
    label: "Cardio",
    svg: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>`,
  },
  {
    id: "brain",
    label: "Neuro",
    svg: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z"/><path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z"/><path d="M12 5v13"/></svg>`,
  },
  {
    id: "grad",
    label: "Estudante",
    svg: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 10v6M2 10l10-5 10 5-10 5z"/><path d="M6 12v5c3 3 9 3 12 0v-5"/></svg>`,
  },
  {
    id: "book",
    label: "Livros",
    svg: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/></svg>`,
  },
  {
    id: "heart",
    label: "Saúde",
    svg: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/></svg>`,
  },
  {
    id: "star",
    label: "Destaque",
    svg: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>`,
  },
];

function getInitials(name) {
  const parts = String(name || "M").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "M";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function renderAvatarContent(avatarId, name = "") {
  const opt = AVATAR_OPTIONS.find((a) => a.id === avatarId);
  if (opt && opt.svg) return opt.svg;
  if (avatarId === "initials") return `<span>${escapeHtml(getInitials(name))}</span>`;
  // Fallback for previously saved emoji values that may not render on minimal Linux fonts
  return `<span>${escapeHtml(getInitials(name))}</span>`;
}

function renderColorPicker(idPrefix, currentHex = "#10b981") {
  const normalized = (currentHex || "#10b981").toLowerCase();
  return `
    <div class="color-picker-wrap" id="${idPrefix}-picker" data-selected-color="${escapeHtml(normalized)}">
      ${COLOR_PALETTE.map(
        (c) => `
        <button
          type="button"
          class="color-swatch ${c.hex.toLowerCase() === normalized ? "selected" : ""}"
          data-color="${c.hex}"
          title="${c.name}"
          aria-label="${c.name}"
          style="background:${c.hex};"
        ></button>`
      ).join("")}
      <label class="color-custom-btn" title="Escolher qualquer cor personalizada">
        <input type="color" id="${idPrefix}-custom" value="${escapeHtml(normalized)}" />
        <span>Outra cor</span>
      </label>
    </div>
  `;
}

function bindColorPicker(idPrefix, onChange = null) {
  const wrap = document.getElementById(`${idPrefix}-picker`);
  const customInput = document.getElementById(`${idPrefix}-custom`);
  if (!wrap) return;

  const setColor = (hex) => {
    wrap.dataset.selectedColor = hex;
    if (customInput) customInput.value = hex;
    wrap.querySelectorAll(".color-swatch").forEach((s) => {
      s.classList.toggle("selected", s.dataset.color.toLowerCase() === hex.toLowerCase());
    });
    if (onChange) onChange(hex);
  };

  wrap.querySelectorAll(".color-swatch").forEach((btn) => {
    btn.addEventListener("click", () => setColor(btn.dataset.color));
  });
  if (customInput) {
    customInput.addEventListener("input", (e) => setColor(e.target.value));
  }
}

function getPickedColor(idPrefix, fallback = "#10b981") {
  const wrap = document.getElementById(`${idPrefix}-picker`);
  return wrap?.dataset.selectedColor || fallback;
}

// ---------------------------------------------------------------------------
// API & Utilities
// ---------------------------------------------------------------------------

async function api(path, options = {}) {
  const opts = { ...options };
  if (opts.body && typeof opts.body !== "string") {
    opts.headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
    opts.body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, opts);
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const detail = (data && data.detail) || `Erro HTTP ${res.status}`;
    throw new Error(detail);
  }
  return data;
}

function toast(message, isError = false) {
  const container = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${isError ? "error" : ""}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderSimpleMarkdown(text) {
  let safe = escapeHtml(text || "");
  safe = safe.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  safe = safe.replace(/`([^`]+)`/g, "<code>$1</code>");
  safe = safe.replace(/\*(.+?)\*/g, "<em>$1</em>");
  return safe;
}

function formatBytes(bytes) {
  if (!bytes) return "";
  const units = ["B", "KB", "MB", "GB"];
  let val = bytes;
  let i = 0;
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024;
    i++;
  }
  return `${val.toFixed(1)} ${units[i]}`;
}

function formatTimeShort(sec) {
  const s = Math.floor(Number(sec) || 0);
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}m${String(rem).padStart(2, "0")}s`;
}

function formatDurationLabel(minutes, durationSec = 0) {
  const totalMin = durationSec > 0 ? Math.round(durationSec / 60) : Math.round(Number(minutes) || 0);
  if (totalMin <= 0) return "—";
  if (totalMin < 60) return `${totalMin} min`;
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  return m > 0 ? `${h}h ${String(m).padStart(2, "0")}m` : `${h}h`;
}

function getMaterialExtLabel(lessonOrTitle, mime = "") {
  const name = typeof lessonOrTitle === "string"
    ? lessonOrTitle
    : (lessonOrTitle?.pdf_title || lessonOrTitle?.pdf_path || lessonOrTitle?.title || "");
  const m = String(name).match(/\.([a-z0-9]{2,5})$/i);
  if (m) return m[1].toUpperCase();
  const low = String(mime || lessonOrTitle?.pdf_mime || "").toLowerCase();
  if (low.includes("word")) return "DOCX";
  if (low.includes("presentation") || low.includes("powerpoint")) return "PPTX";
  if (low.includes("sheet") || low.includes("excel")) return "XLSX";
  if (low.startsWith("image/")) return "IMG";
  if (low.startsWith("text/")) return "TXT";
  return "PDF";
}

function extractLessonBadge(title) {
  const m = String(title || "").match(/\b(?:aula|ep|epis[oó]dio|cap)\s*0*(\d+)/i);
  if (m) return `AULA ${String(m[1]).padStart(2, "0")}`;
  if (/inaugural|apresenta/i.test(title || "")) return "INAUGURAL";
  return "AULA";
}

function todayISO() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function formatDateBR(iso) {
  if (!iso) return "";
  const [y, m, d] = iso.split("-");
  const dateObj = new Date(Number(y), Number(m) - 1, Number(d));
  const wd = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"][dateObj.getDay()];
  return `${wd}, ${d}/${m}/${y}`;
}

function openModal(title, htmlContent, wide = false) {
  document.getElementById("modal-title").textContent = title;
  document.getElementById("modal-body").innerHTML = htmlContent;
  const box = document.querySelector("#modal-backdrop .modal-box");
  if (box) box.classList.toggle("modal-wide", Boolean(wide));
  document.getElementById("modal-backdrop").classList.remove("hidden");
}

function closeModal() {
  document.getElementById("modal-backdrop").classList.add("hidden");
  document.getElementById("modal-body").innerHTML = "";
}

// ---------------------------------------------------------------------------
// Profile Gate & Selection
// ---------------------------------------------------------------------------

function formatProfileTracks(p) {
  const names = { enem: "ENEM", vestibular: "Vestibular", militar: "Carreira Militar", concurso: "Concurso Público" };
  const cats = Array.isArray(p?.exam_categories) && p.exam_categories.length
    ? p.exam_categories
    : [p?.exam_category || "enem"];
  return cats.map((c) => names[c] || c.toUpperCase()).join(" + ");
}

async function loadProfilesGate() {
  state.profiles = await api("/api/profiles");
  const grid = document.getElementById("gate-profiles-grid");
  if (!state.profiles.length) {
    grid.innerHTML = `
      <div class="card" style="grid-column: 1 / -1; text-align:center;">
        <p class="muted">Nenhum perfil criado ainda. Crie o primeiro perfil abaixo — cada pessoa terá seus próprios cursos do Telegram, progresso e agente.</p>
      </div>
    `;
  } else {
    grid.innerHTML = state.profiles
      .map(
        (p) => `
        <div class="profile-card" style="border-top-color:${escapeHtml(p.color)}" data-select-profile="${p.id}">
          <div class="profile-avatar-xl" style="border-color:${escapeHtml(p.color)};background:${escapeHtml(p.color)}24;color:${escapeHtml(p.color)};">
            ${renderAvatarContent(p.avatar, p.name)}
          </div>
          <h3>${escapeHtml(p.name)}</h3>
          <div style="margin:6px 0;">
            <span class="badge badge-success">${escapeHtml(formatProfileTracks(p))}${p.target_segment ? ` • ${escapeHtml(p.target_segment)}` : ""}</span>
          </div>
          <small style="margin-top:4px;">${p.courses_count || 0} curso(s) • ${p.completed_count || 0}/${p.lessons_count || 0} aulas</small>
        </div>
      `
      )
      .join("");
    grid.querySelectorAll("[data-select-profile]").forEach((el) => {
      el.addEventListener("click", () => selectProfile(Number(el.dataset.selectProfile)));
    });
  }
  document.getElementById("profile-gate").classList.remove("hidden");
  document.getElementById("app-shell").classList.add("hidden");
}

async function selectProfile(profileId, initialView = "dashboard") {
  const profile = await api(`/api/profiles/${profileId}`);
  state.profile = profile;
  localStorage.setItem("medinteli_profile_id", String(profile.id));
  applyTheme(profile.theme || "dark");

  const chip = document.getElementById("btn-switch-profile");
  const avatarEl = document.getElementById("sidebar-profile-avatar");
  avatarEl.innerHTML = renderAvatarContent(profile.avatar, profile.name);
  avatarEl.style.background = `${profile.color}28`;
  avatarEl.style.borderColor = profile.color || "#10b981";
  avatarEl.style.color = profile.color || "#10b981";
  chip.style.borderLeftColor = profile.color || "#10b981";
  const trackLabel = formatProfileTracks(profile);
  document.getElementById("sidebar-profile-name").textContent = profile.name;
  document.getElementById("sidebar-profile-goal").textContent = profile.target_segment
    ? `${trackLabel} • ${profile.target_segment}`
    : `${trackLabel} • ${profile.daily_minutes} min/dia`;

  document.getElementById("profile-gate").classList.add("hidden");
  document.getElementById("app-shell").classList.remove("hidden");
  state.selectedCourseId = null;

  await switchView(initialView || "dashboard");

  // Wait for entry splash animation to complete BEFORE showing the first-time questionnaire
  if (window._legacyIntroPromise) {
    try { await window._legacyIntroPromise; } catch {}
  }

  // Questionnaire opens ONLY ONCE automatically: once saved (survey_completed or diagnostic_completed), never auto-opens again!
  const surveyDone =
    Boolean(profile.diagnostic_completed) ||
    Boolean(profile.survey_completed) ||
    localStorage.getItem(`legacy_survey_done_${profile.id}`) === "1";
  if (!surveyDone && window.MedInteliExtras) {
    window.MedInteliExtras.showStudySurveyModal();
  }
}

function playLegacyEntryIntro() {
  const splash = document.getElementById("legacy-intro-splash");
  if (!splash) {
    window._legacyIntroPromise = Promise.resolve();
    return window._legacyIntroPromise;
  }
  // Respect reduced motion or skip if already played in this browser session
  const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const alreadyPlayed = sessionStorage.getItem("legacy_intro_played") === "1";
  if (reduced || alreadyPlayed) {
    splash.remove();
    window._legacyIntroPromise = Promise.resolve();
    return window._legacyIntroPromise;
  }
  sessionStorage.setItem("legacy_intro_played", "1");

  window._legacyIntroPromise = new Promise((resolve) => {
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      splash.classList.add("is-exiting");
      setTimeout(() => {
        splash.remove();
        resolve();
      }, 420);
    };
    const timer = setTimeout(finish, 1750);
    const skip = () => {
      clearTimeout(timer);
      finish();
    };
    splash.addEventListener("click", skip, { once: true });
    window.addEventListener("keydown", skip, { once: true });
  });
  return window._legacyIntroPromise;
}

function applyTheme(theme) {
  const normalized = theme === "light" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", normalized);
  localStorage.setItem("medinteli_theme", normalized);
  const sideBtn = document.getElementById("btn-toggle-theme");
  const gateBtn = document.getElementById("btn-gate-theme");
  const dashThemeLbl = document.getElementById("dash-theme-label");
  const dashThemeIcon = document.getElementById("dash-theme-icon");
  if (sideBtn) {
    sideBtn.textContent =
      normalized === "light" ? "Tema Escuro (Obsidiana/Cromo)" : "Tema Claro (Platina/Grafite)";
  }
  if (gateBtn) {
    gateBtn.textContent = normalized === "light" ? "Modo Noturno" : "Modo Claro";
  }
  if (dashThemeLbl) {
    dashThemeLbl.textContent = normalized === "light" ? "Modo Noturno" : "Modo Claro";
  }
  if (dashThemeIcon) {
    dashThemeIcon.innerHTML =
      normalized === "light"
        ? `<svg class="icon-svg-xs" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>`
        : `<svg class="icon-svg-xs" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>`;
  }
}

function showProfileModal(existing = null) {
  const isEdit = Boolean(existing);
  const selectedDays = new Set(
    (existing?.study_days || "0,1,2,3,4")
      .split(",")
      .map((s) => Number(s.trim()))
      .filter((n) => !Number.isNaN(n))
  );

  const initialColor = existing?.color || "#10b981";
  const initialAvatar =
    AVATAR_OPTIONS.some((a) => a.id === existing?.avatar) ? existing.avatar : "stethoscope";
  const initialTracks = new Set(
    Array.isArray(existing?.exam_categories) && existing.exam_categories.length
      ? existing.exam_categories
      : [existing?.exam_category || "enem"]
  );
  const initialSegment = existing?.target_segment || "";

  const SEGMENT_SUGGESTIONS = {
    enem: ["Medicina", "Direito", "Psicologia", "Engenharia", "Ciência da Computação", "Odontologia", "Arquitetura"],
    vestibular: ["Medicina", "Direito", "Psicologia", "Engenharia", "Ciência da Computação", "Odontologia", "Economia"],
    militar: ["ITA", "IME", "AFA", "EsPCEx", "EFOMM", "Escola Naval", "EPCAR", "Colégio Naval", "ESA", "EEAR", "EAM"],
    concurso: ["Polícia Federal", "PRF", "Tribunais (TRT/TJ)", "Receita Federal", "Banco do Brasil / Caixa", "INSS", "Administrativo", "TI / Dados", "Saúde / SUS"],
  };

  const avatarPickerHtml = `
    <div class="avatar-picker-wrap" id="pf-avatar-picker" data-selected-avatar="${escapeHtml(initialAvatar)}">
      ${AVATAR_OPTIONS.map(
        (a) => `
        <button type="button" class="avatar-option ${a.id === initialAvatar ? "selected" : ""}" data-avatar="${a.id}" title="${a.label}">
          ${a.svg ? a.svg : `<span>${escapeHtml(getInitials(existing?.name || "AB"))}</span>`}
        </button>`
      ).join("")}
    </div>
  `;

  const advancedFieldsHtml = isEdit
    ? `
      <hr style="border:none;border-top:1px solid var(--border);margin:4px 0;" />
      <label>Cor do perfil
        ${renderColorPicker("pf-color", initialColor)}
      </label>
      <div class="form-row-2">
        <label>Tema visual preferido
          <select id="pf-theme" class="input">
            <option value="dark" ${(existing?.theme || "dark") === "dark" ? "selected" : ""}>Escuro (Obsidiana, Esmeralda e Ciano Neural)</option>
            <option value="light" ${existing?.theme === "light" ? "selected" : ""}>Claro (Marfim Científico, Esmeralda e Safira)</option>
          </select>
        </label>
        <label>Tempo diário padrão (min)
          <input type="number" id="pf-daily" class="input" min="15" max="720" value="${existing?.daily_minutes || 90}" />
        </label>
      </div>
      <label>Dias habituais de estudo
        <div class="day-pills" id="pf-days">
          ${WEEKDAYS.map(
            (wd, i) => `<button type="button" class="day-pill ${selectedDays.has(i) ? "selected" : ""}" data-day="${i}">${wd}</button>`
          ).join("")}
        </div>
      </label>
    `
    : "";

  openModal(
    isEdit ? "Configurações do Perfil" : "Criar Novo Perfil",
    `
    <form id="form-profile" class="form-grid">
      <div class="profile-preview-bar" id="pf-preview-bar" style="border-left:4px solid ${escapeHtml(initialColor)};">
        <div class="profile-preview-avatar" id="pf-preview-avatar" style="border-color:${escapeHtml(initialColor)};background:${escapeHtml(initialColor)}26;color:${escapeHtml(initialColor)};">
          ${renderAvatarContent(initialAvatar, existing?.name || "Legacy")}
        </div>
        <div>
          <strong id="pf-preview-name">${escapeHtml(existing?.name || "Seu apelido")}</strong>
          <small class="muted block" id="pf-preview-track">${escapeHtml(formatProfileTracks({ exam_categories: [...initialTracks] }))}${initialSegment ? ` • ${escapeHtml(initialSegment)}` : ""}</small>
        </div>
      </div>

      <label>Apelido
        <input type="text" id="pf-name" class="input" required value="${escapeHtml(existing?.name || "")}" placeholder="Como quer ser chamado?" />
      </label>

      <label>Classificação de Prova (escolha 1 ou mais nichos — filtra seus Simulados)
        <div class="track-cards-grid" id="pf-track-picker">
          <button type="button" class="track-card-btn ${initialTracks.has("enem") ? "selected" : ""}" data-track="enem">
            <strong>ENEM</strong>
            <small>SISU / ProUni / FIES</small>
          </button>
          <button type="button" class="track-card-btn ${initialTracks.has("vestibular") ? "selected" : ""}" data-track="vestibular">
            <strong>Vestibular</strong>
            <small>FUVEST, UECE, UNICAMP...</small>
          </button>
          <button type="button" class="track-card-btn ${initialTracks.has("militar") ? "selected" : ""}" data-track="militar">
            <strong>Carreira Militar</strong>
            <small>ITA, IME, EsPCEx, AFA...</small>
          </button>
          <button type="button" class="track-card-btn ${initialTracks.has("concurso") ? "selected" : ""}" data-track="concurso">
            <strong>Concursos Públicos</strong>
            <small>PF, Tribunais, INSS, Edital...</small>
          </button>
        </div>
      </label>

      <label>Segmento / Curso pretendido com a prova
        <div id="pf-segment-chips" class="row gap-xs wrap" style="margin-bottom:4px;"></div>
        <input type="text" id="pf-segment" class="input" ${isEdit ? "" : "required"} value="${escapeHtml(initialSegment)}" placeholder="Ex: Medicina, Direito, Psicologia, ITA, EsPCEx..." />
      </label>

      <label>Avatar
        ${avatarPickerHtml}
      </label>

      <label>API de IA (Chave Gemini)
        <input type="password" id="pf-gemini-key" class="input" placeholder="${existing?.gemini_api_key_masked ? `Salva (${existing.gemini_api_key_masked}) — deixe em branco para manter` : "Cole sua chave de aistudio.google.com/apikey (opcional)"}" />
      </label>

      <label>Agente
        <select id="pf-gemini-model" class="input">
          <option value="gemini-4-hydrogen" ${(existing?.gemini_model || "gemini-4-hydrogen") === "gemini-4-hydrogen" ? "selected" : ""}>gemini-4-hydrogen (Rápido e equilibrado — Recomendado)</option>
          <option value="gemini-4-neon" ${existing?.gemini_model === "gemini-4-neon" ? "selected" : ""}>gemini-4-neon (Alta capacidade)</option>
          <option value="gemini-3.5-flash-lite" ${existing?.gemini_model === "gemini-3.5-flash-lite" ? "selected" : ""}>gemini-3.5-flash-lite (Econômico)</option>
        </select>
      </label>

      ${advancedFieldsHtml}

      <div class="form-actions">
        ${isEdit ? `<button type="button" id="btn-delete-profile" class="btn btn-danger-ghost" style="margin-right:auto;">Excluir Perfil</button>` : ""}
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "Salvar Alterações" : "Criar Perfil e Iniciar Diagnóstico"}</button>
      </div>
    </form>
    `
  );

  const trackPicker = document.getElementById("pf-track-picker");
  const selectedTracks = new Set(initialTracks);
  const getPickedTracks = () => {
    const ordered = ["enem", "vestibular", "militar", "concurso"].filter((t) => selectedTracks.has(t));
    return ordered.length ? ordered : ["enem"];
  };
  const renderSegmentChips = () => {
    const merged = [];
    getPickedTracks().forEach((t) => {
      (SEGMENT_SUGGESTIONS[t] || []).forEach((s) => {
        if (!merged.includes(s)) merged.push(s);
      });
    });
    const list = merged.length ? merged : SEGMENT_SUGGESTIONS.enem;
    const currentVal = document.getElementById("pf-segment").value.trim().toLowerCase();
    const wrap = document.getElementById("pf-segment-chips");
    wrap.innerHTML = list
      .map(
        (s) => `<button type="button" class="chip chip-sm ${s.toLowerCase() === currentVal ? "active" : ""}" data-seg="${escapeHtml(s)}">${escapeHtml(s)}</button>`
      )
      .join("");
    wrap.querySelectorAll("[data-seg]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById("pf-segment").value = btn.dataset.seg;
        renderSegmentChips();
        updatePreview();
      });
    });
  };

  const avatarPicker = document.getElementById("pf-avatar-picker");
  const getPickedAvatar = () => avatarPicker?.dataset.selectedAvatar || initialAvatar;

  const updatePreview = (hex) => {
    const c = hex || (isEdit ? getPickedColor("pf-color", initialColor) : initialColor);
    const nm = document.getElementById("pf-name").value.trim() || "Seu apelido";
    const seg = document.getElementById("pf-segment").value.trim();
    const trLabel = formatProfileTracks({ exam_categories: getPickedTracks() });
    const av = document.getElementById("pf-preview-avatar");
    const bar = document.getElementById("pf-preview-bar");
    if (av) {
      av.style.borderColor = c;
      av.style.background = `${c}26`;
      av.style.color = c;
      av.innerHTML = renderAvatarContent(getPickedAvatar(), nm);
    }
    if (bar) bar.style.borderLeftColor = c;
    document.getElementById("pf-preview-name").textContent = nm;
    document.getElementById("pf-preview-track").textContent = seg ? `${trLabel} • ${seg}` : trLabel;
    const initBtn = avatarPicker.querySelector('[data-avatar="initials"]');
    if (initBtn) initBtn.innerHTML = `<span>${escapeHtml(getInitials(nm))}</span>`;
  };

  trackPicker.querySelectorAll(".track-card-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tr = btn.dataset.track;
      if (selectedTracks.has(tr)) {
        if (selectedTracks.size <= 1) {
          toast("Mantenha pelo menos 1 classificação selecionada.");
          return;
        }
        selectedTracks.delete(tr);
      } else {
        selectedTracks.add(tr);
      }
      trackPicker.querySelectorAll(".track-card-btn").forEach((b) =>
        b.classList.toggle("selected", selectedTracks.has(b.dataset.track))
      );
      renderSegmentChips();
      updatePreview();
    });
  });

  renderSegmentChips();
  document.getElementById("pf-segment").addEventListener("input", () => updatePreview());

  avatarPicker.querySelectorAll(".avatar-option").forEach((btn) => {
    btn.addEventListener("click", () => {
      avatarPicker.dataset.selectedAvatar = btn.dataset.avatar;
      avatarPicker.querySelectorAll(".avatar-option").forEach((b) => b.classList.toggle("selected", b === btn));
      updatePreview();
    });
  });

  document.getElementById("pf-name").addEventListener("input", () => updatePreview());

  if (isEdit) {
    bindColorPicker("pf-color", updatePreview);
    document.querySelectorAll("#pf-days .day-pill").forEach((btn) => {
      btn.addEventListener("click", () => btn.classList.toggle("selected"));
    });
    document.getElementById("btn-delete-profile").addEventListener("click", async () => {
      if (!confirm(`Excluir o perfil "${existing.name}" e todos os seus dados locais?`)) return;
      await api(`/api/profiles/${existing.id}`, { method: "DELETE" });
      closeModal();
      localStorage.removeItem("medinteli_profile_id");
      state.profile = null;
      toast("Perfil excluído.");
      await loadProfilesGate();
    });
  }

  document.getElementById("form-profile").addEventListener("submit", async (e) => {
    e.preventDefault();
    const currentTheme = document.documentElement.getAttribute("data-theme") || "dark";
    const tracks = getPickedTracks();
    const track = tracks[0];
    const defaultExamName = formatProfileTracks({ exam_categories: tracks });
    const payload = {
      name: document.getElementById("pf-name").value.trim(),
      avatar: getPickedAvatar(),
      exam_category: track,
      exam_categories: tracks,
      exam_name: existing?.exam_name && existing.exam_category === track && tracks.length === 1 ? existing.exam_name : defaultExamName,
      target_segment: document.getElementById("pf-segment").value.trim(),
      gemini_model: document.getElementById("pf-gemini-model").value,
    };
    const keyVal = document.getElementById("pf-gemini-key").value.trim();
    if (keyVal) payload.gemini_api_key = keyVal;

    if (isEdit) {
      const days = [...document.querySelectorAll("#pf-days .day-pill.selected")].map((b) => b.dataset.day).join(",") || "0,1,2,3,4";
      payload.color = getPickedColor("pf-color", initialColor);
      payload.theme = document.getElementById("pf-theme").value;
      payload.daily_minutes = Number(document.getElementById("pf-daily").value) || 90;
      payload.study_days = days;
    } else {
      payload.theme = currentTheme;
    }

    try {
      if (isEdit) {
        const prevView = state.currentView || "dashboard";
        await api(`/api/profiles/${existing.id}`, { method: "PATCH", body: payload });
        closeModal();
        toast("Perfil atualizado!");
        await selectProfile(existing.id, prevView);
      } else {
        const created = await api("/api/profiles", { method: "POST", body: payload });
        closeModal();
        toast(`Perfil "${created.name}" criado!`);
        await selectProfile(created.id);
      }
    } catch (err) {
      toast(err.message, true);
    }
  });
}

// ---------------------------------------------------------------------------
// Navigation
// ---------------------------------------------------------------------------

async function switchView(viewName) {
  if (state.currentView === "player" && viewName !== "player") {
    await flushPlayerProgress();
    await releasePlayerResources();
  }
  state.currentView = viewName;
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.getElementById(`view-${viewName}`).classList.add("active");

  document.querySelectorAll(".nav-item").forEach((n) => {
    n.classList.toggle("active", n.dataset.view === viewName);
  });

  if (viewName === "dashboard") await loadDashboard();
  else if (viewName === "methods" && window.LegacyStudySuite) await window.LegacyStudySuite.loadMethodsView();
  else if (viewName === "courses") await loadCoursesView();
  else if (viewName === "schedule") {
    await loadScheduleView();
    if (window.LegacyStudySuite) await window.LegacyStudySuite.loadScheduleCyclePanel();
  }
  else if (viewName === "questions" && window.MedInteliHub) await window.MedInteliHub.loadQuestionsView();
  else if (viewName === "reviews" && window.MedInteliExtras) await window.MedInteliExtras.loadReviewsView();
  else if (viewName === "simulados" && window.MedInteliExtras) await window.MedInteliExtras.loadSimuladosView();
  else if (viewName === "exercise-lists" && window.MedInteliExtras) await window.MedInteliExtras.loadExerciseListsView();
  else if (viewName === "library" && window.LegacyStudySuite) await window.LegacyStudySuite.loadLibraryView();
  else if (viewName === "metas" && window.MedInteliHub) await window.MedInteliHub.loadMetasView();
  else if (viewName === "telegram") await loadTelegramView();
  else if (viewName === "agent") await loadAgentView();
}

// ---------------------------------------------------------------------------
// Dashboard (Hoje & Resumo)
// ---------------------------------------------------------------------------

function renderDashboardStreakCard(streak) {
  const el = document.getElementById("dash-streak-card");
  if (!el) return;
  const days = (streak && Array.isArray(streak.days)) ? streak.days : [];
  const current = Number(streak?.current_streak || 0);
  const best = Number(streak?.best_streak || 0);
  const active28 = Number(streak?.active_days_28 || 0);

  const recent14 = days.slice(-14);
  const maxXp = Math.max(30, ...recent14.map((d) => Number(d.xp || 0)));

  const barsHtml = recent14
    .map((d) => {
      const pct = d.studied ? Math.max(22, Math.min(100, Math.round((Number(d.xp || 0) / maxXp) * 100))) : 0;
      const labelTxt = d.is_today ? "Hoje" : d.weekday.slice(0, 1);
      const tip = `${d.label} (${d.weekday}) • ${d.studied ? `${d.xp} XP (${d.actions} ação/ões)` : "Sem registro"}`;
      const fillCls = d.is_today ? "is-today" : d.studied ? "is-active" : "is-empty";
      return `
        <div class="streak-bar-col" title="${escapeHtml(tip)}">
          <div class="streak-bar-track-el">
            <div class="streak-bar-fill-el ${fillCls}" style="height:${d.studied ? pct : 10}%;"></div>
          </div>
          <span class="streak-day-lbl ${d.is_today ? "is-today" : ""}">${escapeHtml(labelTxt)}</span>
        </div>
      `;
    })
    .join("");

  const strip28 = days
    .map((d) => {
      const tip = `${d.label} (${d.weekday}) • ${d.studied ? `${d.xp} XP` : "Inativo"}`;
      const cls = `streak-dot${d.studied ? " active" : ""}${d.is_today ? " today" : ""}`;
      return `<span class="${cls}" title="${escapeHtml(tip)}"></span>`;
    })
    .join("");

  el.innerHTML = `
    <div class="streak-card-head">
      <div>
        <span class="streak-eyebrow">Streak</span>
        <div class="streak-headline">
          <strong class="streak-number">${current}</strong>
          <span>${current === 1 ? "dia" : "dias"}</span>
        </div>
      </div>
      <div class="streak-kpis">
        <div class="streak-kpi">
          <small>Recorde</small>
          <strong>${best}d</strong>
        </div>
        <div class="streak-kpi">
          <small>28 dias</small>
          <strong>${active28}/28</strong>
        </div>
      </div>
    </div>
    <div class="streak-bars-grid" aria-label="Gráfico de streak dos últimos 14 dias">
      ${barsHtml}
    </div>
    <div class="streak-28-footer">
      <small class="muted">Últimos 28 dias</small>
      <div class="streak-28-strip">${strip28}</div>
    </div>
  `;
}

function renderDailyThinkerCard(thinker) {
  const el = document.getElementById("dash-thinker-card");
  if (!el) return;
  if (!thinker || !thinker.name) {
    el.classList.add("hidden");
    return;
  }
  el.classList.remove("hidden");
  el.innerHTML = `
    <blockquote class="thinker-quote">“${escapeHtml(thinker.quote)}”</blockquote>
    <div class="thinker-author-row">
      <img src="${escapeHtml(thinker.photo)}" alt="${escapeHtml(thinker.name)}" class="thinker-avatar" loading="lazy" />
      <div class="thinker-author-meta">
        <strong>${escapeHtml(thinker.name)}</strong>
        <small class="muted">${escapeHtml(thinker.role)}${thinker.era ? ` • ${escapeHtml(thinker.era)}` : ""}</small>
      </div>
    </div>
  `;
}

async function loadDashboard() {
  const pid = state.profile.id;
  const data = await api(`/api/profiles/${pid}/dashboard`);
  state.courses = data.courses || data.areas || [];

  document.getElementById("dash-greeting").textContent = `Olá, ${data.profile.name}!`;
  document.getElementById("dash-subtitle").textContent = formatDateBR(data.today);

  const empty = data.stats.courses_count === 0;
  document.getElementById("dash-empty-onboarding").classList.toggle("hidden", !empty);

  const overdueBanner = document.getElementById("dash-overdue-banner");
  overdueBanner.classList.toggle("hidden", data.stats.overdue_count === 0);
  document.getElementById("dash-overdue-count").textContent = data.stats.overdue_count;

  document.getElementById("stat-today").textContent = `${data.stats.today_completed} / ${data.stats.today_total}`;
  document.getElementById("stat-today-min").textContent = `${data.stats.today_minutes} min planejados`;
  document.getElementById("stat-lessons").textContent = `${data.stats.completed_lessons} / ${data.stats.total_lessons}`;
  const pct = data.stats.total_lessons ? Math.round((data.stats.completed_lessons / data.stats.total_lessons) * 100) : 0;
  document.getElementById("stat-lessons-pct").textContent = `${pct}% concluído`;
  if (data.xp && window.MedInteliHub) {
    window.MedInteliHub.renderXpSidebar(data.xp);
  }
  renderDashboardStreakCard(data.streak || data.xp?.streak_chart);
  renderDailyThinkerCard(data.daily_thinker);
  // One-time silent background repair/resync for previously imported Telegram courses after v2.2.0 upgrade
  if ((data.stats?.telegram_courses_count || 0) > 0) {
    const syncKey = `legacy_tg_resync_v2_2_0_p${pid}`;
    if (!localStorage.getItem(syncKey)) {
      localStorage.setItem(syncKey, "running");
      api(`/api/profiles/${pid}/courses/sync-all-telegram`, { method: "POST" })
        .then((res) => {
          localStorage.setItem(syncKey, "done");
          if ((res.total_added || 0) > 0 || (res.total_paired || 0) > 0) {
            toast(`Cursos do Telegram atualizados: +${res.total_added} aula(s) recuperada(s)!`);
            if (state.currentView === "courses") loadCoursesView();
          }
        })
        .catch(() => {
          localStorage.removeItem(syncKey);
        });
    }
  }
  document.getElementById("stat-courses").textContent = data.stats.courses_count;
  document.getElementById("stat-courses-tg").textContent = `${data.stats.telegram_courses_count || 0} vinculado(s) ao Telegram`;
  document.getElementById("stat-overdue").textContent = data.stats.overdue_count;
  if (window.MedInteliExtras) {
    window.MedInteliExtras.updateReviewsNavBadge(data.stats.reviews_due_count || 0);
  }

  // Today items
  const todayEl = document.getElementById("dash-today-list");
  if (!data.today_items.length) {
    todayEl.innerHTML = `<p class="muted">Nada agendado para hoje. Importe um curso do Telegram e clique em <strong>Gerar Cronograma</strong> ou peça ao Agente.</p>`;
  } else {
    todayEl.innerHTML = data.today_items.map((item) => renderScheduleRow(item)).join("");
    bindScheduleRowActions(todayEl);
  }

  // Recent lessons
  const recentEl = document.getElementById("dash-recent-list");
  if (!data.recent_lessons.length) {
    recentEl.innerHTML = `<p class="muted">Suas aulas assistidas recentemente aparecerão aqui para retomar exatamente de onde parou.</p>`;
  } else {
    recentEl.innerHTML = data.recent_lessons
      .map(
        (l) => `
        <div class="list-row">
          <div>
            <div class="row-title">${escapeHtml(l.title)}</div>
            <div class="row-meta">
              <span class="color-dot" style="background:${escapeHtml(l.course_color || l.area_color)}"></span>
              <span>${escapeHtml(l.course_name || l.area_name)}</span>
              ${l.video_position_sec ? `<span>• vídeo ${formatTimeShort(l.video_position_sec)}</span>` : ""}
              ${l.pdf_source ? `<span>• PDF pág. ${l.pdf_page || 1}</span>` : ""}
            </div>
          </div>
          <button class="btn btn-sm btn-primary" data-open-lesson="${l.id}">Continuar</button>
        </div>
      `
      )
      .join("");
    recentEl.querySelectorAll("[data-open-lesson]").forEach((b) =>
      b.addEventListener("click", () => openLessonPlayer(Number(b.dataset.openLesson), "dashboard"))
    );
  }

  // Courses progress
  const progEl = document.getElementById("dash-courses-progress");
  if (!state.courses.length) {
    progEl.innerHTML = `<p class="muted">Nenhum curso importado ainda.</p>`;
  } else {
    progEl.innerHTML = state.courses
      .map((c) => {
        const p = c.lessons_count ? Math.round((c.completed_count / c.lessons_count) * 100) : 0;
        const isTg = Boolean(c.telegram_chat_id);
        return `
          <div style="cursor:pointer;" data-dash-course="${c.id}">
            <div class="row space-between align-center" style="font-size:0.88rem;margin-bottom:4px;">
              <span class="row gap-xs align-center">
                <span class="color-dot" style="background:${escapeHtml(c.color)}"></span>
                <strong>${escapeHtml(c.name)}</strong>
                ${isTg ? `<span class="badge badge-success" style="font-size:0.7rem;">Telegram</span>` : ""}
              </span>
              <span class="muted">${c.completed_count}/${c.lessons_count} (${p}%)</span>
            </div>
            <div class="progress-bar">
              <div class="progress-fill" style="width:${p}%;background:${escapeHtml(c.color)};"></div>
            </div>
          </div>
        `;
      })
      .join("");
    progEl.querySelectorAll("[data-dash-course]").forEach((el) => {
      el.addEventListener("click", () => {
        state.selectedCourseId = Number(el.dataset.dashCourse);
        switchView("courses");
      });
    });
  }
}

// ---------------------------------------------------------------------------
// Meus Cursos (Telegram-linked & Manual)
// ---------------------------------------------------------------------------

async function loadCoursesView() {
  const pid = state.profile.id;
  state.courses = await api(`/api/profiles/${pid}/courses`);

  if (state.selectedCourseId) {
    const exists = state.courses.find((c) => c.id === state.selectedCourseId);
    if (exists) {
      await renderCourseDetail(exists);
      return;
    }
    state.selectedCourseId = null;
  }

  document.getElementById("course-detail-panel").classList.add("hidden");
  const grid = document.getElementById("courses-grid");
  grid.classList.remove("hidden");

  if (!state.courses.length) {
    grid.innerHTML = `
      <div class="card" style="grid-column:1/-1;text-align:center;padding:28px;">
        <h3 style="margin-top:0;">Nenhum curso em Meus Cursos ainda</h3>
        <p class="muted">Importe um canal inteiro, um tópico ou aulas selecionadas na aba <strong>Telegram (Nuvem)</strong> — eles ficarão salvos aqui com todo o seu progresso.</p>
        <button class="btn btn-primary" id="btn-empty-go-tg">Ir para Telegram (Nuvem)</button>
      </div>
    `;
    document.getElementById("btn-empty-go-tg").addEventListener("click", () => switchView("telegram"));
    return;
  }

  grid.innerHTML = state.courses
    .map((c) => {
      const pct = c.lessons_count ? Math.round((c.completed_count / c.lessons_count) * 100) : 0;
      const isTg = Boolean(c.telegram_chat_id);
      const accent = c.color || "#10b981";
      const sourceLabel = isTg ? (c.telegram_topic_id ? "Telegram • Tópico" : "Telegram") : "Manual";
      const ctaText = c.completed_count > 0 && pct < 100 ? "Continuar Estudando" : pct === 100 && c.lessons_count > 0 ? "Revisar Curso" : "Abrir Curso";
      const descText = c.description || (isTg ? (c.telegram_chat_name || "Curso importado pronto para estudo") : "Curso organizado para seus estudos");
      return `
        <article class="course-showcase-card" data-open-course="${c.id}" style="--course-accent:${escapeHtml(accent)};">
          <div class="course-cover">
            <div class="course-cover-top">
              <span class="course-source-pill">${escapeHtml(sourceLabel)}</span>
              <span class="course-pct-pill">${pct}%</span>
            </div>
            <div class="course-cover-brand">
              <div class="course-cover-monogram">${escapeHtml(getInitials(c.name))}</div>
              <div class="course-cover-meta">
                <span>${c.lessons_count} ${c.lessons_count === 1 ? "aula" : "aulas"}</span>
                ${c.modules_count ? `<span>• ${c.modules_count} ${c.modules_count === 1 ? "módulo" : "módulos"}</span>` : ""}
              </div>
            </div>
          </div>

          <div class="course-showcase-body">
            <h3 title="${escapeHtml(c.name)}">${escapeHtml(c.name)}</h3>
            <p class="muted course-showcase-desc">${escapeHtml(descText)}</p>

            <div class="course-showcase-progress">
              <div class="row space-between muted" style="font-size:0.79rem;margin-bottom:6px;">
                <span>${c.completed_count} de ${c.lessons_count} concluídas</span>
                <span>${c.weekly_goal_min} min/sem</span>
              </div>
              <div class="progress-bar" style="height:7px;">
                <div class="progress-fill" style="width:${pct}%;background:${escapeHtml(accent)};"></div>
              </div>
            </div>
          </div>

          <div class="course-showcase-footer">
            <button type="button" class="btn btn-primary btn-sm btn-block" data-card-open="${c.id}">${ctaText}</button>
          </div>
        </article>
      `;
    })
    .join("");

  grid.querySelectorAll("[data-open-course]").forEach((el) => {
    el.addEventListener("click", (e) => {
      if (e.target.closest("button")) return;
      state.selectedCourseId = Number(el.dataset.openCourse);
      loadCoursesView();
    });
  });
  grid.querySelectorAll("[data-card-open]").forEach((b) =>
    b.addEventListener("click", () => {
      state.selectedCourseId = Number(b.dataset.cardOpen);
      loadCoursesView();
    })
  );
}

function openCoursesManagerModal() {
  openModal(
    "Gerenciar Cursos",
    `
    <div class="stack gap-md">
      <div class="row space-between align-center wrap gap-sm">
        <p class="muted" style="margin:0;font-size:0.86rem;">Central única para criar, editar, sincronizar ou remover cursos mantendo seu progresso salvo.</p>
        <div class="row gap-xs wrap">
          ${state.courses.some((c) => c.telegram_chat_id) ? `<button type="button" id="btn-mgr-sync-all" class="btn btn-secondary btn-sm">↻ Corrigir / Sincronizar Todos</button>` : ""}
          <button type="button" id="btn-mgr-go-tg" class="btn btn-secondary btn-sm">+ Importar do Telegram</button>
          <button type="button" id="btn-mgr-new-manual" class="btn btn-primary btn-sm">+ Curso Manual</button>
        </div>
      </div>

      ${
        state.courses.length
          ? `<div class="stack gap-xs" style="max-height:380px;overflow-y:auto;">
              ${state.courses
                .map((c) => {
                  const isTg = Boolean(c.telegram_chat_id);
                  const pct = c.lessons_count ? Math.round((c.completed_count / c.lessons_count) * 100) : 0;
                  return `
                    <div class="list-row">
                      <div class="row gap-sm align-center" style="min-width:0;">
                        <span class="color-dot" style="background:${escapeHtml(c.color || "#10b981")};width:11px;height:11px;"></span>
                        <div style="min-width:0;">
                          <div class="row-title">${escapeHtml(c.name)}</div>
                          <div class="row-meta">
                            <span>${isTg ? "Telegram" : "Manual"}</span>
                            <span>• ${c.completed_count}/${c.lessons_count} aulas (${pct}%)</span>
                          </div>
                        </div>
                      </div>
                      <div class="row gap-xs wrap">
                        ${isTg ? `<button type="button" class="btn btn-xs btn-ghost" data-mgr-sync="${c.id}">↻ Sincronizar</button>` : ""}
                        <button type="button" class="btn btn-xs btn-ghost" data-mgr-edit="${c.id}">Editar</button>
                        <button type="button" class="btn btn-xs btn-danger-ghost" data-mgr-remove="${c.id}">Remover</button>
                      </div>
                    </div>
                  `;
                })
                .join("")}
            </div>`
          : `<p class="muted" style="margin:0;">Nenhum curso cadastrado ainda.</p>`
      }

      <div class="form-actions">
        <button type="button" class="btn btn-primary" onclick="closeModal()">Concluir</button>
      </div>
    </div>
    `,
    true
  );

  document.getElementById("btn-mgr-sync-all")?.addEventListener("click", async () => {
    closeModal();
    toast("Verificando e corrigindo todos os cursos importados do Telegram...");
    try {
      const res = await api(`/api/profiles/${state.profile.id}/courses/sync-all-telegram`, { method: "POST" });
      toast(
        res.total_added || res.total_paired
          ? `Concluído! +${res.total_added} aula(s) recuperada(s) e ${res.total_paired} pareada(s) em ${res.courses_checked} curso(s).`
          : `Todos os ${res.courses_checked} curso(s) do Telegram já estão completos e ordenados!`
      );
      await loadCoursesView();
    } catch (err) {
      toast(err.message || "Erro ao sincronizar cursos.", true);
    }
  });
  document.getElementById("btn-mgr-go-tg")?.addEventListener("click", () => {
    closeModal();
    switchView("telegram");
  });
  document.getElementById("btn-mgr-new-manual")?.addEventListener("click", () => {
    closeModal();
    showCourseModal(null);
  });
  document.querySelectorAll("[data-mgr-sync]").forEach((b) =>
    b.addEventListener("click", async () => {
      closeModal();
      await syncCourseFromTelegram(Number(b.dataset.mgrSync));
    })
  );
  document.querySelectorAll("[data-mgr-edit]").forEach((b) =>
    b.addEventListener("click", () => {
      const c = state.courses.find((x) => x.id === Number(b.dataset.mgrEdit));
      if (c) {
        closeModal();
        showCourseModal(c);
      }
    })
  );
  document.querySelectorAll("[data-mgr-remove]").forEach((b) =>
    b.addEventListener("click", () => {
      const c = state.courses.find((x) => x.id === Number(b.dataset.mgrRemove));
      if (c) showRemoveCourseModal(c);
    })
  );
}

function openCourseManageModal(course) {
  if (!course) return;
  const pid = state.profile.id;
  const isTg = Boolean(course.telegram_chat_id);

  openModal(
    `Gerenciar Curso — ${escapeHtml(course.name)}`,
    `
    <div class="stack gap-md">
      <div class="stack gap-xs">
        <strong style="font-size:0.86rem;">Ações do Curso</strong>
        <div class="row gap-xs wrap">
          ${isTg ? `<button type="button" id="btn-cm-sync" class="btn btn-primary btn-sm">↻ Sincronizar Telegram</button>` : ""}
          <button type="button" id="btn-cm-organize" class="btn btn-secondary btn-sm">Organizar Sumário em Módulos</button>
          <button type="button" id="btn-cm-pair" class="btn btn-secondary btn-sm">Parear Materiais às Aulas</button>
          <button type="button" id="btn-cm-edit" class="btn btn-ghost btn-sm">Editar Nome / Cor / Meta</button>
          <button type="button" id="btn-cm-new-mod" class="btn btn-ghost btn-sm">+ Novo Módulo</button>
          <button type="button" id="btn-cm-new-lesson" class="btn btn-ghost btn-sm">+ Nova Aula</button>
        </div>
      </div>

      ${
        state.modules.length
          ? `
          <details class="card" style="padding:10px 14px;">
            <summary style="cursor:pointer;font-weight:700;font-size:0.86rem;">Módulos (${state.modules.length})</summary>
            <div class="stack gap-xs" style="margin-top:10px;max-height:200px;overflow-y:auto;">
              ${state.modules
                .map(
                  (m) => `
                  <div class="list-row">
                    <span>${escapeHtml(m.title)}</span>
                    <div class="row gap-xs">
                      <button type="button" class="btn btn-xs btn-ghost" data-cm-add-lesson-mod="${m.id}">+ Aula</button>
                      <button type="button" class="btn btn-xs btn-danger-ghost" data-cm-del-mod="${m.id}">Excluir</button>
                    </div>
                  </div>`
                )
                .join("")}
            </div>
          </details>
          `
          : ""
      }

      ${
        state.lessons.length
          ? `
          <details class="card" style="padding:10px 14px;">
            <summary style="cursor:pointer;font-weight:700;font-size:0.86rem;">Editar ou Remover Aulas (${state.lessons.length})</summary>
            <div class="stack gap-xs" style="margin-top:10px;max-height:240px;overflow-y:auto;">
              ${state.lessons
                .map(
                  (l) => `
                  <div class="list-row">
                    <span style="font-size:0.84rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(l.title)}</span>
                    <div class="row gap-xs" style="flex-shrink:0;">
                      <button type="button" class="btn btn-xs btn-ghost" data-cm-edit-lesson="${l.id}">Editar</button>
                      <button type="button" class="btn btn-xs btn-danger-ghost" data-cm-del-lesson="${l.id}">Remover</button>
                    </div>
                  </div>`
                )
                .join("")}
            </div>
          </details>
          `
          : ""
      }

      <div class="row space-between align-center wrap gap-sm" style="padding-top:10px;border-top:1px solid var(--border);">
        <button type="button" id="btn-cm-delete-course" class="btn btn-danger-ghost btn-sm">Remover Curso de Meus Cursos</button>
        <button type="button" class="btn btn-primary btn-sm" onclick="closeModal()">Fechar</button>
      </div>
    </div>
    `,
    true
  );

  document.getElementById("btn-cm-sync")?.addEventListener("click", async () => {
    closeModal();
    await syncCourseFromTelegram(course.id);
  });
  document.getElementById("btn-cm-organize")?.addEventListener("click", async () => {
    closeModal();
    if (window.MedInteliHub) await window.MedInteliHub.openOrganizeCourseModal(course.id);
  });
  document.getElementById("btn-cm-pair")?.addEventListener("click", async () => {
    try {
      const res = await api(`/api/profiles/${pid}/courses/${course.id}/pair-pdfs`, { method: "POST" });
      closeModal();
      toast(
        res.paired_count
          ? `${res.paired_count} material(is) vinculado(s) às aulas!`
          : "Aulas organizadas! Nenhum material solto restante."
      );
      await loadCoursesView();
    } catch (err) {
      toast(err.message, true);
    }
  });
  document.getElementById("btn-cm-edit")?.addEventListener("click", () => {
    closeModal();
    showCourseModal(course);
  });
  document.getElementById("btn-cm-new-mod")?.addEventListener("click", () => {
    closeModal();
    showModuleModal(course.id);
  });
  document.getElementById("btn-cm-new-lesson")?.addEventListener("click", () => {
    closeModal();
    showLessonModal(course.id);
  });
  document.getElementById("btn-cm-delete-course")?.addEventListener("click", () => {
    showRemoveCourseModal(course);
  });

  document.querySelectorAll("[data-cm-add-lesson-mod]").forEach((b) =>
    b.addEventListener("click", () => {
      closeModal();
      showLessonModal(course.id, Number(b.dataset.cmAddLessonMod));
    })
  );
  document.querySelectorAll("[data-cm-del-mod]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (!confirm("Excluir módulo? As aulas continuarão salvas no curso.")) return;
      await api(`/api/profiles/${pid}/modules/${b.dataset.cmDelMod}`, { method: "DELETE" });
      toast("Módulo excluído.");
      closeModal();
      await loadCoursesView();
    })
  );
  document.querySelectorAll("[data-cm-edit-lesson]").forEach((b) =>
    b.addEventListener("click", () => {
      const l = state.lessons.find((x) => x.id === Number(b.dataset.cmEditLesson));
      if (l) {
        closeModal();
        showLessonModal(course.id, l.module_id, l);
      }
    })
  );
  document.querySelectorAll("[data-cm-del-lesson]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (!confirm("Remover esta aula do curso? (O progresso no Telegram continua salvo na memória.)")) return;
      await api(`/api/profiles/${pid}/lessons/${b.dataset.cmDelLesson}`, { method: "DELETE" });
      toast("Aula removida (progresso preservado).");
      closeModal();
      await loadCoursesView();
    })
  );
}

async function syncCourseFromTelegram(courseId) {
  toast("Sincronizando novas aulas do Telegram...");
  try {
    const res = await api(`/api/profiles/${state.profile.id}/courses/${courseId}/sync`, { method: "POST" });
    const msg = res.imported_count
      ? `Sincronizado! ${res.imported_count} nova(s) aula(s) adicionada(s).`
      : "Curso já está atualizado com o Telegram!";
    toast(msg);
    if (state.currentView === "courses") await loadCoursesView();
    else if (state.currentView === "telegram") await refreshTelegramSourceState();
  } catch (err) {
    toast(err.message, true);
  }
}

function showRemoveCourseModal(course, onAfterRemove = null) {
  const isTg = Boolean(course.telegram_chat_id);
  openModal(
    "Remover de Meus Cursos",
    `
    <div class="stack gap-md">
      <p style="margin:0;">Deseja remover <strong>${escapeHtml(course.name)}</strong> da lista <strong>Meus Cursos</strong>?</p>
      ${
        isTg
          ? `
          <label style="display:flex;align-items:flex-start;gap:10px;padding:12px;border-radius:10px;background:var(--bg-surface);border:1px solid var(--border);cursor:pointer;">
            <input type="checkbox" id="rm-keep-progress" checked style="margin-top:3px;" />
            <div>
              <strong>Manter meu progresso salvo na memória</strong>
              <small class="muted block">O tempo de cada vídeo, página dos PDFs, aulas concluídas e anotações continuam guardados. Se você importar este canal/tópico de novo no futuro, tudo volta de onde parou!</small>
            </div>
          </label>
          `
          : `<p class="muted" style="margin:0;">Isso removerá o curso e seus itens pendentes do cronograma.</p>`
      }
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Permanecer com o Curso</button>
        <button type="button" id="btn-confirm-remove-course" class="btn btn-danger">Remover de Meus Cursos</button>
      </div>
    </div>
    `
  );

  document.getElementById("btn-confirm-remove-course").addEventListener("click", async () => {
    const keepEl = document.getElementById("rm-keep-progress");
    const keep = keepEl ? keepEl.checked : true;
    await api(`/api/profiles/${state.profile.id}/courses/${course.id}?keep_progress=${keep}`, {
      method: "DELETE",
    });
    closeModal();
    if (state.selectedCourseId === course.id) state.selectedCourseId = null;
    toast(
      keep && isTg
        ? "Curso removido de Meus Cursos — seu progresso continua salvo!"
        : "Curso removido de Meus Cursos."
    );
    if (onAfterRemove) await onAfterRemove();
    else await loadCoursesView();
  });
}

async function renderCourseDetail(course) {
  const pid = state.profile.id;
  const [modules, lessons, hierarchy] = await Promise.all([
    api(`/api/profiles/${pid}/modules?area_id=${course.id}`),
    api(`/api/profiles/${pid}/lessons?area_id=${course.id}`),
    api(`/api/profiles/${pid}/courses/${course.id}/hierarchy`).catch(() => null),
  ]);
  state.modules = modules;
  state.lessons = lessons;
  state.courseHierarchy = hierarchy;

  if (state.courseNavCourseId !== course.id) {
    state.courseNavCourseId = course.id;
    state.courseNavFrenteId = null;
    state.courseNavSubtopicId = null;
    state.courseNavModuleId = null;
    const frentesCount = (hierarchy?.frentes || []).length;
    state.courseNavMode = frentesCount >= 2 || lessons.length >= 16 ? "hierarchy" : "all";
  }

  document.querySelectorAll("#course-nav-mode-toggle [data-course-nav]").forEach((b) =>
    b.classList.toggle("active", b.dataset.courseNav === state.courseNavMode)
  );

  document.getElementById("courses-grid").classList.add("hidden");
  document.getElementById("course-detail-panel").classList.remove("hidden");
  document.getElementById("detail-course-name").textContent = course.name;
  document.getElementById("detail-course-desc").textContent =
    course.description || `Meta semanal: ${course.weekly_goal_min} min`;

  const isTg = Boolean(course.telegram_chat_id);
  const srcBadge = document.getElementById("detail-course-source");
  srcBadge.className = isTg ? "badge badge-success" : "badge";
  srcBadge.textContent = isTg
    ? course.telegram_topic_name
      ? `Telegram • ${course.telegram_chat_name} / ${course.telegram_topic_name}`
      : `Telegram • ${course.telegram_chat_name || "Canal vinculado"}`
    : "Curso Manual";

  // Hero progress & stats
  const totalCount = lessons.length;
  const doneCount = lessons.filter((l) => l.completed).length;
  const totalMin = lessons.reduce((acc, l) => acc + (Number(l.estimated_minutes) || 0), 0);
  const pct = totalCount ? Math.round((doneCount / totalCount) * 100) : 0;

  document.getElementById("detail-stat-progress").textContent = `${doneCount} / ${totalCount} aulas concluídas`;
  document.getElementById("detail-stat-duration").textContent = `${formatDurationLabel(totalMin)} de conteúdo`;
  document.getElementById("detail-stat-pct").textContent = `${pct}%`;
  const fillEl = document.getElementById("detail-progress-fill");
  fillEl.style.width = `${pct}%`;
  fillEl.style.background = course.color || "var(--primary)";

  document.getElementById("course-lesson-search").value = state.courseSearch;
  renderCourseLessonsContent(course);
}

function renderCourseLessonsContent(course) {
  const pid = state.profile.id;
  const q = (state.courseSearch || "").toLowerCase().trim();
  const filter = state.courseFilter || "all";
  const breadEl = document.getElementById("course-hierarchy-breadcrumb");

  const filteredLessons = state.lessons.filter((l) => {
    if (filter === "pending" && l.completed) return false;
    if (filter === "done" && !l.completed) return false;
    if (q) {
      const hay = `${l.title || ""} ${l.description || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const container = document.getElementById("course-modules-container");
  const isGrid = state.courseViewMode !== "list";

  const bindLessonItemActions = () => {
    container.querySelectorAll("[data-play-lesson]").forEach((b) =>
      b.addEventListener("click", () => openLessonPlayer(Number(b.dataset.playLesson), "courses"))
    );
    container.querySelectorAll("[data-toggle-lesson]").forEach((b) =>
      b.addEventListener("click", async (e) => {
        e.stopPropagation();
        const id = Number(b.dataset.toggleLesson);
        const next = b.dataset.completed === "1" ? 0 : 1;
        await api(`/api/profiles/${pid}/lessons/${id}`, { method: "PATCH", body: { completed: next } });
        await loadCoursesView();
      })
    );
  };

  // Hierarchical drill-down mode: Frente / Tópico -> Subtópico -> Módulo -> Aulas (bypassed when searching)
  const frentes = state.courseHierarchy?.frentes || [];
  if (state.courseNavMode === "hierarchy" && frentes.length && !q) {
    const lessonById = new Map(filteredLessons.map((l) => [l.id, l]));
    const activeFrente = frentes.find((f) => f.id === state.courseNavFrenteId) || null;
    const activeSub = activeFrente
      ? (activeFrente.subtopics || []).find((s) => s.id === state.courseNavSubtopicId) || null
      : null;
    const activeMod = activeSub
      ? (activeSub.modules || []).find((m) => m.id === state.courseNavModuleId) || null
      : null;

    if (breadEl) {
      breadEl.classList.remove("hidden");
      const hasSingleSub = Boolean(activeFrente && (activeFrente.subtopics || []).length <= 1);
      const crumbs = [
        `<button type="button" class="crumb-btn ${!activeFrente ? "current" : ""}" data-crumb="root">Assuntos (${frentes.length})</button>`,
      ];
      if (activeFrente) {
        crumbs.push(`<span class="crumb-sep">/</span>`);
        crumbs.push(
          `<button type="button" class="crumb-btn ${(!activeSub || (hasSingleSub && !activeMod)) ? "current" : ""}" data-crumb="frente">${escapeHtml(activeFrente.name)}</button>`
        );
      }
      if (activeSub && !hasSingleSub) {
        crumbs.push(`<span class="crumb-sep">/</span>`);
        crumbs.push(
          `<button type="button" class="crumb-btn ${!activeMod ? "current" : ""}" data-crumb="subtopic">${escapeHtml(activeSub.name)}</button>`
        );
      }
      if (activeMod) {
        crumbs.push(`<span class="crumb-sep">/</span>`);
        crumbs.push(`<span class="crumb-btn current">${escapeHtml(activeMod.name)}</span>`);
      }
      breadEl.innerHTML = crumbs.join("");
      breadEl.querySelectorAll("[data-crumb]").forEach((btn) =>
        btn.addEventListener("click", () => {
          const target = btn.dataset.crumb;
          if (target === "root") {
            state.courseNavFrenteId = null;
            state.courseNavSubtopicId = null;
            state.courseNavModuleId = null;
          } else if (target === "frente") {
            if (hasSingleSub && activeFrente.subtopics?.length === 1) {
              state.courseNavSubtopicId = activeFrente.subtopics[0].id;
              state.courseNavModuleId = null;
            } else {
              state.courseNavSubtopicId = null;
              state.courseNavModuleId = null;
            }
          } else if (target === "subtopic") {
            state.courseNavModuleId = null;
          }
          renderCourseLessonsContent(course);
        })
      );
    }

    const accent = course.color || "var(--primary)";

    // Level 1: Frentes / Assuntos (em ordem exata do Telegram)
    if (!activeFrente) {
      container.innerHTML = `
        <div class="hierarchy-grid">
          ${frentes
            .map((f) => {
              const pct = f.lessons_count ? Math.round((f.completed_count / f.lessons_count) * 100) : 0;
              const modsTotal = (f.subtopics || []).reduce((acc, s) => acc + (s.modules?.length || 0), 0);
              const previewMods = (f.subtopics || [])
                .flatMap((s) => s.modules || [])
                .slice(0, 3)
                .map((m) => m.name)
                .join(" • ");
              return `
                <button type="button" class="card hierarchy-card" data-pick-frente="${escapeHtml(f.id)}">
                  <div class="row space-between align-center gap-xs">
                    <span class="badge">${modsTotal} ${modsTotal === 1 ? "módulo" : "módulos"}</span>
                    <span class="badge ${pct === 100 && f.lessons_count ? "badge-success" : ""}">${pct}%</span>
                  </div>
                  <h3>${escapeHtml(f.name)}</h3>
                  <small class="muted hierarchy-preview">${escapeHtml(previewMods)}${modsTotal > 3 ? "…" : ""}</small>
                  <div class="hierarchy-footer">
                    <div class="row space-between muted" style="font-size:0.78rem;margin-bottom:5px;">
                      <span>${f.completed_count}/${f.lessons_count} aulas</span>
                      <span>${formatDurationLabel(f.duration_minutes)}</span>
                    </div>
                    <div class="progress-bar" style="height:6px;">
                      <div class="progress-fill" style="width:${pct}%;background:${escapeHtml(accent)};"></div>
                    </div>
                  </div>
                </button>
              `;
            })
            .join("")}
        </div>
      `;
      container.querySelectorAll("[data-pick-frente]").forEach((btn) =>
        btn.addEventListener("click", () => {
          state.courseNavFrenteId = btn.dataset.pickFrente;
          const fObj = frentes.find((x) => x.id === state.courseNavFrenteId);
          // Auto-enter directly into Modules when there's only 1 subtopic (no redundant mini-subtopic layer!)
          if (fObj && fObj.subtopics.length === 1) {
            state.courseNavSubtopicId = fObj.subtopics[0].id;
            state.courseNavModuleId = fObj.subtopics[0].modules.length === 1 ? fObj.subtopics[0].modules[0].id : null;
          } else {
            state.courseNavSubtopicId = null;
            state.courseNavModuleId = null;
          }
          renderCourseLessonsContent(course);
        })
      );
      return;
    }

    // Level 2: Subtópicos inside selected Frente (only shown if there are multiple distinct subtopics)
    if (!activeSub) {
      container.innerHTML = `
        <div class="hierarchy-grid">
          ${(activeFrente.subtopics || [])
            .map((s) => {
              const pct = s.lessons_count ? Math.round((s.completed_count / s.lessons_count) * 100) : 0;
              return `
                <button type="button" class="card hierarchy-card" data-pick-sub="${escapeHtml(s.id)}">
                  <div class="row space-between align-center gap-xs">
                    <span class="badge">${s.modules_count} ${s.modules_count === 1 ? "módulo" : "módulos"}</span>
                    <span class="badge ${pct === 100 && s.lessons_count ? "badge-success" : ""}">${pct}%</span>
                  </div>
                  <h3>${escapeHtml(s.name)}</h3>
                  <small class="muted">${escapeHtml(activeFrente.name)}</small>
                  <div class="hierarchy-footer">
                    <div class="row space-between muted" style="font-size:0.78rem;margin-bottom:5px;">
                      <span>${s.completed_count}/${s.lessons_count} aulas</span>
                      <span>${formatDurationLabel(s.duration_minutes)}</span>
                    </div>
                    <div class="progress-bar" style="height:6px;">
                      <div class="progress-fill" style="width:${pct}%;background:${escapeHtml(accent)};"></div>
                    </div>
                  </div>
                </button>
              `;
            })
            .join("")}
        </div>
      `;
      container.querySelectorAll("[data-pick-sub]").forEach((btn) =>
        btn.addEventListener("click", () => {
          state.courseNavSubtopicId = btn.dataset.pickSub;
          const sObj = (activeFrente.subtopics || []).find((x) => x.id === state.courseNavSubtopicId);
          state.courseNavModuleId = sObj && sObj.modules.length === 1 ? sObj.modules[0].id : null;
          renderCourseLessonsContent(course);
        })
      );
      return;
    }

    // Level 3: Módulos inside selected Assunto (in exact Telegram order)
    if (!activeMod) {
      container.innerHTML = `
        <div class="hierarchy-grid">
          ${(activeSub.modules || [])
            .map((m) => {
              const pct = m.lessons_count ? Math.round((m.completed_count / m.lessons_count) * 100) : 0;
              return `
                <button type="button" class="card hierarchy-card" data-pick-mod="${escapeHtml(m.id)}">
                  <div class="row space-between align-center gap-xs">
                    <span class="badge">Módulo</span>
                    <span class="badge ${pct === 100 && m.lessons_count ? "badge-success" : ""}">${pct}%</span>
                  </div>
                  <h3>${escapeHtml(m.name)}</h3>
                  <small class="muted">${escapeHtml(activeFrente.name)}</small>
                  <div class="hierarchy-footer">
                    <div class="row space-between muted" style="font-size:0.78rem;margin-bottom:5px;">
                      <span>${m.completed_count}/${m.lessons_count} aulas</span>
                      <span>${formatDurationLabel(m.duration_minutes)}</span>
                    </div>
                    <div class="progress-bar" style="height:6px;">
                      <div class="progress-fill" style="width:${pct}%;background:${escapeHtml(accent)};"></div>
                    </div>
                  </div>
                </button>
              `;
            })
            .join("")}
        </div>
      `;
      container.querySelectorAll("[data-pick-mod]").forEach((btn) =>
        btn.addEventListener("click", () => {
          state.courseNavModuleId = btn.dataset.pickMod;
          renderCourseLessonsContent(course);
        })
      );
      return;
    }

    // Level 4: Aulas inside selected Módulo
    const modLessons = (activeMod.lesson_ids || []).map((id) => lessonById.get(id)).filter(Boolean);
    const modDone = modLessons.filter((l) => l.completed).length;
    const modMin = modLessons.reduce((acc, l) => acc + (Number(l.estimated_minutes) || 0), 0);
    container.innerHTML = `
      <div class="module-box">
        <div class="module-header wrap gap-sm">
          <div>
            <h3>${escapeHtml(activeMod.name)} <span class="muted">(${modLessons.length} • ${formatDurationLabel(modMin)})</span></h3>
          </div>
          <span class="badge ${modDone === modLessons.length && modLessons.length ? "badge-success" : ""}">${modDone}/${modLessons.length} concluídas</span>
        </div>
        ${
          modLessons.length
            ? isGrid
              ? `<div class="lessons-grid">${modLessons.map((l) => renderLessonCard(l, course)).join("")}</div>`
              : `<div class="item-list">${modLessons.map((l) => renderLessonRow(l)).join("")}</div>`
            : `<p class="muted">Nenhuma aula neste módulo com o filtro atual (${filter}).</p>`
        }
      </div>
    `;
    bindLessonItemActions();
    return;
  }

  // Flat "Todas as Aulas" / Search mode
  if (breadEl) breadEl.classList.add("hidden");
  const groups = [];
  for (const mod of state.modules) {
    groups.push({
      module: mod,
      lessons: filteredLessons.filter((l) => l.module_id === mod.id),
    });
  }
  const looseLessons = filteredLessons.filter((l) => !l.module_id);
  if (looseLessons.length || !state.modules.length) {
    groups.push({
      module: null,
      lessons: looseLessons,
    });
  }

  container.innerHTML = groups
    .map((g) => {
      const modTitle = g.module ? g.module.title : "Aulas do Curso";
      const modMin = g.lessons.reduce((acc, l) => acc + (Number(l.estimated_minutes) || 0), 0);
      const modDone = g.lessons.filter((l) => l.completed).length;
      return `
        <div class="module-box">
          <div class="module-header wrap gap-sm">
            <div>
              <h3>${escapeHtml(modTitle)} <span class="muted">(${g.lessons.length} • ${formatDurationLabel(modMin)})</span></h3>
            </div>
            <span class="badge ${modDone === g.lessons.length && g.lessons.length ? "badge-success" : ""}">${modDone}/${g.lessons.length} concluídas</span>
          </div>
          ${
            g.lessons.length
              ? isGrid
                ? `<div class="lessons-grid">${g.lessons.map((l) => renderLessonCard(l, course)).join("")}</div>`
                : `<div class="item-list">${g.lessons.map((l) => renderLessonRow(l)).join("")}</div>`
              : `<p class="muted">Nenhuma aula encontrada com o filtro atual.</p>`
          }
        </div>
      `;
    })
    .join("");

  bindLessonItemActions();
}

function renderLessonCard(l, course) {
  const hasVideo = Boolean(l.video_source);
  const durLabel = formatDurationLabel(l.estimated_minutes, l.video_duration_sec);
  const badgeText = extractLessonBadge(l.title);
  const totalSec = l.video_duration_sec > 0 ? l.video_duration_sec : (Number(l.estimated_minutes) || 30) * 60;
  const watchPct = l.completed
    ? 100
    : hasVideo && l.video_position_sec > 0
      ? Math.min(96, Math.round((l.video_position_sec / totalSec) * 100))
      : 0;

  const ctaLabel = l.completed
    ? "Revisar"
    : l.video_position_sec > 10
      ? "Continuar"
      : hasVideo
        ? "Assistir"
        : "Abrir Aula";
  const statusLabel = l.completed
    ? "Concluída"
    : l.video_position_sec > 10
      ? `Parou em ${formatTimeShort(l.video_position_sec)}`
      : "Pronta para estudar";
  const accent = course?.color || "#10b981";

  const thumbUrl = state.profile ? `/api/profiles/${state.profile.id}/lessons/${l.id}/thumb` : "";

  return `
    <article class="lesson-card ${l.completed ? "done" : ""}">
      <div class="lesson-thumb" data-play-lesson="${l.id}" style="box-shadow: inset 0 0 0 1px ${escapeHtml(accent)}22;">
        ${thumbUrl ? `<img class="lesson-thumb-img" src="${thumbUrl}" loading="lazy" decoding="async" alt="" onerror="this.remove()" />` : ""}
        <div class="lesson-thumb-scrim" aria-hidden="true"></div>
        <div class="lesson-thumb-top">
          <span class="lesson-num-pill">${escapeHtml(badgeText)}</span>
          ${l.completed ? `<span class="badge badge-success" style="font-size:0.7rem;">✓ Feita</span>` : ""}
        </div>

        <div class="lesson-play-circle" aria-hidden="true">
          <svg style="width:20px;height:20px;margin-left:2px;" viewBox="0 0 24 24" fill="currentColor"><polygon points="6 4 20 12 6 20 6 4"/></svg>
        </div>

        <div class="lesson-thumb-bottom">
          <span class="lesson-thumb-status">${escapeHtml(statusLabel)}</span>
          <span class="lesson-duration-pill">
            <svg style="width:12px;height:12px;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
            ${escapeHtml(durLabel)}
          </span>
        </div>

        <div class="lesson-thumb-progress">
          <div class="lesson-thumb-progress-fill" style="width:${watchPct}%;background:${escapeHtml(accent)};"></div>
        </div>
      </div>

      <div class="lesson-card-body">
        <div class="lesson-card-title" data-play-lesson="${l.id}" title="${escapeHtml(l.title)}">${escapeHtml(l.title)}</div>
      </div>

      <div class="lesson-card-footer">
        <button class="btn btn-sm btn-primary" data-play-lesson="${l.id}">${ctaLabel}</button>
        <button class="btn btn-xs ${l.completed ? "btn-primary" : "btn-ghost"}" data-toggle-lesson="${l.id}" data-completed="${l.completed ? "1" : "0"}" title="${l.completed ? "Marcar como pendente" : "Marcar como concluída"}">
          ${l.completed ? "✓ Concluída" : "○ Marcar"}
        </button>
      </div>
    </article>
  `;
}

function renderLessonRow(l) {
  const durLabel = formatDurationLabel(l.estimated_minutes, l.video_duration_sec);
  const progressInfo = l.video_position_sec > 5 && !l.completed ? `parou em ${formatTimeShort(l.video_position_sec)}` : "";
  const thumbUrl = state.profile ? `/api/profiles/${state.profile.id}/lessons/${l.id}/thumb` : "";
  return `
    <div class="list-row ${l.completed ? "done" : ""}">
      <div class="row gap-sm align-center">
        <button class="btn btn-xs ${l.completed ? "btn-primary" : "btn-ghost"}" data-toggle-lesson="${l.id}" data-completed="${l.completed ? "1" : "0"}" title="Marcar concluída">
          ${l.completed ? "✓" : "○"}
        </button>
        ${thumbUrl ? `<img class="lesson-row-thumb" src="${thumbUrl}" loading="lazy" decoding="async" alt="" data-play-lesson="${l.id}" onerror="this.remove()" />` : ""}
        <div>
          <div class="row-title">${escapeHtml(l.title)}</div>
          <div class="row-meta">
            <span>${escapeHtml(durLabel)}</span>
            ${progressInfo ? `<span class="badge badge-success">${escapeHtml(progressInfo)}</span>` : ""}
          </div>
        </div>
      </div>
      <div class="row gap-xs">
        <button class="btn btn-sm btn-primary" data-play-lesson="${l.id}">${l.completed ? "Revisar" : "Estudar"}</button>
      </div>
    </div>
  `;
}

function showCourseModal(existing = null) {
  const isEdit = Boolean(existing);
  const initialColor = existing?.color || "#10b981";
  openModal(
    isEdit ? "Editar Curso" : "Novo Curso Manual",
    `
    <form id="form-course" class="form-grid">
      <label>Nome do Curso
        <input type="text" id="cr-name" class="input" required value="${escapeHtml(existing?.name || "")}" placeholder="Ex: Cardiologia, Clínica Médica..." />
      </label>
      <label>Descrição
        <input type="text" id="cr-desc" class="input" value="${escapeHtml(existing?.description || "")}" placeholder="Observação ou objetivo do curso" />
      </label>
      <div class="form-row-2">
        <label>Meta semanal (minutos)
          <input type="number" id="cr-goal" class="input" min="15" max="3000" value="${existing?.weekly_goal_min || 180}" />
        </label>
        <label>Prioridade no cronograma
          <select id="cr-prio" class="input">
            <option value="3" ${existing?.priority === 3 ? "selected" : ""}>Alta (3)</option>
            <option value="2" ${(existing?.priority ?? 2) === 2 ? "selected" : ""}>Média (2)</option>
            <option value="1" ${existing?.priority === 1 ? "selected" : ""}>Baixa (1)</option>
          </select>
        </label>
      </div>
      <label>Cor do Curso
        ${renderColorPicker("cr-color", initialColor)}
      </label>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "Salvar" : "Criar Curso"}</button>
      </div>
    </form>
    `
  );

  bindColorPicker("cr-color");

  document.getElementById("form-course").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      name: document.getElementById("cr-name").value.trim(),
      description: document.getElementById("cr-desc").value.trim(),
      color: getPickedColor("cr-color", initialColor),
      weekly_goal_min: Number(document.getElementById("cr-goal").value) || 180,
      priority: Number(document.getElementById("cr-prio").value) || 2,
    };
    const pid = state.profile.id;
    if (isEdit) {
      await api(`/api/profiles/${pid}/courses/${existing.id}`, { method: "PATCH", body: payload });
      toast("Curso atualizado!");
    } else {
      await api(`/api/profiles/${pid}/courses`, { method: "POST", body: payload });
      toast("Curso criado!");
    }
    closeModal();
    await loadCoursesView();
  });
}

function showModuleModal(courseId) {
  openModal(
    "Novo Módulo",
    `
    <form id="form-module" class="form-grid">
      <label>Título do Módulo
        <input type="text" id="mod-title" class="input" required placeholder="Ex: Módulo 1 — Fundamentos" />
      </label>
      <label>Descrição
        <input type="text" id="mod-desc" class="input" placeholder="Opcional" />
      </label>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">Criar Módulo</button>
      </div>
    </form>
    `
  );

  document.getElementById("form-module").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api(`/api/profiles/${state.profile.id}/modules`, {
      method: "POST",
      body: {
        area_id: courseId,
        title: document.getElementById("mod-title").value.trim(),
        description: document.getElementById("mod-desc").value.trim(),
      },
    });
    closeModal();
    toast("Módulo criado!");
    await loadCoursesView();
  });
}

function showLessonModal(courseId, moduleId = null, existing = null) {
  const isEdit = Boolean(existing);
  openModal(
    isEdit ? "Editar Aula" : "Nova Aula",
    `
    <form id="form-lesson" class="form-grid">
      <label>Título da Aula
        <input type="text" id="ls-title" class="input" required value="${escapeHtml(existing?.title || "")}" placeholder="Ex: Aula 01 — Introdução" />
      </label>
      <div class="form-row-2">
        <label>Módulo
          <select id="ls-module" class="input">
            <option value="">Sem módulo</option>
            ${state.modules.map((m) => `<option value="${m.id}" ${(existing?.module_id ?? moduleId) === m.id ? "selected" : ""}>${escapeHtml(m.title)}</option>`).join("")}
          </select>
        </label>
        <label>Tempo estimado (min)
          <input type="number" id="ls-min" class="input" min="5" max="600" value="${existing?.estimated_minutes || 30}" />
        </label>
      </div>
      <label>Descrição
        <input type="text" id="ls-desc" class="input" value="${escapeHtml(existing?.description || "")}" placeholder="Resumo opcional da aula" />
      </label>

      <hr style="border:none;border-top:1px solid var(--border);" />
      <div class="form-row-2">
        <label>Fonte do Vídeo
          <select id="ls-vsrc" class="input">
            <option value="" ${!existing?.video_source ? "selected" : ""}>Sem vídeo</option>
            <option value="telegram" ${existing?.video_source === "telegram" ? "selected" : ""}>Telegram (chat_id + msg_id)</option>
            <option value="local" ${existing?.video_source === "local" ? "selected" : ""}>Arquivo local no PC</option>
            <option value="url" ${existing?.video_source === "url" ? "selected" : ""}>URL direta (MP4/WebM)</option>
          </select>
        </label>
        <label>Caminho local ou URL do Vídeo
          <input type="text" id="ls-vpath" class="input" value="${escapeHtml(existing?.video_path || "")}" placeholder="/caminho/video.mp4 ou https://..." />
        </label>
      </div>
      <div class="form-row-2">
        <label>Telegram Video Chat ID
          <input type="text" id="ls-vchat" class="input" value="${escapeHtml(existing?.video_chat_id || "")}" placeholder="Opcional" />
        </label>
        <label>Telegram Video Message ID
          <input type="number" id="ls-vmsg" class="input" value="${existing?.video_message_id || ""}" placeholder="Opcional" />
        </label>
      </div>

      <hr style="border:none;border-top:1px solid var(--border);" />
      <div class="form-row-2">
        <label>Fonte do PDF
          <select id="ls-psrc" class="input">
            <option value="" ${!existing?.pdf_source ? "selected" : ""}>Sem PDF</option>
            <option value="telegram" ${existing?.pdf_source === "telegram" ? "selected" : ""}>Telegram (chat_id + msg_id)</option>
            <option value="local" ${existing?.pdf_source === "local" ? "selected" : ""}>Arquivo local no PC</option>
            <option value="url" ${existing?.pdf_source === "url" ? "selected" : ""}>URL direta (PDF)</option>
          </select>
        </label>
        <label>Caminho local ou URL do PDF
          <input type="text" id="ls-ppath" class="input" value="${escapeHtml(existing?.pdf_path || "")}" placeholder="/caminho/apostila.pdf ou https://..." />
        </label>
      </div>
      <div class="form-row-2">
        <label>Telegram PDF Chat ID
          <input type="text" id="ls-pchat" class="input" value="${escapeHtml(existing?.pdf_chat_id || "")}" placeholder="Opcional" />
        </label>
        <label>Telegram PDF Message ID
          <input type="number" id="ls-pmsg" class="input" value="${existing?.pdf_message_id || ""}" placeholder="Opcional" />
        </label>
      </div>

      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "Salvar Aula" : "Criar Aula"}</button>
      </div>
    </form>
    `
  );

  document.getElementById("form-lesson").addEventListener("submit", async (e) => {
    e.preventDefault();
    const modVal = document.getElementById("ls-module").value;
    const vmsg = document.getElementById("ls-vmsg").value;
    const pmsg = document.getElementById("ls-pmsg").value;
    const payload = {
      area_id: courseId,
      module_id: modVal ? Number(modVal) : null,
      title: document.getElementById("ls-title").value.trim(),
      description: document.getElementById("ls-desc").value.trim(),
      estimated_minutes: Number(document.getElementById("ls-min").value) || 30,
      video_source: document.getElementById("ls-vsrc").value,
      video_path: document.getElementById("ls-vpath").value.trim(),
      video_chat_id: document.getElementById("ls-vchat").value.trim(),
      video_message_id: vmsg ? Number(vmsg) : null,
      pdf_source: document.getElementById("ls-psrc").value,
      pdf_path: document.getElementById("ls-ppath").value.trim(),
      pdf_chat_id: document.getElementById("ls-pchat").value.trim(),
      pdf_message_id: pmsg ? Number(pmsg) : null,
    };
    const pid = state.profile.id;
    if (isEdit) {
      await api(`/api/profiles/${pid}/lessons/${existing.id}`, { method: "PATCH", body: payload });
      toast("Aula atualizada!");
      if (state.currentView === "player" && state.activeLesson?.id === existing.id) {
        closeModal();
        await openLessonPlayer(existing.id, state.previousView);
        return;
      }
    } else {
      await api(`/api/profiles/${pid}/lessons`, { method: "POST", body: payload });
      toast("Aula criada!");
    }
    closeModal();
    await loadCoursesView();
  });
}

// ---------------------------------------------------------------------------
// Schedule View (Cronograma Sob Demanda)
// ---------------------------------------------------------------------------

async function loadScheduleView() {
  const pid = state.profile.id;
  state.courses = await api(`/api/profiles/${pid}/courses`);
  if (window.MedInteliExtras) {
    window.MedInteliExtras.renderScheduleViabilityPanel();
  }

  const courseSelect = document.getElementById("sched-filter-course");
  const currentVal = courseSelect.value;
  courseSelect.innerHTML =
    `<option value="">Todos os Cursos</option>` +
    state.courses.map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("");
  courseSelect.value = currentVal;

  const params = new URLSearchParams();
  if (courseSelect.value) params.set("area_id", courseSelect.value);
  const statusVal = document.getElementById("sched-filter-status").value;
  if (statusVal) params.set("status", statusVal);

  state.schedule = await api(`/api/profiles/${pid}/schedule?${params.toString()}`);
  const timeline = document.getElementById("schedule-timeline");

  if (!state.schedule.length) {
    timeline.innerHTML = `
      <div class="card">
        <p class="muted">Nenhum item no cronograma ainda. Importe seus cursos do Telegram e clique em <strong>Gerar Sob Demanda</strong> ou peça ao <strong>Agente de Estudos</strong>!</p>
      </div>
    `;
    return;
  }

  const grouped = new Map();
  for (const item of state.schedule) {
    if (!grouped.has(item.scheduled_date)) grouped.set(item.scheduled_date, []);
    grouped.get(item.scheduled_date).push(item);
  }

  const today = todayISO();
  timeline.innerHTML = [...grouped.entries()]
    .map(([dt, items]) => {
      const totalMin = items.reduce((acc, i) => acc + Number(i.planned_minutes || 0), 0);
      let badge = "";
      if (dt === today) badge = `<span class="badge badge-success">Hoje</span>`;
      else if (dt < today && items.some((i) => i.status !== "concluida")) badge = `<span class="badge badge-danger">Atrasado</span>`;
      return `
        <div class="day-group">
          <div class="day-group-header">
            <div class="row gap-sm align-center">
              <strong>${formatDateBR(dt)}</strong>
              ${badge}
            </div>
            <span class="muted">${items.length} atividade(s) • ${totalMin} min</span>
          </div>
          <div class="item-list">
            ${items.map((i) => renderScheduleRow(i)).join("")}
          </div>
        </div>
      `;
    })
    .join("");

  bindScheduleRowActions(timeline);
}

function renderScheduleRow(item) {
  const isDone = item.status === "concluida";
  const typeLabel = { aula: "Aula", revisao: "Revisão", exercicio: "Exercício", custom: "Bloco" }[item.item_type] || item.item_type;
  return `
    <div class="list-row ${isDone ? "done" : ""}">
      <div class="row gap-sm align-center">
        <button class="btn btn-xs ${isDone ? "btn-primary" : "btn-ghost"}" data-sched-toggle="${item.id}" data-status="${item.status}">
          ${isDone ? "✓" : "○"}
        </button>
        <div>
          <div class="row-title">${escapeHtml(item.title)}</div>
          <div class="row-meta">
            <span class="color-dot" style="background:${escapeHtml(item.course_color || item.area_color)}"></span>
            <span>${escapeHtml(item.course_name || item.area_name)}</span>
            <span class="badge">${typeLabel}</span>
            <span>${item.planned_minutes} min</span>
            ${item.notes ? `<span>• ${escapeHtml(item.notes)}</span>` : ""}
          </div>
        </div>
      </div>
      <div class="row gap-xs">
        ${item.lesson_id ? `<button class="btn btn-sm btn-primary" data-sched-open="${item.lesson_id}">Estudar</button>` : ""}
        <button class="btn btn-xs btn-danger-ghost" data-sched-del="${item.id}">Remover</button>
      </div>
    </div>
  `;
}

function bindScheduleRowActions(root) {
  const pid = state.profile.id;
  root.querySelectorAll("[data-sched-toggle]").forEach((b) =>
    b.addEventListener("click", async () => {
      const next = b.dataset.status === "concluida" ? "pendente" : "concluida";
      await api(`/api/profiles/${pid}/schedule/${b.dataset.schedToggle}`, {
        method: "PATCH",
        body: { status: next },
      });
      if (state.currentView === "dashboard") await loadDashboard();
      else await loadScheduleView();
    })
  );
  root.querySelectorAll("[data-sched-open]").forEach((b) =>
    b.addEventListener("click", () => openLessonPlayer(Number(b.dataset.schedOpen), state.currentView))
  );
  root.querySelectorAll("[data-sched-del]").forEach((b) =>
    b.addEventListener("click", async () => {
      await api(`/api/profiles/${pid}/schedule/${b.dataset.schedDel}`, { method: "DELETE" });
      if (state.currentView === "dashboard") await loadDashboard();
      else await loadScheduleView();
    })
  );
}

async function showGenerateScheduleModal() {
  const pid = state.profile.id;
  state.courses = await api(`/api/profiles/${pid}/courses`);
  if (!state.courses.length) {
    toast("Importe pelo menos um curso do Telegram em Meus Cursos antes de gerar o cronograma.", true);
    return;
  }
  const defaultDays = new Set(
    (state.profile.study_days || "0,1,2,3,4").split(",").map((s) => Number(s.trim()))
  );

  openModal(
    "Gerar Cronograma Sob Demanda",
    `
    <form id="form-gen-sched" class="form-grid">
      <label>Escolha os cursos para incluir
        <div class="stack gap-xs" style="padding:10px;border:1px solid var(--border);border-radius:8px;background:var(--bg-surface);">
          ${state.courses
            .map(
              (c) => `
              <label style="flex-direction:row;align-items:center;gap:8px;color:var(--text);font-weight:500;">
                <input type="checkbox" name="gen-course" value="${c.id}" checked />
                <span class="color-dot" style="background:${escapeHtml(c.color)}"></span>
                <span>${escapeHtml(c.name)}</span>
                <small class="muted">(${c.lessons_count - c.completed_count} pendentes)</small>
              </label>
            `
            )
            .join("")}
        </div>
      </label>
      <div class="form-row-2">
        <label>Data de início
          <input type="date" id="gen-start" class="input" value="${todayISO()}" required />
        </label>
        <label>Minutos disponíveis por dia
          <input type="number" id="gen-min" class="input" min="15" max="720" value="${state.profile.daily_minutes || 90}" />
        </label>
      </div>
      <label>Dias da semana que vai estudar
        <div class="day-pills" id="gen-days">
          ${WEEKDAYS.map(
            (wd, i) => `<button type="button" class="day-pill ${defaultDays.has(i) ? "selected" : ""}" data-day="${i}">${wd}</button>`
          ).join("")}
        </div>
      </label>
      <label style="flex-direction:row;align-items:center;gap:8px;color:var(--text);">
        <input type="checkbox" id="gen-interleave" checked /> Intercalar cursos conforme prioridade
      </label>
      <label style="flex-direction:row;align-items:center;gap:8px;color:var(--text);">
        <input type="checkbox" id="gen-reviews" checked /> Inserir blocos automáticos de revisão ativa
      </label>
      <label style="flex-direction:row;align-items:center;gap:8px;color:var(--text);">
        <input type="checkbox" id="gen-replace" checked /> Substituir pendências futuras desses cursos
      </label>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">Gerar Cronograma</button>
      </div>
    </form>
    `
  );

  document.querySelectorAll("#gen-days .day-pill").forEach((b) => b.addEventListener("click", () => b.classList.toggle("selected")));

  document.getElementById("form-gen-sched").addEventListener("submit", async (e) => {
    e.preventDefault();
    const courseIds = [...document.querySelectorAll('input[name="gen-course"]:checked')].map((el) => Number(el.value));
    const studyDays = [...document.querySelectorAll("#gen-days .day-pill.selected")].map((b) => Number(b.dataset.day));
    const res = await api(`/api/profiles/${pid}/schedule/generate`, {
      method: "POST",
      body: {
        area_ids: courseIds,
        start_date: document.getElementById("gen-start").value,
        study_days: studyDays.length ? studyDays : [0, 1, 2, 3, 4],
        daily_minutes: Number(document.getElementById("gen-min").value) || 90,
        interleave_areas: document.getElementById("gen-interleave").checked,
        include_reviews: document.getElementById("gen-reviews").checked,
        replace_pending: document.getElementById("gen-replace").checked,
      },
    });
    closeModal();
    toast(res.created ? `Cronograma gerado com ${res.created} atividades!` : res.message || "Nada para agendar.");
    await switchView("schedule");
  });
}

async function showManualScheduleModal() {
  const pid = state.profile.id;
  const [courses, lessons] = await Promise.all([
    api(`/api/profiles/${pid}/courses`),
    api(`/api/profiles/${pid}/lessons`),
  ]);
  if (!courses.length) {
    toast("Importe ou crie um curso primeiro.", true);
    return;
  }

  openModal(
    "+ Adicionar Bloco ao Cronograma",
    `
    <form id="form-manual-sched" class="form-grid">
      <label>Curso
        <select id="ms-course" class="input" required>
          ${courses.map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("")}
        </select>
      </label>
      <label>Vincular a uma Aula existente (opcional)
        <select id="ms-lesson" class="input">
          <option value="">Bloco avulso (revisão/exercício)</option>
          ${lessons.map((l) => `<option value="${l.id}" data-course="${l.area_id}" data-title="${escapeHtml(l.title)}" data-min="${l.estimated_minutes}">[${escapeHtml(l.course_name || l.area_name)}] ${escapeHtml(l.title)}</option>`).join("")}
        </select>
      </label>
      <label>Título
        <input type="text" id="ms-title" class="input" required placeholder="Ex: Revisão do Capítulo 2" />
      </label>
      <div class="form-row-2">
        <label>Data
          <input type="date" id="ms-date" class="input" value="${todayISO()}" required />
        </label>
        <label>Duração (min)
          <input type="number" id="ms-min" class="input" min="5" max="600" value="30" />
        </label>
      </div>
      <label>Tipo
        <select id="ms-type" class="input">
          <option value="aula">Aula</option>
          <option value="revisao">Revisão</option>
          <option value="exercicio">Exercício</option>
          <option value="custom">Personalizado</option>
        </select>
      </label>
      <label>Observação
        <input type="text" id="ms-notes" class="input" placeholder="Opcional" />
      </label>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">Adicionar</button>
      </div>
    </form>
    `
  );

  document.getElementById("ms-lesson").addEventListener("change", (e) => {
    const opt = e.target.selectedOptions[0];
    if (opt && opt.value) {
      document.getElementById("ms-course").value = opt.dataset.course;
      document.getElementById("ms-title").value = opt.dataset.title;
      document.getElementById("ms-min").value = opt.dataset.min;
    }
  });

  document.getElementById("form-manual-sched").addEventListener("submit", async (e) => {
    e.preventDefault();
    const lessonVal = document.getElementById("ms-lesson").value;
    await api(`/api/profiles/${pid}/schedule`, {
      method: "POST",
      body: {
        area_id: Number(document.getElementById("ms-course").value),
        lesson_id: lessonVal ? Number(lessonVal) : null,
        title: document.getElementById("ms-title").value.trim(),
        scheduled_date: document.getElementById("ms-date").value,
        planned_minutes: Number(document.getElementById("ms-min").value) || 30,
        item_type: document.getElementById("ms-type").value,
        notes: document.getElementById("ms-notes").value.trim(),
      },
    });
    closeModal();
    toast("Bloco adicionado ao cronograma!");
    await loadScheduleView();
  });
}

// ---------------------------------------------------------------------------
// Telegram Curation View (Efficient Channel/Topic/Forum -> Meus Cursos)
// ---------------------------------------------------------------------------

async function loadTelegramView() {
  const pid = state.profile.id;
  const [status, courses, refs] = await Promise.all([
    api(`/api/profiles/${pid}/telegram/status`),
    api(`/api/profiles/${pid}/courses`),
    api(`/api/profiles/${pid}/telegram/imported`),
  ]);
  state.courses = courses;
  state.tgImportedRefs = refs;

  const statusCard = document.getElementById("tg-status-card");
  const authBox = document.getElementById("tg-auth-box");
  const browser = document.getElementById("tg-browser");
  const headerActions = document.getElementById("tg-header-actions");

  if (!status.available) {
    statusCard.innerHTML = `
      <div>
        <span class="badge badge-danger">Telethon indisponível neste Python</span>
        <p style="margin:10px 0 4px;">${escapeHtml(status.reason || "O servidor foi iniciado fora da .venv do projeto.")}</p>
        <p class="muted" style="margin:0;">Reinicie o Legacy usando <code>./start.sh</code> ou <code>.venv/bin/python run.py</code> na pasta do projeto.</p>
      </div>
    `;
    authBox.classList.add("hidden");
    browser.classList.add("hidden");
    headerActions.innerHTML = "";
    return;
  }

  if (status.connected) {
    const u = status.user || {};
    statusCard.innerHTML = `
      <div class="row space-between align-center wrap gap-sm">
        <div>
          <span class="badge badge-success">● Conectado</span>
          <strong style="margin-left:8px;">${escapeHtml(u.first_name || "Conta Telegram")} ${u.username ? `(@${escapeHtml(u.username)})` : ""}</strong>
          <div class="muted" style="margin-top:4px;">Importe canais inteiros ou tópicos como cursos em <strong>Meus Cursos</strong>. Streaming sob demanda (HTTP 206) sem ocupar o HD e progresso salvo permanentemente.</div>
        </div>
      </div>
    `;
    headerActions.innerHTML = `<button id="btn-tg-logout" class="btn btn-danger-ghost btn-sm">Desconectar Conta</button>`;
    document.getElementById("btn-tg-logout").addEventListener("click", async () => {
      if (!confirm("Desconectar a sessão do Telegram deste perfil?")) return;
      await api(`/api/profiles/${pid}/telegram/logout`, { method: "POST" });
      toast("Telegram desconectado.");
      await loadTelegramView();
    });

    authBox.classList.add("hidden");
    browser.classList.remove("hidden");
    populateTelegramTargetCourses();
    await loadTelegramDialogs();
  } else {
    statusCard.innerHTML = `
      <div>
        <span class="badge badge-warning">● Não conectado</span>
        <span class="muted" style="margin-left:8px;">Conecte a conta do Telegram deste perfil para importar seus canais e tópicos para Meus Cursos.</span>
      </div>
    `;
    headerActions.innerHTML = "";
    authBox.classList.remove("hidden");
    browser.classList.add("hidden");
    document.getElementById("tg-phone").value = state.profile.telegram_phone || "";
    document.getElementById("tg-api-id").value = state.profile.telegram_api_id || "";
  }
}

function populateTelegramTargetCourses() {
  const sel = document.getElementById("tg-target-course");
  const autoOption = `<option value="">Criar/usar curso deste canal ou tópico</option>`;
  sel.innerHTML =
    autoOption +
    state.courses.map((c) => `<option value="${c.id}">Adicionar em: ${escapeHtml(c.name)}</option>`).join("");
  loadTelegramTargetModules(sel.value ? Number(sel.value) : null);
}

async function loadTelegramTargetModules(courseId) {
  const modSel = document.getElementById("tg-target-module");
  if (!courseId) {
    modSel.innerHTML = `<option value="">Sem módulo</option>`;
    return;
  }
  const mods = await api(`/api/profiles/${state.profile.id}/modules?area_id=${courseId}`);
  modSel.innerHTML =
    `<option value="">Sem módulo (direto no curso)</option>` +
    mods.map((m) => `<option value="${m.id}">${escapeHtml(m.title)}</option>`).join("");
}

async function loadTelegramDialogs() {
  const listEl = document.getElementById("tg-dialogs-list");
  listEl.innerHTML = `<p class="muted">Carregando canais e grupos...</p>`;
  try {
    state.tgDialogs = await api(`/api/profiles/${state.profile.id}/telegram/dialogs`);
    renderTelegramDialogs(document.getElementById("tg-dialog-search").value);
  } catch (err) {
    listEl.innerHTML = `<p class="muted">Erro: ${escapeHtml(err.message)}</p>`;
  }
}

function renderTelegramDialogs(filter = "") {
  const listEl = document.getElementById("tg-dialogs-list");
  const countEl = document.getElementById("tg-dialogs-count");
  const q = filter.toLowerCase().trim();
  const mode = state.tgDialogFilter || "all";

  const filtered = state.tgDialogs.filter((d) => {
    if (mode === "forum" && !d.is_forum) return false;
    if (mode === "canal" && d.kind !== "canal" && d.kind !== "grupo") return false;
    if (mode === "saved" && !(d.imported_courses || []).length) return false;
    if (q && !d.name.toLowerCase().includes(q)) return false;
    return true;
  });

  if (countEl) countEl.textContent = `${filtered.length} de ${state.tgDialogs.length} conversas`;

  if (!filtered.length) {
    listEl.innerHTML = `<p class="muted" style="text-align:center;padding:16px 8px;">Nenhum canal ou grupo neste filtro.</p>`;
    return;
  }

  listEl.innerHTML = filtered
    .map((d) => {
      const isSelected = state.tgSelectedDialog && state.tgSelectedDialog.chat_id === d.chat_id;
      const importedCount = (d.imported_courses || []).length;
      const kindLabel = d.is_forum ? "Fórum" : d.kind === "canal" ? "Canal" : d.kind === "grupo" ? "Grupo" : "Privado";
      return `
        <button class="tg-dialog-item ${isSelected ? "active" : ""}" data-chat-id="${escapeHtml(d.chat_id)}">
          <div class="tg-dialog-avatar">${escapeHtml(getInitials(d.name))}</div>
          <div class="tg-dialog-info">
            <div class="tg-dialog-name" title="${escapeHtml(d.name)}">${escapeHtml(d.name)}</div>
            <div class="tg-dialog-sub">
              <span>${kindLabel}</span>
              ${importedCount ? `<span class="badge badge-success" style="font-size:0.68rem;padding:1px 6px;">Salvo (${importedCount})</span>` : ""}
            </div>
          </div>
        </button>
      `;
    })
    .join("");

  listEl.querySelectorAll(".tg-dialog-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const dialog = state.tgDialogs.find((x) => x.chat_id === btn.dataset.chatId);
      if (dialog) selectTelegramDialog(dialog);
    });
  });
}

async function selectTelegramDialog(dialog) {
  state.tgSelectedDialog = dialog;
  state.tgSelectedTopic = null;
  state.tgTopics = [];
  state.tgTopicSearch = "";
  state.tgTopicsCollapsed = false;
  state.tgSelectedMsgIds.clear();

  document.getElementById("tg-empty-selection")?.classList.add("hidden");
  document.getElementById("tg-active-content")?.classList.remove("hidden");
  const topicSearchInput = document.getElementById("tg-topic-search");
  if (topicSearchInput) topicSearchInput.value = "";
  const toggleBtn = document.getElementById("btn-tg-toggle-topics");
  if (toggleBtn) toggleBtn.textContent = "Recolher";

  renderTelegramDialogs(document.getElementById("tg-dialog-search").value);

  const topicsSec = document.getElementById("tg-topics-section");
  const topicsBar = document.getElementById("tg-topics-bar");
  topicsSec.classList.add("hidden");
  topicsBar.innerHTML = "";
  topicsBar.classList.remove("hidden");

  if (dialog.is_forum) {
    try {
      state.tgTopics = await api(
        `/api/profiles/${state.profile.id}/telegram/dialogs/${encodeURIComponent(dialog.chat_id)}/topics`
      );
      if (state.tgTopics.length) {
        topicsSec.classList.remove("hidden");
        renderTelegramTopicsBar();
      }
    } catch {
      // Forum topics unavailable
    }
  }

  await refreshTelegramSourceState();
}

function renderTelegramTopicsBar() {
  const topicsBar = document.getElementById("tg-topics-bar");
  const countEl = document.getElementById("tg-topics-count");
  const activeId = state.tgSelectedTopic ? state.tgSelectedTopic.topic_id : null;
  const q = (state.tgTopicSearch || "").toLowerCase().trim();
  const filteredTopics = q
    ? state.tgTopics.filter((t) => t.title.toLowerCase().includes(q))
    : state.tgTopics;

  if (countEl) countEl.textContent = `${filteredTopics.length} de ${state.tgTopics.length} tópico(s)`;

  const folderSvg = `<svg style="width:15px;height:15px;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/></svg>`;
  const layersSvg = `<svg style="width:15px;height:15px;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>`;

  const allCard = !q
    ? `
      <button type="button" class="tg-topic-card ${activeId === null ? "active" : ""}" data-topic-id="">
        <div class="tg-topic-card-top">
          <span class="tg-topic-icon">${layersSvg}</span>
          <span class="badge" style="font-size:0.7rem;">Geral</span>
        </div>
        <div class="tg-topic-title">Grupo Inteiro</div>
        <div class="tg-topic-meta">Ver arquivos gerais ou importar todos os tópicos</div>
      </button>
    `
    : "";

  const topicCards = filteredTopics
    .map(
      (t) => `
      <button type="button" class="tg-topic-card ${activeId === t.topic_id ? "active" : ""}" data-topic-id="${t.topic_id}" title="${escapeHtml(t.title)}">
        <div class="tg-topic-card-top">
          <span class="tg-topic-icon">${folderSvg}</span>
          ${
            t.imported_course_id
              ? `<span class="badge badge-success" style="font-size:0.7rem;">Salvo • ${t.imported_lessons_count} aula(s)</span>`
              : `<span class="muted" style="font-size:0.72rem;">Tópico</span>`
          }
        </div>
        <div class="tg-topic-title">${escapeHtml(t.title)}</div>
        <div class="tg-topic-meta">${t.imported_course_id ? "Já está em Meus Cursos" : "Clique para abrir ou importar"}</div>
      </button>
    `
    )
    .join("");

  topicsBar.innerHTML = allCard + topicCards || `<p class="muted" style="grid-column:1/-1;margin:4px 0;">Nenhum tópico encontrado para "${escapeHtml(q)}".</p>`;

  topicsBar.querySelectorAll("[data-topic-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const val = btn.dataset.topicId;
      state.tgSelectedTopic = val ? state.tgTopics.find((t) => String(t.topic_id) === val) || null : null;
      renderTelegramTopicsBar();
      await refreshTelegramSourceState();
    });
  });
}

async function refreshTelegramSourceState() {
  if (!state.tgSelectedDialog) return;
  const pid = state.profile.id;
  const dialog = state.tgSelectedDialog;
  const topic = state.tgSelectedTopic;

  const [refs, courses] = await Promise.all([
    api(`/api/profiles/${pid}/telegram/imported`),
    api(`/api/profiles/${pid}/courses`),
  ]);
  state.tgImportedRefs = refs;
  state.courses = courses;
  populateTelegramTargetCourses();

  // Check if this exact channel or topic is already saved in Meus Cursos
  const linkedCourse = refs.courses.find(
    (c) =>
      String(c.telegram_chat_id) === String(dialog.chat_id) &&
      (topic ? Number(c.telegram_topic_id) === Number(topic.topic_id) : c.telegram_topic_id === null)
  );

  const titleEl = document.getElementById("tg-selected-dialog-name");
  titleEl.textContent = topic ? `${dialog.name} / ${topic.title}` : dialog.name;

  const statusLine = document.getElementById("tg-source-status-line");
  const actionsEl = document.getElementById("tg-quick-import-actions");

  if (linkedCourse) {
    statusLine.innerHTML = `<span class="badge badge-success">Salvo em Meus Cursos</span> • ${linkedCourse.completed_count}/${linkedCourse.lessons_count} aulas concluídas`;
    actionsEl.innerHTML = `
      <button id="btn-tg-open-saved" class="btn btn-primary btn-sm">Abrir em Meus Cursos</button>
      <button id="btn-tg-sync-saved" class="btn btn-secondary btn-sm">↻ Sincronizar Novas Aulas</button>
    `;
    document.getElementById("btn-tg-open-saved").addEventListener("click", () => {
      state.selectedCourseId = linkedCourse.id;
      switchView("courses");
    });
    document.getElementById("btn-tg-sync-saved").addEventListener("click", () =>
      syncCourseFromTelegram(linkedCourse.id)
    );
  } else {
    statusLine.textContent = topic
      ? "Este tópico ainda não está em Meus Cursos."
      : "Este canal ainda não está salvo em Meus Cursos.";
    actionsEl.innerHTML = `
      <button id="btn-tg-import-whole" class="btn btn-primary btn-sm">
        ${topic ? "+ Importar Tópico Inteiro como Curso" : "+ Importar Canal Inteiro como Curso"}
      </button>
      ${
        !topic && dialog.is_forum && state.tgTopics.length
          ? `<button id="btn-tg-import-forum-mods" class="btn btn-secondary btn-sm">+ Importar Fórum (Tópicos → Módulos)</button>`
          : ""
      }
    `;
    document.getElementById("btn-tg-import-whole").addEventListener("click", () =>
      importWholeTelegramSource(false)
    );
    const forumBtn = document.getElementById("btn-tg-import-forum-mods");
    if (forumBtn) {
      forumBtn.addEventListener("click", () => importWholeTelegramSource(true));
    }
  }

  await loadTelegramMedia(dialog.chat_id, topic ? topic.topic_id : null);
}

async function importWholeTelegramSource(topicsAsModules = false) {
  const pid = state.profile.id;
  const dialog = state.tgSelectedDialog;
  const topic = state.tgSelectedTopic;
  if (!dialog) return;

  toast("Importando do Telegram para Meus Cursos...");
  try {
    const res = await api(`/api/profiles/${pid}/telegram/import-source`, {
      method: "POST",
      body: {
        chat_id: dialog.chat_id,
        chat_name: dialog.name,
        topic_id: topic ? topic.topic_id : null,
        topic_name: topic ? topic.title : "",
        topics_as_modules: topicsAsModules,
        pair_video_pdf: true,
      },
    });
    let msg = `Salvo em Meus Cursos: "${res.course.name}" (${res.imported_count} aulas`;
    if (res.paired_count) msg += `, ${res.paired_count} pareadas Vídeo+PDF`;
    if (res.restored_progress_count) msg += `, ${res.restored_progress_count} com progresso restaurado`;
    msg += ")!";
    toast(msg);
    await loadTelegramDialogs();
    if (dialog.is_forum) {
      state.tgTopics = await api(
        `/api/profiles/${pid}/telegram/dialogs/${encodeURIComponent(dialog.chat_id)}/topics`
      );
      renderTelegramTopicsBar();
    }
    await refreshTelegramSourceState();
    if (window.MedInteliExtras && res.course) {
      window.MedInteliExtras.showPostImportScheduleModal(res);
    }
  } catch (err) {
    toast(err.message, true);
  }
}

async function loadTelegramMedia(chatId, topicId = null) {
  const mediaEl = document.getElementById("tg-media-list");
  mediaEl.innerHTML = `<p class="muted">Carregando vídeos e PDFs em ordem cronológica...</p>`;
  const qs = topicId ? `?topic_id=${topicId}` : "";
  try {
    state.tgMedia = await api(
      `/api/profiles/${state.profile.id}/telegram/dialogs/${encodeURIComponent(chatId)}/media${qs}`
    );
    state.tgSelectedMsgIds.clear();
    updateTelegramSelectedCount();
    document.getElementById("tg-import-bar").classList.toggle("hidden", !state.tgMedia.length);

    if (!state.tgMedia.length) {
      mediaEl.innerHTML = `<p class="muted">Nenhum vídeo ou PDF encontrado neste canal/tópico.</p>`;
      return;
    }

    const previewHint =
      state.tgMedia.length >= 450
        ? `<div class="muted" style="font-size:0.82rem;padding:8px 10px;border:1px solid var(--border);border-radius:8px;background:var(--bg-surface);margin-bottom:8px;">Exibindo prévia das últimas ${state.tgMedia.length} mídias. Para trazer <strong>100% de todas as aulas</strong> sem limite, clique no botão <strong>+ Importar Canal/Tópico Inteiro como Curso</strong> acima.</div>`
        : "";
    mediaEl.innerHTML = previewHint + state.tgMedia
      .map((m) => {
        const mem = m.saved_progress;
        let memBadge = "";
        if (mem) {
          if (mem.completed) memBadge = `<span class="badge badge-success">Concluída (salvo)</span>`;
          else if (mem.video_position_sec > 5) memBadge = `<span class="badge badge-warning">Progresso salvo (${formatTimeShort(mem.video_position_sec)})</span>`;
          else if (mem.pdf_page > 1) memBadge = `<span class="badge badge-warning">PDF pág. ${mem.pdf_page} (salvo)</span>`;
        }
        return `
          <label class="list-row" style="cursor:pointer;">
            <div class="row gap-sm align-center">
              <input type="checkbox" class="tg-media-check" data-msg-id="${m.message_id}" ${m.already_imported ? "disabled" : ""} />
              <div>
                <div class="row-title">${escapeHtml(m.title)}</div>
                <div class="row-meta">
                  <span class="badge">${escapeHtml(m.file_ext || (m.media_kind === "pdf" ? "MATERIAL" : "VÍDEO"))}</span>
                  <span>${formatBytes(m.file_size)}</span>
                  <span>• ~${m.estimated_minutes} min</span>
                  ${m.already_imported ? `<span class="badge badge-success">Em Meus Cursos</span>` : ""}
                  ${memBadge}
                </div>
              </div>
            </div>
            <div class="row gap-xs">
              ${
                m.media_kind === "pdf"
                  ? `<button type="button" class="btn btn-xs btn-secondary" data-tg-exlist="${m.message_id}" title="Importar este PDF para Listas de Exercícios">+ Lista</button>
                     <button type="button" class="btn btn-xs btn-secondary" data-tg-simulado="${m.message_id}" title="Importar este PDF para a aba Simulados">+ Simulado</button>`
                  : ""
              }
              ${
                m.lesson_id
                  ? `<button type="button" class="btn btn-xs btn-primary" data-tg-play="${m.lesson_id}">Estudar</button>`
                  : ""
              }
            </div>
          </label>
        `;
      })
      .join("");

    mediaEl.querySelectorAll(".tg-media-check").forEach((chk) => {
      chk.addEventListener("change", () => {
        const id = Number(chk.dataset.msgId);
        if (chk.checked) state.tgSelectedMsgIds.add(id);
        else state.tgSelectedMsgIds.delete(id);
        updateTelegramSelectedCount();
      });
    });
    mediaEl.querySelectorAll("[data-tg-play]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        openLessonPlayer(Number(btn.dataset.tgPlay), "telegram");
      });
    });
    mediaEl.querySelectorAll("[data-tg-exlist]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        const item = state.tgMedia.find((x) => x.message_id === Number(btn.dataset.tgExlist));
        if (item && window.MedInteliExtras?.showNewExerciseListModal) {
          window.MedInteliExtras.showNewExerciseListModal({
            title: item.title.replace(/\.pdf$/i, ""),
            pdf_source: "telegram",
            pdf_chat_id: item.chat_id,
            pdf_message_id: item.message_id,
            pdf_size: item.file_size,
          });
        }
      });
    });
    mediaEl.querySelectorAll("[data-tg-simulado]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        const item = state.tgMedia.find((x) => x.message_id === Number(btn.dataset.tgSimulado));
        if (item && window.MedInteliExtras) {
          window.MedInteliExtras.showNewSimuladoModal({
            title: item.title.replace(/\.pdf$/i, ""),
            pdf_source: "telegram",
            pdf_chat_id: item.chat_id,
            pdf_message_id: item.message_id,
            pdf_size: item.file_size,
          });
        }
      });
    });
  } catch (err) {
    mediaEl.innerHTML = `<p class="muted">Erro: ${escapeHtml(err.message)}</p>`;
  }
}

function updateTelegramSelectedCount() {
  document.getElementById("tg-selected-count").textContent = state.tgSelectedMsgIds.size;
}

// ---------------------------------------------------------------------------
// Study Agent View & Drawer
// ---------------------------------------------------------------------------

async function loadAgentView() {
  const pid = state.profile.id;
  const badge = document.getElementById("agent-key-badge");
  if (state.profile.has_gemini_key) {
    badge.className = "badge badge-success";
    badge.textContent = `IA Ativa (${state.profile.gemini_model || "gemini-4-hydrogen"})`;
  } else {
    badge.className = "badge badge-warning";
    badge.textContent = "Modo Local (adicione chave Gemini nas Configurações)";
  }

  const msgs = await api(`/api/profiles/${pid}/agent/messages`);
  renderChatMessages(document.getElementById("agent-chat-log"), msgs);
}

function renderChatMessages(container, msgs) {
  if (!msgs.length) {
    container.innerHTML = `
      <div class="chat-bubble assistant">
        Olá! Sou seu <strong>Agente de Estudos</strong> no Legacy. Posso tirar dúvidas sobre suas aulas, estruturar seus cursos importados do Telegram em módulos e adaptar seu cronograma sob demanda. Como posso te ajudar hoje?
      </div>
    `;
    return;
  }
  container.innerHTML = msgs
    .map((m) => {
      const actionsHtml = (m.actions || []).length
        ? `<div class="chat-actions-row">${m.actions.map((a) => `<span class="badge badge-success">✓ ${escapeHtml(a.label)}</span>`).join("")}</div>`
        : "";
      return `
        <div class="chat-bubble ${m.role}">
          <div>${renderSimpleMarkdown(m.content)}</div>
          ${actionsHtml}
        </div>
      `;
    })
    .join("");
  container.scrollTop = container.scrollHeight;
}

async function sendAgentMessage(message, { lessonId = null, container = null } = {}) {
  const pid = state.profile.id;
  const logEl = container || document.getElementById("agent-chat-log");

  const userBubble = document.createElement("div");
  userBubble.className = "chat-bubble user";
  userBubble.textContent = message;
  logEl.appendChild(userBubble);

  const thinking = document.createElement("div");
  thinking.className = "chat-bubble assistant muted";
  thinking.textContent = "Pensando e consultando seus cursos e cronograma...";
  logEl.appendChild(thinking);
  logEl.scrollTop = logEl.scrollHeight;

  try {
    const res = await api(`/api/profiles/${pid}/agent/chat`, {
      method: "POST",
      body: {
        message,
        lesson_id: lessonId,
        pdf_excerpt: lessonId ? state.pdfPageText || null : null,
      },
    });
    thinking.remove();
    const botBubble = document.createElement("div");
    botBubble.className = "chat-bubble assistant";
    const actionsHtml = (res.actions || []).length
      ? `<div class="chat-actions-row">${res.actions.map((a) => `<span class="badge badge-success">✓ ${escapeHtml(a.label)}</span>`).join("")}</div>`
      : "";
    botBubble.innerHTML = `<div>${renderSimpleMarkdown(res.reply)}</div>${actionsHtml}`;
    logEl.appendChild(botBubble);
    logEl.scrollTop = logEl.scrollHeight;

    if ((res.actions || []).length) {
      toast("Agente atualizou seu plano de estudos!");
    }
  } catch (err) {
    thinking.remove();
    toast(err.message, true);
  }
}

// ---------------------------------------------------------------------------
// Split-Screen Study Player (Video + PDF.js Range Loading + Notes + Drawer)
// ---------------------------------------------------------------------------

async function releasePlayerResources() {
  // Explicitly free video buffer, PDF.js worker memory, and GPU canvases for low-RAM PCs
  const videoEl = document.getElementById("lesson-video");
  if (videoEl) {
    try {
      videoEl.pause();
      videoEl.removeAttribute("src");
      videoEl.load();
    } catch {
      // Ignore
    }
  }
  if (state.pdfDoc) {
    try {
      await state.pdfDoc.destroy();
    } catch {
      // Ignore
    }
    state.pdfDoc = null;
  }
  state.materialLoadedForId = null;
  state.pdfPageText = "";
  const pdfCanvas = document.getElementById("pdf-canvas");
  if (pdfCanvas) {
    pdfCanvas.width = 0;
    pdfCanvas.height = 0;
  }
  const annotCanvas = document.getElementById("pdf-annot-canvas");
  if (annotCanvas) {
    annotCanvas.width = 0;
    annotCanvas.height = 0;
  }
  const richViewer = document.getElementById("material-rich-viewer");
  if (richViewer) {
    richViewer.innerHTML = "";
    richViewer.classList.add("hidden");
  }
}

async function openLessonPlayer(lessonId, backView = "dashboard") {
  await releasePlayerResources();
  state.previousView = backView;
  const pid = state.profile.id;
  const lesson = await api(`/api/profiles/${pid}/lessons/${lessonId}`);
  const courseLessons = await api(`/api/profiles/${pid}/lessons?area_id=${lesson.area_id}`);
  state.activeLesson = lesson;
  state.playerCourseLessons = courseLessons;
  state.autoCompletedThisSession = Boolean(lesson.completed);
  state.pdfDoc = null;
  state.materialLoadedForId = null;
  state.pdfPage = lesson.pdf_page || 1;
  state.pdfPageText = "";

  state.currentView = "player";
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.getElementById("view-player").classList.add("active");
  document.getElementById("lesson-agent-drawer").classList.add("hidden");

  // Previous / Next Lesson buttons
  const idx = courseLessons.findIndex((x) => x.id === lesson.id);
  const prevLesson = idx > 0 ? courseLessons[idx - 1] : null;
  const nextLesson = idx >= 0 && idx < courseLessons.length - 1 ? courseLessons[idx + 1] : null;
  const idxEl = document.getElementById("player-lesson-index");
  if (idxEl) idxEl.textContent = idx >= 0 ? `Aula ${idx + 1} de ${courseLessons.length}` : "";
  if (window.MedInteliHub) {
    window.MedInteliHub.resetLessonPracticePanel(lesson);
  }

  const prevBtn = document.getElementById("btn-player-prev-lesson");
  const nextBtn = document.getElementById("btn-player-next-lesson");
  const navBar = document.getElementById("player-lesson-nav");
  const navHint = document.getElementById("player-nav-hint");
  if (navBar) navBar.classList.toggle("hidden", !prevLesson && !nextLesson);
  if (navHint) navHint.textContent = idx >= 0 ? `Parte ${idx + 1} de ${courseLessons.length}` : "";
  if (prevBtn) {
    prevBtn.classList.toggle("hidden", !prevLesson);
    prevBtn.dataset.targetId = prevLesson ? String(prevLesson.id) : "";
    if (prevLesson) {
      const shortPrev = prevLesson.title.length > 28 ? prevLesson.title.slice(0, 28) + "…" : prevLesson.title;
      prevBtn.textContent = `← Anterior: ${shortPrev}`;
      prevBtn.title = prevLesson.title;
    }
  }
  if (nextBtn) {
    nextBtn.classList.toggle("hidden", !nextLesson);
    nextBtn.dataset.targetId = nextLesson ? String(nextLesson.id) : "";
    if (nextLesson) {
      const shortTitle = nextLesson.title.length > 36 ? nextLesson.title.slice(0, 36) + "…" : nextLesson.title;
      nextBtn.textContent = `Avançar: ${shortTitle} →`;
      nextBtn.title = nextLesson.title;
    }
  }

  document.getElementById("video-speed-select").value = "1";
  document.getElementById("lesson-video").playbackRate = 1;

  document.getElementById("player-course-badge").textContent = lesson.course_name || lesson.area_name;
  document.getElementById("player-lesson-title").textContent = lesson.title;
  document.getElementById("player-duration-badge").textContent = formatDurationLabel(
    lesson.estimated_minutes,
    lesson.video_duration_sec
  );
  document.getElementById("player-lesson-desc").textContent =
    lesson.description || `Aula do curso ${lesson.course_name || lesson.area_name}.`;
  document.getElementById("lesson-notes").value = lesson.notes || "";
  const postGapsEl = document.getElementById("lesson-post-gaps");
  if (postGapsEl) postGapsEl.value = lesson.post_lesson_gaps || "";
  updateCompleteButton(lesson.completed);

  // Render Material (PDF, DOCX, PPTX/Slides, TXT, Imagem, etc.) right inside the Video Description box
  const pdfAttachEl = document.getElementById("player-pdf-attachment");
  if (lesson.pdf_source) {
    const matStreamUrl = `/api/profiles/${pid}/lessons/${lesson.id}/stream/material`;
    const matLabel = getMaterialExtLabel(lesson);
    const matName = lesson.pdf_title || `Material complementar da aula (${matLabel})`;
    const sizeText = lesson.pdf_size ? ` • ${formatBytes(lesson.pdf_size)}` : "";
    pdfAttachEl.innerHTML = `
      <div class="pdf-attachment-box">
        <div class="pdf-attachment-info">
          <div class="pdf-icon-badge">
            <svg class="icon-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>
          </div>
          <div style="min-width:0;">
            <div class="pdf-attachment-title">${escapeHtml(matName)}</div>
            <div class="muted" style="font-size:0.8rem;">Arquivo <strong>${escapeHtml(matLabel)}</strong> anexado a esta aula${matLabel === "PDF" ? ` • Página ${lesson.pdf_page || 1}` : ""}${sizeText}</div>
          </div>
        </div>
        <div class="row gap-xs wrap">
          <button type="button" id="btn-desc-open-split" class="btn btn-sm btn-primary">Abrir ao Lado</button>
          <button type="button" id="btn-desc-open-full" class="btn btn-sm btn-secondary">Abrir Material</button>
          <a href="${matStreamUrl}" target="_blank" rel="noopener" class="btn btn-sm btn-ghost" style="text-decoration:none;">Abrir / Baixar</a>
        </div>
      </div>
    `;
    document.getElementById("btn-desc-open-split").addEventListener("click", () => {
      setPlayerLayout("split");
      ensurePlayerPdfLoaded();
    });
    document.getElementById("btn-desc-open-full").addEventListener("click", () => {
      setPlayerLayout("pdf");
      ensurePlayerPdfLoaded();
    });
  } else {
    pdfAttachEl.innerHTML = `
      <div class="row space-between align-center wrap gap-sm" style="padding:10px 12px;border-radius:10px;background:var(--bg-surface);border:1px dashed var(--border);">
        <span class="muted">Nenhum material (PDF, DOCX, Slide, etc.) anexado nesta aula ainda.</span>
        <button type="button" id="btn-desc-link-pdf" class="btn btn-xs btn-secondary">+ Vincular Material</button>
      </div>
    `;
    document.getElementById("btn-desc-link-pdf").addEventListener("click", async () => {
      state.modules = await api(`/api/profiles/${pid}/modules?area_id=${lesson.area_id}`);
      showLessonModal(lesson.area_id, lesson.module_id, lesson);
    });
  }

  // Default to Video + Description (with PDF attached cleanly below); PDF-only if no video
  let defaultLayout = lesson.video_source ? "video" : lesson.pdf_source ? "pdf" : "video";
  setPlayerLayout(defaultLayout);

  const videoEl = document.getElementById("lesson-video");
  const videoEmpty = document.getElementById("video-empty");
  if (lesson.video_source) {
    videoEl.classList.remove("hidden");
    videoEmpty.classList.add("hidden");
    videoEl.src = `/api/profiles/${pid}/lessons/${lesson.id}/stream/video`;
    videoEl.onloadedmetadata = () => {
      if (videoEl.duration && !Number.isNaN(videoEl.duration)) {
        const realSec = Math.round(videoEl.duration);
        document.getElementById("player-duration-badge").textContent = formatDurationLabel(0, realSec);
        if (!lesson.video_duration_sec) {
          api(`/api/profiles/${pid}/lessons/${lesson.id}`, {
            method: "PATCH",
            body: { video_duration_sec: realSec, estimated_minutes: Math.max(5, Math.round(realSec / 60)) },
          }).catch(() => {});
        }
      }
      if (lesson.video_position_sec > 2 && lesson.video_position_sec < videoEl.duration - 2) {
        videoEl.currentTime = lesson.video_position_sec;
      }
    };
  } else {
    videoEl.pause();
    videoEl.removeAttribute("src");
    videoEl.load();
    videoEl.classList.add("hidden");
    videoEmpty.classList.remove("hidden");
  }

  if (defaultLayout === "pdf") {
    await ensurePlayerPdfLoaded();
  }

  const msgs = await api(`/api/profiles/${pid}/agent/messages?lesson_id=${lesson.id}`);
  renderChatMessages(document.getElementById("drawer-chat-log"), msgs);
}

async function ensurePlayerPdfLoaded() {
  const lesson = state.activeLesson;
  if (!lesson || state.pdfDoc || state.materialLoadedForId === lesson.id) return;
  const pid = state.profile.id;
  const pdfCanvas = document.getElementById("pdf-canvas");
  const pdfEmpty = document.getElementById("pdf-empty");
  const pdfControls = document.getElementById("pdf-controls");
  const annotBar = document.getElementById("lesson-pdf-annot-toolbar");
  const pdfStage = document.getElementById("lesson-pdf-stage");
  const richViewer = document.getElementById("material-rich-viewer");
  const titleEl = document.getElementById("material-pane-title");

  if (!lesson.pdf_source) {
    if (pdfStage) pdfStage.classList.add("hidden");
    if (richViewer) richViewer.classList.add("hidden");
    pdfControls.classList.add("hidden");
    if (annotBar) annotBar.classList.add("hidden");
    pdfEmpty.classList.remove("hidden");
    pdfEmpty.innerHTML = `<p>Nenhum material vinculado a esta aula.</p>`;
    return;
  }

  let matInfo = { kind: "pdf", label: getMaterialExtLabel(lesson), can_render_as_pdf: true };
  try {
    matInfo = await api(`/api/profiles/${pid}/lessons/${lesson.id}/material/info`);
  } catch {
    // Fallback to PDF
  }
  if (titleEl) titleEl.textContent = `Material (${matInfo.label || "Arquivo"})`;

  const rawUrl = `/api/profiles/${pid}/lessons/${lesson.id}/stream/material`;

  // 1) Image files (PNG, JPG, WEBP, etc.) -> render directly
  if (matInfo.kind === "image") {
    state.materialLoadedForId = lesson.id;
    if (pdfStage) pdfStage.classList.add("hidden");
    pdfControls.classList.add("hidden");
    if (annotBar) annotBar.classList.add("hidden");
    pdfEmpty.classList.add("hidden");
    if (richViewer) {
      richViewer.classList.remove("hidden");
      richViewer.innerHTML = `<img src="${rawUrl}" alt="${escapeHtml(lesson.pdf_title || lesson.title)}" />`;
    }
    return;
  }

  // 2) PDF OR Office (DOCX/DOC/PPTX/PPT/ODP/ODT/XLSX) rendered via PDF.js + full markup tools!
  if (matInfo.can_render_as_pdf) {
    const pdfUrl =
      matInfo.kind === "office"
        ? `/api/profiles/${pid}/lessons/${lesson.id}/stream/pdf?as_pdf=1`
        : `/api/profiles/${pid}/lessons/${lesson.id}/stream/pdf`;

    if (window.pdfjsLib) {
      if (richViewer) richViewer.classList.add("hidden");
      if (pdfStage) pdfStage.classList.add("hidden");
      pdfEmpty.classList.remove("hidden");
      pdfEmpty.innerHTML = `<p class="muted">Carregando ${escapeHtml(matInfo.label || "PDF")} ao lado da aula...</p>`;

      if (window.MedInteliExtras && !window.lessonPdfAnnotator) {
        window.lessonPdfAnnotator = new window.MedInteliExtras.PdfAnnotator({
          overlayCanvasId: "pdf-annot-canvas",
          toolbarId: "lesson-pdf-annot-toolbar",
          sourceKind: "lesson",
        });
      }
      if (window.lessonPdfAnnotator) {
        await window.lessonPdfAnnotator.attachSource(lesson.id);
      }

      window.pdfjsLib.GlobalWorkerOptions.workerSrc =
        "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js";

      try {
        // Fetch into ArrayBuffer first so PDF.js renders reliably alongside streaming video
        // without competing HTTP Range collisions!
        const resp = await fetch(pdfUrl);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const arrayBuf = await resp.arrayBuffer();
        const loadingTask = window.pdfjsLib.getDocument({
          data: arrayBuf,
          maxImageSize: 2048 * 2048,
          isEvalSupported: false,
        });
        state.pdfDoc = await loadingTask.promise;
        state.materialLoadedForId = lesson.id;

        pdfEmpty.classList.add("hidden");
        if (pdfStage) pdfStage.classList.remove("hidden");
        pdfCanvas.classList.remove("hidden");
        pdfControls.classList.remove("hidden");
        if (annotBar) annotBar.classList.remove("hidden");

        document.getElementById("pdf-page-count").textContent = state.pdfDoc.numPages;
        state.pdfPage = Math.min(Math.max(1, lesson.pdf_page || 1), state.pdfDoc.numPages);
        await renderPdfPage(state.pdfPage);
        return;
      } catch (err) {
        // For PDF files, fall back to embedded inline viewer inside the split pane (never kick to another tab!)
        if (matInfo.kind === "pdf") {
          if (pdfStage) pdfStage.classList.add("hidden");
          pdfControls.classList.add("hidden");
          if (annotBar) annotBar.classList.add("hidden");
          pdfEmpty.classList.add("hidden");
          if (richViewer) {
            richViewer.classList.remove("hidden");
            richViewer.style.padding = "0";
            richViewer.style.maxWidth = "100%";
            richViewer.innerHTML = `<iframe class="pdf-inline-iframe" src="${pdfUrl}"></iframe>`;
          }
          state.materialLoadedForId = lesson.id;
          return;
        }
        // For Office files, fall through to pure-Python HTML preview below
      }
    } else if (matInfo.kind === "pdf") {
      // Offline without PDF.js -> still embed PDF inline right next to the lesson!
      if (pdfStage) pdfStage.classList.add("hidden");
      pdfControls.classList.add("hidden");
      if (annotBar) annotBar.classList.add("hidden");
      pdfEmpty.classList.add("hidden");
      if (richViewer) {
        richViewer.classList.remove("hidden");
        richViewer.style.padding = "0";
        richViewer.style.maxWidth = "100%";
        richViewer.innerHTML = `<iframe class="pdf-inline-iframe" src="${pdfUrl}"></iframe>`;
      }
      state.materialLoadedForId = lesson.id;
      return;
    }
  }

  // 3) Pure-Python HTML preview for DOCX, PPTX slides, TXT/MD/CSV, or download fallback
  if (pdfStage) pdfStage.classList.add("hidden");
  pdfControls.classList.add("hidden");
  if (annotBar) annotBar.classList.add("hidden");
  try {
    const preview = await api(`/api/profiles/${pid}/lessons/${lesson.id}/material/preview`);
    if (preview.mode === "html" && preview.html && richViewer) {
      state.materialLoadedForId = lesson.id;
      pdfEmpty.classList.add("hidden");
      richViewer.classList.remove("hidden");
      richViewer.style.padding = "";
      richViewer.style.maxWidth = "";
      richViewer.innerHTML = preview.html;
      state.pdfPageText = preview.text_excerpt || "";
      return;
    }
  } catch {
    // Show clean open/download link below
  }

  if (richViewer) richViewer.classList.add("hidden");
  pdfEmpty.classList.remove("hidden");
  pdfEmpty.innerHTML = `
    <p>Arquivo <strong>${escapeHtml(matInfo.label || "Material")}</strong> pronto para abrir:</p>
    <a href="${rawUrl}" target="_blank" rel="noopener" class="btn btn-primary btn-sm" style="text-decoration:none;">Abrir / Baixar Arquivo</a>
  `;
}

async function renderPdfPage(num) {
  if (!state.pdfDoc) return;
  const pageNum = Math.min(Math.max(1, num), state.pdfDoc.numPages);
  state.pdfPage = pageNum;
  document.getElementById("pdf-page-input").value = pageNum;

  const page = await state.pdfDoc.getPage(pageNum);
  const viewport = page.getViewport({ scale: state.pdfScale });
  const canvas = document.getElementById("pdf-canvas");
  const ctx = canvas.getContext("2d");
  canvas.height = viewport.height;
  canvas.width = viewport.width;
  await page.render({ canvasContext: ctx, viewport }).promise;

  if (window.lessonPdfAnnotator) {
    window.lessonPdfAnnotator.syncSizeAndRender(canvas, pageNum);
  }

  try {
    const tc = await page.getTextContent();
    state.pdfPageText = tc.items.map((it) => it.str).join(" ").slice(0, 3500);
  } catch {
    state.pdfPageText = "";
  }

  if (state.activeLesson) {
    await api(`/api/profiles/${state.profile.id}/lessons/${state.activeLesson.id}`, {
      method: "PATCH",
      body: { pdf_page: pageNum },
    });
  }
}

function setPlayerLayout(layout) {
  const ws = document.getElementById("player-workspace");
  ws.className = `player-workspace layout-${layout}`;
  document.querySelectorAll(".player-topbar .seg-btn").forEach((b) =>
    b.classList.toggle("active", b.dataset.layout === layout)
  );
}

function updateCompleteButton(completed) {
  const btn = document.getElementById("btn-player-complete");
  if (completed) {
    btn.className = "btn btn-sm btn-primary";
    btn.textContent = "✓ Concluída";
  } else {
    btn.className = "btn btn-sm btn-secondary";
    btn.textContent = "Marcar Concluída";
  }
}

async function markActiveLessonComplete(autoTriggered = false) {
  if (!state.activeLesson || state.activeLesson.completed) return;
  state.autoCompletedThisSession = true;
  state.activeLesson = await api(`/api/profiles/${state.profile.id}/lessons/${state.activeLesson.id}`, {
    method: "PATCH",
    body: { completed: 1 },
  });
  updateCompleteButton(1);
  const extraMsg = state.activeLesson.pdf_source
    ? "Revisões Ebbinghaus + tarefa de PDF e questões adicionadas hoje!"
    : "Revisões Ebbinghaus + tarefa de questões adicionadas hoje!";
  toast(autoTriggered ? `Aula concluída automaticamente! ${extraMsg}` : `Aula concluída! ${extraMsg}`);
}

function confirmLessonNavigation(onNavigate) {
  const lesson = state.activeLesson;
  if (!lesson || lesson.completed) {
    flushPlayerProgress().then(onNavigate);
    return;
  }
  openModal(
    "Marcar Aula como Concluída?",
    `
    <div class="stack gap-md">
      <p style="margin:0;">Deseja marcar <strong>${escapeHtml(lesson.title)}</strong> como feita antes de continuar?</p>
      <p class="muted" style="margin:0;font-size:0.84rem;">
        Ao marcar como concluída, o Legacy salva seu progresso, agenda automaticamente os 4 ciclos de <strong>Revisão Espaçada</strong> (horas depois, 24h, 1 semana e 1 mês) e adiciona ${lesson.pdf_source ? "o estudo do PDF + questões" : "questões de revisão"} nas tarefas de hoje.
      </p>
      <div class="form-actions wrap">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Ficar na Aula</button>
        <button type="button" id="btn-nav-keep-pending" class="btn btn-secondary">Não, deixar pendente</button>
        <button type="button" id="btn-nav-mark-done" class="btn btn-primary">Sim, marcar como feita</button>
      </div>
    </div>
    `
  );
  document.getElementById("btn-nav-keep-pending").addEventListener("click", async () => {
    closeModal();
    await flushPlayerProgress();
    await onNavigate();
  });
  document.getElementById("btn-nav-mark-done").addEventListener("click", async () => {
    closeModal();
    await flushPlayerProgress();
    await markActiveLessonComplete(false);
    await onNavigate();
  });
}
async function flushPlayerProgress() {
  if (!state.activeLesson || !state.profile) return;
  const videoEl = document.getElementById("lesson-video");
  const notes = document.getElementById("lesson-notes").value;
  const payload = { notes };
  if (state.activeLesson.video_source && videoEl && !Number.isNaN(videoEl.currentTime)) {
    payload.video_position_sec = Math.floor(videoEl.currentTime);
  }
  try {
    await api(`/api/profiles/${state.profile.id}/lessons/${state.activeLesson.id}`, {
      method: "PATCH",
      body: payload,
    });
  } catch {
    // Ignore on rapid navigation
  }
}

// ---------------------------------------------------------------------------
// Event Wiring
// ---------------------------------------------------------------------------

function bindGlobalEvents() {
  // Gate & Sidebar
  document.getElementById("btn-gate-new-profile").addEventListener("click", () => showProfileModal(null));
  document.getElementById("btn-gate-theme").addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
  });
  document.getElementById("btn-switch-profile").addEventListener("click", () => loadProfilesGate());
  document.getElementById("btn-profile-settings").addEventListener("click", () => showProfileModal(state.profile));
  const handleThemeToggle = async () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
    if (state.profile) {
      state.profile = await api(`/api/profiles/${state.profile.id}`, { method: "PATCH", body: { theme: next } });
    }
  };
  document.getElementById("btn-toggle-theme")?.addEventListener("click", handleThemeToggle);
  document.getElementById("btn-dash-theme")?.addEventListener("click", handleThemeToggle);

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  document.querySelectorAll("[data-goto]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.goto));
  });

  document.getElementById("modal-close").addEventListener("click", closeModal);
  document.getElementById("modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
  });

  // Dashboard
  document.getElementById("btn-onboard-telegram")?.addEventListener("click", () => switchView("telegram"));
  document.getElementById("btn-onboard-course").addEventListener("click", () => {
    switchView("courses").then(() => showCourseModal(null));
  });
  document.getElementById("btn-onboard-demo").addEventListener("click", async () => {
    await api(`/api/profiles/${state.profile.id}/seed-demo`, { method: "POST" });
    toast("Cursos, aulas e cronograma de exemplo criados!");
    await loadDashboard();
  });
  document.getElementById("btn-dash-reschedule").addEventListener("click", async () => {
    const res = await api(`/api/profiles/${state.profile.id}/schedule/reschedule-overdue`, { method: "POST", body: {} });
    toast(`${res.rescheduled} atividade(s) reagendada(s)!`);
    await loadDashboard();
  });

  // Meus Cursos
  document.getElementById("btn-courses-go-telegram")?.addEventListener("click", () => switchView("telegram"));
  document.getElementById("btn-courses-manage")?.addEventListener("click", () => openCoursesManagerModal());
  document.getElementById("btn-close-course-detail")?.addEventListener("click", () => {
    state.selectedCourseId = null;
    loadCoursesView();
  });
  document.getElementById("btn-course-manage")?.addEventListener("click", () => {
    const course = state.courses.find((c) => c.id === state.selectedCourseId);
    if (course) openCourseManageModal(course);
  });
  document.getElementById("course-lesson-search")?.addEventListener("input", (e) => {
    state.courseSearch = e.target.value;
    const course = state.courses.find((c) => c.id === state.selectedCourseId);
    if (course) renderCourseLessonsContent(course);
  });
  document.querySelectorAll("[data-lesson-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.courseFilter = btn.dataset.lessonFilter;
      document.querySelectorAll("[data-lesson-filter]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      const course = state.courses.find((c) => c.id === state.selectedCourseId);
      if (course) renderCourseLessonsContent(course);
    });
  });
  document.querySelectorAll("[data-course-nav]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.courseNavMode = btn.dataset.courseNav;
      document.querySelectorAll("[data-course-nav]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      const course = state.courses.find((c) => c.id === state.selectedCourseId);
      if (course) renderCourseLessonsContent(course);
    });
  });
  document.querySelectorAll("[data-course-view]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.courseViewMode = btn.dataset.courseView;
      document.querySelectorAll("[data-course-view]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      const course = state.courses.find((c) => c.id === state.selectedCourseId);
      if (course) renderCourseLessonsContent(course);
    });
  });

  // Schedule
  document.getElementById("btn-sched-generate").addEventListener("click", showGenerateScheduleModal);
  document.getElementById("btn-sched-add-item").addEventListener("click", showManualScheduleModal);
  document.getElementById("btn-sched-reschedule").addEventListener("click", async () => {
    const res = await api(`/api/profiles/${state.profile.id}/schedule/reschedule-overdue`, { method: "POST", body: {} });
    toast(res.rescheduled ? `${res.rescheduled} atividade(s) reagendada(s)!` : res.message || "Nenhuma atrasada.");
    await loadScheduleView();
  });
  document.getElementById("btn-sched-ask-agent").addEventListener("click", () => switchView("agent"));
  document.getElementById("sched-filter-course").addEventListener("change", loadScheduleView);
  document.getElementById("sched-filter-status").addEventListener("change", loadScheduleView);

  // Telegram Auth & Import
  document.getElementById("form-tg-start").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api(`/api/profiles/${state.profile.id}/telegram/auth/start`, {
        method: "POST",
        body: {
          api_id: document.getElementById("tg-api-id").value.trim() || null,
          api_hash: document.getElementById("tg-api-hash").value.trim() || null,
          phone: document.getElementById("tg-phone").value.trim(),
        },
      });
      toast(res.message || "Código enviado!");
      if (res.already_authorized) {
        await loadTelegramView();
      } else {
        document.getElementById("form-tg-verify").classList.remove("hidden");
      }
    } catch (err) {
      toast(err.message, true);
    }
  });

  document.getElementById("form-tg-verify").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api(`/api/profiles/${state.profile.id}/telegram/auth/verify`, {
        method: "POST",
        body: {
          code: document.getElementById("tg-code").value.trim(),
          password: document.getElementById("tg-2fa").value || null,
        },
      });
      if (res.needs_password) {
        toast(res.message);
      } else if (res.connected) {
        toast("Telegram conectado com sucesso!");
        document.getElementById("form-tg-verify").classList.add("hidden");
        await loadTelegramView();
      }
    } catch (err) {
      toast(err.message, true);
    }
  });

  document.getElementById("btn-tg-refresh-dialogs").addEventListener("click", loadTelegramDialogs);
  document.getElementById("tg-dialog-search").addEventListener("input", (e) => renderTelegramDialogs(e.target.value));
  document.querySelectorAll("#tg-dialog-filters .tg-filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.tgDialogFilter = btn.dataset.tgFilter;
      document.querySelectorAll("#tg-dialog-filters .tg-filter-pill").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      renderTelegramDialogs(document.getElementById("tg-dialog-search").value);
    });
  });
  document.getElementById("tg-topic-search")?.addEventListener("input", (e) => {
    state.tgTopicSearch = e.target.value;
    renderTelegramTopicsBar();
  });
  document.getElementById("btn-tg-toggle-topics")?.addEventListener("click", (e) => {
    state.tgTopicsCollapsed = !state.tgTopicsCollapsed;
    document.getElementById("tg-topics-bar").classList.toggle("hidden", state.tgTopicsCollapsed);
    e.target.textContent = state.tgTopicsCollapsed ? "Mostrar Tópicos" : "Recolher";
  });
  document.getElementById("tg-target-course").addEventListener("change", (e) =>
    loadTelegramTargetModules(e.target.value ? Number(e.target.value) : null)
  );
  document.getElementById("btn-tg-select-all").addEventListener("click", () => {
    const checks = [...document.querySelectorAll(".tg-media-check:not(:disabled)")];
    const allChecked = checks.length > 0 && checks.every((c) => c.checked);
    checks.forEach((c) => {
      c.checked = !allChecked;
      const id = Number(c.dataset.msgId);
      if (c.checked) state.tgSelectedMsgIds.add(id);
      else state.tgSelectedMsgIds.delete(id);
    });
    updateTelegramSelectedCount();
  });

  document.getElementById("btn-tg-import-selected").addEventListener("click", async () => {
    if (!state.tgSelectedMsgIds.size) {
      toast("Marque pelo menos um arquivo.", true);
      return;
    }
    const courseVal = document.getElementById("tg-target-course").value;
    const modVal = document.getElementById("tg-target-module").value;
    const selectedItems = state.tgMedia.filter((m) => state.tgSelectedMsgIds.has(m.message_id));
    const dialog = state.tgSelectedDialog;
    const topic = state.tgSelectedTopic;

    const res = await api(`/api/profiles/${state.profile.id}/telegram/import`, {
      method: "POST",
      body: {
        area_id: courseVal ? Number(courseVal) : null,
        module_id: modVal ? Number(modVal) : null,
        chat_id: dialog ? dialog.chat_id : "",
        chat_name: dialog ? dialog.name : "",
        topic_id: topic ? topic.topic_id : null,
        topic_name: topic ? topic.title : "",
        pair_video_pdf: true,
        items: selectedItems,
      },
    });
    let msg = `${res.imported_count} aula(s) salva(s) em "${res.course?.name || "Meus Cursos"}"`;
    if (res.restored_progress_count) msg += ` (${res.restored_progress_count} com progresso restaurado)`;
    toast(msg + "!");
    state.tgSelectedMsgIds.clear();
    updateTelegramSelectedCount();
    await loadTelegramDialogs();
    await refreshTelegramSourceState();
    if (window.MedInteliExtras && res.course) {
      window.MedInteliExtras.showPostImportScheduleModal(res);
    }
  });

  // Agent View
  document.querySelectorAll("#view-agent .chip").forEach((c) => {
    c.addEventListener("click", () => {
      document.getElementById("agent-input").value = c.dataset.prompt;
      document.getElementById("form-agent-chat").requestSubmit();
    });
  });
  document.getElementById("form-agent-chat").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("agent-input");
    const msg = input.value.trim();
    if (!msg) return;
    input.value = "";
    await sendAgentMessage(msg);
  });
  document.getElementById("btn-agent-clear").addEventListener("click", async () => {
    await api(`/api/profiles/${state.profile.id}/agent/messages`, { method: "DELETE" });
    await loadAgentView();
    toast("Histórico limpo.");
  });

  // Player controls (±15s, speed, prev/next lesson, auto-completion & exit confirmation)
  document.getElementById("btn-player-back").addEventListener("click", () => {
    confirmLessonNavigation(() => switchView(state.previousView || "dashboard"));
  });
  document.getElementById("btn-player-prev-lesson").addEventListener("click", (e) => {
    const tid = Number(e.currentTarget.dataset.targetId);
    if (!tid) return;
    confirmLessonNavigation(() => openLessonPlayer(tid, state.previousView));
  });
  document.getElementById("btn-player-next-lesson").addEventListener("click", (e) => {
    const tid = Number(e.currentTarget.dataset.targetId);
    if (!tid) return;
    confirmLessonNavigation(() => openLessonPlayer(tid, state.previousView));
  });
  const VIDEO_SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2];
  let _hudTimer = null;
  function showVideoHud(label) {
    const hud = document.getElementById("video-shortcut-hud");
    if (!hud) return;
    hud.textContent = label;
    hud.classList.remove("hidden");
    if (_hudTimer) clearTimeout(_hudTimer);
    _hudTimer = setTimeout(() => hud.classList.add("hidden"), 950);
  }

  function openVideoShortcutsModal() {
    openModal(
      "Atalhos de Teclado — Player de Vídeo",
      `
      <div class="stack gap-sm">
        <div class="shortcuts-grid">
          <div class="shortcut-row"><kbd>Espaço</kbd> ou <kbd>K</kbd><span>Play / Pausar vídeo</span></div>
          <div class="shortcut-row"><kbd>←</kbd> ou <kbd>J</kbd><span>Voltar 15 segundos (Shift + ← volta 5s)</span></div>
          <div class="shortcut-row"><kbd>→</kbd> ou <kbd>L</kbd><span>Avançar 15 segundos (Shift + → avança 5s)</span></div>
          <div class="shortcut-row"><kbd>↑</kbd> / <kbd>↓</kbd><span>Aumentar / Diminuir volume (±10%)</span></div>
          <div class="shortcut-row"><kbd>M</kbd><span>Mutar / Desmutar áudio</span></div>
          <div class="shortcut-row"><kbd>F</kbd><span>Entrar / Sair de tela cheia</span></div>
          <div class="shortcut-row"><kbd>[</kbd> / <kbd>]</kbd><span>Diminuir / Aumentar velocidade (0.75x até 2x)</span></div>
          <div class="shortcut-row"><kbd>0</kbd> a <kbd>9</kbd><span>Ir para 0% a 90% da aula</span></div>
          <div class="shortcut-row"><kbd>N</kbd> / <kbd>P</kbd><span>Próxima aula / Aula anterior</span></div>
          <div class="shortcut-row"><kbd>C</kbd><span>Marcar / desmarcar aula como concluída</span></div>
          <div class="shortcut-row"><kbd>?</kbd><span>Abrir esta lista de atalhos</span></div>
        </div>
        <div class="form-actions">
          <button type="button" class="btn btn-primary btn-sm" onclick="closeModal()">Fechar</button>
        </div>
      </div>
      `
    );
  }

  document.getElementById("btn-video-shortcuts")?.addEventListener("click", openVideoShortcutsModal);

  document.getElementById("btn-video-back15").addEventListener("click", () => {
    const v = document.getElementById("lesson-video");
    if (v && !Number.isNaN(v.currentTime)) {
      v.currentTime = Math.max(0, v.currentTime - 15);
      showVideoHud("-15s");
    }
  });
  document.getElementById("btn-video-fwd15").addEventListener("click", () => {
    const v = document.getElementById("lesson-video");
    if (v && !Number.isNaN(v.currentTime)) {
      v.currentTime = Math.min(v.duration || v.currentTime + 15, v.currentTime + 15);
      showVideoHud("+15s");
    }
  });
  document.getElementById("video-speed-select").addEventListener("change", (e) => {
    const v = document.getElementById("lesson-video");
    const rate = Number(e.target.value) || 1;
    if (v) v.playbackRate = rate;
    showVideoHud(`${rate}x`);
  });
  document.addEventListener("keydown", (e) => {
    if (state.currentView !== "player") return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const activeEl = document.activeElement;
    if (
      activeEl &&
      (["INPUT", "TEXTAREA", "SELECT"].includes(activeEl.tagName) || activeEl.isContentEditable)
    ) {
      return;
    }
    const modalOpen = !document.getElementById("modal-backdrop")?.classList.contains("hidden");
    if (modalOpen) {
      if (e.key === "Escape") closeModal();
      return;
    }

    const key = e.key;
    const low = key.toLowerCase();

    if (key === "?") {
      e.preventDefault();
      openVideoShortcutsModal();
      return;
    }
    if (low === "n") {
      const nextBtn = document.getElementById("btn-player-next-lesson");
      if (nextBtn && !nextBtn.classList.contains("hidden")) {
        e.preventDefault();
        nextBtn.click();
      }
      return;
    }
    if (low === "p") {
      const prevBtn = document.getElementById("btn-player-prev-lesson");
      if (prevBtn && !prevBtn.classList.contains("hidden")) {
        e.preventDefault();
        prevBtn.click();
      }
      return;
    }
    if (low === "c") {
      e.preventDefault();
      document.getElementById("btn-player-complete")?.click();
      return;
    }

    const v = document.getElementById("lesson-video");
    if (!v || v.classList.contains("hidden")) return;

    if (key === " " || low === "k") {
      e.preventDefault();
      if (v.paused) {
        v.play().catch(() => {});
        showVideoHud("Reproduzindo");
      } else {
        v.pause();
        showVideoHud("Pausado");
      }
    } else if (low === "j" || key === "ArrowLeft") {
      e.preventDefault();
      const delta = e.shiftKey ? 5 : 15;
      v.currentTime = Math.max(0, (v.currentTime || 0) - delta);
      showVideoHud(`-${delta}s`);
    } else if (low === "l" || key === "ArrowRight") {
      e.preventDefault();
      const delta = e.shiftKey ? 5 : 15;
      v.currentTime = Math.min(v.duration || (v.currentTime || 0) + delta, (v.currentTime || 0) + delta);
      showVideoHud(`+${delta}s`);
    } else if (key === "ArrowUp") {
      e.preventDefault();
      v.muted = false;
      v.volume = Math.min(1, Math.round((v.volume + 0.1) * 10) / 10);
      showVideoHud(`Volume ${Math.round(v.volume * 100)}%`);
    } else if (key === "ArrowDown") {
      e.preventDefault();
      v.volume = Math.max(0, Math.round((v.volume - 0.1) * 10) / 10);
      showVideoHud(`Volume ${Math.round(v.volume * 100)}%`);
    } else if (low === "m") {
      e.preventDefault();
      v.muted = !v.muted;
      showVideoHud(v.muted ? "Mudo" : `Som ${Math.round(v.volume * 100)}%`);
    } else if (low === "f") {
      e.preventDefault();
      if (document.fullscreenElement) {
        document.exitFullscreen?.().catch(() => {});
      } else {
        (v.requestFullscreen || v.parentElement?.requestFullscreen)?.call(v)?.catch?.(() => {});
      }
    } else if (key === "[" || key === "<") {
      e.preventDefault();
      const idx = VIDEO_SPEEDS.findIndex((s) => Math.abs(s - v.playbackRate) < 0.05);
      const nextRate = VIDEO_SPEEDS[Math.max(0, (idx >= 0 ? idx : 1) - 1)];
      v.playbackRate = nextRate;
      const sel = document.getElementById("video-speed-select");
      if (sel) sel.value = String(nextRate);
      showVideoHud(`Velocidade ${nextRate}x`);
    } else if (key === "]" || key === ">") {
      e.preventDefault();
      const idx = VIDEO_SPEEDS.findIndex((s) => Math.abs(s - v.playbackRate) < 0.05);
      const nextRate = VIDEO_SPEEDS[Math.min(VIDEO_SPEEDS.length - 1, (idx >= 0 ? idx : 1) + 1)];
      v.playbackRate = nextRate;
      const sel = document.getElementById("video-speed-select");
      if (sel) sel.value = String(nextRate);
      showVideoHud(`Velocidade ${nextRate}x`);
    } else if (/^[0-9]$/.test(key) && v.duration && Number.isFinite(v.duration)) {
      e.preventDefault();
      const pct = Number(key) * 10;
      v.currentTime = (pct / 100) * v.duration;
      showVideoHud(`${pct}%`);
    }
  });
  document.querySelectorAll(".player-topbar .seg-btn").forEach((b) => {
    b.addEventListener("click", () => {
      setPlayerLayout(b.dataset.layout);
      if (b.dataset.layout === "split" || b.dataset.layout === "pdf") {
        ensurePlayerPdfLoaded();
      }
    });
  });
  document.getElementById("btn-player-edit-desc").addEventListener("click", async () => {
    if (!state.activeLesson) return;
    state.modules = await api(`/api/profiles/${state.profile.id}/modules?area_id=${state.activeLesson.area_id}`);
    showLessonModal(state.activeLesson.area_id, state.activeLesson.module_id, state.activeLesson);
  });
  document.getElementById("btn-player-complete").addEventListener("click", async () => {
    if (!state.activeLesson) return;
    if (!state.activeLesson.completed) {
      await markActiveLessonComplete(false);
    } else {
      state.activeLesson = await api(`/api/profiles/${state.profile.id}/lessons/${state.activeLesson.id}`, {
        method: "PATCH",
        body: { completed: 0 },
      });
      state.autoCompletedThisSession = false;
      updateCompleteButton(0);
      toast("Aula marcada como pendente.");
    }
  });
  document.getElementById("btn-player-edit-lesson").addEventListener("click", async () => {
    if (!state.activeLesson) return;
    state.modules = await api(`/api/profiles/${state.profile.id}/modules?area_id=${state.activeLesson.area_id}`);
    showLessonModal(state.activeLesson.area_id, state.activeLesson.module_id, state.activeLesson);
  });

  const videoEl = document.getElementById("lesson-video");
  videoEl.addEventListener("pause", () => flushPlayerProgress());
  videoEl.addEventListener("ended", () => {
    if (state.activeLesson && !state.activeLesson.completed) {
      markActiveLessonComplete(true);
    }
  });
  videoEl.addEventListener("timeupdate", () => {
    if (
      state.activeLesson &&
      !state.activeLesson.completed &&
      !state.autoCompletedThisSession &&
      videoEl.duration > 30 &&
      videoEl.currentTime / videoEl.duration >= 0.9
    ) {
      markActiveLessonComplete(true);
    }
    if (state.videoSaveTimer) return;
    state.videoSaveTimer = setTimeout(async () => {
      state.videoSaveTimer = null;
      if (state.activeLesson && !videoEl.paused) {
        await api(`/api/profiles/${state.profile.id}/lessons/${state.activeLesson.id}`, {
          method: "PATCH",
          body: { video_position_sec: Math.floor(videoEl.currentTime) },
        });
        document.getElementById("video-save-status").textContent = "Progresso salvo";
      }
    }, 6000);
  });

  document.getElementById("lesson-notes").addEventListener("input", () => {
    document.getElementById("notes-save-status").textContent = "Salvando...";
    clearTimeout(state.notesSaveTimer);
    state.notesSaveTimer = setTimeout(async () => {
      await flushPlayerProgress();
      document.getElementById("notes-save-status").textContent = "Salvo ✓";
    }, 800);
  });

  document.getElementById("pdf-prev").addEventListener("click", () => renderPdfPage(state.pdfPage - 1));
  document.getElementById("pdf-next").addEventListener("click", () => renderPdfPage(state.pdfPage + 1));
  document.getElementById("pdf-page-input").addEventListener("change", (e) => renderPdfPage(Number(e.target.value)));
  document.getElementById("pdf-zoom-in").addEventListener("click", () => {
    state.pdfScale = Math.min(2.5, state.pdfScale + 0.2);
    renderPdfPage(state.pdfPage);
  });
  document.getElementById("pdf-zoom-out").addEventListener("click", () => {
    state.pdfScale = Math.max(0.6, state.pdfScale - 0.2);
    renderPdfPage(state.pdfPage);
  });

  document.getElementById("btn-player-agent-drawer").addEventListener("click", () => {
    document.getElementById("lesson-agent-drawer").classList.toggle("hidden");
  });
  document.getElementById("btn-close-drawer").addEventListener("click", () => {
    document.getElementById("lesson-agent-drawer").classList.add("hidden");
  });
  document.querySelectorAll("[data-drawer-prompt]").forEach((c) => {
    c.addEventListener("click", () => {
      document.getElementById("drawer-agent-input").value = c.dataset.drawerPrompt;
      document.getElementById("form-drawer-chat").requestSubmit();
    });
  });
  document.getElementById("form-drawer-chat").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("drawer-agent-input");
    const msg = input.value.trim();
    if (!msg || !state.activeLesson) return;
    input.value = "";
    await sendAgentMessage(msg, {
      lessonId: state.activeLesson.id,
      container: document.getElementById("drawer-chat-log"),
    });
  });
}

// ---------------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------------

async function refreshRamIndicator() {
  const el = document.getElementById("sidebar-ram-text");
  if (!el) return;
  try {
    const m = await api("/api/system/memory");
    el.textContent = `RAM: ${m.rss_mb} MB (cache ${m.cache_mb}/${m.cache_limit_mb} MB)`;
  } catch {
    // Ignore
  }
}

async function init() {
  bindGlobalEvents();
  const originEl = document.getElementById("sidebar-server-origin");
  if (originEl) originEl.textContent = `${window.location.host} • Local`;

  document.getElementById("btn-cleanup-ram")?.addEventListener("click", async () => {
    if (state.currentView !== "player") await releasePlayerResources();
    const res = await api("/api/system/cleanup-ram", { method: "POST" });
    await refreshRamIndicator();
    toast(`Memória otimizada (${res.rss_mb} MB em uso, ${res.freed_mb} MB de cache liberados).`);
  });
  refreshRamIndicator();
  setInterval(refreshRamIndicator, 30000);

  const savedTheme = localStorage.getItem("medinteli_theme") || "dark";
  applyTheme(savedTheme);
  playLegacyEntryIntro();

  // Check for mandatory update BEFORE entering the platform (Profile Gate / Questionnaire / Dashboard)
  try {
    const updInfo = await api("/api/system/updates");
    if (updInfo && updInfo.update_available && updInfo.mandatory_update) {
      if (window._legacyIntroPromise) {
        try { await window._legacyIntroPromise; } catch {}
      }
      document.getElementById("profile-gate")?.classList.add("hidden");
      document.getElementById("app-shell")?.classList.add("hidden");
      if (typeof window.showMandatoryUpdateGate === "function") {
        window.showMandatoryUpdateGate(updInfo);
      }
      return;
    }
  } catch {
    // Offline or transient error -> allow normal local usage
  }

  const savedProfileId = localStorage.getItem("medinteli_profile_id");
  const profiles = await api("/api/profiles");
  state.profiles = profiles;

  if (savedProfileId && profiles.some((p) => String(p.id) === savedProfileId)) {
    await selectProfile(Number(savedProfileId));
  } else {
    await loadProfilesGate();
  }
}

init().catch((err) => {
  console.error(err);
  toast("Erro ao iniciar aplicação: " + err.message, true);
});
