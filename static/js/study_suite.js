/* Legacy Study Suite:
 * 1) Cronograma por Ciclos (blocos 1h) & Rotina Geral com Data-Alvo + Fase Revisão Final
 * 2) Flashcards de Comentário Pós-Aula / Lacunas (offline inteligente + Gemini opcional)
 * 3) Seção Métodos (Técnica Pomodoro + Técnica Feynman) integrada a Aulas, Questões e Biblioteca
 * 4) Biblioteca PDF/EPUB (Estudos vs Leitura Geral, capítulos lado a lado, busca/autor, leitor + progresso, Telegram owner-only)
 */
(function () {
  "use strict";

  // =========================================================================
  // 1. CRONOGRAMA — CICLO DE ESTUDOS (BLOCOS 1H) & ROTINA GERAL
  // =========================================================================

  const cycleState = {
    mode: "ciclo", // 'ciclo' | 'rotina'
    data: null,
    lastFeasibility: null,
  };

  function setScheduleModeUI(mode) {
    cycleState.mode = mode === "rotina" ? "rotina" : "ciclo";
    document.querySelectorAll("#sched-mode-tabs .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.schedMode === cycleState.mode);
    });
    const cycleEl = document.getElementById("schedule-cycle-panel");
    const routineEl = document.getElementById("schedule-routine-panel");
    if (cycleEl) cycleEl.classList.toggle("hidden", cycleState.mode !== "ciclo");
    if (routineEl) routineEl.classList.toggle("hidden", cycleState.mode !== "rotina");
  }

  function renderCycleBlocksGrouped(subject) {
    const total = Number(subject.sessions_total || 0);
    const done = Number(subject.sessions_completed || 0);
    if (total <= 0) {
      return `<small class="muted">Reservada para a Revisão de Fim de Ano</small>`;
    }
    const groups = [];
    for (let start = 0; start < total; start += 5) {
      const end = Math.min(total, start + 5);
      const btns = [];
      for (let i = start; i < end; i++) {
        const filled = i < done;
        btns.push(
          `<button type="button" class="cycle-block-btn ${filled ? "is-filled" : ""}" data-cycle-subj="${subject.id}" data-cycle-idx="${i}" title="Sessão ${i + 1} de ${total} (1h) — clique para marcar/desmarcar" aria-label="Sessão ${i + 1} de ${escapeHtml(subject.subject_name)}"></button>`
        );
      }
      groups.push(`<div class="cycle-block-group">${btns.join("")}</div>`);
    }
    return `<div class="cycle-blocks-wrap">${groups.join("")}</div>`;
  }

  function renderScheduleCyclePanel() {
    const container = document.getElementById("schedule-cycle-panel");
    if (!container) return;
    const info = cycleState.data;
    const cycle = info?.active_cycle || null;
    const btnReview = document.getElementById("btn-cycle-switch-review");
    const btnNextRound = document.getElementById("btn-cycle-next-round");

    if (!cycle) {
      if (btnReview) btnReview.classList.add("hidden");
      if (btnNextRound) btnNextRound.classList.add("hidden");
      container.innerHTML = `
        <div class="card" style="padding:22px;text-align:center;">
          <h3 style="margin:0 0 6px;">Monte seu Ciclo de Estudos em Blocos de 1h</h3>
          <p class="muted" style="max-width:620px;margin:0 auto 14px;">
            Distribua blocos de 1 hora automaticamente conforme seu tempo disponível, tamanho real dos seus cursos,
            peso da matéria na vaga almejada e dificuldade. Você também pode deixar matérias que já domina para a
            <strong>Revisão de Fim de Ano</strong> ou usar o <strong>Cronograma Geral (Rotina)</strong> com data-alvo!
          </p>
          <button type="button" class="btn btn-primary" id="btn-empty-start-cycle">Montar Ciclo / Rotina Agora</button>
        </div>
      `;
      document.getElementById("btn-empty-start-cycle")?.addEventListener("click", () => openCycleBuilderModal());
      return;
    }

    const isReviewPhase = cycle.phase === "review";
    if (btnReview) {
      btnReview.classList.remove("hidden");
      btnReview.textContent = isReviewPhase ? "Voltar ao Estudo Anual" : "Ativar Revisão de Fim de Ano";
    }
    if (btnNextRound) {
      btnNextRound.classList.remove("hidden");
    }

    const subjects = cycle.subjects || [];
    const activeSubjects = subjects.filter((s) => !s.is_mastered_deferred || isReviewPhase);
    const deferredSubjects = isReviewPhase ? [] : subjects.filter((s) => s.is_mastered_deferred);

    const feasHtml = cycleState.lastFeasibility
      ? `<div class="card" style="padding:12px 16px;border-color:${cycleState.lastFeasibility.sufficient ? "var(--success)" : "var(--warning, #eab308)"};">
          <strong>Análise de Suficiência da Data-Alvo:</strong>
          <div style="font-size:0.86rem;margin-top:4px;">${escapeHtml(cycleState.lastFeasibility.message)}</div>
        </div>`
      : "";

    const phaseBadge = isReviewPhase
      ? `<span class="badge badge-success">Fase: Revisão de Fim de Ano (${cycle.review_weekly_hours}h/sem)</span>`
      : `<span class="badge">Estudo Anual • Volta #${cycle.round_number || 1} (${cycle.weekly_hours}h/sem)</span>`;

    const datesInfo = [];
    if (cycle.content_end_date) datesInfo.push(`Término das aulas: ${escapeHtml(cycle.content_end_date)}`);
    if (cycle.exam_date) datesInfo.push(`Prova: ${escapeHtml(cycle.exam_date)}`);

    container.innerHTML = `
      ${feasHtml}
      <div class="card cycle-summary-bar">
        <div class="row gap-sm align-center wrap">
          ${phaseBadge}
          <span class="muted" style="font-size:0.84rem;">
            ${cycle.completed_sessions || 0} / ${cycle.total_sessions || 0} sessões de 1h concluídas (${cycle.progress_percent || 0}%)
          </span>
          ${datesInfo.length ? `<small class="muted">• ${datesInfo.join(" • ")}</small>` : ""}
        </div>
        <div style="min-width:160px;flex:0 1 220px;">
          <div class="progress-bar" style="height:7px;">
            <div class="progress-fill" style="width:${cycle.progress_percent || 0}%;"></div>
          </div>
        </div>
      </div>

      <div class="cycle-cards-grid">
        ${activeSubjects
          .map(
            (s) => `
          <div class="cycle-subject-card">
            <div class="cycle-subject-head">
              <div>
                <h3 class="cycle-subject-title">${escapeHtml(s.subject_name)}</h3>
                <div class="cycle-subject-meta">${s.sessions_total} SESSÕES (1H)${s.is_prioritized ? " • PRIORITÁRIA" : ""}${s.is_mastered_deferred && isReviewPhase ? " • REATIVADA NA REVISÃO" : ""}</div>
              </div>
              <span class="cycle-pct-pill ${s.progress_percent >= 100 ? "is-done" : ""}">${s.progress_percent}%</span>
            </div>
            ${renderCycleBlocksGrouped(s)}
            <div class="cycle-subject-foot">
              <span>Peso: ${s.weight}/5 • Dif.: ${s.difficulty}/5${s.course_hours ? ` • Curso: ${s.course_hours}h` : ""}</span>
              <span>${s.sessions_completed}/${s.sessions_total}h</span>
            </div>
          </div>`
          )
          .join("")}
      </div>

      ${
        deferredSubjects.length
          ? `
        <div class="card" style="padding:14px 16px;">
          <div class="row space-between align-center wrap gap-sm" style="margin-bottom:10px;">
            <div>
              <strong>Matérias Dominadas — Reservadas para Revisão de Fim de Ano (${deferredSubjects.length})</strong>
              <div class="muted" style="font-size:0.8rem;">Ficam fora do estudo anual e entram automaticamente quando você ativar a Revisão de Fim de Ano com carga horária reforçada.</div>
            </div>
            <button type="button" class="btn btn-xs btn-secondary" id="btn-activate-review-inline">Ativar Revisão Final</button>
          </div>
          <div class="row gap-xs wrap">
            ${deferredSubjects.map((s) => `<span class="badge">${escapeHtml(s.subject_name)} (Peso ${s.weight}/5)</span>`).join("")}
          </div>
        </div>`
          : ""
      }
    `;

    container.querySelectorAll(".cycle-block-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!state.profile) return;
        const sid = Number(btn.dataset.cycleSubj);
        const idx = Number(btn.dataset.cycleIdx);
        try {
          const res = await api(`/api/profiles/${state.profile.id}/study-cycle/subjects/${sid}/toggle`, {
            method: "POST",
            body: { session_index: idx },
          });
          cycleState.data.active_cycle = res.cycle;
          renderScheduleCyclePanel();
          if (window.MedInteliHub?.refreshXpSidebar) window.MedInteliHub.refreshXpSidebar();
        } catch (err) {
          toast(err.message, true);
        }
      });
    });

    document.getElementById("btn-activate-review-inline")?.addEventListener("click", () => toggleCyclePhase());
  }

  async function loadScheduleCyclePanel() {
    if (!state.profile) return;
    try {
      cycleState.data = await api(`/api/profiles/${state.profile.id}/study-cycle`);
      if (cycleState.data?.active_cycle?.mode) {
        setScheduleModeUI(cycleState.data.active_cycle.mode);
      } else {
        setScheduleModeUI(cycleState.mode);
      }
      renderScheduleCyclePanel();
    } catch (err) {
      console.error("Erro ao carregar ciclo de estudos:", err);
    }
  }

  async function toggleCyclePhase() {
    if (!state.profile || !cycleState.data?.active_cycle) return;
    const cur = cycleState.data.active_cycle;
    const nextPhase = cur.phase === "review" ? "annual" : "review";
    try {
      const res = await api(`/api/profiles/${state.profile.id}/study-cycle/build`, {
        method: "POST",
        body: {
          mode: cur.mode || "ciclo",
          phase: nextPhase,
          weekly_hours: cur.weekly_hours || 20,
          review_weekly_hours: cur.review_weekly_hours || 28,
          content_end_date: cur.content_end_date || "",
          exam_date: cur.exam_date || "",
          enable_post_date_review: cur.enable_post_date_review,
          weekday_hours: cur.config?.weekday_hours || {},
          also_generate_routine: false,
          subjects: (cur.subjects || []).map((s) => ({
            subject_name: s.subject_name,
            course_id: s.course_id,
            weight: s.weight,
            difficulty: s.difficulty,
            course_hours: s.course_hours,
            is_mastered_deferred: s.is_mastered_deferred,
            is_prioritized: s.is_prioritized,
          })),
        },
      });
      cycleState.data.active_cycle = res.cycle;
      cycleState.lastFeasibility = res.feasibility;
      renderScheduleCyclePanel();
      toast(
        nextPhase === "review"
          ? "Fase de Revisão de Fim de Ano ativada! Matérias dominadas reintegradas."
          : "Voltou ao Ciclo de Estudo Anual."
      );
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function openCycleBuilderModal() {
    if (!state.profile) return;
    const info = await api(`/api/profiles/${state.profile.id}/study-cycle`);
    cycleState.data = info;
    const cur = info.active_cycle;
    const baseSubjects = cur?.subjects?.length ? cur.subjects : info.suggested_subjects || [];
    const wh = cur?.config?.weekday_hours || { 0: 3, 1: 3, 2: 3, 3: 3, 4: 3, 5: 3, 6: 0 };
    const dayLabels = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];

    const rowsState = baseSubjects.map((s) => ({
      subject_name: s.subject_name,
      course_id: s.course_id || null,
      weight: Number(s.weight || 3),
      difficulty: Number(s.difficulty || 3),
      course_hours: Number(s.course_hours || 10),
      is_mastered_deferred: Boolean(s.is_mastered_deferred),
      is_prioritized: Boolean(s.is_prioritized),
    }));

    openModal(
      "Configurar Ciclo de Estudos (1h) & Cronograma Geral",
      `
      <form id="form-cycle-builder" class="form-grid" style="max-height:76vh;overflow-y:auto;padding-right:4px;">
        <div class="grid-2">
          <label>Modo Principal
            <select id="cb-mode" class="input">
              <option value="ciclo" ${(cur?.mode || cycleState.mode) === "ciclo" ? "selected" : ""}>Ciclo de Estudos (Blocos de 1h)</option>
              <option value="rotina" ${(cur?.mode || cycleState.mode) === "rotina" ? "selected" : ""}>Cronograma Geral (Rotina Semanal com Datas)</option>
            </select>
          </label>
          <label>Fase Atual
            <select id="cb-phase" class="input">
              <option value="annual" ${(cur?.phase || "annual") === "annual" ? "selected" : ""}>Estudo Anual (exclui matérias dominadas)</option>
              <option value="review" ${cur?.phase === "review" ? "selected" : ""}>Revisão de Fim de Ano (inclui dominadas + carga maior)</option>
            </select>
          </label>
        </div>

        <div class="grid-2">
          <label>Carga horária semanal de estudo (horas = blocos de 1h)
            <input type="number" id="cb-weekly-hours" class="input" min="2" max="100" step="1" value="${Math.round(cur?.weekly_hours || info.weekly_hours || 20)}" />
          </label>
          <label>Carga horária semanal na Revisão de Fim de Ano
            <input type="number" id="cb-review-hours" class="input" min="2" max="100" step="1" value="${Math.round(cur?.review_weekly_hours || Math.max(24, (cur?.weekly_hours || info.weekly_hours || 20) + 6))}" />
          </label>
        </div>

        <div class="grid-2">
          <label>Data-alvo para concluir as aulas (opcional)
            <input type="date" id="cb-content-end" class="input" value="${escapeHtml(cur?.content_end_date || "")}" />
          </label>
          <label>Data prevista da prova (opcional)
            <input type="date" id="cb-exam-date" class="input" value="${escapeHtml(cur?.exam_date || info.exam_date || "")}" />
          </label>
        </div>

        <label class="row gap-xs align-center" style="font-size:0.84rem;cursor:pointer;">
          <input type="checkbox" id="cb-post-review" ${cur?.enable_post_date_review !== false ? "checked" : ""} />
          <span>Após a data-alvo das aulas, entrar automaticamente no modo <strong>Somente Revisão</strong> (reincorporando matérias já dominadas)</span>
        </label>

        <div>
          <strong style="font-size:0.84rem;">Dias predeterminados para assistir aulas (horas por dia da semana)</strong>
          <div style="display:grid;grid-template-columns:repeat(7,1fr);gap:6px;margin-top:6px;">
            ${dayLabels
              .map(
                (lbl, idx) => `
              <label style="font-size:0.75rem;text-align:center;">${lbl}
                <input type="number" class="input input-sm cb-wd-hour" data-wd="${idx}" min="0" max="14" step="0.5" value="${wh[idx] ?? (idx < 6 ? 3 : 0)}" style="text-align:center;padding:6px 4px;" />
              </label>`
              )
              .join("")}
          </div>
        </div>

        <div>
          <div class="row space-between align-center" style="margin-bottom:6px;">
            <strong style="font-size:0.88rem;">Matérias, Cursos, Pesos e Domínio</strong>
            <button type="button" id="btn-cb-add-row" class="btn btn-xs btn-secondary">+ Adicionar Matéria</button>
          </div>
          <small class="muted block" style="margin-bottom:8px;">
            Defina o <strong>Peso</strong> na prova/vaga (1–5), sua <strong>Dificuldade</strong> (1–5), priorize cursos desejados ou marque <strong>Já domino</strong> para deixar para a revisão final.
          </small>
          <div id="cb-subjects-list" class="stack gap-xs"></div>
        </div>

        <label class="row gap-xs align-center" style="font-size:0.84rem;cursor:pointer;">
          <input type="checkbox" id="cb-also-routine" />
          <span>Também gerar/atualizar as tarefas diárias na aba Cronograma Geral (Rotina)</span>
        </label>

        <div class="form-actions">
          <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
          <button type="submit" class="btn btn-primary" id="btn-cb-submit">Construir Ciclo / Cronograma</button>
        </div>
      </form>
      `
    );

    const listEl = document.getElementById("cb-subjects-list");

    function renderRows() {
      listEl.innerHTML = rowsState
        .map(
          (r, i) => `
        <div class="card" style="padding:10px 12px;display:grid;grid-template-columns:1.5fr 72px 72px 76px auto auto auto;gap:8px;align-items:center;">
          <input type="text" class="input input-sm cb-r-name" data-i="${i}" value="${escapeHtml(r.subject_name)}" placeholder="Matéria" />
          <label style="font-size:0.7rem;">Peso
            <input type="number" class="input input-sm cb-r-weight" data-i="${i}" min="1" max="5" value="${r.weight}" />
          </label>
          <label style="font-size:0.7rem;">Dif.
            <input type="number" class="input input-sm cb-r-diff" data-i="${i}" min="1" max="5" value="${r.difficulty}" />
          </label>
          <label style="font-size:0.7rem;">Curso(h)
            <input type="number" class="input input-sm cb-r-hrs" data-i="${i}" min="0" max="2000" step="1" value="${Math.round(r.course_hours)}" />
          </label>
          <label style="font-size:0.72rem;display:flex;align-items:center;gap:4px;white-space:nowrap;" title="Priorizar este curso/matéria">
            <input type="checkbox" class="cb-r-prio" data-i="${i}" ${r.is_prioritized ? "checked" : ""} /> Priorizar
          </label>
          <label style="font-size:0.72rem;display:flex;align-items:center;gap:4px;white-space:nowrap;" title="Já domino: deixa fora do estudo anual e inclui na Revisão de Fim de Ano">
            <input type="checkbox" class="cb-r-def" data-i="${i}" ${r.is_mastered_deferred ? "checked" : ""} /> Já domino
          </label>
          <button type="button" class="btn btn-xs btn-ghost cb-r-del" data-i="${i}" title="Remover">✕</button>
        </div>`
        )
        .join("");

      listEl.querySelectorAll(".cb-r-name").forEach((el) => el.addEventListener("input", () => { rowsState[Number(el.dataset.i)].subject_name = el.value; }));
      listEl.querySelectorAll(".cb-r-weight").forEach((el) => el.addEventListener("change", () => { rowsState[Number(el.dataset.i)].weight = Number(el.value) || 3; }));
      listEl.querySelectorAll(".cb-r-diff").forEach((el) => el.addEventListener("change", () => { rowsState[Number(el.dataset.i)].difficulty = Number(el.value) || 3; }));
      listEl.querySelectorAll(".cb-r-hrs").forEach((el) => el.addEventListener("change", () => { rowsState[Number(el.dataset.i)].course_hours = Number(el.value) || 0; }));
      listEl.querySelectorAll(".cb-r-prio").forEach((el) => el.addEventListener("change", () => { rowsState[Number(el.dataset.i)].is_prioritized = el.checked; }));
      listEl.querySelectorAll(".cb-r-def").forEach((el) => el.addEventListener("change", () => { rowsState[Number(el.dataset.i)].is_mastered_deferred = el.checked; }));
      listEl.querySelectorAll(".cb-r-del").forEach((el) => el.addEventListener("click", () => {
        rowsState.splice(Number(el.dataset.i), 1);
        renderRows();
      }));
    }

    renderRows();
    document.getElementById("btn-cb-add-row")?.addEventListener("click", () => {
      rowsState.push({ subject_name: "", course_id: null, weight: 3, difficulty: 3, course_hours: 15, is_mastered_deferred: false, is_prioritized: false });
      renderRows();
    });

    document.getElementById("form-cycle-builder")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const validSubjects = rowsState.filter((r) => (r.subject_name || "").trim());
      if (!validSubjects.length) {
        toast("Adicione pelo menos uma matéria ao ciclo.", true);
        return;
      }
      const weekday_hours = {};
      document.querySelectorAll(".cb-wd-hour").forEach((el) => {
        weekday_hours[el.dataset.wd] = Number(el.value) || 0;
      });
      const mode = document.getElementById("cb-mode").value;
      const alsoRoutine = Boolean(document.getElementById("cb-also-routine")?.checked) || mode === "rotina";
      const btn = document.getElementById("btn-cb-submit");
      btn.disabled = true;
      btn.textContent = "Calculando...";
      try {
        const res = await api(`/api/profiles/${state.profile.id}/study-cycle/build`, {
          method: "POST",
          body: {
            mode,
            phase: document.getElementById("cb-phase").value,
            weekly_hours: Number(document.getElementById("cb-weekly-hours").value) || 20,
            review_weekly_hours: Number(document.getElementById("cb-review-hours").value) || 28,
            content_end_date: document.getElementById("cb-content-end").value || "",
            exam_date: document.getElementById("cb-exam-date").value || "",
            enable_post_date_review: Boolean(document.getElementById("cb-post-review")?.checked),
            weekday_hours,
            also_generate_routine: alsoRoutine,
            clear_existing: true,
            subjects: validSubjects,
          },
        });
        cycleState.data.active_cycle = res.cycle;
        cycleState.lastFeasibility = res.feasibility;
        closeModal();
        setScheduleModeUI(mode);
        renderScheduleCyclePanel();
        if (alsoRoutine && typeof loadScheduleView === "function") {
          await loadScheduleView();
        }
        toast(
          mode === "rotina"
            ? `Rotina gerada: ${res.routine?.created_content_items || 0} blocos de aula + ${res.routine?.created_review_items || 0} de revisão!`
            : `Ciclo montado com ${res.cycle.total_sessions} sessões de 1h!`
        );
      } catch (err) {
        toast(err.message, true);
        btn.disabled = false;
        btn.textContent = "Construir Ciclo / Cronograma";
      }
    });
  }

  // =========================================================================
  // 2. FLASHCARDS BASEADOS EM COMENTÁRIO PÓS-AULA / LACUNAS
  // =========================================================================

  async function generateFlashcardsFromGapsFlow(gapsText, lessonId, topicTitle, useAi = false) {
    if (!state.profile) return;
    const text = String(gapsText || "").trim();
    if (text.length < 6) {
      toast("Escreva ao menos uma lacuna ou dúvida antes de gerar os flashcards.", true);
      return null;
    }
    const res = await api(`/api/profiles/${state.profile.id}/flashcards/from-gaps`, {
      method: "POST",
      body: {
        lesson_id: lessonId || null,
        topic_title: topicTitle || "",
        gaps_comment: text,
        use_ai: Boolean(useAi),
        count: 8,
      },
    });
    toast(`${res.created_count} flashcard(s) criado(s) das suas lacunas${res.used_ai ? " (com IA Gemini)" : " (modo local)"}!`);
    if (res.flashcards?.length && typeof openFlashcardsStudyModal === "function") {
      openFlashcardsStudyModal(res.flashcards, `Flashcards das Lacunas (${topicTitle || "Revisão"})`);
    }
    return res;
  }

  function openGapsFlashcardsModal(defaultTopic = "", defaultLessonId = null, defaultGaps = "") {
    if (!state.profile) return;
    openModal(
      "Criar Flashcards a partir de Lacunas & Dúvidas",
      `
      <form id="form-gaps-fc-modal" class="form-grid">
        <div class="card" style="padding:10px 12px;font-size:0.82rem;">
          <strong>Boas práticas para memorização eficiente:</strong>
          <div class="muted" style="margin-top:4px;">
            • <strong>1 ideia por linha</strong> (cartões curtos e diretos).<br/>
            • Use <code>{{termo}}</code> para criar lacunas automáticas (ex: <em>O DNA se replica na fase {{S da interfase}}</em>).<br/>
            • Escreva comparações (<em>Confundo X com Y</em>) ou definições (<em>Termo: explicação</em>). Funciona <strong>sem IA</strong> ou com Gemini!
          </div>
        </div>
        <label>Tema ou Aula
          <input type="text" id="gfc-topic" class="input" value="${escapeHtml(defaultTopic)}" placeholder="Ex: Termodinâmica, Crase, Direito Constitucional..." />
        </label>
        <label>Suas Lacunas / Comentário Pós-Aula (1 por linha)
          <textarea id="gfc-text" class="input" rows="5" required placeholder="Ex:&#10;Confundo processo isotérmico com adiabático&#10;A fórmula do trabalho gasoso isobárico é {{W = P · ΔV}}&#10;Não entendi quando usar crase antes de pronomes possessivos">${escapeHtml(defaultGaps)}</textarea>
        </label>
        <label class="row gap-xs align-center" style="font-size:0.84rem;cursor:pointer;">
          <input type="checkbox" id="gfc-use-ai" />
          <span>Usar IA Gemini para lapidar perguntas/respostas (opcional)</span>
        </label>
        <div class="form-actions">
          <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
          <button type="submit" class="btn btn-primary" id="btn-gfc-go">Gerar Flashcards das Lacunas</button>
        </div>
      </form>
      `
    );

    document.getElementById("form-gaps-fc-modal")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("btn-gfc-go");
      btn.disabled = true;
      btn.textContent = "Gerando...";
      try {
        const res = await generateFlashcardsFromGapsFlow(
          document.getElementById("gfc-text").value,
          defaultLessonId,
          document.getElementById("gfc-topic").value.trim(),
          Boolean(document.getElementById("gfc-use-ai")?.checked)
        );
        if (res) {
          closeModal();
          if (state.currentView === "reviews" && window.MedInteliExtras?.loadReviewsView) {
            await window.MedInteliExtras.loadReviewsView();
          }
        }
      } catch (err) {
        toast(err.message, true);
        btn.disabled = false;
        btn.textContent = "Gerar Flashcards das Lacunas";
      }
    });
  }

  // =========================================================================
  // 3. MÉTODOS DE ESTUDO — POMODORO & FEYNMAN (COM DOCK EM AULAS E QUESTÕES)
  // =========================================================================

  const pomo = {
    focusMin: 25,
    shortBreakMin: 5,
    longBreakMin: 15,
    phase: "focus", // 'focus' | 'short_break' | 'long_break'
    completedInCycle: 0,
    remainingSec: 25 * 60,
    running: false,
    timerId: null,
    contextKind: "methods",
    contextTitle: "",
    dockVisible: false,
  };

  function formatMMSS(sec) {
    const s = Math.max(0, Math.floor(sec));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  function playGentleChime() {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const ctx = new Ctx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(660, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(880, ctx.currentTime + 0.18);
      gain.gain.setValueAtTime(0.08, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.5);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.52);
    } catch {}
  }

  function renderPomodoroUI() {
    const clockStr = formatMMSS(pomo.remainingSec);
    const phaseText =
      pomo.phase === "focus"
        ? `FOCO PROFUNDO • BLOCO ${(pomo.completedInCycle % 4) + 1} DE 4`
        : pomo.phase === "short_break"
          ? "PAUSA CURTA • DESCANSE A MENTE"
          : "PAUSA LONGA • RECUPERAÇÃO";
    const dockPhase = pomo.phase === "focus" ? "FOCO" : pomo.phase === "short_break" ? "PAUSA 5m" : "PAUSA LONGA";

    const mainClock = document.getElementById("pomo-clock");
    if (mainClock) mainClock.textContent = clockStr;
    const mainPhase = document.getElementById("pomo-phase-label");
    if (mainPhase) mainPhase.textContent = phaseText;
    const btnStart = document.getElementById("btn-pomo-start");
    const btnPause = document.getElementById("btn-pomo-pause");
    if (btnStart) btnStart.classList.toggle("hidden", pomo.running);
    if (btnPause) btnPause.classList.toggle("hidden", !pomo.running);

    document.querySelectorAll("#pomo-cycle-dots .pomo-dot").forEach((dot, idx) => {
      dot.classList.toggle("is-done", idx < (pomo.completedInCycle % 4));
    });

    // Floating dock sync
    const dock = document.getElementById("pomodoro-floating-dock");
    if (dock) {
      dock.classList.toggle("hidden", !pomo.dockVisible);
      const dc = document.getElementById("pomo-dock-clock");
      if (dc) dc.textContent = clockStr;
      const dp = document.getElementById("pomo-dock-phase");
      if (dp) dp.textContent = dockPhase;
      const dt = document.getElementById("pomo-dock-task");
      if (dt) dt.textContent = pomo.contextTitle || document.getElementById("pomo-task-input")?.value || "Sessão de Foco";
      const dbtn = document.getElementById("btn-pomo-dock-toggle");
      if (dbtn) dbtn.textContent = pomo.running ? "Pausar" : "Iniciar";
    }
  }

  async function finishCurrentPomodoroPhase(skipped = false) {
    pausePomodoro();
    if (!skipped) playGentleChime();
    if (pomo.phase === "focus") {
      pomo.completedInCycle += 1;
      if (!skipped && state.profile) {
        try {
          const taskTitle = pomo.contextTitle || document.getElementById("pomo-task-input")?.value || "";
          const res = await api(`/api/profiles/${state.profile.id}/methods/pomodoro/complete`, {
            method: "POST",
            body: {
              focus_minutes: pomo.focusMin,
              context_kind: pomo.contextKind || "methods",
              context_title: taskTitle,
            },
          });
          updatePomodoroStatsBadge(res.summary);
          if (window.MedInteliHub?.refreshXpSidebar) window.MedInteliHub.refreshXpSidebar();
        } catch {}
      }
      if (pomo.completedInCycle % 4 === 0) {
        pomo.phase = "long_break";
        pomo.remainingSec = pomo.longBreakMin * 60;
        if (!skipped) toast(`4 Pomodoros completos! Hora da pausa longa (${pomo.longBreakMin} min).`);
      } else {
        pomo.phase = "short_break";
        pomo.remainingSec = pomo.shortBreakMin * 60;
        if (!skipped) toast(`Bloco de foco concluído! Pausa curta de ${pomo.shortBreakMin} min.`);
      }
    } else {
      pomo.phase = "focus";
      pomo.remainingSec = pomo.focusMin * 60;
      if (!skipped) toast("Pausa finalizada! Pronto para o próximo bloco de foco.");
    }
    renderPomodoroUI();
  }

  function startPomodoro() {
    if (pomo.running) return;
    pomo.running = true;
    pomo.timerId = setInterval(() => {
      pomo.remainingSec -= 1;
      if (pomo.remainingSec <= 0) {
        finishCurrentPomodoroPhase(false);
      } else {
        renderPomodoroUI();
      }
    }, 1000);
    renderPomodoroUI();
  }

  function pausePomodoro() {
    pomo.running = false;
    if (pomo.timerId) {
      clearInterval(pomo.timerId);
      pomo.timerId = null;
    }
    renderPomodoroUI();
  }

  function resetPomodoro() {
    pausePomodoro();
    pomo.phase = "focus";
    pomo.remainingSec = pomo.focusMin * 60;
    renderPomodoroUI();
  }

  function openPomodoroDockForContext(kind, title) {
    pomo.contextKind = kind || "methods";
    pomo.contextTitle = title || "";
    pomo.dockVisible = true;
    const inp = document.getElementById("pomo-task-input");
    if (inp && title) inp.value = title;
    renderPomodoroUI();
    toast(`Pomodoro ativado para: ${title || "Sessão atual"}`);
  }

  function updatePomodoroStatsBadge(summary) {
    const el = document.getElementById("pomo-today-stats");
    if (!el || !summary) return;
    el.textContent = `Hoje: ${summary.today_count || 0} bloco(s) (${summary.today_minutes || 0} min)`;
  }

  function renderFeynmanHistory(notes) {
    const list = document.getElementById("feynman-history-list");
    if (!list) return;
    if (!notes || !notes.length) {
      list.innerHTML = `<div class="muted" style="font-size:0.84rem;">Nenhuma ficha Feynman salva ainda. Escolha um conceito acima e explique com suas palavras!</div>`;
      return;
    }
    list.innerHTML = notes
      .map(
        (n) => `
      <div class="card" style="padding:10px 12px;">
        <div class="row space-between align-center gap-xs">
          <div>
            <strong>${escapeHtml(n.concept_title)}</strong>
            ${n.subject ? `<span class="badge" style="margin-left:6px;">${escapeHtml(n.subject)}</span>` : ""}
          </div>
          <div class="row gap-xs">
            ${n.gaps_text ? `<button type="button" class="btn btn-xs btn-secondary btn-feyn-hist-fc" data-fid="${n.id}">Flashcards</button>` : ""}
            <button type="button" class="btn btn-xs btn-ghost btn-feyn-hist-del" data-fid="${n.id}">Remover</button>
          </div>
        </div>
        ${n.simple_explanation ? `<p style="font-size:0.83rem;margin:6px 0 4px;">${escapeHtml(n.simple_explanation.slice(0, 220))}${n.simple_explanation.length > 220 ? "..." : ""}</p>` : ""}
        ${n.gaps_text ? `<div class="muted" style="font-size:0.78rem;"><strong>Lacunas:</strong> ${escapeHtml(n.gaps_text.slice(0, 180))}</div>` : ""}
        ${n.analogy_text ? `<div class="muted" style="font-size:0.78rem;"><strong>Analogia:</strong> ${escapeHtml(n.analogy_text.slice(0, 160))}</div>` : ""}
      </div>`
      )
      .join("");

    const byId = Object.fromEntries(notes.map((x) => [x.id, x]));
    list.querySelectorAll(".btn-feyn-hist-fc").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const note = byId[Number(btn.dataset.fid)];
        if (!note) return;
        try {
          await generateFlashcardsFromGapsFlow(note.gaps_text, note.lesson_id, note.concept_title, false);
        } catch (err) {
          toast(err.message, true);
        }
      });
    });
    list.querySelectorAll(".btn-feyn-hist-del").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!state.profile) return;
        await api(`/api/profiles/${state.profile.id}/methods/feynman/${btn.dataset.fid}`, { method: "DELETE" });
        await loadMethodsView();
        toast("Ficha Feynman removida.");
      });
    });
  }

  async function loadMethodsView() {
    if (!state.profile) return;
    renderPomodoroUI();
    try {
      const data = await api(`/api/profiles/${state.profile.id}/methods/summary`);
      updatePomodoroStatsBadge(data.pomodoro);
      renderFeynmanHistory(data.feynman_notes || []);
    } catch (err) {
      console.error("Erro ao carregar Métodos:", err);
    }
  }

  function openQuickFeynmanModal({ conceptTitle = "", subject = "", lessonId = null, questionId = null, gapsText = "" } = {}) {
    if (!state.profile) return;
    openModal(
      "Técnica Feynman — Explique Simples & Feche Lacunas",
      `
      <form id="form-quick-feynman" class="form-grid">
        <div class="grid-2">
          <label>1. Conceito
            <input type="text" id="qf-concept" class="input" required value="${escapeHtml(conceptTitle)}" placeholder="Nome exato do conceito..." />
          </label>
          <label>Matéria
            <input type="text" id="qf-subject" class="input" value="${escapeHtml(subject)}" placeholder="Ex: Física, Filosofia..." />
          </label>
        </div>
        <label>2. Explique como para uma criança de 12 anos (sem jargões)
          <textarea id="qf-explain" class="input" rows="4" placeholder="Escreva com suas próprias palavras o que você acabou de estudar..."></textarea>
        </label>
        <label>3. Onde você travou? (Suas lacunas — 1 por linha)
          <textarea id="qf-gaps" class="input" rows="3" placeholder="Ex: Confundo X com Y&#10;A fórmula certa é {{...}}">${escapeHtml(gapsText)}</textarea>
        </label>
        <label>4. Analogia simples do cotidiano
          <textarea id="qf-analogy" class="input" rows="2" placeholder="Compare com algo fácil de visualizar no dia a dia..."></textarea>
        </label>
        <div class="row space-between align-center wrap gap-xs">
          <label class="row gap-xs align-center" style="font-size:0.82rem;cursor:pointer;">
            <input type="checkbox" id="qf-gen-fc" checked />
            <span>Gerar Flashcards das lacunas ao salvar</span>
          </label>
          <div class="row gap-xs">
            <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
            <button type="submit" class="btn btn-primary" id="btn-qf-save">Salvar Ficha Feynman</button>
          </div>
        </div>
      </form>
      `
    );

    document.getElementById("form-quick-feynman")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("btn-qf-save");
      btn.disabled = true;
      btn.textContent = "Salvando...";
      const concept = document.getElementById("qf-concept").value.trim();
      const subj = document.getElementById("qf-subject").value.trim();
      const expl = document.getElementById("qf-explain").value.trim();
      const gaps = document.getElementById("qf-gaps").value.trim();
      const analogy = document.getElementById("qf-analogy").value.trim();
      const genFc = Boolean(document.getElementById("qf-gen-fc")?.checked);
      try {
        await api(`/api/profiles/${state.profile.id}/methods/feynman`, {
          method: "POST",
          body: {
            lesson_id: lessonId,
            question_id: questionId,
            concept_title: concept,
            subject: subj,
            simple_explanation: expl,
            gaps_text: gaps,
            analogy_text: analogy,
          },
        });
        closeModal();
        toast("Ficha Feynman salva (+20 XP)!");
        if (genFc && gaps.length >= 6) {
          await generateFlashcardsFromGapsFlow(gaps, lessonId, concept, false);
        }
      } catch (err) {
        toast(err.message, true);
        btn.disabled = false;
        btn.textContent = "Salvar Ficha Feynman";
      }
    });
  }

  // =========================================================================
  // 4. BIBLIOTECA (PDF & EPUB) — ESTUDOS vs LEITURA GERAL + LEITOR INTEGRADO
  // =========================================================================

  const libState = {
    section: "estudos", // 'estudos' | 'apostilas' | 'leitura' | 'all'
    category: "",
    author: "",
    search: "",
    format: "",
    data: null,
    activeBook: null,
    pdfDoc: null,
    pdfPage: 1,
    pdfScale: 1.0,
    pdfFitMode: "page", // 'page' (whole page without scroll) | 'manual'
    pdfRenderTask: null,
    fullscreen: false,
    epubChapter: 0,
    epubTotalChapters: 1,
    epubFontSize: 1.05,
    epubAnnotationsByChapter: {},
    epubNoteSaveTimer: null,
    saveProgressTimer: null,
  };

  let libPdfAnnotator = null;
  function getLibPdfAnnotator() {
    if (!libPdfAnnotator && window.PdfAnnotator) {
      libPdfAnnotator = new window.PdfAnnotator({
        overlayCanvasId: "lib-pdf-annot-canvas",
        toolbarId: "lib-pdf-annot-toolbar",
        sourceKind: "library",
      });
      window.libPdfAnnotator = libPdfAnnotator;
    }
    return libPdfAnnotator;
  }

  function renderLibraryBookCard(b) {
    const pct = Math.round(Number(b.progress_percent || 0));
    const fmtBadge = String(b.file_format || "pdf").toUpperCase();
    const chapBadge = b.chapter_label ? `<span class="badge">${escapeHtml(b.chapter_label)}</span>` : "";
    const coverUrl = state.profile ? `/api/profiles/${state.profile.id}/library/books/${b.id}/cover` : "";
    const sharedBadge = b.is_shared
      ? (b.is_cached_locally
          ? `<span class="badge badge-success" title="Livro do Acervo Legacy já salvo no cache local">Acervo</span>`
          : `<span class="badge" title="Livro do Acervo Legacy — baixa automaticamente na primeira leitura">Acervo Nuvem</span>`)
      : "";
    return `
      <div class="lib-book-card">
        <div>
          <div class="lib-book-cover btn-lib-open" data-book-id="${b.id}" title="Abrir ${escapeHtml(b.title)}">
            <div class="lib-book-cover-fallback">
              <span class="lib-cover-fmt">${fmtBadge}</span>
              <span class="lib-cover-name">${escapeHtml(b.title)}</span>
            </div>
            ${coverUrl ? `<img class="lib-book-cover-img" src="${coverUrl}" loading="lazy" decoding="async" alt="${escapeHtml(b.title)}" onerror="this.remove()" />` : ""}
            <span class="lib-cover-pill-fmt">${fmtBadge}</span>
            ${chapBadge ? `<span class="lib-cover-pill-chap">${escapeHtml(b.chapter_label)}</span>` : ""}
          </div>
          <div class="row space-between align-center gap-xs" style="margin:8px 0 6px;">
            <div class="row gap-xs wrap">
              <span class="badge ${b.section === "leitura" ? "" : "badge-success"}">${escapeHtml(b.category || "Geral")}</span>
              ${sharedBadge}
            </div>
            <small class="muted">${b.total_pages || 1} pág.</small>
          </div>
          <h4 class="lib-book-title">${escapeHtml(b.title)}</h4>
          <div class="lib-book-meta" style="margin-top:4px;">
            <span>Autor: <strong>${escapeHtml(b.author || "Autor desconhecido")}</strong></span>
            <span>Progresso: ${pct}% (pág. ${b.current_page || 1}/${b.total_pages || 1})</span>
          </div>
        </div>
        <div>
          <div class="progress-bar" style="height:5px;margin-bottom:10px;">
            <div class="progress-fill" style="width:${pct}%;"></div>
          </div>
          <div class="row space-between align-center gap-xs">
            <button type="button" class="btn btn-primary btn-xs btn-lib-open" data-book-id="${b.id}">${pct > 0 ? "Continuar Lendo" : "Abrir Livro"}</button>
            <div class="row gap-xs">
              <button type="button" class="btn btn-ghost btn-xs btn-lib-edit" data-book-id="${b.id}" title="Editar informações">Editar</button>
              <button type="button" class="btn btn-ghost btn-xs btn-lib-del" data-book-id="${b.id}" title="Remover da biblioteca">✕</button>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  function renderLibraryView() {
    const data = libState.data;
    if (!data) return;

    document.getElementById("lib-count-estudos").textContent = String(data.estudos_count || 0);
    const apEl = document.getElementById("lib-count-apostilas");
    if (apEl) apEl.textContent = String(data.apostilas_count || 0);
    document.getElementById("lib-count-leitura").textContent = String(data.leitura_count || 0);
    document.getElementById("lib-count-all").textContent = String(data.total || 0);

    const tgBtn = document.getElementById("btn-lib-tg-import");
    if (tgBtn) tgBtn.classList.toggle("hidden", !data.can_import_telegram_library);
    const pubBtn = document.getElementById("btn-lib-publish-releases");
    if (pubBtn) pubBtn.classList.toggle("hidden", !data.can_publish_library_releases);
    if (data.active_library_import_job && data.active_library_import_job.status === "running") {
      renderLibraryBackgroundImportBanner(data.active_library_import_job);
      startLibraryBackgroundPoller(data.active_library_import_job.job_id);
    } else if (!tgLibBgPollTimer) {
      document.getElementById("lib-bg-import-banner")?.classList.add("hidden");
    }

    // Populate author filter preserving selection
    const authSel = document.getElementById("lib-author-filter");
    if (authSel) {
      const prev = libState.author;
      authSel.innerHTML =
        `<option value="">Todos os Autores</option>` +
        (data.authors || []).map((a) => `<option value="${escapeHtml(a)}" ${prev === a ? "selected" : ""}>${escapeHtml(a)}</option>`).join("");
    }

    // Populate category chips according to active section
    const chipsEl = document.getElementById("lib-category-chips");
    if (chipsEl) {
      const cats =
        libState.section === "leitura"
          ? data.leisure_categories || []
          : libState.section === "estudos" || libState.section === "apostilas"
            ? data.study_categories || []
            : [...(data.study_categories || []), ...(data.leisure_categories || [])];
      const uniqueCats = [...new Set(cats)];
      chipsEl.innerHTML =
        `<button type="button" class="chip chip-sm ${!libState.category ? "active" : ""}" data-lib-cat="">Todas</button>` +
        uniqueCats
          .map(
            (c) => `<button type="button" class="chip chip-sm ${libState.category === c ? "active" : ""}" data-lib-cat="${escapeHtml(c)}">${escapeHtml(c)}</button>`
          )
          .join("");
      chipsEl.querySelectorAll("[data-lib-cat]").forEach((btn) => {
        btn.addEventListener("click", () => {
          libState.category = btn.dataset.libCat || "";
          loadLibraryView();
        });
      });
    }

    const hintEl = document.getElementById("lib-results-hint");
    if (hintEl) hintEl.textContent = `${data.filtered_count || 0} livro(s) exibido(s)`;

    const container = document.getElementById("lib-books-container");
    if (!container) return;
    const books = data.books || [];
    if (!books.length) {
      container.innerHTML = `
        <div class="card" style="padding:26px;text-align:center;">
          <h3 style="margin:0 0 6px;">Nenhum livro encontrado nesta seleção</h3>
          <p class="muted" style="margin:0 auto 14px;max-width:520px;">
            Adicione arquivos <strong>.PDF</strong> ou <strong>.EPUB</strong> para estudar ou ler no próprio app com progresso salvo automaticamente.
          </p>
          <button type="button" class="btn btn-primary btn-sm" id="btn-lib-empty-add">+ Adicionar Livro (PDF/EPUB)</button>
        </div>
      `;
      document.getElementById("btn-lib-empty-add")?.addEventListener("click", () => openAddBookModal());
      return;
    }

    // Group books that belong to a chapter/volume series so chapters appear SIDE-BY-SIDE!
    const seriesMap = new Map();
    const standalone = [];
    for (const b of books) {
      const sKey = (b.series_name || "").trim();
      if (sKey) {
        if (!seriesMap.has(sKey)) seriesMap.set(sKey, []);
        seriesMap.get(sKey).push(b);
      } else {
        standalone.push(b);
      }
    }

    const htmlParts = [];
    for (const [seriesName, groupBooks] of seriesMap.entries()) {
      if (groupBooks.length === 1) {
        standalone.push(groupBooks[0]);
        continue;
      }
      groupBooks.sort((a, b) => {
        const d = Number(a.chapter_number || 0) - Number(b.chapter_number || 0);
        if (d !== 0) return d;
        return String(a.title || "").localeCompare(String(b.title || ""), "pt-BR", { numeric: true });
      });
      const distinctCats = [...new Set(groupBooks.map((b) => (b.category || "").trim()).filter((c) => c && c !== "Geral"))];
      const badgeTxt = distinctCats.length > 1
        ? distinctCats.slice(0, 4).join(" • ") + (distinctCats.length > 4 ? " +" : "")
        : (distinctCats[0] || groupBooks[0].category || "Coleção");
      htmlParts.push(`
        <div class="lib-series-group">
          <div class="row space-between align-center wrap gap-xs" style="margin-bottom:10px;">
            <div>
              <strong>${escapeHtml(seriesName)}</strong>
              <small class="muted" style="margin-left:8px;">${groupBooks.length} livros / capítulos nesta coleção</small>
            </div>
            <span class="badge">${escapeHtml(badgeTxt)}</span>
          </div>
          <div class="lib-series-row">
            ${groupBooks.map((b) => renderLibraryBookCard(b)).join("")}
          </div>
        </div>
      `);
    }

    if (standalone.length) {
      htmlParts.push(`<div class="lib-books-grid">${standalone.map((b) => renderLibraryBookCard(b)).join("")}</div>`);
    }

    container.innerHTML = htmlParts.join("");
    const byId = Object.fromEntries(books.map((b) => [b.id, b]));

    container.querySelectorAll(".btn-lib-open").forEach((btn) => {
      btn.addEventListener("click", () => {
        const book = byId[Number(btn.dataset.bookId)];
        if (book) openBookReader(book);
      });
    });
    container.querySelectorAll(".btn-lib-edit").forEach((btn) => {
      btn.addEventListener("click", () => {
        const book = byId[Number(btn.dataset.bookId)];
        if (book) openEditBookModal(book);
      });
    });
    container.querySelectorAll(".btn-lib-del").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!state.profile) return;
        const book = byId[Number(btn.dataset.bookId)];
        if (!book || !confirm(`Remover "${book.title}" da sua Biblioteca?`)) return;
        await api(`/api/profiles/${state.profile.id}/library/books/${book.id}`, { method: "DELETE" });
        toast("Livro removido da Biblioteca.");
        await loadLibraryView();
      });
    });
  }

  async function loadLibraryView() {
    if (!state.profile) return;
    const qs = new URLSearchParams();
    if (libState.section && libState.section !== "all") qs.set("section", libState.section);
    if (libState.category) qs.set("category", libState.category);
    if (libState.author) qs.set("author", libState.author);
    if (libState.search) qs.set("search", libState.search);
    if (libState.format) qs.set("file_format", libState.format);
    try {
      libState.data = await api(`/api/profiles/${state.profile.id}/library/books?${qs.toString()}`);
      renderLibraryView();
    } catch (err) {
      toast(err.message, true);
    }
  }

  function openAddBookModal() {
    if (!state.profile) return;
    const studyCats = libState.data?.study_categories || ["Matemática", "Português", "Física", "Química", "Biologia", "História", "Geografia", "Concursos", "Direito", "Geral"];
    const leisureCats = libState.data?.leisure_categories || ["Romance", "Mangá", "Ficção & Fantasia", "Clássicos", "Biografia", "Desenvolvimento Pessoal", "Outros"];

    openModal(
      "+ Adicionar Livro à Biblioteca (PDF ou EPUB)",
      `
      <form id="form-lib-add-book" class="form-grid">
        <label>Escolher arquivo do computador (.pdf ou .epub)
          <input type="file" id="lib-add-file" class="input" accept=".pdf,.epub,application/pdf,application/epub+zip" />
        </label>
        <label>Ou informar caminho local completo (opcional, economiza espaço)
          <input type="text" id="lib-add-path" class="input" placeholder="Ex: /home/usuario/Livros/Topicos_de_Fisica_Vol1.pdf" />
        </label>
        <div class="grid-2">
          <label>Título (opcional — detecta automaticamente)
            <input type="text" id="lib-add-title" class="input" placeholder="Auto-detectado do PDF/EPUB" />
          </label>
          <label>Autor (opcional — detecta automaticamente)
            <input type="text" id="lib-add-author" class="input" placeholder="Ex: Gelson Iezzi, Machado de Assis..." />
          </label>
        </div>
        <div class="grid-2">
          <label>Seção
            <select id="lib-add-section" class="input">
              <option value="">Detectar automaticamente (Estudos / Apostilas / Leitura)</option>
              <option value="estudos">Livros de Estudo (Matérias &amp; Concursos)</option>
              <option value="apostilas">Apostilas de Estudo (Cursinhos / Módulos)</option>
              <option value="leitura">Leitura Geral (Romance, Mangá, Ficção...)</option>
            </select>
          </label>
          <label>Matéria ou Gênero (opcional)
            <select id="lib-add-category" class="input">
              <option value="">Detectar automaticamente</option>
              <optgroup label="Estudos">
                ${studyCats.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("")}
              </optgroup>
              <optgroup label="Leitura Geral">
                ${leisureCats.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("")}
              </optgroup>
            </select>
          </label>
        </div>
        <label>Coleção / Série (opcional — agrupa capítulos/volumes lado a lado)
          <input type="text" id="lib-add-series" class="input" placeholder="Ex: Tópicos de Física, Fundamentos de Matemática Elementar, One Piece..." />
        </label>
        <div class="form-actions">
          <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
          <button type="submit" class="btn btn-primary" id="btn-lib-add-submit">Adicionar à Biblioteca</button>
        </div>
      </form>
      `
    );

    document.getElementById("form-lib-add-book")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fileInput = document.getElementById("lib-add-file");
      const file = fileInput?.files?.[0] || null;
      const localPath = document.getElementById("lib-add-path").value.trim();
      if (!file && !localPath) {
        toast("Selecione um arquivo .pdf/.epub ou informe o caminho local.", true);
        return;
      }
      const title = document.getElementById("lib-add-title").value.trim();
      const author = document.getElementById("lib-add-author").value.trim();
      const section = document.getElementById("lib-add-section").value;
      const category = document.getElementById("lib-add-category").value;
      const series_name = document.getElementById("lib-add-series").value.trim();

      const btn = document.getElementById("btn-lib-add-submit");
      btn.disabled = true;
      btn.textContent = "Adicionando...";
      try {
        if (file) {
          const qs = new URLSearchParams({
            filename: file.name,
            title,
            author,
            section,
            category,
            series_name,
          });
          const resp = await fetch(`/api/profiles/${state.profile.id}/library/books/upload?${qs.toString()}`, {
            method: "POST",
            headers: { "Content-Type": "application/octet-stream" },
            body: file,
          });
          if (!resp.ok) {
            const errJson = await resp.json().catch(() => ({}));
            throw new Error(errJson.detail || `Erro HTTP ${resp.status}`);
          }
        } else {
          await api(`/api/profiles/${state.profile.id}/library/books/local`, {
            method: "POST",
            body: { local_path: localPath, title, author, section, category, series_name },
          });
        }
        closeModal();
        toast("Livro adicionado à Biblioteca!");
        await loadLibraryView();
      } catch (err) {
        toast(err.message, true);
        btn.disabled = false;
        btn.textContent = "Adicionar à Biblioteca";
      }
    });
  }

  function openEditBookModal(book) {
    if (!state.profile) return;
    openModal(
      "Editar Informações do Livro",
      `
      <form id="form-lib-edit-book" class="form-grid">
        <label>Título
          <input type="text" id="le-title" class="input" required value="${escapeHtml(book.title)}" />
        </label>
        <label>Autor
          <input type="text" id="le-author" class="input" value="${escapeHtml(book.author || "")}" />
        </label>
        <div class="grid-2">
          <label>Seção
            <select id="le-section" class="input">
              <option value="estudos" ${book.section === "estudos" ? "selected" : ""}>Livros de Estudo</option>
              <option value="apostilas" ${book.section === "apostilas" ? "selected" : ""}>Apostilas</option>
              <option value="leitura" ${book.section === "leitura" ? "selected" : ""}>Leitura Geral</option>
            </select>
          </label>
          <label>Matéria / Gênero
            <input type="text" id="le-category" class="input" value="${escapeHtml(book.category || "")}" />
          </label>
        </div>
        <label>Coleção / Série (para exibir capítulos lado a lado)
          <input type="text" id="le-series" class="input" value="${escapeHtml(book.series_name || "")}" />
        </label>
        <div class="form-actions">
          <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
          <button type="submit" class="btn btn-primary">Salvar</button>
        </div>
      </form>
      `
    );
    document.getElementById("form-lib-edit-book")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      await api(`/api/profiles/${state.profile.id}/library/books/${book.id}`, {
        method: "PATCH",
        body: {
          title: document.getElementById("le-title").value.trim(),
          author: document.getElementById("le-author").value.trim(),
          section: document.getElementById("le-section").value,
          category: document.getElementById("le-category").value.trim(),
          series_name: document.getElementById("le-series").value.trim(),
        },
      });
      closeModal();
      toast("Livro atualizado!");
      await loadLibraryView();
    });
  }

  // Owner-only Telegram Library Importer Modal (Channels, Full Supergroups, or Specific Topics — PDF & EPUB only)
  let tgLibPollTimer = null;
  let tgLibBgPollTimer = null;

  function renderLibraryBackgroundImportBanner(st) {
    const banner = document.getElementById("lib-bg-import-banner");
    if (!banner) return;
    if (!st || st.status !== "running") {
      banner.classList.add("hidden");
      banner.innerHTML = "";
      return;
    }
    const pct = Math.max(0, Math.min(100, Number(st.progress || 0)));
    const wakeBadge = st.wake_lock_active
      ? `<span class="badge badge-success">PC acordado (2º plano)</span>`
      : `<span class="badge">2º plano ativo</span>`;
    const etaBadge = st.eta_label
      ? `<span class="badge">Previsão: ${escapeHtml(st.eta_label)}</span>`
      : "";
    banner.classList.remove("hidden");
    banner.innerHTML = `
      <div class="row space-between align-center wrap gap-sm" style="margin-bottom:6px;">
        <div class="row align-center wrap gap-xs">
          ${wakeBadge}
          ${etaBadge}
          <strong style="font-size:0.86rem;">${escapeHtml(st.status_message || "Importando livros em 2º plano...")}</strong>
        </div>
        <div class="row align-center gap-xs">
          <span class="badge">${pct}%</span>
          <button type="button" class="btn btn-xs btn-secondary" id="btn-lib-bg-open">Acompanhar</button>
          <button type="button" class="btn btn-xs btn-ghost" id="btn-lib-bg-cancel">Parar</button>
        </div>
      </div>
      <div class="progress-bar" style="height:6px;margin-bottom:4px;">
        <div class="progress-fill" style="width:${pct}%;"></div>
      </div>
      <small class="muted">${st.imported_count || 0} novo(s) • ${st.skipped_existing || 0} já existente(s) • ${st.skipped_filtered || 0} ignorado(s) • ${st.processed || 0}/${st.total_found || 0} livros</small>
    `;
    document.getElementById("btn-lib-bg-open")?.addEventListener("click", () => openTelegramLibraryImportModal());
    document.getElementById("btn-lib-bg-cancel")?.addEventListener("click", async () => {
      if (!state.profile) return;
      try {
        await api(`/api/profiles/${state.profile.id}/library/telegram-import/${st.job_id}/cancel`, { method: "POST" });
        toast("Parando importação em 2º plano após o livro atual...");
      } catch (err) {
        toast(err.message, true);
      }
    });
  }

  function startLibraryBackgroundPoller(jobId) {
    if (!jobId || !state.profile) return;
    if (tgLibBgPollTimer) clearInterval(tgLibBgPollTimer);
    let lastImported = -1;
    const poll = async () => {
      if (!state.profile) return;
      try {
        const st = await api(`/api/profiles/${state.profile.id}/library/telegram-import/${jobId}`);
        if (st.status === "running") {
          renderLibraryBackgroundImportBanner(st);
          // Refresh library cards subtly whenever new books arrive (only if user is on library home, not reading!)
          const inReader = !document.getElementById("library-reader-panel")?.classList.contains("hidden");
          const onLibView = document.getElementById("view-library")?.classList.contains("active");
          if (onLibView && !inReader && lastImported >= 0 && Number(st.imported_count || 0) > lastImported) {
            loadLibraryView();
          }
          lastImported = Number(st.imported_count || 0);
        } else {
          clearInterval(tgLibBgPollTimer);
          tgLibBgPollTimer = null;
          renderLibraryBackgroundImportBanner(null);
          if (st.status === "done") {
            toast(`Importação em 2º plano concluída: ${st.imported_count || 0} livro(s) adicionado(s) à Biblioteca!`);
          } else if (st.status === "cancelled") {
            toast(`Importação pausada (${st.imported_count || 0} livro(s) salvos).`);
          } else if (st.status === "error") {
            toast(st.status_message || "Erro na importação da Biblioteca.", true);
          }
          const inReader = !document.getElementById("library-reader-panel")?.classList.contains("hidden");
          if (!inReader) loadLibraryView();
        }
      } catch {
        clearInterval(tgLibBgPollTimer);
        tgLibBgPollTimer = null;
      }
    };
    tgLibBgPollTimer = setInterval(poll, 3000);
  }

  async function openTelegramLibraryImportModal() {
    if (!state.profile) return;
    if (tgLibPollTimer) {
      clearInterval(tgLibPollTimer);
      tgLibPollTimer = null;
    }
    openModal(
      "Importar Biblioteca do Telegram (PDF & EPUB — Exclusivo Local)",
      `<div id="tglib-modal-body" class="muted">Carregando seus canais e supergrupos do Telegram...</div>`
    );
    const body = document.getElementById("tglib-modal-body");

    function attachJobPoller(jobId) {
      const box = document.getElementById("tglib-progress-box");
      if (!box) return;
      box.classList.remove("hidden");
      const btnStart = document.getElementById("btn-tglib-start");
      if (btnStart) {
        btnStart.disabled = true;
        btnStart.textContent = "Importando...";
      }
      const tick = async () => {
        if (!document.getElementById("tglib-progress-box")) {
          if (tgLibPollTimer) clearInterval(tgLibPollTimer);
          tgLibPollTimer = null;
          return;
        }
        try {
          const st = await api(`/api/profiles/${state.profile.id}/library/telegram-import/${jobId}`);
          renderLibraryBackgroundImportBanner(st.status === "running" ? st : null);
          const recentHtml = (st.recent || [])
            .slice(0, 6)
            .map(
              (r) =>
                `<div class="muted" style="font-size:0.78rem;padding:2px 0;">• <strong>${escapeHtml(r.title)}</strong> (${escapeHtml(r.author)}) — ${escapeHtml(r.category)} [${String(r.file_format || "").toUpperCase()} • ${r.total_pages} pág.]</div>`
            )
            .join("");
          const warnHtml = (st.warnings || []).length
            ? `<div style="font-size:0.76rem;color:var(--warning,#eab308);margin-top:6px;">Avisos (${st.warnings.length}): ${escapeHtml(st.warnings[st.warnings.length - 1])}</div>`
            : "";
          const wakePill = st.wake_lock_active
            ? `<span class="badge badge-success">PC acordado (2º plano)</span>`
            : "";
          const etaPill = st.eta_label
            ? `<span class="badge">Previsão: ${escapeHtml(st.eta_label)}</span>`
            : "";
          box.innerHTML = `
            <div class="row space-between align-center wrap gap-xs">
              <strong style="font-size:0.86rem;">${escapeHtml(st.status_message || "Processando...")}</strong>
              <div class="row gap-xs align-center">
                ${wakePill}
                ${etaPill}
                <span class="badge">${st.progress || 0}%</span>
              </div>
            </div>
            <div class="progress-bar" style="height:6px;margin:8px 0;">
              <div class="progress-fill" style="width:${st.progress || 0}%;"></div>
            </div>
            <div class="row space-between align-center wrap gap-xs">
              <small class="muted">${st.imported_count || 0} novo(s) • ${st.skipped_existing || 0} já existente(s) • ${st.skipped_filtered || 0} ignorado(s) • ${st.processed || 0}/${st.total_found || 0} livros</small>
              ${
                st.status === "running"
                  ? `<div class="row gap-xs">
                      <button type="button" class="btn btn-xs btn-primary" id="btn-tglib-bg">Continuar em Segundo Plano</button>
                      <button type="button" class="btn btn-xs btn-secondary" id="btn-tglib-cancel">Pausar / Parar</button>
                    </div>`
                  : ""
              }
            </div>
            ${recentHtml ? `<div style="margin-top:8px;border-top:1px solid var(--border);padding-top:6px;">${recentHtml}</div>` : ""}
            ${warnHtml}
          `;
          document.getElementById("btn-tglib-bg")?.addEventListener("click", () => {
            if (tgLibPollTimer) clearInterval(tgLibPollTimer);
            tgLibPollTimer = null;
            closeModal();
            renderLibraryBackgroundImportBanner(st);
            startLibraryBackgroundPoller(jobId);
            toast("Importação da Biblioteca rodando em 2º plano — você pode usar o app normalmente!");
          });
          document.getElementById("btn-tglib-cancel")?.addEventListener("click", async () => {
            await api(`/api/profiles/${state.profile.id}/library/telegram-import/${jobId}/cancel`, { method: "POST" });
            toast("Solicitando parada da importação...");
          });

          if (st.status === "done" || st.status === "error" || st.status === "cancelled") {
            if (tgLibPollTimer) clearInterval(tgLibPollTimer);
            tgLibPollTimer = null;
            if (tgLibBgPollTimer) clearInterval(tgLibBgPollTimer);
            tgLibBgPollTimer = null;
            renderLibraryBackgroundImportBanner(null);
            if (btnStart) {
              btnStart.disabled = false;
              btnStart.textContent = "Importar Novamente";
            }
            await loadLibraryView();
            if (st.status === "done") toast(`Biblioteca atualizada: ${st.imported_count} livro(s) importado(s)!`);
          }
        } catch {
          if (tgLibPollTimer) clearInterval(tgLibPollTimer);
          tgLibPollTimer = null;
        }
      };
      tick();
      tgLibPollTimer = setInterval(tick, 1800);
    }

    try {
      const [src, activeResp] = await Promise.all([
        api(`/api/profiles/${state.profile.id}/library/telegram-sources`),
        api(`/api/profiles/${state.profile.id}/library/telegram-import/active`).catch(() => ({ job: null })),
      ]);
      if (!src.connected) {
        body.innerHTML = `<p>Conecte sua conta na aba <strong>Telegram (Nuvem)</strong> primeiro para importar sua biblioteca.</p>`;
        return;
      }
      const dialogs = src.dialogs || [];
      body.innerHTML = `
        <form id="form-tglib-import" class="form-grid">
          <label>Canal, Supergrupo ou Grupo de Livros
            <select id="tglib-chat" class="input" required>
              <option value="">Selecione um canal ou supergrupo...</option>
              ${dialogs
                .map(
                  (d) =>
                    `<option value="${escapeHtml(String(d.chat_id))}">[${escapeHtml(d.type_label || d.kind)}] ${escapeHtml(d.name || d.chat_id)}</option>`
                )
                .join("")}
            </select>
          </label>
          <div id="tglib-scope-box" class="hidden card" style="padding:10px 12px;"></div>
          <div class="grid-2">
            <label>Classificação de Seção
              <select id="tglib-section" class="input">
                <option value="">Auto-classificar (Livros de Estudo / Apostilas / Leitura Geral)</option>
                <option value="estudos">Forçar tudo em Livros de Estudo</option>
                <option value="apostilas">Forçar tudo em Apostilas</option>
                <option value="leitura">Forçar tudo em Leitura Geral (Romance, Mangá...)</option>
              </select>
            </label>
            <label>Limite de livros (0 = todos PDF/EPUB)
              <input type="number" id="tglib-limit" class="input" min="0" max="5000" value="0" />
            </label>
          </div>
          <label class="row gap-xs align-center" style="font-size:0.84rem;cursor:pointer;">
            <input type="checkbox" id="tglib-keep-awake" checked />
            <span>Manter o PC acordado em 2º plano (evita suspender a tela enquanto baixa a biblioteca)</span>
          </label>
          <small class="muted">
            Importa <strong>somente livros .pdf e .epub</strong>. Ignora automaticamente <strong>simulados, provas/gabaritos, .exe, .doc/.docx, vídeos e compactados</strong>, e separa <strong>Livros de Estudo</strong>, <strong>Apostilas</strong> e <strong>Leitura Geral</strong>.
          </small>
          <div id="tglib-progress-box" class="hidden card" style="padding:12px;"></div>
          <div class="form-actions">
            <button type="button" class="btn btn-ghost" onclick="closeModal()">Fechar</button>
            <button type="submit" class="btn btn-primary" id="btn-tglib-start">Importar PDFs &amp; EPUBs</button>
          </div>
        </form>
      `;

      // If an import is already running in background, reconnect live progress immediately
      if (activeResp?.job?.status === "running") {
        attachJobPoller(activeResp.job.job_id);
      }

      document.getElementById("tglib-chat")?.addEventListener("change", async (e) => {
        const cid = e.target.value;
        const wrap = document.getElementById("tglib-scope-box");
        if (!cid) {
          wrap.classList.add("hidden");
          wrap.innerHTML = "";
          return;
        }
        wrap.classList.remove("hidden");
        wrap.innerHTML = `<small class="muted">Verificando se é Canal, Supergrupo inteiro ou Supergrupo com tópicos...</small>`;
        try {
          const prev = await api(`/api/profiles/${state.profile.id}/library/telegram-preview?chat_id=${encodeURIComponent(cid)}`);
          if (prev.is_forum && prev.topics && prev.topics.length) {
            wrap.innerHTML = `
              <div class="row space-between align-center wrap gap-xs" style="margin-bottom:8px;">
                <strong style="font-size:0.84rem;">Supergrupo com ${prev.topics.length} tópico(s)</strong>
                <div class="row gap-xs">
                  <label class="chip chip-sm" style="cursor:pointer;">
                    <input type="radio" name="tglib-scope" value="all" checked style="margin-right:5px;" />Supergrupo Inteiro
                  </label>
                  <label class="chip chip-sm" style="cursor:pointer;">
                    <input type="radio" name="tglib-scope" value="topics" style="margin-right:5px;" />Escolher Tópicos
                  </label>
                </div>
              </div>
              <div id="tglib-topics-picker" class="hidden">
                <div class="row space-between align-center" style="margin-bottom:6px;">
                  <small class="muted">Selecione os tópicos desejados:</small>
                  <div class="row gap-xs">
                    <button type="button" class="btn btn-xs btn-ghost" id="btn-tglib-sel-all">Todos</button>
                    <button type="button" class="btn btn-xs btn-ghost" id="btn-tglib-sel-none">Limpar</button>
                  </div>
                </div>
                <div class="row gap-xs wrap" style="max-height:150px;overflow-y:auto;">
                  ${prev.topics
                    .map(
                      (t) =>
                        `<label class="chip chip-sm" style="cursor:pointer;"><input type="checkbox" class="tglib-topic-cb" value="${t.topic_id}" style="margin-right:5px;" />${escapeHtml(t.title)}</label>`
                    )
                    .join("")}
                </div>
              </div>
            `;
            wrap.querySelectorAll('input[name="tglib-scope"]').forEach((rad) => {
              rad.addEventListener("change", () => {
                const picker = document.getElementById("tglib-topics-picker");
                picker?.classList.toggle("hidden", rad.value !== "topics" || !rad.checked);
              });
            });
            document.getElementById("btn-tglib-sel-all")?.addEventListener("click", () => {
              wrap.querySelectorAll(".tglib-topic-cb").forEach((cb) => { cb.checked = true; });
            });
            document.getElementById("btn-tglib-sel-none")?.addEventListener("click", () => {
              wrap.querySelectorAll(".tglib-topic-cb").forEach((cb) => { cb.checked = false; });
            });
          } else {
            const label = prev.kind === "canal" ? "Canal inteiro" : "Supergrupo / Grupo inteiro";
            wrap.innerHTML = `<small class="muted">Origem detectada: <strong>${label}</strong> — todos os arquivos <strong>.pdf</strong> e <strong>.epub</strong> serão importados.</small>`;
          }
        } catch (err) {
          wrap.innerHTML = `<small class="muted">Erro ao inspecionar origem: ${escapeHtml(err.message)}</small>`;
        }
      });

      document.getElementById("form-tglib-import")?.addEventListener("submit", async (e) => {
        e.preventDefault();
        const chat_id = document.getElementById("tglib-chat").value;
        if (!chat_id) return;
        const scopeVal = document.querySelector('input[name="tglib-scope"]:checked')?.value || "all";
        const topic_ids =
          scopeVal === "topics"
            ? Array.from(document.querySelectorAll(".tglib-topic-cb:checked")).map((cb) => Number(cb.value))
            : [];
        if (scopeVal === "topics" && !topic_ids.length) {
          toast("Selecione ao menos 1 tópico ou escolha 'Supergrupo Inteiro'.", true);
          return;
        }
        const btn = document.getElementById("btn-tglib-start");
        btn.disabled = true;
        btn.textContent = "Iniciando...";
        try {
          const job = await api(`/api/profiles/${state.profile.id}/library/telegram-import`, {
            method: "POST",
            body: {
              chat_id,
              topic_ids,
              section_override: document.getElementById("tglib-section").value,
              limit_books: Number(document.getElementById("tglib-limit").value) || 0,
              keep_awake: Boolean(document.getElementById("tglib-keep-awake")?.checked ?? true),
            },
          });
          attachJobPoller(job.job_id);
          startLibraryBackgroundPoller(job.job_id);
        } catch (err) {
          toast(err.message, true);
          btn.disabled = false;
          btn.textContent = "Importar PDFs & EPUBs";
        }
      });
    } catch (err) {
      body.innerHTML = `<p class="muted">${escapeHtml(err.message)}</p>`;
    }
  }

  // Integrated Book Reader (PDF.js + EPUB) with full-page fit, drawing/highlighting/text editing & automatic progress persistence
  function setReaderFullscreen(enabled) {
    libState.fullscreen = Boolean(enabled);
    const shell = document.getElementById("library-reader-panel");
    const btn = document.getElementById("btn-lib-reader-fullscreen");
    if (shell) shell.classList.toggle("fullscreen", libState.fullscreen);
    if (btn) btn.textContent = libState.fullscreen ? "Sair Tela Cheia" : "Tela Cheia";
    if (libState.pdfDoc && libState.pdfFitMode === "page") {
      requestAnimationFrame(() => renderLibraryPdfPage(libState.pdfPage));
    }
  }

  function closeBookReader() {
    setReaderFullscreen(false);
    if (libState.pdfRenderTask) {
      try { libState.pdfRenderTask.cancel(); } catch {}
      libState.pdfRenderTask = null;
    }
    if (libState.pdfDoc) {
      try { libState.pdfDoc.destroy(); } catch {}
      libState.pdfDoc = null;
    }
    const annot = getLibPdfAnnotator();
    if (annot) annot.setTool("cursor");
    libState.activeBook = null;
    document.getElementById("library-reader-panel")?.classList.add("hidden");
    document.getElementById("library-home-panel")?.classList.remove("hidden");
    loadLibraryView();
  }

  function scheduleSaveBookProgress(payload) {
    if (!state.profile || !libState.activeBook) return;
    const bookId = libState.activeBook.id;
    clearTimeout(libState.saveProgressTimer);
    libState.saveProgressTimer = setTimeout(async () => {
      try {
        const updated = await api(`/api/profiles/${state.profile.id}/library/books/${bookId}`, {
          method: "PATCH",
          body: payload,
        });
        if (libState.activeBook && libState.activeBook.id === bookId) {
          libState.activeBook = updated;
          const badge = document.getElementById("lib-reader-progress-badge");
          if (badge) badge.textContent = `${Math.round(updated.progress_percent || 0)}%`;
        }
      } catch {}
    }, 350);
  }

  function updatePdfFitUI() {
    const scrollBox = document.getElementById("lib-pdf-scroll");
    const fitBtn = document.getElementById("lib-pdf-fit-page");
    const isFit = libState.pdfFitMode === "page";
    if (scrollBox) scrollBox.classList.toggle("fit-page-mode", isFit);
    if (fitBtn) fitBtn.classList.toggle("active", isFit);
  }

  async function renderLibraryPdfPage(pageNum) {
    if (!libState.pdfDoc) return;
    const total = libState.pdfDoc.numPages;
    const p = Math.max(1, Math.min(total, Number(pageNum) || 1));
    libState.pdfPage = p;

    if (libState.pdfRenderTask) {
      try { libState.pdfRenderTask.cancel(); } catch {}
      libState.pdfRenderTask = null;
    }

    const page = await libState.pdfDoc.getPage(p);
    const baseVp = page.getViewport({ scale: 1 });
    const scrollBox = document.getElementById("lib-pdf-scroll");
    updatePdfFitUI();

    let scale = libState.pdfScale;
    if (libState.pdfFitMode === "page" && scrollBox) {
      const availW = Math.max(220, scrollBox.clientWidth - 16);
      const availH = Math.max(240, scrollBox.clientHeight - 14);
      scale = Math.min(availW / baseVp.width, availH / baseVp.height);
      scale = Math.max(0.35, Math.min(3.0, scale));
      libState.pdfScale = scale;
    }

    const cssVp = page.getViewport({ scale });
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const renderVp = page.getViewport({ scale: scale * dpr });

    const canvas = document.getElementById("lib-pdf-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    canvas.width = Math.max(1, Math.floor(renderVp.width));
    canvas.height = Math.max(1, Math.floor(renderVp.height));
    canvas.style.width = `${Math.max(1, Math.floor(cssVp.width))}px`;
    canvas.style.height = `${Math.max(1, Math.floor(cssVp.height))}px`;

    const task = page.render({ canvasContext: ctx, viewport: renderVp });
    libState.pdfRenderTask = task;
    try {
      await task.promise;
    } catch (err) {
      if (err?.name === "RenderingCancelledException") return;
      throw err;
    } finally {
      if (libState.pdfRenderTask === task) libState.pdfRenderTask = null;
    }

    const annot = getLibPdfAnnotator();
    if (annot) annot.syncSizeAndRender(canvas, p);

    const inp = document.getElementById("lib-pdf-page-input");
    if (inp) inp.value = String(p);
    const totEl = document.getElementById("lib-pdf-page-total");
    if (totEl) totEl.textContent = String(total);
    const zEl = document.getElementById("lib-pdf-zoom-label");
    if (zEl) zEl.textContent = `${Math.round(scale * 100)}%`;

    scheduleSaveBookProgress({
      current_page: p,
      total_pages: total,
      progress_percent: Math.round((p / total) * 1000) / 10,
    });
  }

  function _epubChapterKey(chIdx) {
    return String(Number(chIdx) + 1);
  }

  function _getEpubChapterEntry(chIdx) {
    const k = _epubChapterKey(chIdx);
    const raw = libState.epubAnnotationsByChapter[k];
    if (Array.isArray(raw)) {
      const noteObj = raw.find((x) => x && x.type === "epub_note");
      const hlList = raw.filter((x) => x && x.type === "epub_hl" && x.text).map((x) => x.text);
      return { note: noteObj ? String(noteObj.text || "") : "", highlights: hlList };
    }
    return { note: "", highlights: [] };
  }

  function _saveEpubChapterState(chIdx, note, highlights) {
    if (!state.profile || !libState.activeBook) return;
    const k = _epubChapterKey(chIdx);
    const strokes = [];
    if (note && note.trim()) strokes.push({ type: "epub_note", text: note });
    for (const h of highlights || []) {
      if (h && h.trim()) strokes.push({ type: "epub_hl", text: h.trim() });
    }
    libState.epubAnnotationsByChapter[k] = strokes;
    const pid = state.profile.id;
    const bid = libState.activeBook.id;
    clearTimeout(libState.epubNoteSaveTimer);
    libState.epubNoteSaveTimer = setTimeout(async () => {
      try {
        await api(`/api/profiles/${pid}/annotations/library/${bid}/${k}`, {
          method: "PUT",
          body: { strokes },
        });
      } catch {}
    }, 350);
  }

  function _applyEpubHighlights(artEl, highlights) {
    if (!artEl || !Array.isArray(highlights) || !highlights.length) return;
    let htmlStr = artEl.innerHTML;
    for (const snippet of highlights) {
      const clean = String(snippet || "").trim();
      if (clean.length < 2) continue;
      const escaped = escapeHtml(clean).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const rx = new RegExp(`(${escaped})`, "i");
      if (rx.test(htmlStr) && !htmlStr.includes(`<mark class="epub-hl-mark">${escapeHtml(clean)}</mark>`)) {
        htmlStr = htmlStr.replace(rx, '<mark class="epub-hl-mark">$1</mark>');
      }
    }
    artEl.innerHTML = htmlStr;
  }

  async function loadLibraryEpubChapter(chIdx) {
    if (!state.profile || !libState.activeBook) return;
    const data = await api(`/api/profiles/${state.profile.id}/library/books/${libState.activeBook.id}/epub?chapter=${chIdx}`);
    libState.epubChapter = data.chapter_index;
    libState.epubTotalChapters = Math.max(1, data.total_chapters);
    const sel = document.getElementById("lib-epub-chapter-select");
    if (sel) {
      sel.innerHTML = (data.chapters || [])
        .map((c) => `<option value="${c.index}" ${c.index === data.chapter_index ? "selected" : ""}>${escapeHtml(c.title)}</option>`)
        .join("");
    }
    const chState = _getEpubChapterEntry(data.chapter_index);
    const noteEl = document.getElementById("lib-epub-chapter-note");
    const noteDrawer = document.getElementById("lib-epub-note-drawer");
    const noteBtn = document.getElementById("lib-epub-note-toggle");
    if (noteEl) noteEl.value = chState.note || "";
    if (noteDrawer) noteDrawer.classList.toggle("hidden", !(chState.note && chState.note.trim()));
    if (noteBtn) noteBtn.classList.toggle("active", Boolean(chState.note && chState.note.trim()));

    const art = document.getElementById("lib-epub-content");
    if (art) {
      art.style.fontSize = `${libState.epubFontSize}rem`;
      art.innerHTML = data.html;
      _applyEpubHighlights(art, chState.highlights);
      art.scrollTop = 0;
    }
    const pct = Math.round(((data.chapter_index + 1) / libState.epubTotalChapters) * 1000) / 10;
    const estPage = Math.max(1, Math.round(((data.chapter_index + 1) / libState.epubTotalChapters) * (libState.activeBook.total_pages || libState.epubTotalChapters)));
    scheduleSaveBookProgress({
      current_chapter: data.chapter_index,
      current_page: estPage,
      progress_percent: pct,
    });
  }

  let libRelPollTimer = null;

  async function openLibraryReleasePublisherModal() {
    if (!state.profile) return;
    if (libRelPollTimer) {
      clearInterval(libRelPollTimer);
      libRelPollTimer = null;
    }

    openModal(
      "Publicar Biblioteca Compartilhada (GitHub Releases)",
      `<p class="muted">Verificando status do GitHub CLI e dos livros pendentes...</p>`
    );

    const renderPublishProgress = (job) => {
      const box = document.getElementById("lib-rel-progress-box");
      if (!box) return;
      const pct = Math.max(0, Math.min(100, Number(job.progress || 0)));
      const running = job.status === "running";
      const gitCmd = `git add assets/acervo_biblioteca.json && git commit -m "Atualiza acervo da biblioteca" && git push`;
      box.innerHTML = `
        <div class="card" style="padding:14px;">
          <div class="row space-between align-center" style="margin-bottom:6px;">
            <strong>${escapeHtml(job.status_message || "Publicando...")}</strong>
            <span class="badge">${pct}%</span>
          </div>
          <div class="progress-bar" style="height:8px;margin-bottom:10px;">
            <div class="progress-fill" style="width:${pct}%;"></div>
          </div>
          <div class="row gap-xs wrap" style="margin-bottom:10px;">
            <span class="badge badge-success">${job.published || 0} publicados</span>
            <span class="badge">${job.skipped_existing || 0} já estavam no acervo</span>
            <span class="badge">${job.catalog_count || 0} total no catálogo</span>
          </div>
          ${(job.recent || []).length ? `
            <div class="stack gap-xs" style="max-height:170px;overflow:auto;margin-bottom:10px;">
              ${job.recent.map((r) => `
                <div style="font-size:0.8rem;padding:6px 10px;border-radius:8px;background:rgba(255,255,255,0.03);border:1px solid var(--border);">
                  <strong>${escapeHtml(r.title)}</strong>
                  <span class="muted"> • ${escapeHtml(r.category || "Geral")} • Release ${escapeHtml(r.release_tag || "")}</span>
                </div>
              `).join("")}
            </div>
          ` : ""}
          ${(job.warnings || []).length ? `
            <div style="font-size:0.78rem;color:var(--danger);margin-bottom:10px;">
              <strong>Avisos (${job.warnings.length}):</strong><br/>
              ${job.warnings.slice(0, 5).map((w) => escapeHtml(w)).join("<br/>")}
            </div>
          ` : ""}
          ${!running && job.status === "done" ? `
            <div class="card" style="padding:10px;margin-bottom:10px;background:rgba(255,255,255,0.03);">
              <div style="font-size:0.82rem;margin-bottom:6px;">
                <strong>Último passo para liberar para todos os usuários:</strong> envie o catálogo leve atualizado para o GitHub:
              </div>
              <div class="row gap-xs align-center">
                <code style="flex:1;font-size:0.78rem;padding:6px 8px;border-radius:6px;background:var(--bg-elevated);overflow-x:auto;">${escapeHtml(gitCmd)}</code>
                <button type="button" id="btn-lib-rel-copy-git" class="btn btn-secondary btn-xs">Copiar</button>
              </div>
            </div>
          ` : ""}
          <div class="row justify-end gap-xs">
            ${running
              ? `<button type="button" id="btn-lib-rel-cancel" class="btn btn-ghost btn-sm">Cancelar após livro atual</button>`
              : `<button type="button" id="btn-lib-rel-done" class="btn btn-primary btn-sm">Concluir e Atualizar Biblioteca</button>`}
          </div>
        </div>
      `;

      document.getElementById("btn-lib-rel-copy-git")?.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(gitCmd);
          toast("Comando Git copiado!");
        } catch {
          toast("Selecione e copie o comando acima.");
        }
      });
      document.getElementById("btn-lib-rel-cancel")?.addEventListener("click", async () => {
        try {
          await api(`/api/profiles/${state.profile.id}/library/releases/publish/${job.job_id}/cancel`, { method: "POST" });
          toast("Cancelamento solicitado.");
        } catch (err) {
          toast(err.message, true);
        }
      });
      document.getElementById("btn-lib-rel-done")?.addEventListener("click", async () => {
        if (libRelPollTimer) {
          clearInterval(libRelPollTimer);
          libRelPollTimer = null;
        }
        closeModal();
        await loadLibraryView();
      });
    };

    const pollPublishJob = (jobId) => {
      if (libRelPollTimer) clearInterval(libRelPollTimer);
      libRelPollTimer = setInterval(async () => {
        if (!state.profile || !document.getElementById("lib-rel-progress-box")) {
          clearInterval(libRelPollTimer);
          libRelPollTimer = null;
          return;
        }
        try {
          const st = await api(`/api/profiles/${state.profile.id}/library/releases/publish/${jobId}`);
          renderPublishProgress(st);
          if (st.status !== "running") {
            clearInterval(libRelPollTimer);
            libRelPollTimer = null;
            await loadLibraryView();
          }
        } catch {
          clearInterval(libRelPollTimer);
          libRelPollTimer = null;
        }
      }, 1500);
    };

    try {
      const info = await api(`/api/profiles/${state.profile.id}/library/releases/status`);
      const authBadge = info.gh_authenticated
        ? `<span class="badge badge-success">GitHub CLI autenticado${info.gh_account ? ` (${escapeHtml(info.gh_account)})` : ""}</span>`
        : `<span class="badge badge-danger">GitHub CLI não autenticado (rode gh auth login)</span>`;
      const pendingList = (info.pending_preview || []).map((b) => `
        <div class="row space-between align-center" style="font-size:0.8rem;padding:5px 8px;border-radius:6px;background:rgba(255,255,255,0.03);">
          <span><strong>${escapeHtml(b.title)}</strong> <span class="muted">• ${escapeHtml(b.category || "Geral")}</span></span>
          <span class="badge">${String(b.file_format || "pdf").toUpperCase()}</span>
        </div>
      `).join("");

      openModal(
        "Publicar Biblioteca Compartilhada (GitHub Releases)",
        `
        <div class="stack gap-md">
          <div class="row space-between align-center wrap gap-xs">
            ${authBadge}
            <span class="muted" style="font-size:0.82rem;">Catálogo: <code>${escapeHtml(info.catalog_path || "assets/acervo_biblioteca.json")}</code></span>
          </div>

          <p class="muted" style="margin:0;font-size:0.85rem;">
            Os arquivos <strong>.PDF</strong> e <strong>.EPUB</strong> sobem nas <strong>GitHub Releases</strong> (até 2 GB por arquivo, sem pesar o Git) e o catálogo leve fica salvo em <code>assets/acervo_biblioteca.json</code>. Assim, todos os usuários do Legacy veem e leem os livros sob demanda.
          </p>

          <div class="grid-3" style="gap:10px;">
            <div class="card" style="padding:10px;text-align:center;">
              <div style="font-size:1.2rem;font-weight:700;">${info.catalog_count || 0}</div>
              <small class="muted">No Acervo Compartilhado</small>
            </div>
            <div class="card" style="padding:10px;text-align:center;">
              <div style="font-size:1.2rem;font-weight:700;">${info.pending_count || 0}</div>
              <small class="muted">Pendentes de Publicar</small>
            </div>
            <div class="card" style="padding:10px;text-align:center;">
              <div style="font-size:1.2rem;font-weight:700;">${info.local_books_with_file || 0}</div>
              <small class="muted">Livros Locais com Arquivo</small>
            </div>
          </div>

          <div id="lib-rel-form-box" class="stack gap-sm ${info.active_job ? "hidden" : ""}">
            <label>Repositório GitHub (dono/repo)
              <input type="text" id="lib-rel-repo" class="input" value="${escapeHtml(info.repo || "bentonydev/MedInteli")}" />
            </label>
            <label class="row gap-xs align-center" style="font-size:0.84rem;cursor:pointer;">
              <input type="checkbox" id="lib-rel-republish" />
              <span>Republicar também livros que já estão no catálogo (atualiza arquivos/capas)</span>
            </label>
            ${pendingList ? `
              <div>
                <small class="muted" style="display:block;margin-bottom:6px;">Próximos pendentes (${info.pending_count}):</small>
                <div class="stack gap-xs" style="max-height:150px;overflow:auto;">${pendingList}</div>
              </div>
            ` : `<p class="muted" style="margin:0;font-size:0.84rem;">Nenhum livro pendente no momento. Importe livros do Telegram ou do PC primeiro.</p>`}
            <div class="row justify-end gap-xs">
              <button type="button" class="btn btn-ghost btn-sm" onclick="document.getElementById('modal-close').click()">Fechar</button>
              <button type="button" id="btn-lib-rel-start" class="btn btn-primary btn-sm" ${!info.gh_authenticated ? "disabled" : ""}>
                Publicar na GitHub Release
              </button>
            </div>
          </div>

          <div id="lib-rel-progress-box"></div>
        </div>
        `
      );

      if (info.active_job) {
        renderPublishProgress(info.active_job);
        pollPublishJob(info.active_job.job_id);
      }

      document.getElementById("btn-lib-rel-start")?.addEventListener("click", async () => {
        const repo = (document.getElementById("lib-rel-repo")?.value || "").trim();
        const republish = Boolean(document.getElementById("lib-rel-republish")?.checked);
        const btn = document.getElementById("btn-lib-rel-start");
        btn.disabled = true;
        btn.textContent = "Iniciando...";
        try {
          const job = await api(`/api/profiles/${state.profile.id}/library/releases/publish`, {
            method: "POST",
            body: { repo, republish_existing: republish },
          });
          document.getElementById("lib-rel-form-box")?.classList.add("hidden");
          renderPublishProgress(job);
          pollPublishJob(job.job_id);
        } catch (err) {
          toast(err.message, true);
          btn.disabled = false;
          btn.textContent = "Publicar na GitHub Release";
        }
      });
    } catch (err) {
      openModal("Publicar Biblioteca Compartilhada", `<p class="muted">${escapeHtml(err.message)}</p>`);
    }
  }

  async function openBookReader(book) {
    if (!state.profile) return;
    libState.activeBook = book;
    document.getElementById("library-home-panel")?.classList.add("hidden");
    document.getElementById("library-reader-panel")?.classList.remove("hidden");
    document.getElementById("lib-reader-title").textContent = book.title;
    document.getElementById("lib-reader-author").textContent = `${book.author || "Autor desconhecido"} • ${book.total_pages || 1} pág.`;
    document.getElementById("lib-reader-format-badge").textContent = String(book.file_format || "pdf").toUpperCase();
    document.getElementById("lib-reader-progress-badge").textContent = `${Math.round(book.progress_percent || 0)}%`;

    if (book.is_shared && !book.is_cached_locally) {
      toast("Baixando livro do Acervo Legacy pela primeira vez (fica salvo no cache depois)...");
    }

    const pdfBox = document.getElementById("lib-pdf-reader-box");
    const epubBox = document.getElementById("lib-epub-reader-box");
    if (book.file_format === "epub") {
      pdfBox?.classList.add("hidden");
      epubBox?.classList.remove("hidden");
      try {
        const annotData = await api(`/api/profiles/${state.profile.id}/annotations/library/${book.id}`).catch(() => ({ pages: {} }));
        libState.epubAnnotationsByChapter = annotData.pages || {};
        await loadLibraryEpubChapter(Number(book.current_chapter || 0));
        book.is_cached_locally = true;
      } catch (err) {
        toast(err.message, true);
      }
    } else {
      epubBox?.classList.add("hidden");
      pdfBox?.classList.remove("hidden");
      libState.pdfFitMode = "page";
      updatePdfFitUI();
      try {
        if (!window.pdfjsLib) throw new Error("PDF.js indisponível no navegador.");
        const annot = getLibPdfAnnotator();
        const url = `/api/profiles/${state.profile.id}/library/books/${book.id}/file`;
        const [pdfDoc] = await Promise.all([
          window.pdfjsLib.getDocument(url).promise,
          annot ? annot.attachSource(book.id) : Promise.resolve(),
        ]);
        libState.pdfDoc = pdfDoc;
        book.is_cached_locally = true;
        requestAnimationFrame(() => renderLibraryPdfPage(Number(book.current_page || 1)));
      } catch (err) {
        toast(`Erro ao abrir PDF: ${err.message}`, true);
      }
    }
  }

  // =========================================================================
  // 5. EVENT BINDINGS
  // =========================================================================

  function bindEvents() {
    // Schedule mode toggle & buttons
    document.querySelectorAll("#sched-mode-tabs .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        setScheduleModeUI(btn.dataset.schedMode);
        if (cycleState.mode === "ciclo") renderScheduleCyclePanel();
      });
    });
    document.getElementById("btn-open-cycle-builder")?.addEventListener("click", () => openCycleBuilderModal());
    document.getElementById("btn-cycle-switch-review")?.addEventListener("click", () => toggleCyclePhase());
    document.getElementById("btn-cycle-next-round")?.addEventListener("click", async () => {
      if (!state.profile) return;
      const res = await api(`/api/profiles/${state.profile.id}/study-cycle/advance-round`, { method: "POST" });
      cycleState.data.active_cycle = res.cycle;
      renderScheduleCyclePanel();
      toast(`Volta #${res.cycle.round_number} do Ciclo iniciada (+60 XP)!`);
    });

    // Post-lesson gaps -> Flashcards & Feynman
    document.getElementById("btn-lesson-gaps-generate")?.addEventListener("click", async () => {
      const lesson = state.activeLesson;
      const gaps = document.getElementById("lesson-post-gaps")?.value || "";
      const useAi = Boolean(document.getElementById("lesson-gaps-use-ai")?.checked);
      const btn = document.getElementById("btn-lesson-gaps-generate");
      btn.disabled = true;
      btn.textContent = "Gerando...";
      try {
        await generateFlashcardsFromGapsFlow(gaps, lesson?.id || null, lesson?.title || "Aula", useAi);
      } catch (err) {
        toast(err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = "Gerar Flashcards das Lacunas";
      }
    });
    document.getElementById("btn-lesson-gaps-feynman")?.addEventListener("click", () => {
      const lesson = state.activeLesson;
      openQuickFeynmanModal({
        conceptTitle: lesson?.title || "",
        subject: lesson?.course_name || "",
        lessonId: lesson?.id || null,
        gapsText: document.getElementById("lesson-post-gaps")?.value || "",
      });
    });
    document.getElementById("btn-fc-from-gaps")?.addEventListener("click", () => openGapsFlashcardsModal());

    // Pomodoro controls (Methods view + Floating Dock + Lesson/Questions/Library triggers)
    document.querySelectorAll("[data-pomo-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-pomo-preset]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const [f, s, l] = btn.dataset.pomoPreset.split("-").map(Number);
        pomo.focusMin = f || 25;
        pomo.shortBreakMin = s || 5;
        pomo.longBreakMin = l || 15;
        resetPomodoro();
      });
    });
    document.getElementById("btn-pomo-start")?.addEventListener("click", startPomodoro);
    document.getElementById("btn-pomo-pause")?.addEventListener("click", pausePomodoro);
    document.getElementById("btn-pomo-reset")?.addEventListener("click", resetPomodoro);
    document.getElementById("btn-pomo-skip")?.addEventListener("click", () => finishCurrentPomodoroPhase(true));
    document.getElementById("btn-methods-toggle-dock")?.addEventListener("click", () => {
      pomo.dockVisible = !pomo.dockVisible;
      renderPomodoroUI();
    });
    document.getElementById("btn-pomo-dock-toggle")?.addEventListener("click", () => {
      if (pomo.running) pausePomodoro();
      else startPomodoro();
    });
    document.getElementById("btn-pomo-dock-close")?.addEventListener("click", () => {
      pomo.dockVisible = false;
      renderPomodoroUI();
    });

    // Methods integration in Lessons, Questions, and Library
    document.getElementById("btn-player-pomodoro")?.addEventListener("click", () => {
      openPomodoroDockForContext("lesson", state.activeLesson?.title || "Aula");
    });
    document.getElementById("btn-player-feynman")?.addEventListener("click", () => {
      openQuickFeynmanModal({
        conceptTitle: state.activeLesson?.title || "",
        subject: state.activeLesson?.course_name || "",
        lessonId: state.activeLesson?.id || null,
        gapsText: document.getElementById("lesson-post-gaps")?.value || "",
      });
    });
    document.getElementById("btn-qb-pomodoro")?.addEventListener("click", () => {
      openPomodoroDockForContext("questions", "Banco de Questões");
    });
    document.getElementById("btn-qb-feynman")?.addEventListener("click", () => {
      const curMeta = document.querySelector(".qb-meta-line, .qb-subject-tag")?.textContent?.trim() || "Questão do Banco";
      openQuickFeynmanModal({ conceptTitle: curMeta.slice(0, 100), subject: "" });
    });
    document.getElementById("btn-lib-reader-pomo")?.addEventListener("click", () => {
      openPomodoroDockForContext("library", libState.activeBook?.title || "Leitura");
    });
    document.getElementById("btn-lib-reader-feynman")?.addEventListener("click", () => {
      openQuickFeynmanModal({
        conceptTitle: libState.activeBook?.title || "",
        subject: libState.activeBook?.category || "",
      });
    });

    // Main Feynman form inside Methods view
    document.getElementById("form-feynman-main")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.profile) return;
      const concept = document.getElementById("feyn-concept").value.trim();
      if (!concept) return;
      await api(`/api/profiles/${state.profile.id}/methods/feynman`, {
        method: "POST",
        body: {
          concept_title: concept,
          subject: document.getElementById("feyn-subject").value.trim(),
          simple_explanation: document.getElementById("feyn-explanation").value.trim(),
          gaps_text: document.getElementById("feyn-gaps").value.trim(),
          analogy_text: document.getElementById("feyn-analogy").value.trim(),
        },
      });
      toast("Ficha Feynman salva (+20 XP)!");
      e.target.reset();
      await loadMethodsView();
    });
    document.getElementById("btn-feyn-gaps-fc")?.addEventListener("click", async () => {
      const gaps = document.getElementById("feyn-gaps")?.value || "";
      const topic = document.getElementById("feyn-concept")?.value.trim() || "Técnica Feynman";
      const useAi = Boolean(document.getElementById("feyn-use-ai")?.checked);
      try {
        await generateFlashcardsFromGapsFlow(gaps, null, topic, useAi);
      } catch (err) {
        toast(err.message, true);
      }
    });

    // Library controls
    document.getElementById("btn-lib-add-book")?.addEventListener("click", () => openAddBookModal());
    document.getElementById("btn-lib-tg-import")?.addEventListener("click", () => openTelegramLibraryImportModal());
    document.getElementById("btn-lib-publish-releases")?.addEventListener("click", () => openLibraryReleasePublisherModal());
    document.querySelectorAll("#lib-section-tabs .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#lib-section-tabs .seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        libState.section = btn.dataset.libSection || "estudos";
        libState.category = "";
        loadLibraryView();
      });
    });
    let libSearchTimer = null;
    document.getElementById("lib-search-input")?.addEventListener("input", (e) => {
      clearTimeout(libSearchTimer);
      libSearchTimer = setTimeout(() => {
        libState.search = e.target.value.trim();
        loadLibraryView();
      }, 220);
    });
    document.getElementById("lib-author-filter")?.addEventListener("change", (e) => {
      libState.author = e.target.value;
      loadLibraryView();
    });
    document.getElementById("lib-format-filter")?.addEventListener("change", (e) => {
      libState.format = e.target.value;
      loadLibraryView();
    });

    // Book Reader controls
    document.getElementById("btn-lib-reader-back")?.addEventListener("click", closeBookReader);
    document.getElementById("btn-lib-reader-fullscreen")?.addEventListener("click", () => {
      setReaderFullscreen(!libState.fullscreen);
    });
    document.getElementById("lib-pdf-prev")?.addEventListener("click", () => renderLibraryPdfPage(libState.pdfPage - 1));
    document.getElementById("lib-pdf-next")?.addEventListener("click", () => renderLibraryPdfPage(libState.pdfPage + 1));
    document.getElementById("lib-pdf-page-input")?.addEventListener("change", (e) => renderLibraryPdfPage(Number(e.target.value)));
    document.getElementById("lib-pdf-fit-page")?.addEventListener("click", () => {
      libState.pdfFitMode = "page";
      renderLibraryPdfPage(libState.pdfPage);
    });
    document.getElementById("lib-pdf-zoom-in")?.addEventListener("click", () => {
      libState.pdfFitMode = "manual";
      libState.pdfScale = Math.min(3.0, Number((libState.pdfScale + 0.2).toFixed(2)));
      renderLibraryPdfPage(libState.pdfPage);
    });
    document.getElementById("lib-pdf-zoom-out")?.addEventListener("click", () => {
      libState.pdfFitMode = "manual";
      libState.pdfScale = Math.max(0.45, Number((libState.pdfScale - 0.2).toFixed(2)));
      renderLibraryPdfPage(libState.pdfPage);
    });

    // Auto re-fit whole page on window resize when fit-page mode is active
    let libResizeTimer = null;
    window.addEventListener("resize", () => {
      if (!libState.activeBook || !libState.pdfDoc || libState.pdfFitMode !== "page") return;
      clearTimeout(libResizeTimer);
      libResizeTimer = setTimeout(() => renderLibraryPdfPage(libState.pdfPage), 130);
    });

    // Keyboard page navigation (← / → / PageUp / PageDown) & Esc to exit fullscreen
    document.addEventListener("keydown", (e) => {
      if (!libState.activeBook) return;
      const tag = (e.target?.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || e.target?.isContentEditable) return;
      const readerOpen = !document.getElementById("library-reader-panel")?.classList.contains("hidden");
      if (!readerOpen) return;
      if (e.key === "Escape" && libState.fullscreen) {
        setReaderFullscreen(false);
        return;
      }
      if (libState.activeBook.file_format === "pdf" && libState.pdfDoc) {
        if (e.key === "ArrowRight" || e.key === "PageDown") {
          e.preventDefault();
          renderLibraryPdfPage(libState.pdfPage + 1);
        } else if (e.key === "ArrowLeft" || e.key === "PageUp") {
          e.preventDefault();
          renderLibraryPdfPage(libState.pdfPage - 1);
        }
      }
    });

    // EPUB reader controls + highlighting & chapter notes
    document.getElementById("lib-epub-prev")?.addEventListener("click", () => {
      if (libState.epubChapter > 0) loadLibraryEpubChapter(libState.epubChapter - 1);
    });
    document.getElementById("lib-epub-next")?.addEventListener("click", () => {
      if (libState.epubChapter + 1 < libState.epubTotalChapters) loadLibraryEpubChapter(libState.epubChapter + 1);
    });
    document.getElementById("lib-epub-chapter-select")?.addEventListener("change", (e) => {
      loadLibraryEpubChapter(Number(e.target.value));
    });
    document.getElementById("lib-epub-note-toggle")?.addEventListener("click", () => {
      const drawer = document.getElementById("lib-epub-note-drawer");
      const btn = document.getElementById("lib-epub-note-toggle");
      if (!drawer) return;
      const willShow = drawer.classList.contains("hidden");
      drawer.classList.toggle("hidden", !willShow);
      btn?.classList.toggle("active", willShow);
      if (willShow) document.getElementById("lib-epub-chapter-note")?.focus();
    });
    document.getElementById("lib-epub-chapter-note")?.addEventListener("input", (e) => {
      const cur = _getEpubChapterEntry(libState.epubChapter);
      _saveEpubChapterState(libState.epubChapter, e.target.value, cur.highlights);
    });
    document.getElementById("lib-epub-hl-btn")?.addEventListener("click", () => {
      const sel = window.getSelection();
      const txt = (sel ? sel.toString() : "").trim();
      if (!txt || txt.length < 2) {
        toast("Selecione primeiro um trecho do texto do livro para marcar.");
        return;
      }
      const cur = _getEpubChapterEntry(libState.epubChapter);
      if (!cur.highlights.includes(txt)) cur.highlights.push(txt);
      _saveEpubChapterState(libState.epubChapter, cur.note, cur.highlights);
      _applyEpubHighlights(document.getElementById("lib-epub-content"), [txt]);
      try { sel.removeAllRanges(); } catch {}
      toast("Trecho marcado e salvo!");
    });
    document.getElementById("lib-epub-hl-clear")?.addEventListener("click", async () => {
      if (!confirm("Limpar todas as marcações e anotações deste capítulo?")) return;
      _saveEpubChapterState(libState.epubChapter, "", []);
      await loadLibraryEpubChapter(libState.epubChapter);
      toast("Marcações do capítulo removidas.");
    });
    document.getElementById("lib-epub-font-inc")?.addEventListener("click", () => {
      libState.epubFontSize = Math.min(1.65, libState.epubFontSize + 0.1);
      const art = document.getElementById("lib-epub-content");
      if (art) art.style.fontSize = `${libState.epubFontSize}rem`;
    });
    document.getElementById("lib-epub-font-dec")?.addEventListener("click", () => {
      libState.epubFontSize = Math.max(0.8, libState.epubFontSize - 0.1);
      const art = document.getElementById("lib-epub-content");
      if (art) art.style.fontSize = `${libState.epubFontSize}rem`;
    });

    // Legacy Chrome Starlight Micro-Animations (XP celebration & Pegasus emblem glint)
    initLegacyMotionLayer();
  }

  function triggerLegacySparkle(anchorEl, count = 4) {
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (!anchorEl || !anchorEl.getBoundingClientRect) return;
    const rect = anchorEl.getBoundingClientRect();
    if (!rect.width && !rect.height) return;
    const cx = rect.left + rect.width * 0.5;
    const cy = rect.top + rect.height * 0.45;
    const n = Math.max(2, Math.min(6, Number(count) || 4));
    for (let i = 0; i < n; i++) {
      const spark = document.createElement("span");
      spark.className = "legacy-spark-particle";
      const angle = (-Math.PI * 0.85) + (i / Math.max(1, n - 1)) * (Math.PI * 0.7) + (Math.random() - 0.5) * 0.25;
      const dist = 24 + Math.random() * 24;
      spark.style.left = `${cx + (Math.random() - 0.5) * 18}px`;
      spark.style.top = `${cy + (Math.random() - 0.5) * 8}px`;
      spark.style.setProperty("--dx", `${Math.round(Math.cos(angle) * dist)}px`);
      spark.style.setProperty("--dy", `${Math.round(Math.sin(angle) * dist - 10)}px`);
      spark.innerHTML = `<svg viewBox="0 0 24 24" width="11" height="11" fill="currentColor" aria-hidden="true"><path d="M12 1.5 14.6 9.4 22.5 12l-7.9 2.6L12 22.5l-2.6-7.9L1.5 12l7.9-2.6Z"/></svg>`;
      document.body.appendChild(spark);
      setTimeout(() => spark.remove(), 720);
    }
  }

  function initLegacyMotionLayer() {
    // Clicking the Pegasus logo emblem triggers a subtle chrome star sparkle
    document.querySelectorAll(".brand-logo-wrap").forEach((el) => {
      el.addEventListener("click", () => triggerLegacySparkle(el, 5));
    });

    // Observe XP counter increases to trigger a chrome pulse + star burst automatically
    const xpValEl = document.getElementById("sidebar-xp-value");
    const xpCardEl = document.getElementById("sidebar-xp-card");
    if (xpValEl && xpCardEl && typeof MutationObserver !== "undefined") {
      let lastXp = null;
      const obs = new MutationObserver(() => {
        const m = String(xpValEl.textContent || "").match(/\d+/);
        const curXp = m ? Number(m[0]) : 0;
        if (lastXp !== null && curXp > lastXp) {
          xpCardEl.classList.remove("xp-pulse");
          void xpCardEl.offsetWidth;
          xpCardEl.classList.add("xp-pulse");
          triggerLegacySparkle(xpCardEl, 4);
        }
        lastXp = curXp;
      });
      obs.observe(xpValEl, { childList: true, characterData: true, subtree: true });
    }
  }

  document.addEventListener("DOMContentLoaded", bindEvents);

  window.LegacyStudySuite = {
    loadScheduleCyclePanel,
    loadMethodsView,
    loadLibraryView,
    openPomodoroDockForContext,
    openQuickFeynmanModal,
    openGapsFlashcardsModal,
    triggerLegacySparkle,
  };
})();
