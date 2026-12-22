/* Legacy — Extras Module:
 * 1. Reusable PDF.js Annotation & Writing Canvas (Pen, Highlighter, Text, Undo, Clear, SQLite persistence)
 * 2. Spaced Repetition Reviews View (Curva de Ebbinghaus)
 * 3. Smart Study Survey, Viability Alerts & Post-Import Course Schedule Prompt
 * 4. Simulados Manager & Interactive Exam Runner (Timer, OMR Answer Sheet, Grading, Exam Time Memory)
 */

// ---------------------------------------------------------------------------
// 1. Reusable PDF.js Annotation Engine
// ---------------------------------------------------------------------------

const ANNOT_COLORS = [
  { hex: "#facc15", name: "Amarelo" },
  { hex: "#10b981", name: "Verde" },
  { hex: "#a855f7", name: "Lilás" },
  { hex: "#ef4444", name: "Vermelho" },
  { hex: "#3b82f6", name: "Azul" },
  { hex: "#111827", name: "Preto" },
];

class PdfAnnotator {
  constructor({ overlayCanvasId, toolbarId, sourceKind }) {
    this.canvas = document.getElementById(overlayCanvasId);
    this.toolbar = document.getElementById(toolbarId);
    this.sourceKind = sourceKind; // 'lesson' | 'simulado'
    this.sourceId = null;
    this.pageNum = 1;
    this.tool = "cursor"; // 'cursor' | 'pen' | 'highlighter' | 'text'
    this.color = "#facc15";
    this.strokesByPage = {}; // { "1": [ { type, color, size, alpha, points | x, y, text } ] }
    this.isDrawing = false;
    this.currentStroke = null;
    this.saveTimer = null;

    if (this.toolbar) this._renderToolbar();
    if (this.canvas) this._bindCanvasEvents();
  }

  _renderToolbar() {
    this.toolbar.innerHTML = `
      <button type="button" class="annot-tool-btn active" data-tool="cursor" title="Navegar sem desenhar">Cursor</button>
      <button type="button" class="annot-tool-btn" data-tool="pen" title="Caneta para escrever/riscar">Caneta</button>
      <button type="button" class="annot-tool-btn" data-tool="highlighter" title="Marca-texto translúcido">Marca-texto</button>
      <button type="button" class="annot-tool-btn" data-tool="text" title="Clique no PDF para escrever texto">Texto</button>
      <div class="row gap-xs align-center" style="margin:0 4px;">
        ${ANNOT_COLORS.map(
          (c) => `<button type="button" class="annot-color-dot ${c.hex === this.color ? "active" : ""}" data-acolor="${c.hex}" title="${c.name}" style="background:${c.hex};"></button>`
        ).join("")}
      </div>
      <button type="button" class="annot-tool-btn" data-action="undo" title="Desfazer último traço">Desfazer</button>
      <button type="button" class="annot-tool-btn" data-action="clear" title="Limpar marcações desta página">Limpar</button>
    `;

    this.toolbar.querySelectorAll("[data-tool]").forEach((btn) => {
      btn.addEventListener("click", () => this.setTool(btn.dataset.tool));
    });
    this.toolbar.querySelectorAll("[data-acolor]").forEach((btn) => {
      btn.addEventListener("click", () => {
        this.color = btn.dataset.acolor;
        this.toolbar.querySelectorAll("[data-acolor]").forEach((b) => b.classList.toggle("active", b === btn));
      });
    });
    this.toolbar.querySelector('[data-action="undo"]').addEventListener("click", () => this.undo());
    this.toolbar.querySelector('[data-action="clear"]').addEventListener("click", () => this.clearPage());
  }

  setTool(tool) {
    this.tool = tool;
    if (this.toolbar) {
      this.toolbar.querySelectorAll("[data-tool]").forEach((b) => b.classList.toggle("active", b.dataset.tool === tool));
    }
    if (this.canvas) {
      this.canvas.classList.remove("drawing", "text-mode");
      if (tool === "pen" || tool === "highlighter") this.canvas.classList.add("drawing");
      else if (tool === "text") this.canvas.classList.add("text-mode");
    }
  }

  async attachSource(sourceId) {
    this.sourceId = sourceId;
    this.strokesByPage = {};
    this.setTool("cursor");
    if (!state.profile || !sourceId) return;
    try {
      const data = await api(`/api/profiles/${state.profile.id}/annotations/${this.sourceKind}/${sourceId}`);
      this.strokesByPage = data.pages || {};
    } catch {
      this.strokesByPage = {};
    }
  }

  syncSizeAndRender(baseCanvas, pageNum) {
    this.pageNum = Number(pageNum) || 1;
    if (!this.canvas || !baseCanvas) return;
    this.canvas.width = baseCanvas.width;
    this.canvas.height = baseCanvas.height;
    this.redraw();
  }

  _pageStrokes() {
    const key = String(this.pageNum);
    if (!this.strokesByPage[key]) this.strokesByPage[key] = [];
    return this.strokesByPage[key];
  }

  _normalizedPoint(evt) {
    const rect = this.canvas.getBoundingClientRect();
    const x = (evt.clientX - rect.left) / Math.max(1, rect.width);
    const y = (evt.clientY - rect.top) / Math.max(1, rect.height);
    return { x: Math.max(0, Math.min(1, x)), y: Math.max(0, Math.min(1, y)) };
  }

  _bindCanvasEvents() {
    this.canvas.addEventListener("pointerdown", (e) => {
      if (this.tool === "cursor" || !this.sourceId) return;
      e.preventDefault();
      const pt = this._normalizedPoint(e);

      if (this.tool === "text") {
        const text = prompt("Digite a anotação para inserir neste ponto do PDF:");
        if (text && text.trim()) {
          this._pageStrokes().push({
            type: "text",
            color: this.color,
            size: 16,
            x: pt.x,
            y: pt.y,
            text: text.trim(),
          });
          this.redraw();
          this.scheduleSave();
        }
        return;
      }

      this.isDrawing = true;
      this.canvas.setPointerCapture(e.pointerId);
      this.currentStroke = {
        type: this.tool,
        color: this.color,
        size: this.tool === "highlighter" ? 18 : 2.6,
        alpha: this.tool === "highlighter" ? 0.34 : 0.95,
        points: [pt],
      };
      this._pageStrokes().push(this.currentStroke);
      this.redraw();
    });

    this.canvas.addEventListener("pointermove", (e) => {
      if (!this.isDrawing || !this.currentStroke) return;
      e.preventDefault();
      this.currentStroke.points.push(this._normalizedPoint(e));
      this.redraw();
    });

    const endDraw = () => {
      if (!this.isDrawing) return;
      this.isDrawing = false;
      this.currentStroke = null;
      this.scheduleSave();
    };
    this.canvas.addEventListener("pointerup", endDraw);
    this.canvas.addEventListener("pointercancel", endDraw);
  }

  redraw() {
    if (!this.canvas) return;
    const ctx = this.canvas.getContext("2d");
    const w = this.canvas.width;
    const h = this.canvas.height;
    ctx.clearRect(0, 0, w, h);

    for (const s of this._pageStrokes()) {
      ctx.save();
      if (s.type === "text") {
        const fontPx = Math.max(13, Math.round((s.size || 16) * (w / 720)));
        ctx.font = `700 ${fontPx}px Inter, sans-serif`;
        const px = s.x * w;
        const py = s.y * h;
        const textW = ctx.measureText(s.text).width;
        ctx.fillStyle = "rgba(15, 23, 42, 0.78)";
        ctx.fillRect(px - 4, py - fontPx, textW + 8, fontPx + 6);
        ctx.fillStyle = s.color || "#facc15";
        ctx.fillText(s.text, px, py);
      } else if (s.points && s.points.length) {
        ctx.globalAlpha = s.alpha ?? 0.95;
        ctx.strokeStyle = s.color || "#facc15";
        ctx.lineWidth = Math.max(2, (s.size || 3) * (w / 720));
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.beginPath();
        s.points.forEach((p, idx) => {
          if (idx === 0) ctx.moveTo(p.x * w, p.y * h);
          else ctx.lineTo(p.x * w, p.y * h);
        });
        ctx.stroke();
      }
      ctx.restore();
    }
  }

  undo() {
    const arr = this._pageStrokes();
    if (!arr.length) return;
    arr.pop();
    this.redraw();
    this.scheduleSave();
  }

  clearPage() {
    const arr = this._pageStrokes();
    if (!arr.length) return;
    if (!confirm("Limpar todas as marcações e escritas desta página?")) return;
    this.strokesByPage[String(this.pageNum)] = [];
    this.redraw();
    this.scheduleSave();
  }

  scheduleSave() {
    if (!this.sourceId || !state.profile) return;
    clearTimeout(this.saveTimer);
    const pid = state.profile.id;
    const srcId = this.sourceId;
    const page = this.pageNum;
    const strokes = [...this._pageStrokes()];
    this.saveTimer = setTimeout(async () => {
      try {
        await api(`/api/profiles/${pid}/annotations/${this.sourceKind}/${srcId}/${page}`, {
          method: "PUT",
          body: { strokes },
        });
      } catch {
        // Ignore transient save error
      }
    }, 450);
  }
}

window.lessonPdfAnnotator = null;
window.simPdfAnnotator = null;

// ---------------------------------------------------------------------------
// 2. Spaced Repetition Reviews View (Curva de Ebbinghaus)
// ---------------------------------------------------------------------------

let activeReviewFilter = "due";
let cachedFlashcards = [];

