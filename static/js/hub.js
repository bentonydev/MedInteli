/* Legacy Hub: Banco de Questões, 5-Pack da Aula, XP/Medalhas, Metas/Hábitos/Humor e Organizador de Cursos */

// ===========================================================================
// 1. XP & Medalhas (Começando no Bronze)
// ===========================================================================

const MEDAL_SVG = `<svg class="icon-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="14" r="6"/><path d="M9 9 6 2h12l-3 7"/><path d="M12 11v6"/></svg>`;

function renderXpSidebar(xp) {
  if (!xp) return;
  const badge = document.getElementById("sidebar-medal-badge");
  const val = document.getElementById("sidebar-xp-value");
  const fill = document.getElementById("sidebar-xp-fill");
  const medal = xp.current_medal || { name: "Bronze I", tier: "bronze" };
  if (badge) {
    badge.textContent = medal.name;
    badge.className = `medal-pill ${medal.tier || "bronze"}`;
  }
  if (val) val.textContent = `${xp.total_xp || 0} XP`;
  if (fill) fill.style.width = `${xp.progress_pct || 0}%`;
}

async function openXpMedalsModal() {
  if (!state.profile) return;
  const pid = state.profile.id;
  const xp = await api(`/api/profiles/${pid}/xp`);
  renderXpSidebar(xp);

  const cur = xp.current_medal || { name: "Bronze I", tier: "bronze", color: "#cd7f32" };
  const nxt = xp.next_medal;

  openModal(
    "XP, Medalhas & Conquistas",
    `
    <div class="stack gap-md">
      <div class="card" style="border-left:4px solid ${escapeHtml(cur.color)};">
        <div class="row space-between align-center wrap gap-sm">
          <div class="row gap-sm align-center">
            <div class="medal-emblem ${escapeHtml(cur.tier)}">${MEDAL_SVG}</div>
            <div>
              <span class="medal-pill ${escapeHtml(cur.tier)}">${escapeHtml(cur.name)}</span>
              <h3 style="margin:4px 0 0;">${xp.total_xp} XP acumulados</h3>
              <small class="muted">Hoje: +${xp.today_xp} XP • Sequência: ${xp.streak_days} dia(s)</small>
            </div>
          </div>
          <div style="text-align:right;">
            <strong style="color:var(--accent-label);">${xp.progress_pct}%</strong>
            <small class="muted block">${nxt ? `Faltam ${xp.xp_to_next} XP para ${escapeHtml(nxt.name)}` : "Patente máxima alcançada!"}</small>
          </div>
        </div>
        <div class="progress-bar" style="height:8px;margin-top:10px;">
          <div class="progress-fill" style="width:${xp.progress_pct}%;"></div>
        </div>
      </div>

      <div class="stats-grid" style="grid-template-columns:repeat(3,1fr);">
        <div class="stat-card"><span class="stat-label">Questões</span><strong class="stat-value">${xp.stats.questions_answered}</strong><small class="muted">${xp.stats.accuracy_pct}% acerto</small></div>
        <div class="stat-card"><span class="stat-label">Simulados</span><strong class="stat-value">${xp.stats.simulados_done}</strong><small class="muted">+120 XP cada</small></div>
        <div class="stat-card"><span class="stat-label">Metas</span><strong class="stat-value">${xp.stats.goals_done}</strong><small class="muted">+50 XP cada</small></div>
      </div>

      <div>
        <strong style="display:block;margin-bottom:8px;">Como você ganha XP (100% automático)</strong>
        <div class="row gap-xs wrap" style="font-size:0.78rem;">
          <span class="badge badge-success">Acesso diário: +15 XP</span>
          <span class="badge badge-warning">Meta concluída: +50 XP</span>
          <span class="badge">Hábito cumprido: +15 XP</span>
          <span class="badge">Aula concluída: +25 XP</span>
          <span class="badge badge-success">Acerto Fácil: +20 XP</span>
          <span class="badge badge-success">Acerto Médio: +30 XP</span>
          <span class="badge badge-success">Acerto Difícil: +40 XP</span>
          <span class="badge">Treino/Erro: +5 XP</span>
          <span class="badge badge-warning">Simulado: +120 XP</span>
        </div>
      </div>

      <div>
        <strong style="display:block;margin-bottom:8px;">Conquistas &amp; Medalhas</strong>
        <div class="achievements-grid">
          ${(xp.achievements || [])
            .map(
              (a) => `
              <div class="achievement-card ${a.unlocked ? "unlocked" : "locked"}">
                <div class="row space-between align-center">
                  <span class="medal-pill ${escapeHtml(a.tier)}">${a.unlocked ? "Conquistada" : "Bloqueada"}</span>
                </div>
                <strong style="font-size:0.88rem;margin-top:4px;display:block;">${escapeHtml(a.title)}</strong>
                <small class="muted">${escapeHtml(a.desc)}</small>
              </div>`
            )
            .join("")}
        </div>
      </div>

      <p class="muted" style="margin:0;font-size:0.8rem;border-top:1px solid var(--border);padding-top:10px;">
        Todo XP é contabilizado automaticamente ao entrar na plataforma, concluir metas criadas por você, cumprir hábitos, finalizar aulas, resolver questões e entregar simulados.
      </p>
    </div>
    `,
    true
  );
}

// ===========================================================================
// 2. Banco de Questões (Fácil ENEM / Médio Vestibular / Difícil Militar)
// ===========================================================================

const qbState = {
  items: [],
  total: 0,
  facets: null,
  lists: [],
  currentIndex: 0,
  pageSize: 50,
  offset: 0,
  showAllStrip: false,
  activeTab: "bank", // 'bank' | 'errors' | 'lists'
  filterMode: "filters", // 'filters' | 'code'
  topicsCollapsed: false,
  inSolver: false,
  filters: {
    difficulty: "",
    exam_category: "",
    exam_name: "",
    exam_edition: "",
    exam_year: "",
    subject: "",
    topics: ["", "", ""],
    subtopics: ["", "", ""],
    status: "",
    code: "",
    list_id: "",
    search: "",
    only_errors: false,
  },
  selectedOpt: "",
  eliminated: new Set(),
  answeredResult: null,
  showDetailed: false,
  timerInterval: null,
  timerPaused: false,
  totalSec: 0,
  questionSec: 0,
  padTool: "pen",
  padColor: "#f8fafc",
  padGrid: true,
  padInitialized: false,
};

function formatMMSS(sec) {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

function startQbTimer() {
  stopQbTimer();
  qbState.timerInterval = setInterval(() => {
    if (qbState.timerPaused || state.currentView !== "questions") return;
    qbState.totalSec += 1;
    qbState.questionSec += 1;
    const totEl = document.getElementById("qb-timer-total");
    const itEl = document.getElementById("qb-timer-item");
    if (totEl) totEl.textContent = formatMMSS(qbState.totalSec);
    if (itEl) itEl.textContent = formatMMSS(qbState.questionSec);
  }, 1000);
}

function stopQbTimer() {
  if (qbState.timerInterval) {
    clearInterval(qbState.timerInterval);
    qbState.timerInterval = null;
  }
}

async function loadQuestionsView(keepSolver = false) {
  if (!state.profile) return;
  const pid = state.profile.id;

  const meta = await api(`/api/profiles/${pid}/questions/facets`);
  qbState.facets = meta.facets || {};
  qbState.lists = meta.lists || [];
  if (meta.xp) renderXpSidebar(meta.xp);

  const btnCreateQ = document.getElementById("btn-qb-create");
  if (btnCreateQ) btnCreateQ.classList.toggle("hidden", !meta.is_owner);
  const btnTgImp = document.getElementById("btn-qb-tg-import");
  if (btnTgImp) btnTgImp.classList.toggle("hidden", !meta.can_import_telegram_questions);
  if (meta.can_import_telegram_questions) {
    checkActiveTelegramQuestionsJob();
  }

  const totalBadge = document.getElementById("qb-total-badge");
  if (totalBadge) totalBadge.textContent = Number(qbState.facets.total || 0).toLocaleString("pt-BR");
  const errBadge = document.getElementById("qb-err-count");
  if (errBadge) errBadge.textContent = String(qbState.facets.error_notebook_count || 0);
  const listsBadge = document.getElementById("qb-lists-count");
  if (listsBadge) listsBadge.textContent = String(qbState.lists.length);

  renderQbFilterPanel();
  renderQbListsScreen();

  if (keepSolver && qbState.inSolver) {
    await fetchAndShowQbSolver(true);
  } else {
    showQbScreen(qbState.activeTab === "lists" ? "lists" : qbState.activeTab === "errors" ? "solver" : "filter");
    if (qbState.activeTab === "errors") {
      qbState.filters.only_errors = true;
      qbState.filters.list_id = "";
      await fetchAndShowQbSolver(false);
    }
  }
}

function showQbScreen(mode) {
  const fScr = document.getElementById("qb-filter-screen");
  const lScr = document.getElementById("qb-lists-screen");
  const sScr = document.getElementById("qb-solver-screen");
  if (fScr) fScr.classList.toggle("hidden", mode !== "filter");
  if (lScr) lScr.classList.toggle("hidden", mode !== "lists");
  if (sScr) sScr.classList.toggle("hidden", mode !== "solver");
  qbState.inSolver = mode === "solver";
  document.querySelectorAll("#qb-top-tabs [data-qb-tab]").forEach((btn) =>
    btn.classList.toggle("active", btn.dataset.qbTab === qbState.activeTab)
  );
}

function renderQbFilterPanel() {
  const f = qbState.filters;
  const facets = qbState.facets || {};

  // Disciplines grid
  const discGrid = document.getElementById("qb-disciplines-grid");
  if (discGrid) {
    const subjects = facets.subjects || [];
    const counts = facets.subject_counts || {};
    discGrid.innerHTML =
      `<button type="button" class="qb-disc-chip ${!f.subject ? "active" : ""}" data-qb-subj="">Todas <small>(${Number(facets.total || 0).toLocaleString("pt-BR")})</small></button>` +
      subjects
        .map(
          (s) =>
            `<button type="button" class="qb-disc-chip ${f.subject === s ? "active" : ""}" data-qb-subj="${escapeHtml(s)}">${escapeHtml(s)} <small>(${Number(counts[s] || 0).toLocaleString("pt-BR")})</small></button>`
        )
        .join("");

    discGrid.querySelectorAll("[data-qb-subj]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const next = btn.dataset.qbSubj;
        if (f.subject !== next) {
          f.subject = next;
          f.topics = ["", "", ""];
          f.subtopics = ["", "", ""];
        }
        renderQbFilterPanel();
      })
    );
  }

  // Sync radio pills
  document.querySelectorAll("#qb-status-radios [data-qb-status]").forEach((b) =>
    b.classList.toggle("active", b.dataset.qbStatus === f.status)
  );
  document.querySelectorAll("#qb-cat-radios [data-qb-cat]").forEach((b) =>
    b.classList.toggle("active", b.dataset.qbCat === f.exam_category)
  );
  document.querySelectorAll("#qb-diff-pills [data-qb-diff]").forEach((b) =>
    b.classList.toggle("active", b.dataset.qbDiff === f.difficulty)
  );

  // Specific exam dropdown (filtered by selected category when set)
  const exSel = document.getElementById("qb-filter-exam");
  if (exSel) {
    const details = (facets.exam_details || []).filter((e) => !f.exam_category || e.category === f.exam_category);
    exSel.innerHTML =
      `<option value="">Todas as Provas Específicas</option>` +
      details
        .map(
          (e) =>
            `<option value="${escapeHtml(e.name)}" ${e.name === f.exam_name ? "selected" : ""}>${escapeHtml(e.name)} (${Number(e.count).toLocaleString("pt-BR")})</option>`
        )
        .join("");
  }

  // ENEM Edition dropdown (only relevant for ENEM or "Todas")
  const edSel = document.getElementById("qb-filter-edition");
  if (edSel) {
    const isEnemCompatible = (!f.exam_category || f.exam_category === "enem") && (!f.exam_name || f.exam_name.toUpperCase() === "ENEM");
    if (!isEnemCompatible && f.exam_edition) {
      f.exam_edition = "";
    }
    edSel.disabled = !isEnemCompatible;
    const baseEditions = ["Tradicional", "PPL / 2ª Aplicação", "Libras", "Ledor / Acessível", "Digital"];
    const merged = Array.from(new Set([...(facets.editions || []), ...baseEditions]));
    edSel.innerHTML =
      `<option value="">${isEnemCompatible ? "Todas as Edições (ENEM)" : "Edição (somente ENEM)"}</option>` +
      merged
        .map((ed) => `<option value="${escapeHtml(ed)}" ${ed === f.exam_edition ? "selected" : ""}>${escapeHtml(ed)}</option>`)
        .join("");
  }

  // Year dropdown
  const yrSel = document.getElementById("qb-filter-year");
  if (yrSel) {
    yrSel.innerHTML =
      `<option value="">Todos os Anos</option>` +
      (facets.years || [])
        .map((y) => `<option value="${y}" ${String(y) === String(f.exam_year) ? "selected" : ""}>${y}</option>`)
        .join("");
  }

  const searchInp = document.getElementById("qb-filter-search");
  if (searchInp && searchInp.value !== f.search) searchInp.value = f.search;

  renderQbTopicColumns();
  scheduleQbLiveCount();

  const summary = document.getElementById("qb-filter-summary");
  if (summary && !qbState.liveCountText) {
    const totalN = Number(facets.total || 0).toLocaleString("pt-BR");
    const enemN = Number(facets.by_category?.enem || 0).toLocaleString("pt-BR");
    const vestN = Number(facets.by_category?.vestibular || 0).toLocaleString("pt-BR");
    const milN = Number(facets.by_category?.militar || 0).toLocaleString("pt-BR");
    summary.innerHTML = `Acervo ativo: <strong>${totalN} questões</strong> (${enemN} ENEM • ${vestN} Vestibulares • ${milN} Militares)`;
  }
}

let _qbCountTimer = null;
function buildQbQueryParams(limitVal = null, offsetVal = null) {
  const f = qbState.filters;
  const qs = new URLSearchParams();
  if (f.difficulty) qs.set("difficulty", f.difficulty);
  if (f.exam_category) qs.set("exam_category", f.exam_category);
  if (f.exam_name) qs.set("exam_name", f.exam_name);
  if (f.exam_edition) qs.set("exam_edition", f.exam_edition);
  if (f.exam_year) qs.set("exam_year", String(f.exam_year));
  if (f.subject) qs.set("subject", f.subject);

  // Pair each of the 3 topic columns accurately as topic::subtopic so multi-column OR filters never cancel out
  const pairedTopics = [];
  for (let i = 0; i < 3; i++) {
    const t = (f.topics[i] || "").trim();
    const s = (f.subtopics[i] || "").trim();
    if (t && s) pairedTopics.push(`${t}::${s}`);
    else if (t) pairedTopics.push(t);
  }
  if (pairedTopics.length) qs.set("topics", pairedTopics.join("||"));
  if (f.status) qs.set("status", f.status);
  if (f.code) qs.set("code", f.code);
  if (f.list_id) qs.set("list_id", f.list_id);
  if (f.search) qs.set("search", f.search);
  if (f.only_errors) qs.set("only_errors", "true");
  if (limitVal != null) qs.set("limit", String(limitVal));
  if (offsetVal != null) qs.set("offset", String(offsetVal));
  return qs;
}

function scheduleQbLiveCount() {
  if (!state.profile) return;
  if (_qbCountTimer) clearTimeout(_qbCountTimer);
  _qbCountTimer = setTimeout(async () => {
    try {
      const qs = buildQbQueryParams(1, 0);
      qs.delete("code");
      qs.delete("only_errors");
      qs.delete("list_id");
      const res = await api(`/api/profiles/${state.profile.id}/questions?${qs.toString()}`);
      const count = Number(res.total || 0);
      const applyBtn = document.getElementById("btn-qb-apply-filters");
      if (applyBtn) {
        applyBtn.textContent = `Filtrar questões (${count.toLocaleString("pt-BR")})`;
      }
      const summary = document.getElementById("qb-filter-summary");
      if (summary) {
        const totalAll = Number(qbState.facets?.total || count).toLocaleString("pt-BR");
        summary.innerHTML =
          count === Number(qbState.facets?.total || -1)
            ? `Acervo ativo: <strong>${totalAll} questões</strong> prontas para treino`
            : `Filtro atual: <strong>${count.toLocaleString("pt-BR")} questão(ões)</strong> encontrada(s) de ${totalAll}`;
        qbState.liveCountText = summary.innerHTML;
      }
      const quickFb = document.getElementById("qb-quick-search-feedback");
      if (quickFb) {
        const txt = (qbState.filters.search || "").trim();
        if (!txt) {
          quickFb.style.display = "none";
          quickFb.innerHTML = "";
        } else {
          quickFb.style.display = "block";
          quickFb.innerHTML =
            count > 0
              ? `<span style="color:var(--success,#4ade80);font-weight:600;">${count.toLocaleString("pt-BR")} questão(ões) encontrada(s)</span> com esse texto — clique em <strong>Buscar</strong> para abrir.`
              : `<span style="color:var(--warning,#fbbf24);font-weight:600;">Nenhuma questão encontrada</span> com esse trecho no acervo atual. Tente menos palavras-chave ou verifique se essa prova/ano já foi importada.`;
        }
      }
    } catch {
      // Non-blocking
    }
  }, 160);
}

function renderQbTopicColumns() {
  const f = qbState.filters;
  const tax = (qbState.facets?.taxonomy || {})[f.subject] || {};
  const primaryTopics = Object.keys(tax);

  for (let i = 0; i < 3; i++) {
    const tSel = document.getElementById(`qb-topic-${i + 1}`);
    const sSel = document.getElementById(`qb-subtopic-${i + 1}`);
    if (!tSel || !sSel) continue;

    if (!f.subject || !primaryTopics.length) {
      tSel.disabled = true;
      tSel.innerHTML = `<option value="">${f.subject ? "Matéria geral" : "Selecione uma disciplina acima"}</option>`;
      sSel.disabled = true;
      sSel.innerHTML = `<option value="">Geral da matéria</option>`;
      continue;
    }

    tSel.disabled = false;
    tSel.innerHTML =
      `<option value="">Selecione o assunto primário (opcional)</option>` +
      primaryTopics
        .map((t) => `<option value="${escapeHtml(t)}" ${f.topics[i] === t ? "selected" : ""}>${escapeHtml(t)}</option>`)
        .join("");

    const chosenPrimary = f.topics[i];
    const subs = chosenPrimary ? (tax[chosenPrimary] || []) : [];
    if (!chosenPrimary || !subs.length) {
      sSel.disabled = true;
      sSel.innerHTML = `<option value="">Geral do assunto</option>`;
    } else {
      sSel.disabled = false;
      sSel.innerHTML =
        `<option value="">Todos os assuntos secundários</option>` +
        subs
          .map((st) => `<option value="${escapeHtml(st)}" ${f.subtopics[i] === st ? "selected" : ""}>${escapeHtml(st)}</option>`)
          .join("");
    }
  }
}

function renderQbListsScreen() {
  const grid = document.getElementById("qb-lists-grid");
  if (!grid) return;
  if (!qbState.lists.length) {
    grid.innerHTML = `<div class="card" style="grid-column:1/-1;text-align:center;padding:24px;"><p class="muted" style="margin:0;">Nenhuma lista criada ainda. Filtre questões no Banco e clique em <strong>+ Salvar como Lista</strong> para montar cadernos personalizados.</p></div>`;
    return;
  }
  grid.innerHTML = qbState.lists
    .map(
      (l) => `
      <div class="card stack gap-sm">
        <div class="row space-between align-center">
          <strong>${escapeHtml(l.name)}</strong>
          <span class="badge badge-success">${l.items_count} questão(ões)</span>
        </div>
        <p class="muted" style="margin:0;font-size:0.84rem;">${escapeHtml(l.description || "Lista personalizada de questões")}</p>
        <div class="row gap-xs wrap">
          <button type="button" class="btn btn-primary btn-sm" data-open-qlist="${l.id}">Abrir Lista</button>
          <button type="button" class="btn btn-secondary btn-sm" data-pdf-qlist="${l.id}">Salvar PDF</button>
          <button type="button" class="btn btn-ghost btn-sm" data-del-qlist="${l.id}" style="color:var(--danger);margin-left:auto;">Remover</button>
        </div>
      </div>`
    )
    .join("");
  grid.querySelectorAll("[data-open-qlist]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      qbState.filters.list_id = btn.dataset.openQlist;
      qbState.filters.only_errors = false;
      qbState.offset = 0;
      await fetchAndShowQbSolver(false);
    })
  );
  grid.querySelectorAll("[data-pdf-qlist]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const lst = qbState.lists.find((x) => String(x.id) === String(btn.dataset.pdfQlist));
      openExportPdfModal({ list_id: btn.dataset.pdfQlist, title: lst?.name || "Lista de Questões", maxCount: lst?.items_count || 50 });
    })
  );
  grid.querySelectorAll("[data-del-qlist]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const listId = btn.dataset.delQlist;
      const lst = qbState.lists.find((x) => String(x.id) === String(listId));
      const label = lst?.name || "esta lista";
      if (!window.confirm(`Remover a lista "${label}"?\n\nAs questões continuam salvas normalmente no Banco de Questões.`)) {
        return;
      }
      btn.disabled = true;
      try {
        await api(`/api/profiles/${state.profile.id}/question-lists/${listId}`, { method: "DELETE" });
        qbState.lists = qbState.lists.filter((x) => String(x.id) !== String(listId));
        if (String(qbState.filters.list_id) === String(listId)) {
          qbState.filters.list_id = "";
        }
        const listsBadge = document.getElementById("qb-lists-count");
        if (listsBadge) listsBadge.textContent = String(qbState.lists.length);
        renderQbListsScreen();
        toast(`Lista "${label}" removida!`);
      } catch (err) {
        btn.disabled = false;
        toast(`Erro ao remover lista: ${err.message || err}`, "error");
      }
    })
  );
}

async function fetchAndShowQbSolver(keepIndex = false) {
  if (!state.profile) return;
  const pid = state.profile.id;
  const f = qbState.filters;
  const activeTopics = f.topics.filter(Boolean);
  const activeSubs = f.subtopics.filter(Boolean);
  const qs = buildQbQueryParams(qbState.pageSize, qbState.offset);

  const data = await api(`/api/profiles/${pid}/questions?${qs.toString()}`);
  qbState.items = data.items || [];
  qbState.total = data.total || 0;
  qbState.facets = data.facets || qbState.facets || {};
  qbState.lists = data.lists || [];
  if (data.xp) renderXpSidebar(data.xp);

  const errBadge = document.getElementById("qb-err-count");
  if (errBadge) errBadge.textContent = String(qbState.facets.error_notebook_count || 0);

  // Never open the empty solver/timer screen when 0 questions matched!
  if (!qbState.items.length) {
    stopQbTimer();
    const quickFb = document.getElementById("qb-quick-search-feedback");
    if (quickFb && (f.search || "").trim()) {
      quickFb.style.display = "block";
      quickFb.innerHTML = `<span style="color:var(--warning,#fbbf24);font-weight:600;">Nenhuma questão encontrada</span> com esse trecho no acervo atual. Tente menos palavras-chave ou verifique se essa prova/ano já foi importada.`;
    }
    const summary = document.getElementById("qb-filter-summary");
    if (summary) {
      const totalAll = Number(qbState.facets?.total || 0).toLocaleString("pt-BR");
      summary.innerHTML = `Filtro atual: <strong>0 questões encontradas</strong> de ${totalAll}`;
      qbState.liveCountText = summary.innerHTML;
    }
    if (f.only_errors) {
      toast("Nenhuma questão no seu Caderno de Erros no momento.");
    } else if (f.list_id) {
      toast("Essa lista ainda não possui questões.", true);
    } else {
      toast("Nenhuma questão encontrada para esses filtros. Ajuste a busca para continuar.", true);
    }
    if (qbState.inSolver) {
      showQbScreen("filters");
    }
    return;
  }

  // Active filter tags summary
  const tagsEl = document.getElementById("qb-active-filter-tags");
  if (tagsEl) {
    const tags = [];
    if (f.only_errors) tags.push("Caderno de Erros");
    if (f.list_id) {
      const ln = qbState.lists.find((x) => String(x.id) === String(f.list_id))?.name;
      tags.push(`Lista: ${ln || f.list_id}`);
    }
    if (f.subject) tags.push(f.subject);
    if (activeTopics.length) tags.push(activeTopics.join(" + "));
    if (activeSubs.length) tags.push(activeSubs.join(" + "));
    if (f.exam_name) tags.push(f.exam_name);
    else if (f.exam_category) tags.push(f.exam_category.toUpperCase());
    if (f.exam_edition) tags.push(f.exam_edition);
    if (f.exam_year) tags.push(String(f.exam_year));
    if (f.difficulty) tags.push({ facil: "Fácil", medio: "Médio", dificil: "Difícil" }[f.difficulty] || f.difficulty);
    if (f.code) tags.push(`Cód: ${f.code}`);
    if (f.search) tags.push(`Texto: "${f.search.length > 36 ? f.search.slice(0, 36) + "…" : f.search}"`);
    tags.push(`${Number(qbState.total).toLocaleString("pt-BR")} encontrada(s)`);
    tagsEl.innerHTML = tags.map((t) => `<span class="badge">${escapeHtml(t)}</span>`).join("");
  }

  // Pagination indicators
  const totalPages = Math.max(1, Math.ceil(qbState.total / qbState.pageSize));
  const curPage = Math.floor(qbState.offset / qbState.pageSize) + 1;
  const pageInfo = document.getElementById("qb-page-info");
  const prevP = document.getElementById("btn-qb-page-prev");
  const nextP = document.getElementById("btn-qb-page-next");
  if (pageInfo) pageInfo.textContent = totalPages > 1 ? `• Bloco ${curPage} de ${totalPages} (${Number(qbState.total).toLocaleString("pt-BR")} total)` : "";
  if (prevP) prevP.classList.toggle("hidden", curPage <= 1);
  if (nextP) nextP.classList.toggle("hidden", curPage >= totalPages);

  showQbScreen("solver");
  if (!keepIndex || qbState.currentIndex >= qbState.items.length) {
    qbState.currentIndex = 0;
  }
  selectQuestionAtIndex(qbState.currentIndex);
  initScratchpadCanvas();
  startQbTimer();
}

