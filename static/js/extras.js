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
    this.undoStacksByPage = {}; // { "1": [ deep-copied stroke arrays ] }
    this.isDrawing = false;
    this.currentStroke = null;
    this.saveTimer = null;

    if (!Array.isArray(window._legacyPdfAnnotators)) window._legacyPdfAnnotators = [];
    window._legacyPdfAnnotators.push(this);

    if (this.toolbar) this._renderToolbar();
    if (this.canvas) this._bindCanvasEvents();
  }

  _renderToolbar() {
    this.toolbar.innerHTML = `
      <button type="button" class="annot-tool-btn active" data-tool="cursor" title="Navegar sem desenhar">Cursor</button>
      <button type="button" class="annot-tool-btn" data-tool="pen" title="Caneta para escrever/riscar">Caneta</button>
      <button type="button" class="annot-tool-btn" data-tool="highlighter" title="Marca-texto translúcido">Marca-texto</button>
      <button type="button" class="annot-tool-btn" data-tool="text" title="Clique na página para escrever ou editar texto">Texto</button>
      <button type="button" class="annot-tool-btn" data-tool="eraser" title="Clique ou arraste sobre uma marcação para apagar">Borracha</button>
      <div class="row gap-xs align-center" style="margin:0 4px;">
        ${ANNOT_COLORS.map(
          (c) => `<button type="button" class="annot-color-dot ${c.hex === this.color ? "active" : ""}" data-acolor="${c.hex}" title="${c.name}" style="background:${c.hex};"></button>`
        ).join("")}
      </div>
      <button type="button" class="annot-tool-btn" data-action="undo" title="Desfazer última ação (Ctrl+Z)">Desfazer</button>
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
    this._closeInlineTextEditor(true);
    if (this.toolbar) {
      this.toolbar.querySelectorAll("[data-tool]").forEach((b) => b.classList.toggle("active", b.dataset.tool === tool));
    }
    if (this.canvas) {
      this.canvas.classList.remove("drawing", "text-mode", "erasing");
      if (tool === "pen" || tool === "highlighter") this.canvas.classList.add("drawing");
      else if (tool === "text") this.canvas.classList.add("text-mode");
      else if (tool === "eraser") this.canvas.classList.add("erasing");
    }
  }

  async attachSource(sourceId) {
    this.sourceId = sourceId;
    this.strokesByPage = {};
    this.undoStacksByPage = {};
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

  _closeInlineTextEditor(commit = false) {
    const existing = this.canvas?.parentElement?.querySelector(".pdf-inline-text-input");
    if (!existing) return;
    if (commit && typeof existing._commitFn === "function") {
      existing._commitFn();
    } else {
      existing.remove();
    }
  }

  _findTextStrokeNear(pt) {
    const arr = this._pageStrokes();
    for (let i = arr.length - 1; i >= 0; i--) {
      const s = arr[i];
      if (s.type !== "text") continue;
      if (Math.abs((s.x || 0) - pt.x) <= 0.14 && Math.abs((s.y || 0) - pt.y) <= 0.045) {
        return { index: i, stroke: s };
      }
    }
    return null;
  }

  _pushUndoSnapshot() {
    const key = String(this.pageNum);
    if (!this.undoStacksByPage[key]) this.undoStacksByPage[key] = [];
    const snap = JSON.parse(JSON.stringify(this._pageStrokes()));
    this.undoStacksByPage[key].push(snap);
    if (this.undoStacksByPage[key].length > 40) this.undoStacksByPage[key].shift();
  }

  _distPointToSegment(pt, a, b) {
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const lenSq = dx * dx + dy * dy;
    if (lenSq <= 1e-9) return Math.hypot(pt.x - a.x, pt.y - a.y);
    const t = Math.max(0, Math.min(1, ((pt.x - a.x) * dx + (pt.y - a.y) * dy) / lenSq));
    return Math.hypot(pt.x - (a.x + t * dx), pt.y - (a.y + t * dy));
  }

  _eraseAtPoint(pt) {
    const arr = this._pageStrokes();
    const tol = 0.032;
    let removed = false;
    for (let i = arr.length - 1; i >= 0; i--) {
      const s = arr[i];
      if (s.type === "text") {
        if (Math.abs((s.x || 0) - pt.x) <= 0.14 && Math.abs((s.y || 0) - pt.y) <= 0.045) {
          this._pushUndoSnapshot();
          arr.splice(i, 1);
          removed = true;
          break;
        }
      } else if (Array.isArray(s.points) && s.points.length) {
        let hit = false;
        if (s.points.length === 1) {
          hit = Math.hypot((s.points[0].x || 0) - pt.x, (s.points[0].y || 0) - pt.y) <= tol;
        } else {
          for (let j = 1; j < s.points.length; j++) {
            if (this._distPointToSegment(pt, s.points[j - 1], s.points[j]) <= tol) {
              hit = true;
              break;
            }
          }
        }
        if (hit) {
          this._pushUndoSnapshot();
          arr.splice(i, 1);
          removed = true;
          break;
        }
      }
    }
    if (removed) {
      this.redraw();
      this.scheduleSave();
    }
  }

  _openInlineTextEditor(pt, existingHit = null) {
    const parent = this.canvas?.parentElement;
    if (!parent) return;
    this._closeInlineTextEditor(true);

    const input = document.createElement("input");
    input.type = "text";
    input.className = "pdf-inline-text-input";
    input.placeholder = "Digite aqui e pressione Enter...";
    input.value = existingHit ? String(existingHit.stroke.text || "") : "";
    const leftPct = Math.max(1, Math.min(72, (existingHit ? existingHit.stroke.x : pt.x) * 100));
    const topPct = Math.max(2, Math.min(92, (existingHit ? existingHit.stroke.y : pt.y) * 100));
    input.style.left = `${leftPct}%`;
    input.style.top = `${topPct}%`;
    input.style.color = this.color === "#111827" ? "#f8fafc" : this.color;

    let finished = false;
    const commit = () => {
      if (finished) return;
      finished = true;
      const val = input.value.trim();
      input.remove();
      if (existingHit) {
        this._pushUndoSnapshot();
        if (val) {
          existingHit.stroke.text = val;
          existingHit.stroke.color = this.color;
        } else {
          this._pageStrokes().splice(existingHit.index, 1);
        }
        this.redraw();
        this.scheduleSave();
      } else if (val) {
        this._pushUndoSnapshot();
        this._pageStrokes().push({
          type: "text",
          color: this.color,
          size: 16,
          x: pt.x,
          y: pt.y,
          text: val,
        });
        this.redraw();
        this.scheduleSave();
      }
    };
    input._commitFn = commit;

    input.addEventListener("keydown", (ev) => {
      ev.stopPropagation();
      if (ev.key === "Enter") {
        ev.preventDefault();
        commit();
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        finished = true;
        input.remove();
      }
    });
    input.addEventListener("blur", () => commit());
    parent.appendChild(input);
    setTimeout(() => input.focus(), 10);
  }

  _bindCanvasEvents() {
    this.canvas.addEventListener("pointerdown", (e) => {
      if (this.tool === "cursor" || !this.sourceId) return;
      e.preventDefault();
      const pt = this._normalizedPoint(e);

      if (this.tool === "text") {
        const hit = this._findTextStrokeNear(pt);
        this._openInlineTextEditor(pt, hit);
        return;
      }

      if (this.tool === "eraser") {
        this.isDrawing = true;
        this.currentStroke = null;
        this.canvas.setPointerCapture(e.pointerId);
        this._eraseAtPoint(pt);
        return;
      }

      this.isDrawing = true;
      this.canvas.setPointerCapture(e.pointerId);
      this._pushUndoSnapshot();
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
      if (!this.isDrawing) return;
      e.preventDefault();
      if (this.tool === "eraser") {
        this._eraseAtPoint(this._normalizedPoint(e));
        return;
      }
      if (!this.currentStroke) return;
      this.currentStroke.points.push(this._normalizedPoint(e));
      this.redraw();
    });

    const endDraw = () => {
      if (!this.isDrawing) return;
      this.isDrawing = false;
      this.currentStroke = null;
      if (this.tool !== "eraser") this.scheduleSave();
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
    const key = String(this.pageNum);
    const stack = this.undoStacksByPage[key];
    if (stack && stack.length) {
      this.strokesByPage[key] = stack.pop();
      this.redraw();
      this.scheduleSave();
      return true;
    }
    const arr = this._pageStrokes();
    if (!arr.length) return false;
    arr.pop();
    this.redraw();
    this.scheduleSave();
    return true;
  }

  clearPage() {
    const arr = this._pageStrokes();
    if (!arr.length) return;
    if (!confirm("Limpar todas as marcações e escritas desta página?")) return;
    this._pushUndoSnapshot();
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

window.PdfAnnotator = PdfAnnotator;
window.lessonPdfAnnotator = null;
window.simPdfAnnotator = null;

// Global Ctrl+Z / Cmd+Z shortcut for active visible PDF annotator (Lessons, Simulados, Lists, Library)
if (!window._legacyPdfCtrlZBound) {
  window._legacyPdfCtrlZBound = true;
  document.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || String(e.key || "").toLowerCase() !== "z") return;
    const tag = (e.target?.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select" || e.target?.isContentEditable) return;

    const instances = window._legacyPdfAnnotators || [];
    for (let i = instances.length - 1; i >= 0; i--) {
      const inst = instances[i];
      if (!inst || !inst.canvas || !inst.sourceId) continue;
      const rect = inst.canvas.getBoundingClientRect();
      if (rect.width > 20 && rect.height > 20) {
        e.preventDefault();
        inst.undo();
        return;
      }
    }
  });
}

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
  const qErrors = data.question_errors || [];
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
      <div class="stage-stat-box"><strong>${summary.question_errors_due || 0}/${summary.question_errors_total || 0}</strong><span>Erros Questões</span></div>
      <div class="stage-stat-box"><strong>${summary.flashcards_due || 0}/${summary.flashcards_total || 0}</strong><span>Flashcards</span></div>
      <div class="stage-stat-box"><strong>${summary.simulado_errors_total || 0}</strong><span>Erros Sim./Lista</span></div>
    `;
  }

  // Render Question Error Spaced Repetition Section (Refazer na Curva de Ebbinghaus)
  const qErrSec = document.getElementById("reviews-question-errors-section");
  const showQErrSection = ["due", "question_errors", "all", "horas", "24h", "1_semana", "1_mes", "done"].includes(activeReviewFilter);
  if (qErrSec) {
    const filteredQErrors = qErrors.filter((q) => {
      if (activeReviewFilter === "due") return q.status === "pendente" && (q.is_due_today || q.is_overdue);
      if (activeReviewFilter === "done") return q.status === "concluida";
      if (["horas", "24h", "1_semana", "1_mes"].includes(activeReviewFilter)) {
        return q.status === "pendente" && q.stage === activeReviewFilter;
      }
      return q.status === "pendente";
    });
    const dueQErrors = qErrors.filter((q) => q.status === "pendente" && q.is_due);

    if (!showQErrSection || (!filteredQErrors.length && activeReviewFilter !== "question_errors")) {
      qErrSec.innerHTML = "";
    } else if (!filteredQErrors.length) {
      qErrSec.innerHTML = `
        <div class="card" style="text-align:center;padding:22px;">
          <h3 style="margin-top:0;">Nenhum erro pendente no Banco de questões - erros</h3>
          <p class="muted" style="margin:0;">Sempre que você errar uma questão no Banco de Questões, ela aparece automaticamente aqui pronta para refazer no estilo Anki (Errei / Difícil / Médio / Fácil) com avanço automático em sequência.</p>
        </div>
      `;
    } else if (activeReviewFilter === "question_errors") {
      // Direct Anki-style continuous inline player: opens the first missed question immediately and auto-advances after rating!
      renderInlineQuestionErrorAnkiDeck(qErrSec, filteredQErrors, 0);
    } else {
      qErrSec.innerHTML = `
        <div class="card fc-deck-banner">
          <div>
            <strong>Banco de questões - erros (${filteredQErrors.length} questão(ões) • ${dueQErrors.length} para refazer hoje)</strong>
            <div class="muted" style="font-size:0.82rem;">Refaça em sequência no estilo Anki (Errei → Hoje • Difícil → 24h • Médio → 1 Sem • Fácil → 1 Mês) com avanço automático.</div>
          </div>
          <div class="row gap-xs wrap">
            ${
              dueQErrors.length
                ? `<button type="button" class="btn btn-primary btn-sm" id="btn-qerr-redo-due">Refazer Fila de Hoje (${dueQErrors.length})</button>`
                : ""
            }
            <button type="button" class="btn ${dueQErrors.length ? "btn-secondary" : "btn-primary"} btn-sm" id="btn-qerr-open-deck">Abrir Banco de Erros (${filteredQErrors.length})</button>
          </div>
        </div>
      `;
      document.getElementById("btn-qerr-redo-due")?.addEventListener("click", () => {
        activeReviewFilter = "question_errors";
        document.querySelectorAll("#reviews-filter-bar .chip").forEach((c) => {
          c.classList.toggle("active", c.dataset.revFilter === "question_errors");
        });
        loadReviewsView();
      });
      document.getElementById("btn-qerr-open-deck")?.addEventListener("click", () => {
        activeReviewFilter = "question_errors";
        document.querySelectorAll("#reviews-filter-bar .chip").forEach((c) => {
          c.classList.toggle("active", c.dataset.revFilter === "question_errors");
        });
        loadReviewsView();
      });
    }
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
          <strong style="font-size:0.95rem;">Blocos de Revisão — Erros de Simulados &amp; Listas (${filteredErrors.length})</strong>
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
                    <span class="badge">${escapeHtml(e.source_kind === "lista_exercicios" ? "Lista" : "Simulado")}: ${escapeHtml(e.simulado_title)}</span>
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

  if (activeReviewFilter === "simulado_errors" || activeReviewFilter === "flashcards" || activeReviewFilter === "question_errors") {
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

function renderInlineQuestionErrorAnkiDeck(container, queue, startIdx = 0) {
  if (!state.profile || !container || !queue || !queue.length) return;
  let curIdx = Math.max(0, Math.min(startIdx, queue.length - 1));
  let selectedOpt = "";
  let answeredRes = null;
  let completedCount = 0;

  function renderDeck() {
    if (curIdx >= queue.length) {
      container.innerHTML = `
        <div class="card" style="text-align:center;padding:28px;">
          <h3 style="margin:0 0 6px;">Sessão concluída — Banco de questões - erros</h3>
          <p class="muted" style="margin:0 0 14px;">Você revisou ${completedCount} questão(ões) errada(s) em sequência no ritmo Anki.</p>
          <button type="button" class="btn btn-primary btn-sm" id="btn-qerr-inline-reload">Atualizar Fila</button>
        </div>
      `;
      document.getElementById("btn-qerr-inline-reload")?.addEventListener("click", () => loadReviewsView());
      return;
    }

    const q = queue[curIdx];
    const opts = q.options || {};
    const letters = Object.keys(opts).sort();
    const stages = ["Horas", "24h", "1 Sem", "1 Mês"];
    const sIdx = q.status === "concluida" ? 4 : Number(q.stage_index || 0);
    const stageTrack = stages
      .map((lbl, i) => {
        const done = i < sIdx;
        const curr = q.status !== "concluida" && i === sIdx;
        const st = done
          ? "background:var(--success);color:#fff;border-color:var(--success);"
          : curr
          ? "background:var(--accent);color:var(--primary-text);border-color:var(--accent);font-weight:700;"
          : "color:var(--muted);border-color:var(--border);";
        return `<span style="font-size:0.72rem;padding:2px 8px;border-radius:999px;border:1px solid;${st}">${done ? "✓ " : ""}${lbl}</span>`;
      })
      .join("");
    const pct = Math.round(((curIdx + 1) / queue.length) * 100);
    const easyNextLabel = Number(q.stage_index || 0) >= 3 ? "Dominada" : "1 mês";

    container.innerHTML = `
      <div class="card stack gap-md" style="padding:18px 20px;">
        <div class="row space-between align-center wrap gap-xs">
          <div class="row gap-xs align-center wrap">
            <strong>Banco de questões - erros (${curIdx + 1} de ${queue.length})</strong>
            <span class="badge badge-success">${escapeHtml(q.subject || "Geral")}</span>
            ${q.topic ? `<span class="badge">${escapeHtml(q.topic)}</span>` : ""}
            <span class="badge">${escapeHtml(q.exam_name || "ENEM")} ${q.exam_year || ""}</span>
            <small class="muted">${q.error_count || 1} erro(s)</small>
          </div>
          <div class="row gap-xs align-center wrap">${stageTrack}</div>
        </div>

        <div class="progress-bar" style="height:5px;">
          <div class="progress-fill" style="width:${pct}%;"></div>
        </div>

        <div class="qb-statement" style="white-space:pre-wrap;font-size:0.95rem;padding:14px 16px;border:1px solid var(--border);border-radius:10px;background:var(--bg-surface);">${escapeHtml(q.statement || "")}</div>

        <div class="stack gap-xs" id="qerr-inline-opts">
          ${letters
            .map((L) => {
              const isSel = selectedOpt === L;
              let borderStyle = isSel ? "border-color:var(--accent);background:var(--bg-elevated);" : "border-color:var(--border);";
              if (answeredRes) {
                if (L === answeredRes.correct_option) borderStyle = "border-color:var(--success);background:rgba(16,185,129,0.14);";
                else if (isSel && !answeredRes.is_correct) borderStyle = "border-color:var(--danger);background:rgba(239,68,68,0.14);";
              }
              return `
                <button type="button" data-qi-opt="${L}" ${answeredRes ? "disabled" : ""} style="text-align:left;padding:10px 13px;border-radius:10px;border:1px solid;cursor:pointer;color:var(--text);background:transparent;display:flex;gap:10px;align-items:flex-start;${borderStyle}">
                  <strong style="min-width:22px;">${L})</strong>
                  <span class="qb-opt-text" style="line-height:1.45;">${escapeHtml(opts[L])}</span>
                </button>
              `;
            })
            .join("")}
        </div>

        ${
          !answeredRes
            ? `
            <div class="row space-between align-center wrap gap-xs">
              <button type="button" id="btn-qi-reveal" class="btn btn-ghost btn-sm">Revelar Gabarito &amp; Resolução</button>
              <button type="button" id="btn-qi-submit" class="btn btn-primary" ${!selectedOpt ? "disabled" : ""}>Confirmar Resposta</button>
            </div>
            `
            : `
            <div class="stack gap-sm" style="padding:14px 16px;border-radius:10px;border:1px solid ${answeredRes.is_correct ? "var(--success)" : "var(--danger)"};background:var(--bg-surface);">
              <div class="row space-between align-center wrap gap-xs">
                <strong style="color:${answeredRes.is_correct ? "var(--success)" : "var(--danger)"};">
                  ${answeredRes.revealed_only ? "Gabarito Revelado" : answeredRes.is_correct ? "Correto!" : "Incorreto"} • Gabarito Oficial: Letra ${escapeHtml(answeredRes.correct_option)}
                </strong>
                ${answeredRes.xp_gained ? `<span class="badge badge-success">+${answeredRes.xp_gained} XP</span>` : ""}
              </div>
              ${
                answeredRes.bizu_solution
                  ? `<div style="font-size:0.85rem;"><strong>Resumo &amp; Bizu:</strong> ${escapeHtml(answeredRes.bizu_solution)}</div>`
                  : ""
              }
              ${
                answeredRes.detailed_solution
                  ? `<div class="qb-detailed-box" style="white-space:pre-wrap;font-size:0.84rem;padding-top:8px;border-top:1px solid var(--border);">${escapeHtml(answeredRes.detailed_solution)}</div>`
                  : ""
              }
            </div>

            <div>
              <div class="muted" style="font-size:0.8rem;margin-bottom:8px;">
                Como foi lembrar e corrigir esse erro? (Avança automaticamente para a próxima questão!)
              </div>
              <div class="fc-rating-row">
                <button type="button" class="btn btn-danger-ghost" data-qi-rate="errei"><strong>Errei</strong><small class="block muted">Hoje (Horas)</small></button>
                <button type="button" class="btn btn-secondary" data-qi-rate="dificil"><strong>Difícil</strong><small class="block muted">24 horas</small></button>
                <button type="button" class="btn btn-secondary" data-qi-rate="medio"><strong>Médio</strong><small class="block muted">1 semana</small></button>
                <button type="button" class="btn btn-primary" data-qi-rate="facil"><strong>Fácil</strong><small class="block" style="opacity:0.8;">${easyNextLabel}</small></button>
              </div>
            </div>
            `
        }
      </div>

      ${
        queue.length > 1
          ? `
          <details class="card" style="padding:12px 16px;">
            <summary style="cursor:pointer;font-weight:600;font-size:0.86rem;">Ver fila completa (${queue.length} questões erradas)</summary>
            <div class="stack gap-xs" style="margin-top:10px;">
              ${queue
                .map((item, idx) => {
                  const sn = String(item.statement || "").replace(/\s+/g, " ").trim().slice(0, 120);
                  return `
                    <button type="button" class="list-row" data-qi-jump="${idx}" style="text-align:left;cursor:pointer;border:1px solid ${idx === curIdx ? "var(--accent)" : "var(--border)"};border-radius:8px;padding:8px 10px;background:transparent;">
                      <span style="font-size:0.82rem;"><strong>#${idx + 1}</strong> • ${escapeHtml(item.subject || "Geral")} (${escapeHtml(item.exam_name || "")} ${item.exam_year || ""}) — ${escapeHtml(sn)}...</span>
                    </button>
                  `;
                })
                .join("")}
            </div>
          </details>
          `
          : ""
      }
    `;

    container.querySelectorAll("[data-qi-opt]").forEach((btn) =>
      btn.addEventListener("click", () => {
        if (answeredRes) return;
        selectedOpt = btn.dataset.qiOpt;
        renderDeck();
      })
    );

    document.getElementById("btn-qi-reveal")?.addEventListener("click", () => {
      answeredRes = {
        revealed_only: true,
        is_correct: false,
        correct_option: q.correct_option || "A",
        bizu_solution: q.bizu_solution || "",
        detailed_solution: q.detailed_solution || "",
      };
      renderDeck();
    });

    document.getElementById("btn-qi-submit")?.addEventListener("click", async () => {
      if (!selectedOpt) return;
      const b = document.getElementById("btn-qi-submit");
      if (b) b.disabled = true;
      const res = await api(`/api/profiles/${state.profile.id}/questions/${q.question_id || q.id}/attempt`, {
        method: "POST",
        body: { selected_option: selectedOpt, elapsed_seconds: 0 },
      });
      answeredRes = res;
      if (res.xp_summary && window.MedInteliHub?.renderXpSidebar) {
        window.MedInteliHub.renderXpSidebar(res.xp_summary);
      }
      renderDeck();
    });

    container.querySelectorAll("[data-qi-rate]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const rating = btn.dataset.qiRate;
        container.querySelectorAll("[data-qi-rate]").forEach((x) => { x.disabled = true; });
        try {
          const rRes = await api(
            `/api/profiles/${state.profile.id}/reviews/question-errors/${q.question_id || q.id}/rate`,
            { method: "POST", body: { rating } }
          );
          q.stage = rRes.stage;
          q.stage_index = rRes.stage_index;
          q.status = rRes.status;
          completedCount += 1;
          toast(rRes.message || "Avaliação salva!");
          // Auto-advance immediately to the next missed question in sequence!
          curIdx += 1;
          selectedOpt = "";
          answeredRes = null;
          renderDeck();
        } catch (err) {
          toast(err.message, true);
          container.querySelectorAll("[data-qi-rate]").forEach((x) => { x.disabled = false; });
        }
      })
    );

    container.querySelectorAll("[data-qi-jump]").forEach((btn) =>
      btn.addEventListener("click", () => {
        curIdx = Number(btn.dataset.qiJump || 0);
        selectedOpt = "";
        answeredRes = null;
        renderDeck();
      })
    );
  }

  renderDeck();
}

