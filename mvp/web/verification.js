(() => {
  const labels = {draft:"Draft", awaiting_iv:"Awaiting IV", amendments_required:"Amendments required", approved:"Approved", released:"Released"};
  const messages = {iv_requested:"An assignment needs independent verification.", iv_approved:"Your assignment revision has been approved.", iv_amendments_required:"Your assignment needs amendments.", iv_deadline:"An assignment verification deadline is due."};
  const esc = escapeHtml;
  const contentFields = item => '<label>Assignment title<input name="title" maxlength="120" required value="' + esc(item.title) + '"></label><label>Module<input name="module" maxlength="100" required value="' + esc(item.module) + '"></label><label>Assignment brief<textarea name="brief" maxlength="20000" rows="6" required>' + esc(item.brief) + '</textarea></label>';
  const content = form => ({title:form.elements.namedItem("title").value, module:form.elements.namedItem("module").value, brief:form.elements.namedItem("brief").value});
  function actions(item) {
    if (item.can_author && item.status !== "released") {
      const edit = '<details><summary>Revise assignment (invalidates existing approval)</summary><form class="feedback-form" data-iv-action="edit">' + contentFields(item) + '<button class="button-primary">Save new revision</button></form></details>';
      const submit = ["draft","amendments_required"].includes(item.status) ? (item.candidates.length ?
        '<form class="feedback-form" data-iv-action="submit"><label>Independent verifier<select name="verifier_id" required>' + item.candidates.map(c => '<option value="' + esc(c.id) + '">' + esc(c.name) + '</option>').join("") + '</select></label><label>Review deadline<input name="review_due" type="date" required></label><button class="button-primary">Submit for IV</button></form>' : '<p class="quiet">No eligible coordinator. Ask your organisation administrator to review allocations.</p>') : "";
      const release = item.status === "approved" ? '<form data-iv-action="release"><button class="button-primary">Release to learners</button></form>' : "";
      return edit + submit + release;
    }
    if (item.can_review && item.status === "awaiting_iv") return '<form class="feedback-form" data-iv-action="decision"><label>Decision<select name="decision"><option value="approved">Approve revision</option><option value="amendments_required">Request amendments</option></select></label><label>Professional review note<textarea name="note" minlength="5" maxlength="4000" required></textarea></label><button class="button-primary">Record decision</button></form>';
    return "";
  }
  async function render() {
    const id = state.bootstrap.user.id;
    const here = () => state.page === "verification" && state.bootstrap?.user.id === id && (state.mode !== "demo" || state.identity === id);
    try {
      const data = await api("/api/verification");
      if (!here()) return;
      const tutor = state.bootstrap.user.role === "tutor";
      $("app").innerHTML = '<section class="page-heading"><div><h1>' + (tutor ? "Assignment verification" : "Released assignments") + '</h1><p>' + (tutor ? "Create, independently verify and release assignment revisions." : "Assignments released to your class.") + '</p></div></section>' +
        (tutor && data.notices.length ? '<section class="report-panel"><h2>IV notifications</h2>' + data.notices.map(n => '<p>' + esc(messages[n.kind] || n.kind) + (n.read ? ' · Read' : ' <button class="text-button" data-iv-notice="' + n.id + '">Mark read</button>') + '</p>').join("") + '</section>' : "") +
        (tutor && state.bootstrap.cohorts.length ? '<section class="report-panel"><h2>New assignment draft</h2><form class="feedback-form" id="ivCreate"><label>Class<select name="cohort_id">' + state.bootstrap.cohorts.map(c => '<option value="' + esc(c.id) + '">' + esc(c.name) + '</option>').join("") + '</select></label>' + contentFields({}) + '<button class="button-primary">Create draft</button></form></section>' : "") +
        (data.assignments.length ? data.assignments.map(item => '<section class="report-panel" data-iv-id="' + esc(item.id) + '"><h2>' + esc(item.title) + '</h2><p>' + esc(item.module) + ' · Revision ' + item.revision + ' · ' + esc(labels[item.status]) + '</p><p style="white-space:pre-wrap">' + esc(item.brief) + '</p>' +
          (item.review_due ? '<p>IV deadline: ' + esc(item.review_due) + '</p>' : '') + actions(item) + (item.history && ["approved","released"].includes(item.status) ? '<button class="button-ghost" data-document="/api/documents/verification/' + esc(item.id) + '">Download IV form</button>' : "") +
          (item.history ? '<details><summary>Verification history</summary><ul>' + item.history.map(e => '<li>' + esc(e.action) + ' · Revision ' + e.revision + ' · ' + esc(e.actor_id) + ' · ' + esc(niceDate(e.created_at)) + ' ' + esc(e.note) + '</li>').join("") + '</ul></details><details><summary>Revision history</summary>' + item.revisions.map(r => '<h3>Revision ' + r.revision + ': ' + esc(r.title) + '</h3><p>' + esc(r.module) + '</p><p style="white-space:pre-wrap">' + esc(r.brief) + '</p>').join("") + '</details>' : "") + '</section>').join("") : '<p class="quiet">No assignments available here yet.</p>');
      const run = async (button, callback) => {
        button.disabled = true;
        try {
          await callback();
          if (here()) {
            const updated = await api("/api/bootstrap");
            if (here()) { state.bootstrap = updated; await render(); }
          }
        } catch (error) { if (here()) notify(error.message); }
        finally { button.disabled = false; }
      };
      $("ivCreate")?.addEventListener("submit", event => {
        event.preventDefault();
        const form = event.currentTarget;
        run(form.querySelector("button"), () => api("/api/verification", {method:"POST", body:JSON.stringify({...content(form), cohort_id:form.cohort_id.value})}));
      });
      $("app").querySelectorAll("[data-iv-action]").forEach(form => form.addEventListener("submit", event => {
        event.preventDefault();
        const key = form.closest("[data-iv-id]").dataset.ivId;
        const item = data.assignments.find(x => x.id === key);
        const action = form.dataset.ivAction;
        const fields = action === "edit" ? content(form) : action === "submit" ? {verifier_id:form.verifier_id.value, review_due:form.review_due.value} : action === "decision" ? {decision:form.decision.value, note:form.note.value} : {};
        run(form.querySelector("button"), () => api("/api/verification/" + key + (action === "edit" ? "" : "/" + action), {method:action === "edit" ? "PUT" : "POST", body:JSON.stringify({...fields, expected_version:item.version})}));
      }));
      $("app").querySelectorAll("[data-iv-notice]").forEach(button => button.addEventListener("click", () => run(button, () => api("/api/verification/notices/" + button.dataset.ivNotice + "/read", {method:"POST"}))));
    } catch (error) { if (here()) $("app").textContent = error.message; }
  }
  window.verification = {render};
})();
