class BulkFeedbackView {
  constructor() {
    this.context = "";
    this.rows = new Map();
    this.global = {};
    this.dirty = new Set();
    this.writeQueue = Promise.resolve();
    this.timer = null;
    this.submitting = false;
    this.discarding = false;
    this.justSaved = new Set();
    this.storageError = "";
    this.resultMessage = "Only entered rows will be published. Unconfirmed submissions remain in this browser.";
  }

  scope() {
    return state.bootstrap?.user?.id || state.identity;
  }

  prefix() {
    return ["feedback-v1", this.scope(), this.cohortId, this.assignmentId].join("|") + "|";
  }

  key(learnerId) {
    return this.prefix() + learnerId;
  }

  assignments() {
    return state.bootstrap.assignments.filter((a) => a.cohort_id === this.cohortId);
  }

  learners() {
    return state.bootstrap.learners.filter((a) => a.cohort_id === this.cohortId)
      .filter((a, i, all) => all.findIndex((b) => b.id === a.id) === i);
  }

  async render() {
    if (state.bootstrap?.user?.role !== "tutor") return;
    if (state.mode !== "demo") {
      $("app").innerHTML = '<section class="page-heading"><h1>Class feedback</h1><p>Browser draft storage requires College approval before use with real learner data.</p></section>';
      return;
    }
    const cohorts = state.bootstrap.cohorts;
    if (!cohorts.length) {
      $("app").innerHTML = '<section class="page-heading"><h1>Class feedback</h1><p>No teaching cohorts are assigned to your account.</p></section>';
      return;
    }
    if (!this.context || this.context.split("|")[0] !== this.scope()) {
      this.cohortId = cohorts[0].id;
      this.assignmentId = this.assignments()[0]?.id || "";
      await this.load();
    }
    this.paint();
  }

  resetSettings() {
    this.global = { teams_reference: "", teams_recorded_confirmed: false, teams_publish_requested: false, feedback_required: false, criterion_id: "" };
  }

  async discardDrafts() {
    const form = $("bulkForm"), prefix = this.prefix(), tutor = state.bootstrap?.user;
    const active = (saved = true) => state.mode === "demo" && state.page === "bulk" && tutor?.role === "tutor" &&
      state.bootstrap?.user === tutor && state.identity === tutor.id && !$("identitySelect").disabled && $("identitySelect").value === tutor.id &&
      $("bulkForm") === form && this.prefix() === prefix && $("bulkCohort").value === this.cohortId &&
      $("bulkAssignment").value === this.assignmentId && !this.submitting && (!saved || !this.dirty.size);
    if (this.discarding || this.submitting || !form) return;
    if (this.storageError) return this.setStatus("Resolve the local storage error before discarding drafts.");
    if (!active(false) || [tutor.id, this.cohortId, this.assignmentId].some(id => !id || id.includes("|"))) return;
    this.discarding = true;
    form.inert = true;
    try {
      await this.flush();
      if (!active()) return;
      const expected = new Map();
      for (const learner of this.learners()) {
        const row = this.rows.get(learner.id);
        if (row) expected.set(this.key(learner.id), JSON.stringify(row));
      }
      const key = this.key("__meta__");
      if (![...this.rows.values()].some(row => row.submission || row.uncertain)) {
        expected.set(key, JSON.stringify({ key, learner_id: "__meta__", value: this.global }));
      }
      const scope = [tutor.name, $("bulkCohort").selectedOptions[0].text, $("bulkAssignment").selectedOptions[0].text].join(" / ");
      if (!window.confirm("Discard editable local drafts and unused settings for " + scope + " in this browser?\n\n" +
          "Pending submissions and their settings are kept. Published feedback stays unchanged. This cannot be undone.")) return;
      const removed = await window.feedbackDraftStore.discard(prefix, expected, active);
      if (!active()) return;
      for (const id of removed) {
        if (id === "__meta__") this.resetSettings();
        else this.rows.delete(id);
      }
      this.paint();
      this.setStatus(removed.length ? "Editable local drafts discarded. Pending submissions kept." : "No editable local drafts to discard.");
    } catch (error) {
      if (active()) this.setStatus(error.message);
    } finally {
      this.discarding = false;
      form.inert = false;
      if (state.page === "bulk" && state.bootstrap?.user === tutor) $("discardDrafts")?.focus();
    }
  }