function openRedoQuestionReviewModal(queue, startIdx = 0) {
  if (!state.profile || !queue || !queue.length) return;
  let curIdx = Math.max(0, Math.min(startIdx, queue.length - 1));
  let selectedOpt = "";
  let answeredRes = null;

  function renderCurrent() {
    const q = queue[curIdx];
    const opts = q.options || {};
    const letters = Object.keys(opts).sort();
    const stages = ["Horas", "24h", "1 Sem", "1 Mês"];
    const sIdx = q.status === "concluida" ? 4 : Number(q.stage_index || 0);
    const stageTrack = stages
      .map((lbl, i) => {
        const done = i < sIdx;
        const curr = q.status !== "concluida" && i === sIdx;
        const st = done
          ? "background:var(--success);color:#fff;border-color:var(--success);"
          : curr
          ? "background:var(--accent);color:var(--primary-text);border-color:var(--accent);font-weight:700;"
          : "color:var(--muted);border-color:var(--border);";
        return `<span style="font-size:0.74rem;padding:3px 9px;border-radius:999px;border:1px solid;${st}">${done ? "✓ " : ""}${lbl}</span>`;
      })
      .join("");

    openModal(
      `Revisão Espaçada — Refazer Questão (${curIdx + 1}/${queue.length})`,
      `
      <div class="stack gap-md">
        <div class="row space-between align-center wrap gap-xs">
          <div class="row gap-xs align-center wrap">
            <span class="badge badge-success">${escapeHtml(q.subject || "Geral")}</span>
            ${q.topic ? `<span class="badge">${escapeHtml(q.topic)}</span>` : ""}
            <span class="badge">${escapeHtml(q.exam_name || "ENEM")} ${q.exam_year || ""}</span>
          </div>
          <div class="row gap-xs align-center wrap">${stageTrack}</div>
        </div>

        <div style="white-space:pre-wrap;font-size:0.93rem;line-height:1.6;padding:12px 14px;border:1px solid var(--border);border-radius:10px;background:var(--bg-elevated);max-height:260px;overflow-y:auto;">${escapeHtml(q.statement || "")}</div>

        <div class="stack gap-xs" id="qrev-opts">
          ${letters
            .map((L) => {
              const isSel = selectedOpt === L;
              let borderStyle = isSel ? "border-color:var(--accent);background:var(--bg-elevated);" : "border-color:var(--border);";
              if (answeredRes) {
                if (L === answeredRes.correct_option) borderStyle = "border-color:var(--success);background:rgba(16,185,129,0.14);";
                else if (isSel && !answeredRes.is_correct) borderStyle = "border-color:var(--danger);background:rgba(239,68,68,0.14);";
              }
              return `
                <button type="button" data-qrev-opt="${L}" ${answeredRes ? "disabled" : ""} style="text-align:left;padding:10px 12px;border-radius:10px;border:1px solid;cursor:pointer;color:var(--text);background:transparent;display:flex;gap:10px;align-items:flex-start;${borderStyle}">
                  <strong style="min-width:22px;">${L})</strong>
                  <span style="line-height:1.45;">${escapeHtml(opts[L])}</span>
                </button>
              `;
            })
            .join("")}
        </div>

        ${
          answeredRes
            ? `
            <div class="stack gap-sm" style="padding:12px 14px;border-radius:10px;border:1px solid ${answeredRes.is_correct ? "var(--success)" : "var(--danger)"};background:var(--bg-elevated);">
              <div class="row space-between align-center wrap gap-xs">
                <strong style="color:${answeredRes.is_correct ? "var(--success)" : "var(--danger)"};">
                  ${answeredRes.is_correct ? "Correto!" : "Incorreto"} • Gabarito Oficial: Letra ${escapeHtml(answeredRes.correct_option)}
                </strong>
                <span class="badge badge-success">+${answeredRes.xp_gained || 5} XP</span>
              </div>
              ${
                answeredRes.bizu_solution
                  ? `<div style="font-size:0.84rem;"><strong>Resumo &amp; Bizu:</strong> ${escapeHtml(answeredRes.bizu_solution)}</div>`
                  : ""
              }
              ${
                answeredRes.detailed_solution
                  ? `<div style="white-space:pre-wrap;font-size:0.83rem;line-height:1.5;padding-top:6px;border-top:1px solid var(--border);max-height:220px;overflow-y:auto;">${escapeHtml(answeredRes.detailed_solution)}</div>`
                  : ""
              }
            </div>
            <div>
              <div class="muted" style="font-size:0.78rem;margin-bottom:6px;">Avalie a lembrança e correção (avança automaticamente para a próxima!):</div>
              <div class="fc-rating-row">
                <button type="button" class="btn btn-danger-ghost" data-qrev-rate="errei"><strong>Errei</strong><small class="block muted">Hoje</small></button>
                <button type="button" class="btn btn-secondary" data-qrev-rate="dificil"><strong>Difícil</strong><small class="block muted">24h</small></button>
                <button type="button" class="btn btn-secondary" data-qrev-rate="medio"><strong>Médio</strong><small class="block muted">1 sem</small></button>
                <button type="button" class="btn btn-primary" data-qrev-rate="facil"><strong>Fácil</strong><small class="block" style="opacity:0.8;">${Number(q.stage_index || 0) >= 3 ? "Dominada" : "1 mês"}</small></button>
              </div>
            </div>
            `
            : ""
        }

        <div class="form-actions">
          <button type="button" id="qrev-close" class="btn btn-ghost">Fechar</button>
          ${
            !answeredRes
              ? `<button type="button" id="qrev-submit" class="btn btn-primary" ${!selectedOpt ? "disabled" : ""}>Confirmar Resposta</button>`
              : ""
          }
        </div>
      </div>
      `,
      true
    );

    document.querySelectorAll("[data-qrev-opt]").forEach((btn) =>
      btn.addEventListener("click", () => {
        if (answeredRes) return;
        selectedOpt = btn.dataset.qrevOpt;
        renderCurrent();
      })
    );
    document.getElementById("qrev-close")?.addEventListener("click", async () => {
      closeModal();
      await loadReviewsView();
    });
    document.getElementById("qrev-submit")?.addEventListener("click", async () => {
      if (!selectedOpt) return;
      const submitBtn = document.getElementById("qrev-submit");
      if (submitBtn) submitBtn.disabled = true;
      const res = await api(`/api/profiles/${state.profile.id}/questions/${q.question_id || q.id}/attempt`, {
        method: "POST",
        body: { selected_option: selectedOpt, elapsed_seconds: 0 },
      });
      answeredRes = res;
      if (res.xp_summary && window.MedInteliHub?.renderXpSidebar) {
        window.MedInteliHub.renderXpSidebar(res.xp_summary);
      }
      renderCurrent();
    });
    document.querySelectorAll("[data-qrev-rate]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const rating = btn.dataset.qrevRate;
        document.querySelectorAll("[data-qrev-rate]").forEach((x) => { x.disabled = true; });
        const rRes = await api(
          `/api/profiles/${state.profile.id}/reviews/question-errors/${q.question_id || q.id}/rate`,
          { method: "POST", body: { rating } }
        );
        toast(rRes.message || "Agendado!");
        if (curIdx + 1 < queue.length) {
          curIdx += 1;
          selectedOpt = "";
          answeredRes = null;
          renderCurrent();
        } else {
          closeModal();
          await loadReviewsView();
        }
      })
    );
    document.getElementById("qrev-next")?.addEventListener("click", () => {
      curIdx += 1;
      selectedOpt = "";
      answeredRes = null;
      renderCurrent();
    });
    document.getElementById("qrev-finish")?.addEventListener("click", async () => {
      closeModal();
      toast("Sessão de Revisão Espaçada concluída!");
      await loadReviewsView();
    });
  }

  renderCurrent();
}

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
      <label>Tipo de Flashcard (Boas Práticas)
        <select id="fc-ed-type" class="input">
          <option value="qa" ${(existing?.card_type || "qa") === "qa" ? "selected" : ""}>Pergunta &amp; Resposta Ativa (1 ideia por cartão)</option>
          <option value="cloze" ${existing?.card_type === "cloze" ? "selected" : ""}>Lacuna / Cloze (use {{termo}} na frente para ocultar [...])</option>
          <option value="error" ${existing?.card_type === "error" ? "selected" : ""}>Armadilha / Erro Comum (o que evitar na prova)</option>
        </select>
      </label>
      <label>Frente (Pergunta / Gatilho)
        <textarea id="fc-ed-front" class="input" rows="2" required placeholder="Ex: A 2ª Lei de Newton afirma que {{F = m · a}} ou Qual a diferença entre X e Y?">${escapeHtml(existing?.front || "")}</textarea>
      </label>
      <label>Verso (Resposta objetiva — evite textões)
        <textarea id="fc-ed-back" class="input" rows="3" required placeholder="Ex: F = m · a (Força resultante = massa × aceleração).">${escapeHtml(existing?.back || "")}</textarea>
        <small id="fc-ed-quality-hint" class="muted" style="font-size:0.75rem;">Regra de ouro: 1 única ideia por cartão e resposta direta com suas próprias palavras.</small>
      </label>
      <label>Dica / Mnemônico (opcional)
        <input type="text" id="fc-ed-hint" class="input" value="${escapeHtml(existing?.hint || "")}" placeholder="Ex: Mnemônico ou palavra-chave de gatilho" />
      </label>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "Salvar Alterações" : "Criar Flashcard"}</button>
      </div>
    </form>
    `
  );

  const backInput = document.getElementById("fc-ed-back");
  const qualityHint = document.getElementById("fc-ed-quality-hint");
  backInput?.addEventListener("input", () => {
    const len = backInput.value.trim().length;
    if (len > 240) {
      qualityHint.textContent = `Atenção (${len} caracteres): resposta longa demais — prefira dividir em 2 cartões curtos (atomicidade).`;
      qualityHint.style.color = "var(--warning, #eab308)";
    } else {
      qualityHint.textContent = "Excelente tamanho objetivo (1 ideia por cartão).";
      qualityHint.style.color = "var(--muted)";
    }
  });

  document.getElementById("form-fc-editor").addEventListener("submit", async (e) => {
    e.preventDefault();
    const rawFront = document.getElementById("fc-ed-front").value.trim();
    const card_type = document.getElementById("fc-ed-type")?.value || "qa";
    const front = card_type === "cloze" ? rawFront.replace(/\{\{(.+?)\}\}/g, "[...]") : rawFront;
    const back = document.getElementById("fc-ed-back").value.trim();
    const hint = document.getElementById("fc-ed-hint").value.trim();
    if (isEdit) {
      await api(`/api/profiles/${pid}/flashcards/${existing.id}`, {
        method: "PATCH",
        body: { front, back, hint, card_type },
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
          card_type,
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
  concurso: [
    "Língua Portuguesa",
    "Raciocínio Lógico-Matemático",
    "Informática",
    "Direito Constitucional",
    "Direito Administrativo",
    "Ética no Serviço Público",
    "Administração Pública",
    "Atualidades",
    "Redação / Prova Discursiva",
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
  // Concursos Públicos
  { key: "pf", label: "Polícia Federal", track: "concurso", keywords: ["policia federal", "pf"], subjects: ["Língua Portuguesa", "Informática", "Contabilidade Geral", "Estatística", "Raciocínio Lógico-Matemático", "Direito Administrativo", "Direito Constitucional", "Direito Penal", "Direito Processual Penal", "Legislação Especial / Extravagante", "Redação / Prova Discursiva"] },
  { key: "prf", label: "PRF", track: "concurso", keywords: ["prf", "policia rodoviaria"], subjects: ["Língua Portuguesa", "Raciocínio Lógico-Matemático", "Informática", "Física Aplicada", "Ética no Serviço Público", "Legislação de Trânsito (CTB)", "Direito Administrativo", "Direito Constitucional", "Direito Penal", "Direito Processual Penal", "Direitos Humanos", "Redação / Prova Discursiva"] },
  { key: "receita", label: "Receita Federal / Fiscal", track: "concurso", keywords: ["receita federal", "auditor fiscal", "sefaz", "fiscal"], subjects: ["Língua Portuguesa", "Raciocínio Lógico-Matemático", "Estatística", "Economia e Finanças", "Administração Pública", "Direito Constitucional", "Direito Administrativo", "Direito Tributário", "Contabilidade Geral", "Auditoria"] },
  { key: "tribunais", label: "Tribunais (TRT/TJ/TRE/TRF)", track: "concurso", keywords: ["tribunal", "tribunais", "trt", "tj", "tre", "trf", "judiciario"], subjects: ["Língua Portuguesa", "Raciocínio Lógico-Matemático", "Informática", "Direito Constitucional", "Direito Administrativo", "Direito Civil", "Direito Processual Civil", "Direito Penal", "Direito Processual Penal", "Ética no Serviço Público"] },
  { key: "bancaria", label: "Carreira Bancária (BB/Caixa)", track: "concurso", keywords: ["banco do brasil", "caixa", "bancaria", "escriturario"], subjects: ["Língua Portuguesa", "Língua Inglesa", "Matemática Financeira", "Raciocínio Lógico-Matemático", "Atualidades", "Conhecimentos Bancários", "Informática", "Vendas e Negociação", "Redação / Prova Discursiva"] },
  { key: "inss", label: "INSS", track: "concurso", keywords: ["inss", "previdenciaria"], subjects: ["Língua Portuguesa", "Ética no Serviço Público", "Direito Constitucional", "Direito Administrativo", "Informática", "Raciocínio Lógico-Matemático", "Direito Previdenciário"] },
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

  const trackFallbacks = { enem: "ENEM", vestibular: "Vestibular", militar: "Carreira Militar", concurso: "Concursos Públicos" };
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
  concurso: ["Polícia Federal", "PRF", "Tribunais (TRT/TJ)", "Receita Federal", "Banco do Brasil / Caixa", "INSS", "Administrativo", "TI / Dados", "Saúde / SUS"],
};

const EXAM_NAME_CHIPS_BY_TRACK = {
  vestibular: ["FUVEST", "UNICAMP", "UNESP", "UERJ", "UECE", "UFRGS", "UFPR", "UFSC", "UnB", "FAMERP", "Santa Casa", "Albert Einstein"],
  militar: ["ITA", "IME", "AFA", "EsPCEx", "EFOMM", "Escola Naval", "EPCAR", "Colégio Naval", "ESA", "EEAR", "EAM"],
  concurso: ["Polícia Federal", "PRF", "Receita Federal", "TRT / TJ / TRE", "Banco do Brasil", "Caixa", "INSS", "Prefeitura / Estadual"],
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
    showEditalBox: false,
    edital: null,
    editalSubjects: [],
  };

  const KNOWN_CONCURSO_PRESETS = [
    "policia federal",
    "pf",
    "prf",
    "policia rodoviaria",
    "receita federal",
    "trt",
    "tj",
    "tre",
    "trf",
    "tribunal",
    "banco do brasil",
    "caixa",
    "inss",
  ];

  function isConcursoWithoutPreset(examNameVal) {
    if (!draft.exam_categories.has("concurso")) return false;
    const norm = String(examNameVal || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .trim();
    if (!norm || norm === "concurso publico" || norm.includes("outro") || norm.includes("prefeitura") || norm.includes("estadual") || norm.includes("edital")) {
      return true;
    }
    return !KNOWN_CONCURSO_PRESETS.some((k) => norm.includes(k));
  }

  function advance(autoDelay = 160) {
    if (draft.step < TOTAL_STEPS) {
      setTimeout(() => {
        draft.step += 1;
        renderWizardStep();
      }, autoDelay);
    }
  }

  function orderedDraftTracks() {
    const ordered = ["enem", "vestibular", "militar", "concurso"].filter((t) => draft.exam_categories.has(t));
    return ordered.length ? ordered : ["enem"];
  }

  function renderWizardStep() {
    const pct = Math.round((draft.step / TOTAL_STEPS) * 100);
    const activeTracks = orderedDraftTracks();
    draft.exam_category = activeTracks[0];
    const resolved =
      draft.exam_categories.has("concurso") && draft.editalSubjects.length
        ? {
            examLabel: `${draft.edital?.title || draft.exam_name} — ${draft.target_segment || "Vaga"}`,
            subjects: [...draft.editalSubjects],
          }
        : resolveSurveySubjects(activeTracks, draft.exam_name, draft.target_segment);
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
      const hasConcurso = draft.exam_categories.has("concurso");
      const examChips = [];
      activeTracks.forEach((tr) => {
        (EXAM_NAME_CHIPS_BY_TRACK[tr] || []).forEach((ex) => {
          if (!examChips.includes(ex)) examChips.push(ex);
        });
      });
      const needsEditalPrompt = hasConcurso && (draft.showEditalBox || Boolean(draft.edital) || isConcursoWithoutPreset(draft.exam_name));
      const ed = draft.edital;
      const edRolesHtml = ed
        ? (ed.roles || [])
            .map((r) => {
              const isSel = r.name === ed.selected_role;
              return `
                <button type="button" class="edital-role-card ${isSel ? "selected" : ""}" data-wiz-ed-role="${escapeHtml(r.name)}">
                  <div class="row space-between align-center gap-xs">
                    <strong style="font-size:0.84rem;">${escapeHtml(r.name)}</strong>
                    <span class="badge ${isSel ? "badge-success" : ""}">${(r.subjects || []).length} mat.</span>
                  </div>
                </button>`;
            })
            .join("")
        : "";

      questionHtml = `
        <h3 class="wizard-question-title">Quais provas você está preparando neste perfil?</h3>
        <p class="wizard-question-sub">Você pode marcar <strong>1 ou mais nichos</strong> (ex: ENEM + Vestibular). A aba de Simulados e as matérias da pesquisa serão filtradas exatamente para a prova escolhida.</p>
        <div class="wizard-choice-stack" id="wiz-q1-tracks">
          ${[
            ["enem", "ENEM", "SISU, ProUni e universidades federais"],
            ["vestibular", "Vestibular Específico", "FUVEST, UECE, UNICAMP, UNESP, UERJ e outros"],
            ["militar", "Carreira Militar", "ITA, IME, EsPCEx, AFA, EFOMM, Escola Naval, EPCAR, ESA, EEAR..."],
            ["concurso", "Concursos Públicos", "PF, PRF, Tribunais, Receita Federal, Bancos, INSS ou via Edital próprio"],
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
              ${
                hasConcurso
                  ? `<button type="button" class="chip chip-sm ${needsEditalPrompt ? "active" : ""}" id="btn-wiz-other-edital">+ Outro concurso (enviar Edital)</button>`
                  : ""
              }
            </div>
            <input type="text" id="wiz-exam-name" class="input" value="${escapeHtml(draft.exam_name)}" placeholder="${hasConcurso ? "Ex: Polícia Federal, INSS, ou digite seu concurso e envie o edital abaixo..." : "Ex: FUVEST, UECE, AFA, EsPCEx, ITA, ESA, EEAR..."}" />
          </label>
        </div>
        ${
          hasConcurso
            ? `
            <div id="wiz-edital-inline-box" class="card fb-section-card stack gap-sm ${needsEditalPrompt ? "" : "hidden"}" style="margin-top:10px;">
              <div class="row space-between align-center wrap gap-xs">
                <strong style="font-size:0.88rem;">Envie o Edital do seu Concurso</strong>
                <span class="badge">Filtra matérias por vaga</span>
              </div>
              <small class="muted">Como sua vaga/concurso não está entre os modelos prontos acima, envie o edital (PDF, DOCX, TXT, URL ou texto) para o Legacy extrair as vagas e filtrar só as matérias da sua vaga.</small>
              <div class="form-row-2">
                <input type="file" id="wiz-ed-file" class="input input-sm" accept=".pdf,.docx,.txt,.md" />
                <input type="url" id="wiz-ed-url" class="input input-sm" placeholder="Ou cole a URL do edital (opcional)" />
              </div>
              <textarea id="wiz-ed-text" class="input" rows="2" placeholder="Ou cole o trecho de Vagas e Conteúdo Programático do edital..."></textarea>
              <div class="row space-between align-center wrap gap-xs">
                <small id="wiz-ed-status" class="muted">${ed ? `Edital carregado: ${escapeHtml(ed.title)} (${(ed.roles || []).length} vaga(s))` : "Envie o arquivo ou cole o texto e clique em Ler Edital."}</small>
                <button type="button" id="btn-wiz-ed-analyze" class="btn btn-primary btn-sm">Ler Edital e Extrair Vagas</button>
              </div>
              ${
                ed
                  ? `
                  <div class="stack gap-xs" style="border-top:1px solid var(--border);padding-top:10px;">
                    <small><strong>Escolha a vaga disponível no edital:</strong></small>
                    <div class="edital-roles-grid" id="wiz-ed-roles">${edRolesHtml}</div>
                    ${
                      draft.editalSubjects.length
                        ? `<div class="muted" style="font-size:0.8rem;"><strong>Matérias filtradas (${draft.editalSubjects.length}):</strong> ${draft.editalSubjects.map(escapeHtml).join(" • ")}</div>`
                        : ""
                    }
                  </div>
                  `
                  : ""
              }
            </div>
            `
            : ""
        }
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
        const trackNames = { enem: "ENEM", vestibular: "Vestibular", militar: "Carreira Militar", concurso: "Concurso Público" };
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
          const names = { enem: "ENEM", vestibular: "Vestibular", militar: "Carreira Militar", concurso: "Concurso Público" };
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
          draft.showEditalBox = isConcursoWithoutPreset(draft.exam_name);
          if (!draft.showEditalBox) {
            draft.edital = null;
            draft.editalSubjects = [];
          }
          renderWizardStep();
        });
      });
      document.getElementById("btn-wiz-other-edital")?.addEventListener("click", () => {
        draft.showEditalBox = true;
        const inp = document.getElementById("wiz-exam-name");
        if (inp && !isConcursoWithoutPreset(inp.value)) {
          draft.exam_name = "";
        }
        renderWizardStep();
      });
      document.getElementById("wiz-exam-name")?.addEventListener("input", (e) => {
        draft.exam_name = e.target.value;
        const edBox = document.getElementById("wiz-edital-inline-box");
        if (edBox && draft.exam_categories.has("concurso")) {
          const show = draft.showEditalBox || Boolean(draft.edital) || isConcursoWithoutPreset(draft.exam_name);
          edBox.classList.toggle("hidden", !show);
        }
      });
      document.getElementById("btn-wiz-ed-analyze")?.addEventListener("click", async () => {
        const pid = state.profile?.id;
        if (!pid) return;
        const btn = document.getElementById("btn-wiz-ed-analyze");
        const title = (document.getElementById("wiz-exam-name")?.value || "").trim();
        const url = (document.getElementById("wiz-ed-url")?.value || "").trim();
        let rawText = (document.getElementById("wiz-ed-text")?.value || "").trim();
        const file = document.getElementById("wiz-ed-file")?.files?.[0] || null;
        let fileName = "";
        let fileBase64 = "";

        if (!rawText && !url && !file) {
          toast("Envie o arquivo do edital (PDF/DOCX/TXT), cole a URL ou o texto das vagas.", true);
          return;
        }
        if (btn) {
          btn.disabled = true;
          btn.textContent = "Lendo edital...";
        }
        try {
          if (file) {
            fileName = file.name;
            if (file.name.toLowerCase().endsWith(".pdf") && window.pdfjsLib) {
              if (!window.pdfjsLib.GlobalWorkerOptions.workerSrc) {
                window.pdfjsLib.GlobalWorkerOptions.workerSrc =
                  "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js";
              }
              try {
                const buf = await file.arrayBuffer();
                const pdf = await window.pdfjsLib.getDocument({ data: buf }).promise;
                const maxPages = Math.min(pdf.numPages, 120);
                const parts = [];
                for (let pg = 1; pg <= maxPages; pg++) {
                  const page = await pdf.getPage(pg);
                  const tc = await page.getTextContent();
                  const line = tc.items.map((it) => it.str || "").join(" ");
                  if (line.trim()) parts.push(line);
                }
                rawText = parts.join("\n");
              } catch {
                rawText = "";
              }
            } else if (file.name.toLowerCase().endsWith(".txt") || file.name.toLowerCase().endsWith(".md")) {
              rawText = await file.text();
            }
            if (!rawText) {
              fileBase64 = await new Promise((resolve, reject) => {
                const rd = new FileReader();
                rd.onload = () => resolve(String(rd.result || ""));
                rd.onerror = () => reject(new Error("Erro ao ler arquivo."));
                rd.readAsDataURL(file);
              });
            }
          }

          const resp = await api(`/api/profiles/${pid}/editais/analyze`, {
            method: "POST",
            body: { title, raw_text: rawText, url, file_name: fileName, file_base64: fileBase64 },
          });
          if (resp.edital) {
            draft.edital = resp.edital;
            draft.showEditalBox = true;
            draft.exam_name = resp.edital.title || draft.exam_name;
            const firstRole = (resp.edital.roles || [])[0];
            if (firstRole) {
              draft.edital.selected_role = firstRole.name;
              draft.target_segment = firstRole.name;
              draft.editalSubjects = [...(firstRole.subjects || [])];
            }
            toast(`Edital lido! ${(resp.edital.roles || []).length} vaga(s) encontrada(s). Escolha sua vaga abaixo.`);
            renderWizardStep();
          }
        } catch (err) {
          toast(err.message || "Erro ao analisar edital.", true);
          if (btn) {
            btn.disabled = false;
            btn.textContent = "Ler Edital e Extrair Vagas";
          }
        }
      });
      document.querySelectorAll("[data-wiz-ed-role]").forEach((btn) =>
        btn.addEventListener("click", async () => {
          if (!draft.edital || !state.profile) return;
          const chosen = btn.dataset.wizEdRole;
          const roleObj = (draft.edital.roles || []).find((r) => r.name === chosen);
          draft.edital.selected_role = chosen;
          draft.target_segment = chosen;
          draft.editalSubjects = roleObj ? [...(roleObj.subjects || [])] : [];
          try {
            await api(`/api/profiles/${state.profile.id}/editais/${draft.edital.id}/select-role`, {
              method: "PATCH",
              body: { role_name: chosen, custom_subjects: draft.editalSubjects, create_courses: false },
            });
          } catch {
            // Keep draft subjects
          }
          toast(`Vaga selecionada: ${chosen} (${draft.editalSubjects.length} matérias filtradas)!`);
          renderWizardStep();
        })
      );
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
      state.profile = {
        ...(res.profile || state.profile),
        survey_completed: 1,
        diagnostic_completed: 1,
      };
      try {
        localStorage.setItem(`legacy_survey_done_${pid}`, "1");
      } catch {}
      const trackLabel = formatProfileTracks(state.profile);
      document.getElementById("sidebar-profile-goal").textContent = state.profile.target_segment
        ? `${trackLabel} • ${state.profile.target_segment}`
        : `${trackLabel} • ${state.profile.daily_minutes} min/dia`;

      try {
        const courses = await api(`/api/profiles/${pid}/courses`);
        if (courses.length > 0) {
          await api(`/api/profiles/${pid}/schedule/generate`, {
            method: "POST",
            body: { replace_pending: true, include_reviews: true, interleave_areas: true },
          });
          closeModal();
          toast("Plano personalizado salvo! Este questionário não aparecerá mais automaticamente.");
          if (onDone) await onDone();
          else await switchView("schedule");
        } else {
          closeModal();
          toast("Perfil personalizado salvo! Este questionário não aparecerá mais automaticamente.");
          if (onDone) await onDone();
          else await switchView("telegram");
        }
      } catch {
        closeModal();
        toast("Informações do questionário salvas!");
        if (onDone) await onDone();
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
  concurso: "Concurso",
  vestibular: "Vestibular",
  militar: "Militar",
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
  const allNiches = listData.all_niches || ["enem", "concurso", "vestibular", "militar"];
  const countsByCat = listData.counts_by_category || {};
  if (
    !simState.activeCategory ||
    (simState.activeCategory !== "all" && !simState.profileCategories.includes(simState.activeCategory))
  ) {
    // Default to the first active niche so the screen stays clean and never cluttered
    simState.activeCategory = simState.profileCategories[0] || "enem";
    if (categoryOverride === null && simState.profileCategories.length > 1) {
      return loadSimuladosView(simState.activeCategory);
    }
  }
  simState.presets = presetsData.presets || [];
  simState.memory = listData.memory || [];
  simState.simulados = listData.simulados || [];
  simState.attempts = listData.attempts || [];
  simState.examColors = listData.exam_colors || simState.examColors;
  simState.errorReasons = listData.error_reasons || simState.errorReasons;

  // Render clean Niche Tabs (ENEM | Concurso | Vestibular | Militar) so visualization is never cluttered
  const tabsEl = document.getElementById("sim-niche-tabs");
  if (tabsEl) {
    const cats = simState.profileCategories;
    const nicheBtns = allNiches
      .map((c) => {
        const isEnabled = cats.includes(c);
        const isActive = simState.activeCategory === c;
        const cnt = Number(countsByCat[c] || 0);
        return `
          <button type="button" class="chip chip-sm ${isActive ? "active" : ""}" data-sim-cat="${c}" data-sim-enabled="${isEnabled ? "1" : "0"}" style="${!isEnabled ? "opacity:0.62;border-style:dashed;" : ""}" title="${isEnabled ? `Ver simulados de ${NICHE_LABELS[c]}` : `Clique para ativar o nicho ${NICHE_LABELS[c]} neste perfil`}">
            ${escapeHtml(NICHE_LABELS[c] || c)}${isEnabled ? ` (${cnt})` : " +"}
          </button>`;
      })
      .join("");
    const allBtn =
      cats.length > 1
        ? `<button type="button" class="chip chip-sm ${simState.activeCategory === "all" ? "active" : ""}" data-sim-cat="all" data-sim-enabled="1">Todos Ativos</button>`
        : "";

    tabsEl.innerHTML = `
      ${nicheBtns}
      ${allBtn}
      <div class="row gap-xs wrap" style="margin-left:auto;">
        <button type="button" id="btn-sim-manage-all" class="btn btn-xs btn-secondary">Gerenciar Simulados</button>
        <button type="button" id="btn-sim-edit-niches" class="btn btn-xs btn-ghost">Gerenciar Nichos</button>
      </div>
    `;
    tabsEl.querySelectorAll("[data-sim-cat]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const chosen = btn.dataset.simCat;
        const enabled = btn.dataset.simEnabled === "1";
        if (!enabled) {
          if (!confirm(`Ativar o nicho "${NICHE_LABELS[chosen] || chosen}" neste perfil para organizar e importar simulados dele?`)) {
            return;
          }
          const updatedCats = Array.from(new Set([...cats, chosen]));
          const updatedProf = await api(`/api/profiles/${pid}`, {
            method: "PATCH",
            body: { exam_categories: updatedCats },
          });
          state.profile = updatedProf;
          toast(`Nicho ${NICHE_LABELS[chosen] || chosen} ativado!`);
        }
        await loadSimuladosView(chosen);
      })
    );
    document.getElementById("btn-sim-manage-all")?.addEventListener("click", () => openManageSimuladosModal());
    document.getElementById("btn-sim-edit-niches")?.addEventListener("click", () => openManageSimuladoNichesModal());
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
                s.last_status === "em_andamento"
                  ? `<button class="btn btn-sm btn-ghost" data-sim-redo-card="${s.id}">Refazer do Zero</button>`
                  : ""
              }
              ${
                canCorrect
                  ? `<button class="btn btn-sm btn-secondary" data-sim-correct="${s.last_attempt_id}">
                      ${s.last_corrected ? "Ver Correção" : "Corrigir Simulado"}
                    </button>`
                  : ""
              }
              <button class="btn btn-xs btn-ghost" data-sim-edit="${s.id}">Editar</button>
              <button class="btn btn-xs btn-danger-ghost" data-sim-del="${s.id}">Remover</button>
            </div>
          </div>
        `;
      })
      .join("");

    grid.querySelectorAll("[data-sim-start]").forEach((b) =>
      b.addEventListener("click", () => {
        const simObj = simState.simulados.find((x) => x.id === Number(b.dataset.simStart));
        if (simObj?.last_status === "finalizado") {
          promptRefazerSimulado(simObj.id, simObj.title, Boolean(simObj.pdf_source));
        } else {
          startSimuladoRunner(Number(b.dataset.simStart), false, false);
        }
      })
    );
    grid.querySelectorAll("[data-sim-redo-card]").forEach((b) =>
      b.addEventListener("click", () => {
        const simObj = simState.simulados.find((x) => x.id === Number(b.dataset.simRedoCard));
        if (simObj) promptRefazerSimulado(simObj.id, simObj.title, Boolean(simObj.pdf_source));
      })
    );
    grid.querySelectorAll("[data-sim-correct]").forEach((b) =>
      b.addEventListener("click", () => openSimuladoCorrection(Number(b.dataset.simCorrect)))
    );
    grid.querySelectorAll("[data-sim-edit]").forEach((b) =>
      b.addEventListener("click", () => {
        const simObj = simState.simulados.find((x) => x.id === Number(b.dataset.simEdit));
        if (simObj) openEditSimuladoModal(simObj);
      })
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
            <div class="row gap-xs align-center wrap">
              ${
                a.status === "em_andamento"
                  ? `<button type="button" class="btn btn-xs btn-primary" data-att-continue="${a.simulado_id}">Continuar</button>`
                  : `<button type="button" class="btn btn-xs btn-secondary" data-att-correct="${a.id}">${a.corrected ? "Ver Correção" : "Corrigir"}</button>`
              }
              <button type="button" class="btn btn-xs btn-ghost" data-att-redo="${a.simulado_id}" data-att-title="${escapeHtml(a.simulado_title)}">Refazer</button>
              <button type="button" class="btn btn-xs btn-danger-ghost" data-att-del="${a.id}">Remover</button>
              <span class="badge ${a.status === "finalizado" ? "badge-success" : "badge-warning"}">${a.status === "finalizado" ? "Finalizado" : "Em andamento"}</span>
            </div>
          </div>
        `;
      })
      .join("");
    attEl.querySelectorAll("[data-att-continue]").forEach((b) =>
      b.addEventListener("click", () => startSimuladoRunner(Number(b.dataset.attContinue), false, false))
    );
    attEl.querySelectorAll("[data-att-correct]").forEach((b) =>
      b.addEventListener("click", () => openSimuladoCorrection(Number(b.dataset.attCorrect)))
    );
    attEl.querySelectorAll("[data-att-redo]").forEach((b) =>
      b.addEventListener("click", () => {
        const simId = Number(b.dataset.attRedo);
        const simObj = simState.simulados.find((x) => x.id === simId);
        promptRefazerSimulado(simId, b.dataset.attTitle || simObj?.title || "Simulado", Boolean(simObj?.pdf_source));
      })
    );
    attEl.querySelectorAll("[data-att-del]").forEach((b) =>
      b.addEventListener("click", async () => {
        if (!confirm("Remover esta tentativa do histórico? O simulado importado continua salvo para refazer quando quiser.")) return;
        await api(`/api/profiles/${pid}/simulados/attempts/${b.dataset.attDel}`, { method: "DELETE" });
        toast("Tentativa removida do histórico.");
        await loadSimuladosView();
      })
    );
  }
}