async function loadReviewsView() {
  if (!state.profile) return;
  const pid = state.profile.id;
  const data = await api(`/api/profiles/${pid}/reviews`);
  const summary = data.summary || {};
  const items = data.items || [];
  const simErrors = data.simulado_errors || [];
  const flashcards = data.flashcards || [];
  cachedFlashcards = flashcards;

  updateReviewsNavBadge(summary.due_now || 0);

  const stageCards = document.getElementById("reviews-stage-cards");
  if (stageCards) {
    const byStage = summary.by_stage || {};
    stageCards.innerHTML = `
      <div class="stage-stat-box"><strong>${byStage.horas || 0}</strong><span>Horas depois</span></div>
      <div class="stage-stat-box"><strong>${byStage["24h"] || 0}</strong><span>24 horas</span></div>
      <div class="stage-stat-box"><strong>${byStage["1_semana"] || 0}</strong><span>1 semana</span></div>
      <div class="stage-stat-box"><strong>${byStage["1_mes"] || 0}</strong><span>1 mês</span></div>
      <div class="stage-stat-box"><strong>${summary.flashcards_due || 0}/${summary.flashcards_total || 0}</strong><span>Flashcards</span></div>
      <div class="stage-stat-box"><strong>${summary.simulado_errors_total || 0}</strong><span>Erros Simulado</span></div>
    `;
  }

  // Render Flashcards section (Deck banner on 'due'/'all', full interactive deck on 'flashcards')
  const fcSec = document.getElementById("reviews-flashcards-section");
  if (fcSec) {
    const dueCards = flashcards.filter((f) => f.is_due);
    if (activeReviewFilter === "flashcards") {
      if (!flashcards.length) {
        fcSec.innerHTML = `
          <div class="card" style="text-align:center;padding:24px;">
            <h3 style="margin-top:0;">Nenhum flashcard criado ainda</h3>
            <p class="muted">Gere flashcards automaticamente a partir do PDF/slides ou anotações de qualquer aula assistida, ou crie manualmente.</p>
            <div class="row gap-sm justify-center wrap" style="justify-content:center;">
              <button type="button" class="btn btn-primary btn-sm" id="btn-fc-empty-gen">Gerar Flashcards de uma Aula / PDF</button>
              <button type="button" class="btn btn-secondary btn-sm" id="btn-fc-empty-new">+ Criar Manualmente</button>
            </div>
          </div>
        `;
        document.getElementById("btn-fc-empty-gen")?.addEventListener("click", () => showGenerateFlashcardsModal(null));
        document.getElementById("btn-fc-empty-new")?.addEventListener("click", () => showFlashcardEditorModal(null, null));
      } else {
        fcSec.innerHTML = `
          <div class="card fc-deck-banner">
            <div>
              <strong>Baralho de Flashcards (${flashcards.length} carta(s) • ${dueCards.length} para revisar hoje)</strong>
              <div class="muted" style="font-size:0.82rem;">Gerados dos seus PDFs, slides e aulas assistidas com repetição espaçada de Ebbinghaus.</div>
            </div>
            <div class="row gap-xs wrap">
              ${
                dueCards.length
                  ? `<button type="button" class="btn btn-primary btn-sm" id="btn-fc-study-due">Estudar Pendentes (${dueCards.length})</button>`
                  : ""
              }
              <button type="button" class="btn btn-secondary btn-sm" id="btn-fc-study-all">Estudar Todos (${flashcards.length})</button>
            </div>
          </div>
          <div class="fc-grid">
            ${flashcards
              .map((c) => {
                const srcTag = c.source_type === "pdf" ? "PDF" : c.source_type === "aula" ? "Aula" : "Manual";
                const dueTag = c.is_due
                  ? `<span class="badge badge-warning">Revisar Hoje</span>`
                  : `<span class="badge">${formatDateBR(c.due_date)}</span>`;
                return `
                  <div class="fc-mini-card ${c.is_due ? "due" : ""}">
                    <div class="row space-between align-center wrap gap-xs">
                      <div class="row gap-xs align-center wrap">
                        <span class="badge badge-success">${srcTag}</span>
                        ${dueTag}
                      </div>
                      <div class="row gap-xs">
                        <button type="button" class="btn btn-xs btn-ghost" data-fc-edit="${c.id}">Editar</button>
                        <button type="button" class="btn btn-xs btn-danger-ghost" data-fc-del="${c.id}">×</button>
                      </div>
                    </div>
                    <div class="fc-mini-front">${escapeHtml(c.front)}</div>
                    <div class="fc-mini-back">${escapeHtml(c.back)}</div>
                    <div class="muted" style="font-size:0.74rem;margin-top:auto;">
                      ${escapeHtml(c.lesson_title || c.source_label || "Card manual")}${c.course_name ? ` • ${escapeHtml(c.course_name)}` : ""}
                    </div>
                  </div>
                `;
              })
              .join("")}
          </div>
        `;
        document.getElementById("btn-fc-study-due")?.addEventListener("click", () => openFlashcardsStudyModal(dueCards, "Flashcards Pendentes"));
        document.getElementById("btn-fc-study-all")?.addEventListener("click", () => openFlashcardsStudyModal(flashcards, "Todos os Flashcards"));
        fcSec.querySelectorAll("[data-fc-edit]").forEach((btn) =>
          btn.addEventListener("click", () => {
            const card = flashcards.find((x) => x.id === Number(btn.dataset.fcEdit));
            if (card) showFlashcardEditorModal(card, card.lesson_id);
          })
        );
        fcSec.querySelectorAll("[data-fc-del]").forEach((btn) =>
          btn.addEventListener("click", async () => {
            if (!confirm("Remover este flashcard?")) return;
            await api(`/api/profiles/${pid}/flashcards/${btn.dataset.fcDel}`, { method: "DELETE" });
            toast("Flashcard removido.");
            await loadReviewsView();
          })
        );
      }
    } else if (activeReviewFilter === "due" || activeReviewFilter === "all") {
      const previewCards = (dueCards.length ? dueCards : flashcards).slice(0, 3);
      fcSec.innerHTML = `
        <div class="card fc-deck-banner">
          <div>
            <strong>Flashcards das Aulas &amp; PDFs (${flashcards.length} criado(s) • ${dueCards.length} para revisar hoje)</strong>
            <div class="muted" style="font-size:0.82rem;">
              ${
                flashcards.length
                  ? "Revise ativamente virando as cartas geradas dos seus PDFs, slides e anotações de aula."
                  : "Crie flashcards automaticamente a partir do PDF ou das anotações de qualquer aula assistida."
              }
            </div>
          </div>
          <div class="row gap-xs wrap">
            ${
              dueCards.length
                ? `<button type="button" class="btn btn-primary btn-sm" id="btn-fc-banner-start">Estudar Agora (${dueCards.length})</button>`
                : flashcards.length
                  ? `<button type="button" class="btn btn-primary btn-sm" id="btn-fc-banner-start-all">Estudar Baralho (${flashcards.length})</button>`
                  : ""
            }
            <button type="button" class="btn btn-secondary btn-sm" id="btn-fc-banner-gen">Gerar de Aula / PDF</button>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-fc-banner-new">+ Manual</button>
            ${flashcards.length ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-fc-banner-all">Ver Todos</button>` : ""}
          </div>
        </div>
        ${
          previewCards.length
            ? `<div class="fc-grid">
                ${previewCards
                  .map((c) => {
                    const srcTag = c.source_type === "pdf" ? "PDF" : c.source_type === "aula" ? "Aula" : "Manual";
                    return `
                      <div class="fc-mini-card ${c.is_due ? "due" : ""}">
                        <div class="row space-between align-center gap-xs">
                          <span class="badge badge-success">${srcTag}</span>
                          <span class="badge ${c.is_due ? "badge-warning" : ""}">${c.is_due ? "Revisar Hoje" : formatDateBR(c.due_date)}</span>
                        </div>
                        <div class="fc-mini-front">${escapeHtml(c.front)}</div>
                        <div class="muted" style="font-size:0.75rem;margin-top:auto;">${escapeHtml(c.lesson_title || c.source_label || "Card manual")}</div>
                      </div>
                    `;
                  })
                  .join("")}
              </div>`
            : ""
        }
      `;
      document.getElementById("btn-fc-banner-start")?.addEventListener("click", () => openFlashcardsStudyModal(dueCards, "Flashcards de Hoje"));
      document.getElementById("btn-fc-banner-start-all")?.addEventListener("click", () => openFlashcardsStudyModal(flashcards, "Todos os Flashcards"));
      document.getElementById("btn-fc-banner-gen")?.addEventListener("click", () => showGenerateFlashcardsModal(null));
      document.getElementById("btn-fc-banner-new")?.addEventListener("click", () => showFlashcardEditorModal(null, null));
      document.getElementById("btn-fc-banner-all")?.addEventListener("click", () => {
        activeReviewFilter = "flashcards";
        document.querySelectorAll("[data-rev-filter]").forEach((b) =>
          b.classList.toggle("active", b.dataset.revFilter === "flashcards")
        );
        loadReviewsView();
      });
    } else {
      fcSec.innerHTML = "";
    }
  }

  // Render Simulado Error Review Blocks (prioritized with tactics)
  const simSec = document.getElementById("reviews-sim-errors-section");
  const showSimSection = ["due", "all", "simulado_errors", "done"].includes(activeReviewFilter);
  if (simSec) {
    const filteredErrors = simErrors.filter((e) => {
      if (activeReviewFilter === "due") return e.status === "pendente" && (e.is_due_today || e.is_overdue);
      if (activeReviewFilter === "done") return e.status === "concluida";
      return e.status === "pendente";
    });
    if (!showSimSection || (!filteredErrors.length && activeReviewFilter !== "simulado_errors")) {
      simSec.innerHTML = "";
    } else if (!filteredErrors.length) {
      simSec.innerHTML = `
        <div class="card">
          <p class="muted" style="margin:0;">Nenhum erro de simulado classificado ainda. Ao corrigir um simulado, classifique as questões erradas para gerar blocos de revisão com prioridade e tática anti-erro.</p>
        </div>
      `;
    } else {
      const prioLabels = { alta: "PRIORIDADE ALTA", media: "PRIORIDADE MÉDIA", baixa: "PRIORIDADE BAIXA" };
      simSec.innerHTML = `
        <div class="row space-between align-center" style="margin-bottom:2px;">
          <strong style="font-size:0.95rem;">Blocos de Revisão — Erros de Simulado (${filteredErrors.length})</strong>
          <small class="muted">Ordenados por prioridade e importância</small>
        </div>
        ${filteredErrors
          .map((e) => {
            const isDone = e.status === "concluida";
            const dueBadge = isDone
              ? `<span class="badge badge-success">Dominado</span>`
              : e.is_overdue
                ? `<span class="badge badge-danger">Atrasada (${formatDateBR(e.due_date)})</span>`
                : e.is_due_today
                  ? `<span class="badge badge-warning">Revisar Hoje</span>`
                  : `<span class="badge">${formatDateBR(e.due_date)}</span>`;
            return `
              <div class="card sim-err-review-card ${isDone ? "done" : ""}">
                <div class="row space-between align-center wrap gap-xs">
                  <div class="row gap-xs align-center wrap">
                    <span class="priority-badge ${escapeHtml(e.priority)}">${prioLabels[e.priority] || "PRIORIDADE"}</span>
                    <strong>Q${String(e.question_num).padStart(2, "0")} • ${escapeHtml(e.subject)}</strong>
                    <span class="badge">${escapeHtml(e.simulado_title)}</span>
                    ${e.exam_color && e.exam_color !== "Única" ? `<span class="badge">Caderno ${escapeHtml(e.exam_color)}</span>` : ""}
                    ${dueBadge}
                  </div>
                  <div class="row gap-xs wrap">
                    <button type="button" class="btn btn-xs btn-secondary" data-err-open-corr="${e.attempt_id}">Ver Correção</button>
                    ${
                      !isDone
                        ? `
                          <button type="button" class="btn btn-xs btn-primary" data-sim-err-done="${e.id}" data-rating="facil">Dominado ✓</button>
                          <button type="button" class="btn btn-xs btn-ghost" data-sim-err-done="${e.id}" data-rating="dificil">Reforçar (24h)</button>
                        `
                        : ""
                    }
                  </div>
                </div>
                <div class="muted" style="font-size:0.82rem;margin-top:6px;">
                  Você marcou: <strong>${escapeHtml(e.user_answer || "Em branco")}</strong> • Gabarito oficial: <strong>${escapeHtml(e.official_answer || "—")}</strong> • Motivo: <strong>${escapeHtml(e.error_reason_label || e.error_reason)}</strong>
                </div>
                <div class="tactic-box">
                  <strong>Tática para não errar mais:</strong> ${escapeHtml(e.tactic)}
                </div>
              </div>
            `;
          })
          .join("")}
      `;
      simSec.querySelectorAll("[data-sim-err-done]").forEach((btn) =>
        btn.addEventListener("click", async () => {
          const rating = btn.dataset.rating;
          await api(`/api/profiles/${pid}/reviews/simulado-errors/${btn.dataset.simErrDone}/complete`, {
            method: "POST",
            body: { rating },
          });
          toast(rating === "dificil" ? "Erro reforçado e reagendado para 24h!" : "Erro de simulado dominado!");
          await loadReviewsView();
        })
      );
      simSec.querySelectorAll("[data-err-open-corr]").forEach((btn) =>
        btn.addEventListener("click", async () => {
          const attId = Number(btn.dataset.errOpenCorr);
          await switchView("simulados");
          await openSimuladoCorrection(attId);
        })
      );
    }
  }

  const listEl = document.getElementById("reviews-list");
  if (!listEl) return;

  if (activeReviewFilter === "simulado_errors" || activeReviewFilter === "flashcards") {
    listEl.innerHTML = "";
    return;
  }

  const filtered = items.filter((r) => {
    if (activeReviewFilter === "due") return r.status === "pendente" && (r.is_due_today || r.is_overdue);
    if (activeReviewFilter === "all") return r.status === "pendente";
    if (activeReviewFilter === "done") return r.status === "concluida";
    return r.status === "pendente" && r.stage === activeReviewFilter;
  });

  if (!filtered.length) {
    if ((simSec && simSec.innerHTML.trim()) || (fcSec && fcSec.innerHTML.trim())) {
      listEl.innerHTML = "";
      return;
    }
    listEl.innerHTML = `
      <div class="card">
        <p class="muted" style="margin:0;">
          ${
            activeReviewFilter === "due"
              ? "Nenhuma revisão pendente para hoje! Conclua aulas em Meus Cursos ou corrija simulados para gerar revisões."
              : "Nenhum item encontrado neste filtro."
          }
        </p>
      </div>
    `;
    return;
  }

  listEl.innerHTML = filtered
    .map((r) => {
      const isDone = r.status === "concluida";
      const dueBadge = isDone
        ? `<span class="badge badge-success">Concluída</span>`
        : r.is_overdue
          ? `<span class="badge badge-danger">Atrasada (${formatDateBR(r.due_date)})</span>`
          : r.is_due_today
            ? `<span class="badge badge-warning">Revisar Hoje</span>`
            : `<span class="badge">${formatDateBR(r.due_date)}</span>`;
      return `
        <div class="list-row ${isDone ? "done" : ""}">
          <div>
            <div class="row-title">${escapeHtml(r.lesson_title)}</div>
            <div class="row-meta">
              <span class="color-dot" style="background:${escapeHtml(r.course_color)}"></span>
              <span>${escapeHtml(r.course_name)}</span>
              <span class="badge">${escapeHtml(r.stage_label)}</span>
              ${dueBadge}
              ${r.pdf_source ? `<span class="badge badge-success">PDF disponível</span>` : ""}
            </div>
          </div>
          <div class="row gap-xs wrap">
            <button class="btn btn-xs btn-secondary" data-rev-open="${r.lesson_id}">Abrir Aula / PDF</button>
            <button class="btn btn-xs btn-ghost" data-rev-fc="${r.lesson_id}">${r.flashcards_count > 0 ? `Flashcards (${r.flashcards_count})` : "+ Flashcards"}</button>
            ${
              !isDone
                ? `
                  <button class="btn btn-xs btn-primary" data-rev-done="${r.id}" data-rating="facil">Retido ✓</button>
                  <button class="btn btn-xs btn-ghost" data-rev-done="${r.id}" data-rating="dificil" title="Reagendar para amanhã">Difícil (24h)</button>
                `
                : ""
            }
          </div>
        </div>
      `;
    })
    .join("");

  listEl.querySelectorAll("[data-rev-open]").forEach((b) =>
    b.addEventListener("click", () => openLessonPlayer(Number(b.dataset.revOpen), "reviews"))
  );
  listEl.querySelectorAll("[data-rev-fc]").forEach((b) =>
    b.addEventListener("click", () => openLessonFlashcardsHub(Number(b.dataset.revFc)))
  );
  listEl.querySelectorAll("[data-rev-done]").forEach((b) =>
    b.addEventListener("click", async () => {
      const rating = b.dataset.rating;
      await api(`/api/profiles/${pid}/reviews/${b.dataset.revDone}/complete`, {
        method: "POST",
        body: { rating },
      });
      toast(
        rating === "dificil"
          ? "Revisão reforçada: reagendada para amanhã (24h)!"
          : "Revisão concluída e retenção registrada!"
      );
      await loadReviewsView();
    })
  );
}

// ---------------------------------------------------------------------------
// 2b. Flashcards — Interactive Flip Deck & PDF/Aula Generator
// ---------------------------------------------------------------------------

function openFlashcardsStudyModal(cards, deckTitle = "Sessão de Flashcards") {
  if (!cards || !cards.length) {
    toast("Nenhum flashcard disponível para estudar agora. Gere a partir de uma aula ou PDF!");
    return;
  }
  const queue = [...cards];
  let idx = 0;
  let flipped = false;
  let showHint = false;
  let reviewedCount = 0;

  function renderCard() {
    if (idx >= queue.length) {
      openModal(
        deckTitle,
        `
        <div class="stack gap-md" style="text-align:center;padding:14px 0;">
          <h3 style="margin:0;">Sessão concluída!</h3>
          <p class="muted" style="margin:0;">Você revisou <strong>${reviewedCount}</strong> flashcard(s). Os próximos intervalos já foram agendados pela Curva de Ebbinghaus.</p>
          <div class="form-actions" style="justify-content:center;">
            <button type="button" class="btn btn-primary" id="btn-fc-done-close">Fechar e Atualizar</button>
          </div>
        </div>
        `
      );
      document.getElementById("btn-fc-done-close")?.addEventListener("click", async () => {
        closeModal();
        if (state.currentView === "reviews") await loadReviewsView();
      });
      return;
    }

    const card = queue[idx];
    const srcTag = card.source_type === "pdf" ? "PDF / Material" : card.source_type === "aula" ? "Aula" : "Manual";
    const pct = Math.round(((idx + 1) / queue.length) * 100);

    openModal(
      `${deckTitle} (${idx + 1}/${queue.length})`,
      `
      <div class="stack gap-sm">
        <div class="wizard-progress-track" style="height:6px;">
          <div class="wizard-progress-fill" style="width:${pct}%;"></div>
        </div>
        <div class="row space-between align-center wrap gap-xs">
          <div class="row gap-xs align-center wrap">
            <span class="badge badge-success">${srcTag}</span>
            ${card.lesson_title ? `<span class="badge">${escapeHtml(card.lesson_title)}</span>` : ""}
          </div>
          ${
            card.hint && !flipped
              ? `<button type="button" class="btn btn-xs btn-ghost" id="btn-fc-hint">${showHint ? "Ocultar Dica" : "Ver Dica"}</button>`
              : ""
          }
        </div>

        <div id="fc-study-card" class="fc-study-card ${flipped ? "flipped" : ""}">
          <span class="fc-face-label">${flipped ? "Verso — Resposta" : "Frente — Pergunta (clique para virar)"}</span>
          <div class="fc-face-text">${escapeHtml(flipped ? card.back : card.front)}</div>
          ${
            !flipped && showHint && card.hint
              ? `<div class="muted" style="font-size:0.84rem;border-top:1px dashed var(--border);padding-top:8px;"><strong>Dica:</strong> ${escapeHtml(card.hint)}</div>`
              : ""
          }
        </div>

        ${
          !flipped
            ? `
              <div class="form-actions" style="justify-content:space-between;">
                <small class="muted">Clique na carta para revelar a resposta</small>
                <button type="button" class="btn btn-primary btn-sm" id="btn-fc-flip">Mostrar Resposta</button>
              </div>
            `
            : `
              <div class="fc-rating-row">
                <button type="button" class="fc-rate-btn hard" data-fc-rate="errei">
                  <span>Errei / Difícil</span>
                  <small>Revisar em 24h</small>
                </button>
                <button type="button" class="fc-rate-btn good" data-fc-rate="medio">
                  <span>Lembrei (Bom)</span>
                  <small>Curva Ebbinghaus</small>
                </button>
                <button type="button" class="fc-rate-btn easy" data-fc-rate="facil">
                  <span>Fácil</span>
                  <small>Intervalo longo</small>
                </button>
              </div>
            `
        }
      </div>
      `,
      true
    );

    const doFlip = () => {
      flipped = !flipped;
      renderCard();
    };
    document.getElementById("fc-study-card")?.addEventListener("click", doFlip);
    document.getElementById("btn-fc-flip")?.addEventListener("click", doFlip);
    document.getElementById("btn-fc-hint")?.addEventListener("click", (e) => {
      e.stopPropagation();
      showHint = !showHint;
      renderCard();
    });

    document.querySelectorAll("[data-fc-rate]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const rating = btn.dataset.fcRate;
        await api(`/api/profiles/${state.profile.id}/flashcards/${card.id}/review`, {
          method: "POST",
          body: { rating },
        });
        reviewedCount += 1;
        idx += 1;
        flipped = false;
        showHint = false;
        renderCard();
      })
    );
  }

  renderCard();
}

async function showGenerateFlashcardsModal(preselectedLessonId = null) {
  if (!state.profile) return;
  const pid = state.profile.id;
  const lessons = await api(`/api/profiles/${pid}/lessons`);
  if (!lessons.length) {
    toast("Adicione ou importe pelo menos uma aula em Meus Cursos antes de gerar flashcards.", true);
    return;
  }

  const targetId = preselectedLessonId || state.activeLesson?.id || lessons[0].id;
  const selectedLesson = lessons.find((l) => l.id === Number(targetId)) || lessons[0];

  openModal(
    "Gerar Flashcards da Aula / PDF",
    `
    <form id="form-gen-fc" class="form-grid">
      <label>Escolha a Aula
        <select id="fc-gen-lesson" class="input">
          ${lessons
            .map(
              (l) => `<option value="${l.id}" ${l.id === selectedLesson.id ? "selected" : ""}>${escapeHtml(l.course_name || "")} — ${escapeHtml(l.title)}${l.pdf_source ? " [PDF/Material]" : ""}${l.completed ? " ✓" : ""}</option>`
            )
            .join("")}
        </select>
      </label>
      <div class="form-row-2">
        <label>Base de geração
          <select id="fc-gen-source" class="input">
            <option value="auto" selected>Automático (PDF/Slide + Anotações da Aula)</option>
            <option value="pdf">Priorizar PDF / Material da Aula</option>
            <option value="aula">Somente Aula e minhas Anotações</option>
          </select>
        </label>
        <label>Quantidade de Flashcards
          <select id="fc-gen-count" class="input">
            <option value="5">5 flashcards</option>
            <option value="8" selected>8 flashcards (Recomendado)</option>
            <option value="10">10 flashcards</option>
            <option value="12">12 flashcards</option>
          </select>
        </label>
      </div>
      <label>Foco específico (opcional)
        <textarea id="fc-gen-focus" class="input" rows="2" placeholder="Ex: Fórmulas mais cobradas, competências da redação, conceitos que confundo..."></textarea>
      </label>
      <small class="muted">Com chave Gemini configurada, a IA lê o conteúdo do PDF/material e gera perguntas de alta retenção. Sem chave, o extrator local cria flashcards direto dos tópicos e definições do material.</small>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" id="btn-fc-gen-submit" class="btn btn-primary">Gerar Flashcards</button>
      </div>
    </form>
    `
  );

  document.getElementById("form-gen-fc").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("btn-fc-gen-submit");
    btn.disabled = true;
    btn.textContent = "Lendo PDF/aula e gerando...";
    try {
      const res = await api(`/api/profiles/${pid}/flashcards/generate`, {
        method: "POST",
        body: {
          lesson_id: Number(document.getElementById("fc-gen-lesson").value),
          prefer_source: document.getElementById("fc-gen-source").value,
          count: Number(document.getElementById("fc-gen-count").value) || 8,
          focus_notes: document.getElementById("fc-gen-focus").value.trim(),
        },
      });
      closeModal();
      const via = res.used_ai ? "via Gemini IA" : "via extrator local";
      const srcInfo = res.source_type === "pdf" ? `do material "${res.source_label}"` : "da aula";
      toast(`${res.created_count} flashcard(s) criado(s) ${srcInfo} (${via})!`);
      if (state.currentView === "reviews") await loadReviewsView();
      if (res.flashcards && res.flashcards.length) {
        openFlashcardsStudyModal(res.flashcards, `Novos Flashcards (${res.source_label})`);
      }
    } catch (err) {
      toast(err.message, true);
      btn.disabled = false;
      btn.textContent = "Gerar Flashcards";
    }
  });
}

async function showFlashcardEditorModal(existing = null, defaultLessonId = null) {
  if (!state.profile) return;
  const pid = state.profile.id;
  const lessons = await api(`/api/profiles/${pid}/lessons`);
  const isEdit = Boolean(existing);
  const selLesson = existing?.lesson_id || defaultLessonId || "";

  openModal(
    isEdit ? "Editar Flashcard" : "+ Novo Flashcard Manual",
    `
    <form id="form-fc-editor" class="form-grid">
      ${
        !isEdit
          ? `
            <label>Vincular a uma Aula (opcional)
              <select id="fc-ed-lesson" class="input">
                <option value="">Sem aula específica (card avulso)</option>
                ${lessons
                  .map(
                    (l) => `<option value="${l.id}" ${Number(selLesson) === l.id ? "selected" : ""}>${escapeHtml(l.course_name || "")} — ${escapeHtml(l.title)}</option>`
                  )
                  .join("")}
              </select>
            </label>
          `
          : ""
      }
      <label>Frente (Pergunta / Gatilho)
        <textarea id="fc-ed-front" class="input" rows="2" required placeholder="Ex: Quais são os 5 elementos obrigatórios da Proposta de Intervenção no ENEM?">${escapeHtml(existing?.front || "")}</textarea>
      </label>
      <label>Verso (Resposta)
        <textarea id="fc-ed-back" class="input" rows="3" required placeholder="Ex: Agente, Ação, Meio/Modo, Efeito/Finalidade e Detalhamento.">${escapeHtml(existing?.back || "")}</textarea>
      </label>
      <label>Dica (opcional)
        <input type="text" id="fc-ed-hint" class="input" value="${escapeHtml(existing?.hint || "")}" placeholder="Ex: Mnemonico AAMED" />
      </label>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "Salvar Alterações" : "Criar Flashcard"}</button>
      </div>
    </form>
    `
  );

  document.getElementById("form-fc-editor").addEventListener("submit", async (e) => {
    e.preventDefault();
    const front = document.getElementById("fc-ed-front").value.trim();
    const back = document.getElementById("fc-ed-back").value.trim();
    const hint = document.getElementById("fc-ed-hint").value.trim();
    if (isEdit) {
      await api(`/api/profiles/${pid}/flashcards/${existing.id}`, {
        method: "PATCH",
        body: { front, back, hint },
      });
      toast("Flashcard atualizado!");
    } else {
      const lidVal = document.getElementById("fc-ed-lesson")?.value;
      await api(`/api/profiles/${pid}/flashcards`, {
        method: "POST",
        body: {
          lesson_id: lidVal ? Number(lidVal) : null,
          front,
          back,
          hint,
          source_type: "manual",
        },
      });
      toast("Flashcard criado!");
    }
    closeModal();
    if (state.currentView === "reviews") await loadReviewsView();
  });
}

async function openLessonFlashcardsHub(lessonId) {
  if (!state.profile || !lessonId) return;
  const pid = state.profile.id;
  const [lesson, cards] = await Promise.all([
    api(`/api/profiles/${pid}/lessons/${lessonId}`),
    api(`/api/profiles/${pid}/flashcards?lesson_id=${lessonId}`),
  ]);

  openModal(
    `Flashcards — ${lesson.title}`,
    `
    <div class="stack gap-md">
      <div class="row space-between align-center wrap gap-xs">
        <div>
          <strong>${cards.length} flashcard(s) vinculado(s) a esta aula</strong>
          <div class="muted" style="font-size:0.82rem;">${lesson.pdf_source ? `Material detectado: ${escapeHtml(lesson.pdf_title || "PDF da aula")}` : "Sem PDF anexado (usa título, descrição e anotações da aula)"}</div>
        </div>
        <div class="row gap-xs wrap">
          ${cards.length ? `<button type="button" class="btn btn-primary btn-sm" id="btn-hub-study">Estudar Agora (${cards.length})</button>` : ""}
          <button type="button" class="btn btn-secondary btn-sm" id="btn-hub-gen">Gerar do PDF / Aula</button>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-hub-new">+ Manual</button>
        </div>
      </div>
      ${
        cards.length
          ? `<div class="stack gap-xs" style="max-height:320px;overflow-y:auto;">
              ${cards
                .map(
                  (c) => `
                  <div class="fc-mini-card">
                    <div class="fc-mini-front">${escapeHtml(c.front)}</div>
                    <div class="fc-mini-back">${escapeHtml(c.back)}</div>
                  </div>
                `
                )
                .join("")}
            </div>`
          : `<p class="muted" style="margin:0;">Ainda não há flashcards para esta aula. Clique em <strong>Gerar do PDF / Aula</strong> para criar automaticamente!</p>`
      }
    </div>
    `,
    true
  );

  document.getElementById("btn-hub-study")?.addEventListener("click", () => {
    openFlashcardsStudyModal(cards, `Flashcards — ${lesson.title}`);
  });
  document.getElementById("btn-hub-gen")?.addEventListener("click", () => {
    showGenerateFlashcardsModal(lessonId);
  });
  document.getElementById("btn-hub-new")?.addEventListener("click", () => {
    showFlashcardEditorModal(null, lessonId);
  });
}

function updateReviewsNavBadge(count) {
  const el = document.getElementById("nav-reviews-badge");
  if (!el) return;
  if (count > 0) {
    el.textContent = count > 99 ? "99+" : String(count);
    el.classList.remove("hidden");
  } else {
    el.classList.add("hidden");
  }
}

// ---------------------------------------------------------------------------
// 3. Smart Study Survey, Viability Banner & Post-Import Course Schedule Prompt
// ---------------------------------------------------------------------------

async function renderScheduleViabilityPanel() {
  const panel = document.getElementById("schedule-viability-panel");
  if (!panel || !state.profile) return;
  try {
    const v = await api(`/api/profiles/${state.profile.id}/schedule/analyze`, {
      method: "POST",
      body: {},
    });
    panel.classList.remove("hidden");

    const statusBadge =
      v.status === "insuficiente"
        ? `<span class="badge badge-danger">Tempo Insuficiente</span>`
        : v.status === "apertado"
          ? `<span class="badge badge-warning">Margem Apertada</span>`
          : `<span class="badge badge-success">Ritmo Viável</span>`;

    const ll = v.learning_level || {};
    const accBadge =
      ll.accuracy_pct !== null && ll.accuracy_pct !== undefined
        ? `<span class="badge badge-success">${ll.accuracy_pct}% Diagnóstico</span>`
        : `<span class="badge badge-warning">Sem Simulado Diagnóstico</span>`;

    const critChips = (v.critical_subjects || [])
      .map((s) => `<span class="badge badge-danger">Prioridade: ${escapeHtml(s)}</span>`)
      .join("");
    const diffChips = (v.difficulty_subjects || [])
      .map((s) => `<span class="badge badge-warning">Reforçar: ${escapeHtml(s)}</span>`)
      .join("");
    const calosHtml =
      critChips || diffChips
        ? `<div class="row gap-xs wrap" style="margin-top:6px;">${critChips}${diffChips}</div>`
        : `<small class="muted block" style="margin-top:4px;">Responda o questionário do perfil para mapear suas matérias prioritárias.</small>`;

    const blockerHtml = (v.blocker_strategies || []).length
      ? `<ul style="margin:6px 0 0 16px;padding:0;font-size:0.8rem;color:var(--muted);">
           ${v.blocker_strategies.slice(0, 3).map((b) => `<li style="margin-bottom:3px;">${escapeHtml(b.strategy)}</li>`).join("")}
         </ul>`
      : "";

    const alertsHtml = (v.alerts || [])
      .map(
        (al) => `
        <div class="viability-alert ${al.level}">
          <div>
            <strong>${escapeHtml(al.title)}</strong>
            <div class="muted" style="font-size:0.84rem;margin-top:2px;">${escapeHtml(al.message)}</div>
          </div>
          ${
            v.status === "insuficiente" && v.recommended_daily_minutes > v.daily_minutes
              ? `<button type="button" class="btn btn-sm btn-warning" id="btn-apply-rec-min">Ajustar para ${v.recommended_daily_minutes} min/dia</button>`
              : ""
          }
        </div>
      `
      )
      .join("");

    panel.innerHTML = `
      <div class="row space-between align-center wrap gap-sm">
        <div class="row gap-xs align-center wrap">
          <strong>${escapeHtml(v.exam_name)}${v.target_segment ? ` • ${escapeHtml(v.target_segment)}` : ""}</strong>
          <span class="badge">${escapeHtml(v.cutoff_label)}</span>
          <span class="badge">${escapeHtml(v.study_reality_label || "Somente estuda")}</span>
          ${statusBadge}
        </div>
        <div class="row gap-sm align-center wrap" style="font-size:0.84rem;">
          <span class="muted">Necessário: <strong>${v.required_hours}h</strong> (${v.pending_lessons_count} aulas + prática)</span>
          ${
            v.available_hours !== null
              ? `<span class="muted">Disponível até ${formatDateBR(v.exam_date)}: <strong>${v.available_hours}h</strong></span>`
              : `<span class="muted">Término estimado: <strong>${formatDateBR(v.projected_end_date)}</strong> (~${v.estimated_weeks} sem.)</span>`
          }
        </div>
      </div>

      <div class="strategic-panel-grid">
        <div class="strategic-subcard">
          <div class="row space-between align-center wrap gap-xs" style="margin-bottom:6px;">
            <strong style="font-size:0.9rem;">Nível de Aprendizado (Simulados Diagnósticos)</strong>
            ${accBadge}
          </div>
          <div style="font-weight:700;color:var(--accent-label);font-size:0.92rem;margin-bottom:4px;">${escapeHtml(ll.tier || "Consolidação")}</div>
          <p class="muted" style="margin:0 0 8px;font-size:0.83rem;">${escapeHtml(ll.description || "")}</p>
          <div class="row space-between align-center wrap gap-xs">
            <span class="badge" style="font-size:0.74rem;">${escapeHtml(ll.recommended_split || "")}</span>
            ${
              ll.needs_diagnostic_simulado
                ? `<button type="button" id="btn-viab-go-diag-sim" class="btn btn-xs btn-primary">Fazer Simulado Diagnóstico</button>`
                : ""
            }
          </div>
        </div>

        <div class="strategic-subcard">
          <div class="row space-between align-center" style="margin-bottom:4px;">
            <strong style="font-size:0.9rem;">Matérias Prioritárias &amp; Estratégia</strong>
            <button type="button" id="btn-viab-redo-diag" class="btn btn-xs btn-ghost">Atualizar Perfil</button>
          </div>
          ${calosHtml}
          <p class="muted" style="margin:8px 0 0;font-size:0.8rem;">${escapeHtml(v.study_reality_note || "")}</p>
          ${blockerHtml}
          ${v.blockers_feeling ? `<p class="muted" style="margin:6px 0 0;font-size:0.78rem;font-style:italic;">"${escapeHtml(v.blockers_feeling)}"</p>` : ""}
        </div>
      </div>

      ${alertsHtml}
    `;

    document.getElementById("btn-viab-redo-diag")?.addEventListener("click", () => showStudySurveyModal());
    document.getElementById("btn-viab-go-diag-sim")?.addEventListener("click", () => switchView("simulados"));

    const applyBtn = document.getElementById("btn-apply-rec-min");
    if (applyBtn) {
      applyBtn.addEventListener("click", async () => {
        await api(`/api/profiles/${state.profile.id}`, {
          method: "PATCH",
          body: { daily_minutes: v.recommended_daily_minutes },
        });
        state.profile = await api(`/api/profiles/${state.profile.id}`);
        await api(`/api/profiles/${state.profile.id}/schedule/generate`, {
          method: "POST",
          body: { daily_minutes: v.recommended_daily_minutes, replace_pending: true },
        });
        toast(`Rotina atualizada para ${v.recommended_daily_minutes} min/dia e cronograma readaptado!`);
        await loadScheduleView();
      });
    }
  } catch {
    panel.classList.add("hidden");
  }
}

const TRACK_SUBJECTS_MAP = {
  enem: [
    "Redação",
    "Matemática",
    "Biologia",
    "Química",
    "Física",
    "Linguagens e Interpretação",
    "História",
    "Geografia",
    "Filosofia e Sociologia",
    "Língua Estrangeira (Inglês/Espanhol)",
  ],
  vestibular: [
    "Redação",
    "Língua Portuguesa e Literatura",
    "Obras Literárias",
    "Matemática",
    "Biologia",
    "Química",
    "Física",
    "História",
    "Geografia",
    "Inglês / Língua Estrangeira",
  ],
  militar: [
    "Matemática",
    "Física",
    "Química",
    "Língua Portuguesa",
    "Redação",
    "Inglês",
    "História",
    "Geografia",
  ],
};

// Exact subjects per specific exam / military concurso (no irrelevant subjects!)
const EXAM_SPECIFIC_SUBJECTS_MAP = [
  // Carreiras Militares
  { key: "ita", label: "ITA", track: "militar", keywords: ["ita"], subjects: ["Matemática", "Física", "Química", "Língua Portuguesa", "Inglês", "Redação"] },
  { key: "ime", label: "IME", track: "militar", keywords: ["ime"], subjects: ["Matemática", "Física", "Química", "Língua Portuguesa", "Inglês", "Redação"] },
  { key: "afa", label: "AFA", track: "militar", keywords: ["afa"], subjects: ["Matemática", "Física", "Língua Portuguesa", "Inglês", "Redação"] },
  { key: "espcex", label: "EsPCEx", track: "militar", keywords: ["espcex"], subjects: ["Matemática", "Física", "Química", "Língua Portuguesa", "Redação", "Inglês", "História", "Geografia"] },
  { key: "efomm", label: "EFOMM", track: "militar", keywords: ["efomm"], subjects: ["Matemática", "Física", "Língua Portuguesa", "Inglês", "Redação"] },
  { key: "escola_naval", label: "Escola Naval", track: "militar", keywords: ["escola naval"], subjects: ["Matemática", "Física", "Língua Portuguesa", "Inglês", "Redação"] },
  { key: "epcar", label: "EPCAR", track: "militar", keywords: ["epcar"], subjects: ["Língua Portuguesa", "Matemática", "Inglês", "Redação"] },
  { key: "colegio_naval", label: "Colégio Naval", track: "militar", keywords: ["colegio naval"], subjects: ["Matemática", "Inglês", "Língua Portuguesa", "Redação", "Estudos Sociais (História e Geografia)", "Ciências (Física, Química e Biologia)"] },
  { key: "esa", label: "ESA", track: "militar", keywords: ["esa"], subjects: ["Matemática", "Língua Portuguesa", "Redação", "História do Brasil", "Geografia do Brasil", "Inglês"] },
  { key: "eear", label: "EEAR (CFS)", track: "militar", keywords: ["eear", "cfs"], subjects: ["Língua Portuguesa", "Inglês", "Matemática", "Física"] },
  { key: "eam", label: "EAM", track: "militar", keywords: ["eam", "aprendizes marinheiros"], subjects: ["Língua Portuguesa", "Matemática", "Ciências (Física e Química)", "Inglês"] },
  // ENEM
  { key: "enem", label: "ENEM", track: "enem", keywords: ["enem"], subjects: ["Redação", "Linguagens e Interpretação", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Língua Estrangeira (Inglês/Espanhol)"] },
  // Vestibulares Tradicionais
  { key: "fuvest", label: "FUVEST (USP)", track: "vestibular", keywords: ["fuvest", "usp"], subjects: ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (FUVEST)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Inglês"] },
  { key: "unicamp", label: "UNICAMP", track: "vestibular", keywords: ["unicamp", "comvest"], subjects: ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (UNICAMP)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Inglês"] },
  { key: "unesp", label: "UNESP", track: "vestibular", keywords: ["unesp", "vunesp"], subjects: ["Redação", "Língua Portuguesa e Literatura", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Inglês"] },
  { key: "uerj", label: "UERJ", track: "vestibular", keywords: ["uerj"], subjects: ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (UERJ)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Língua Estrangeira"] },
  { key: "uece", label: "UECE", track: "vestibular", keywords: ["uece"], subjects: ["Redação", "Língua Portuguesa e Literatura", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Língua Estrangeira"] },
  { key: "ufpr", label: "UFPR", track: "vestibular", keywords: ["ufpr"], subjects: ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (UFPR)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Língua Estrangeira"] },
  { key: "ufrgs", label: "UFRGS", track: "vestibular", keywords: ["ufrgs"], subjects: ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (UFRGS)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Língua Estrangeira"] },
  { key: "ufsc", label: "UFSC", track: "vestibular", keywords: ["ufsc"], subjects: ["Redação", "Língua Portuguesa e Literatura", "Obras Literárias (UFSC)", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Língua Estrangeira"] },
  { key: "unb", label: "UnB (Cebraspe)", track: "vestibular", keywords: ["unb", "cebraspe"], subjects: ["Redação", "Língua Portuguesa e Literatura", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Filosofia e Sociologia", "Língua Estrangeira"] },
  { key: "famerp", label: "FAMERP / Medicina SP", track: "vestibular", keywords: ["famerp", "famema", "santa casa", "einstein", "unifesp", "puc", "mackenzie"], subjects: ["Redação", "Língua Portuguesa e Literatura", "Matemática", "Física", "Química", "Biologia", "História", "Geografia", "Inglês"] },
];

function resolveSurveySubjects(activeTracks, examName = "", targetSegment = "") {
  const norm = (s) =>
    String(s || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  const hay = ` ${norm(examName)} ${norm(targetSegment)} `;
  const subjects = [];
  const labels = [];
  const coveredTracks = new Set();

  EXAM_SPECIFIC_SUBJECTS_MAP.forEach((spec) => {
    if (!activeTracks.includes(spec.track)) return;
    const hit = spec.keywords.some((kw) => hay.includes(` ${norm(kw)} `));
    if (hit) {
      coveredTracks.add(spec.track);
      if (!labels.includes(spec.label)) labels.push(spec.label);
      spec.subjects.forEach((s) => {
        if (!subjects.includes(s)) subjects.push(s);
      });
    }
  });

  const trackFallbacks = { enem: "ENEM", vestibular: "Vestibular", militar: "Carreira Militar" };
  activeTracks.forEach((tr) => {
    if (!coveredTracks.has(tr)) {
      labels.push(trackFallbacks[tr] || tr);
      (TRACK_SUBJECTS_MAP[tr] || []).forEach((s) => {
        if (!subjects.includes(s)) subjects.push(s);
      });
    }
  });

  return {
    examLabel: labels.join(" + ") || "ENEM",
    subjects,
  };
}

const BLOCKER_OPTIONS = [
  { key: "procrastinacao", label: "Dificuldade para começar" },
  { key: "constancia", label: "Falta de constância / acúmulo" },
  { key: "ansiedade_cansaco", label: "Cansaço mental ou ansiedade" },
  { key: "distracoes", label: "Distrações / falta de foco" },
  { key: "falta_base", label: "Lacunas na base teórica" },
  { key: "tempo_prova", label: "Falta de tempo para terminar provas" },
  { key: "retencao", label: "Esqueço rápido o que estudei" },
  { key: "medo_errar", label: "Travar nas questões difíceis" },
];

const SEGMENT_PRESETS_BY_TRACK = {
  enem: ["Medicina", "Direito", "Psicologia", "Engenharia", "Ciência da Computação", "Odontologia", "Arquitetura"],
  vestibular: ["Medicina", "Direito", "Psicologia", "Engenharia", "Ciência da Computação", "Odontologia", "Economia"],
  militar: ["ITA", "IME", "AFA", "EsPCEx", "EFOMM", "Escola Naval", "EPCAR", "Colégio Naval", "ESA", "EEAR", "EAM"],
};

const EXAM_NAME_CHIPS_BY_TRACK = {
  vestibular: ["FUVEST", "UNICAMP", "UNESP", "UERJ", "UECE", "UFRGS", "UFPR", "UFSC", "UnB", "FAMERP", "Santa Casa", "Albert Einstein"],
  militar: ["ITA", "IME", "AFA", "EsPCEx", "EFOMM", "Escola Naval", "EPCAR", "Colégio Naval", "ESA", "EEAR", "EAM"],
};

function showStudySurveyModal(onDone = null) {
  const p = state.profile || {};
  const diag = p.diagnostic || {};
  const TOTAL_STEPS = 9;

  const initCats = Array.isArray(p.exam_categories) && p.exam_categories.length
    ? p.exam_categories
    : [p.exam_category || "enem"];

  const draft = {
    step: 1,
    exam_category: initCats[0] || "enem",
    exam_categories: new Set(initCats),
    exam_name: p.exam_name || "ENEM",
    target_segment: p.target_segment || "",
    cutoff_level: p.cutoff_level || "medio",
    exam_date: p.exam_date || "",
    study_only: p.study_only || "somente_estuda",
    preferred_shift: diag.preferred_shift || "manha",
    daily_minutes: p.daily_minutes || 120,
    study_days: new Set(
      (p.study_days || "0,1,2,3,4").split(",").map((s) => Number(s.trim())).filter((n) => !Number.isNaN(n))
    ),
    self_level: diag.self_level || "intermediario",
    diagnostic_done: Boolean(diag.diagnostic_done),
    diagnostic_score_correct: diag.diagnostic_score_correct ?? "",
    diagnostic_score_total: diag.diagnostic_score_total ?? 90,
    diagnostic_notes: diag.diagnostic_notes || "",
    subject_difficulties: { ...(diag.subject_difficulties || {}) },
    blockers: new Set(diag.blockers || []),
    blockers_feeling: diag.blockers_feeling || "",
  };

  function advance(autoDelay = 160) {
    if (draft.step < TOTAL_STEPS) {
      setTimeout(() => {
        draft.step += 1;
        renderWizardStep();
      }, autoDelay);
    }
  }

  function orderedDraftTracks() {
    const ordered = ["enem", "vestibular", "militar"].filter((t) => draft.exam_categories.has(t));
    return ordered.length ? ordered : ["enem"];
  }

  function renderWizardStep() {
    const pct = Math.round((draft.step / TOTAL_STEPS) * 100);
    const activeTracks = orderedDraftTracks();
    draft.exam_category = activeTracks[0];
    const resolved = resolveSurveySubjects(activeTracks, draft.exam_name, draft.target_segment);
    const subjects = resolved.subjects;
    subjects.forEach((s) => {
      if (!draft.subject_difficulties[s]) draft.subject_difficulties[s] = "medio";
    });

    const stepTopics = [
      "Objetivo",
      "Curso / Carreira",
      "Concorrência",
      "Sua Rotina",
      "Tempo & Dias",
      "Base Atual",
      "Simulado Diagnóstico",
      "Matérias",
      "Seus Desafios",
    ];
    const currentTopic = stepTopics[draft.step - 1] || "";

    let questionHtml = "";
    let showNextBtn = true;

    if (draft.step === 1) {
      const hasCustomTrack = activeTracks.some((t) => t !== "enem");
      const examChips = [];
      activeTracks.forEach((tr) => {
        (EXAM_NAME_CHIPS_BY_TRACK[tr] || []).forEach((ex) => {
          if (!examChips.includes(ex)) examChips.push(ex);
        });
      });
      questionHtml = `
        <h3 class="wizard-question-title">Quais provas você está preparando neste perfil?</h3>
        <p class="wizard-question-sub">Você pode marcar <strong>1 ou mais nichos</strong> (ex: ENEM + Vestibular). A aba de Simulados e as matérias da pesquisa serão filtradas exatamente para a prova escolhida.</p>
        <div class="wizard-choice-stack" id="wiz-q1-tracks">
          ${[
            ["enem", "ENEM", "SISU, ProUni e universidades federais"],
            ["vestibular", "Vestibular Específico", "FUVEST, UECE, UNICAMP, UNESP, UERJ e outros"],
            ["militar", "Carreira Militar", "ITA, IME, EsPCEx, AFA, EFOMM, Escola Naval, EPCAR, ESA, EEAR..."],
          ]
            .map(
              ([k, lbl, sub]) => `
              <button type="button" class="wizard-choice-card ${draft.exam_categories.has(k) ? "selected" : ""}" data-track="${k}">
                <div><strong>${lbl}</strong><small>${sub}</small></div>
                <span class="wizard-choice-arrow">${draft.exam_categories.has(k) ? "✓" : "+"}</span>
              </button>`
            )
            .join("")}
        </div>
        <div id="wiz-exam-name-wrap" class="${hasCustomTrack ? "" : "hidden"}" style="margin-top:4px;">
          <label style="display:flex;flex-direction:column;gap:6px;font-size:0.84rem;font-weight:600;color:var(--muted);">
            Qual concurso / vestibular específico? (define as matérias exatas do edital)
            <div class="row gap-xs wrap" id="wiz-q1-exam-chips">
              ${examChips
                .map(
                  (ex) => `<button type="button" class="chip chip-sm ${draft.exam_name.toLowerCase().includes(ex.toLowerCase()) ? "active" : ""}" data-exam-chip="${escapeHtml(ex)}">${escapeHtml(ex)}</button>`
                )
                .join("")}
            </div>
            <input type="text" id="wiz-exam-name" class="input" value="${escapeHtml(draft.exam_name)}" placeholder="Ex: FUVEST, UECE, AFA, EsPCEx, ITA, ESA, EEAR..." />
          </label>
        </div>
      `;
    } else if (draft.step === 2) {
      const segs = [];
      activeTracks.forEach((tr) => {
        (SEGMENT_PRESETS_BY_TRACK[tr] || []).forEach((s) => {
          if (!segs.includes(s)) segs.push(s);
        });
      });
      questionHtml = `
        <h3 class="wizard-question-title">Qual curso ou carreira você quer conquistar?</h3>
        <p class="wizard-question-sub">Usamos essa escolha para priorizar as matérias de maior peso na sua nota.</p>
        <div class="row gap-xs wrap" id="wiz-q2-segs">
          ${segs
            .map(
              (s) => `<button type="button" class="chip ${draft.target_segment.toLowerCase() === s.toLowerCase() ? "active" : ""}" data-seg="${escapeHtml(s)}">${escapeHtml(s)}</button>`
            )
            .join("")}
        </div>
        <input type="text" id="wiz-segment" class="input" value="${escapeHtml(draft.target_segment)}" placeholder="Ou digite outro curso / carreira..." />
      `;
    } else if (draft.step === 3) {
      showNextBtn = false;
      questionHtml = `
        <h3 class="wizard-question-title">Qual é o nível de concorrência da sua vaga?</h3>
        <p class="wizard-question-sub">Isso calibra a intensidade de revisões, exercícios e simulados no cronograma.</p>
        <div class="wizard-choice-stack" id="wiz-q3-cutoff">
          ${[
            ["baixo", "Nota de corte mais acessível", "Ritmo leve e sustentável, focado nas aulas essenciais"],
            ["medio", "Concorrência intermediária", "Equilíbrio entre aulas, PDFs, questões e revisões espaçadas"],
            ["alto", "Alta concorrência", "Ex.: Medicina, ITA ou IME — foco intensivo em prática e revisão"],
          ]
            .map(
              ([k, lbl, sub]) => `
              <button type="button" class="wizard-choice-card ${draft.cutoff_level === k ? "selected" : ""}" data-cutoff="${k}">
                <div><strong>${lbl}</strong><small>${sub}</small></div>
                <span class="wizard-choice-arrow">→</span>
              </button>`
            )
            .join("")}
        </div>
      `;
    } else if (draft.step === 4) {
      showNextBtn = false;
      questionHtml = `
        <h3 class="wizard-question-title">Hoje você só estuda ou concilia com outras atividades?</h3>
        <p class="wizard-question-sub">O cronograma respeita sua energia real para evitar acúmulo e esgotamento.</p>
        <div class="wizard-choice-stack" id="wiz-q4-reality">
          ${[
            ["somente_estuda", "Só estudo", "Dedicação integral aos estudos"],
            ["escola_faculdade", "Estudo + Escola ou Faculdade", "Concilio com aulas regulares"],
            ["trabalho_parcial", "Estudo + Trabalho (meio período)", "Estágio ou jornada parcial"],
            ["trabalho_integral", "Estudo + Trabalho (tempo integral)", "Jornada cheia + estudo focado"],
          ]
            .map(
              ([k, lbl, sub]) => `
              <button type="button" class="wizard-choice-card ${draft.study_only === k ? "selected" : ""}" data-reality="${k}">
                <div><strong>${lbl}</strong><small>${sub}</small></div>
                <span class="wizard-choice-arrow">→</span>
              </button>`
            )
            .join("")}
        </div>
      `;
    } else if (draft.step === 5) {
      questionHtml = `
        <h3 class="wizard-question-title">Quanto tempo por dia e em quais dias você consegue estudar?</h3>
        <p class="wizard-question-sub">Se o tempo for curto para os cursos importados, o app vai te avisar e sugerir ajustes.</p>
        <div class="row gap-xs wrap" id="wiz-q5-presets">
          ${[
            [60, "1h / dia"],
            [90, "1h30 / dia"],
            [120, "2h / dia"],
            [180, "3h / dia"],
            [240, "4h / dia"],
          ]
            .map(
              ([m, lbl]) => `<button type="button" class="chip chip-sm ${Number(draft.daily_minutes) === m ? "active" : ""}" data-min="${m}">${lbl}</button>`
            )
            .join("")}
        </div>
        <div class="form-row-2">
          <label style="display:flex;flex-direction:column;gap:5px;font-size:0.84rem;font-weight:600;color:var(--muted);">Minutos por dia
            <input type="number" id="wiz-daily" class="input" min="15" max="720" value="${draft.daily_minutes}" />
          </label>
          <label style="display:flex;flex-direction:column;gap:5px;font-size:0.84rem;font-weight:600;color:var(--muted);">Turno mais produtivo
            <select id="wiz-shift" class="input">
              <option value="manha" ${draft.preferred_shift === "manha" ? "selected" : ""}>Manhã</option>
              <option value="tarde" ${draft.preferred_shift === "tarde" ? "selected" : ""}>Tarde</option>
              <option value="noite" ${draft.preferred_shift === "noite" ? "selected" : ""}>Noite</option>
              <option value="madrugada" ${draft.preferred_shift === "madrugada" ? "selected" : ""}>Madrugada</option>
            </select>
          </label>
        </div>
        <div class="form-row-2">
          <label style="display:flex;flex-direction:column;gap:5px;font-size:0.84rem;font-weight:600;color:var(--muted);">Dias da semana
            <div class="day-pills" id="wiz-days">
              ${WEEKDAYS.map(
                (wd, i) => `<button type="button" class="day-pill ${draft.study_days.has(i) ? "selected" : ""}" data-day="${i}">${wd}</button>`
              ).join("")}
            </div>
          </label>
          <label style="display:flex;flex-direction:column;gap:5px;font-size:0.84rem;font-weight:600;color:var(--muted);">Data prevista da prova (opcional)
            <input type="date" id="wiz-date" class="input" value="${escapeHtml(draft.exam_date)}" />
          </label>
        </div>
      `;
    } else if (draft.step === 6) {
      showNextBtn = false;
      questionHtml = `
        <h3 class="wizard-question-title">Como você avalia sua base teórica atual?</h3>
        <p class="wizard-question-sub">Isso ajuda a definir o equilíbrio entre teoria, exercícios e revisão.</p>
        <div class="wizard-choice-stack" id="wiz-q6-level">
          ${[
            ["iniciante", "Construindo a base", "Ainda tenho muitas dúvidas nos fundamentos"],
            ["intermediario", "Nível intermediário", "Domino parte do conteúdo, mas tenho lacunas importantes"],
            ["avancado", "Nível avançado", "Tenho boa base teórica e quero foco em revisão e nota alta"],
          ]
            .map(
              ([k, lbl, sub]) => `
              <button type="button" class="wizard-choice-card ${draft.self_level === k ? "selected" : ""}" data-level="${k}">
                <div><strong>${lbl}</strong><small>${sub}</small></div>
                <span class="wizard-choice-arrow">→</span>
              </button>`
            )
            .join("")}
        </div>
      `;
    } else if (draft.step === 7) {
      questionHtml = `
        <h3 class="wizard-question-title">Você já fez algum simulado diagnóstico recentemente?</h3>
        <p class="wizard-question-sub">O resultado calibra a Descrição do Nível de Aprendizado lá no seu Cronograma.</p>
        <div class="reality-grid" id="wiz-q7-choice">
          <button type="button" class="reality-opt ${!draft.diagnostic_done ? "selected" : ""}" data-done="0">
            <strong>Ainda não fiz</strong>
            <small>Quero começar e fazer um simulado diagnóstico no app</small>
          </button>
          <button type="button" class="reality-opt ${draft.diagnostic_done ? "selected" : ""}" data-done="1">
            <strong>Sim, já fiz</strong>
            <small>Informar minha pontuação aproximada agora</small>
          </button>
        </div>
        <div id="wiz-diag-scores" class="form-grid ${draft.diagnostic_done ? "" : "hidden"}" style="margin-top:4px;">
          <div class="form-row-2">
            <label style="display:flex;flex-direction:column;gap:5px;font-size:0.84rem;font-weight:600;color:var(--muted);">Acertos no último simulado
              <input type="number" id="wiz-score-cor" class="input" min="0" max="300" value="${escapeHtml(draft.diagnostic_score_correct)}" placeholder="Ex: 112" />
            </label>
            <label style="display:flex;flex-direction:column;gap:5px;font-size:0.84rem;font-weight:600;color:var(--muted);">Total de questões
              <input type="number" id="wiz-score-tot" class="input" min="1" max="300" value="${escapeHtml(draft.diagnostic_score_total)}" placeholder="Ex: 180 ou 90" />
            </label>
          </div>
          <input type="text" id="wiz-diag-notes" class="input" value="${escapeHtml(draft.diagnostic_notes)}" placeholder="Observação rápida (opcional)" />
        </div>
      `;
    } else if (draft.step === 8) {
      questionHtml = `
        <h3 class="wizard-question-title">Como você está nas matérias de ${escapeHtml(resolved.examLabel)}?</h3>
        <p class="wizard-question-sub">Exibindo apenas as <strong>${subjects.length} matéria(s)</strong> cobradas nesse edital. Matérias em <strong>Dificuldade</strong> ou <strong>Prioridade</strong> ganham mais espaço no cronograma.</p>
        <div class="subject-diff-list" id="wiz-subjects">
          ${subjects
            .map((subj) => {
              const cur = draft.subject_difficulties[subj] || "medio";
              return `
                <div class="subject-diff-row" data-subject="${escapeHtml(subj)}">
                  <strong style="font-size:0.88rem;">${escapeHtml(subj)}</strong>
                  <div class="diff-btn-group">
                    <button type="button" class="diff-btn ${cur === "forte" ? "selected" : ""}" data-lvl="forte">Domino</button>
                    <button type="button" class="diff-btn ${cur === "medio" ? "selected" : ""}" data-lvl="medio">Regular</button>
                    <button type="button" class="diff-btn ${cur === "dificuldade" ? "selected" : ""}" data-lvl="dificuldade">Dificuldade</button>
                    <button type="button" class="diff-btn ${cur === "critico" ? "selected" : ""}" data-lvl="critico">Prioridade</button>
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>
      `;
    } else {
      questionHtml = `
        <h3 class="wizard-question-title">O que mais atrapalha sua evolução hoje?</h3>
        <p class="wizard-question-sub">Selecione o que você sente no dia a dia — o cronograma e o Agente vão se adaptar a isso.</p>
        <div class="row gap-xs wrap" id="wiz-blockers">
          ${BLOCKER_OPTIONS.map(
            (b) => `
            <button type="button" class="chip chip-sm ${draft.blockers.has(b.key) ? "active" : ""}" data-blocker="${b.key}">
              ${escapeHtml(b.label)}
            </button>`
          ).join("")}
        </div>
        <textarea id="wiz-feeling" class="input" rows="3" placeholder="Se quiser, conte com suas palavras o que mais te trava hoje (opcional)...">${escapeHtml(draft.blockers_feeling)}</textarea>
      `;
    }

    openModal(
      `Personalização de Estudos — ${escapeHtml(p.name || "Perfil")}`,
      `
      <div>
        <div class="wizard-progress-header">
          <div class="wizard-progress-meta">
            <span>Pergunta ${draft.step} de ${TOTAL_STEPS} • ${escapeHtml(currentTopic)}</span>
            <strong>${pct}%</strong>
          </div>
          <div class="wizard-progress-track">
            <div class="wizard-progress-fill" style="width:${pct}%;"></div>
          </div>
        </div>

        <div class="wizard-question-box">
          ${questionHtml}
        </div>

        <div class="form-actions" style="margin-top:16px;padding-top:12px;border-top:1px solid var(--border);">
          ${
            draft.step > 1
              ? `<button type="button" id="wiz-prev" class="btn btn-ghost" style="margin-right:auto;">← Voltar</button>`
              : `<button type="button" class="btn btn-ghost" style="margin-right:auto;" onclick="closeModal()">Pular por agora</button>`
          }
          ${
            draft.step < TOTAL_STEPS
              ? showNextBtn
                ? `<button type="button" id="wiz-next" class="btn btn-primary">Continuar →</button>`
                : `<button type="button" id="wiz-next" class="btn btn-ghost">Continuar →</button>`
              : `<button type="button" id="wiz-finish" class="btn btn-primary">Montar meu Plano Estratégico</button>`
          }
        </div>
      </div>
      `,
      true
    );

    const captureCurrentStep = () => {
      if (draft.step === 1) {
        const tracks = orderedDraftTracks();
        draft.exam_category = tracks[0];
        const enameEl = document.getElementById("wiz-exam-name");
        const trackNames = { enem: "ENEM", vestibular: "Vestibular", militar: "Carreira Militar" };
        if (enameEl && tracks.some((t) => t !== "enem")) {
          draft.exam_name = enameEl.value.trim() || tracks.map((t) => trackNames[t] || t).join(" + ");
        } else {
          draft.exam_name = "ENEM";
        }
      } else if (draft.step === 2) {
        draft.target_segment = document.getElementById("wiz-segment").value.trim();
      } else if (draft.step === 5) {
        draft.daily_minutes = Number(document.getElementById("wiz-daily").value) || 90;
        draft.exam_date = document.getElementById("wiz-date").value;
        draft.preferred_shift = document.getElementById("wiz-shift").value;
      } else if (draft.step === 7) {
        if (draft.diagnostic_done) {
          draft.diagnostic_score_correct = document.getElementById("wiz-score-cor").value;
          draft.diagnostic_score_total = document.getElementById("wiz-score-tot").value;
          draft.diagnostic_notes = document.getElementById("wiz-diag-notes").value.trim();
        }
      } else if (draft.step === 9) {
        draft.blockers_feeling = document.getElementById("wiz-feeling").value.trim();
      }
    };

    // Bind per-step interactions
    if (draft.step === 1) {
      document.querySelectorAll("#wiz-q1-tracks .wizard-choice-card").forEach((btn) => {
        btn.addEventListener("click", () => {
          const tr = btn.dataset.track;
          if (draft.exam_categories.has(tr)) {
            if (draft.exam_categories.size <= 1) {
              toast("Mantenha pelo menos 1 classificação selecionada.");
              return;
            }
            draft.exam_categories.delete(tr);
          } else {
            draft.exam_categories.add(tr);
          }
          const tracks = orderedDraftTracks();
          draft.exam_category = tracks[0];
          const names = { enem: "ENEM", vestibular: "Vestibular", militar: "Carreira Militar" };
          draft.exam_name = tracks.some((t) => t !== "enem")
            ? tracks.map((t) => names[t] || t).join(" + ")
            : "ENEM";
          renderWizardStep();
        });
      });
      document.querySelectorAll("#wiz-q1-exam-chips [data-exam-chip]").forEach((chip) => {
        chip.addEventListener("click", () => {
          const ex = chip.dataset.examChip;
          const inp = document.getElementById("wiz-exam-name");
          if (draft.exam_categories.has("enem")) {
            draft.exam_name = `ENEM + ${ex}`;
          } else {
            draft.exam_name = ex;
          }
          if (inp) inp.value = draft.exam_name;
          document.querySelectorAll("#wiz-q1-exam-chips [data-exam-chip]").forEach((c) =>
            c.classList.toggle("active", c === chip)
          );
        });
      });
    } else if (draft.step === 2) {
      document.querySelectorAll("#wiz-q2-segs .chip").forEach((btn) => {
        btn.addEventListener("click", () => {
          draft.target_segment = btn.dataset.seg;
          document.getElementById("wiz-segment").value = draft.target_segment;
          document.querySelectorAll("#wiz-q2-segs .chip").forEach((b) => b.classList.toggle("active", b === btn));
          advance(160);
        });
      });
    } else if (draft.step === 3) {
      document.querySelectorAll("#wiz-q3-cutoff .wizard-choice-card").forEach((btn) => {
        btn.addEventListener("click", () => {
          draft.cutoff_level = btn.dataset.cutoff;
          document.querySelectorAll("#wiz-q3-cutoff .wizard-choice-card").forEach((b) =>
            b.classList.toggle("selected", b === btn)
          );
          advance(140);
        });
      });
    } else if (draft.step === 4) {
      document.querySelectorAll("#wiz-q4-reality .wizard-choice-card").forEach((btn) => {
        btn.addEventListener("click", () => {
          draft.study_only = btn.dataset.reality;
          document.querySelectorAll("#wiz-q4-reality .wizard-choice-card").forEach((b) =>
            b.classList.toggle("selected", b === btn)
          );
          advance(140);
        });
      });
    } else if (draft.step === 5) {
      document.querySelectorAll("#wiz-q5-presets .chip").forEach((btn) => {
        btn.addEventListener("click", () => {
          draft.daily_minutes = Number(btn.dataset.min);
          document.getElementById("wiz-daily").value = draft.daily_minutes;
          document.querySelectorAll("#wiz-q5-presets .chip").forEach((b) => b.classList.toggle("active", b === btn));
        });
      });
      document.querySelectorAll("#wiz-days .day-pill").forEach((btn) => {
        btn.addEventListener("click", () => {
          const d = Number(btn.dataset.day);
          if (draft.study_days.has(d)) draft.study_days.delete(d);
          else draft.study_days.add(d);
          btn.classList.toggle("selected", draft.study_days.has(d));
        });
      });
    } else if (draft.step === 6) {
      document.querySelectorAll("#wiz-q6-level .wizard-choice-card").forEach((btn) => {
        btn.addEventListener("click", () => {
          draft.self_level = btn.dataset.level;
          document.querySelectorAll("#wiz-q6-level .wizard-choice-card").forEach((b) =>
            b.classList.toggle("selected", b === btn)
          );
          advance(140);
        });
      });
    } else if (draft.step === 7) {
      document.querySelectorAll("#wiz-q7-choice .reality-opt").forEach((btn) => {
        btn.addEventListener("click", () => {
          draft.diagnostic_done = btn.dataset.done === "1";
          document.querySelectorAll("#wiz-q7-choice .reality-opt").forEach((b) =>
            b.classList.toggle("selected", b === btn)
          );
          document.getElementById("wiz-diag-scores").classList.toggle("hidden", !draft.diagnostic_done);
          if (!draft.diagnostic_done) advance(160);
        });
      });
    } else if (draft.step === 8) {
      document.querySelectorAll("#wiz-subjects .subject-diff-row").forEach((row) => {
        const subj = row.dataset.subject;
        row.querySelectorAll(".diff-btn").forEach((btn) => {
          btn.addEventListener("click", () => {
            draft.subject_difficulties[subj] = btn.dataset.lvl;
            row.querySelectorAll(".diff-btn").forEach((b) => b.classList.toggle("selected", b === btn));
          });
        });
      });
    } else if (draft.step === 9) {
      document.querySelectorAll("#wiz-blockers .chip").forEach((btn) => {
        btn.addEventListener("click", () => {
          const k = btn.dataset.blocker;
          if (draft.blockers.has(k)) draft.blockers.delete(k);
          else draft.blockers.add(k);
          btn.classList.toggle("active", draft.blockers.has(k));
        });
      });
    }

    document.getElementById("wiz-prev")?.addEventListener("click", () => {
      captureCurrentStep();
      draft.step -= 1;
      renderWizardStep();
    });
    document.getElementById("wiz-next")?.addEventListener("click", () => {
      captureCurrentStep();
      draft.step += 1;
      renderWizardStep();
    });
    document.getElementById("wiz-finish")?.addEventListener("click", async () => {
      captureCurrentStep();
      const pid = state.profile.id;
      const daysArr = [...draft.study_days].sort((a, b) => a - b);
      const tracks = orderedDraftTracks();
      const allowedSubjs = new Set(
        resolveSurveySubjects(tracks, draft.exam_name, draft.target_segment).subjects
      );
      const prunedDiffs = {};
      Object.entries(draft.subject_difficulties || {}).forEach(([k, v]) => {
        if (allowedSubjs.has(k)) prunedDiffs[k] = v;
      });
      const payload = {
        exam_category: tracks[0],
        exam_categories: tracks,
        exam_name: draft.exam_name,
        target_segment: draft.target_segment,
        cutoff_level: draft.cutoff_level,
        exam_date: draft.exam_date,
        daily_minutes: draft.daily_minutes,
        study_days: daysArr.length ? daysArr : [0, 1, 2, 3, 4],
        study_only: draft.study_only,
        preferred_shift: draft.preferred_shift,
        self_level: draft.self_level,
        diagnostic_done: draft.diagnostic_done,
        diagnostic_score_correct:
          draft.diagnostic_done && draft.diagnostic_score_correct !== ""
            ? Number(draft.diagnostic_score_correct)
            : null,
        diagnostic_score_total:
          draft.diagnostic_done && draft.diagnostic_score_total !== ""
            ? Number(draft.diagnostic_score_total)
            : null,
        diagnostic_notes: draft.diagnostic_notes,
        subject_difficulties: prunedDiffs,
        blockers: [...draft.blockers],
        blockers_feeling: draft.blockers_feeling,
      };

      const res = await api(`/api/profiles/${pid}/schedule/survey`, { method: "POST", body: payload });
      state.profile = res.profile;
      const trackLabel = formatProfileTracks(state.profile);
      document.getElementById("sidebar-profile-goal").textContent = state.profile.target_segment
        ? `${trackLabel} • ${state.profile.target_segment}`
        : `${trackLabel} • ${state.profile.daily_minutes} min/dia`;

      const courses = await api(`/api/profiles/${pid}/courses`);
      if (courses.length > 0) {
        await api(`/api/profiles/${pid}/schedule/generate`, {
          method: "POST",
          body: { replace_pending: true, include_reviews: true, interleave_areas: true },
        });
        closeModal();
        toast("Plano personalizado salvo e Cronograma calibrado!");
        if (onDone) await onDone();
        else await switchView("schedule");
      } else {
        closeModal();
        toast("Perfil personalizado! Agora adicione ou importe os cursos que você vai usar.");
        if (onDone) await onDone();
        else await switchView("telegram");
      }
    });
  }

  renderWizardStep();
}

function showPostImportScheduleModal(importResult) {
  const course = importResult.course;
  const info = importResult.schedule_info;
  const viability = importResult.viability;
  if (!course || !info) return;

  const schedDocBanner = info.has_schedule_document
    ? `<div class="viability-alert warning" style="margin-top:0;">
         <div>
           <strong>Cronograma do curso detectado!</strong>
           <div class="muted" style="font-size:0.84rem;">Encontramos arquivo(s) de planejamento dentro deste curso (${info.schedule_documents.map((d) => escapeHtml(d.title)).join(", ")}).</div>
         </div>
       </div>`
    : "";

  const viabWarn =
    viability && viability.status === "insuficiente"
      ? `<div class="viability-alert danger">
           <div>
             <strong>Alerta de tempo insuficiente (${escapeHtml(viability.exam_name)} • ${escapeHtml(viability.cutoff_label)})</strong>
             <div class="muted" style="font-size:0.83rem;">Com este curso, o total sobe para ${viability.required_hours}h (faltam ~${viability.deficit_hours}h até ${viability.exam_date}). Você pode ajustar sua rotina logo em seguida.</div>
           </div>
         </div>`
      : "";

  openModal(
    "Adicionar Curso ao Cronograma?",
    `
    <div class="stack gap-md">
      <p style="margin:0;">
        O curso <strong>${escapeHtml(course.name)}</strong> foi salvo em <strong>Meus Cursos</strong>
        (${info.lessons_pending} aula(s) • ~${info.pending_hours}h • ${info.pdf_count} PDF(s)).
      </p>
      ${schedDocBanner}
      ${viabWarn}
      <p class="muted" style="margin:0;">Deseja incorporar este curso automaticamente ao seu Cronograma respeitando sua rotina e realidade de prova?</p>
      <div class="form-actions wrap">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Agora não</button>
        <button type="button" id="btn-postimp-survey" class="btn btn-secondary">Fazer Mini-Pesquisa Primeiro</button>
        <button type="button" id="btn-postimp-add" class="btn btn-primary">Sim, Adicionar ao Cronograma</button>
      </div>
    </div>
    `
  );

  document.getElementById("btn-postimp-survey").addEventListener("click", () => {
    closeModal();
    showStudySurveyModal();
  });
  document.getElementById("btn-postimp-add").addEventListener("click", async () => {
    const res = await api(`/api/profiles/${state.profile.id}/schedule/generate`, {
      method: "POST",
      body: { replace_pending: true, include_reviews: true, interleave_areas: true },
    });
    closeModal();
    toast(`Cronograma adaptado com ${res.created} bloco(s) incluindo "${course.name}"!`);
    await switchView("schedule");
  });
}

// ---------------------------------------------------------------------------
// 4. Simulados View, Interactive Runner & Correção de Simulado
// ---------------------------------------------------------------------------

const NICHE_LABELS = {
  enem: "ENEM",
  vestibular: "Vestibular",
  militar: "Carreira Militar",
};

const simState = {
  profileCategories: ["enem"],
  activeCategory: "all",
  presets: [],
  memory: [],
  simulados: [],
  attempts: [],
  examColors: ["Única", "Azul", "Amarela", "Branca", "Rosa", "Cinza", "Verde"],
  errorReasons: {},
  activeSim: null,
  activeAttempt: null,
  timerInterval: null,
  isPaused: false,
  elapsedSec: 0,
  answers: {},
  flagged: new Set(),
  pdfDoc: null,
  pdfPage: 1,
  pdfScale: 1.15,
  correctionData: null,
  corrKeySource: "text",
  corrQFilter: "all",
};

function formatHMS(totalSec) {
  const s = Math.max(0, Math.floor(totalSec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
}

async function releaseSimuladoResources() {
  if (simState.pdfDoc) {
    try {
      await simState.pdfDoc.destroy();
    } catch {
      // Ignore
    }
    simState.pdfDoc = null;
  }
  const c1 = document.getElementById("sim-pdf-canvas");
  if (c1) { c1.width = 0; c1.height = 0; }
  const c2 = document.getElementById("sim-pdf-annot-canvas");
  if (c2) { c2.width = 0; c2.height = 0; }
}

async function loadSimuladosView(categoryOverride = null) {
  if (!state.profile) return;
  stopSimuladoTimer();
  await releaseSimuladoResources();
  document.getElementById("simulados-home").classList.remove("hidden");
  document.getElementById("simulado-runner").classList.add("hidden");
  document.getElementById("simulado-correction")?.classList.add("hidden");

  if (categoryOverride !== null) {
    simState.activeCategory = categoryOverride;
  }

  const pid = state.profile.id;
  const catQuery =
    simState.activeCategory && simState.activeCategory !== "all"
      ? `?category=${encodeURIComponent(simState.activeCategory)}`
      : "";
  const [presetsData, listData] = await Promise.all([
    api(`/api/profiles/${pid}/simulados/presets`),
    api(`/api/profiles/${pid}/simulados${catQuery}`),
  ]);

  simState.profileCategories = listData.profile_categories || presetsData.profile_categories || ["enem"];
  if (
    simState.activeCategory !== "all" &&
    !simState.profileCategories.includes(simState.activeCategory)
  ) {
    simState.activeCategory = "all";
  }
  simState.presets = presetsData.presets || [];
  simState.memory = listData.memory || [];
  simState.simulados = listData.simulados || [];
  simState.attempts = listData.attempts || [];
  simState.examColors = listData.exam_colors || simState.examColors;
  simState.errorReasons = listData.error_reasons || simState.errorReasons;

  // Render Niche Filter Tabs (strictly the profile's classifications)
  const tabsEl = document.getElementById("sim-niche-tabs");
  if (tabsEl) {
    const cats = simState.profileCategories;
    const tabsHtml =
      cats.length > 1
        ? `
          <button type="button" class="chip chip-sm ${simState.activeCategory === "all" ? "active" : ""}" data-sim-cat="all">
            Todos do Perfil (${cats.map((c) => NICHE_LABELS[c] || c).join(" + ")})
          </button>
          ${cats
            .map(
              (c) => `
              <button type="button" class="chip chip-sm ${simState.activeCategory === c ? "active" : ""}" data-sim-cat="${c}">
                ${escapeHtml(NICHE_LABELS[c] || c)}
              </button>`
            )
            .join("")}
        `
        : `<span class="badge badge-success">Nicho ativo: ${escapeHtml(NICHE_LABELS[cats[0]] || cats[0])}</span>`;

    tabsEl.innerHTML = `
      ${tabsHtml}
      <button type="button" id="btn-sim-edit-niches" class="btn btn-xs btn-ghost" style="margin-left:auto;">Alterar classificações no perfil</button>
    `;
    tabsEl.querySelectorAll("[data-sim-cat]").forEach((btn) =>
      btn.addEventListener("click", () => loadSimuladosView(btn.dataset.simCat))
    );
    document.getElementById("btn-sim-edit-niches")?.addEventListener("click", () => {
      if (typeof showProfileModal === "function") showProfileModal(state.profile);
    });
  }

  const memSub = document.getElementById("sim-memory-subtitle");
  if (memSub) {
    memSub.textContent = `Classificações ativas: ${simState.profileCategories.map((c) => NICHE_LABELS[c] || c).join(" + ")}`;
  }

  // Render Exam Time Memory
  const memGrid = document.getElementById("sim-memory-grid");
  if (!simState.memory.length) {
    memGrid.innerHTML = `<p class="muted" style="grid-column:1/-1;margin:0;">Ao importar ou concluir simulados de ${escapeHtml(simState.profileCategories.map((c) => NICHE_LABELS[c] || c).join(" / "))}, o Legacy memoriza automaticamente o tempo oficial, ritmo médio e melhor desempenho.</p>`;
  } else {
    memGrid.innerHTML = simState.memory
      .map(
        (m) => `
        <div class="sim-memory-card">
          <strong style="font-size:0.9rem;">${escapeHtml(m.exam_type)}</strong>
          <div class="muted" style="font-size:0.78rem;margin-top:4px;">
            Tempo padrão: <strong>${formatDurationLabel(m.preferred_minutes)}</strong> (${m.default_questions} q.)
          </div>
          <div class="muted" style="font-size:0.78rem;">
            ${
              m.attempts_count > 0
                ? `${m.attempts_count} feito(s) • Média: ${formatHMS(m.avg_elapsed_seconds)}${m.best_accuracy_pct > 0 ? ` • Melhor: ${Math.round(m.best_accuracy_pct)}%` : ""}`
                : "Tempo memorizado — pronto para o 1º simulado"
            }
          </div>
        </div>
      `
      )
      .join("");
  }

  // Render Simulados Cards
  const grid = document.getElementById("simulados-grid");
  if (!simState.simulados.length) {
    grid.innerHTML = `
      <div class="card" style="grid-column:1/-1;text-align:center;padding:24px;">
        <h3 style="margin-top:0;">Nenhum simulado deste nicho ainda</h3>
        <p class="muted">Importe uma prova em PDF da Internet (URL), do Telegram ou do seu PC, resolva com caneta/cálculos no PDF e só corrija ao finalizar.</p>
      </div>
    `;
  } else {
    grid.innerHTML = simState.simulados
      .map((s) => {
        const scoreInfo = s.last_corrected && s.last_graded_count > 0
          ? `Corrigido: ${s.last_correct_count}/${s.last_graded_count} (${Math.round((s.last_correct_count / s.last_graded_count) * 100)}%)`
          : s.last_status === "finalizado"
            ? `Finalizado (${formatHMS(s.last_elapsed_seconds || 0)}) • Aguardando correção`
            : s.last_status === "em_andamento"
              ? `Em andamento (${formatHMS(s.last_elapsed_seconds || 0)})`
              : "Não iniciado";
        const srcLabels = { url: "Internet (URL)", telegram: "Telegram", local: "PC Local" };
        const colorName = s.last_exam_color || s.exam_color || "Única";
        const canCorrect = s.last_status === "finalizado" && s.last_attempt_id;
        return `
          <div class="area-card">
            <div class="row space-between align-center">
              <div class="row gap-xs align-center wrap">
                <span class="badge badge-success">${escapeHtml(NICHE_LABELS[s.exam_category] || s.exam_category)}</span>
                <span class="badge">${escapeHtml(s.exam_type)}</span>
                ${colorName && colorName !== "Única" ? `<span class="badge">Caderno ${escapeHtml(colorName)}</span>` : ""}
                ${s.is_diagnostic ? `<span class="badge badge-warning">Diagnóstico</span>` : ""}
              </div>
              <span class="muted" style="font-size:0.78rem;">${formatDurationLabel(s.duration_minutes)}</span>
            </div>
            <h3>${escapeHtml(s.title)}</h3>
            <div class="muted" style="font-size:0.82rem;margin-bottom:10px;">
              ${s.total_questions} questões • ${s.pdf_source ? `PDF (${srcLabels[s.pdf_source] || s.pdf_source})` : "Somente cartão-resposta"} • ${scoreInfo}
            </div>
            <div class="course-card-footer wrap">
              <button class="btn btn-sm btn-primary" data-sim-start="${s.id}">
                ${s.last_status === "em_andamento" ? "Continuar Simulado" : s.last_status === "finalizado" ? "Refazer" : "Iniciar Simulado"}
              </button>
              ${
                canCorrect
                  ? `<button class="btn btn-sm btn-secondary" data-sim-correct="${s.last_attempt_id}">
                      ${s.last_corrected ? "Ver Correção" : "Corrigir Simulado"}
                    </button>`
                  : ""
              }
              <button class="btn btn-xs btn-danger-ghost" data-sim-del="${s.id}">Remover</button>
            </div>
          </div>
        `;
      })
      .join("");

    grid.querySelectorAll("[data-sim-start]").forEach((b) =>
      b.addEventListener("click", () => {
        const simObj = simState.simulados.find((x) => x.id === Number(b.dataset.simStart));
        const forceNew = simObj?.last_status === "finalizado";
        startSimuladoRunner(Number(b.dataset.simStart), forceNew);
      })
    );
    grid.querySelectorAll("[data-sim-correct]").forEach((b) =>
      b.addEventListener("click", () => openSimuladoCorrection(Number(b.dataset.simCorrect)))
    );
    grid.querySelectorAll("[data-sim-del]").forEach((b) =>
      b.addEventListener("click", async () => {
        if (!confirm("Remover este simulado e suas tentativas?")) return;
        await api(`/api/profiles/${pid}/simulados/${b.dataset.simDel}`, { method: "DELETE" });
        toast("Simulado removido.");
        await loadSimuladosView();
      })
    );
  }

  // Render Attempts History
  const attEl = document.getElementById("sim-attempts-list");
  if (!simState.attempts.length) {
    attEl.innerHTML = `<p class="muted">Nenhuma tentativa registrada ainda.</p>`;
  } else {
    attEl.innerHTML = simState.attempts
      .map((a) => {
        const acc = a.corrected && a.graded_count > 0
          ? `${a.correct_count}/${a.graded_count} (${Math.round((a.correct_count / a.graded_count) * 100)}%)`
          : a.status === "finalizado"
            ? "Gabarito salvo • Não corrigido"
            : "Em andamento";
        const pace = a.total_questions > 0 && a.elapsed_seconds > 0 ? `${(a.elapsed_seconds / 60 / a.total_questions).toFixed(1)} min/q` : "—";
        const colorTag = a.exam_color && a.exam_color !== "Única" ? `<span class="badge">Caderno ${escapeHtml(a.exam_color)}</span>` : "";
        return `
          <div class="list-row">
            <div>
              <div class="row-title">${escapeHtml(a.simulado_title)}</div>
              <div class="row-meta">
                <span class="badge">${escapeHtml(a.exam_type)}</span>
                ${colorTag}
                <span>Tempo: <strong>${formatHMS(a.elapsed_seconds)}</strong> / ${formatDurationLabel(a.planned_minutes)}</span>
                <span>• Ritmo: ${pace}</span>
                <span>• ${acc}</span>
              </div>
            </div>
            <div class="row gap-xs align-center">
              ${
                a.status === "finalizado"
                  ? `<button type="button" class="btn btn-xs btn-secondary" data-att-correct="${a.id}">${a.corrected ? "Ver Correção" : "Corrigir"}</button>`
                  : ""
              }
              <span class="badge ${a.status === "finalizado" ? "badge-success" : "badge-warning"}">${a.status === "finalizado" ? "Finalizado" : "Em andamento"}</span>
            </div>
          </div>
        `;
      })
      .join("");
    attEl.querySelectorAll("[data-att-correct]").forEach((b) =>
      b.addEventListener("click", () => openSimuladoCorrection(Number(b.dataset.attCorrect)))
    );
  }
}

function normalizeMatchText(str) {
  return String(str || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

function findMatchingPresetIndex(text, presets) {
  const norm = normalizeMatchText(text);
  if (!norm || norm.length < 3) return -1;
  let bestIdx = -1;
  let bestLen = 0;
  presets.forEach((pr, idx) => {
    const kws = Array.isArray(pr.keywords) && pr.keywords.length
      ? pr.keywords
      : [normalizeMatchText(pr.exam_type.split("—")[0].trim())];
    kws.forEach((kw) => {
      const k = normalizeMatchText(kw);
      if (k && k.length >= 3 && norm.includes(k) && k.length > bestLen) {
        bestLen = k.length;
        bestIdx = idx;
      }
    });
  });
  return bestIdx;
}

async function showNewSimuladoModal(prefill = null, defaultSource = null) {
  if (state.profile) {
    try {
      const fresh = await api(`/api/profiles/${state.profile.id}/simulados/presets`);
      simState.profileCategories = fresh.profile_categories || simState.profileCategories;
      simState.presets = fresh.presets || [];
      simState.memory = fresh.memory || simState.memory;
      if (fresh.exam_colors) simState.examColors = fresh.exam_colors;
    } catch {
      // Fallback to cached state
    }
  }

  const cats = simState.profileCategories.length
    ? simState.profileCategories
    : (Array.isArray(state.profile?.exam_categories) && state.profile.exam_categories.length
      ? state.profile.exam_categories
      : [state.profile?.exam_category || "enem"]);
  const presets = simState.presets.length
    ? simState.presets
    : [{ exam_type: `${NICHE_LABELS[cats[0]] || "ENEM"} — Simulado`, exam_category: cats[0], duration_minutes: 300, total_questions: 90, keywords: [] }];

  const memMap = new Map(simState.memory.map((m) => [m.exam_type, m]));
  const initialSrc = prefill?.pdf_source || defaultSource || "url";

  // Auto-detect initial preset from prefill title (e.g. Telegram PDF filename)
  const autoIdx = prefill?.title ? findMatchingPresetIndex(prefill.title, presets) : -1;
  const initialPresetIdx = autoIdx >= 0 ? autoIdx : 0;
  const initPr = presets[initialPresetIdx] || presets[0];
  const initMem = memMap.get(initPr.exam_type);
  const initMins = initMem ? initMem.preferred_minutes : initPr.duration_minutes;
  const initQs = initMem ? initMem.default_questions : initPr.total_questions;

  const groupLabels = {
    enem: "ENEM",
    vestibular: "Vestibulares Tradicionais do Brasil",
    militar: "Carreiras Militares",
  };
  const groupedOptionsHtml = cats
    .map((cat) => {
      const groupItems = presets
        .map((pr, idx) => ({ pr, idx }))
        .filter(({ pr }) => pr.exam_category === cat);
      if (!groupItems.length) return "";
      return `
        <optgroup label="${escapeHtml(groupLabels[cat] || cat.toUpperCase())}">
          ${groupItems
            .map(({ pr, idx }) => {
              const mem = memMap.get(pr.exam_type);
              const mins = mem ? mem.preferred_minutes : pr.duration_minutes;
              const qs = mem ? mem.default_questions : pr.total_questions;
              return `<option value="${idx}" ${idx === initialPresetIdx ? "selected" : ""} data-type="${escapeHtml(pr.exam_type)}" data-cat="${pr.exam_category}" data-min="${mins}" data-q="${qs}">${escapeHtml(pr.exam_type)} (${formatDurationLabel(mins)} • ${qs} q.)${mem ? " ★" : ""}</option>`;
            })
            .join("")}
        </optgroup>
      `;
    })
    .join("");

  openModal(
    prefill
      ? "Importar PDF do Telegram como Simulado"
      : defaultSource === "url"
        ? "Importar Simulado da Internet (URL)"
        : "+ Novo Simulado",
    `
    <form id="form-new-sim" class="form-grid">
      <label>Título do Simulado (digite o nome da prova para reconhecer o tempo oficial)
        <input type="text" id="sm-title" class="input" required value="${escapeHtml(prefill?.title || "")}" placeholder="Ex: FUVEST 2025, ENEM Dia 2, UERJ EQ, UFPR, UFRGS, UECE, EsPCEx..." />
      </label>
      <div id="sm-auto-detect-badge" class="${autoIdx >= 0 ? "" : "hidden"}" style="font-size:0.8rem;color:var(--accent-label);margin-top:-6px;">
        ${autoIdx >= 0 ? `Tempo oficial reconhecido automaticamente: ${escapeHtml(initPr.exam_type)} (${formatDurationLabel(initMins)} • ${initQs} q.)` : ""}
      </div>
      <label>Modelo de Prova (filtrado para: ${escapeHtml(cats.map((c) => NICHE_LABELS[c] || c).join(" + "))})
        <select id="sm-preset" class="input">
          ${groupedOptionsHtml}
          <option value="custom">Outro vestibular / banca personalizada</option>
        </select>
      </label>
      <div id="sm-custom-type-wrap" class="form-row-2 hidden">
        <label>Nome da Prova / Banca
          <input type="text" id="sm-custom-type" class="input" placeholder="Ex: UFRJ, UFBA, UFMG, PUC, ITA..." />
        </label>
        <label>Classificação (do perfil)
          <select id="sm-custom-cat" class="input">
            ${cats.map((c) => `<option value="${c}">${escapeHtml(NICHE_LABELS[c] || c)}</option>`).join("")}
          </select>
        </label>
      </div>
      <div class="form-row-2">
        <label>Tempo da prova (minutos)
          <input type="number" id="sm-duration" class="input" min="10" max="720" value="${initMins}" />
        </label>
        <label>Número de questões
          <input type="number" id="sm-questions" class="input" min="1" max="300" value="${initQs}" />
        </label>
      </div>
      <div class="form-row-2">
        <label>Cor da Prova / Caderno (se possuir)
          <select id="sm-exam-color" class="input">
            ${simState.examColors.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("")}
          </select>
        </label>
        <label>Fonte do PDF da Prova
          <select id="sm-pdf-src" class="input">
            <option value="url" ${initialSrc === "url" ? "selected" : ""}>Internet (URL direta do PDF)</option>
            <option value="local" ${initialSrc === "local" ? "selected" : ""}>Arquivo local no PC</option>
            <option value="telegram" ${initialSrc === "telegram" ? "selected" : ""}>Telegram</option>
            <option value="" ${initialSrc === "" ? "selected" : ""}>Sem PDF (só cartão-resposta e tempo)</option>
          </select>
        </label>
      </div>
      <label id="sm-pdf-path-label">URL da Internet ou caminho local do PDF
        <input type="text" id="sm-pdf-path" class="input" value="${escapeHtml(prefill?.pdf_path || "")}" placeholder="${initialSrc === "url" ? "https://download.inep.gov.br/.../prova.pdf" : "/caminho/simulado.pdf ou https://..."}" />
      </label>
      <label style="flex-direction:row;align-items:center;gap:8px;color:var(--text);">
        <input type="checkbox" id="sm-is-diag" /> Marcar como <strong>Simulado Diagnóstico</strong> (atualiza meu Nível de Aprendizado no Cronograma)
      </label>
      <small class="muted" style="margin-top:-4px;">O gabarito oficial só será solicitado após a finalização da prova, caso você escolha corrigir.</small>
      <input type="hidden" id="sm-tg-chat" value="${escapeHtml(prefill?.pdf_chat_id || "")}" />
      <input type="hidden" id="sm-tg-msg" value="${escapeHtml(prefill?.pdf_message_id || "")}" />
      <input type="hidden" id="sm-tg-size" value="${escapeHtml(prefill?.pdf_size || 0)}" />
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">Salvar Simulado</button>
      </div>
    </form>
    `
  );

  const presetSel = document.getElementById("sm-preset");
  const titleInp = document.getElementById("sm-title");
  const autoBadge = document.getElementById("sm-auto-detect-badge");
  let userPickedPresetManually = false;

  const applySelectedPreset = () => {
    const isCustom = presetSel.value === "custom";
    document.getElementById("sm-custom-type-wrap").classList.toggle("hidden", !isCustom);
    if (!isCustom) {
      const opt = presetSel.selectedOptions[0];
      if (opt) {
        document.getElementById("sm-duration").value = opt.dataset.min;
        document.getElementById("sm-questions").value = opt.dataset.q;
      }
    }
  };

  presetSel.addEventListener("change", () => {
    userPickedPresetManually = true;
    autoBadge.classList.add("hidden");
    applySelectedPreset();
  });

  titleInp.addEventListener("input", () => {
    if (userPickedPresetManually) return;
    const idx = findMatchingPresetIndex(titleInp.value, presets);
    if (idx >= 0) {
      presetSel.value = String(idx);
      applySelectedPreset();
      const matched = presets[idx];
      const mem = memMap.get(matched.exam_type);
      const mins = mem ? mem.preferred_minutes : matched.duration_minutes;
      const qs = mem ? mem.default_questions : matched.total_questions;
      autoBadge.textContent = `Tempo oficial reconhecido automaticamente: ${matched.exam_type} (${formatDurationLabel(mins)} • ${qs} q.)`;
      autoBadge.classList.remove("hidden");
    } else {
      autoBadge.classList.add("hidden");
    }
  });

  const srcSel = document.getElementById("sm-pdf-src");
  const pathInp = document.getElementById("sm-pdf-path");
  const syncPathPlaceholder = () => {
    const v = srcSel.value;
    if (v === "url") pathInp.placeholder = "https://.../caderno-de-questoes.pdf";
    else if (v === "local") pathInp.placeholder = "/home/usuario/Documentos/simulado.pdf";
    else pathInp.placeholder = "Opcional";
  };
  srcSel.addEventListener("change", syncPathPlaceholder);
  syncPathPlaceholder();
  if (defaultSource === "url") {
    setTimeout(() => pathInp.focus(), 60);
  }

  document.getElementById("form-new-sim").addEventListener("submit", async (e) => {
    e.preventDefault();
    const isCustom = presetSel.value === "custom";
    const opt = presetSel.selectedOptions[0];
    const examType = isCustom
      ? document.getElementById("sm-custom-type").value.trim() || "Simulado Personalizado"
      : opt.dataset.type;
    const examCat = isCustom ? document.getElementById("sm-custom-cat").value : opt.dataset.cat;

    const tgMsg = document.getElementById("sm-tg-msg").value;
    try {
      await api(`/api/profiles/${state.profile.id}/simulados`, {
        method: "POST",
        body: {
          title: document.getElementById("sm-title").value.trim(),
          exam_type: examType,
          exam_category: examCat,
          exam_color: document.getElementById("sm-exam-color").value || "Única",
          duration_minutes: Number(document.getElementById("sm-duration").value) || 300,
          total_questions: Number(document.getElementById("sm-questions").value) || 90,
          pdf_source: document.getElementById("sm-pdf-src").value,
          pdf_path: document.getElementById("sm-pdf-path").value.trim(),
          pdf_chat_id: document.getElementById("sm-tg-chat").value,
          pdf_message_id: tgMsg ? Number(tgMsg) : null,
          pdf_size: Number(document.getElementById("sm-tg-size").value) || 0,
          is_diagnostic: Boolean(document.getElementById("sm-is-diag")?.checked),
        },
      });
      closeModal();
      toast("Simulado salvo! O gabarito oficial só aparecerá quando você finalizar e quiser corrigir.");
      await switchView("simulados");
    } catch (err) {
      toast(err.message, true);
    }
  });
}

async function startSimuladoRunner(simuladoId, forceNew = false) {
  const pid = state.profile.id;
  const res = await api(`/api/profiles/${pid}/simulados/${simuladoId}/start`, {
    method: "POST",
    body: { force_new: Boolean(forceNew) },
  });
  simState.activeSim = res.simulado;
  simState.activeAttempt = res.attempt;
  simState.elapsedSec = Number(res.attempt.elapsed_seconds || 0);
  simState.answers = { ...(res.attempt.answers || {}) };
  simState.flagged = new Set(res.attempt.flagged || []);
  simState.isPaused = true;
  simState.pdfDoc = null;
  simState.pdfPage = 1;

  document.getElementById("simulados-home").classList.add("hidden");
  document.getElementById("simulado-correction")?.classList.add("hidden");
  document.getElementById("simulado-runner").classList.remove("hidden");
  document.getElementById("sim-run-type").textContent = simState.activeSim.exam_type;
  const colorVal = simState.activeAttempt.exam_color || simState.activeSim.exam_color || "Única";
  const colorEl = document.getElementById("sim-run-color");
  if (colorEl) colorEl.textContent = `Caderno: ${colorVal}`;
  document.getElementById("sim-run-title").textContent = simState.activeSim.title;

  stopSimuladoTimer();
  renderSimuladoOMR();
  syncSimuladoTimerButton();
  updateSimuladoTimerUI();

  if (!window.simPdfAnnotator) {
    window.simPdfAnnotator = new PdfAnnotator({
      overlayCanvasId: "sim-pdf-annot-canvas",
      toolbarId: "sim-pdf-annot-toolbar",
      sourceKind: "simulado",
    });
  }
  await window.simPdfAnnotator.attachSource(simState.activeSim.id);

  await loadSimuladoPdfIntoRunner(pid, simState.activeSim.id);
}

async function loadSimuladoPdfIntoRunner(pid, simuladoId) {
  const stage = document.getElementById("sim-pdf-stage");
  const empty = document.getElementById("sim-pdf-empty");
  if (simState.activeSim?.pdf_source && window.pdfjsLib) {
    stage.classList.add("hidden");
    empty.classList.remove("hidden");
    empty.innerHTML = `<p class="muted">Carregando PDF da prova (na 1ª vez pode levar alguns segundos)...</p>`;
    window.pdfjsLib.GlobalWorkerOptions.workerSrc =
      "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js";
    try {
      const url = `/api/profiles/${pid}/simulados/${simuladoId}/stream/pdf`;
      const resp = await fetch(url);
      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try {
          const errJson = await resp.json();
          if (errJson?.detail) detail = errJson.detail;
        } catch {
          // Non-JSON response
        }
        throw new Error(detail);
      }
      const buf = await resp.arrayBuffer();
      simState.pdfDoc = await window.pdfjsLib.getDocument({
        data: buf,
        maxImageSize: 2048 * 2048,
        isEvalSupported: false,
      }).promise;
      document.getElementById("sim-pdf-page-count").textContent = simState.pdfDoc.numPages;
      empty.classList.add("hidden");
      stage.classList.remove("hidden");
      await renderSimuladoPdfPage(1);
    } catch (err) {
      stage.classList.add("hidden");
      empty.classList.remove("hidden");
      empty.innerHTML = `
        <div class="stack gap-sm align-center" style="align-items:center;">
          <p style="margin:0;">Erro ao abrir PDF do simulado: ${escapeHtml(err.message)}</p>
          <button type="button" id="btn-sim-pdf-retry" class="btn btn-sm btn-primary">Tentar novamente</button>
        </div>
      `;
      document.getElementById("btn-sim-pdf-retry")?.addEventListener("click", () => {
        loadSimuladoPdfIntoRunner(pid, simuladoId);
      });
    }
  } else {
    stage.classList.add("hidden");
    empty.classList.remove("hidden");
  }
}

async function renderSimuladoPdfPage(num) {
  if (!simState.pdfDoc) return;
  const pageNum = Math.min(Math.max(1, num), simState.pdfDoc.numPages);
  simState.pdfPage = pageNum;
  document.getElementById("sim-pdf-page-input").value = pageNum;
  const page = await simState.pdfDoc.getPage(pageNum);
  const viewport = page.getViewport({ scale: simState.pdfScale });
  const canvas = document.getElementById("sim-pdf-canvas");
  canvas.height = viewport.height;
  canvas.width = viewport.width;
  await page.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;
  if (window.simPdfAnnotator) {
    window.simPdfAnnotator.syncSizeAndRender(canvas, pageNum);
  }
}

function renderSimuladoOMR() {
  const totalQ = simState.activeSim.total_questions || 90;
  const grid = document.getElementById("sim-omr-grid");
  const opts = ["A", "B", "C", "D", "E"];
  let html = "";
  for (let q = 1; q <= totalQ; q++) {
    const chosen = simState.answers[String(q)] || "";
    const isFlagged = simState.flagged.has(q);
    html += `
      <div class="omr-row ${isFlagged ? "flagged" : ""}" data-q="${q}">
        <span class="omr-qnum">${String(q).padStart(2, "0")}</span>
        ${opts
          .map(
            (o) => `<button type="button" class="omr-opt ${chosen === o ? "selected" : ""}" data-q="${q}" data-opt="${o}">${o}</button>`
          )
          .join("")}
        <button type="button" class="omr-flag ${isFlagged ? "active" : ""}" data-flag="${q}" title="Marcar questão para revisar">⚑</button>
      </div>
    `;
  }
  grid.innerHTML = html;
  updateOMRStats();

  grid.querySelectorAll(".omr-opt").forEach((btn) => {
    btn.addEventListener("click", () => {
      const q = btn.dataset.q;
      const opt = btn.dataset.opt;
      if (simState.answers[q] === opt) delete simState.answers[q];
      else simState.answers[q] = opt;
      const row = btn.closest(".omr-row");
      row.querySelectorAll(".omr-opt").forEach((b) =>
        b.classList.toggle("selected", simState.answers[q] === b.dataset.opt)
      );
      updateOMRStats();
    });
  });
  grid.querySelectorAll(".omr-flag").forEach((btn) => {
    btn.addEventListener("click", () => {
      const q = Number(btn.dataset.flag);
      if (simState.flagged.has(q)) simState.flagged.delete(q);
      else simState.flagged.add(q);
      btn.classList.toggle("active", simState.flagged.has(q));
      btn.closest(".omr-row").classList.toggle("flagged", simState.flagged.has(q));
    });
  });
}

function updateOMRStats() {
  const totalQ = simState.activeSim?.total_questions || 90;
  const answered = Object.keys(simState.answers).length;
  document.getElementById("sim-omr-stats").textContent = `${answered} / ${totalQ} marcadas`;
}

function syncSimuladoTimerButton() {
  const btn = document.getElementById("btn-sim-pause");
  if (!btn) return;
  if (simState.isPaused) {
    btn.textContent = simState.elapsedSec > 0 ? "▶ Retomar" : "▶ Iniciar Cronômetro";
    btn.className = "btn btn-primary btn-sm";
  } else {
    btn.textContent = "⏸ Pausar";
    btn.className = "btn btn-secondary btn-sm";
  }
}

function updateSimuladoTimerUI() {
  if (!simState.activeSim) return;
  const plannedSec = (simState.activeSim.duration_minutes || 300) * 60;
  const remaining = Math.max(0, plannedSec - simState.elapsedSec);
  document.getElementById("sim-timer-remaining").textContent = formatHMS(remaining);
  const statusTxt = simState.isPaused
    ? simState.elapsedSec === 0
      ? "Aguardando início"
      : `Pausado • Decorrido: ${formatHMS(simState.elapsedSec)}`
    : `Decorrido: ${formatHMS(simState.elapsedSec)}`;
  document.getElementById("sim-timer-elapsed").textContent = statusTxt;
  const box = document.getElementById("sim-timer-box");
  box.classList.remove("warning", "danger");
  if (!simState.isPaused && remaining <= 600) box.classList.add("danger");
  else if (!simState.isPaused && remaining <= 1800) box.classList.add("warning");
}

function startSimuladoTimer() {
  stopSimuladoTimer();
  simState.timerInterval = setInterval(() => {
    if (simState.isPaused || !simState.activeAttempt) return;
    simState.elapsedSec += 1;
    updateSimuladoTimerUI();
    if (simState.elapsedSec % 15 === 0) {
      saveSimuladoProgress(false);
    }
  }, 1000);
}

function stopSimuladoTimer() {
  if (simState.timerInterval) {
    clearInterval(simState.timerInterval);
    simState.timerInterval = null;
  }
}

async function saveSimuladoProgress(showToast = false) {
  if (!simState.activeAttempt || !state.profile) return;
  await api(`/api/profiles/${state.profile.id}/simulados/attempts/${simState.activeAttempt.id}`, {
    method: "PATCH",
    body: {
      elapsed_seconds: simState.elapsedSec,
      answers: simState.answers,
      flagged: [...simState.flagged],
    },
  });
  if (showToast) toast("Cartão-resposta e tempo salvos!");
}

function showFinishSimuladoModal() {
  const wasPaused = simState.isPaused;
  simState.isPaused = true;
  stopSimuladoTimer();
  syncSimuladoTimerButton();
  updateSimuladoTimerUI();
  const totalQ = simState.activeSim.total_questions || 90;
  const answered = Object.keys(simState.answers).length;
  const curColor = simState.activeAttempt.exam_color || simState.activeSim.exam_color || "Única";

  openModal(
    "Finalizar Prova & Salvar Gabarito",
    `
    <form id="form-finish-sim" class="form-grid">
      <p style="margin:0;">
        <strong>${escapeHtml(simState.activeSim.title)}</strong><br/>
        <span class="muted">Tempo gasto: ${formatHMS(simState.elapsedSec)} • Questões marcadas: ${answered}/${totalQ}</span>
      </p>
      <label>Cor da Prova / Caderno (salva junto com seu gabarito)
        <select id="fin-exam-color" class="input">
          ${simState.examColors
            .map((c) => `<option value="${escapeHtml(c)}" ${c === curColor ? "selected" : ""}>${escapeHtml(c)}</option>`)
            .join("")}
        </select>
      </label>
      <label>Observações da prova (opcional)
        <textarea id="fin-notes" class="input" rows="2" placeholder="Ex: Senti dificuldade no tempo em Física e Química..."></textarea>
      </label>
      <div class="form-actions wrap">
        <button type="button" class="btn btn-ghost" id="btn-fin-cancel">Voltar para Prova</button>
        <button type="submit" class="btn btn-secondary" data-after="later">Salvar e Corrigir Depois</button>
        <button type="submit" class="btn btn-primary" data-after="correct">Salvar e Ir para Correção</button>
      </div>
    </form>
    `
  );

  let afterAction = "correct";
  document.querySelectorAll("#form-finish-sim [data-after]").forEach((btn) =>
    btn.addEventListener("click", () => {
      afterAction = btn.dataset.after;
    })
  );

  document.getElementById("btn-fin-cancel").addEventListener("click", () => {
    closeModal();
    simState.isPaused = wasPaused;
    if (!wasPaused) startSimuladoTimer();
    syncSimuladoTimerButton();
    updateSimuladoTimerUI();
  });

  document.getElementById("form-finish-sim").addEventListener("submit", async (e) => {
    e.preventDefault();
    const attemptId = simState.activeAttempt.id;
    const examColor = document.getElementById("fin-exam-color").value || "Única";
    const res = await api(
      `/api/profiles/${state.profile.id}/simulados/attempts/${attemptId}`,
      {
        method: "PATCH",
        body: {
          elapsed_seconds: simState.elapsedSec,
          answers: simState.answers,
          flagged: [...simState.flagged],
          exam_color: examColor,
          notes: document.getElementById("fin-notes").value.trim(),
          status: "finalizado",
        },
      }
    );
    stopSimuladoTimer();
    await releaseSimuladoResources();
    closeModal();
    toast(`Prova finalizada (${formatHMS(res.elapsed_seconds)}) • Gabarito salvo (Caderno ${examColor})!`);
    if (afterAction === "correct") {
      await openSimuladoCorrection(attemptId);
    } else {
      await loadSimuladosView();
    }
  });
}

// ---------------------------------------------------------------------------
// 5. Correção de Simulado (Importar Gabarito + Classificar Erros + Táticas)
// ---------------------------------------------------------------------------

async function openSimuladoCorrection(attemptId) {
  if (!state.profile) return;
  stopSimuladoTimer();
  await releaseSimuladoResources();

  const pid = state.profile.id;
  const details = await api(`/api/profiles/${pid}/simulados/attempts/${attemptId}/correction`);
  simState.correctionData = details;
  simState.corrQFilter = "all";
  if (details.exam_colors) simState.examColors = details.exam_colors;
  if (details.error_reasons) simState.errorReasons = details.error_reasons;

  document.getElementById("simulados-home").classList.add("hidden");
  document.getElementById("simulado-runner").classList.add("hidden");
  document.getElementById("simulado-correction").classList.remove("hidden");

  renderCorrectionView();
}

function renderCorrectionView() {
  const data = simState.correctionData;
  if (!data) return;
  const { simulado: sim, attempt: att, summary, questions } = data;
  const reasons = data.error_reasons || simState.errorReasons || {};
  const colors = data.exam_colors || simState.examColors || ["Única"];
  const curColor = att.exam_color || sim.exam_color || "Única";

  document.getElementById("corr-title").textContent = `Correção — ${sim.title}`;
  document.getElementById("corr-exam-type").textContent = sim.exam_type;
  document.getElementById("corr-exam-color").textContent = `Caderno: ${curColor}`;

  const statusBadge = document.getElementById("corr-status-badge");
  if (att.corrected && summary.graded > 0) {
    statusBadge.textContent = `Corrigido (${summary.accuracy_pct}%)`;
    statusBadge.className = "badge badge-success";
  } else {
    statusBadge.textContent = "Aguardando gabarito oficial";
    statusBadge.className = "badge badge-warning";
  }

  const colorSel = document.getElementById("corr-color-select");
  colorSel.innerHTML = colors
    .map((c) => `<option value="${escapeHtml(c)}" ${c === curColor ? "selected" : ""}>${escapeHtml(c)}</option>`)
    .join("");

  // Pre-fill key textarea if already corrected
  const keyObj = sim.answer_key || {};
  if (Object.keys(keyObj).length) {
    document.getElementById("corr-key-text").value = Object.keys(keyObj)
      .sort((a, b) => Number(a) - Number(b))
      .map((q) => `${q}:${keyObj[q]}`)
      .join(" ");
  }

  // Summary cards
  document.getElementById("corr-summary-bar").innerHTML = `
    <div class="stat-card">
      <span class="stat-label">Acertos</span>
      <strong class="stat-value" style="color:var(--accent-label);">${summary.correct}</strong>
      <small class="muted">de ${summary.graded || summary.total_questions} corrigidas</small>
    </div>
    <div class="stat-card">
      <span class="stat-label">Erradas</span>
      <strong class="stat-value" style="color:var(--danger);">${summary.wrong}</strong>
      <small class="muted">${summary.blank} em branco</small>
    </div>
    <div class="stat-card">
      <span class="stat-label">Aproveitamento</span>
      <strong class="stat-value">${summary.graded ? `${summary.accuracy_pct}%` : "—"}</strong>
      <small class="muted">${summary.answered}/${summary.total_questions} marcadas</small>
    </div>
    <div class="stat-card">
      <span class="stat-label">Tempo &amp; Caderno</span>
      <strong class="stat-value" style="font-size:1.3rem;">${formatHMS(att.elapsed_seconds)}</strong>
      <small class="muted">Caderno ${escapeHtml(curColor)}</small>
    </div>
  `;

  // Render Questions Map
  renderCorrectionQuestionsGrid();

  // Render Wrong Questions Classification Editor
  const errListEl = document.getElementById("corr-errors-list");
  const errFooter = document.getElementById("corr-errors-footer");
  const wrongOrBlank = questions.filter((q) => q.status === "errada" || q.status === "em_branco");

  if (!att.corrected || summary.graded === 0) {
    errListEl.innerHTML = `<p class="muted" style="margin:0;">Importe o gabarito oficial acima (URL, Telegram, PC ou texto) para comparar seu cartão-resposta e liberar a classificação das questões erradas.</p>`;
    errFooter.classList.add("hidden");
    return;
  }

  if (!wrongOrBlank.length) {
    errListEl.innerHTML = `<p class="muted" style="margin:0;">Excelente! Nenhuma questão errada ou em branco encontrada nesta correção.</p>`;
    errFooter.classList.add("hidden");
    return;
  }

  const profileTracks = state.profile?.exam_categories || [state.profile?.exam_category || "enem"];
  const subjSuggestions = [];
  profileTracks.forEach((tr) => {
    (TRACK_SUBJECTS_MAP[tr] || []).forEach((s) => {
      if (!subjSuggestions.includes(s)) subjSuggestions.push(s);
    });
  });

  const reasonEntries = Object.entries(reasons);
  const datalistHtml = `<datalist id="corr-subject-datalist">${subjSuggestions.map((s) => `<option value="${escapeHtml(s)}"></option>`).join("")}</datalist>`;

  errListEl.innerHTML =
    datalistHtml +
    wrongOrBlank
      .map((q) => {
        const prev = q.error_review || {};
        const reasonKey = prev.error_reason || "falta_conteudo";
        const defaultTactic = (reasons[reasonKey] && reasons[reasonKey].tactic) || "";
        const tacticVal = prev.tactic || defaultTactic;
        const prio = prev.priority || (q.status === "errada" ? "alta" : "media");
        const isSaved = Boolean(prev.id);
        return `
          <div class="corr-error-card" data-err-q="${q.question_num}">
            <div class="row space-between align-center wrap gap-xs" style="margin-bottom:8px;">
              <div class="row gap-xs align-center wrap">
                <span class="badge badge-danger">Questão ${String(q.question_num).padStart(2, "0")}</span>
                <span class="muted" style="font-size:0.83rem;">
                  Você marcou: <strong>${escapeHtml(q.user_answer || "Em branco")}</strong> • Gabarito oficial: <strong style="color:var(--accent-label);">${escapeHtml(q.official_answer)}</strong>
                </span>
              </div>
              ${isSaved ? `<span class="badge badge-success">Salva na Revisão</span>` : `<span class="badge">Pendente classificação</span>`}
            </div>
            <div class="corr-err-inputs">
              <label>Matéria / Assunto
                <input type="text" class="input input-sm err-subject" list="corr-subject-datalist" value="${escapeHtml(prev.subject || "")}" placeholder="Ex: Física — Eletrodinâmica" />
              </label>
              <label>Motivo do Erro
                <select class="input input-sm err-reason">
                  ${reasonEntries
                    .map(
                      ([k, info]) => `<option value="${escapeHtml(k)}" ${k === reasonKey ? "selected" : ""}>${escapeHtml(info.label)}</option>`
                    )
                    .join("")}
                </select>
              </label>
              <label>Prioridade &amp; Importância
                <select class="input input-sm err-priority">
                  <option value="alta" ${prio === "alta" ? "selected" : ""}>Alta — Revisar Hoje</option>
                  <option value="media" ${prio === "media" ? "selected" : ""}>Média — Revisar Amanhã (24h)</option>
                  <option value="baixa" ${prio === "baixa" ? "selected" : ""}>Baixa — Revisar em 7 dias</option>
                </select>
              </label>
            </div>
            <label style="margin-top:8px;display:flex;flex-direction:column;gap:4px;font-size:0.8rem;font-weight:600;color:var(--muted);">
              Tática para não errar mais essa questão
              <textarea class="input input-sm err-tactic" rows="2" placeholder="Descreva a ação prática para nunca mais cair nesse erro...">${escapeHtml(tacticVal)}</textarea>
            </label>
          </div>
        `;
      })
      .join("");

  errFooter.classList.remove("hidden");

  // Auto-update tactic suggestion when user changes reason
  errListEl.querySelectorAll(".corr-error-card").forEach((card) => {
    const sel = card.querySelector(".err-reason");
    const ta = card.querySelector(".err-tactic");
    sel.addEventListener("change", () => {
      const nextTactic = reasons[sel.value]?.tactic || "";
      if (nextTactic) ta.value = nextTactic;
    });
  });
}

function renderCorrectionQuestionsGrid() {
  const data = simState.correctionData;
  const grid = document.getElementById("corr-q-grid");
  if (!data || !grid) return;

  const filtered = (data.questions || []).filter((q) => {
    if (simState.corrQFilter === "all") return true;
    return q.status === simState.corrQFilter;
  });

  if (!filtered.length) {
    grid.innerHTML = `<p class="muted" style="grid-column:1/-1;margin:0;">Nenhuma questão neste filtro.</p>`;
    return;
  }

  grid.innerHTML = filtered
    .map((q) => {
      let detail = q.user_answer || "—";
      if (q.status === "certa") detail = `${q.user_answer} ✓`;
      else if (q.status === "errada") detail = `${q.user_answer} → ${q.official_answer} ✗`;
      else if (q.status === "em_branco") detail = `— (${q.official_answer})`;
      return `
        <div class="corr-q-pill ${q.status}" title="Q${q.question_num}: Você ${q.user_answer || 'em branco'} / Oficial ${q.official_answer || '—'}">
          <span class="corr-q-num">${String(q.question_num).padStart(2, "0")}</span>
          <strong class="corr-q-ans">${escapeHtml(detail)}</strong>
        </div>
      `;
    })
    .join("");
}

function bindCorrectionEvents() {
  document.getElementById("btn-corr-back")?.addEventListener("click", () => loadSimuladosView());
  document.getElementById("btn-corr-go-reviews")?.addEventListener("click", () => {
    activeReviewFilter = "simulado_errors";
    document.querySelectorAll("[data-rev-filter]").forEach((b) =>
      b.classList.toggle("active", b.dataset.revFilter === "simulado_errors")
    );
    switchView("reviews");
  });

  // Key source tabs
  document.querySelectorAll("#corr-source-tabs [data-key-src]").forEach((btn) => {
    btn.addEventListener("click", () => {
      simState.corrKeySource = btn.dataset.keySrc;
      document.querySelectorAll("#corr-source-tabs [data-key-src]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      ["text", "url", "local", "telegram"].forEach((s) => {
        document.getElementById(`corr-src-${s}`)?.classList.toggle("hidden", s !== simState.corrKeySource);
      });
    });
  });

  // Question grid filter chips
  document.querySelectorAll("#corr-q-filters [data-q-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      simState.corrQFilter = btn.dataset.qFilter;
      document.querySelectorAll("#corr-q-filters [data-q-filter]").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      renderCorrectionQuestionsGrid();
    });
  });

  // Update exam color live
  document.getElementById("corr-color-select")?.addEventListener("change", async (e) => {
    if (!simState.correctionData || !state.profile) return;
    const newColor = e.target.value;
    await api(
      `/api/profiles/${state.profile.id}/simulados/attempts/${simState.correctionData.attempt.id}`,
      { method: "PATCH", body: { exam_color: newColor } }
    );
    simState.correctionData.attempt.exam_color = newColor;
    document.getElementById("corr-exam-color").textContent = `Caderno: ${newColor}`;
    toast(`Cor da prova atualizada para ${newColor}.`);
  });

  // Telegram quick picker for answer key
  document.getElementById("btn-corr-tg-load")?.addEventListener("click", async () => {
    if (!state.profile) return;
    try {
      const dialogs = await api(`/api/profiles/${state.profile.id}/telegram/dialogs`);
      const dSel = document.getElementById("corr-tg-dialog");
      dSel.innerHTML = `<option value="">Escolha um canal/grupo...</option>` + dialogs.map((d) => `<option value="${escapeHtml(d.chat_id)}">${escapeHtml(d.title)}</option>`).join("");
      dSel.classList.remove("hidden");
      toast(`${dialogs.length} canal(is) carregado(s) do Telegram.`);
    } catch (err) {
      toast(err.message || "Conecte o Telegram primeiro na aba Telegram (Nuvem).", true);
    }
  });

  document.getElementById("corr-tg-dialog")?.addEventListener("change", async (e) => {
    const chatId = e.target.value;
    document.getElementById("corr-tg-chat-id").value = chatId;
    if (!chatId || !state.profile) return;
    try {
      const media = await api(`/api/profiles/${state.profile.id}/telegram/dialogs/${encodeURIComponent(chatId)}/media?limit=120`);
      const docs = media.filter((m) => m.media_kind !== "video");
      const mSel = document.getElementById("corr-tg-msg-sel");
      mSel.innerHTML = `<option value="">Escolha o arquivo de gabarito (${docs.length})...</option>` + docs.map((m) => `<option value="${m.message_id}">${escapeHtml(m.title)}</option>`).join("");
      mSel.classList.remove("hidden");
    } catch (err) {
      toast(err.message, true);
    }
  });

  document.getElementById("corr-tg-msg-sel")?.addEventListener("change", (e) => {
    document.getElementById("corr-tg-msg-id").value = e.target.value;
  });

  // Apply official answer key
  document.getElementById("btn-corr-apply-key")?.addEventListener("click", async () => {
    if (!simState.correctionData || !state.profile) return;
    const pid = state.profile.id;
    const attId = simState.correctionData.attempt.id;
    const src = simState.corrKeySource;
    const examColor = document.getElementById("corr-color-select").value || "Única";
    const body = { source: src, exam_color: examColor, apply: true };
    if (src === "text") body.text = document.getElementById("corr-key-text").value;
    else if (src === "url") body.url = document.getElementById("corr-key-url").value.trim();
    else if (src === "local") body.local_path = document.getElementById("corr-key-local").value.trim();
    else if (src === "telegram") {
      body.chat_id = document.getElementById("corr-tg-chat-id").value.trim();
      const mid = document.getElementById("corr-tg-msg-id").value.trim();
      body.message_id = mid ? Number(mid) : null;
    }

    const btn = document.getElementById("btn-corr-apply-key");
    const origText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Importando e corrigindo...";
    try {
      const res = await api(
        `/api/profiles/${pid}/simulados/attempts/${attId}/import-answer-key`,
        { method: "POST", body }
      );
      simState.correctionData = res.correction;
      renderCorrectionView();
      toast(`Gabarito importado (${res.extracted_count} questões) e cartão-resposta atualizado!`);
    } catch (err) {
      toast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
    }
  });

  // Save wrong question classifications into review blocks
  document.getElementById("btn-corr-save-errors")?.addEventListener("click", async () => {
    if (!simState.correctionData || !state.profile) return;
    const pid = state.profile.id;
    const attId = simState.correctionData.attempt.id;
    const cards = [...document.querySelectorAll("#corr-errors-list .corr-error-card")];
    if (!cards.length) return;

    const items = cards.map((card) => {
      const qNum = Number(card.dataset.errQ);
      const qInfo = (simState.correctionData.questions || []).find((q) => q.question_num === qNum) || {};
      return {
        question_num: qNum,
        user_answer: qInfo.user_answer || "",
        official_answer: qInfo.official_answer || "",
        subject: card.querySelector(".err-subject").value.trim(),
        error_reason: card.querySelector(".err-reason").value,
        priority: card.querySelector(".err-priority").value,
        tactic: card.querySelector(".err-tactic").value.trim(),
      };
    });

    const addToSchedule = Boolean(document.getElementById("corr-add-schedule")?.checked);
    try {
      const res = await api(
        `/api/profiles/${pid}/simulados/attempts/${attId}/errors`,
        { method: "POST", body: { items, add_to_schedule: addToSchedule } }
      );
      // Reload correction details + reviews badge
      simState.correctionData = await api(`/api/profiles/${pid}/simulados/attempts/${attId}/correction`);
      renderCorrectionView();
      const revData = await api(`/api/profiles/${pid}/reviews`);
      updateReviewsNavBadge(revData.summary?.due_now || 0);
      toast(`${res.saved} questão(ões) salva(s) em Blocos de Revisão com táticas anti-erro!`);
    } catch (err) {
      toast(err.message, true);
    }
  });
}