  async load() {
    this.rows = new Map();
    this.teamsRows = new Map();
    this.justSaved.clear();
    this.resultMessage = "Only entered rows will be published. Unconfirmed submissions remain in this browser.";
    this.context = this.scope() + "|" + this.cohortId + "|" + this.assignmentId;
    this.resetSettings();
    try {
      const drafts = await window.feedbackDraftStore.list(this.prefix());
      for (const draft of drafts) {
        if (draft.key === this.prefix() + "__meta__") this.global = { ...this.global, ...draft.value };
        else this.rows.set(draft.learner_id, draft);
      }
      this.storageError = "";
    } catch (error) {
      this.storageError = error.message;
    }
  }

  getRow(learnerId) {
    if (!this.rows.has(learnerId)) {
      this.rows.set(learnerId, {
        key: this.key(learnerId), learner_id: learnerId, client_key: crypto.randomUUID(),
        feedback_text: "", next_step: "", judgement: "", work_url: "",
        submission: null, uncertain: false, error: "",
      });
    }
    return this.rows.get(learnerId);
  }

  setStatus(message) {
    const element = $("draftStatus");
    if (element) element.textContent = message;
  }

  scheduleSave(key) {
    this.dirty.add(key);
    this.setStatus("Saving locally…");
    clearTimeout(this.timer);
    this.timer = setTimeout(() => { this.flush().catch(() => {}); }, 250);
  }

  async flush() {
    clearTimeout(this.timer);
    this.timer = null;
    const keys = [...this.dirty];
    this.dirty.clear();
    if (!keys.length) return this.writeQueue;
    this.writeQueue = this.writeQueue.catch(() => {}).then(async () => {
      try {
        for (const key of keys) {
          const value = key === this.prefix() + "__meta__"
            ? { key, learner_id: "__meta__", value: { ...this.global } }
            : this.rows.get(key.slice(this.prefix().length));
          if (value) await window.feedbackDraftStore.put(value);
        }
        this.storageError = "";
        this.setStatus("Saved locally");
      } catch (error) {
        for (const key of keys) this.dirty.add(key);
        this.storageError = error.message;
        this.setStatus("Local save failed: " + error.message);
        throw error;
      }
    });
    return this.writeQueue;
  }

  async switchContext(cohort, assignment) {
    await this.flush();
    this.cohortId = cohort;
    this.assignmentId = assignment;
    await this.load();
    this.paint();
  }