function promptRefazerSimulado(simuladoId, title = "Simulado", hasPdf = false) {
  if (!hasPdf) {
    startSimuladoRunner(simuladoId, true, false);
    return;
  }
  openModal(
    `Refazer Simulado — ${title}`,
    `
    <div class="stack gap-md">
      <p class="muted" style="margin:0;font-size:0.88rem;">
        Você vai iniciar uma nova tentativa zerada usando o <strong>mesmo PDF já importado</strong> (sem precisar reimportar). Deseja limpar os rabiscos/marcações anteriores no PDF?
      </p>
      <div class="form-actions wrap">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="button" id="btn-refazer-keep" class="btn btn-secondary">Refazer mantendo marcações</button>
        <button type="button" id="btn-refazer-clean" class="btn btn-primary">Refazer com PDF limpo</button>
      </div>
    </div>
    `
  );
  document.getElementById("btn-refazer-keep")?.addEventListener("click", () => {
    closeModal();
    startSimuladoRunner(simuladoId, true, false);
  });
  document.getElementById("btn-refazer-clean")?.addEventListener("click", () => {
    closeModal();
    startSimuladoRunner(simuladoId, true, true);
  });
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

function openManageSimuladoNichesModal() {
  if (!state.profile) return;
  const pid = state.profile.id;
  const active = new Set(simState.profileCategories || ["enem"]);
  const allNiches = [
    { key: "enem", label: "ENEM", desc: "Dia 1, Dia 2 e Simulados Completos do ENEM" },
    { key: "concurso", label: "Concurso", desc: "Provas Objetivas, FGV, FCC, Cebraspe/CESPE e Concursos Públicos" },
    { key: "vestibular", label: "Vestibular", desc: "FUVEST, UNICAMP, UNESP, UERJ, UFRGS, UFPR, FAMERP e tradicionais" },
    { key: "militar", label: "Militar", desc: "ITA, IME, AFA, EsPCEx, EFOMM, Escola Naval, EPCAR, ESA, EEAR" },
  ];

  openModal(
    "Gerenciar Nichos de Simulados",
    `
    <form id="form-sim-niches-mgr" class="form-grid">
      <p class="muted" style="margin:0;font-size:0.84rem;">Marque quais nichos você quer manter visíveis e ativos na aba de Simulados:</p>
      <div class="stack gap-xs">
        ${allNiches
          .map(
            (n) => `
          <label class="card" style="padding:10px 12px;display:flex;align-items:flex-start;gap:10px;cursor:pointer;">
            <input type="checkbox" class="sim-niche-cb" value="${n.key}" ${active.has(n.key) ? "checked" : ""} style="margin-top:3px;" />
            <div>
              <strong>${n.label}</strong>
              <div class="muted" style="font-size:0.78rem;">${n.desc}</div>
            </div>
          </label>`
          )
          .join("")}
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">Salvar Nichos</button>
      </div>
    </form>
    `
  );

  document.getElementById("form-sim-niches-mgr")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const chosen = Array.from(document.querySelectorAll(".sim-niche-cb:checked")).map((cb) => cb.value);
    if (!chosen.length) {
      toast("Selecione pelo menos 1 nicho de simulados.", true);
      return;
    }
    const updatedProf = await api(`/api/profiles/${pid}`, {
      method: "PATCH",
      body: { exam_categories: chosen },
    });
    state.profile = updatedProf;
    closeModal();
    toast("Nichos de simulados atualizados!");
    await loadSimuladosView(chosen.includes(simState.activeCategory) ? simState.activeCategory : chosen[0]);
  });
}