// ---------------------------------------------------------------------------
// Wire Extras Events
// ---------------------------------------------------------------------------

function bindExtrasEvents() {
  // Reviews & Flashcards
  document.getElementById("btn-reviews-refresh")?.addEventListener("click", loadReviewsView);
  document.getElementById("btn-fc-study")?.addEventListener("click", async () => {
    if (!state.profile) return;
    const due = await api(`/api/profiles/${state.profile.id}/flashcards?due_only=true`);
    if (due.length) {
      openFlashcardsStudyModal(due, "Flashcards Pendentes");
    } else {
      const all = await api(`/api/profiles/${state.profile.id}/flashcards`);
      if (all.length) openFlashcardsStudyModal(all, "Revisão Livre de Flashcards");
      else showGenerateFlashcardsModal(null);
    }
  });
  document.getElementById("btn-fc-generate")?.addEventListener("click", () => showGenerateFlashcardsModal(null));
  document.getElementById("btn-fc-new")?.addEventListener("click", () => showFlashcardEditorModal(null, null));
  document.getElementById("btn-player-flashcards")?.addEventListener("click", () => {
    if (state.activeLesson?.id) openLessonFlashcardsHub(state.activeLesson.id);
    else showGenerateFlashcardsModal(null);
  });
  document.querySelectorAll("[data-rev-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeReviewFilter = btn.dataset.revFilter;
      document.querySelectorAll("[data-rev-filter]").forEach((b) => b.classList.toggle("active", b === btn));
      loadReviewsView();
    });
  });

  // Schedule Mini-Survey
  document.getElementById("btn-sched-survey")?.addEventListener("click", () => showStudySurveyModal());

  // Simulados
  document.getElementById("btn-sim-new")?.addEventListener("click", () => showNewSimuladoModal(null, null));
  document.getElementById("btn-sim-import-url")?.addEventListener("click", () => showNewSimuladoModal(null, "url"));
  document.getElementById("btn-sim-import-tg")?.addEventListener("click", () => {
    toast("Na aba Telegram, clique em '+ Simulado' ao lado de qualquer PDF de prova!");
    switchView("telegram");
  });
  document.getElementById("btn-sim-exit")?.addEventListener("click", async () => {
    await saveSimuladoProgress(false);
    stopSimuladoTimer();
    await loadSimuladosView();
  });
  document.getElementById("btn-sim-pause")?.addEventListener("click", async () => {
    if (simState.isPaused) {
      const firstStart = simState.elapsedSec === 0;
      simState.isPaused = false;
      startSimuladoTimer();
      syncSimuladoTimerButton();
      updateSimuladoTimerUI();
      toast(firstStart ? "Cronômetro iniciado! Boa prova!" : "Cronômetro retomado.");
    } else {
      simState.isPaused = true;
      stopSimuladoTimer();
      syncSimuladoTimerButton();
      updateSimuladoTimerUI();
      await saveSimuladoProgress(false);
      toast("Cronômetro pausado.");
    }
  });
  document.getElementById("btn-sim-save-now")?.addEventListener("click", () => saveSimuladoProgress(true));
  document.getElementById("btn-sim-finish")?.addEventListener("click", showFinishSimuladoModal);

  document.getElementById("sim-pdf-prev")?.addEventListener("click", () => renderSimuladoPdfPage(simState.pdfPage - 1));
  document.getElementById("sim-pdf-next")?.addEventListener("click", () => renderSimuladoPdfPage(simState.pdfPage + 1));
  document.getElementById("sim-pdf-page-input")?.addEventListener("change", (e) => renderSimuladoPdfPage(Number(e.target.value)));
  document.getElementById("sim-pdf-zoom-in")?.addEventListener("click", () => {
    simState.pdfScale = Math.min(2.5, simState.pdfScale + 0.2);
    renderSimuladoPdfPage(simState.pdfPage);
  });
  document.getElementById("sim-pdf-zoom-out")?.addEventListener("click", () => {
    simState.pdfScale = Math.max(0.6, simState.pdfScale - 0.2);
    renderSimuladoPdfPage(simState.pdfPage);
  });

  bindCorrectionEvents();
}

window.MedInteliExtras = {
  PdfAnnotator,
  loadReviewsView,
  updateReviewsNavBadge,
  renderScheduleViabilityPanel,
  showStudySurveyModal,
  showPostImportScheduleModal,
  loadSimuladosView,
  showNewSimuladoModal,
  openSimuladoCorrection,
  openFlashcardsStudyModal,
  showGenerateFlashcardsModal,
  openLessonFlashcardsHub,
  bindExtrasEvents,
};

bindExtrasEvents();