  paint() {
    const cohorts = state.bootstrap.cohorts;
    const available = this.assignments();
    const html = escapeHtml;
    $("app").innerHTML =
      '<section class="page-heading"><div><div class="eyebrow">TUTOR · QUICK ENTRY</div><h1>Whole-class feedback</h1>' +
      '<p>Write feedback for your class, then publish populated rows with one click.</p></div></section>' +
      '<form id="bulkForm" class="bulk-form"><section class="bulk-settings">' +
      '<label>Cohort<select id="bulkCohort">' + cohorts.map((c) =>
        '<option value="' + html(c.id) + '"' + (c.id === this.cohortId ? " selected" : "") + '>' + html(c.name) + '</option>').join("") + '</select></label>' +
      '<label>Assignment<select id="bulkAssignment">' + available.map((a) =>
        '<option value="' + html(a.id) + '"' + (a.id === this.assignmentId ? " selected" : "") + '>' + html(a.module + " · " + a.title) + '</option>').join("") + '</select></label>' +
      '<label>Criterion<select data-global="criterion_id"><option value="">Not selected</option>' +
      state.bootstrap.criteria.filter((c) => c.assignment_id === this.assignmentId).map((c) =>
        '<option value="' + c.id + '"' + (String(c.id) === String(this.global.criterion_id) ? " selected" : "") + '>' + html(c.code + " · " + c.description) + '</option>').join("") + '</select></label>' +
      '<label class="bulk-reference">Teams assignment reference<input data-global="teams_reference" minlength="3" maxlength="200" value="' + html(this.global.teams_reference) + '" placeholder="Teams assignment URL or reference"></label>' +
      '<label class="tick-row bulk-confirm"><input type="checkbox" data-global="teams_recorded_confirmed"' + (this.global.teams_recorded_confirmed ? " checked" : "") + '><span>I confirm this feedback has been recorded in Teams for the learners being submitted</span></label>' +
      (state.bootstrap.teams_enabled ? '<label class="tick-row bulk-confirm"><input type="checkbox" data-global="teams_publish_requested"' + (this.global.teams_publish_requested ? ' checked' : '') + '> Queue verified Teams publication instead of manual confirmation</label>' : '') +
      '<label class="tick-row bulk-confirm"><input type="checkbox" data-global="feedback_required"' + (this.global.feedback_required ? " checked" : "") + '><span>Feedback requires learner action (next step required for each populated row)</span></label>' +
      (state.bootstrap.teams_enabled ? '<button type="button" class="button-ghost" id="loadTeamsWork">Load Teams submitted work</button>' : '') +
      '</section><p id="draftStatus" role="status" class="bulk-save-status">' + html(this.storageError ? "Local save unavailable: " + this.storageError : "Drafts saved only in this browser") + '</p>' +
      '<div class="bulk-table-wrap"><table class="bulk-table"><thead><tr><th scope="col">Learner</th><th scope="col">Teacher feedback</th><th scope="col">Judgement</th><th scope="col">Work link / next step</th></tr></thead><tbody>' +
      this.learners().map((learner) => this.renderRow(learner)).join("") + '</tbody></table></div>' +
      '<div class="bulk-footer"><p id="bulkResult" role="status" aria-live="polite">' + html(this.resultMessage) + '</p>' +
      '<button id="discardDrafts" type="button" class="button-ghost"' + (this.submitting ? " disabled" : "") + '>Discard local drafts</button>' +
      '<button id="bulkSubmit" type="submit" class="button-primary">Submit populated feedback</button></div></form>';
    this.attach();
  }

  renderRow(learner) {
    const row = this.getRow(learner.id);
    const html = escapeHtml;
    const saved = this.justSaved.has(learner.id);
    const readonly = row.uncertain || this.submitting;
    const locked = readonly ? " disabled" : "";
    const judgementOptions = [
      ["", "Select judgement"], ["requires_improvement", "Requires improvement"],
      ["satisfactory", "Satisfactory"], ["good", "Good"],
      ["very_good", "Very good"], ["excellent", "Excellent"],
    ];
    return '<tr data-learner="' + html(learner.id) + '"><th scope="row">' + html(learner.name) +
      '<small class="bulk-row-state">' + (saved ? (this.global.teams_publish_requested ? "Saved locally · queued" : "Published") : row.uncertain ? "Checking previous submission" : html(row.error || "")) + '</small></th>' +
      '<td><label class="sr-only" for="feedback-' + html(learner.id) + '">Feedback for ' + html(learner.name) + '</label>' +
      '<textarea id="feedback-' + html(learner.id) + '" data-field="feedback_text" rows="3" maxlength="4000" placeholder="Specific, teacher-written feedback"' + locked + '>' + html(row.feedback_text) + '</textarea></td>' +
      '<td><label class="sr-only" for="judgement-' + html(learner.id) + '">Judgement for ' + html(learner.name) + '</label><select id="judgement-' + html(learner.id) +
      '" data-field="judgement"' + locked + '>' + judgementOptions.map(([id, text]) =>
        '<option value="' + id + '"' + (row.judgement === id ? " selected" : "") + '>' + text + '</option>').join("") + '</select></td>' +
      '<td><label class="sr-only" for="work-' + html(learner.id) + '">Link to ' + html(learner.name) + "'s work</label>" +
      '<input id="work-' + html(learner.id) + '" data-field="work_url" type="url" maxlength="500" placeholder="HTTPS Teams / SharePoint link" value="' + html(row.work_url) + '"' + locked + '>' +
      (this.global.feedback_required ? '<label class="sr-only" for="step-' + html(learner.id) + '">Next step for ' + html(learner.name) + '</label>' +
        '<textarea id="step-' + html(learner.id) + '" data-field="next_step" rows="2" maxlength="2000" placeholder="Action for learner"' + locked + '>' + html(row.next_step) + '</textarea>' : '') +
      (this.teamsRows?.has(learner.id) ? '<p>Teams: ' + html(this.teamsRows.get(learner.id).status) + '</p>' + this.teamsRows.get(learner.id).links.map((link, i) => '<a href="' + html(link) + '" target="_blank" rel="noopener noreferrer">Submitted resource ' + (i+1) + '</a> ').join('') : '') +
      '</td></tr>';
  }