function openEditSimuladoModal(sim, onSaved = null) {
  if (!state.profile || !sim) return;
  const pid = state.profile.id;
  const allNiches = ["enem", "concurso", "vestibular", "militar"];
  const colors = simState.examColors?.length ? simState.examColors : ["Única", "Azul", "Amarela", "Rosa", "Branca", "Cinza", "Verde"];

  openModal(
    "Editar Simulado",
    `
    <form id="form-sim-edit" class="form-grid">
      <label>Título do Simulado
        <input type="text" id="se-title" class="input" required value="${escapeHtml(sim.title || "")}" />
      </label>
      <div class="grid-2">
        <label>Nicho
          <select id="se-cat" class="input">
            ${allNiches
              .map(
                (c) => `<option value="${c}" ${String(sim.exam_category || "enem").toLowerCase() === c ? "selected" : ""}>${escapeHtml(NICHE_LABELS[c] || c)}</option>`
              )
              .join("")}
          </select>
        </label>
        <label>Cor do Caderno
          <select id="se-color" class="input">
            ${colors
              .map(
                (cl) => `<option value="${escapeHtml(cl)}" ${(sim.exam_color || "Única") === cl ? "selected" : ""}>${escapeHtml(cl)}</option>`
              )
              .join("")}
          </select>
        </label>
      </div>
      <label>Modelo / Nome da Prova
        <input type="text" id="se-type" class="input" required value="${escapeHtml(sim.exam_type || "")}" />
      </label>
      <div class="grid-2">
        <label>Total de Questões
          <input type="number" id="se-qty" class="input" min="1" max="500" value="${Number(sim.total_questions || 90)}" />
        </label>
        <label>Duração (minutos)
          <input type="number" id="se-dur" class="input" min="5" max="1440" value="${Number(sim.duration_minutes || 300)}" />
        </label>
      </div>
      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" class="btn btn-primary">Salvar Alterações</button>
      </div>
    </form>
    `
  );

  document.getElementById("form-sim-edit")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const newCat = document.getElementById("se-cat").value;
    if (!simState.profileCategories.includes(newCat)) {
      const updatedCats = Array.from(new Set([...simState.profileCategories, newCat]));
      state.profile = await api(`/api/profiles/${pid}`, {
        method: "PATCH",
        body: { exam_categories: updatedCats },
      });
    }
    await api(`/api/profiles/${pid}/simulados/${sim.id}`, {
      method: "PATCH",
      body: {
        title: document.getElementById("se-title").value.trim(),
        exam_category: newCat,
        exam_type: document.getElementById("se-type").value.trim(),
        exam_color: document.getElementById("se-color").value,
        total_questions: Number(document.getElementById("se-qty").value) || 90,
        duration_minutes: Number(document.getElementById("se-dur").value) || 300,
      },
    });
    closeModal();
    toast("Simulado atualizado!");
    await loadSimuladosView(newCat);
    if (typeof onSaved === "function") onSaved();
  });
}