function clearQbFilters() {
  qbState.filters = {
    difficulty: "",
    exam_category: "",
    exam_name: "",
    exam_edition: "",
    exam_year: "",
    subject: "",
    topics: ["", "", ""],
    subtopics: ["", "", ""],
    status: "",
    code: "",
    list_id: "",
    search: "",
    only_errors: false,
  };
  qbState.offset = 0;
  const codeInp = document.getElementById("qb-input-code");
  if (codeInp) codeInp.value = "";
  const searchInp = document.getElementById("qb-filter-search");
  if (searchInp) searchInp.value = "";
  const quickFb = document.getElementById("qb-quick-search-feedback");
  if (quickFb) {
    quickFb.style.display = "none";
    quickFb.innerHTML = "";
  }
  renderQbFilterPanel();
}

function selectQuestionAtIndex(idx) {
  if (!qbState.items.length) {
    qbState.currentIndex = 0;
    qbState.selectedOpt = "";
    qbState.answeredResult = null;
    renderQbStrip();
    renderCurrentQuestion();
    return;
  }
  qbState.currentIndex = Math.max(0, Math.min(idx, qbState.items.length - 1));
  const q = qbState.items[qbState.currentIndex];
  qbState.questionSec = 0;
  qbState.eliminated = new Set();
  qbState.showDetailed = false;
  if (q.last_attempt && q.last_attempt.selected_option) {
    qbState.selectedOpt = q.last_attempt.selected_option;
    qbState.answeredResult = {
      is_correct: Boolean(q.last_attempt.is_correct),
      correct_option: q.correct_option,
      bizu_solution: q.bizu_solution,
      detailed_solution: q.detailed_solution,
    };
  } else {
    qbState.selectedOpt = "";
    qbState.answeredResult = null;
  }
  renderQbStrip();
  renderCurrentQuestion();
}

function renderQbStrip() {
  const strip = document.getElementById("qb-number-strip");
  const counter = document.getElementById("qb-counter");
  const total = qbState.items.length;
  if (counter) {
    counter.textContent = total ? `Questão ${qbState.currentIndex + 1} de ${total}` : "Nenhuma questão encontrada";
  }
  if (!strip) return;
  const visible = qbState.showAllStrip ? qbState.items : qbState.items.slice(0, 22);
  strip.innerHTML = visible
    .map((q, i) => {
      const att = q.last_attempt;
      let cls = "";
      let label = String(i + 1);
      if (att && att.selected_option) {
        cls = att.is_correct ? "correct" : "wrong";
        label = `${i + 1}\\${att.selected_option}`;
      }
      if (i === qbState.currentIndex) cls += " current";
      return `<button type="button" class="qb-num-pill ${cls}" data-qb-idx="${i}">${label}</button>`;
    })
    .join("");
  strip.querySelectorAll("[data-qb-idx]").forEach((btn) =>
    btn.addEventListener("click", () => selectQuestionAtIndex(Number(btn.dataset.qbIdx)))
  );
  const toggleBtn = document.getElementById("btn-qb-toggle-all");
  if (toggleBtn) {
    toggleBtn.classList.toggle("hidden", qbState.items.length <= 22);
    toggleBtn.textContent = qbState.showAllStrip ? "Recolher lista ▴" : `Ver todas (${qbState.items.length}) ▾`;
  }
}

function renderQuestionSolutionHtml(q, res, idxPrefix = "qb") {
  const isRight = res.is_correct;
  const qIdAttr = q?.id ? `data-explain-qid="${q.id}"` : "";
  return `
    <div class="qb-solution-box ${isRight ? "correct" : "wrong"}">
      <div class="row space-between align-center wrap gap-xs" style="margin-bottom:8px;">
        <strong style="font-size:0.98rem;">
          ${isRight ? "Resposta Correta!" : `Gabarito Oficial: Letra ${escapeHtml(res.correct_option)}`}
        </strong>
        ${res.xp_gained ? `<span class="badge badge-success">+${res.xp_gained} XP</span>` : ""}
      </div>
      <div class="qb-bizu-box">
        <span class="qb-bizu-tag">Resumo &amp; Bizu</span>
        <p style="margin:6px 0 0;white-space:pre-wrap;" id="bizu-text-${idxPrefix}">${escapeHtml(res.bizu_solution || `Gabarito oficial: ${res.correct_option}.`)}</p>
      </div>
      <div style="margin-top:10px;">
        <div class="row gap-xs wrap align-center">
          <button type="button" class="btn btn-xs btn-secondary" data-toggle-detail="${idxPrefix}">
            Ocultar explicação do conteúdo ▴
          </button>
          ${q?.id ? `<button type="button" class="btn btn-xs btn-ghost" data-ai-explain="${idxPrefix}" ${qIdAttr}>Aprofundar explicação com IA</button>` : ""}
        </div>
        <div class="qb-detailed-box" id="detail-box-${idxPrefix}">
          <p style="margin:0;white-space:pre-wrap;" id="detail-text-${idxPrefix}">${escapeHtml(res.detailed_solution || res.bizu_solution || "Sem resolução detalhada adicional.")}</p>
        </div>
      </div>
    </div>
  `;
}

function renderCurrentQuestion() {
  const card = document.getElementById("qb-question-card");
  if (!card) return;
  if (!qbState.items.length) {
    card.innerHTML = `
      <div style="text-align:center;padding:30px 10px;">
        <h3 style="margin-top:0;">Nenhuma questão neste filtro</h3>
        <p class="muted">Ajuste os filtros ou clique em <strong>Limpar filtros</strong> para explorar todo o acervo do Legacy.</p>
      </div>
    `;
    return;
  }

  const q = qbState.items[qbState.currentIndex];
  const diffMeta = {
    facil: { label: "Fácil", cls: "badge-success" },
    medio: { label: "Médio", cls: "badge-warning" },
    dificil: { label: "Difícil", cls: "badge-danger" },
  }[q.difficulty] || { label: q.difficulty, cls: "" };

  const imgBlock = q.image_svg
    ? `<div class="qb-image-wrap">
         <div class="qb-svg-frame">${q.image_svg}</div>
         <button type="button" class="btn btn-xs btn-secondary qb-zoom-btn" id="btn-qb-zoom-img">Ampliar Imagem</button>
       </div>`
    : q.image_url
      ? `<div class="qb-image-wrap">
           <img src="${escapeHtml(q.image_url)}" alt="Figura / gráfico da questão" class="qb-img" id="qb-main-img" loading="eager" onerror="this.closest('.qb-image-wrap')?.remove();" />
           <button type="button" class="btn btn-xs btn-secondary qb-zoom-btn" id="btn-qb-zoom-img">Ampliar Imagem</button>
         </div>`
      : "";

  const optsEntries = Object.entries(q.options || {}).sort((a, b) => a[0].localeCompare(b[0]));
  const answered = Boolean(qbState.answeredResult);

  card.innerHTML = `
    <div class="qb-q-header">
      <div class="row gap-xs align-center wrap" style="justify-content:center;">
        <strong style="font-size:0.96rem;">${escapeHtml(q.exam_name)} (${escapeHtml(q.exam_year)})${q.exam_edition ? ` • ${escapeHtml(q.exam_edition)}` : ""}</strong>
        <span class="muted">•</span>
        <span class="muted">Código: <strong>${escapeHtml(q.code || `MI-${q.id}`)}</strong></span>
        <button type="button" class="btn btn-xs btn-ghost" id="btn-qb-copy-code" title="Copiar código">Copiar</button>
      </div>
      <div class="row gap-xs align-center wrap" style="justify-content:center;margin-top:6px;">
        <span class="badge ${diffMeta.cls}">${diffMeta.label}</span>
        <span class="badge">${escapeHtml(q.subject)}</span>
        ${q.topic ? `<span class="badge">${escapeHtml(q.topic)}</span>` : ""}
        ${q.subtopic ? `<span class="badge">${escapeHtml(q.subtopic)}</span>` : ""}
      </div>
    </div>

    ${
      q.prefer_image_render && q.image_url
        ? `${imgBlock}
           <details style="margin:6px 0 12px;">
             <summary class="muted" style="cursor:pointer;font-size:0.8rem;">Ver texto extraído (OCR)</summary>
             <div class="qb-statement" style="margin-top:8px;opacity:0.85;font-size:0.86rem;">${escapeHtml(q.statement)}</div>
           </details>`
        : `<div class="qb-statement">${escapeHtml(q.statement)}</div>${imgBlock}`
    }

    <div class="qb-options-list" id="qb-options-list">
      ${optsEntries
        .map(([letter, text]) => {
          const isSel = qbState.selectedOpt === letter;
          const isElim = qbState.eliminated.has(letter);
          let stateCls = "";
          if (answered) {
            if (letter === q.correct_option) stateCls = "opt-correct";
            else if (isSel && letter !== q.correct_option) stateCls = "opt-wrong";
          } else if (isSel) {
            stateCls = "opt-selected";
          }
          return `
            <div class="qb-option-row ${stateCls} ${isElim ? "eliminated" : ""}" data-opt-row="${letter}">
              <button type="button" class="qb-option-btn" data-opt-pick="${letter}">
                <span class="qb-opt-letter">${letter.toLowerCase()})</span>
                <span class="qb-opt-radio"></span>
                <span class="qb-opt-text">${escapeHtml(text)}</span>
              </button>
              <button type="button" class="btn btn-xs btn-ghost qb-elim-btn" data-opt-elim="${letter}" title="Riscar / eliminar alternativa">✕</button>
            </div>
          `;
        })
        .join("")}
    </div>

    <div class="qb-actions-footer">
      <div class="row gap-sm align-center wrap">
        <button type="button" id="btn-qb-submit" class="btn btn-primary" ${!qbState.selectedOpt ? "disabled" : ""}>Responder</button>
        <button type="button" id="btn-qb-next-footer" class="btn btn-secondary">Próxima questão →</button>
      </div>
      <div class="row gap-sm align-center wrap">
        <label class="qb-checkbox-lbl">
          <input type="checkbox" id="chk-qb-error-book" ${q.in_error_notebook ? "checked" : ""} />
          <span>Caderno de erros</span>
        </label>
        <select id="sel-qb-add-list" class="input input-sm" style="width:auto;min-width:170px;">
          <option value="">+ Adicionar à lista...</option>
          ${qbState.lists.map((l) => `<option value="${l.id}">${escapeHtml(l.name)}</option>`).join("")}
        </select>
      </div>
    </div>

    ${answered ? renderQuestionSolutionHtml(q, qbState.answeredResult, `main-${q.id}`) : ""}
  `;

  document.getElementById("btn-qb-copy-code")?.addEventListener("click", () => {
    navigator.clipboard?.writeText(q.code || `MI-${q.id}`);
    toast(`Código ${q.code || `MI-${q.id}`} copiado!`);
  });

  const openZoom = () => {
    const content = q.image_svg
      ? `<div style="background:#fff;padding:18px;border-radius:12px;">${q.image_svg}</div>`
      : `<img src="${escapeHtml(q.image_url)}" style="width:100%;border-radius:10px;background:#fff;padding:8px;" />`;
    openModal(`Imagem Ampliada — ${q.exam_name} (${q.exam_year})`, content, true);
  };
  document.getElementById("btn-qb-zoom-img")?.addEventListener("click", openZoom);
  document.getElementById("qb-main-img")?.addEventListener("click", openZoom);

  card.querySelectorAll("[data-opt-pick]").forEach((btn) =>
    btn.addEventListener("click", () => {
      qbState.selectedOpt = btn.dataset.optPick;
      card.querySelectorAll(".qb-option-row").forEach((row) =>
        row.classList.toggle("opt-selected", row.dataset.optRow === qbState.selectedOpt)
      );
      const subBtn = document.getElementById("btn-qb-submit");
      if (subBtn) subBtn.disabled = false;
    })
  );

  card.querySelectorAll("[data-opt-elim]").forEach((btn) =>
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const l = btn.dataset.optElim;
      if (qbState.eliminated.has(l)) qbState.eliminated.delete(l);
      else qbState.eliminated.add(l);
      btn.closest(".qb-option-row")?.classList.toggle("eliminated", qbState.eliminated.has(l));
    })
  );

  document.getElementById("btn-qb-submit")?.addEventListener("click", async () => {
    if (!qbState.selectedOpt || !state.profile) return;
    const res = await api(`/api/profiles/${state.profile.id}/questions/${q.id}/attempt`, {
      method: "POST",
      body: {
        selected_option: qbState.selectedOpt,
        elapsed_seconds: qbState.questionSec,
      },
    });
    qbState.answeredResult = res;
    q.last_attempt = res.attempt;
    q.in_error_notebook = res.in_error_notebook;
    if (res.spaced_review?.message) {
      toast(res.spaced_review.message);
    }
    if (res.xp_summary) renderXpSidebar(res.xp_summary);
    const errBadge = document.getElementById("qb-err-count");
    if (errBadge && !res.is_correct) {
      const facets = await api(`/api/profiles/${state.profile.id}/questions?limit=1`);
      errBadge.textContent = String(facets.facets?.error_notebook_count || 0);
    }
    toast(
      res.is_correct
        ? `Acertou! +${res.xp_gained} XP ganhos!`
        : `Resposta: ${res.correct_option}. Adicionada ao Caderno de Erros (+${res.xp_gained} XP de treino).`
    );
    renderQbStrip();
    renderCurrentQuestion();
  });

  document.getElementById("btn-qb-next-footer")?.addEventListener("click", () => {
    if (qbState.currentIndex < qbState.items.length - 1) {
      selectQuestionAtIndex(qbState.currentIndex + 1);
    } else {
      toast("Você chegou à última questão desta seleção!");
    }
  });

  document.getElementById("chk-qb-error-book")?.addEventListener("change", async (e) => {
    const checked = Boolean(e.target.checked);
    await api(`/api/profiles/${state.profile.id}/questions/${q.id}/error-notebook`, {
      method: "POST",
      body: { in_notebook: checked },
    });
    q.in_error_notebook = checked;
    toast(checked ? "Questão adicionada ao Caderno de Erros." : "Questão removida do Caderno de Erros.");
  });

  document.getElementById("sel-qb-add-list")?.addEventListener("change", async (e) => {
    const lid = e.target.value;
    if (!lid) return;
    await api(`/api/profiles/${state.profile.id}/question-lists/${lid}/items`, {
      method: "POST",
      body: { question_id: q.id },
    });
    toast("Questão adicionada à lista!");
    e.target.value = "";
  });

  card.querySelectorAll("[data-toggle-detail]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const box = document.getElementById(`detail-box-${btn.dataset.toggleDetail}`);
      if (!box) return;
      const hidden = box.classList.toggle("hidden");
      btn.textContent = hidden ? "Ver explicação do conteúdo ▾" : "Ocultar explicação do conteúdo ▴";
    })
  );

  card.querySelectorAll("[data-ai-explain]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const qid = Number(btn.dataset.explainQid);
      const prefix = btn.dataset.aiExplain;
      if (!qid || !state.profile) return;
      btn.disabled = true;
      btn.textContent = "Gerando explicação...";
      try {
        const exp = await api(`/api/profiles/${state.profile.id}/questions/${qid}/explain`, { method: "POST" });
        const detEl = document.getElementById(`detail-text-${prefix}`);
        const bizEl = document.getElementById(`bizu-text-${prefix}`);
        if (detEl && exp.detailed_solution) detEl.textContent = exp.detailed_solution;
        if (bizEl && exp.bizu_solution) bizEl.textContent = exp.bizu_solution;
        q.detailed_solution = exp.detailed_solution || q.detailed_solution;
        q.bizu_solution = exp.bizu_solution || q.bizu_solution;
        if (qbState.answeredResult) {
          qbState.answeredResult.detailed_solution = q.detailed_solution;
          qbState.answeredResult.bizu_solution = q.bizu_solution;
        }
        toast(exp.used_ai ? "Explicação completa gerada pela IA e salva!" : "Explicação do conteúdo atualizada!");
        btn.textContent = exp.used_ai ? "Explicação IA pronta ✓" : "Explicação atualizada ✓";
      } catch (err) {
        toast(err.message, true);
        btn.disabled = false;
        btn.textContent = "Aprofundar explicação com IA";
      }
    })
  );
}

// Side Scratchpad Canvas for Calculations
function initScratchpadCanvas() {
  const canvas = document.getElementById("qb-pad-canvas");
  const wrap = document.getElementById("qb-pad-wrap");
  if (!canvas || !wrap) return;

  const resize = () => {
    const rect = wrap.getBoundingClientRect();
    if (rect.width < 40) return;
    const prev = canvas.width > 0 && canvas.height > 0 ? canvas.toDataURL() : null;
    canvas.width = Math.floor(rect.width);
    canvas.height = Math.max(420, Math.floor(rect.height));
    if (prev) {
      const img = new Image();
      img.onload = () => canvas.getContext("2d").drawImage(img, 0, 0);
      img.src = prev;
    }
  };
  resize();
  if (qbState.padInitialized) return;
  qbState.padInitialized = true;

  const ctx = canvas.getContext("2d");
  const undoStack = [];
  const pushPadSnapshot = () => {
    try {
      undoStack.push(ctx.getImageData(0, 0, canvas.width, canvas.height));
      if (undoStack.length > 35) undoStack.shift();
    } catch {}
  };
  const undoPad = () => {
    if (!undoStack.length) return false;
    const snap = undoStack.pop();
    if (snap) ctx.putImageData(snap, 0, 0);
    return true;
  };
  window._legacyQbPadUndo = undoPad;

  let drawing = false;
  const getPt = (e) => {
    const r = canvas.getBoundingClientRect();
    const cx = e.touches ? e.touches[0].clientX : e.clientX;
    const cy = e.touches ? e.touches[0].clientY : e.clientY;
    return { x: cx - r.left, y: cy - r.top };
  };

  const onDown = (e) => {
    pushPadSnapshot();
    drawing = true;
    const pt = getPt(e);
    ctx.beginPath();
    ctx.moveTo(pt.x, pt.y);
  };
  const onMove = (e) => {
    if (!drawing) return;
    if (e.cancelable) e.preventDefault();
    const pt = getPt(e);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    if (qbState.padTool === "eraser") {
      ctx.globalCompositeOperation = "destination-out";
      ctx.lineWidth = 18;
    } else {
      ctx.globalCompositeOperation = "source-over";
      ctx.strokeStyle = qbState.padColor;
      ctx.lineWidth = 2.4;
    }
    ctx.lineTo(pt.x, pt.y);
    ctx.stroke();
  };
  const onUp = () => {
    drawing = false;
    ctx.globalCompositeOperation = "source-over";
  };

  canvas.addEventListener("mousedown", onDown);
  canvas.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
  canvas.addEventListener("touchstart", onDown, { passive: true });
  canvas.addEventListener("touchmove", onMove, { passive: false });
  window.addEventListener("touchend", onUp);

  document.querySelectorAll("[data-pad-tool]").forEach((btn) =>
    btn.addEventListener("click", () => {
      qbState.padTool = btn.dataset.padTool;
      document.querySelectorAll("[data-pad-tool]").forEach((b) => {
        b.classList.toggle("btn-primary", b === btn);
        b.classList.toggle("btn-ghost", b !== btn);
      });
    })
  );
  document.querySelectorAll("[data-pad-color]").forEach((btn) =>
    btn.addEventListener("click", () => {
      qbState.padColor = btn.dataset.padColor;
      qbState.padTool = "pen";
      document.querySelectorAll("[data-pad-tool]").forEach((b) => {
        b.classList.toggle("btn-primary", b.dataset.padTool === "pen");
        b.classList.toggle("btn-ghost", b.dataset.padTool !== "pen");
      });
      document.querySelectorAll("[data-pad-color]").forEach((b) => b.classList.toggle("selected", b === btn));
    })
  );
  document.getElementById("btn-pad-undo")?.addEventListener("click", () => undoPad());
  document.getElementById("btn-pad-grid")?.addEventListener("click", () => {
    qbState.padGrid = !qbState.padGrid;
    wrap.classList.toggle("grid-on", qbState.padGrid);
  });
  document.getElementById("btn-pad-clear")?.addEventListener("click", () => {
    pushPadSnapshot();
    ctx.clearRect(0, 0, canvas.width, canvas.height);
  });

  // Ctrl+Z / Cmd+Z shortcut when Question Bank scratchpad is visible
  document.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || String(e.key || "").toLowerCase() !== "z") return;
    const tag = (e.target?.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select" || e.target?.isContentEditable) return;
    const rect = canvas.getBoundingClientRect();
    if (rect.width > 20 && rect.height > 20) {
      e.preventDefault();
      undoPad();
    }
  });
}

// Build filter payload shared between Solver, PDF Download, and Print
function buildQbExportPayload(override = {}) {
  const f = qbState.filters;
  const activeTopics = f.topics.filter(Boolean);
  const activeSubs = f.subtopics.filter(Boolean);
  return {
    difficulty: f.difficulty || "",
    exam_category: f.exam_category || "",
    exam_name: f.exam_name || "",
    exam_edition: f.exam_edition || "",
    exam_year: f.exam_year || "",
    subject: f.subject || "",
    topics: activeTopics,
    subtopics: activeSubs,
    status: f.status || "",
    code: f.code || "",
    list_id: override.list_id !== undefined ? override.list_id : f.list_id || "",
    search: f.search || "",
    only_errors: override.only_errors !== undefined ? override.only_errors : Boolean(f.only_errors),
  };
}