  attach() {
    const form = $("bulkForm");
    $("discardDrafts").addEventListener("click", () => this.discardDrafts());
    form.addEventListener("input", (event) => this.trackInput(event));
    form.addEventListener("change", (event) => this.trackInput(event));
    $("bulkCohort").addEventListener("change", async (event) => {
      try {
        const cohort = event.target.value;
        const assignment = state.bootstrap.assignments.find((a) => a.cohort_id === cohort)?.id || "";
        await this.switchContext(cohort, assignment);
      } catch (error) { this.setStatus(error.message); }
    });
    $("bulkAssignment").addEventListener("change", async (event) => {
      try { await this.switchContext(this.cohortId, event.target.value); }
      catch (error) { this.setStatus(error.message); }
    });
    $("loadTeamsWork")?.addEventListener("click", async event => {
      const button = event.currentTarget, context = this.context;
      button.disabled = true;
      try {
        const result = await api("/api/teams/submissions?cohort_id=" + encodeURIComponent(this.cohortId) + "&assignment_id=" + encodeURIComponent(this.assignmentId), {method:"POST"});
        if (state.page === "bulk" && this.context === context && this.scope() === context.split("|")[0]) {
          this.teamsRows = new Map(result.rows.map(row => [row.learner_id, row]));
          this.paint();
        }
      } catch (error) { if (this.context === context) this.setStatus(error.message); }
      finally { button.disabled = false; }
    });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      await this.submit();
    });
  }

  trackInput(event) {
    const input = event.target;
    if (input.id === "bulkCohort" || input.id === "bulkAssignment") return;
    if (input.dataset.global) {
      const value = input.type === "checkbox" ? input.checked : input.value;
      if (this.global[input.dataset.global] !== value) {
        this.global[input.dataset.global] = value;
        this.scheduleSave(this.prefix() + "__meta__");
      }
      if (input.dataset.global === "feedback_required" && event.type === "change") this.paint();
      return;
    }
    const learnerId = input.closest("[data-learner]")?.dataset.learner;
    if (!learnerId || !input.dataset.field) return;
    const row = this.getRow(learnerId);
    if (row.uncertain || this.submitting || row[input.dataset.field] === input.value) return;
    row[input.dataset.field] = input.value;
    row.client_key = row.error ? crypto.randomUUID() : row.client_key;
    row.error = "";
    this.justSaved.delete(learnerId);
    this.scheduleSave(this.key(learnerId));
  }

  selectedRows() {
    return [...this.rows.values()].filter((row) => this.learners().some((learner) => learner.id === row.learner_id))
      .filter((row) => !this.justSaved.has(row.learner_id))
      .filter((row) => row.submission || row.feedback_text.trim() || row.judgement || row.work_url || row.next_step.trim());
  }

  buildItem(row) {
    return {
      client_key: row.client_key, cohort_id: this.cohortId, assignment_id: this.assignmentId,
      learner_id: row.learner_id, criterion_id: this.global.criterion_id ? Number(this.global.criterion_id) : null,
      feedback_text: row.feedback_text.trim(), next_step: row.next_step.trim(),
      judgement: row.judgement || null, work_url: row.work_url.trim(),
      teams_reference: this.global.teams_reference.trim(),
      teams_recorded_confirmed: this.global.teams_recorded_confirmed,
      teams_publish_requested: !!this.global.teams_publish_requested,
      feedback_required: this.global.feedback_required,
    };
  }

  validWorkUrl(value) {
    if (!value) return true;
    try {
      const parsed = new URL(value);
      const domain = parsed.hostname.toLowerCase();
      return parsed.protocol === "https:" && !parsed.username && !parsed.password &&
        (["teams.microsoft.com", "teams.cloud.microsoft", "microsoft365.com"].includes(domain) || domain.endsWith(".sharepoint.com"));
    } catch (_) { return false; }
  }

  async submit() {
    if (this.submitting || this.discarding) return;
    if (this.storageError) return this.setStatus("Offline draft storage is unavailable; cannot safely submit: " + this.storageError);
    const rows = this.selectedRows();
    if (!rows.length) return this.setStatus("Enter feedback for at least one learner.");
    if ((!this.global.teams_recorded_confirmed && !this.global.teams_publish_requested) || (this.global.teams_recorded_confirmed && this.global.teams_publish_requested) || this.global.teams_reference.trim().length < 3) {
      return this.setStatus("Enter a Teams reference and choose manual confirmation or verified Teams publication.");
    }
    const items = rows.map((row) => row.submission || this.buildItem(row));
    if (items.some((item) => !item.feedback_text || (item.feedback_required && !item.next_step))) {
      return this.setStatus("Each populated row needs feedback and, if required, a next step.");
    }
    if (items.some((item) => !this.validWorkUrl(item.work_url))) {
      return this.setStatus("Work links must be HTTPS Teams or SharePoint URLs.");
    }
    this.submitting = true;
    for (const [i, row] of rows.entries()) {
      row.submission = items[i];
      row.uncertain = true;
      this.scheduleSave(row.key);
    }
    try {
      await this.flush();
    } catch (_) {
      this.submitting = false;
      this.paint();
      return;
    }
    this.paint();
    $("bulkSubmit").disabled = true;
    $("bulkResult").textContent = "Submitting " + rows.length + " feedback records…";
    try {
      const response = await api("/api/threads/bulk", { method: "POST", body: JSON.stringify({ items }) });
      for (const result of response.results) {
        const row = rows.find((candidate) => candidate.client_key === result.client_key);
        if (!row) continue;
        if (result.ok) {
          await window.feedbackDraftStore.remove(row.key);
          this.rows.delete(row.learner_id);
          this.justSaved.add(row.learner_id);
        } else {
          row.uncertain = false;
          row.submission = null;
          row.error = result.error || "Unable to save";
          this.scheduleSave(row.key);
        }
      }
      await this.flush();
      this.resultMessage = response.saved + (this.global.teams_publish_requested ? " saved locally; Teams requests queued · " : " published · ") + response.failed + " still need attention. " + (response.failed ? "Correct failed rows and submit again." : "All acknowledged local drafts have been cleared.");
    } catch (error) {
      if (error.status >= 400 && error.status < 500) {
        for (const row of rows) {
          row.uncertain = false;
          row.submission = null;
          row.error = error.message;
          this.scheduleSave(row.key);
        }
        await this.flush();
        this.resultMessage = "Nothing published: " + error.message + ". Correct the feedback and submit again.";
      } else {
        this.resultMessage = "Connection uncertain. Your drafts remain saved locally. Submit again to verify the original attempt before editing.";
      }
    } finally {
      this.submitting = false;
      this.paint();
    }
  }
}

window.bulkFeedback = new BulkFeedbackView();

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") window.bulkFeedback.flush().catch(() => {});
});