async function openManageSimuladosModal() {
  if (!state.profile) return;
  const pid = state.profile.id;
  const data = await api(`/api/profiles/${pid}/simulados`);
  const allSims = data.simulados || [];

  openModal(
    `Gerenciar Simulados (${allSims.length})`,
    `
    <div class="stack gap-md" style="max-height:74vh;overflow-y:auto;">
      <div class="row space-between align-center wrap gap-xs">
        <input type="text" id="sim-mgr-search" class="input input-sm" style="flex:1 1 220px;" placeholder="Filtrar por título, prova ou nicho..." />
        <button type="button" id="btn-sim-mgr-new" class="btn btn-primary btn-sm">+ Novo Simulado</button>
      </div>
      <div id="sim-mgr-list" class="stack gap-sm"></div>
    </div>
    `,
    true
  );

  function renderMgrList(filterText = "") {
    const q = filterText.trim().toLowerCase();
    const filtered = allSims.filter((s) => {
      if (!q) return true;
      const hay = `${s.title} ${s.exam_type} ${NICHE_LABELS[s.exam_category] || s.exam_category}`.toLowerCase();
      return hay.includes(q);
    });
    const listEl = document.getElementById("sim-mgr-list");
    if (!listEl) return;
    if (!filtered.length) {
      listEl.innerHTML = `<div class="card muted" style="padding:18px;text-align:center;">Nenhum simulado encontrado.</div>`;
      return;
    }

    const order = ["enem", "concurso", "vestibular", "militar"];
    const groupedHtml = order
      .map((niche) => {
        const group = filtered.filter((s) => String(s.exam_category || "enem").toLowerCase() === niche);
        if (!group.length) return "";
        return `
          <div class="stack gap-xs">
            <strong style="font-size:0.84rem;color:var(--muted);text-transform:uppercase;letter-spacing:0.05em;">${escapeHtml(NICHE_LABELS[niche] || niche)} (${group.length})</strong>
            ${group
              .map(
                (s) => `
              <div class="card" style="padding:10px 12px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
                <div style="min-width:180px;flex:1;">
                  <strong style="font-size:0.9rem;">${escapeHtml(s.title)}</strong>
                  <div class="muted" style="font-size:0.76rem;">
                    ${escapeHtml(s.exam_type)} • ${s.total_questions} q. • ${formatDurationLabel(s.duration_minutes)}${s.exam_color && s.exam_color !== "Única" ? ` • Caderno ${escapeHtml(s.exam_color)}` : ""}
                  </div>
                </div>
                <div class="row gap-xs wrap">
                  <button type="button" class="btn btn-xs btn-secondary" data-mgr-edit="${s.id}">Editar</button>
                  <button type="button" class="btn btn-xs btn-ghost" data-mgr-redo="${s.id}">Refazer</button>
                  <button type="button" class="btn btn-xs btn-danger-ghost" data-mgr-del="${s.id}">Remover</button>
                </div>
              </div>`
              )
              .join("")}
          </div>
        `;
      })
      .join("");

    listEl.innerHTML = groupedHtml;
    const byId = Object.fromEntries(allSims.map((s) => [s.id, s]));

    listEl.querySelectorAll("[data-mgr-edit]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const s = byId[Number(btn.dataset.mgrEdit)];
        if (s) openEditSimuladoModal(s);
      })
    );
    listEl.querySelectorAll("[data-mgr-redo]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const s = byId[Number(btn.dataset.mgrRedo)];
        if (s) {
          closeModal();
          promptRefazerSimulado(s.id, s.title, Boolean(s.pdf_source));
        }
      })
    );
    listEl.querySelectorAll("[data-mgr-del]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const s = byId[Number(btn.dataset.mgrDel)];
        if (!s || !confirm(`Remover "${s.title}" e todas as suas tentativas?`)) return;
        await api(`/api/profiles/${pid}/simulados/${s.id}`, { method: "DELETE" });
        const idx = allSims.findIndex((x) => x.id === s.id);
        if (idx >= 0) allSims.splice(idx, 1);
        toast("Simulado removido.");
        renderMgrList(document.getElementById("sim-mgr-search")?.value || "");
        await loadSimuladosView();
      })
    );
  }

  renderMgrList("");
  document.getElementById("sim-mgr-search")?.addEventListener("input", (e) => renderMgrList(e.target.value));
  document.getElementById("btn-sim-mgr-new")?.addEventListener("click", () => {
    closeModal();
    document.getElementById("btn-sim-new")?.click();
  });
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