function openExportPdfModal(override = {}) {
  if (!state.profile) return;
  const f = qbState.filters;
  const defaultTitle = override.title
    || (f.only_errors
      ? "Caderno de Erros"
      : f.list_id
        ? (qbState.lists.find((l) => String(l.id) === String(f.list_id))?.name || "Lista de Questões")
        : f.subject
          ? `Lista de ${f.subject}${f.exam_name ? ` (${f.exam_name})` : ""}`
          : f.exam_name
            ? `Lista ${f.exam_name}`
            : "Lista do Banco de Questões");
  const defaultQty = Math.min(override.maxCount || 20, 200);

  openModal(
    "Salvar Lista em PDF ou Imprimir",
    `
    <div class="stack gap-md">
      <p class="muted" style="margin:0;font-size:0.85rem;">
        Gere um PDF limpo com a marca d'água <strong>Legacy</strong>, sem nome nem horário, contendo as questões filtradas e folha final de <strong>Gabarito Oficial &amp; Resolução</strong> (sem bizu).
      </p>

      <label>Título da Lista no PDF
        <input type="text" id="exp-pdf-title" class="input" value="${escapeHtml(defaultTitle)}" placeholder="Ex: Lista de Literatura e Filosofia" />
      </label>

      <div class="form-row-2">
        <label>Quantidade de questões (1 a 200)
          <input type="number" id="exp-pdf-qty" class="input" min="1" max="200" value="${defaultQty}" />
        </label>
        <label>Ordem das questões
          <select id="exp-pdf-order" class="input">
            <option value="recent">Mais recentes primeiro</option>
            <option value="random">Aleatória (sorteio das filtradas)</option>
          </select>
        </label>
      </div>

      <div class="row gap-xs wrap">
        ${[10, 15, 20, 30, 45, 90]
          .map((n) => `<button type="button" class="chip chip-sm" data-exp-qty="${n}">${n} questões</button>`)
          .join("")}
      </div>

      <label style="flex-direction:row;align-items:center;gap:8px;color:var(--text);cursor:pointer;">
        <input type="checkbox" id="exp-pdf-answers" checked />
        Incluir folha final com Gabarito Oficial &amp; Resolução detalhada
      </label>

      <div id="exp-pdf-progress-box" class="card" style="display:none;padding:12px 14px;background:rgba(255,255,255,0.03);border:1px solid var(--border-strong);">
        <div class="row between align-center gap-sm" style="margin-bottom:6px;">
          <strong id="exp-pdf-status-text" style="font-size:0.86rem;">Preparando questões filtradas...</strong>
          <span id="exp-pdf-timer" class="badge" style="font-variant-numeric:tabular-nums;">00:00</span>
        </div>
        <div style="height:6px;border-radius:999px;background:rgba(255,255,255,0.08);overflow:hidden;margin-bottom:6px;">
          <div id="exp-pdf-progress-bar" style="height:100%;width:12%;border-radius:999px;background:linear-gradient(90deg,#e4e4e7,#ffffff);transition:width 0.35s ease;"></div>
        </div>
        <div id="exp-pdf-eta-text" class="muted" style="font-size:0.78rem;">Aguarde alguns segundos — mantendo formatação limpa de prova.</div>
      </div>

      <div class="form-actions wrap">
        <button type="button" id="btn-exp-cancel" class="btn btn-ghost">Cancelar</button>
        <button type="button" id="btn-exp-print-browser" class="btn btn-secondary">Imprimir pelo Navegador</button>
        <button type="button" id="btn-exp-download-pdf" class="btn btn-primary">Baixar Arquivo .PDF (Recomendado)</button>
      </div>
    </div>
    `,
    true
  );

  let activeAbortCtrl = null;
  let activeTimerId = null;

  const stopExportProgress = () => {
    if (activeTimerId) {
      clearInterval(activeTimerId);
      activeTimerId = null;
    }
  };

  const startExportProgress = (qty, modeLabel) => {
    stopExportProgress();
    const box = document.getElementById("exp-pdf-progress-box");
    const statusEl = document.getElementById("exp-pdf-status-text");
    const timerEl = document.getElementById("exp-pdf-timer");
    const barEl = document.getElementById("exp-pdf-progress-bar");
    const etaEl = document.getElementById("exp-pdf-eta-text");
    if (box) box.style.display = "block";

    const estLow = Math.max(1, Math.round(qty * 0.04));
    const estHigh = Math.max(2, Math.round(qty * 0.14) + 2);
    if (etaEl) {
      etaEl.textContent = `Estimativa para ${qty} questão(ões): ~${estLow}s a ${estHigh}s • Você pode cancelar a qualquer momento.`;
    }

    const stages = modeLabel === "pdf"
      ? [
          { sec: 0, pct: 18, msg: `Selecionando e higienizando ${qty} questão(ões)...` },
          { sec: 1, pct: 45, msg: "Organizando enunciados, alternativas e cabeçalhos..." },
          { sec: 3, pct: 72, msg: "Renderizando páginas A4 e folha de gabarito oficial..." },
          { sec: 7, pct: 88, msg: "Finalizando arquivo PDF (listas grandes levam alguns segundos)..." },
        ]
      : [
          { sec: 0, pct: 25, msg: `Carregando ${qty} questão(ões) formatadas...` },
          { sec: 1, pct: 68, msg: "Montando caderno de impressão limpo..." },
        ];

    const startedAt = Date.now();
    const updateTick = () => {
      const elapsedSec = Math.floor((Date.now() - startedAt) / 1000);
      const mm = String(Math.floor(elapsedSec / 60)).padStart(2, "0");
      const ss = String(elapsedSec % 60).padStart(2, "0");
      if (timerEl) timerEl.textContent = `${mm}:${ss}`;
      let curStage = stages[0];
      for (const st of stages) {
        if (elapsedSec >= st.sec) curStage = st;
      }
      if (statusEl) statusEl.textContent = curStage.msg;
      if (barEl) {
        const smoothPct = Math.min(94, curStage.pct + Math.min(10, elapsedSec));
        barEl.style.width = `${smoothPct}%`;
      }
    };
    updateTick();
    activeTimerId = setInterval(updateTick, 500);
    return startedAt;
  };

  document.getElementById("btn-exp-cancel")?.addEventListener("click", () => {
    if (activeAbortCtrl) {
      activeAbortCtrl.abort();
      activeAbortCtrl = null;
    }
    stopExportProgress();
    closeModal();
  });

  document.querySelectorAll("[data-exp-qty]").forEach((b) =>
    b.addEventListener("click", () => {
      const inp = document.getElementById("exp-pdf-qty");
      if (inp) inp.value = b.dataset.expQty;
    })
  );

  document.getElementById("btn-exp-download-pdf")?.addEventListener("click", async () => {
    const btn = document.getElementById("btn-exp-download-pdf");
    const printBtn = document.getElementById("btn-exp-print-browser");
    const qty = Math.max(1, Math.min(200, Number(document.getElementById("exp-pdf-qty")?.value) || 20));
    const title = (document.getElementById("exp-pdf-title")?.value || defaultTitle).trim();
    const random_order = document.getElementById("exp-pdf-order")?.value === "random";
    const include_answers = Boolean(document.getElementById("exp-pdf-answers")?.checked);

    btn.disabled = true;
    if (printBtn) printBtn.disabled = true;
    btn.textContent = "Gerando PDF...";
    activeAbortCtrl = new AbortController();
    const startedAt = startExportProgress(qty, "pdf");

    try {
      const body = {
        ...buildQbExportPayload(override),
        quantity: qty,
        random_order,
        include_answers,
        title,
      };
      const resp = await fetch(`/api/profiles/${state.profile.id}/questions/export-pdf`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: activeAbortCtrl.signal,
      });
      if (!resp.ok) {
        let msg = `Erro HTTP ${resp.status}`;
        try {
          const j = await resp.json();
          if (j?.detail) msg = j.detail;
        } catch {}
        throw new Error(msg);
      }
      const statusEl = document.getElementById("exp-pdf-status-text");
      const barEl = document.getElementById("exp-pdf-progress-bar");
      if (statusEl) statusEl.textContent = "Baixando PDF finalizado...";
      if (barEl) barEl.style.width = "100%";

      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const slug = title.replace(/[^a-zA-Z0-9_-]+/g, "_").slice(0, 48) || "lista_questoes";
      a.download = `Legacy_${slug}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      const elapsedSec = ((Date.now() - startedAt) / 1000).toFixed(1).replace(".", ",");
      stopExportProgress();
      activeAbortCtrl = null;
      closeModal();
      toast(`PDF pronto em ${elapsedSec}s (até ${qty} questão(ões))!`);
    } catch (err) {
      stopExportProgress();
      activeAbortCtrl = null;
      if (err?.name !== "AbortError") {
        toast(err.message || "Falha ao gerar PDF.", true);
      } else {
        toast("Geração de PDF cancelada.");
      }
      btn.disabled = false;
      if (printBtn) printBtn.disabled = false;
      btn.textContent = "Baixar Arquivo .PDF";
      const box = document.getElementById("exp-pdf-progress-box");
      if (box) box.style.display = "none";
    }
  });

  document.getElementById("btn-exp-print-browser")?.addEventListener("click", async () => {
    const btn = document.getElementById("btn-exp-print-browser");
    const pdfBtn = document.getElementById("btn-exp-download-pdf");
    const qty = Math.max(1, Math.min(200, Number(document.getElementById("exp-pdf-qty")?.value) || 20));
    const title = (document.getElementById("exp-pdf-title")?.value || defaultTitle).trim();
    const random_order = document.getElementById("exp-pdf-order")?.value === "random";
    const include_answers = Boolean(document.getElementById("exp-pdf-answers")?.checked);

    btn.disabled = true;
    if (pdfBtn) pdfBtn.disabled = true;
    btn.textContent = "Preparando...";
    const startedAt = startExportProgress(qty, "print");
    try {
      const p = buildQbExportPayload(override);
      const qs = new URLSearchParams();
      if (p.difficulty) qs.set("difficulty", p.difficulty);
      if (p.exam_category) qs.set("exam_category", p.exam_category);
      if (p.exam_name) qs.set("exam_name", p.exam_name);
      if (p.exam_edition) qs.set("exam_edition", p.exam_edition);
      if (p.exam_year) qs.set("exam_year", String(p.exam_year));
      if (p.subject) qs.set("subject", p.subject);
      if (p.topics.length) qs.set("topics", p.topics.join("||"));
      if (p.subtopics.length) qs.set("subtopics", p.subtopics.join("||"));
      if (p.status) qs.set("status", p.status);
      if (p.code) qs.set("code", p.code);
      if (p.list_id) qs.set("list_id", String(p.list_id));
      if (p.search) qs.set("search", p.search);
      if (p.only_errors) qs.set("only_errors", "true");
      if (random_order) qs.set("random_order", "true");
      qs.set("limit", String(qty));
      qs.set("offset", "0");

      const data = await api(`/api/profiles/${state.profile.id}/questions?${qs.toString()}`);
      const items = data.items || [];
      stopExportProgress();
      if (!items.length) {
        toast("Nenhuma questão encontrada com os filtros escolhidos.", true);
        btn.disabled = false;
        if (pdfBtn) pdfBtn.disabled = false;
        btn.textContent = "Imprimir pelo Navegador";
        const box = document.getElementById("exp-pdf-progress-box");
        if (box) box.style.display = "none";
        return;
      }
      const elapsedSec = ((Date.now() - startedAt) / 1000).toFixed(1).replace(".", ",");
      closeModal();
      openCleanPrintWindow(title, items, include_answers);
      toast(`Caderno de impressão pronto em ${elapsedSec}s (${items.length} questões).`);
    } catch (err) {
      stopExportProgress();
      toast(err.message, true);
      btn.disabled = false;
      if (pdfBtn) pdfBtn.disabled = false;
      btn.textContent = "Imprimir pelo Navegador";
      const box = document.getElementById("exp-pdf-progress-box");
      if (box) box.style.display = "none";
    }
  });
}

function _isPlaceholderOptionsJs(opts) {
  const vals = Object.values(opts || {}).map((v) => String(v || "").trim()).filter(Boolean);
  if (!vals.length) return true;
  return vals.every((v) => /^alternativa\s+[a-e]\.?$/i.test(v));
}

// Print current filtered list with Legacy Watermark (no author/date, Gabarito + Resolução only)
function openCleanPrintWindow(listTitle, items, includeAnswers = true) {
  if (!items.length) {
    toast("Nenhuma questão carregada para imprimir.", true);
    return;
  }
  const diffLabel = { facil: "Fácil", medio: "Médio", dificil: "Difícil" };
  const origin = window.location.origin;

  const absImgUrl = (u) => {
    const s = String(u || "").trim();
    if (!s) return "";
    if (/^https?:\/\//i.test(s) || s.startsWith("data:")) return s;
    return `${origin}${s.startsWith("/") ? s : `/${s}`}`;
  };

  const renderChoiceStrip = (q) => {
    const opts = q.options || {};
    const isPh = q.options_are_placeholders ?? _isPlaceholderOptionsJs(opts);
    const examUp = String(q.exam_name || "").trim().toUpperCase();
    const fourOptExams = new Set(["AFA", "UNICAMP", "EPCAR", "EEAR", "UECE", "UERJ", "UNB", "UFMG"]);
    const entries = Object.entries(opts).sort((a, b) => a[0].localeCompare(b[0]));
    const letters =
      isPh && fourOptExams.has(examUp)
        ? ["A", "B", "C", "D"]
        : entries.length
          ? entries.map(([l]) => l.toUpperCase())
          : ["A", "B", "C", "D", "E"];
    return `<div class="q-opt-strip"><span class="q-strip-lbl">Marque:</span>${letters.map((l) => `<span class="q-bubble">( &nbsp; ) ${escapeHtml(l)}</span>`).join("")}</div>`;
  };

  const renderOptionsHtml = (q) => {
    const opts = q.options || {};
    const isPh = q.options_are_placeholders ?? _isPlaceholderOptionsJs(opts);
    if (isPh) return renderChoiceStrip(q);
    return Object.entries(opts)
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(
        ([l, t]) =>
          `<div class="q-opt"><span class="q-opt-letter">${escapeHtml(l.toUpperCase())})</span><span class="q-opt-text">${escapeHtml(t)}</span></div>`
      )
      .join("");
  };

  const renderParagraphsHtml = (stmt) =>
    String(stmt || "")
      .split(/\n{2,}/)
      .map((p) => p.trim())
      .filter(Boolean)
      .map((p) => `<p class="q-para">${escapeHtml(p).replace(/\n/g, "<br/>")}</p>`)
      .join("");

  const html = `<!DOCTYPE html>
  <html lang="pt-BR"><head><meta charset="UTF-8" /><title>Legacy — ${escapeHtml(listTitle)}</title>
  <style>
    @page { size: A4; margin: 14mm 14mm 15mm 14mm; }
    * { box-sizing: border-box; }
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif; color: #141418; line-height: 1.46; max-width: 790px; margin: 0 auto; padding: 12px 16px 36px; position: relative; font-size: 13.2px; }
    .print-toolbar {
      position: sticky; top: 0; z-index: 20; display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap;
      background: #141418; color: #f4f4f6; padding: 10px 14px; border-radius: 10px; margin-bottom: 16px;
      box-shadow: 0 6px 20px rgba(0,0,0,0.16);
    }
    .print-toolbar button {
      border: 1px solid rgba(255,255,255,0.22); background: #ffffff; color: #111115; font-weight: 700;
      padding: 7px 14px; border-radius: 8px; cursor: pointer; font-size: 12.5px;
    }
    .print-toolbar button.ghost { background: transparent; color: #e4e4e7; }
    .print-img-status { font-size: 12px; color: #d4d4d8; }
    @media print {
      body { max-width: none; padding: 0; }
      .print-toolbar { display: none !important; }
    }
    .watermark {
      position: fixed; top: 48%; left: 50%; transform: translate(-50%, -50%) rotate(-32deg);
      font-size: 28px; font-weight: 800; color: rgba(24, 24, 27, 0.045);
      pointer-events: none; white-space: nowrap; z-index: 0; letter-spacing: 3px;
    }
    .header { border-bottom: 1.6px solid #18181b; padding-bottom: 8px; margin-bottom: 16px; display:flex; justify-content:space-between; align-items:center; gap: 14px; position: relative; z-index: 1; }
    .header-brand { display: flex; align-items: center; gap: 10px; min-width: 0; }
    .brand-mark { width: 30px; height: 30px; border-radius: 6px; object-fit: cover; flex-shrink: 0; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    .brand-eyebrow { font-size: 8.5px; font-weight: 700; letter-spacing: 0.14em; color: #71717a; text-transform: uppercase; margin-bottom: 1px; }
    .header-title { margin: 0; font-size: 16.5px; font-weight: 700; color: #111115; line-height: 1.2; }
    .header-count { font-size: 11.5px; color: #52525b; white-space: nowrap; font-weight: 600; }
    .q-block { margin-bottom: 16px; padding-bottom: 13px; border-bottom: 1px solid #e4e5ec; position: relative; z-index: 1; }
    .q-block:last-child { border-bottom: none; }
    .q-head {
      background: #f4f5f8; border: 1px solid #e2e4ec; border-left: 3.5px solid #1e2028;
      border-radius: 4px; padding: 5px 9px; margin-bottom: 8px;
      display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap;
      break-after: avoid; page-break-after: avoid;
      -webkit-print-color-adjust: exact; print-color-adjust: exact;
    }
    .q-meta { font-size: 11.5px; font-weight: 700; color: #18181b; }
    .q-code { font-size: 10px; color: #71717a; font-family: ui-monospace, monospace; }
    .q-stmt { margin-bottom: 8px; font-size: 13px; color: #18181b; }
    .q-para { margin: 0 0 6px 0; }
    .q-para:last-child { margin-bottom: 0; }
    .q-img { max-width: 100%; max-height: 430px; width: auto; object-fit: contain; margin: 8px auto; display: block; border: 1px solid #e4e5ec; border-radius: 6px; padding: 4px; background: #fff; break-inside: avoid; page-break-inside: avoid; }
    .q-img-full { max-width: 100%; max-height: 540px; width: auto; object-fit: contain; margin: 4px auto 8px; display: block; border: 1px solid #e4e5ec; border-radius: 6px; padding: 4px; background: #fff; break-inside: avoid; page-break-inside: avoid; }
    .q-opt { display: flex; align-items: flex-start; gap: 7px; margin: 4px 0; font-size: 12.8px; }
    .q-opt-letter { font-weight: 700; min-width: 22px; color: #18181b; flex-shrink: 0; }
    .q-opt-text { flex: 1; }
    .q-opt-strip { display: flex; flex-wrap: wrap; align-items: center; gap: 16px; margin-top: 6px; font-size: 12.2px; font-weight: 700; color: #3f3f46; }
    .q-strip-lbl { font-weight: 600; color: #71717a; margin-right: 4px; }
    .gab-section { page-break-before: always; margin-top: 18px; position: relative; z-index: 1; }
    .gab-header { display: flex; align-items: center; gap: 9px; margin-bottom: 12px; border-bottom: 1.4px solid #18181b; padding-bottom: 6px; }
    .gab-mark { width: 22px; height: 22px; border-radius: 5px; object-fit: cover; flex-shrink: 0; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    .gab-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; margin-bottom: 14px; }
    .gab-item { background: #f6f7fa; border: 1px solid #d4d6e0; padding: 5px; border-radius: 5px; font-size: 12px; text-align:center; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    .res-item { break-inside: avoid; page-break-inside: avoid; border: 1px solid #e2e2e8; border-left: 3px solid #27272a; border-radius: 5px; padding: 8px 10px; margin-bottom: 8px; font-size: 12.2px; }
    .res-item strong { color: #18181b; }
  </style></head><body>
    <div class="print-toolbar">
      <div>
        <div style="font-size:13px;"><strong>Legacy</strong> • ${escapeHtml(listTitle)} (${items.length} questões)</div>
        <div id="print-img-status" class="print-img-status">Carregando imagens oficiais...</div>
      </div>
      <div style="display:flex;gap:8px;">
        <button type="button" onclick="window.print()">Imprimir / Salvar PDF</button>
        <button type="button" class="ghost" onclick="window.close()">Fechar</button>
      </div>
    </div>
    <div class="watermark">LEGACY • BANCO DE QUESTÕES</div>
    <div class="header">
      <div class="header-brand">
        <img class="brand-mark" src="${escapeHtml(origin)}/static/img/logo-legacy.png" alt="Legacy" />
        <div>
          <div class="brand-eyebrow">Legacy</div>
          <h2 class="header-title">${escapeHtml(listTitle)}</h2>
        </div>
      </div>
      <span class="header-count">${items.length} questão(ões)</span>
    </div>
    ${items
      .map((q, i) => {
        const ed = (q.exam_edition_display !== undefined ? q.exam_edition_display : q.exam_edition) || "";
        const fullImg = absImgUrl(q.image_url);
        const useImageOnly = Boolean(q.prefer_image_render && fullImg);
        return `
        <div class="q-block">
          <div class="q-head">
            <span class="q-meta">QUESTÃO ${String(i + 1).padStart(2, "0")} • ${escapeHtml(q.exam_name)} (${q.exam_year})${ed ? ` • ${escapeHtml(ed)}` : ""} • ${escapeHtml(q.subject)} • ${diffLabel[q.difficulty] || q.difficulty}</span>
            <span class="q-code">Cód. ${escapeHtml(q.code || q.id)}</span>
          </div>
          ${
            useImageOnly
              ? `<img class="q-img-full js-q-img" src="${escapeHtml(fullImg)}" alt="Questão ${i + 1}" onerror="this.remove();" />
                 ${renderChoiceStrip(q)}`
              : `<div class="q-stmt">${renderParagraphsHtml(q.statement)}</div>
                 ${q.image_svg ? `<div class="q-img">${q.image_svg}</div>` : fullImg ? `<img class="q-img js-q-img" src="${escapeHtml(fullImg)}" alt="Figura da questão ${i + 1}" onerror="this.remove();" />` : ""}
                 ${renderOptionsHtml(q)}`
          }
        </div>`;
      })
      .join("")}
    ${
      includeAnswers
        ? `
        <div class="gab-section">
          <div class="gab-header">
            <img class="gab-mark" src="${escapeHtml(origin)}/static/img/logo-legacy.png" alt="Legacy" />
            <h3 style="margin:0;font-size:15px;">Gabarito Oficial &amp; Resolução</h3>
          </div>
          <div class="gab-grid">
            ${items.map((q, i) => `<div class="gab-item"><strong>Q${String(i + 1).padStart(2, "0")}</strong>: ${escapeHtml(q.correct_option)}</div>`).join("")}
          </div>
          <div class="res-list">
            ${items
              .map(
                (q, i) => `
                <div class="res-item">
                  <strong>Questão ${String(i + 1).padStart(2, "0")} — Gabarito: ${escapeHtml(q.correct_option)} • ${escapeHtml(q.exam_name)} (${q.exam_year})</strong>
                  <div style="margin-top:3px;white-space:pre-wrap;">${escapeHtml(q.detailed_solution || `Gabarito oficial: alternativa ${q.correct_option}.`)}</div>
                </div>`
              )
              .join("")}
          </div>
        </div>`
        : ""
    }
    <script>
      (function() {
        const imgs = Array.from(document.querySelectorAll("img"));
        const statusEl = document.getElementById("print-img-status");
        if (!imgs.length) {
          if (statusEl) statusEl.textContent = "Pronto para imprimir.";
          setTimeout(() => window.print(), 200);
          return;
        }
        let done = 0;
        const total = imgs.length;
        let printed = false;
        const finish = () => {
          if (printed) return;
          printed = true;
          if (statusEl) statusEl.textContent = "Tudo carregado — pronto para imprimir! (Dica: desmarque 'Cabeçalhos e rodapés' na janela de impressão para remover data/URL)";
          setTimeout(() => window.print(), 260);
        };
        const tick = () => {
          done += 1;
          if (statusEl) statusEl.textContent = "Carregando imagens oficiais (" + done + "/" + total + ")...";
          if (done >= total) finish();
        };
        imgs.forEach((im) => {
          if (im.complete) tick();
          else {
            im.addEventListener("load", tick, { once: true });
            im.addEventListener("error", tick, { once: true });
          }
        });
        setTimeout(finish, 14000);
      })();
    </script>
  </body></html>`;

  const w = window.open("", "_blank", "width=960,height=760");
  if (!w) {
    toast("Permita pop-ups no navegador para abrir a tela de impressão.", true);
    return;
  }
  w.document.open();
  w.document.write(html);
  w.document.close();
}

function printCurrentQuestionList() {
  openExportPdfModal({ maxCount: Math.min(qbState.total || qbState.items.length || 20, 200) });
}

function showCreateListModal() {
  const curIds = qbState.items.map((q) => q.id);
  openModal(
    "+ Criar Lista de Questões",
    `
    <form id="form-qb-list" class="form-grid">
      <label>Nome da Lista
        <input type="text" id="qbl-name" class="input" required placeholder="Ex: Revisão Cinemática, Lista AFA/ITA, Caderno FUVEST..." />
      </label>
      <label>Descrição (opcional)
        <input type="text" id="qbl-desc" class="input" placeholder="Ex: Questões selecionadas para treino semanal" />
      </label>
      <label style="flex-direction:row;align-items:center;gap:8px;color:var(--text);">
        <input type="checkbox" id="qbl-include-current" ${curIds.length ? "checked" : ""} />
        Incluir as <strong>${curIds.length}</strong> questão(ões) filtradas atualmente nesta lista
      </label>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">Criar Lista</button>
      </div>
    </form>
    `
  );
  document.getElementById("form-qb-list").addEventListener("submit", async (e) => {
    e.preventDefault();
    const inc = Boolean(document.getElementById("qbl-include-current")?.checked);
    await api(`/api/profiles/${state.profile.id}/question-lists`, {
      method: "POST",
      body: {
        name: document.getElementById("qbl-name").value.trim(),
        description: document.getElementById("qbl-desc").value.trim(),
        question_ids: inc ? curIds : [],
      },
    });
    closeModal();
    toast("Lista de questões criada!");
    await loadQuestionsView(true);
  });
}

function showImportArchiveModal() {
  openModal(
    "Importar Acervo Oficial de Provas",
    `
    <div class="stack gap-md">
      <div class="card" style="border-left:4px solid var(--primary);">
        <strong style="display:block;margin-bottom:6px;">1. Acervo Completo Brasileiro Embutido no Projeto (30.800+ Questões • 40 Bancas)</strong>
        <p class="muted" style="font-size:0.82rem;margin:0 0 10px;">Carrega diretamente de <code>assets/acervo_questoes_oficial.parquet</code> (100% offline) mais de 30.800 questões oficiais reais — incluindo 4.100+ do ENEM (1998–2025), FUVEST, UNICAMP, UERJ, UFRGS, UnB, PAS, UPE, ITA, IME, AFA, EsPCEx, EFOMM, EPCAR, Escola Naval e mais.</p>
        <button type="button" id="btn-imp-full-archive" class="btn btn-primary btn-sm">Carregar / Reindexar Acervo Embutido (30.800+)</button>
      </div>

      <div class="card">
        <strong style="display:block;margin-bottom:6px;">2. Complementar ENEM por Ano (API Pública com Imagens)</strong>
        <p class="muted" style="font-size:0.82rem;margin:0 0 10px;">Importa questões do ENEM com imagens hospedadas por edição.</p>
        <form id="form-imp-enem" class="row gap-xs wrap align-center">
          <select id="imp-enem-year" class="input input-sm" style="width:110px;">
            ${[2023, 2022, 2021, 2020, 2019, 2018, 2017, 2016, 2015].map((y) => `<option value="${y}">ENEM ${y}</option>`).join("")}
          </select>
          <select id="imp-enem-limit" class="input input-sm" style="width:140px;">
            <option value="45">45 questões</option>
            <option value="90" selected>90 questões</option>
          </select>
          <button type="submit" id="btn-imp-enem-go" class="btn btn-secondary btn-sm">Importar ENEM</button>
        </form>
      </div>

      <div class="card">
        <strong style="display:block;margin-bottom:6px;">3. Importar PDF de Prova (ENEM PPL / Libras / Vestibulares / Militares)</strong>
        <p class="muted" style="font-size:0.82rem;margin:0 0 10px;">Extrai automaticamente questões de provas em PDF do seu PC (ENEM PPL 2ª Aplicação, ENEM Libras, FUVEST, UNICAMP, UECE, ITA, IME, AFA, EsPCEx...).</p>
        <form id="form-imp-pdf" class="form-grid">
          <input type="text" id="imp-pdf-path" class="input input-sm" required placeholder="/caminho/para/prova_enem_ppl_2024.pdf" />
          <div class="form-row-2">
            <input type="text" id="imp-pdf-exam" class="input input-sm" required placeholder="Nome da prova (ex: ENEM, EsPCEx, FUVEST)" />
            <input type="number" id="imp-pdf-year" class="input input-sm" value="2024" min="1990" max="2030" />
          </div>
          <div class="form-row-2">
            <select id="imp-pdf-diff" class="input input-sm">
              <option value="facil">Fácil</option>
              <option value="medio" selected>Médio</option>
              <option value="dificil">Difícil</option>
            </select>
            <input type="text" id="imp-pdf-subj" class="input input-sm" value="Física" placeholder="Matéria (ex: Física, Matemática)" />
          </div>
          <button type="submit" id="btn-imp-pdf-go" class="btn btn-secondary btn-sm">Extrair Questões do PDF</button>
        </form>
      </div>
    </div>
    `,
    true
  );

  document.getElementById("btn-imp-full-archive")?.addEventListener("click", async () => {
    const btn = document.getElementById("btn-imp-full-archive");
    btn.disabled = true;
    btn.textContent = "Baixando e indexando (pode levar ~1 min)...";
    try {
      const res = await api(`/api/profiles/${state.profile.id}/questions/import-official-archive?target_count=34000`, {
        method: "POST",
      });
      closeModal();
      toast(`Acervo pronto! ${Number(res.inserted || 0).toLocaleString("pt-BR")} novas questões indexadas (total: ${Number(res.facets?.total || 0).toLocaleString("pt-BR")}).`);
      await loadQuestionsView(false);
    } catch (err) {
      toast(err.message, true);
      btn.disabled = false;
      btn.textContent = "Baixar & Indexar Acervo Completo (30.000+)";
    }
  });

  document.getElementById("form-imp-enem")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("btn-imp-enem-go");
    btn.disabled = true;
    btn.textContent = "Importando...";
    try {
      const res = await api(`/api/profiles/${state.profile.id}/questions/import-enem`, {
        method: "POST",
        body: {
          year: Number(document.getElementById("imp-enem-year").value),
          limit: Number(document.getElementById("imp-enem-limit").value),
        },
      });
      closeModal();
      toast(`${res.inserted} questão(ões) oficiais do ENEM ${res.year} importadas!`);
      await loadQuestionsView();
    } catch (err) {
      toast(err.message, true);
      btn.disabled = false;
      btn.textContent = "Importar ENEM";
    }
  });

  document.getElementById("form-imp-pdf")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const diff = document.getElementById("imp-pdf-diff").value;
    const cat = diff === "facil" ? "enem" : diff === "dificil" ? "militar" : "vestibular";
    try {
      const res = await api(`/api/profiles/${state.profile.id}/questions/import-pdf`, {
        method: "POST",
        body: {
          pdf_path: document.getElementById("imp-pdf-path").value.trim(),
          exam_name: document.getElementById("imp-pdf-exam").value.trim(),
          exam_year: Number(document.getElementById("imp-pdf-year").value) || 2024,
          exam_category: cat,
          difficulty: diff,
          subject: document.getElementById("imp-pdf-subj").value.trim() || "Geral",
        },
      });
      closeModal();
      toast(`${res.inserted} questão(ões) extraídas do PDF!`);
      await loadQuestionsView();
    } catch (err) {
      toast(err.message, true);
    }
  });
}

function showCreateQuestionModal() {
  openModal(
    "+ Adicionar Questão ao Banco",
    `
    <form id="form-qb-new" class="form-grid">
      <div class="form-row-2">
        <label>Prova / Banca
          <input type="text" id="qbn-exam" class="input input-sm" required placeholder="Ex: ENEM, FUVEST, ITA, EEAR" value="FUVEST" />
        </label>
        <label>Ano
          <input type="number" id="qbn-year" class="input input-sm" required value="2024" min="1990" max="2030" />
        </label>
      </div>
      <div class="form-row-2">
        <label>Nível de Dificuldade
          <select id="qbn-diff" class="input input-sm">
            <option value="facil">Fácil (ENEM)</option>
            <option value="medio" selected>Médio (Vestibular)</option>
            <option value="dificil">Difícil (Militar)</option>
          </select>
        </label>
        <label>Matéria
          <input type="text" id="qbn-subj" class="input input-sm" required placeholder="Ex: Física, Matemática, Química..." />
        </label>
      </div>
      <label>Assunto / Tópico
        <input type="text" id="qbn-topic" class="input input-sm" placeholder="Ex: Mecânica — Cinemática" />
      </label>
      <label>Enunciado
        <textarea id="qbn-stmt" class="input input-sm" rows="3" required></textarea>
      </label>
      <div class="form-row-2">
        <input type="text" id="qbn-a" class="input input-sm" required placeholder="Alternativa A" />
        <input type="text" id="qbn-b" class="input input-sm" required placeholder="Alternativa B" />
        <input type="text" id="qbn-c" class="input input-sm" required placeholder="Alternativa C" />
        <input type="text" id="qbn-d" class="input input-sm" required placeholder="Alternativa D" />
        <input type="text" id="qbn-e" class="input input-sm" placeholder="Alternativa E (opcional)" />
        <select id="qbn-ans" class="input input-sm">
          <option value="A">Gabarito: A</option><option value="B">Gabarito: B</option><option value="C">Gabarito: C</option><option value="D">Gabarito: D</option><option value="E">Gabarito: E</option>
        </select>
      </div>
      <label>Resolução com Bizu (curta e direta)
        <textarea id="qbn-bizu" class="input input-sm" rows="2" placeholder="Atalho/fórmula rápida para resolver em segundos..."></textarea>
      </label>
      <label>Resolução Detalhada (passo a passo)
        <textarea id="qbn-detail" class="input input-sm" rows="3" placeholder="Explicação completa passo a passo..."></textarea>
      </label>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">Salvar Questão</button>
      </div>
    </form>
    `,
    true
  );

  document.getElementById("form-qb-new").addEventListener("submit", async (e) => {
    e.preventDefault();
    const diff = document.getElementById("qbn-diff").value;
    const cat = diff === "facil" ? "enem" : diff === "dificil" ? "militar" : "vestibular";
    const opts = {
      A: document.getElementById("qbn-a").value.trim(),
      B: document.getElementById("qbn-b").value.trim(),
      C: document.getElementById("qbn-c").value.trim(),
      D: document.getElementById("qbn-d").value.trim(),
    };
    const eVal = document.getElementById("qbn-e").value.trim();
    if (eVal) opts.E = eVal;

    await api(`/api/profiles/${state.profile.id}/questions`, {
      method: "POST",
      body: {
        exam_name: document.getElementById("qbn-exam").value.trim(),
        exam_year: Number(document.getElementById("qbn-year").value) || 2024,
        exam_category: cat,
        difficulty: diff,
        subject: document.getElementById("qbn-subj").value.trim(),
        topic: document.getElementById("qbn-topic").value.trim(),
        statement: document.getElementById("qbn-stmt").value.trim(),
        options: opts,
        correct_option: document.getElementById("qbn-ans").value,
        bizu_solution: document.getElementById("qbn-bizu").value.trim(),
        detailed_solution: document.getElementById("qbn-detail").value.trim(),
      },
    });
    closeModal();
    toast("Questão salva no Banco de Questões!");
    await loadQuestionsView();
  });
}

// ===========================================================================
// 3. Prática ao Final da Aula (5 Questões: 2 Fáceis + 2 Médias + 1 Difícil)
// ===========================================================================

function resetLessonPracticePanel(lesson) {
  const container = document.getElementById("player-practice-container");
  const sub = document.getElementById("player-practice-sub");
  if (!container) return;
  if (sub) {
    sub.textContent = `Tema detectado: "${lesson?.title || "Aula"}" • 2 Fáceis (ENEM) + 2 Médias (Vestibular) + 1 Difícil (Militar)`;
  }
  container.innerHTML = `<p class="muted" style="margin:0;font-size:0.84rem;">Ao terminar a aula, clique em <strong>Carregar 5 Questões da Aula</strong> para fixar o tema com gabarito, bizu e resolução detalhada.</p>`;
}

async function loadLessonPractice5Pack(lessonId) {
  if (!state.profile || !lessonId) return;
  const container = document.getElementById("player-practice-container");
  const btn = document.getElementById("btn-player-load-5pack");
  if (!container) return;
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Selecionando 5 questões...";
  }
  try {
    const data = await api(`/api/profiles/${state.profile.id}/lessons/${lessonId}/practice-questions`);
    const qs = data.questions || [];
    const sub = document.getElementById("player-practice-sub");
    if (sub) {
      sub.textContent = `Matéria: ${data.detected_subject} • ${data.distribution.facil} Fácil • ${data.distribution.medio} Média • ${data.distribution.dificil} Difícil`;
    }
    const diffBadge = {
      facil: `<span class="badge badge-success">Fácil (ENEM)</span>`,
      medio: `<span class="badge badge-warning">Médio (Vestibular)</span>`,
      dificil: `<span class="badge badge-danger">Difícil (Militar)</span>`,
    };
    container.innerHTML = qs
      .map(
        (q, i) => `
        <div class="lesson-q-card" data-lq-id="${q.id}">
          <div class="row space-between align-center wrap gap-xs" style="margin-bottom:8px;">
            <div class="row gap-xs align-center wrap">
              <strong>Questão ${i + 1} de ${qs.length}</strong>
              <span class="badge">${escapeHtml(q.exam_name)} (${q.exam_year})</span>
              ${diffBadge[q.difficulty] || ""}
            </div>
            <span class="muted" style="font-size:0.76rem;">Cód. ${escapeHtml(q.code || q.id)}</span>
          </div>
          <div style="font-size:0.92rem;line-height:1.5;margin-bottom:10px;white-space:pre-wrap;">${escapeHtml(q.statement)}</div>
          ${q.image_svg ? `<div class="qb-svg-frame" style="max-width:440px;margin:8px 0 12px;">${q.image_svg}</div>` : ""}
          <div class="stack gap-xs lq-opts">
            ${Object.entries(q.options || {})
              .sort((a, b) => a[0].localeCompare(b[0]))
              .map(
                ([letter, text]) => `
                <button type="button" class="lq-opt-btn" data-lq-pick="${letter}">
                  <strong>${letter.toLowerCase()})</strong> <span>${escapeHtml(text)}</span>
                </button>`
              )
              .join("")}
          </div>
          <div class="lq-feedback" id="lq-fb-${q.id}"></div>
        </div>`
      )
      .join("");

    container.querySelectorAll(".lesson-q-card").forEach((card) => {
      const qid = Number(card.dataset.lqId);
      const qObj = qs.find((x) => x.id === qid);
      card.querySelectorAll("[data-lq-pick]").forEach((optBtn) => {
        optBtn.addEventListener("click", async () => {
          const chosen = optBtn.dataset.lqPick;
          const res = await api(`/api/profiles/${state.profile.id}/questions/${qid}/attempt`, {
            method: "POST",
            body: { selected_option: chosen, elapsed_seconds: 30 },
          });
          if (res.xp_summary) renderXpSidebar(res.xp_summary);
          card.querySelectorAll("[data-lq-pick]").forEach((b) => {
            b.classList.remove("opt-correct", "opt-wrong");
            if (b.dataset.lqPick === res.correct_option) b.classList.add("opt-correct");
            else if (b.dataset.lqPick === chosen && !res.is_correct) b.classList.add("opt-wrong");
          });
          const fb = document.getElementById(`lq-fb-${qid}`);
          fb.innerHTML = renderQuestionSolutionHtml(qObj, res, `lp-${qid}`);
          fb.querySelectorAll("[data-toggle-detail]").forEach((tb) =>
            tb.addEventListener("click", () => {
              const box = document.getElementById(`detail-box-${tb.dataset.toggleDetail}`);
              if (box) {
                const hid = box.classList.toggle("hidden");
                tb.textContent = hid ? "Resolução detalhada da questão ▾" : "Ocultar resolução detalhada ▴";
              }
            })
          );
          toast(res.is_correct ? `Acertou! +${res.xp_gained} XP!` : `Gabarito: ${res.correct_option} (+${res.xp_gained} XP). Enviada ao Caderno de Erros.`);
        });
      });
    });
  } catch (err) {
    toast(err.message, true);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Atualizar 5 Questões";
    }
  }
}

// ===========================================================================
// 4. Metas, Hábitos Semanais & Humor × Hábitos
// ===========================================================================

const metasState = {
  weekStart: null,
  data: null,
};

const MOOD_OPTIONS = [
  { score: 5, label: "Ótimo", color: "#10b981", svg: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><path d="M8 14s1.5 3 4 3 4-3 4-3"/><line x1="9" y1="9" x2="9.01" y2="9"/><line x1="15" y1="9" x2="15.01" y2="9"/></svg>` },
  { score: 4, label: "Bem", color: "#38bdf8", svg: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><path d="M8 14s1.5 2 4 2 4-2 4-2"/><line x1="9" y1="9" x2="9.01" y2="9"/><line x1="15" y1="9" x2="15.01" y2="9"/></svg>` },
  { score: 3, label: "Neutro", color: "#eab308", svg: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="9" y1="15" x2="15" y2="15"/><line x1="9" y1="9" x2="9.01" y2="9"/><line x1="15" y1="9" x2="15.01" y2="9"/></svg>` },
  { score: 2, label: "Cansado", color: "#f97316", svg: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><path d="M16 16s-1.5-2-4-2-4 2-4 2"/><line x1="9" y1="9" x2="9.01" y2="9"/><line x1="15" y1="9" x2="15.01" y2="9"/></svg>` },
  { score: 1, label: "Estressado", color: "#ef4444", svg: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><path d="M16 17s-1.5-3-4-3-4 3-4 3"/><path d="m8 8 2 2"/><path d="m16 8-2 2"/></svg>` },
];

function formatWeekHeading(iso) {
  if (!iso) return "Semana atual";
  const [y, m, d] = iso.split("-").map(Number);
  const months = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"];
  return `Semana de ${d} ${months[(m || 1) - 1]}`;
}

function shiftISODate(iso, deltaDays) {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(y, m - 1, d + deltaDays);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
}

async function loadMetasView(weekStartOverride = null) {
  if (!state.profile) return;
  if (weekStartOverride !== null) metasState.weekStart = weekStartOverride;
  const qs = metasState.weekStart ? `?week_start=${encodeURIComponent(metasState.weekStart)}` : "";
  const data = await api(`/api/profiles/${state.profile.id}/metas${qs}`);
  metasState.data = data;
  metasState.weekStart = data.week_start;
  if (data.xp) renderXpSidebar(data.xp);

  const wkLabel = formatWeekHeading(data.week_start);
  document.getElementById("metas-week-label").textContent = wkLabel;
  document.getElementById("metas-chart-sub").textContent = wkLabel;

  renderMetasChart(data.chart || []);
  renderMetasHabitsTable(data);
  renderMetasMoodRow(data.chart || []);
  renderMetasSidebar(data);
}

function renderMetasChart(series) {
  const wrap = document.getElementById("metas-chart-wrap");
  if (!wrap) return;
  const hasAny = series.some((s) => s.habits_done > 0 || s.mood_score !== null);
  if (!hasAny) {
    wrap.innerHTML = `<p class="muted" style="text-align:center;padding:28px 0;margin:0;">Marque seus hábitos abaixo e registre seu humor do dia para visualizar o gráfico Humor × Hábitos.</p>`;
    return;
  }

  const W = 560;
  const H = 155;
  const padL = 34;
  const padR = 24;
  const padT = 16;
  const padB = 28;
  const stepX = (W - padL - padR) / 6;

  const habitPts = series.map((s, i) => {
    const x = padL + i * stepX;
    const y = padT + ((100 - s.habit_pct) / 100) * (H - padT - padB);
    return { x, y, pct: s.habit_pct, label: s.label };
  });
  const habitLine = habitPts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");

  const moodPts = series
    .map((s, i) => {
      if (!s.mood_score) return null;
      const x = padL + i * stepX;
      const y = padT + ((5 - s.mood_score) / 4) * (H - padT - padB);
      return { x, y, score: s.mood_score };
    })
    .filter(Boolean);
  const moodLine = moodPts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");

  wrap.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:155px;display:block;">
      <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" stroke="currentColor" opacity="0.2" />
      <line x1="${padL}" y1="${padT}" x2="${W - padR}" y2="${padT}" stroke="currentColor" opacity="0.1" stroke-dasharray="3 3" />
      <polyline fill="none" stroke="#10b981" stroke-width="2.6" points="${habitLine}" />
      ${moodPts.length >= 2 ? `<polyline fill="none" stroke="#f59e0b" stroke-width="2.4" stroke-dasharray="5 3" points="${moodLine}" />` : ""}
      ${habitPts
        .map(
          (p) => `
          <circle cx="${p.x}" cy="${p.y}" r="4.2" fill="#10b981"><title>${p.label}: ${p.pct}% hábitos</title></circle>
          <text x="${p.x}" y="${H - 8}" text-anchor="middle" font-size="11" fill="currentColor" opacity="0.72">${p.label}</text>`
        )
        .join("")}
      ${moodPts.map((p) => `<circle cx="${p.x}" cy="${p.y}" r="4.5" fill="#f59e0b"><title>Humor: ${p.score}/5</title></circle>`).join("")}
    </svg>
  `;
}

function renderMetasHabitsTable(data) {
  const el = document.getElementById("metas-habits-table");
  if (!el) return;
  const days = data.days || [];
  const habits = data.habits || [];
  const groups = [
    { key: "bem_estar", label: "BEM-ESTAR" },
    { key: "estudo", label: "ESTUDO" },
  ];

  const headerCols = days
    .map(
      (d) => `
      <div class="habit-day-head ${d.is_today ? "today" : ""}">
        <span>${d.weekday}</span>
        <strong>${d.day_num}</strong>
      </div>`
    )
    .join("");

  let html = `
    <div class="habit-grid-row habit-grid-header">
      <div>Hábito</div>
      ${headerCols}
      <div style="text-align:center;">Meta</div>
    </div>
  `;

  groups.forEach((g) => {
    const items = habits.filter((h) => h.category === g.key);
    if (!items.length) return;
    html += `<div class="habit-cat-divider">${g.label}</div>`;
    items.forEach((h) => {
      const pct = Math.min(100, Math.round((h.completed_count / Math.max(1, h.weekly_target)) * 100));
      html += `
        <div class="habit-grid-row">
          <div class="row space-between align-center gap-xs">
            <span class="habit-title-txt">${escapeHtml(h.title)}</span>
            <button type="button" class="btn btn-xs btn-ghost habit-del-btn" data-del-habit="${h.id}" title="Remover hábito">×</button>
          </div>
          ${days
            .map((d) => {
              const checked = Boolean(h.days && h.days[d.date]);
              return `
                <div class="habit-cell">
                  <button type="button" class="habit-check-box ${checked ? "checked" : ""}" data-habit-id="${h.id}" data-habit-date="${d.date}" data-habit-checked="${checked ? "1" : "0"}">
                    ${checked ? "✓" : ""}
                  </button>
                </div>`;
            })
            .join("")}
          <div class="habit-cell">
            <span class="habit-ring" style="--ring-pct:${pct}%;">${h.completed_count}/${h.weekly_target}</span>
          </div>
        </div>
      `;
    });
  });

  el.innerHTML = html;

  el.querySelectorAll("[data-habit-id]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const hid = Number(btn.dataset.habitId);
      const dt = btn.dataset.habitDate;
      const next = btn.dataset.habitChecked !== "1";
      const res = await api(`/api/profiles/${state.profile.id}/habits/${hid}/toggle`, {
        method: "POST",
        body: { log_date: dt, completed: next },
      });
      if (res.xp) renderXpSidebar(res.xp);
      if (next) toast("Hábito marcado! +15 XP");
      await loadMetasView();
    })
  );

  el.querySelectorAll("[data-del-habit]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      if (!confirm("Remover este hábito?")) return;
      await api(`/api/profiles/${state.profile.id}/habits/${btn.dataset.delHabit}`, { method: "DELETE" });
      await loadMetasView();
    })
  );
}

function renderMetasMoodRow(series) {
  const row = document.getElementById("metas-mood-row");
  if (!row) return;
  row.innerHTML = series
    .map((s) => {
      const chosen = MOOD_OPTIONS.find((m) => m.score === s.mood_score);
      return `
        <button type="button" class="mood-day-btn ${s.is_today ? "today" : ""}" data-mood-date="${s.date}" style="${chosen ? `border-color:${chosen.color};color:${chosen.color};` : ""}">
          <span class="muted" style="font-size:0.74rem;">${s.label}</span>
          <strong style="font-size:0.78rem;">${s.day_num}</strong>
          <div style="margin-top:4px;">${chosen ? chosen.svg : MOOD_OPTIONS[2].svg}</div>
          <small style="font-size:0.7rem;">${chosen ? chosen.label : "Registrar"}</small>
        </button>
      `;
    })
    .join("");

  row.querySelectorAll("[data-mood-date]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const dt = btn.dataset.moodDate;
      openModal(
        `Como você se sentiu em ${formatDateBR(dt)}?`,
        `
        <div class="mood-picker-grid">
          ${MOOD_OPTIONS.map(
            (m) => `
            <button type="button" class="mood-pick-card" data-pick-mood="${m.score}" style="border-color:${m.color}55;color:${m.color};">
              ${m.svg}
              <strong>${m.label}</strong>
            </button>`
          ).join("")}
        </div>
        `
      );
      document.querySelectorAll("[data-pick-mood]").forEach((mb) =>
        mb.addEventListener("click", async () => {
          const score = Number(mb.dataset.pickMood);
          const opt = MOOD_OPTIONS.find((x) => x.score === score);
          await api(`/api/profiles/${state.profile.id}/mood`, {
            method: "POST",
            body: { log_date: dt, mood_score: score, mood_label: opt?.label || "" },
          });
          closeModal();
          toast(`Humor registrado: ${opt?.label}`);
          await loadMetasView();
        })
      );
    })
  );
}

function renderMetasSidebar(data) {
  const xpCard = document.getElementById("metas-xp-summary-card");
  const xp = data.xp || {};
  const medal = xp.current_medal || { name: "Bronze I", tier: "bronze", color: "#cd7f32" };
  if (xpCard) {
    xpCard.innerHTML = `
      <div class="row space-between align-center">
        <span class="medal-pill ${escapeHtml(medal.tier)}">${escapeHtml(medal.name)}</span>
        <strong>${xp.total_xp || 0} XP</strong>
      </div>
      <div class="progress-bar" style="height:7px;margin:10px 0 6px;">
        <div class="progress-fill" style="width:${xp.progress_pct || 0}%;"></div>
      </div>
      <small class="muted">${xp.next_medal ? `Faltam ${xp.xp_to_next} XP para ${escapeHtml(xp.next_medal.name)}` : "Nível máximo!"} • Sequência: ${xp.streak_days || 0} dia(s)</small>
    `;
  }

  const gList = document.getElementById("metas-goals-list");
  const goals = data.goals || [];
  if (!gList) return;
  if (!goals.length) {
    gList.innerHTML = `<p class="muted" style="margin:0;font-size:0.84rem;text-align:center;padding:12px 0;">Nenhuma meta cadastrada ainda. Clique em <strong>+ Nova</strong> para criar sua primeira meta!</p>`;
    return;
  }

  gList.innerHTML = goals
    .map((g) => {
      const pct = Math.min(100, Math.round((g.current_value / Math.max(1, g.target_value)) * 100));
      const done = g.status === "concluida";
      return `
        <div class="goal-item-card ${done ? "done" : ""}">
          <div class="row space-between align-center gap-xs">
            <strong style="font-size:0.88rem;">${escapeHtml(g.title)}</strong>
            <span class="badge ${done ? "badge-success" : ""}">${g.current_value}/${g.target_value} ${escapeHtml(g.unit)}</span>
          </div>
          <div class="progress-bar" style="height:6px;margin:8px 0;">
            <div class="progress-fill" style="width:${pct}%;"></div>
          </div>
          <div class="row space-between align-center gap-xs">
            <small class="muted">${g.deadline ? `Até ${formatDateBR(g.deadline)}` : `${pct}%`}</small>
            <div class="row gap-xs">
              ${!done ? `<button type="button" class="btn btn-xs btn-secondary" data-goal-step="${g.id}">+ Progresso</button>` : ""}
              ${!done ? `<button type="button" class="btn btn-xs btn-primary" data-goal-done="${g.id}">✓</button>` : ""}
              <button type="button" class="btn btn-xs btn-danger-ghost" data-goal-del="${g.id}">×</button>
            </div>
          </div>
        </div>
      `;
    })
    .join("");

  gList.querySelectorAll("[data-goal-step]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const g = goals.find((x) => x.id === Number(btn.dataset.goalStep));
      if (!g) return;
      const step = Math.max(1, Math.round(g.target_value * 0.1));
      const nextVal = Math.min(g.target_value, g.current_value + step);
      await api(`/api/profiles/${state.profile.id}/goals/${g.id}`, {
        method: "PATCH",
        body: { current_value: nextVal },
      });
      if (nextVal >= g.target_value && g.status !== "concluida") {
        toast("Meta concluída! +50 XP conquistados!");
      }
      await loadMetasView();
    })
  );
  gList.querySelectorAll("[data-goal-done]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const g = goals.find((x) => x.id === Number(btn.dataset.goalDone));
      if (!g) return;
      await api(`/api/profiles/${state.profile.id}/goals/${g.id}`, {
        method: "PATCH",
        body: { current_value: g.target_value, status: "concluida" },
      });
      toast("Meta concluída! +50 XP conquistados!");
      await loadMetasView();
    })
  );
  gList.querySelectorAll("[data-goal-del]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      await api(`/api/profiles/${state.profile.id}/goals/${btn.dataset.goalDel}`, { method: "DELETE" });
      await loadMetasView();
    })
  );
}

function showNewHabitModal() {
  openModal(
    "+ Novo Hábito Semanal",
    `
    <form id="form-new-habit" class="form-grid">
      <label>Nome do Hábito
        <input type="text" id="hb-title" class="input" required placeholder="Ex: Resolver 15 questões, Ler 20 min, Fazer redação..." />
      </label>
      <div class="form-row-2">
        <label>Categoria
          <select id="hb-cat" class="input">
            <option value="estudo">Estudo</option>
            <option value="bem_estar">Bem-estar</option>
          </select>
        </label>
        <label>Meta semanal (dias por semana)
          <input type="number" id="hb-target" class="input" min="1" max="7" value="6" />
        </label>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">Criar Hábito</button>
      </div>
    </form>
    `
  );
  document.getElementById("form-new-habit").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api(`/api/profiles/${state.profile.id}/habits`, {
      method: "POST",
      body: {
        title: document.getElementById("hb-title").value.trim(),
        category: document.getElementById("hb-cat").value,
        weekly_target: Number(document.getElementById("hb-target").value) || 6,
      },
    });
    closeModal();
    toast("Hábito adicionado!");
    await loadMetasView();
  });
}

function showNewGoalModal() {
  openModal(
    "+ Nova Meta",
    `
    <form id="form-new-goal" class="form-grid">
      <label>Qual é a sua meta?
        <input type="text" id="gl-title" class="input" required placeholder="Ex: Fazer 500 questões de Física, Acertar 140+ no ENEM..." />
      </label>
      <div class="form-row-2">
        <label>Alvo numérico
          <input type="number" id="gl-target" class="input" min="1" value="100" required />
        </label>
        <label>Unidade
          <input type="text" id="gl-unit" class="input" value="questões" placeholder="%, questões, aulas, horas..." />
        </label>
      </div>
      <label>Prazo (opcional)
        <input type="date" id="gl-deadline" class="input" />
      </label>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">Criar Meta</button>
      </div>
    </form>
    `
  );
  document.getElementById("form-new-goal").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api(`/api/profiles/${state.profile.id}/goals`, {
      method: "POST",
      body: {
        title: document.getElementById("gl-title").value.trim(),
        target_value: Number(document.getElementById("gl-target").value) || 100,
        unit: document.getElementById("gl-unit").value.trim() || "%",
        deadline: document.getElementById("gl-deadline").value,
      },
    });
    closeModal();
    toast("Meta criada!");
    await loadMetasView();
  });
}

// ===========================================================================
// 5. Organizador de Sumários / Divisões em Meus Cursos
// ===========================================================================

async function openOrganizeCourseModal(courseId) {
  if (!state.profile || !courseId) return;
  const pid = state.profile.id;
  const preview = await api(`/api/profiles/${pid}/courses/${courseId}/organize`, {
    method: "POST",
    body: { apply: false },
  });

  const divs = preview.divisions || [];
  openModal(
    "Organizar Curso por Sumário e Divisões",
    `
    <div class="stack gap-md">
      <p class="muted" style="margin:0;">
        Analisamos os títulos, PDFs e blocos do Telegram e encontramos <strong>${divs.length} divisão(ões)</strong> (mantendo a ordem exata do Telegram dentro de cada divisão):
      </p>
      <div class="stack gap-xs" style="max-height:300px;overflow-y:auto;">
        ${divs
          .map(
            (d) => `
            <div class="card" style="padding:10px 12px;">
              <div class="row space-between align-center">
                <strong>${escapeHtml(d.title)}</strong>
                <span class="badge badge-success">${d.lessons_count} aula(s)</span>
              </div>
              <small class="muted">${(d.sample || []).map((s) => escapeHtml(s)).join(" • ")}</small>
            </div>`
          )
          .join("")}
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="button" id="btn-apply-course-org" class="btn btn-primary">Aplicar Organização no Curso</button>
      </div>
    </div>
    `,
    true
  );

  document.getElementById("btn-apply-course-org")?.addEventListener("click", async () => {
    const res = await api(`/api/profiles/${pid}/courses/${courseId}/organize`, {
      method: "POST",
      body: { apply: true },
    });
    closeModal();
    toast(`Curso organizado em ${res.divisions_count} divisões!`);
    if (typeof loadCoursesView === "function") await loadCoursesView();
  });
}

// ===========================================================================
// 5. UPDATE NOTIFICATIONS, CHANGELOG & TUTORIAL
// ===========================================================================

const updateState = {
  info: null,
  mode: "none", // "update" | "whats_new" | "none"
};

function compareSemverClient(a, b) {
  const pa = String(a || "0.0.0").split(".").map((n) => parseInt(n, 10) || 0);
  const pb = String(b || "0.0.0").split(".").map((n) => parseInt(n, 10) || 0);
  for (let i = 0; i < 3; i++) {
    if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) - (pb[i] || 0);
  }
  return 0;
}

function renderUpdateIndicators() {
  const info = updateState.info;
  if (!info) return;

  const dashUpdateBtn = document.getElementById("btn-dash-updates");
  const dashUpdateText = document.getElementById("dash-update-text");
  const verText = document.getElementById("sidebar-version-text");
  const dot = document.getElementById("sidebar-update-dot");
  const banner = document.getElementById("update-banner");
  const badge = document.getElementById("update-banner-badge");
  const title = document.getElementById("update-banner-title");
  const sub = document.getElementById("update-banner-sub");
  const openBtn = document.getElementById("btn-update-banner-open");

  const hasUpdate = Boolean(info.update_available);

  // Show the Update button ONLY when user is NOT on the latest version
  if (dashUpdateBtn) {
    dashUpdateBtn.classList.toggle("hidden", !hasUpdate);
  }
  if (dashUpdateText && hasUpdate) {
    dashUpdateText.textContent = `Atualizar para v${info.latest_version}`;
  }
  if (verText) {
    verText.textContent = hasUpdate
      ? `Atualizar para v${info.latest_version}`
      : `Versão ${info.current_version} • Novidades`;
  }
  if (dot) dot.classList.toggle("hidden", !hasUpdate);

  if (!banner) return;

  // Case 1: Newer version available on GitHub
  if (hasUpdate) {
    const dismissedVer = sessionStorage.getItem("medinteli_dismissed_update_ver");
    updateState.mode = "update";
    if (dismissedVer === info.latest_version) {
      banner.classList.add("hidden");
      return;
    }
    if (badge) badge.textContent = `Nova versão v${info.latest_version}`;
    if (title) title.textContent = `Atualização disponível! Você usa v${info.current_version} → v${info.latest_version}`;
    const firstHighlight = (info.remote_highlights || [])[0] || "";
    if (sub) {
      sub.textContent = firstHighlight
        ? `Destaque: ${firstHighlight} Clique para ver todas as mudanças e o passo a passo seguro.`
        : "Veja as principais mudanças e o passo a passo seguro para atualizar sem perder seus dados.";
    }
    if (openBtn) openBtn.textContent = "Ver Novidades & Tutorial";
    banner.classList.remove("hidden");
    return;
  }

  // Case 2: User just upgraded locally to a newer version than last seen
  const lastSeen = localStorage.getItem("medinteli_last_seen_version");
  if (!lastSeen) {
    localStorage.setItem("medinteli_last_seen_version", info.current_version);
    banner.classList.add("hidden");
    updateState.mode = "none";
    return;
  }
  if (compareSemverClient(info.current_version, lastSeen) > 0) {
    updateState.mode = "whats_new";
    if (badge) badge.textContent = `Atualizado v${info.current_version}`;
    if (title) title.textContent = `Legacy atualizado para a versão ${info.current_version}!`;
    if (sub) sub.textContent = "Confira as principais novidades desta versão.";
    if (openBtn) openBtn.textContent = "Ver Novidades";
    banner.classList.remove("hidden");
    return;
  }

  updateState.mode = "none";
  banner.classList.add("hidden");
}

function showMandatoryUpdateGate(info) {
  const gate = document.getElementById("mandatory-update-gate");
  if (!gate || !info) return;
  const badge = document.getElementById("mand-upd-badge");
  const title = document.getElementById("mand-upd-title");
  const hlBox = document.getElementById("mand-upd-highlights");
  const tutBox = document.getElementById("mand-upd-tutorial");
  const repoLink = document.getElementById("mand-upd-repo-link");
  const copyBtn = document.getElementById("btn-mand-upd-copy");
  const recheckBtn = document.getElementById("btn-mand-upd-recheck");

  const curVer = info.current_version || "2.1.0";
  const latVer = info.latest_version || curVer;
  const branch = info.branch || "main";
  const updateCmd = `git pull origin ${branch} && pip install -r requirements.txt`;

  if (badge) badge.textContent = `Atualização Obrigatória • v${curVer} → v${latVer}`;
  if (title) title.textContent = `Legacy v${latVer} disponível — atualize para entrar`;
  if (repoLink && info.repo_url) repoLink.href = info.repo_url;

  const hls = (info.remote_highlights || []).length
    ? info.remote_highlights
    : ["Melhorias importantes de desempenho, estabilidade e novos recursos do Legacy."];
  if (hlBox) {
    hlBox.innerHTML = `
      <strong style="font-size:0.86rem;display:block;margin-bottom:6px;">Principais novidades da v${escapeHtml(latVer)}:</strong>
      <ul style="margin:0;padding-left:18px;font-size:0.84rem;line-height:1.55;">
        ${hls.map((h) => `<li style="margin-bottom:4px;">${escapeHtml(h)}</li>`).join("")}
      </ul>
    `;
  }
  if (tutBox) {
    tutBox.innerHTML = `
      <strong style="font-size:0.86rem;display:block;margin-bottom:6px;">Como atualizar em 3 passos (sem perder seus dados):</strong>
      <ol style="margin:0 0 8px;padding-left:18px;font-size:0.83rem;line-height:1.55;">
        <li>Feche o servidor atual (<code>Ctrl + C</code> no terminal do <code>python run.py</code>).</li>
        <li>Na pasta do Legacy, execute o comando abaixo:</li>
        <li>Inicie novamente com <code>python run.py</code> e recarregue esta página.</li>
      </ol>
      <code style="display:block;padding:8px 10px;border-radius:8px;background:var(--bg-surface);border:1px solid var(--border);font-size:0.8rem;overflow-x:auto;">${escapeHtml(updateCmd)}</code>
    `;
  }

  if (copyBtn) {
    copyBtn.onclick = () => copyTextSafe(updateCmd, "Comando de atualização copiado!");
  }
  if (recheckBtn) {
    recheckBtn.onclick = async () => {
      recheckBtn.disabled = true;
      recheckBtn.textContent = "Verificando...";
      try {
        const fresh = await api("/api/system/updates?force=true");
        if (!fresh.update_available || !fresh.mandatory_update) {
          window.location.reload();
          return;
        }
        toast(`Ainda na v${fresh.current_version}. Rode o comando de atualização e reinicie o python run.py.`, true);
      } catch {
        toast("Não foi possível verificar agora.", true);
      } finally {
        recheckBtn.disabled = false;
        recheckBtn.textContent = "Já atualizei — Verificar";
      }
    };
  }

  document.getElementById("profile-gate")?.classList.add("hidden");
  document.getElementById("app-shell")?.classList.add("hidden");
  gate.classList.remove("hidden");
}
window.showMandatoryUpdateGate = showMandatoryUpdateGate;

async function checkAppUpdates(force = false) {
  try {
    const info = await api(`/api/system/updates${force ? "?force=true" : ""}`);
    updateState.info = info;
    if (info && info.update_available && info.mandatory_update) {
      showMandatoryUpdateGate(info);
      return info;
    }
    renderUpdateIndicators();
    return info;
  } catch {
    return null;
  }
}

async function copyTextSafe(text, label = "Comandos copiados!") {
  try {
    await navigator.clipboard.writeText(text);
    toast(label);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    toast(label);
  }
}

async function openUpdatesModal(forceRefresh = false) {
  if (!updateState.info || forceRefresh) {
    await checkAppUpdates(forceRefresh);
  }
  const info = updateState.info;
  if (!info) {
    toast("Não foi possível consultar a versão agora.", true);
    return;
  }

  // Mark current version as seen once user opens the changelog
  localStorage.setItem("medinteli_last_seen_version", info.current_version);
  if (updateState.mode === "whats_new") {
    document.getElementById("update-banner")?.classList.add("hidden");
    updateState.mode = "none";
  }

  const branch = info.branch || "main";
  const repoUrl = info.repo_url || "https://github.com/bentonydev/MedInteli";
  const highlights = info.update_available
    ? (info.remote_highlights || [])
    : (info.local_highlights || []);

  const cmdLinuxMac = [
    "# 1. No terminal onde o Legacy está rodando, aperte Ctrl + C para parar",
    "# 2. Baixe a nova versão e atualize as dependências:",
    `git pull origin ${branch}`,
    ".venv/bin/pip install -r requirements.txt",
    "# 3. Inicie o Legacy novamente:",
    "./start.sh",
  ].join("\n");

  const cmdWindows = [
    "# 1. No terminal onde o Legacy está rodando, aperte Ctrl + C para parar",
    "# 2. Baixe a nova versão e atualize as dependências:",
    `git pull origin ${branch}`,
    ".\\.venv\\Scripts\\pip.exe install -r requirements.txt",
    "# 3. Inicie o Legacy novamente:",
    ".\\.venv\\Scripts\\python.exe run.py",
  ].join("\n");

  const statusHtml = info.update_available
    ? `<span class="badge badge-warning">Atualização disponível: v${escapeHtml(info.current_version)} → v${escapeHtml(info.latest_version)}</span>`
    : info.checked_online
      ? `<span class="badge badge-success">Você está na versão mais recente (v${escapeHtml(info.current_version)})</span>`
      : `<span class="badge badge-ghost">Versão local v${escapeHtml(info.current_version)} • Sem conexão com GitHub no momento</span>`;

  openModal(
    info.update_available
      ? `Nova Atualização Disponível — Legacy v${escapeHtml(info.latest_version)}`
      : `Legacy v${escapeHtml(info.current_version)} — Novidades & Atualização`,
    `
    <div class="stack gap-md">
      <div class="row space-between align-center wrap gap-sm">
        <div class="row gap-xs align-center wrap">
          ${statusHtml}
          ${info.released_at ? `<small class="muted">Publicado em ${escapeHtml(info.released_at)}</small>` : ""}
        </div>
        <button type="button" id="btn-modal-recheck-updates" class="btn btn-ghost btn-sm">Verificar Agora</button>
      </div>

      <div class="card" style="padding:14px 16px;">
        <h4 style="margin:0 0 6px;">${info.update_available ? `Principais mudanças na v${escapeHtml(info.latest_version)}` : `O que há de novo na v${escapeHtml(info.current_version)}`}</h4>
        ${
          highlights.length
            ? `<ul class="update-changelog-list">${highlights.map((h) => `<li>${escapeHtml(h)}</li>`).join("")}</ul>`
            : `<p class="muted" style="margin:0;">Nenhuma nota de versão listada.</p>`
        }
      </div>

      <div class="card" style="padding:14px 16px;border-left:4px solid var(--primary);">
        <h4 style="margin:0 0 6px;">Seus dados ficam 100% seguros ao atualizar</h4>
        <p class="muted" style="margin:0;font-size:0.86rem;">
          Atualizar o Legacy <strong>não apaga</strong> seus perfis, cursos importados, progresso de aulas, simulados, anotações, flashcards, metas, XP ou sessão do Telegram — tudo fica salvo separadamente nas pastas <code>data/</code>, <code>sessions/</code> e <code>.env</code>.
        </p>
      </div>

      <div class="stack gap-sm">
        <h4 style="margin:0;">Tutorial Passo a Passo para Atualizar</h4>

        <div class="card" style="padding:14px 16px;">
          <div class="row space-between align-center wrap gap-xs" style="margin-bottom:8px;">
            <strong>Opção 1 — Via Git (Recomendado • mais rápido)</strong>
            <div class="row gap-xs">
              <button type="button" id="btn-copy-upd-unix" class="btn btn-secondary btn-xs">Copiar (Linux/macOS)</button>
              <button type="button" id="btn-copy-upd-win" class="btn btn-ghost btn-xs">Copiar (Windows)</button>
            </div>
          </div>
          <small class="muted" style="display:block;margin-bottom:6px;">Abra o terminal na pasta do projeto e rode os comandos abaixo:</small>
          <div class="update-code-block" id="upd-code-unix">${escapeHtml(cmdLinuxMac)}</div>
          <details style="margin-top:8px;">
            <summary class="muted" style="cursor:pointer;font-size:0.82rem;">Ver comandos para Windows (PowerShell)</summary>
            <div class="update-code-block" style="margin-top:6px;">${escapeHtml(cmdWindows)}</div>
          </details>
        </div>

        <div class="card" style="padding:14px 16px;">
          <strong style="display:block;margin-bottom:6px;">Opção 2 — Se você baixou o projeto como ZIP (sem Git)</strong>
          <ol class="update-changelog-list" style="margin-left:20px;">
            <li>Feche o servidor atual apertando <code>Ctrl + C</code> no terminal.</li>
            <li>Acesse <a href="${escapeHtml(repoUrl)}" target="_blank" rel="noopener" style="color:var(--accent-label);">${escapeHtml(repoUrl)}</a>, clique em <strong>Code → Download ZIP</strong> e extraia a nova pasta.</li>
            <li>Copie suas pastas antigas <code>data/</code>, <code>sessions/</code> e o arquivo <code>.env</code> (se tiver) para dentro da pasta nova.</li>
            <li>Rode <code>pip install -r requirements.txt</code> na <code>.venv</code> e inicie com <code>./start.sh</code> (ou <code>python run.py</code>).</li>
          </ol>
        </div>
      </div>

      <div class="form-actions">
        <a href="${escapeHtml(repoUrl)}" target="_blank" rel="noopener" class="btn btn-ghost">Abrir no GitHub</a>
        <button type="button" class="btn btn-primary" onclick="closeModal()">Fechar</button>
      </div>
    </div>
    `,
    true
  );

  document.getElementById("btn-modal-recheck-updates")?.addEventListener("click", async () => {
    const btn = document.getElementById("btn-modal-recheck-updates");
    if (btn) btn.textContent = "Verificando...";
    await openUpdatesModal(true);
    toast(updateState.info?.update_available ? `Nova versão v${updateState.info.latest_version} encontrada!` : "Verificação concluída!");
  });

  document.getElementById("btn-copy-upd-unix")?.addEventListener("click", () => {
    copyTextSafe(`git pull origin ${branch} && .venv/bin/pip install -r requirements.txt`, "Comandos Linux/macOS copiados!");
  });
  document.getElementById("btn-copy-upd-win")?.addEventListener("click", () => {
    copyTextSafe(`git pull origin ${branch}; .\\.venv\\Scripts\\pip.exe install -r requirements.txt`, "Comandos Windows copiados!");
  });
}

// ===========================================================================
// 6. EXPERIENCE & IMPROVEMENTS FEEDBACK FORM (Accessible to all users)
// ===========================================================================

const FEEDBACK_CATEGORIES = [
  { key: "melhoria", label: "Sugestão de Melhoria" },
  { key: "experiencia", label: "Experiência Geral" },
  { key: "funcionalidade", label: "Nova Funcionalidade" },
  { key: "design", label: "Design & Usabilidade" },
  { key: "bug", label: "Problema / Bug" },
];

const FEEDBACK_AREAS = [
  "Meus Cursos (Telegram)",
  "Banco de Questões",
  "Cronograma",
  "Simulados",
  "Revisão & Flashcards",
  "Metas & Hábitos",
  "Agente de Estudos",
  "Player & PDF",
];

const FEEDBACK_RATING_LABELS = {
  1: "1/5 — Precisa melhorar bastante",
  2: "2/5 — Regular",
  3: "3/5 — Bom",
  4: "4/5 — Muito bom",
  5: "5/5 — Excelente",
};

const feedbackState = {
  items: [],
  currentVersion: "2.0.0",
  repoUrl: "https://github.com/bentonydev/MedInteli",
  hasWebhook: false,
  isOwner: false,
  integrations: null,
};

function renderFeedbackBannerState() {
  const banner = document.getElementById("feedback-banner");
  const dot = document.getElementById("sidebar-feedback-dot");
  const dashDot = document.getElementById("dash-feedback-dot");
  const ver = feedbackState.currentVersion || updateState.info?.current_version || "2.0.0";
  const doneVer = localStorage.getItem("legacy_feedback_done_ver");
  const dismissedVer = sessionStorage.getItem("legacy_feedback_dismissed_ver");
  const alreadyDone = doneVer === ver || (feedbackState.items || []).some((it) => it.app_version === ver);

  if (dot) dot.classList.toggle("hidden", alreadyDone);
  if (dashDot) dashDot.classList.toggle("hidden", alreadyDone);
  if (!banner) return;

  const updateBannerVisible = !document.getElementById("update-banner")?.classList.contains("hidden");
  if (alreadyDone || dismissedVer === ver || updateBannerVisible) {
    banner.classList.add("hidden");
  } else {
    banner.classList.remove("hidden");
  }
}

async function initFeedbackStatus() {
  try {
    const res = await api("/api/system/feedback?limit=30");
    feedbackState.items = res.items || [];
    feedbackState.currentVersion = res.current_version || feedbackState.currentVersion;
    feedbackState.repoUrl = res.repo_url || feedbackState.repoUrl;
    feedbackState.hasWebhook = Boolean(res.has_webhook);
    feedbackState.isOwner = Boolean(res.is_owner);
    feedbackState.integrations = res.integrations || null;
  } catch {
    // Non-blocking
  }
  renderFeedbackBannerState();
}

function renderFeedbackStarsSvg(activeRating) {
  return [1, 2, 3, 4, 5]
    .map(
      (n) => `
      <button type="button" class="fb-star-btn ${n <= activeRating ? "active" : ""}" data-fb-star="${n}" aria-label="${n} de 5 estrelas">
        <svg viewBox="0 0 24 24" fill="${n <= activeRating ? "currentColor" : "none"}" stroke="currentColor" stroke-width="1.8">
          <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>
        </svg>
      </button>`
    )
    .join("");
}

async function openFeedbackModal(initialTab = "form") {
  try {
    const res = await api("/api/system/feedback?limit=50");
    feedbackState.items = res.items || [];
    feedbackState.currentVersion = res.current_version || feedbackState.currentVersion;
    feedbackState.repoUrl = res.repo_url || feedbackState.repoUrl;
    feedbackState.hasWebhook = Boolean(res.has_webhook);
    feedbackState.isOwner = Boolean(res.is_owner);
    feedbackState.integrations = res.integrations || null;
  } catch {
    // Keep last state
  }

  let activeTab = initialTab === "integrations" && !feedbackState.isOwner ? "form" : initialTab;
  let selectedRating = 5;
  let selectedNps = 10;
  let selectedCategory = "melhoria";
  const selectedAreas = new Set();

  const renderModalContent = (submittedPayload = null) => {
    const count = feedbackState.items.length;
    const isOwner = Boolean(feedbackState.isOwner);
    const integ = feedbackState.integrations || {};
    const destConnected = Boolean(integ.feedback_webhook_url);
    const tabsHtml = `
      <div class="fb-tabs">
        <button type="button" class="fb-tab ${activeTab === "form" ? "active" : ""}" data-fb-tab="form">Avaliar &amp; Sugerir</button>
        <button type="button" class="fb-tab ${activeTab === "history" ? "active" : ""}" data-fb-tab="history">Meus Envios (${count})</button>
        ${isOwner ? `<button type="button" class="fb-tab ${activeTab === "integrations" ? "active" : ""}" data-fb-tab="integrations">Destino das Respostas${destConnected ? " • Ativo" : ""}</button>` : ""}
      </div>
    `;

    let bodyHtml = "";
    if (submittedPayload) {
      const it = submittedPayload.item || {};
      const statusBadges = [`<span class="badge badge-success">Salvo localmente</span>`];
      if (submittedPayload.forwarded_remote) {
        statusBadges.push(`<span class="badge badge-success">Enviado com sucesso</span>`);
      }

      bodyHtml = `
        <div class="fb-success-box stack gap-md">
          <div class="row space-between align-center wrap gap-xs">
            <div class="row gap-xs wrap">${statusBadges.join("")}</div>
            <small class="muted">Legacy v${escapeHtml(it.app_version || feedbackState.currentVersion)}</small>
          </div>
          <div>
            <h4 style="margin:0 0 6px;">Obrigado por ajudar a evoluir o Legacy</h4>
            <p class="muted" style="margin:0;font-size:0.86rem;">
              ${submittedPayload.forwarded_remote ? "Sua resposta foi registrada automaticamente. " : ""}Você também pode abrir no GitHub em 1 clique ou copiar o relatório formatado abaixo.
            </p>
          </div>
          <div class="update-code-block" style="max-height:210px;overflow-y:auto;white-space:pre-wrap;">${escapeHtml(submittedPayload.markdown_report || "")}</div>
          <div class="row gap-sm wrap">
            <a href="${escapeHtml(submittedPayload.github_issue_url || feedbackState.repoUrl)}" target="_blank" rel="noopener" class="btn btn-primary btn-sm">Enviar via GitHub</a>
            <button type="button" id="btn-fb-copy-report" class="btn btn-secondary btn-sm">Copiar Relatório</button>
            <button type="button" id="btn-fb-new-again" class="btn btn-ghost btn-sm">Nova Sugestão</button>
          </div>
        </div>
      `;
    } else if (activeTab === "history") {
      if (!feedbackState.items.length) {
        bodyHtml = `
          <div class="card" style="padding:20px;text-align:center;">
            <p class="muted" style="margin:0 0 12px;">Você ainda não registrou nenhuma avaliação ou sugestão de melhoria.</p>
            <button type="button" id="btn-fb-go-form" class="btn btn-primary btn-sm">Preencher Formulário</button>
          </div>
        `;
      } else {
        bodyHtml = `
          <div class="row space-between align-center wrap gap-xs">
            <small class="muted">${feedbackState.items.length} resposta(s) salva(s) neste computador</small>
            ${
              isOwner
                ? `<div class="row gap-xs wrap">
                    <a href="/api/system/feedback/export?format=csv" download="legacy_feedback_respostas.csv" class="btn btn-secondary btn-xs">Exportar Planilha (.csv)</a>
                    <a href="/api/system/feedback/export?format=json" download="legacy_feedback_respostas.json" class="btn btn-ghost btn-xs">Exportar (.json)</a>
                  </div>`
                : ""
            }
          </div>
          <div class="stack gap-sm" style="max-height:430px;overflow-y:auto;padding-right:4px;">
            ${feedbackState.items
              .map((it) => {
                const catObj = FEEDBACK_CATEGORIES.find((c) => c.key === it.category);
                const catLbl = catObj ? catObj.label : it.category;
                const dateStr = (it.created_at || "").slice(0, 10);
                return `
                  <div class="card fb-history-card">
                    <div class="row space-between align-center wrap gap-xs">
                      <div class="row gap-xs align-center wrap">
                        <span class="badge">${escapeHtml(catLbl)}</span>
                        <span class="badge badge-success">${it.rating}/5 estrelas</span>
                        ${it.nps_score != null ? `<span class="badge">NPS ${it.nps_score}/10</span>` : ""}
                        ${it.forwarded_remote ? `<span class="badge badge-success">Enviado</span>` : ""}
                      </div>
                      <small class="muted">v${escapeHtml(it.app_version || "2.0.0")} • ${escapeHtml(dateStr)}</small>
                    </div>
                    ${it.used_areas?.length ? `<div class="muted" style="font-size:0.78rem;">Áreas: ${it.used_areas.map(escapeHtml).join(" • ")}</div>` : ""}
                    ${it.what_liked ? `<div style="font-size:0.86rem;"><strong>Pontos positivos:</strong> ${escapeHtml(it.what_liked)}</div>` : ""}
                    ${it.improvements ? `<div style="font-size:0.86rem;"><strong>Melhorias sugeridas:</strong> ${escapeHtml(it.improvements)}</div>` : ""}
                    ${it.bug_notes ? `<div style="font-size:0.86rem;"><strong>Problemas relatados:</strong> ${escapeHtml(it.bug_notes)}</div>` : ""}
                    <div class="row gap-xs wrap" style="margin-top:4px;">
                      <a href="${escapeHtml(it.github_issue_url || feedbackState.repoUrl)}" target="_blank" rel="noopener" class="btn btn-secondary btn-xs">Abrir no GitHub</a>
                      <button type="button" class="btn btn-ghost btn-xs" data-fb-copy-id="${it.id}">Copiar Relatório</button>
                      <button type="button" class="btn btn-ghost btn-xs" data-fb-del-id="${it.id}">Excluir</button>
                    </div>
                  </div>
                `;
              })
              .join("")}
          </div>
        `;
      }
    } else if (activeTab === "integrations" && isOwner) {
      const statusDest = integ.feedback_webhook_url
        ? `<span class="badge badge-success">Google Sheets / Destino central ativo</span>`
        : `<span class="badge">Destino: apenas local (SQLite + CSV)</span>`;

      bodyHtml = `
        <form id="form-fb-integrations" class="stack gap-md">
          <div class="row gap-xs wrap">
            ${statusDest}
          </div>

          <div class="card fb-section-card stack gap-sm">
            <strong style="font-size:0.94rem;">Destino Central das Respostas (Google Sheets / Webhook)</strong>
            <label class="stack gap-xs">
              <small class="muted">URL do seu Google Apps Script (<code>/exec</code>), Formspree, Discord Webhook ou Make/Zapier/n8n. Todo o roteamento para o Jira fica centralizado com segurança lá dentro do Google Sheets.</small>
              <input type="url" id="fb-int-dest-webhook" class="input input-sm" value="${escapeHtml(integ.feedback_webhook_url || "")}" placeholder="https://script.google.com/macros/s/.../exec" />
            </label>
            <details>
              <summary class="muted" style="cursor:pointer;font-size:0.8rem;">Ver código da ponte Google Sheets → Jira</summary>
              <div class="stack gap-xs" style="margin-top:8px;font-size:0.82rem;">
                <ol class="update-changelog-list" style="margin-left:18px;">
                  <li>Na planilha Google Sheets, abra <strong>Extensões → Apps Script</strong> e cole o código abaixo com a URL e Chave Secreta do seu Jira.</li>
                  <li>Implante como <strong>App da Web</strong> (<em>Executar como: Eu</em>, <em>Quem pode acessar: Qualquer pessoa</em>).</li>
                  <li>Cole a URL <code>/exec</code> gerada acima (e em <code>version.json</code> se quiser ativar para todos os usuários do GitHub).</li>
                </ol>
                <div class="update-code-block" style="max-height:190px;overflow-y:auto;">${escapeHtml(integ.google_sheets_script || "")}</div>
                <div>
                  <button type="button" id="btn-copy-gsheet-script" class="btn btn-ghost btn-xs">Copiar Código do Google Sheets</button>
                </div>
              </div>
            </details>
          </div>

          <div class="row space-between align-center wrap gap-sm" style="border-top:1px solid var(--border);padding-top:10px;">
            <small class="muted">Configuração salva em <code>jira_config.local.json</code> (ignorado no <code>.gitignore</code>).</small>
            <button type="submit" id="btn-fb-save-int" class="btn btn-primary btn-sm">Salvar Destino</button>
          </div>
        </form>
      `;
    } else {
      bodyHtml = `
        <form id="form-app-feedback" class="stack gap-md">
          <div class="card fb-section-card">
            <div class="row space-between align-center wrap gap-xs">
              <strong style="font-size:0.9rem;">1. Como você avalia sua experiência geral no Legacy?</strong>
              <small id="fb-rating-label" class="muted">${escapeHtml(FEEDBACK_RATING_LABELS[selectedRating])}</small>
            </div>
            <div id="fb-stars-wrap" class="fb-star-row" style="margin-top:8px;">
              ${renderFeedbackStarsSvg(selectedRating)}
            </div>
          </div>

          <div class="card fb-section-card">
            <div class="row space-between align-center wrap gap-xs" style="margin-bottom:8px;">
              <strong style="font-size:0.9rem;">2. De 0 a 10, o quanto você recomendaria o Legacy?</strong>
              <small id="fb-nps-label" class="muted">Nota selecionada: ${selectedNps}/10</small>
            </div>
            <div class="fb-nps-row" id="fb-nps-wrap">
              ${Array.from({ length: 11 }, (_, n) => `<button type="button" class="fb-nps-btn ${n === selectedNps ? "active" : ""}" data-fb-nps="${n}">${n}</button>`).join("")}
            </div>
          </div>

          <div class="card fb-section-card">
            <strong style="display:block;font-size:0.9rem;margin-bottom:8px;">3. Sobre o que você gostaria de falar?</strong>
            <div class="fb-chip-group" id="fb-cat-wrap">
              ${FEEDBACK_CATEGORIES.map(
                (c) => `<button type="button" class="fb-chip ${c.key === selectedCategory ? "active" : ""}" data-fb-cat="${c.key}">${escapeHtml(c.label)}</button>`
              ).join("")}
            </div>
          </div>

          <div class="card fb-section-card">
            <strong style="display:block;font-size:0.9rem;margin-bottom:8px;">4. Quais áreas do app você mais utiliza? <span class="muted" style="font-weight:400;">(opcional)</span></strong>
            <div class="fb-chip-group" id="fb-areas-wrap">
              ${FEEDBACK_AREAS.map(
                (a) => `<button type="button" class="fb-chip ${selectedAreas.has(a) ? "active" : ""}" data-fb-area="${escapeHtml(a)}">${escapeHtml(a)}</button>`
              ).join("")}
            </div>
          </div>

          <label class="stack gap-xs">
            <strong style="font-size:0.88rem;">O que você mais gostou na experiência até agora?</strong>
            <textarea id="fb-what-liked" class="input" rows="2" placeholder="Ex: organização dos cursos do Telegram, banco de questões, visual escuro, simulados..."></textarea>
          </label>

          <label class="stack gap-xs">
            <strong style="font-size:0.88rem;">Quais melhorias ou novidades tornariam o Legacy ainda melhor?</strong>
            <textarea id="fb-improvements" class="input" rows="3" placeholder="Conte ideias de recursos, ajustes de fluxo, filtros, gráficos ou melhorias de uso..."></textarea>
          </label>

          <label class="stack gap-xs">
            <strong style="font-size:0.88rem;">Encontrou algum bug ou travamento? <span class="muted" style="font-weight:400;">(opcional)</span></strong>
            <textarea id="fb-bug-notes" class="input" rows="2" placeholder="Se algo não funcionou como esperado, descreva rapidamente onde aconteceu..."></textarea>
          </label>

          <label class="stack gap-xs">
            <strong style="font-size:0.88rem;">Seu nome ou contato <span class="muted" style="font-weight:400;">(opcional)</span></strong>
            <input type="text" id="fb-contact" class="input" value="${escapeHtml(state.profile?.name || "")}" placeholder="Apelido, @github ou e-mail (se quiser retorno)" />
          </label>

          <div class="row space-between align-center wrap gap-sm" style="border-top:1px solid var(--border);padding-top:12px;">
            <small class="muted">Legacy v${escapeHtml(feedbackState.currentVersion)} • Nenhuma chave de API ou dado privado é incluído.</small>
            <div class="row gap-xs">
              <button type="button" class="btn btn-ghost" onclick="closeModal()">Fechar</button>
              <button type="submit" id="btn-fb-submit" class="btn btn-primary">Enviar Avaliação</button>
            </div>
          </div>
        </form>
      `;
    }

    openModal("Experiência & Melhorias — Legacy", `<div class="stack gap-md">${tabsHtml}${bodyHtml}</div>`, true);

    document.querySelectorAll("[data-fb-tab]").forEach((btn) =>
      btn.addEventListener("click", () => {
        activeTab = btn.dataset.fbTab;
        renderModalContent(null);
      })
    );

    if (submittedPayload) {
      document.getElementById("btn-fb-copy-report")?.addEventListener("click", () => {
        copyTextSafe(submittedPayload.markdown_report || "", "Relatório de avaliação copiado!");
      });
      document.getElementById("btn-fb-new-again")?.addEventListener("click", () => {
        activeTab = "form";
        renderModalContent(null);
      });
      return;
    }

    if (activeTab === "history") {
      document.getElementById("btn-fb-go-form")?.addEventListener("click", () => {
        activeTab = "form";
        renderModalContent(null);
      });
      document.querySelectorAll("[data-fb-copy-id]").forEach((btn) =>
        btn.addEventListener("click", () => {
          const it = feedbackState.items.find((x) => x.id === Number(btn.dataset.fbCopyId));
          if (it) copyTextSafe(it.markdown_report || "", "Relatório copiado!");
        })
      );
      document.querySelectorAll("[data-fb-del-id]").forEach((btn) =>
        btn.addEventListener("click", async () => {
          const id = Number(btn.dataset.fbDelId);
          await api(`/api/system/feedback/${id}`, { method: "DELETE" });
          feedbackState.items = feedbackState.items.filter((x) => x.id !== id);
          toast("Avaliação removida do histórico local.");
          renderModalContent(null);
        })
      );
      return;
    }

    if (activeTab === "integrations") {
      const integRef = feedbackState.integrations || {};
      document.getElementById("btn-copy-gsheet-script")?.addEventListener("click", () => {
        copyTextSafe(integRef.google_sheets_script || "", "Código do Google Sheets copiado!");
      });

      document.getElementById("form-fb-integrations")?.addEventListener("submit", async (e) => {
        e.preventDefault();
        const btnSave = document.getElementById("btn-fb-save-int");
        if (btnSave) {
          btnSave.disabled = true;
          btnSave.textContent = "Salvando...";
        }
        try {
          const saved = await api("/api/system/feedback/integrations", {
            method: "PUT",
            body: {
              feedback_webhook_url: (document.getElementById("fb-int-dest-webhook")?.value || "").trim(),
              jira_mode: "off",
            },
          });
          feedbackState.integrations = saved;
          feedbackState.hasWebhook = Boolean(saved.feedback_webhook_url);
          toast("Destino das respostas salvo com sucesso!");
          renderModalContent(null);
        } catch (err) {
          toast(err.message || "Erro ao salvar destino.", true);
          if (btnSave) {
            btnSave.disabled = false;
            btnSave.textContent = "Salvar Destino";
          }
        }
      });
      return;
    }

    // Bind form interactive controls
    document.querySelectorAll("[data-fb-star]").forEach((btn) =>
      btn.addEventListener("click", () => {
        selectedRating = Number(btn.dataset.fbStar) || 5;
        document.querySelectorAll("[data-fb-star]").forEach((s) => {
          const n = Number(s.dataset.fbStar);
          const isOn = n <= selectedRating;
          s.classList.toggle("active", isOn);
          const svg = s.querySelector("svg");
          if (svg) svg.setAttribute("fill", isOn ? "currentColor" : "none");
        });
        const lbl = document.getElementById("fb-rating-label");
        if (lbl) lbl.textContent = FEEDBACK_RATING_LABELS[selectedRating];
      })
    );

    document.querySelectorAll("[data-fb-nps]").forEach((btn) =>
      btn.addEventListener("click", () => {
        selectedNps = Number(btn.dataset.fbNps);
        document.querySelectorAll("[data-fb-nps]").forEach((b) => b.classList.toggle("active", Number(b.dataset.fbNps) === selectedNps));
        const lbl = document.getElementById("fb-nps-label");
        if (lbl) lbl.textContent = `Nota selecionada: ${selectedNps}/10`;
      })
    );

    document.querySelectorAll("[data-fb-cat]").forEach((btn) =>
      btn.addEventListener("click", () => {
        selectedCategory = btn.dataset.fbCat;
        document.querySelectorAll("[data-fb-cat]").forEach((b) => b.classList.toggle("active", b.dataset.fbCat === selectedCategory));
      })
    );

    document.querySelectorAll("[data-fb-area]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const area = btn.dataset.fbArea;
        if (selectedAreas.has(area)) selectedAreas.delete(area);
        else selectedAreas.add(area);
        btn.classList.toggle("active", selectedAreas.has(area));
      })
    );

    document.getElementById("form-app-feedback")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const whatLiked = (document.getElementById("fb-what-liked")?.value || "").trim();
      const improvements = (document.getElementById("fb-improvements")?.value || "").trim();
      const bugNotes = (document.getElementById("fb-bug-notes")?.value || "").trim();
      const contact = (document.getElementById("fb-contact")?.value || "").trim();

      if (!whatLiked && !improvements && !bugNotes) {
        toast("Escreva pelo menos um comentário sobre sua experiência ou uma sugestão de melhoria.", true);
        return;
      }

      const btnSubmit = document.getElementById("btn-fb-submit");
      if (btnSubmit) {
        btnSubmit.disabled = true;
        btnSubmit.textContent = "Enviando...";
      }
      try {
        const resp = await api("/api/system/feedback", {
          method: "POST",
          body: {
            profile_id: state.profile?.id || null,
            profile_name: state.profile?.name || "",
            rating: selectedRating,
            nps_score: selectedNps,
            category: selectedCategory,
            used_areas: Array.from(selectedAreas),
            what_liked: whatLiked,
            improvements,
            bug_notes: bugNotes,
            contact,
          },
        });
        if (resp.item) {
          feedbackState.items.unshift(resp.item);
          localStorage.setItem("legacy_feedback_done_ver", resp.item.app_version || feedbackState.currentVersion);
        }
        renderFeedbackBannerState();
        toast("Avaliação registrada! Obrigado por contribuir com o Legacy.");
        renderModalContent(resp);
      } catch (err) {
        toast(err.message || "Não foi possível salvar sua avaliação.", true);
        if (btnSubmit) {
          btnSubmit.disabled = false;
          btnSubmit.textContent = "Enviar Avaliação";
        }
      }
    });
  };

  renderModalContent(null);
}

// ===========================================================================
// 7. CONCURSEIROS — EDITAL UPLOAD, ROLE SELECTION & SUBJECT FILTER
// ===========================================================================

async function extractPdfTextInBrowser(file) {
  if (!window.pdfjsLib) return "";
  try {
    if (!window.pdfjsLib.GlobalWorkerOptions.workerSrc) {
      window.pdfjsLib.GlobalWorkerOptions.workerSrc =
        "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js";
    }
    const buf = await file.arrayBuffer();
    const pdf = await window.pdfjsLib.getDocument({ data: buf }).promise;
    const maxPages = Math.min(pdf.numPages, 120);
    const parts = [];
    for (let p = 1; p <= maxPages; p++) {
      const page = await pdf.getPage(p);
      const tc = await page.getTextContent();
      const line = tc.items.map((it) => it.str || "").join(" ");
      if (line.trim()) parts.push(line);
    }
    return parts.join("\n");
  } catch {
    return "";
  }
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("Não foi possível ler o arquivo."));
    reader.readAsDataURL(file);
  });
}

async function openEditalModal() {
  if (!state.profile) return;
  const pid = state.profile.id;
  let editaisData = { items: [], active: null };
  try {
    editaisData = await api(`/api/profiles/${pid}/editais`);
  } catch {
    // Non-blocking
  }

  let selectedEditalId = editaisData.active?.id || editaisData.items[0]?.id || null;

  const renderEditalView = () => {
    const items = editaisData.items || [];
    const activeEd = items.find((e) => e.id === selectedEditalId) || items[0] || null;

    const rolesHtml = activeEd
      ? (activeEd.roles || [])
          .map((r, idx) => {
            const isSel = r.name === activeEd.selected_role || (!activeEd.selected_role && idx === 0);
            return `
              <button type="button" class="edital-role-card ${isSel ? "selected" : ""}" data-ed-role="${escapeHtml(r.name)}">
                <div class="row space-between align-center gap-xs">
                  <strong>${escapeHtml(r.name)}</strong>
                  <span class="badge ${isSel ? "badge-success" : ""}">${(r.subjects || []).length} matéria(s)</span>
                </div>
                <small class="muted" style="text-align:left;">${(r.subjects || []).slice(0, 6).map(escapeHtml).join(" • ")}${(r.subjects || []).length > 6 ? "…" : ""}</small>
              </button>
            `;
          })
          .join("")
      : "";

    const currentRoleObj = activeEd
      ? (activeEd.roles || []).find((r) => r.name === activeEd.selected_role) || (activeEd.roles || [])[0]
      : null;
    const currentSubjects =
      activeEd && activeEd.selected_subjects?.length
        ? activeEd.selected_subjects
        : currentRoleObj?.subjects || [];

    openModal(
      "Concurseiros — Edital & Filtro de Matérias por Vaga",
      `
      <div class="stack gap-md" style="max-height:76vh;overflow-y:auto;padding-right:4px;">
        <div class="card fb-section-card stack gap-sm">
          <div class="row space-between align-center wrap gap-xs">
            <strong style="font-size:0.94rem;">Importar Novo Edital (PDF, DOCX, TXT, URL ou Texto)</strong>
            <span class="badge">Extração automática de vagas</span>
          </div>
          <form id="form-edital-analyze" class="stack gap-sm">
            <div class="form-row-2">
              <label class="stack gap-xs">
                <small>Nome do Concurso (opcional)</small>
                <input type="text" id="ed-title" class="input input-sm" placeholder="Ex: Concurso PF 2026, TRT-2, INSS..." />
              </label>
              <label class="stack gap-xs">
                <small>Arquivo do Edital (.pdf, .docx ou .txt)</small>
                <input type="file" id="ed-file" class="input input-sm" accept=".pdf,.docx,.txt,.md" />
              </label>
            </div>
            <label class="stack gap-xs">
              <small>Ou URL direta do Edital (opcional)</small>
              <input type="url" id="ed-url" class="input input-sm" placeholder="https://.../edital.pdf" />
            </label>
            <label class="stack gap-xs">
              <small>Ou cole o trecho de Vagas e Conteúdo Programático do Edital</small>
              <textarea id="ed-raw-text" class="input" rows="3" placeholder="Ex:&#10;CONHECIMENTOS BÁSICOS: Língua Portuguesa, Raciocínio Lógico, Informática&#10;CARGO 1: ANALISTA JUDICIÁRIO — Direito Constitucional, Direito Administrativo, Direito Civil&#10;CARGO 2: TÉCNICO DE TI — Banco de Dados, Engenharia de Software, Redes"></textarea>
            </label>
            <div class="row space-between align-center wrap gap-xs">
              <small class="muted">O app detecta os cargos disponíveis no edital e filtra apenas as matérias da vaga que você escolher.</small>
              <button type="submit" id="btn-ed-analyze" class="btn btn-primary btn-sm">Ler Edital e Extrair Vagas</button>
            </div>
          </form>
        </div>

        ${
          activeEd
            ? `
            <div class="card stack gap-md" style="padding:16px;">
              <div class="row space-between align-center wrap gap-xs">
                <div>
                  <strong style="font-size:1rem;">${escapeHtml(activeEd.title)}</strong>
                  <div class="row gap-xs wrap" style="margin-top:4px;">
                    ${activeEd.banca ? `<span class="badge">Banca: ${escapeHtml(activeEd.banca)}</span>` : ""}
                    ${activeEd.organ ? `<span class="badge">${escapeHtml(activeEd.organ)}</span>` : ""}
                    <span class="badge badge-success">${(activeEd.roles || []).length} vaga(s) detectada(s)</span>
                  </div>
                </div>
                <div class="row gap-xs">
                  ${
                    items.length > 1
                      ? `<select id="ed-switcher" class="input input-sm">${items
                          .map((e) => `<option value="${e.id}" ${e.id === activeEd.id ? "selected" : ""}>${escapeHtml(e.title)}</option>`)
                          .join("")}</select>`
                      : ""
                  }
                  <button type="button" id="btn-ed-delete" class="btn btn-danger-ghost btn-xs">Remover</button>
                </div>
              </div>

              <div class="stack gap-xs">
                <strong style="font-size:0.88rem;">1. Escolha a Vaga / Cargo do Edital:</strong>
                <div class="edital-roles-grid" id="ed-roles-list">${rolesHtml}</div>
              </div>

              <div class="stack gap-xs">
                <strong style="font-size:0.88rem;">2. Matérias filtradas para a vaga <span style="color:var(--accent-label);">${escapeHtml(activeEd.selected_role || currentRoleObj?.name || "")}</span>:</strong>
                <div class="fb-chip-group" id="ed-subjects-list">
                  ${currentSubjects
                    .map(
                      (s) => `
                      <label class="fb-chip active" style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;">
                        <input type="checkbox" name="ed-subj" value="${escapeHtml(s)}" checked style="accent-color:var(--primary);" />
                        <span>${escapeHtml(s)}</span>
                      </label>`
                    )
                    .join("")}
                </div>
                <div class="row gap-xs" style="margin-top:6px;">
                  <input type="text" id="ed-add-subj-input" class="input input-sm" style="max-width:260px;" placeholder="Adicionar matéria extra do edital..." />
                  <button type="button" id="btn-ed-add-subj" class="btn btn-ghost btn-sm">+ Adicionar</button>
                </div>
              </div>

              <label style="display:flex;align-items:center;gap:8px;font-size:0.85rem;cursor:pointer;">
                <input type="checkbox" id="ed-create-courses" />
                <span>Criar automaticamente em <strong>Meus Cursos</strong> as disciplinas selecionadas que ainda não existem</span>
              </label>

              <div class="row space-between align-center wrap gap-sm" style="border-top:1px solid var(--border);padding-top:10px;">
                <small class="muted">As matérias escolhidas passam a guiar seu Cronograma e Diagnóstico.</small>
                <button type="button" id="btn-ed-apply-role" class="btn btn-primary btn-sm">Aplicar Vaga &amp; Matérias ao Perfil</button>
              </div>
            </div>
            `
            : `<p class="muted" style="text-align:center;margin:4px 0;">Nenhum edital importado ainda. Envie um arquivo PDF/DOCX/TXT ou cole o texto acima para começar.</p>`
        }
      </div>
      `,
      true
    );

    document.getElementById("form-edital-analyze")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("btn-ed-analyze");
      const title = (document.getElementById("ed-title")?.value || "").trim();
      const url = (document.getElementById("ed-url")?.value || "").trim();
      let rawText = (document.getElementById("ed-raw-text")?.value || "").trim();
      const fileInput = document.getElementById("ed-file");
      const file = fileInput?.files?.[0] || null;
      let fileName = "";
      let fileBase64 = "";

      if (!rawText && !url && !file) {
        toast("Selecione um arquivo, informe uma URL ou cole o texto do edital.", true);
        return;
      }

      if (btn) {
        btn.disabled = true;
        btn.textContent = "Lendo edital...";
      }
      try {
        if (file) {
          fileName = file.name;
          if (file.name.toLowerCase().endsWith(".pdf")) {
            const pdfTxt = await extractPdfTextInBrowser(file);
            if (pdfTxt && pdfTxt.trim().length >= 30) {
              rawText = pdfTxt;
            } else {
              fileBase64 = await readFileAsBase64(file);
            }
          } else if (file.name.toLowerCase().endsWith(".txt") || file.name.toLowerCase().endsWith(".md")) {
            rawText = await file.text();
          } else {
            fileBase64 = await readFileAsBase64(file);
          }
        }

        const resp = await api(`/api/profiles/${pid}/editais/analyze`, {
          method: "POST",
          body: { title, raw_text: rawText, url, file_name: fileName, file_base64: fileBase64 },
        });
        if (resp.edital) {
          editaisData.items = [resp.edital, ...(editaisData.items || []).filter((x) => x.id !== resp.edital.id)];
          editaisData.active = resp.edital;
          selectedEditalId = resp.edital.id;
          toast(`Edital lido! ${(resp.edital.roles || []).length} vaga(s) encontrada(s). Escolha sua vaga abaixo.`);
          renderEditalView();
        }
      } catch (err) {
        toast(err.message || "Não foi possível analisar o edital.", true);
        if (btn) {
          btn.disabled = false;
          btn.textContent = "Ler Edital e Extrair Vagas";
        }
      }
    });

    if (!activeEd) return;

    document.getElementById("ed-switcher")?.addEventListener("change", (e) => {
      selectedEditalId = Number(e.target.value);
      renderEditalView();
    });

    document.getElementById("btn-ed-delete")?.addEventListener("click", async () => {
      if (!confirm("Remover este edital?")) return;
      await api(`/api/profiles/${pid}/editais/${activeEd.id}`, { method: "DELETE" });
      editaisData.items = editaisData.items.filter((x) => x.id !== activeEd.id);
      selectedEditalId = editaisData.items[0]?.id || null;
      toast("Edital removido.");
      renderEditalView();
    });

    document.querySelectorAll("[data-ed-role]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const chosen = btn.dataset.edRole;
        const roleObj = (activeEd.roles || []).find((r) => r.name === chosen);
        activeEd.selected_role = chosen;
        activeEd.selected_subjects = roleObj ? [...(roleObj.subjects || [])] : [];
        renderEditalView();
      })
    );

    document.querySelectorAll('input[name="ed-subj"]').forEach((chk) =>
      chk.addEventListener("change", () => {
        chk.closest("label")?.classList.toggle("active", chk.checked);
      })
    );

    document.getElementById("btn-ed-add-subj")?.addEventListener("click", () => {
      const inp = document.getElementById("ed-add-subj-input");
      const val = (inp?.value || "").trim();
      if (!val) return;
      if (!activeEd.selected_subjects) activeEd.selected_subjects = [];
      if (!activeEd.selected_subjects.includes(val)) {
        activeEd.selected_subjects.push(val);
      }
      renderEditalView();
    });

    document.getElementById("btn-ed-apply-role")?.addEventListener("click", async () => {
      const checked = Array.from(document.querySelectorAll('input[name="ed-subj"]:checked')).map((el) => el.value);
      if (!checked.length) {
        toast("Selecione pelo menos uma matéria para estudar.", true);
        return;
      }
      const createCourses = Boolean(document.getElementById("ed-create-courses")?.checked);
      const roleName = activeEd.selected_role || (activeEd.roles?.[0]?.name) || activeEd.title;
      const res = await api(`/api/profiles/${pid}/editais/${activeEd.id}/select-role`, {
        method: "PATCH",
        body: { role_name: roleName, custom_subjects: checked, create_courses: createCourses },
      });
      if (res.profile) state.profile = res.profile;
      const createdN = (res.created_courses || []).length;
      toast(
        createdN
          ? `Vaga aplicada! ${checked.length} matéria(s) filtradas e ${createdN} curso(s) criados.`
          : `Vaga aplicada! ${checked.length} matéria(s) filtradas para "${roleName}".`
      );
      closeModal();
      if (typeof loadScheduleView === "function" && state.currentView === "schedule") {
        await loadScheduleView();
      }
    });
  };

  renderEditalView();
}

// ===========================================================================
// Wire Hub Events
// ===========================================================================

function bindHubEvents() {
  // Update Notifications & Tutorial
  document.getElementById("btn-app-updates")?.addEventListener("click", () => openUpdatesModal(false));
  document.getElementById("btn-dash-updates")?.addEventListener("click", () => openUpdatesModal(false));
  document.getElementById("btn-update-banner-open")?.addEventListener("click", () => openUpdatesModal(false));
  document.getElementById("btn-update-banner-dismiss")?.addEventListener("click", () => {
    document.getElementById("update-banner")?.classList.add("hidden");
    if (updateState.info?.update_available) {
      sessionStorage.setItem("medinteli_dismissed_update_ver", updateState.info.latest_version);
    } else if (updateState.info?.current_version) {
      localStorage.setItem("medinteli_last_seen_version", updateState.info.current_version);
    }
    renderFeedbackBannerState();
  });
  // Non-blocking background check on startup
  setTimeout(async () => {
    await checkAppUpdates(false);
    await initFeedbackStatus();
  }, 1200);

  // Experience & Improvements Feedback Form
  document.getElementById("btn-app-feedback")?.addEventListener("click", () => openFeedbackModal("form"));
  document.getElementById("btn-dash-feedback")?.addEventListener("click", () => openFeedbackModal("form"));
  document.getElementById("btn-gate-feedback")?.addEventListener("click", () => openFeedbackModal("form"));
  document.getElementById("btn-sched-edital")?.addEventListener("click", () => openEditalModal());
  document.getElementById("btn-feedback-banner-open")?.addEventListener("click", () => openFeedbackModal("form"));
  document.getElementById("btn-feedback-banner-dismiss")?.addEventListener("click", () => {
    document.getElementById("feedback-banner")?.classList.add("hidden");
    const ver = feedbackState.currentVersion || updateState.info?.current_version || "2.0.0";
    sessionStorage.setItem("legacy_feedback_dismissed_ver", ver);
  });

  // XP Modal
  document.getElementById("sidebar-xp-card")?.addEventListener("click", openXpMedalsModal);
  document.getElementById("btn-metas-xp-modal")?.addEventListener("click", openXpMedalsModal);

  // Question Bank top tabs & Filter Launcher Panel
  document.querySelectorAll("#qb-top-tabs [data-qb-tab]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      qbState.activeTab = btn.dataset.qbTab;
      if (qbState.activeTab === "bank") {
        qbState.filters.only_errors = false;
        qbState.filters.list_id = "";
        showQbScreen("filter");
      } else if (qbState.activeTab === "errors") {
        qbState.filters.only_errors = true;
        qbState.filters.list_id = "";
        qbState.offset = 0;
        await fetchAndShowQbSolver(false);
      } else if (qbState.activeTab === "lists") {
        qbState.filters.only_errors = false;
        showQbScreen("lists");
        renderQbListsScreen();
      }
    })
  );

  document.querySelectorAll("#qb-mode-toggle [data-qb-mode]").forEach((btn) =>
    btn.addEventListener("click", () => {
      qbState.filterMode = btn.dataset.qbMode;
      document.querySelectorAll("#qb-mode-toggle [data-qb-mode]").forEach((b) => b.classList.toggle("active", b === btn));
      document.getElementById("qb-code-panel")?.classList.toggle("hidden", qbState.filterMode !== "code");
      document.getElementById("qb-filters-panel")?.classList.toggle("hidden", qbState.filterMode !== "filters");
    })
  );

  document.getElementById("btn-qb-clear-filters")?.addEventListener("click", clearQbFilters);

  document.getElementById("form-qb-code-search")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const val = (document.getElementById("qb-input-code")?.value || "").trim();
    if (!val) return;
    // Search across statement, alternatives, AND code seamlessly via FTS5 (accent-insensitive)
    qbState.filters.code = "";
    qbState.filters.search = val;
    qbState.filters.only_errors = false;
    qbState.filters.list_id = "";
    qbState.offset = 0;
    const mainSearch = document.getElementById("qb-filter-search");
    if (mainSearch) mainSearch.value = val;
    await fetchAndShowQbSolver(false);
  });

  document.getElementById("btn-qb-quick-text-search")?.addEventListener("click", async () => {
    const val = (document.getElementById("qb-filter-search")?.value || "").trim();
    qbState.filters.search = val;
    qbState.filters.code = "";
    qbState.filters.only_errors = false;
    qbState.filters.list_id = "";
    qbState.offset = 0;
    await fetchAndShowQbSolver(false);
  });

  document.querySelectorAll("#qb-status-radios [data-qb-status]").forEach((btn) =>
    btn.addEventListener("click", () => {
      qbState.filters.status = btn.dataset.qbStatus;
      renderQbFilterPanel();
    })
  );
  document.querySelectorAll("#qb-cat-radios [data-qb-cat]").forEach((btn) =>
    btn.addEventListener("click", () => {
      qbState.filters.exam_category = btn.dataset.qbCat;
      qbState.filters.exam_name = "";
      if (qbState.filters.exam_category && qbState.filters.exam_category !== "enem") {
        qbState.filters.exam_edition = "";
      }
      renderQbFilterPanel();
    })
  );
  document.querySelectorAll("#qb-diff-pills [data-qb-diff]").forEach((btn) =>
    btn.addEventListener("click", () => {
      qbState.filters.difficulty = btn.dataset.qbDiff;
      renderQbFilterPanel();
    })
  );
  document.getElementById("qb-filter-exam")?.addEventListener("change", (e) => {
    qbState.filters.exam_name = e.target.value;
    if (qbState.filters.exam_name && qbState.filters.exam_name.toUpperCase() !== "ENEM") {
      qbState.filters.exam_edition = "";
    }
    renderQbFilterPanel();
  });
  document.getElementById("qb-filter-edition")?.addEventListener("change", (e) => {
    qbState.filters.exam_edition = e.target.value;
    scheduleQbLiveCount();
  });
  document.getElementById("qb-filter-year")?.addEventListener("change", (e) => {
    qbState.filters.exam_year = e.target.value;
    scheduleQbLiveCount();
  });
  document.getElementById("qb-filter-search")?.addEventListener("input", (e) => {
    qbState.filters.search = e.target.value.trim();
    scheduleQbLiveCount();
  });
  document.getElementById("qb-filter-search")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      document.getElementById("btn-qb-apply-filters")?.click();
    }
  });

  for (let i = 0; i < 3; i++) {
    document.getElementById(`qb-topic-${i + 1}`)?.addEventListener("change", (e) => {
      qbState.filters.topics[i] = e.target.value;
      qbState.filters.subtopics[i] = "";
      renderQbTopicColumns();
      scheduleQbLiveCount();
    });
    document.getElementById(`qb-subtopic-${i + 1}`)?.addEventListener("change", (e) => {
      qbState.filters.subtopics[i] = e.target.value;
      scheduleQbLiveCount();
    });
  }

  document.getElementById("btn-qb-toggle-topics")?.addEventListener("click", (e) => {
    qbState.topicsCollapsed = !qbState.topicsCollapsed;
    document.getElementById("qb-topics-body")?.classList.toggle("hidden", qbState.topicsCollapsed);
    e.target.textContent = qbState.topicsCollapsed ? "+" : "−";
  });

  document.getElementById("btn-qb-apply-filters")?.addEventListener("click", async () => {
    qbState.filters.code = "";
    qbState.filters.only_errors = false;
    qbState.filters.list_id = "";
    qbState.offset = 0;
    await fetchAndShowQbSolver(false);
  });

  document.getElementById("btn-qb-export-pdf-filter")?.addEventListener("click", () => {
    openExportPdfModal({ only_errors: false, list_id: "" });
  });

  document.getElementById("btn-qb-back-filters")?.addEventListener("click", () => {
    qbState.activeTab = "bank";
    qbState.filters.only_errors = false;
    qbState.filters.list_id = "";
    showQbScreen("filter");
    renderQbFilterPanel();
  });

  document.getElementById("btn-qb-page-prev")?.addEventListener("click", async () => {
    qbState.offset = Math.max(0, qbState.offset - qbState.pageSize);
    await fetchAndShowQbSolver(false);
  });
  document.getElementById("btn-qb-page-next")?.addEventListener("click", async () => {
    if (qbState.offset + qbState.pageSize < qbState.total) {
      qbState.offset += qbState.pageSize;
      await fetchAndShowQbSolver(false);
    }
  });

  document.getElementById("btn-qb-prev")?.addEventListener("click", () => selectQuestionAtIndex(qbState.currentIndex - 1));
  document.getElementById("btn-qb-next")?.addEventListener("click", () => selectQuestionAtIndex(qbState.currentIndex + 1));
  document.getElementById("btn-qb-toggle-all")?.addEventListener("click", () => {
    qbState.showAllStrip = !qbState.showAllStrip;
    renderQbStrip();
  });
  document.getElementById("btn-qb-timer-toggle")?.addEventListener("click", (e) => {
    qbState.timerPaused = !qbState.timerPaused;
    e.target.textContent = qbState.timerPaused ? "▶" : "⏸";
  });
  document.getElementById("btn-qb-toggle-pad")?.addEventListener("click", () => {
    const pane = document.getElementById("qb-scratchpad-pane");
    const ws = document.getElementById("qb-workspace");
    const hidden = pane.classList.toggle("hidden");
    ws.classList.toggle("no-pad", hidden);
    if (!hidden) initScratchpadCanvas();
  });

  document.getElementById("btn-qb-new-list")?.addEventListener("click", showCreateListModal);
  document.getElementById("btn-qb-new-list-tab")?.addEventListener("click", showCreateListModal);
  document.getElementById("btn-qb-print")?.addEventListener("click", printCurrentQuestionList);
  document.getElementById("btn-qb-import")?.addEventListener("click", showImportArchiveModal);
  document.getElementById("btn-qb-tg-import")?.addEventListener("click", () => openTelegramQuestionsImportModal(null));
  document.getElementById("btn-qb-create")?.addEventListener("click", showCreateQuestionModal);

  // Lesson End 5-Pack
  document.getElementById("btn-player-load-5pack")?.addEventListener("click", () => {
    if (state.activeLesson?.id) loadLessonPractice5Pack(state.activeLesson.id);
  });

  // Metas
  document.getElementById("btn-metas-prev-week")?.addEventListener("click", () => {
    if (metasState.weekStart) loadMetasView(shiftISODate(metasState.weekStart, -7));
  });
  document.getElementById("btn-metas-next-week")?.addEventListener("click", () => {
    if (metasState.weekStart) loadMetasView(shiftISODate(metasState.weekStart, 7));
  });
  document.getElementById("btn-metas-add-habit")?.addEventListener("click", showNewHabitModal);
  document.getElementById("btn-metas-add-goal")?.addEventListener("click", showNewGoalModal);
  document.getElementById("btn-metas-side-new")?.addEventListener("click", showNewGoalModal);
}

let _tgQbPollTimer = null;
let _tgQbActiveJobId = null;
let _tgQbWakeLock = null;

async function _acquireScreenWakeLock() {
  try {
    if ("wakeLock" in navigator && !_tgQbWakeLock) {
      _tgQbWakeLock = await navigator.wakeLock.request("screen");
      _tgQbWakeLock.addEventListener("release", () => {
        _tgQbWakeLock = null;
      });
    }
  } catch (_) {}
}

async function _releaseScreenWakeLock() {
  try {
    if (_tgQbWakeLock) {
      await _tgQbWakeLock.release();
      _tgQbWakeLock = null;
    }
  } catch (_) {}
}

function _ensureTgQbBgPill() {
  let pill = document.getElementById("tgqb-bg-pill");
  if (!pill) {
    pill = document.createElement("div");
    pill.id = "tgqb-bg-pill";
    pill.style.cssText =
      "position:fixed;right:18px;bottom:18px;z-index:920;min-width:290px;max-width:390px;" +
      "padding:12px 14px;border-radius:12px;border:1px solid var(--border);background:var(--bg-elevated);" +
      "box-shadow:0 12px 32px rgba(0,0,0,0.42);display:flex;flex-direction:column;gap:8px;";
    document.body.appendChild(pill);
  }
  return pill;
}

function _removeTgQbBgPill() {
  const pill = document.getElementById("tgqb-bg-pill");
  if (pill) pill.remove();
}

function _renderTgQbProgressEverywhere(st) {
  if (!st) return;
  _tgQbActiveJobId = st.job_id || _tgQbActiveJobId;
  const total = Number(st.pdfs_total || 0);
  const done = Number(st.pdfs_done || 0);
  const bDone = Number(st.pdf_batch_done || 0);
  const bTot = Number(st.pdf_batch_total || 0);
  const fractionalDone = done + (bTot > 0 ? Math.min(0.98, bDone / bTot) : 0);
  const pct = total > 0 ? Math.min(100, Math.round((fractionalDone / total) * 100)) : (st.status === "completed" ? 100 : 5);
  const modalOpen = Boolean(document.getElementById("tgqb-progress-panel") && !document.getElementById("tgqb-progress-panel").classList.contains("hidden"));

  // 1) Update modal if it is currently visible
  if (modalOpen) {
    _removeTgQbBgPill();
    const titleEl = document.getElementById("tgqb-prog-title");
    const pctEl = document.getElementById("tgqb-prog-pct");
    const barEl = document.getElementById("tgqb-prog-bar");
    const curEl = document.getElementById("tgqb-prog-current");
    const awakeEl = document.getElementById("tgqb-awake-badge");
    const etaEl = document.getElementById("tgqb-eta-badge");
    if (titleEl) {
      const skipPrev = Number(st.pdfs_skipped_checkpoint || 0);
      const skipTxt = skipPrev > 0 ? ` (${skipPrev} já feitos antes)` : "";
      titleEl.textContent =
        st.status === "completed"
          ? `Importação concluída (${done}/${total} PDFs)`
          : st.status === "cancelled"
          ? `Pausado com progresso salvo (${done}/${total} PDFs)`
          : st.status === "error"
          ? "Erro durante importação"
          : total > 0
          ? `Processando PDF ${Math.min(done + 1, total)} de ${total}${skipTxt}`
          : "Contabilizando todos os PDFs disponíveis...";
    }
    if (pctEl) pctEl.textContent = `${pct}%`;
    if (barEl) barEl.style.width = `${Math.max(4, pct)}%`;
    if (curEl) {
      const speedTxt = st.last_pdf_sec ? ` • último PDF: ${st.last_pdf_sec}s` : "";
      const mdlTxt = st.ai_model ? ` • IA: ${st.ai_model}` : "";
      const batchTxt = bTot > 0 ? ` • Lote ${bDone}/${bTot} (${st.pdf_questions_total || "?"} questões neste PDF)` : "";
      curEl.textContent =
        st.status === "running"
          ? `${st.current_topic ? "Tópico: " + st.current_topic + " • " : ""}${st.current_pdf ? "PDF atual: " + st.current_pdf : st.message || "Processando..."}${batchTxt}${mdlTxt}${speedTxt}`
          : st.message || "";
    }
    if (awakeEl) {
      awakeEl.classList.toggle("hidden", !st.keep_awake_active);
    }
    if (etaEl) {
      if (st.status === "running" && st.eta_label) {
        const finTxt = st.eta_finish_at ? ` • fim ~${st.eta_finish_at}` : "";
        etaEl.textContent = `Previsão: ${st.eta_label}${finTxt}`;
        etaEl.classList.remove("hidden");
      } else {
        etaEl.classList.add("hidden");
      }
    }
    const addedEl = document.getElementById("tgqb-stat-added");
    const enrEl = document.getElementById("tgqb-stat-enriched");
    const dupEl = document.getElementById("tgqb-stat-dup");
    const foundEl = document.getElementById("tgqb-stat-found");
    if (addedEl) addedEl.textContent = `${st.questions_added || 0} novas adicionadas`;
    if (enrEl) enrEl.textContent = `${st.questions_enriched || 0} incrementadas${st.images_added ? ` • ${st.images_added} imagens` : ""}`;
    if (dupEl) dupEl.textContent = `${st.duplicates_skipped || 0} já completas`;
    if (foundEl) foundEl.textContent = `${st.questions_found || 0} analisadas`;

    const syncEl = document.getElementById("tgqb-sync-badge");
    if (syncEl && st.archive_sync && st.archive_sync.rows) {
      syncEl.classList.remove("hidden");
      syncEl.innerHTML = `<span class="badge badge-success">Acervo interno atualizado: ${Number(st.archive_sync.rows).toLocaleString("pt-BR")} questões prontas para atualização (Parquet + version.json)</span>`;
    }

    const recEl = document.getElementById("tgqb-recent-list");
    if (recEl && (st.recent_added || []).length) {
      recEl.innerHTML =
        `<small class="muted" style="font-weight:600;">Últimas questões adicionadas:</small>` +
        st.recent_added
          .slice(0, 6)
          .map(
            (q) =>
              `<div style="font-size:0.78rem;padding:5px 8px;border:1px solid var(--border);border-radius:7px;"><strong>${escapeHtml(q.subject)}</strong> • ${escapeHtml(q.topic || "Geral")}${q.subtopic ? " (" + escapeHtml(q.subtopic) + ")" : ""} — ${escapeHtml(q.exam_name)} ${q.exam_year} • Gabarito: <strong>${escapeHtml(q.correct_option)}</strong></div>`
          )
          .join("");
    }

    const errEl = document.getElementById("tgqb-errors-list");
    if (errEl && (st.errors || []).length) {
      errEl.innerHTML =
        `<small style="color:var(--danger);font-weight:600;">Avisos (${st.errors.length}):</small>` +
        st.errors
          .slice(0, 4)
          .map((e) => `<div style="font-size:0.76rem;color:var(--danger);">${escapeHtml(e)}</div>`)
          .join("");
    }

    const cancelBtn = document.getElementById("tgqb-cancel-btn");
    const bgBtn = document.getElementById("tgqb-bg-btn");
    const doneBtn = document.getElementById("tgqb-done-btn");
    if (st.status !== "running") {
      cancelBtn?.classList.add("hidden");
      bgBtn?.classList.add("hidden");
      doneBtn?.classList.remove("hidden");
    }
  } else {
    // 2) Modal minimized/closed -> render sleek floating background pill!
    const pill = _ensureTgQbBgPill();
    const etaShort = st.status === "running" && st.eta_label && st.eta_label !== "Calculando previsão..." ? ` • ${st.eta_label}` : "";
    const statusLabel =
      st.status === "running"
        ? `2º plano • PDF ${Math.min(done + 1, total || 1)}/${total || "?"}${etaShort}`
        : st.status === "completed"
        ? `Concluído (${done}/${total} PDFs)`
        : st.status === "cancelled"
        ? `Pausado (${done}/${total} PDFs)`
        : "Erro na importação";
    pill.innerHTML = `
      <div class="row space-between align-center gap-xs">
        <strong style="font-size:0.82rem;">${escapeHtml(statusLabel)}</strong>
        <span class="badge" style="font-size:0.72rem;">${pct}%</span>
      </div>
      <div style="height:6px;border-radius:999px;background:var(--border);overflow:hidden;">
        <div style="height:100%;width:${Math.max(4, pct)}%;background:var(--accent);transition:width 0.3s ease;"></div>
      </div>
      <div class="muted" style="font-size:0.75rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
        +${st.questions_added || 0} novas • ${st.questions_enriched || 0} incr.${st.images_added ? ` • ${st.images_added} imgs` : ""} • ${escapeHtml(st.current_pdf || st.message || "")}
      </div>
      <div class="row gap-xs" style="justify-content:flex-end;">
        <button type="button" class="btn btn-xs btn-secondary" id="tgqb-pill-open">Abrir</button>
        ${
          st.status === "running"
            ? `<button type="button" class="btn btn-xs btn-ghost" id="tgqb-pill-pause">Pausar</button>`
            : `<button type="button" class="btn btn-xs btn-primary" id="tgqb-pill-close">Fechar</button>`
        }
      </div>
    `;
    pill.querySelector("#tgqb-pill-open")?.addEventListener("click", () => {
      openTelegramQuestionsImportModal(st);
    });
    pill.querySelector("#tgqb-pill-pause")?.addEventListener("click", async () => {
      try {
        await api(`/api/profiles/${state.profile.id}/questions/telegram-import/${encodeURIComponent(st.job_id)}/cancel`, { method: "POST" });
        toast("Pausando após o PDF atual e salvando progresso...");
      } catch (_) {}
    });
    pill.querySelector("#tgqb-pill-close")?.addEventListener("click", () => {
      _removeTgQbBgPill();
      _tgQbActiveJobId = null;
      loadQuestionsView(false);
    });
  }

  if (st.status !== "running") {
    if (_tgQbPollTimer) {
      clearInterval(_tgQbPollTimer);
      _tgQbPollTimer = null;
    }
    _releaseScreenWakeLock();
    if (st.questions_added > 0 && !st._notifiedDone) {
      st._notifiedDone = true;
      toast(`${st.questions_added} nova(s) questão(ões) adicionada(s) ao Banco!`);
    }
  }
}

function _startTgQbPolling(jobId) {
  _tgQbActiveJobId = jobId;
  if (_tgQbPollTimer) {
    clearInterval(_tgQbPollTimer);
    _tgQbPollTimer = null;
  }
  _tgQbPollTimer = setInterval(async () => {
    if (!state.profile || !_tgQbActiveJobId) {
      clearInterval(_tgQbPollTimer);
      _tgQbPollTimer = null;
      return;
    }
    try {
      const st = await api(`/api/profiles/${state.profile.id}/questions/telegram-import/${encodeURIComponent(_tgQbActiveJobId)}`);
      _renderTgQbProgressEverywhere(st);
    } catch (_) {}
  }, 3000);
}

async function checkActiveTelegramQuestionsJob() {
  if (!state.profile) return;
  try {
    const res = await api(`/api/profiles/${state.profile.id}/questions/telegram-import-active`);
    const job = res?.job;
    if (job && job.status === "running") {
      if (job.keep_awake) _acquireScreenWakeLock();
      _renderTgQbProgressEverywhere(job);
      _startTgQbPolling(job.job_id);
    }
  } catch (_) {}
}

async function openTelegramQuestionsImportModal(existingRunningJob = null) {
  if (!state.profile) return;
  if (!existingRunningJob || typeof existingRunningJob !== "object" || !existingRunningJob.job_id) {
    existingRunningJob = null;
  }

  // If no explicit job passed, check if one is already running in background on the server!
  if (!existingRunningJob) {
    try {
      const activeRes = await api(`/api/profiles/${state.profile.id}/questions/telegram-import-active`);
      if (activeRes?.job && activeRes.job.status === "running") {
        existingRunningJob = activeRes.job;
      }
    } catch (_) {}
  }

  openModal(
    "Importar Questões de PDFs do Telegram (IA)",
    `
    <div id="tgqb-root" class="stack gap-md">
      <div class="row space-between align-center wrap gap-sm" style="padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--bg-elevated);">
        <div id="tgqb-status-badges" class="row gap-xs wrap">
          <span class="badge">Carregando conexão do Telegram e IA...</span>
        </div>
        <button type="button" id="tgqb-open-tg" class="btn btn-xs btn-ghost hidden">Conectar Telegram</button>
      </div>

      <div id="tgqb-config-panel" class="stack gap-md hidden">
        <div class="stack gap-xs">
          <label class="muted" style="font-size:0.82rem;font-weight:600;">1. Escolha o Supergrupo com Tópicos ou Canal</label>
          <input type="text" id="tgqb-dialog-filter" class="input input-sm" placeholder="Filtrar grupo ou canal pelo nome..." />
          <select id="tgqb-dialog-select" class="input" size="5" style="min-height:118px;"></select>
        </div>

        <div id="tgqb-topics-wrap" class="stack gap-xs hidden">
          <div class="row space-between align-center wrap gap-xs">
            <label class="muted" style="font-size:0.82rem;font-weight:600;" id="tgqb-topics-label">2. Selecione os Tópicos do Supergrupo</label>
            <div class="row gap-xs">
              <button type="button" id="tgqb-topics-all" class="btn btn-xs btn-ghost">Selecionar todos</button>
              <button type="button" id="tgqb-topics-none" class="btn btn-xs btn-ghost">Limpar</button>
            </div>
          </div>
          <input type="text" id="tgqb-topic-filter" class="input input-sm" placeholder="Filtrar tópico (ex: Física, Química, ENEM 2025)..." />
          <div id="tgqb-topics-list" style="max-height:190px;overflow-y:auto;border:1px solid var(--border);border-radius:10px;padding:8px;display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:6px;background:var(--bg);"></div>
          <div id="tgqb-topic-preview-box" class="muted" style="font-size:0.78rem;"></div>
        </div>

        <div id="tgqb-direct-preview" class="muted hidden" style="font-size:0.82rem;padding:8px 10px;border:1px solid var(--border);border-radius:8px;"></div>

        <div class="stack gap-sm" style="padding:12px;border:1px solid var(--border);border-radius:10px;background:var(--bg-elevated);">
          <div class="form-row-2">
            <label style="font-size:0.8rem;">
              <span class="muted">Velocidade / Estratégia de Análise</span>
              <select id="tgqb-fast-mode" class="input input-sm" style="margin-top:4px;">
                <option value="turbo" selected>Turbo Híbrido (Recomendado — 10x mais rápido)</option>
                <option value="full_ai">IA Completa Paralela (PDFs escaneados / layout livre)</option>
                <option value="instant_offline">Instantâneo Local (sem IA — centenas de PDFs/min)</option>
              </select>
            </label>
            <label style="font-size:0.8rem;">
              <span class="muted">Modelo Gemini nesta importação (troca automático se bater cota)</span>
              <select id="tgqb-ai-model" class="input input-sm" style="margin-top:4px;">
                <option value="gemini-3.5-flash-lite" selected>gemini-3.5-flash-lite (Maior cota + Ultra-rápido — Recomendado)</option>
                <option value="gemini-4-hydrogen">gemini-4-hydrogen (Rápido e equilibrado)</option>
                <option value="gemini-helium">gemini-helium (Cota limitada: 20 req/dia no gratuito)</option>
                <option value="gemini-4-neon">gemini-4-neon (Alta capacidade — cota reduzida)</option>
                <option value="">Usar modelo padrão do perfil</option>
              </select>
            </label>
          </div>
          <div class="form-row-2">
            <label style="font-size:0.8rem;">
              <span class="muted">Categoria padrão (se não constar no PDF)</span>
              <select id="tgqb-category" class="input input-sm" style="margin-top:4px;">
                <option value="auto">Detectar automaticamente</option>
                <option value="enem">ENEM</option>
                <option value="vestibular">Vestibular Tradicional</option>
                <option value="militar">Carreira Militar</option>
              </select>
            </label>
            <label style="font-size:0.8rem;">
              <span class="muted">Paralelismo da IA (chamadas simultâneas)</span>
              <select id="tgqb-concurrency" class="input input-sm" style="margin-top:4px;">
                <option value="4" selected>4 simultâneas (Recomendado)</option>
                <option value="6">6 simultâneas (Máxima velocidade)</option>
                <option value="2">2 simultâneas (Conservador)</option>
              </select>
            </label>
          </div>
          <small class="muted" id="tgqb-mode-hint">No modo <strong>Turbo Híbrido</strong>, o texto é extraído localmente em milissegundos, duplicatas já existentes no Banco são puladas <strong>antes</strong> de chamar a IA e apenas as questões novas vão em lotes paralelos para gerar resoluções e cálculos passo a passo.</small>
          <div class="stack gap-xs">
            <label style="display:flex;align-items:center;gap:8px;font-size:0.8rem;cursor:pointer;">
              <input type="checkbox" id="tgqb-keep-awake" checked />
              <span>Manter o PC acordado e continuar em segundo plano (impede suspensão automática até terminar)</span>
            </label>
            <label style="display:flex;align-items:center;gap:8px;font-size:0.8rem;cursor:pointer;">
              <input type="checkbox" id="tgqb-skip-done" checked />
              <span>Pular PDFs já processados anteriormente (permite pausar e continuar depois)</span>
            </label>
            <label style="display:flex;align-items:center;gap:8px;font-size:0.8rem;cursor:pointer;">
              <input type="checkbox" id="tgqb-sync-archive" checked />
              <span>Atualizar configurações internas e acervo distribuído (<code>Parquet</code> + <code>version.json</code>) com a nova quantidade de questões</span>
            </label>
          </div>
          <small class="muted">Contabiliza todos os PDFs disponíveis nos tópicos escolhidos e processa 1 PDF por vez (baixo uso de RAM). Nenhuma questão do Banco é removida.</small>
        </div>

        <div class="form-actions">
          <button type="button" class="btn btn-ghost" onclick="closeModal()">Fechar</button>
          <button type="button" id="tgqb-start-btn" class="btn btn-primary" disabled>Contabilizar e Processar Todos os PDFs</button>
        </div>
      </div>

      <div id="tgqb-progress-panel" class="stack gap-md hidden">
        <div class="stack gap-xs" style="padding:14px;border:1px solid var(--border);border-radius:10px;background:var(--bg-elevated);">
          <div class="row space-between align-center wrap gap-xs">
            <strong id="tgqb-prog-title">Contabilizando PDFs disponíveis...</strong>
            <div class="row gap-xs align-center wrap">
              <span class="badge badge-warning hidden" id="tgqb-eta-badge">Previsão: calculando...</span>
              <span class="badge badge-success hidden" id="tgqb-awake-badge">PC acordado (2º plano)</span>
              <span class="badge" id="tgqb-prog-pct">0%</span>
            </div>
          </div>
          <div style="height:8px;border-radius:999px;background:var(--border);overflow:hidden;">
            <div id="tgqb-prog-bar" style="height:100%;width:4%;background:var(--accent);transition:width 0.3s ease;"></div>
          </div>
          <div id="tgqb-prog-current" class="muted" style="font-size:0.82rem;">Lendo tópicos e contabilizando todos os PDFs...</div>
          <div class="row gap-sm wrap" style="margin-top:6px;">
            <span class="badge badge-success" id="tgqb-stat-added">0 novas adicionadas</span>
            <span class="badge badge-warning" id="tgqb-stat-enriched">0 incrementadas</span>
            <span class="badge" id="tgqb-stat-dup">0 já completas</span>
            <span class="badge" id="tgqb-stat-found">0 encontradas</span>
          </div>
          <div id="tgqb-sync-badge" class="hidden" style="margin-top:6px;font-size:0.8rem;"></div>
        </div>
        <div id="tgqb-recent-list" class="stack gap-xs"></div>
        <div id="tgqb-errors-list" class="stack gap-xs"></div>
        <div class="form-actions">
          <button type="button" id="tgqb-bg-btn" class="btn btn-secondary">Continuar em Segundo Plano</button>
          <button type="button" id="tgqb-cancel-btn" class="btn btn-ghost">Pausar e Salvar Progresso</button>
          <button type="button" id="tgqb-done-btn" class="btn btn-primary hidden">Concluir e Atualizar Banco</button>
        </div>
      </div>
    </div>
    `,
    true
  );

  const badgesEl = document.getElementById("tgqb-status-badges");
  const openTgBtn = document.getElementById("tgqb-open-tg");
  const configPanel = document.getElementById("tgqb-config-panel");
  const dialogSelect = document.getElementById("tgqb-dialog-select");
  const dialogFilter = document.getElementById("tgqb-dialog-filter");
  const topicsWrap = document.getElementById("tgqb-topics-wrap");
  const topicsList = document.getElementById("tgqb-topics-list");
  const topicFilter = document.getElementById("tgqb-topic-filter");
  const topicPreviewBox = document.getElementById("tgqb-topic-preview-box");
  const directPreview = document.getElementById("tgqb-direct-preview");
  const fastModeSel = document.getElementById("tgqb-fast-mode");
  const aiModelSel = document.getElementById("tgqb-ai-model");
  const concSel = document.getElementById("tgqb-concurrency");
  const startBtn = document.getElementById("tgqb-start-btn");

  openTgBtn?.addEventListener("click", () => {
    closeModal();
    if (typeof switchView === "function") switchView("telegram");
  });

  let allDialogs = [];
  let currentTopics = [];
  let currentIsForum = false;
  let selectedTopicIds = new Set();

  function renderDialogOptions(query = "") {
    const q = (query || "").trim().toLowerCase();
    const filtered = allDialogs.filter((d) => {
      const label = (d.title || d.name || "").toLowerCase();
      return !q || label.includes(q);
    });
    dialogSelect.innerHTML = filtered
      .map((d) => {
        const label = d.title || d.name || String(d.chat_id);
        const tag = d.is_forum ? "[Fórum c/ Tópicos] " : "[Canal/Grupo] ";
        return `<option value="${escapeHtml(String(d.chat_id))}" data-title="${escapeHtml(label)}">${escapeHtml(tag + label)}</option>`;
      })
      .join("");
    if (!filtered.length) {
      dialogSelect.innerHTML = `<option disabled>Nenhum grupo/canal encontrado para "${escapeHtml(q)}"</option>`;
    }
  }

  function renderTopicCheckboxes(query = "") {
    const q = (query || "").trim().toLowerCase();
    const filtered = currentTopics.filter((t) => !q || (t.title || "").toLowerCase().includes(q));
    if (!filtered.length) {
      topicsList.innerHTML = `<span class="muted" style="font-size:0.8rem;padding:4px;">Nenhum tópico encontrado.</span>`;
      return;
    }
    topicsList.innerHTML = filtered
      .map((t) => {
        const tid = Number(t.topic_id);
        const checked = selectedTopicIds.has(tid) ? "checked" : "";
        return `
          <label style="display:flex;align-items:center;justify-content:space-between;gap:6px;padding:6px 8px;border:1px solid var(--border);border-radius:8px;font-size:0.8rem;cursor:pointer;background:var(--bg-elevated);">
            <span style="display:flex;align-items:center;gap:6px;min-width:0;">
              <input type="checkbox" class="tgqb-topic-chk" value="${tid}" ${checked} />
              <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${escapeHtml(t.title || "")}">${escapeHtml(t.title || "Tópico " + tid)}</span>
            </span>
            <button type="button" class="btn btn-xs btn-ghost tgqb-preview-topic" data-tid="${tid}" style="padding:1px 6px;font-size:0.7rem;">PDFs</button>
          </label>
        `;
      })
      .join("");

    topicsList.querySelectorAll(".tgqb-topic-chk").forEach((chk) => {
      chk.addEventListener("change", () => {
        const tid = Number(chk.value);
        if (chk.checked) selectedTopicIds.add(tid);
        else selectedTopicIds.delete(tid);
        updateStartEnabled();
      });
    });

    topicsList.querySelectorAll(".tgqb-preview-topic").forEach((btn) => {
      btn.addEventListener("click", async (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        const tid = Number(btn.dataset.tid);
        const chatId = dialogSelect.value;
        if (!chatId) return;
        topicPreviewBox.textContent = "Verificando PDFs deste tópico...";
        try {
          const pv = await api(`/api/profiles/${state.profile.id}/questions/telegram-sources/${encodeURIComponent(chatId)}/preview?topic_id=${tid}`);
          const qCount = (pv.question_pdfs || []).length;
          const gCount = (pv.gabarito_pdfs || []).length;
          const donePrev = Number(pv.already_processed_pdfs || 0);
          const sampleNames = (pv.question_pdfs || []).slice(0, 4).map((p) => p.filename).join(" • ");
          topicPreviewBox.innerHTML = `<strong>${qCount} PDF(s) de questões</strong>${donePrev ? ` (${donePrev} já processado(s) antes, ${Math.max(0, qCount - donePrev)} restante(s))` : ""} e <strong>${gCount} PDF(s) de gabarito</strong> neste tópico.${sampleNames ? `<br/><span class="muted">Ex.: ${escapeHtml(sampleNames)}</span>` : ""}`;
        } catch (err) {
          topicPreviewBox.textContent = `Erro ao inspecionar tópico: ${err.message || err}`;
        }
      });
    });
  }

  function updateStartEnabled() {
    const hasChat = Boolean(dialogSelect.value);
    if (!hasChat) {
      startBtn.disabled = true;
      return;
    }
    if (currentIsForum) {
      startBtn.disabled = selectedTopicIds.size === 0;
      const lbl = document.getElementById("tgqb-topics-label");
      if (lbl) lbl.textContent = `2. Selecione os Tópicos do Supergrupo (${selectedTopicIds.size} selecionado(s))`;
    } else {
      startBtn.disabled = false;
    }
  }

  function attachProgressView(jobObj) {
    configPanel.classList.add("hidden");
    const progPanel = document.getElementById("tgqb-progress-panel");
    progPanel.classList.remove("hidden");
    const jobId = jobObj.job_id;
    const cancelBtn = document.getElementById("tgqb-cancel-btn");
    const bgBtn = document.getElementById("tgqb-bg-btn");
    const doneBtn = document.getElementById("tgqb-done-btn");

    if (bgBtn) {
      bgBtn.classList.remove("hidden");
      bgBtn.onclick = () => {
        closeModal();
        _renderTgQbProgressEverywhere(jobObj);
        toast("Importação continuando em segundo plano (acompanhe no canto inferior direito).");
      };
    }
    if (cancelBtn) {
      cancelBtn.classList.remove("hidden");
      cancelBtn.disabled = false;
      cancelBtn.textContent = "Pausar e Salvar Progresso";
      cancelBtn.onclick = async () => {
        cancelBtn.disabled = true;
        cancelBtn.textContent = "Pausando...";
        try {
          await api(`/api/profiles/${state.profile.id}/questions/telegram-import/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
        } catch (_) {}
      };
    }
    if (doneBtn) {
      doneBtn.classList.add("hidden");
      doneBtn.onclick = async () => {
        _removeTgQbBgPill();
        _tgQbActiveJobId = null;
        closeModal();
        await loadQuestionsView(false);
      };
    }

    if (jobObj.keep_awake && jobObj.status === "running") {
      _acquireScreenWakeLock();
    }
    _renderTgQbProgressEverywhere(jobObj);
    if (jobObj.status === "running") {
      _startTgQbPolling(jobId);
    }
  }

  if (existingRunningJob) {
    badgesEl.innerHTML = `<span class="badge badge-success">Importação em andamento em segundo plano</span>`;
    attachProgressView(existingRunningJob);
    return;
  }

  try {
    const src = await api(`/api/profiles/${state.profile.id}/questions/telegram-sources`);
    const badges = [];
    if (src.telegram_authorized) {
      badges.push(`<span class="badge badge-success">Telegram conectado${src.telegram_user ? ": " + escapeHtml(src.telegram_user) : ""}</span>`);
    } else {
      badges.push(`<span class="badge badge-warning">Telegram não conectado</span>`);
      openTgBtn?.classList.remove("hidden");
    }
    if (src.ai_configured) {
      badges.push(`<span class="badge badge-success">IA Gemini ativa (perfil: ${escapeHtml(src.ai_model)})</span>`);
    } else {
      badges.push(`<span class="badge badge-warning">Sem chave Gemini — modo Instantâneo Local</span>`);
      if (fastModeSel) fastModeSel.value = "instant_offline";
    }
    badgesEl.innerHTML = badges.join("");

    if (!src.telegram_authorized) {
      badgesEl.insertAdjacentHTML(
        "afterend",
        `<p class="muted" style="margin:6px 0 0;font-size:0.82rem;width:100%;">Conecte sua conta na aba <strong>Nuvem do Telegram</strong> primeiro para analisar seu supergrupo de questões.</p>`
      );
      return;
    }

    allDialogs = src.dialogs || [];
    configPanel.classList.remove("hidden");
    renderDialogOptions("");
  } catch (err) {
    badgesEl.innerHTML = `<span class="badge badge-danger">Erro ao consultar Telegram: ${escapeHtml(err.message || String(err))}</span>`;
    return;
  }

  dialogFilter?.addEventListener("input", () => renderDialogOptions(dialogFilter.value));
  topicFilter?.addEventListener("input", () => renderTopicCheckboxes(topicFilter.value));

  document.getElementById("tgqb-topics-all")?.addEventListener("click", () => {
    currentTopics.forEach((t) => selectedTopicIds.add(Number(t.topic_id)));
    renderTopicCheckboxes(topicFilter.value);
    updateStartEnabled();
  });
  document.getElementById("tgqb-topics-none")?.addEventListener("click", () => {
    selectedTopicIds.clear();
    renderTopicCheckboxes(topicFilter.value);
    updateStartEnabled();
  });

  dialogSelect.addEventListener("change", async () => {
    const chatId = dialogSelect.value;
    if (!chatId) return;
    currentTopics = [];
    selectedTopicIds.clear();
    currentIsForum = false;
    topicsWrap.classList.add("hidden");
    directPreview.classList.remove("hidden");
    directPreview.textContent = "Inspecionando tópicos e PDFs do grupo selecionado...";
    topicPreviewBox.textContent = "";
    updateStartEnabled();

    try {
      const pv = await api(`/api/profiles/${state.profile.id}/questions/telegram-sources/${encodeURIComponent(chatId)}/preview`);
      currentIsForum = Boolean(pv.is_forum);
      if (currentIsForum) {
        directPreview.classList.add("hidden");
        currentTopics = pv.topics || [];
        topicsWrap.classList.remove("hidden");
        renderTopicCheckboxes("");
        topicPreviewBox.textContent = `Supergrupo com ${currentTopics.length} tópico(s). Marque os tópicos desejados ou clique em "PDFs" para pré-visualizar.`;
      } else {
        topicsWrap.classList.add("hidden");
        const qCount = (pv.question_pdfs || []).length;
        const gCount = (pv.gabarito_pdfs || []).length;
        directPreview.classList.remove("hidden");
        directPreview.innerHTML = `Canal/Grupo direto: <strong>${qCount} PDF(s) de questões</strong> e <strong>${gCount} PDF(s) de gabarito</strong> encontrados.`;
      }
      updateStartEnabled();
    } catch (err) {
      directPreview.classList.remove("hidden");
      directPreview.textContent = `Erro ao ler grupo: ${err.message || err}`;
    }
  });

  startBtn.addEventListener("click", async () => {
    const chatId = dialogSelect.value;
    if (!chatId) return;
    const selectedOpt = dialogSelect.options[dialogSelect.selectedIndex];
    const chatName = selectedOpt?.dataset?.title || "";
    const fastMode = fastModeSel?.value || "turbo";
    const aiModel = aiModelSel?.value ?? "gemini-helium";
    const concurrency = Number(concSel?.value || 4) || 4;
    const skipProcessed = Boolean(document.getElementById("tgqb-skip-done")?.checked);
    const syncArchive = Boolean(document.getElementById("tgqb-sync-archive")?.checked);
    const keepAwake = Boolean(document.getElementById("tgqb-keep-awake")?.checked);

    startBtn.disabled = true;
    try {
      const job = await api(`/api/profiles/${state.profile.id}/questions/telegram-import`, {
        method: "POST",
        body: {
          chat_id: chatId,
          chat_name: chatName,
          topic_ids: currentIsForum ? Array.from(selectedTopicIds) : [],
          use_ai: fastMode !== "instant_offline",
          fast_mode: fastMode,
          ai_model: aiModel,
          concurrency,
          max_pdfs: 0,
          skip_processed: skipProcessed,
          sync_internal_archive: syncArchive,
          keep_awake: keepAwake,
          default_exam_category: document.getElementById("tgqb-category").value || "auto",
        },
      });
      attachProgressView(job);
    } catch (err) {
      startBtn.disabled = false;
      toast(`Erro ao iniciar importação: ${err.message || err}`, "error");
    }
  });
}

window.MedInteliHub = {
  renderXpSidebar,
  openXpMedalsModal,
  loadQuestionsView,
  openTelegramQuestionsImportModal,
  resetLessonPracticePanel,
  loadLessonPractice5Pack,
  loadMetasView,
  openOrganizeCourseModal,
  checkAppUpdates,
  openUpdatesModal,
  openFeedbackModal,
  openEditalModal,
  bindHubEvents,
};

bindHubEvents();