async function startSimuladoRunner(simuladoId, forceNew = false, clearAnnotations = false) {
  const pid = state.profile.id;
  const res = await api(`/api/profiles/${pid}/simulados/${simuladoId}/start`, {
    method: "POST",
    body: { force_new: Boolean(forceNew), clear_annotations: Boolean(clearAnnotations) },
  });
  simState.activeSim = res.simulado;
  simState.activeAttempt = res.attempt;
  simState.elapsedSec = Number(res.attempt.elapsed_seconds || 0);
  simState.answers = { ...(res.attempt.answers || {}) };
  simState.flagged = new Set(res.attempt.flagged || []);
  simState.isPaused = true;
  simState.pdfDoc = null;
  simState.pdfPage = 1;

  const isList = (simState.activeSim?.kind || "simulado") === "lista_exercicios";
  // Ensure the shared runner host view (#view-simulados) is active
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.getElementById("view-simulados").classList.add("active");
  document.querySelectorAll(".nav-item").forEach((n) =>
    n.classList.toggle("active", n.dataset.view === (isList ? "exercise-lists" : "simulados"))
  );
  state.currentView = isList ? "exercise-lists" : "simulados";

  document.getElementById("simulados-home").classList.add("hidden");
  document.getElementById("simulado-correction")?.classList.add("hidden");
  document.getElementById("simulado-runner").classList.remove("hidden");
  const exitBtn = document.getElementById("btn-sim-exit");
  if (exitBtn) exitBtn.textContent = isList ? "← Voltar às Listas" : "← Sair do Simulado";
  const finBtn = document.getElementById("btn-sim-finish");
  if (finBtn) finBtn.textContent = isList ? "Finalizar Lista" : "Finalizar Prova";
  document.getElementById("sim-run-type").textContent = isList
    ? (simState.activeSim.subject || "Lista de Exercícios")
    : simState.activeSim.exam_type;
  const colorVal = simState.activeAttempt.exam_color || simState.activeSim.exam_color || "Única";
  const colorEl = document.getElementById("sim-run-color");
  if (colorEl) {
    colorEl.textContent = isList ? `${simState.activeSim.total_questions} questões` : `Caderno: ${colorVal}`;
  }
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
    toast(`${simState.activeSim?.kind === "lista_exercicios" ? "Lista finalizada" : "Prova finalizada"} (${formatHMS(res.elapsed_seconds)}) • Gabarito salvo!`);
    if (afterAction === "correct") {
      await openSimuladoCorrection(attemptId);
    } else if (simState.activeSim?.kind === "lista_exercicios") {
      await switchView("exercise-lists");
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

  const isList = (details?.simulado?.kind || "simulado") === "lista_exercicios";
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.getElementById("view-simulados").classList.add("active");
  document.querySelectorAll(".nav-item").forEach((n) =>
    n.classList.toggle("active", n.dataset.view === (isList ? "exercise-lists" : "simulados"))
  );
  state.currentView = isList ? "exercise-lists" : "simulados";

  document.getElementById("simulados-home").classList.add("hidden");
  document.getElementById("simulado-runner").classList.add("hidden");
  document.getElementById("simulado-correction").classList.remove("hidden");
  const backBtn = document.getElementById("btn-corr-back");
  if (backBtn) backBtn.textContent = isList ? "← Voltar às Listas" : "← Voltar aos Simulados";

  // Auto-select "Extrair deste PDF" when a PDF has an embedded/detected answer key and isn't corrected yet
  if (!details.attempt?.corrected && details.simulado?.pdf_source && details.simulado?.has_answer_key) {
    simState.corrKeySource = "self_pdf";
    document.querySelectorAll("#corr-source-tabs [data-key-src]").forEach((b) =>
      b.classList.toggle("active", b.dataset.keySrc === "self_pdf")
    );
    ["text", "self_pdf", "url", "local", "telegram"].forEach((s) => {
      document.getElementById(`corr-src-${s}`)?.classList.toggle("hidden", s !== "self_pdf");
    });
  }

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
  document.getElementById("btn-corr-back")?.addEventListener("click", () => {
    if (simState.correctionData?.simulado?.kind === "lista_exercicios") {
      switchView("exercise-lists");
    } else {
      loadSimuladosView();
    }
  });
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
      ["text", "self_pdf", "url", "local", "telegram"].forEach((s) => {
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
    if (simState.activeSim?.kind === "lista_exercicios") {
      await switchView("exercise-lists");
    } else {
      await loadSimuladosView();
    }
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

  // Listas de Exercícios (PDF)
  document.getElementById("btn-exlist-new")?.addEventListener("click", () => showNewExerciseListModal(null, "local"));
  document.getElementById("btn-exlist-import-url")?.addEventListener("click", () => showNewExerciseListModal(null, "url"));
  document.getElementById("btn-exlist-import-tg")?.addEventListener("click", () => showNewExerciseListModal(null, "telegram"));
}

// ---------------------------------------------------------------------------
// 6. Listas de Exercícios (PDFs do Telegram, Local ou Internet + Desenho + Gabarito + Revisão)
// ---------------------------------------------------------------------------

const exListState = {
  activeSubject: "",
  lists: [],
  subjects: [],
  attempts: [],
};

async function loadExerciseListsView(subjectOverride = null) {
  if (!state.profile) return;
  stopSimuladoTimer();
  await releaseSimuladoResources();

  if (subjectOverride !== null) {
    exListState.activeSubject = subjectOverride;
  }

  const pid = state.profile.id;
  const q = exListState.activeSubject ? `?subject=${encodeURIComponent(exListState.activeSubject)}` : "";
  const data = await api(`/api/profiles/${pid}/exercise-lists${q}`);
  exListState.lists = data.lists || [];
  exListState.subjects = data.subjects || [];
  exListState.attempts = data.attempts || [];

  const tabsEl = document.getElementById("exlist-subject-tabs");
  if (tabsEl) {
    tabsEl.innerHTML = `
      <button type="button" class="chip chip-sm ${!exListState.activeSubject ? "active" : ""}" data-exlist-subj="">
        Todas (${data.all_count || 0})
      </button>
      ${exListState.subjects
        .map(
          (s) => `
          <button type="button" class="chip chip-sm ${exListState.activeSubject === s ? "active" : ""}" data-exlist-subj="${escapeHtml(s)}">
            ${escapeHtml(s)}
          </button>`
        )
        .join("")}
    `;
    tabsEl.querySelectorAll("[data-exlist-subj]").forEach((btn) =>
      btn.addEventListener("click", () => loadExerciseListsView(btn.dataset.exlistSubj))
    );
  }

  const grid = document.getElementById("exlists-grid");
  if (grid) {
    if (!exListState.lists.length) {
      grid.innerHTML = `
        <div class="card" style="grid-column:1/-1;text-align:center;padding:26px;">
          <h3 style="margin-top:0;">Nenhuma lista de exercícios importada ainda</h3>
          <p class="muted" style="margin:0;">Importe qualquer lista em PDF do <strong>Telegram</strong>, do seu <strong>PC</strong> ou de uma <strong>URL da Internet</strong>. O app reconhece as questões e o gabarito automaticamente, permite desenhar e calcular em cima do PDF, corrigir e mandar os erros para a Revisão Espaçada.</p>
        </div>
      `;
    } else {
      const srcLabels = { url: "Internet (URL)", telegram: "Telegram", local: "PC Local" };
      grid.innerHTML = exListState.lists
        .map((lst) => {
          const scoreInfo =
            lst.last_corrected && lst.last_graded_count > 0
              ? `Corrigida: ${lst.last_correct_count}/${lst.last_graded_count} (${Math.round((lst.last_correct_count / lst.last_graded_count) * 100)}%)`
              : lst.last_status === "finalizado"
              ? `Finalizada (${formatHMS(lst.last_elapsed_seconds || 0)}) • Aguardando correção`
              : lst.last_status === "em_andamento"
              ? `Em andamento (${formatHMS(lst.last_elapsed_seconds || 0)})`
              : "Não iniciada";
          const canCorrect = lst.last_status === "finalizado" && lst.last_attempt_id;
          return `
            <div class="area-card">
              <div class="row space-between align-center">
                <div class="row gap-xs align-center wrap">
                  <span class="badge badge-success">${escapeHtml(lst.subject || "Lista de Exercícios")}</span>
                  ${lst.has_answer_key ? `<span class="badge">Gabarito detectado</span>` : ""}
                </div>
                <span class="muted" style="font-size:0.78rem;">${lst.total_questions} q.</span>
              </div>
              <h3>${escapeHtml(lst.title)}</h3>
              <div class="muted" style="font-size:0.82rem;margin-bottom:10px;">
                ${lst.pdf_source ? `PDF (${srcLabels[lst.pdf_source] || lst.pdf_source})` : "Somente cartão-resposta"} • ${scoreInfo}
              </div>
              <div class="course-card-footer wrap">
                <button class="btn btn-sm btn-primary" data-exlist-start="${lst.id}">
                  ${lst.last_status === "em_andamento" ? "Continuar Lista" : lst.last_status === "finalizado" ? "Refazer" : "Resolver Lista"}
                </button>
                ${
                  canCorrect
                    ? `<button class="btn btn-sm btn-secondary" data-exlist-correct="${lst.last_attempt_id}">
                        ${lst.last_corrected ? "Ver Correção" : "Corrigir Lista"}
                      </button>`
                    : ""
                }
                ${
                  lst.pdf_source
                    ? `<button class="btn btn-xs btn-ghost" data-exlist-detect="${lst.id}" title="Reconhecer quantidade de questões e gabarito no PDF">Reconhecer PDF</button>`
                    : ""
                }
                <button class="btn btn-xs btn-danger-ghost" data-exlist-del="${lst.id}">Remover</button>
              </div>
            </div>
          `;
        })
        .join("");

      grid.querySelectorAll("[data-exlist-start]").forEach((b) =>
        b.addEventListener("click", () => {
          const lst = exListState.lists.find((x) => x.id === Number(b.dataset.exlistStart));
          if (lst?.last_status === "finalizado") {
            promptRefazerSimulado(lst.id, lst.title, Boolean(lst.pdf_source));
          } else {
            startSimuladoRunner(Number(b.dataset.exlistStart), false, false);
          }
        })
      );
      grid.querySelectorAll("[data-exlist-correct]").forEach((b) =>
        b.addEventListener("click", () => openSimuladoCorrection(Number(b.dataset.exlistCorrect)))
      );
      grid.querySelectorAll("[data-exlist-detect]").forEach((b) =>
        b.addEventListener("click", async () => {
          b.disabled = true;
          b.textContent = "Reconhecendo...";
          try {
            const r = await api(`/api/profiles/${pid}/exercise-lists/${b.dataset.exlistDetect}/detect-pdf`, { method: "POST" });
            toast(
              `PDF reconhecido: ${r.detected_questions || r.list?.total_questions || "?"} questões` +
                (r.detected_subject ? ` • ${r.detected_subject}` : "") +
                (r.has_embedded_answer_key ? ` • Gabarito encontrado (${r.answer_key_count} itens)!` : "")
            );
            await loadExerciseListsView();
          } catch (err) {
            toast(err.message || "Não foi possível reconhecer o PDF.", true);
            b.disabled = false;
            b.textContent = "Reconhecer PDF";
          }
        })
      );
      grid.querySelectorAll("[data-exlist-del]").forEach((b) =>
        b.addEventListener("click", async () => {
          if (!confirm("Remover esta lista de exercícios e suas tentativas?")) return;
          await api(`/api/profiles/${pid}/simulados/${b.dataset.exlistDel}`, { method: "DELETE" });
          toast("Lista removida.");
          await loadExerciseListsView();
        })
      );
    }
  }

  const attEl = document.getElementById("exlist-attempts-list");
  if (attEl) {
    if (!exListState.attempts.length) {
      attEl.innerHTML = `<p class="muted">Nenhuma lista resolvida ainda.</p>`;
    } else {
      attEl.innerHTML = exListState.attempts
        .map((a) => {
          const acc =
            a.corrected && a.graded_count > 0
              ? `${a.correct_count}/${a.graded_count} (${Math.round((a.correct_count / a.graded_count) * 100)}%)`
              : a.status === "finalizado"
              ? "Gabarito salvo • Não corrigida"
              : "Em andamento";
          return `
            <div class="list-row">
              <div>
                <div class="row-title">${escapeHtml(a.simulado_title)}</div>
                <div class="row-meta">
                  ${a.simulado_subject ? `<span class="badge">${escapeHtml(a.simulado_subject)}</span>` : ""}
                  <span>Tempo: <strong>${formatHMS(a.elapsed_seconds)}</strong></span>
                  <span>• ${acc}</span>
                </div>
              </div>
              <div class="row gap-xs align-center wrap">
                ${
                  a.status === "em_andamento"
                    ? `<button type="button" class="btn btn-xs btn-primary" data-exatt-cont="${a.simulado_id}">Continuar</button>`
                    : `<button type="button" class="btn btn-xs btn-secondary" data-exatt-corr="${a.id}">${a.corrected ? "Ver Correção" : "Corrigir"}</button>`
                }
                <button type="button" class="btn btn-xs btn-ghost" data-exatt-redo="${a.simulado_id}" data-exatt-title="${escapeHtml(a.simulado_title)}">Refazer</button>
                <button type="button" class="btn btn-xs btn-danger-ghost" data-exatt-del="${a.id}">Remover</button>
                <span class="badge ${a.status === "finalizado" ? "badge-success" : "badge-warning"}">${a.status === "finalizado" ? "Finalizada" : "Em andamento"}</span>
              </div>
            </div>
          `;
        })
        .join("");

      attEl.querySelectorAll("[data-exatt-cont]").forEach((b) =>
        b.addEventListener("click", () => startSimuladoRunner(Number(b.dataset.exattCont), false, false))
      );
      attEl.querySelectorAll("[data-exatt-corr]").forEach((b) =>
        b.addEventListener("click", () => openSimuladoCorrection(Number(b.dataset.exattCorr)))
      );
      attEl.querySelectorAll("[data-exatt-redo]").forEach((b) =>
        b.addEventListener("click", () => {
          const id = Number(b.dataset.exattRedo);
          const lst = exListState.lists.find((x) => x.id === id);
          promptRefazerSimulado(id, b.dataset.exattTitle || lst?.title || "Lista", Boolean(lst?.pdf_source));
        })
      );
      attEl.querySelectorAll("[data-exatt-del]").forEach((b) =>
        b.addEventListener("click", async () => {
          if (!confirm("Remover esta tentativa do histórico? A lista em PDF continua salva para refazer.")) return;
          await api(`/api/profiles/${pid}/simulados/attempts/${b.dataset.exattDel}`, { method: "DELETE" });
          toast("Tentativa removida.");
          await loadExerciseListsView();
        })
      );
    }
  }
}

async function showNewExerciseListModal(tgPrefill = null, defaultSource = "local") {
  if (!state.profile) return;
  const pid = state.profile.id;
  const srcInit = tgPrefill?.pdf_source || defaultSource || "local";

  openModal(
    "Importar Lista de Exercícios (.pdf)",
    `
    <form id="form-new-exlist" class="form-grid">
      <label>Nome da Lista
        <input type="text" id="exl-title" class="input" required value="${escapeHtml(tgPrefill?.title || "")}" placeholder="Ex: Lista 03 — Dinâmica e Leis de Newton" />
      </label>

      <div class="form-row-2">
        <label>Disciplina (opcional — detectada automaticamente do PDF)
          <input type="text" id="exl-subject" class="input" placeholder="Ex: Física, Matemática, Química..." />
        </label>
        <label>Nº de Questões (ajustado ao reconhecer o PDF)
          <input type="number" id="exl-questions" class="input" min="1" max="500" value="20" />
        </label>
      </div>

      <label>Origem do PDF da Lista
        <select id="exl-src" class="input">
          <option value="local" ${srcInit === "local" ? "selected" : ""}>Arquivo PDF Local (PC)</option>
          <option value="url" ${srcInit === "url" ? "selected" : ""}>Link da Internet (URL .pdf)</option>
          <option value="telegram" ${srcInit === "telegram" ? "selected" : ""}>Telegram (Canal / Supergrupo com Tópicos)</option>
          <option value="" ${!srcInit ? "selected" : ""}>Sem PDF (somente cartão-resposta)</option>
        </select>
      </label>

      <div id="exl-path-wrap" class="${srcInit === "local" || srcInit === "url" ? "" : "hidden"}">
        <label id="exl-path-label">${srcInit === "url" ? "URL do PDF da Lista" : "Caminho completo do PDF no PC"}
          <input type="text" id="exl-path" class="input" value="${escapeHtml(tgPrefill?.pdf_path || "")}" placeholder="${srcInit === "url" ? "https://.../lista.pdf" : "/home/usuario/Documentos/lista.pdf"}" />
        </label>
      </div>

      <div id="exl-tg-wrap" class="stack gap-xs ${srcInit === "telegram" ? "" : "hidden"}" style="padding:10px;border:1px solid var(--border);border-radius:10px;background:var(--bg-elevated);">
        ${
          tgPrefill?.pdf_chat_id
            ? `<div class="muted" style="font-size:0.82rem;">PDF selecionado do Telegram: <strong>${escapeHtml(tgPrefill.title)}</strong> (msg #${tgPrefill.pdf_message_id})</div>`
            : `
            <div class="row gap-xs wrap">
              <button type="button" id="btn-exl-tg-load" class="btn btn-xs btn-secondary">Carregar Grupos / Canais do Telegram</button>
            </div>
            <select id="exl-tg-dialog" class="input input-sm hidden"></select>
            <select id="exl-tg-topic" class="input input-sm hidden"></select>
            <select id="exl-tg-pdf" class="input input-sm hidden"></select>
            `
        }
        <input type="hidden" id="exl-tg-chat" value="${escapeHtml(tgPrefill?.pdf_chat_id || "")}" />
        <input type="hidden" id="exl-tg-msg" value="${escapeHtml(tgPrefill?.pdf_message_id || "")}" />
        <input type="hidden" id="exl-tg-size" value="${escapeHtml(tgPrefill?.pdf_size || 0)}" />
      </div>

      <label style="display:flex;align-items:center;gap:8px;font-size:0.82rem;cursor:pointer;">
        <input type="checkbox" id="exl-auto-detect" checked />
        <span>Reconhecer automaticamente quantidade de questões, matéria e gabarito embutido no PDF (fica oculto até corrigir)</span>
      </label>

      <div class="form-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">Cancelar</button>
        <button type="submit" id="btn-exl-submit" class="btn btn-primary">Importar e Salvar Lista</button>
      </div>
    </form>
    `
  );

  const srcSel = document.getElementById("exl-src");
  const pathWrap = document.getElementById("exl-path-wrap");
  const pathLbl = document.getElementById("exl-path-label");
  const pathInp = document.getElementById("exl-path");
  const tgWrap = document.getElementById("exl-tg-wrap");

  const syncSourceUI = () => {
    const v = srcSel.value;
    pathWrap.classList.toggle("hidden", !(v === "local" || v === "url"));
    tgWrap.classList.toggle("hidden", v !== "telegram");
    if (v === "url") {
      pathLbl.childNodes[0].textContent = "URL do PDF da Lista\n          ";
      pathInp.placeholder = "https://.../lista-de-exercicios.pdf";
    } else if (v === "local") {
      pathLbl.childNodes[0].textContent = "Caminho completo do PDF no PC\n          ";
      pathInp.placeholder = "/home/usuario/Documentos/lista.pdf";
    }
  };
  srcSel.addEventListener("change", syncSourceUI);

  // Inline Telegram supergroup -> topic -> PDF picker
  let tgDialogsCache = [];
  const loadTgBtn = document.getElementById("btn-exl-tg-load");
  const dlgSel = document.getElementById("exl-tg-dialog");
  const topSel = document.getElementById("exl-tg-topic");
  const pdfSel = document.getElementById("exl-tg-pdf");

  async function loadPdfOptions(chatId, topicId = null) {
    pdfSel.classList.remove("hidden");
    pdfSel.innerHTML = `<option value="">Carregando PDFs...</option>`;
    const q = topicId ? `?topic_id=${topicId}&limit=300` : `?limit=300`;
    const media = await api(`/api/profiles/${pid}/telegram/dialogs/${encodeURIComponent(chatId)}/media${q}`);
    const pdfs = media.filter((m) => m.media_kind === "pdf" || String(m.filename || "").toLowerCase().endsWith(".pdf"));
    pdfSel.innerHTML =
      `<option value="">Escolha o PDF da lista (${pdfs.length} encontrado(s))...</option>` +
      pdfs
        .map(
          (m) =>
            `<option value="${m.message_id}" data-title="${escapeHtml(m.title || m.filename || "")}" data-size="${m.file_size || 0}">${escapeHtml(m.filename || m.title)}</option>`
        )
        .join("");
  }

  loadTgBtn?.addEventListener("click", async () => {
    loadTgBtn.disabled = true;
    loadTgBtn.textContent = "Carregando...";
    try {
      const dialogs = await api(`/api/profiles/${pid}/telegram/dialogs`);
      tgDialogsCache = dialogs || [];
      dlgSel.innerHTML =
        `<option value="">Escolha o canal ou supergrupo (${tgDialogsCache.length})...</option>` +
        tgDialogsCache
          .map((d) => `<option value="${escapeHtml(d.chat_id)}" data-forum="${d.is_forum ? "1" : "0"}">${d.is_forum ? "[Fórum] " : ""}${escapeHtml(d.name || d.title || d.chat_id)}</option>`)
          .join("");
      dlgSel.classList.remove("hidden");
    } catch (err) {
      toast(err.message || "Conecte o Telegram primeiro na aba Telegram (Nuvem).", true);
    } finally {
      loadTgBtn.disabled = false;
      loadTgBtn.textContent = "Recarregar Grupos / Canais";
    }
  });

  dlgSel?.addEventListener("change", async () => {
    const chatId = dlgSel.value;
    document.getElementById("exl-tg-chat").value = chatId;
    document.getElementById("exl-tg-msg").value = "";
    topSel.classList.add("hidden");
    pdfSel.classList.add("hidden");
    if (!chatId) return;
    const isForum = dlgSel.selectedOptions[0]?.dataset.forum === "1";
    if (isForum) {
      topSel.classList.remove("hidden");
      topSel.innerHTML = `<option value="">Carregando tópicos...</option>`;
      const topics = await api(`/api/profiles/${pid}/telegram/dialogs/${encodeURIComponent(chatId)}/topics`);
      topSel.innerHTML =
        `<option value="">Escolha o tópico (${topics.length})...</option>` +
        topics.map((t) => `<option value="${t.topic_id}">${escapeHtml(t.title)}</option>`).join("");
    } else {
      await loadPdfOptions(chatId, null);
    }
  });

  topSel?.addEventListener("change", async () => {
    const chatId = dlgSel.value;
    const tid = topSel.value;
    if (!chatId || !tid) return;
    await loadPdfOptions(chatId, Number(tid));
  });

  pdfSel?.addEventListener("change", () => {
    const opt = pdfSel.selectedOptions[0];
    document.getElementById("exl-tg-msg").value = pdfSel.value || "";
    document.getElementById("exl-tg-size").value = opt?.dataset.size || "0";
    const titleInp = document.getElementById("exl-title");
    if (titleInp && !titleInp.value.trim() && opt?.dataset.title) {
      titleInp.value = opt.dataset.title.replace(/\.pdf$/i, "");
    }
  });

  if (srcInit === "telegram" && !tgPrefill?.pdf_chat_id) {
    loadTgBtn?.click();
  }

  document.getElementById("form-new-exlist").addEventListener("submit", async (e) => {
    e.preventDefault();
    const src = srcSel.value;
    const body = {
      title: document.getElementById("exl-title").value.trim(),
      subject: document.getElementById("exl-subject").value.trim(),
      total_questions: Number(document.getElementById("exl-questions").value) || 20,
      duration_minutes: 90,
      pdf_source: src,
      pdf_path: src === "local" || src === "url" ? pathInp.value.trim() : "",
      pdf_chat_id: src === "telegram" ? document.getElementById("exl-tg-chat").value.trim() : "",
      pdf_message_id: src === "telegram" && document.getElementById("exl-tg-msg").value ? Number(document.getElementById("exl-tg-msg").value) : null,
      pdf_size: src === "telegram" ? Number(document.getElementById("exl-tg-size").value || 0) : 0,
      auto_detect_pdf: Boolean(document.getElementById("exl-auto-detect")?.checked),
    };
    if (src === "telegram" && (!body.pdf_chat_id || !body.pdf_message_id)) {
      toast("Selecione o grupo/tópico e o arquivo PDF da lista no Telegram.", true);
      return;
    }
    const subBtn = document.getElementById("btn-exl-submit");
    subBtn.disabled = true;
    subBtn.textContent = "Importando e reconhecendo PDF...";
    try {
      const created = await api(`/api/profiles/${pid}/exercise-lists`, { method: "POST", body });
      closeModal();
      const det = created.detection || {};
      const detMsg = det.detected_questions
        ? ` • ${det.detected_questions} questões detectadas` + (det.has_embedded_answer_key ? " + gabarito reconhecido!" : "")
        : "";
      toast(`Lista "${created.title}" importada${detMsg}!`);
      await switchView("exercise-lists");
    } catch (err) {
      toast(err.message || "Erro ao importar lista.", true);
      subBtn.disabled = false;
      subBtn.textContent = "Importar e Salvar Lista";
    }
  });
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
  loadExerciseListsView,
  showNewExerciseListModal,
  openSimuladoCorrection,
  openFlashcardsStudyModal,
  showGenerateFlashcardsModal,
  openLessonFlashcardsHub,
  bindExtrasEvents,
};

bindExtrasEvents();
