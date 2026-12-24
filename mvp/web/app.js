/* Feedback Loop user interface. Authentication mode is selected by the backend. */
const people = [
  { id: "tutor-1", label: "Jo Morgan · Tutor" },
  { id: "learner-1", label: "Alex Taylor · Learner" },
  { id: "learner-2", label: "Morgan Ellis · Learner" },
  { id: "admin-1", label: "Quality Team · Administrator" },
];
const columns = [
  { key: "ACTION_REQUIRED", name: "Action required", hint: "Start here", tone: "amber" },
  { key: "IN_PROGRESS", name: "In progress", hint: "Working on it", tone: "blue" },
  { key: "READY_FOR_REVIEW", name: "Ready for review", hint: "Tutor to check", tone: "violet" },
  { key: "CLOSED", name: "Completed", hint: "Closed by tutor", tone: "green" },
];
const state = { identity: "tutor-1", mode: "disabled", bootstrap: null, threads: [], targets: [], page: "board", learnerFilter: "all", cohortFilter: "all", selected: null };
const $ = (id) => document.getElementById(id);
const teamsLookup = createTeamsLookup(api);
function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function niceDate(value) {
  if (!value) return "Not yet";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "Not available" : new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" }).format(d);
}
function labelFor(status) {
  return columns.find((c) => c.key === status)?.name || (status === "INFORMATION" ? "For information" : status);
}
document.querySelectorAll("dialog").forEach(dialog => {
  dialog.addEventListener("close", () => { dialog.querySelector(".dialog-status").textContent = ""; });
});
function notify(text) {
  const status = [...document.querySelectorAll("dialog[open] .dialog-status")].at(-1);
  if (status) {
    status.textContent = text;
    return;
  }
  const toast = $("toast");
  toast.textContent = text;
  toast.classList.add("show");
  clearTimeout(notify.timer);
  notify.timer = setTimeout(() => toast.classList.remove("show"), 3500);
}
async function api(path, options = {}) {
  const isForm = options.body instanceof FormData;
  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers: {
      ...(state.mode === "demo" ? { "X-Demo-User": state.identity } : {}),
      ...(options.body && !isForm ? { "Content-Type": "application/json" } : {}),
      ...(state.mode === "entra" && options.method && options.method !== "GET" ?
          { "X-CSRF-Token": state.bootstrap?.csrf_token || "" } : {}),
      ...(options.headers || {}),
    },
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    const error = new Error(typeof problem.detail === "string" ? problem.detail : "Request failed");
    error.status = response.status;
    throw error;
  }
  return response.json();
}
async function refresh() {
  try {
    state.bootstrap = await api("/api/bootstrap");
    state.threads = state.bootstrap.user.role === "admin" ? [] : await api("/api/threads");
    state.targets = state.bootstrap.user.role === "admin" ? [] : await api("/api/targets");
    state.page = state.bootstrap.user.role === "admin" ? "reports" : "board";
    updateNavigation();
    $("entraLogin").hidden = true;
    $("entraLogout").hidden = state.mode !== "entra";
    await render();
    window.notifications?.activate();
  } catch (err) {
    const text = state.mode === "entra"
      ? '<p>Sign in using your College account.</p><a class="button-primary" href="/auth/login">Sign in with Microsoft</a>'
      : '<p>Start the local development server with <code>FEEDBACK_LOOP_DEMO_MODE=1</code>.</p>';
    $("app").innerHTML = '<div class="error-panel" role="alert"><h2>Unable to access the workspace</h2><p>' + escapeHtml(err.message) + '</p>' + text + '</div>';
  }
}
function updateNavigation() {
  const admin = state.bootstrap?.user.role === "admin";
  $("reportsNav").hidden = !admin;
  $("notificationsNav").hidden = !state.bootstrap;
  $("oversightNav").hidden = !state.bootstrap?.can_view_oversight;
  $("organisationNav").hidden = !state.bootstrap?.can_manage_organisation;
  $("moderationNav").hidden = state.bootstrap?.user.role !== "tutor";
  $("verificationNav").hidden = !state.bootstrap || admin;
  $("rosterNav").hidden = !state.bootstrap?.can_manage_organisation;
  $("boardNav").hidden = admin;
  $("bulkNav").hidden = state.mode !== "demo" || admin || state.bootstrap?.user.role !== "tutor";
  document.querySelectorAll("[data-page]").forEach(button => {
    const active = button.dataset.page === state.page;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
}
function filterThreads() {
  return state.threads.filter((item) =>
    (state.learnerFilter === "all" || item.learner_id === state.learnerFilter) &&
    (state.cohortFilter === "all" || item.cohort_id === state.cohortFilter));
}
function card(thread) {
  const isTeacher = state.bootstrap.user.role === "tutor";
  const type = thread.feedback_required ? "Feedback required" : "For information";
  return '<article class="feedback-card" aria-label="' + escapeHtml(thread.assignment) + ' feedback for ' + escapeHtml(thread.learner) + '">' +
    '<div class="card-top"><span class="module-label">' + escapeHtml(thread.module) + '</span><span class="card-date">' + niceDate(thread.updated_at) + '</span></div>' +
    (isTeacher && thread.cohort_name ? '<div class="cohort-byline">' + escapeHtml(thread.cohort_name) + '</div>' : '') +
    '<h3>' + escapeHtml(thread.assignment) + '</h3>' +
    (isTeacher ? '<div class="learner-byline">↳ ' + escapeHtml(thread.learner) + '</div>' : '') +
    (thread.criterion ? '<div class="criterion">' + escapeHtml(thread.criterion) + '</div>' : '') +
    '<p class="feedback-excerpt">' + escapeHtml(thread.feedback_text) + '</p>' +
    (thread.next_step ? '<div class="next-step"><span class="step-label">NEXT STEP</span>' + escapeHtml(thread.next_step) + '</div>' : '') +
    '<div class="card-foot"><span class="tag ' + (thread.feedback_required ? "tag-action" : "tag-info") + '">' + type + '</span>' +
    '<button class="text-button" type="button" aria-haspopup="dialog" data-open="' + thread.id + '">Open' +
    '<span class="sr-only"> ' + escapeHtml(thread.assignment) + (isTeacher ? ' for ' + escapeHtml(thread.learner) : '') +
    ' (' + escapeHtml(labelFor(thread.status)) + ')</span> <span aria-hidden="true">→</span></button></div></article>';
}
function focusThreadCard(fid) {
  const button = document.querySelector('.feedback-card [data-open="' + Number(fid) + '"]');
  if (document.activeElement === document.body) (button || $("boardNav")).focus();
}
function renderBoard() {
  const isTeacher = state.bootstrap.user.role === "tutor";
  const list = filterThreads();
  const fullName = state.bootstrap.user.name.split(" ")[0];
  const greeting = isTeacher ? "Support every next step." : "Your progress, one step at a time.";
  const headline = isTeacher ? "Learner improvement board" : "My feedback board";
  const required = list.filter((t) => t.feedback_required);
  const working = required.filter((t) => t.status === "IN_PROGRESS").length;
  const review = required.filter((t) => t.status === "READY_FOR_REVIEW").length;
  const done = required.filter((t) => t.status === "CLOSED").length;
  const roster = isTeacher
    ? '<div class="board-filters"><label class="filter-label">Cohort <select id="cohortFilter"><option value="all">All my cohorts</option>' +
      state.bootstrap.cohorts.map((c) => '<option value="' + escapeHtml(c.id) + '"' + (c.id === state.cohortFilter ? " selected" : "") + '>' + escapeHtml(c.name) + '</option>').join("") + '</select></label>' +
      '<label class="filter-label">Learner <select id="learnerFilter"><option value="all">All learners</option>' +
      state.bootstrap.learners.filter((u) => state.cohortFilter === "all" || u.cohort_id === state.cohortFilter)
        .filter((u, idx, arr) => arr.findIndex((other) => other.id === u.id) === idx)
        .map((u) => '<option value="' + escapeHtml(u.id) + '"' + (u.id === state.learnerFilter ? " selected" : "") + '>' + escapeHtml(u.name) + '</option>').join("") +
      '</select></label></div>'
    : "";
  $("app").innerHTML =
    '<section class="page-heading"><div><div class="eyebrow">WELCOME BACK, ' + escapeHtml(fullName.toUpperCase()) + '</div><h1>' + headline + '</h1><p>' + greeting + '</p></div>' +
    (isTeacher ? '<button class="button-primary" id="createButton" type="button" aria-haspopup="dialog">＋ Share feedback</button>' : '<span class="pale-pill">Your private workspace</span>') + '</section>' +
    '<div class="intro-strip"><span class="intro-symbol" aria-hidden="true">✦</span><p><strong>Feedback is a conversation.</strong> Read your tutor’s comments, take the next step, and submit your work for review. Only a tutor can close the loop.</p></div>' +
    '<section class="metrics" aria-label="Board overview"><div class="metric"><span>Actions on board</span><strong>' + required.length + '</strong></div><div class="metric"><span>In progress</span><strong>' + working + '</strong></div><div class="metric"><span>Awaiting tutor</span><strong>' + review + '</strong></div><div class="metric"><span>Completed</span><strong>' + done + '</strong></div></section>' +
    (isTeacher ? renderCohortOverview() : '') +
    renderTargetsSection() +
    (isTeacher ? '<section class="focus-section" id="focusSection" aria-label="Repeated development needs"><h2>Recurring development needs</h2><p>Checking teacher-assigned focus tags across assignments…</p></section>' : '') +
    '<div class="board-controls"><div><h2>Feedback journey</h2><p>Move your work forward. Keep the discussion open.</p></div>' + roster + '</div>' +
    '<section class="kanban" aria-label="Feedback progress board">' + columns.map((column) => {
      const cards = list.filter((t) => t.status === column.key);
      return '<div class="board-column tone-' + column.tone + '"><div class="column-heading"><div class="column-title"><span class="column-dot"></span><h3>' + column.name + '</h3></div><span class="count">' + cards.length + '</span></div><div class="column-hint">' + column.hint + '</div><div class="card-stack">' +
        (cards.length ? cards.map(card).join("") : '<div class="empty-column">No feedback in this stage</div>') +
      '</div></div>';
    }).join("") + '</section>' +
    (list.some((t) => t.status === "INFORMATION") ?
      '<section class="information-section"><h2>Shared for information</h2><p>Feedback with no action currently required.</p><div class="information-list">' + list.filter((t) => t.status === "INFORMATION").map(card).join("") + '</div></section>' : '') +
    '<footer class="page-footer">Prototype for co-design. Initial assessment feedback is also recorded in Microsoft Teams.</footer>';
  if (isTeacher) {
    $("createButton").addEventListener("click", openCreate);
    populateTargetLearners();
    $("targetCohortSelect")?.addEventListener("change", populateTargetLearners);
  }
  const select = $("learnerFilter");
  if (select) select.addEventListener("change", async (event) => { state.learnerFilter = event.target.value; await render(); $("learnerFilter")?.focus(); });
  const cohort = $("cohortFilter");
  if (cohort) cohort.addEventListener("change", async (event) => {
    state.cohortFilter = event.target.value;
    state.learnerFilter = "all";
    await render();
    $("cohortFilter")?.focus();
  });
}

function renderCohortOverview() {
  const cohorts = state.bootstrap.cohorts.filter((cohort) =>
    state.cohortFilter === "all" || state.cohortFilter === cohort.id);
  return '<section class="cohort-overview" aria-label="Teaching cohorts"><div class="section-heading"><div><h2>Teaching cohorts</h2><p>Your authorised groups and enrolments</p></div><span class="tag tag-neutral">College roster integration pending</span></div>' +
    '<div class="cohort-grid">' + cohorts.map((cohort) => {
      const people = state.bootstrap.learners.filter((u) => u.cohort_id === cohort.id);
      return '<div class="cohort-panel"><div class="cohort-top"><strong>' + escapeHtml(cohort.name) + '</strong><span>' +
        escapeHtml(cohort.academic_year) + '</span></div><p>' + escapeHtml(cohort.course) + ' · ' + people.length +
        ' learner' + (people.length === 1 ? '' : 's') + '</p><div class="cohort-names">' +
        people.map((u) => '<span>' + escapeHtml(u.name) + '</span>').join('') + '</div></div>';
    }).join('') + '</div></section>';
}
function renderTargetsSection() {
  const isTutor = state.bootstrap.user.role === "tutor";
  const targets = state.targets.filter((target) =>
    (state.learnerFilter === "all" || target.learner_id === state.learnerFilter) &&
    (state.cohortFilter === "all" || target.cohort_id === state.cohortFilter));
  const cards = targets.map((target) => {
    const links = target.linked_feedback.map((item) =>
      '<button type="button" class="target-link text-button" aria-haspopup="dialog" data-open="' + item.feedback_id + '">' +
      escapeHtml(item.assignment) + ' · ' + escapeHtml(labelFor(item.status)) + '</button>').join('');
    const possible = state.threads.filter((thread) =>
      thread.learner_id === target.learner_id && thread.cohort_id === target.cohort_id &&
      !target.linked_feedback.some((linked) => linked.feedback_id === thread.id));
    const review = target.history.at(-1);
    return '<article class="target-card"><div class="target-card-top"><span class="tag ' +
      (target.status === "ACHIEVED" ? "tag-achieved" : "tag-action") + '">' +
      (target.status === "ACHIEVED" ? "Tutor confirmed" : "In development") + '</span><span class="target-date">Since ' +
      niceDate(target.created_at) + '</span></div><h3>' + escapeHtml(target.title) + '</h3>' +
      (isTutor ? '<p class="target-learner">' + escapeHtml(target.learner) + '</p>' : '') +
      '<p>' + escapeHtml(target.guidance) + '</p><div class="target-history"><strong>Linked assignment feedback</strong>' +
      (links || '<span class="quiet">No feedback linked yet</span>') + '</div>' +
      (review ? '<div class="target-review-note"><strong>Latest tutor review</strong><p>' +
        escapeHtml(review.reason) + '</p><small>' + niceDate(review.at) + '</small></div>' : '') +
      (isTutor ? '<div class="target-actions">' +
        (target.status === "OPEN" && possible.length
          ? '<div class="target-attach"><label>Link feedback <select data-link-select="' + target.id +
            '">' + possible.map((thread) => '<option value="' + thread.id + '">' +
              escapeHtml(thread.assignment) + '</option>').join('') +
            '</select></label><button class="button-ghost" type="button" data-target-link="' + target.id +
            '">Link</button></div>' : '') +
        '<label>Teacher review decision<textarea rows="2" maxlength="1000" data-target-reason="' + target.id +
        '" placeholder="Explain the evidence behind your decision (at least 15 characters)"></textarea></label>' +
        (target.status === "OPEN"
          ? '<button class="button-primary" type="button" data-target-status="ACHIEVED" data-target-id="' + target.id +
            '"' + (target.can_achieve ? '' : ' disabled title="Close at least one linked action first"') +
            '>Mark target achieved</button>'
          : '<button class="button-ghost" type="button" data-target-status="OPEN" data-target-id="' + target.id +
            '">Reopen target</button>') +
        (!target.can_achieve && target.status === "OPEN"
          ? '<small>Requires at least one linked feedback item closed by a tutor.</small>' : '') +
        '</div>' : '') + '</article>';
  }).join('');
  const cohortOptions = isTutor
    ? state.bootstrap.cohorts.filter((c) => state.cohortFilter === "all" || c.id === state.cohortFilter)
      .map((c) => '<option value="' + escapeHtml(c.id) + '">' + escapeHtml(c.name) + '</option>').join('')
    : '';
  return '<section class="target-section" id="targets" aria-label="Long-term learning targets">' +
    '<div class="section-heading"><div><h2>Long-term improvement targets</h2><p>Skills that carry forward across assignments until a tutor confirms achievement</p></div>' +
    '<span class="tag tag-neutral">' + targets.length + ' target' + (targets.length === 1 ? '' : 's') + '</span></div>' +
    (cards ? '<div class="target-grid">' + cards + '</div>'
      : '<p class="focus-empty">No long-term targets are recorded for this view yet.</p>') +
    (isTutor && cohortOptions ? '<details class="target-create"><summary>＋ Create a learner target</summary>' +
      '<form id="targetForm" class="target-form">' +
        '<label>Teaching cohort<select name="cohort_id" id="targetCohortSelect" required>' + cohortOptions + '</select></label>' +
        '<label>Learner<select name="learner_id" id="targetLearnerSelect" required></select></label>' +
        '<label>Improvement target<input name="title" required minlength="4" maxlength="140" placeholder="e.g. Test edge cases independently"></label>' +
        '<label>Tutor guidance<textarea name="guidance" required rows="2" maxlength="1000" placeholder="What improvement should be demonstrated across assignments?"></textarea></label>' +
        '<button class="button-primary" type="submit">Create target</button></form></details>'
      : '') +
    '</section>';
}
function populateTargetLearners() {
  const cohortId = $("targetCohortSelect")?.value;
  const picker = $("targetLearnerSelect");
  if (picker) picker.innerHTML = state.bootstrap.learners.filter((p) => p.cohort_id === cohortId)
    .map((p) => '<option value="' + escapeHtml(p.id) + '">' + escapeHtml(p.name) + '</option>').join('');
}

async function renderReports() {
  const report = await api("/api/reports");
  const max = Math.max(1, ...report.by_status.map((s) => s.count));
  const focusMax = Math.max(1, ...report.focus_areas.map((s) => s.count));
  $("app").innerHTML =
    '<section class="page-heading"><div><div class="eyebrow">QUALITY ASSURANCE</div><h1>Learning progress overview</h1><p>Aggregate measures to support conversations and improvement, not automated judgements.</p></div><span class="pale-pill">Computing pilot</span></section>' +
    '<section class="metrics admin-metrics" aria-label="Quality summary"><div class="metric"><span>Feedback records</span><strong>' + report.total + '</strong><small>Feedback recorded</small></div><div class="metric"><span>Actions identified</span><strong>' + report.actions_required + '</strong><small>Feedback required is ticked</small></div><div class="metric"><span>Pending tutor review</span><strong>' + report.awaiting_review + '</strong><small>Ready for review stage</small></div><div class="metric"><span>Closed by tutors</span><strong>' + report.closed + '</strong><small>Reviewed and completed</small></div></section>' +
    '<section class="report-panel report-integrity" aria-label="Report integrity"><div class="panel-heading"><div><h2>Report integrity</h2><p>Compare displayed totals against recorded feedback</p></div><button class="button-ghost" type="button" data-reconcile="check">Check report totals</button></div><div id="reportIntegrityResult" role="status" aria-live="polite"><p class="quiet">No reconciliation check run this session.</p></div></section>' +
    '<div class="report-grid"><section class="report-panel"><div class="panel-heading"><div><h2>Feedback pipeline</h2><p>Current distribution across workflow stages</p></div><span class="panel-chip">STATUS</span></div>' +
    '<div class="bar-list">' + report.by_status.map((item, i) =>
      '<div class="bar-row"><span>' + escapeHtml(labelFor(item.status)) + '</span><div class="bar-track"><div class="bar-fill fill-' + i + '" style="width:' + (item.count / max * 100) + '%"></div></div><strong>' + item.count + '</strong></div>'
    ).join("") + '</div></section>' +
    '<section class="report-panel"><div class="panel-heading"><div><h2>Development focus</h2><p>Topics manually tagged by tutors</p></div><span class="panel-chip">SKILLS</span></div>' +
    '<div class="bar-list">' + (report.focus_areas.length ? report.focus_areas.map((item) =>
      '<div class="bar-row"><span>' + escapeHtml(item.name) + '</span><div class="bar-track"><div class="bar-fill focus-fill" style="width:' + (item.count / focusMax * 100) + '%"></div></div><strong>' + item.count + '</strong></div>'
    ).join("") : '<p>No focus areas have been tagged yet.</p>') + '</div></section></div>' +
    '<section class="report-panel report-notes"><div class="panel-heading"><div><h2>Interpretation and next steps</h2><p>Quality reporting should prompt discussion, not replace professional judgement.</p></div></div><div class="principle-grid"><div><strong>01 · Review patterns</strong><p>Discuss repeated areas with tutors and consider appropriate teaching support.</p></div><div><strong>02 · Preserve context</strong><p>Numbers alone cannot explain a learner’s personal circumstances or development.</p></div><div><strong>03 · Close the loop</strong><p>Use these figures to identify where review and follow-up are still needed.</p></div></div></section>' +
    '<footer class="page-footer">' + escapeHtml(report.note) + '</footer>';
}
async function checkReportIntegrity(button) {
  if (state.bootstrap?.user.role !== "admin") return;
  const target = $("reportIntegrityResult");
  button.disabled = true;
  if (target) target.textContent = "Checking report totals…";
  try {
    const result = await api("/api/reports/reconcile", {
      method: "POST",
      body: JSON.stringify({ reason: "Quality dashboard reconciliation check" }),
    });
    if (!target) return;
    if (result.consistent) {
      target.innerHTML = '<p class="quiet">✓ All reporting counters match recorded feedback. Checked ' +
        escapeHtml(niceDate(result.checked_at)) + '.</p>';
    } else {
      target.innerHTML = '<p class="quiet"><strong>' + result.mismatch_count +
        ' reporting discrepancies found.</strong> Review the differences below and request an authorised repair.</p>' +
        '<ul class="report-differences">' + result.discrepancies.map((item) =>
          '<li><strong>' + escapeHtml(item.metric) + '</strong> · Expected ' +
          (item.expected === null ? 'missing' : item.expected) + ', stored ' +
          (item.actual === null ? 'missing' : item.actual) + '</li>'
        ).join("") + '</ul>';
    }
  } catch (error) {
    if (target) target.textContent = "Unable to run report check: " + error.message;
  } finally {
    button.disabled = false;
  }
}
async function renderTutorFocus() {
  const target = $("focusSection");
  if (!target || state.bootstrap.user.role !== "tutor") return;
  const data = await api("/api/tutor/focus-areas");
  const filtered = data.recurring.filter((item) =>
    (state.learnerFilter === "all" || item.learner_id === state.learnerFilter) &&
    (state.cohortFilter === "all" || item.cohort_id === state.cohortFilter));
  target.innerHTML = '<div class="focus-heading"><div><h2>Recurring development needs</h2><p>Focus areas manually tagged by teachers across two or more assignments</p></div><span class="tag tag-neutral">' + filtered.length + ' observations</span></div>' +
    (filtered.length
      ? '<div class="focus-grid">' + filtered.map((f) =>
        '<article class="focus-card"><span class="step-label">' + escapeHtml(f.learner) + '</span><strong>' + escapeHtml(f.focus) + '</strong>' +
        '<p>Appears in ' + f.assignment_count + ' assignments (' + f.feedback_count + ' feedback entries)</p>' +
        '<div>' + f.threads.map((t) => '<button class="text-button focus-link" type="button" aria-haspopup="dialog" data-open="' + t.feedback_id + '">' + escapeHtml(t.assignment) + ' →</button>').join("") + '</div></article>'
      ).join("") + '</div>'
      : '<p class="focus-empty">No recurring focus areas have been marked yet. Repeated tutor tags will appear here, not AI-generated learner judgements.</p>');
}
async function render() {
  if (state.page === "reports") await renderReports();
  else if (state.page === "bulk") await window.bulkFeedback.render();
  else if (state.page === "oversight") await window.organisation.renderOversight();
  else if (state.page === "organisation") await window.organisation.renderConfiguration();
  else if (state.page === "notifications") await window.notifications.render();
  else if (state.page === "rosters") window.rosterImport.render();
  else if (state.page === "verification") await window.verification.render();
  else if (state.page === "moderation") await window.moderation.render();
  else {
    renderBoard();
    if (state.bootstrap.user.role === "tutor") await renderTutorFocus();
  }
  const heading = $("app").querySelector("h1")?.textContent;
  const count = state.page === "board" ? ". Feedback records shown: " + filterThreads().length : "";
  $("pageStatus").textContent = (heading || "") + count;
}
function populateFeedbackChoices() {
  const cohortId = $("cohortSelect").value;
  const previousAssignment = $("assignmentSelect").value;
  const available = state.bootstrap.assignments.filter((a) => a.cohort_id === cohortId);
  $("assignmentSelect").innerHTML = available.map((a) =>
    '<option value="' + escapeHtml(a.id) + '">' + escapeHtml(a.module + ' · ' + a.title) + '</option>').join('');
  if (available.some((a) => a.id === previousAssignment)) $("assignmentSelect").value = previousAssignment;
  $("learnerSelect").innerHTML = state.bootstrap.learners.filter((p) => p.cohort_id === cohortId)
    .map((p) => '<option value="' + escapeHtml(p.id) + '">' + escapeHtml(p.name) + '</option>').join('');
  populateFeedbackRubricsAndTargets();
}
function populateFeedbackRubricsAndTargets(preferredCriterion) {
  teamsLookup.refresh();
  const aid = $("assignmentSelect").value;
  const learner = $("learnerSelect").value;
  const cohort = $("cohortSelect").value;
  const criterion = $("criterionSelect");
  criterion.innerHTML = '<option value="">No structured criterion</option>' +
    state.bootstrap.criteria.filter((c) => c.assignment_id === aid)
      .map((c) => '<option value="' + c.id + '">' + escapeHtml(c.code + ' · ' + c.description) + '</option>').join('');
  if (preferredCriterion) criterion.value = String(preferredCriterion);
  const target = $("targetSelect");
  target.innerHTML = '<option value="">No long-term target</option>' +
    state.targets.filter((t) => t.status === "OPEN" && t.learner_id === learner && t.cohort_id === cohort)
      .map((t) => '<option value="' + t.id + '">' + escapeHtml(t.title) + '</option>').join('');
}
function openCreate() {
  $("newForm").reset();
  $("createError").textContent = "";
  const cohorts = state.bootstrap.cohorts;
  $("cohortSelect").innerHTML = cohorts.map((c) =>
    '<option value="' + escapeHtml(c.id) + '">' + escapeHtml(c.name) + '</option>').join('');
  if (cohorts.some((c) => c.id === state.cohortFilter)) $("cohortSelect").value = state.cohortFilter;
  populateFeedbackChoices();
  $("newDialog").showModal();
  teamsLookup.open(state.bootstrap);
}

function teamsReference(value) {
  try {
    const parsed = new URL(value);
    const host = parsed.hostname.toLowerCase();
    if (parsed.protocol === "https:" && (host === "teams.microsoft.com" || host === "teams.cloud.microsoft" || host === "microsoft365.com")) {
      return '<a href="' + escapeHtml(parsed.href) + '" target="_blank" rel="noopener noreferrer">Open in Teams ↗</a>';
    }
  } catch (_) { /* A teacher may provide a non-URL assignment reference. */ }
  return '<span>' + escapeHtml(value) + '</span>';
}
function reviewEditor(thread) {
  if (state.bootstrap.user.role !== "tutor" || thread.status !== "READY_FOR_REVIEW" || !thread.feedback_required) return "";
  const options = [
    ["", "Select judgement"], ["requires_improvement", "Requires improvement"],
    ["satisfactory", "Satisfactory"], ["good", "Good"], ["very_good", "Very good"],
    ["excellent", "Excellent"],
  ];
  return '<section class="teacher-review"><h3>Teacher review decision</h3>' +
    '<label>Judgement<select id="reviewJudgement">' + options.map(([key, label]) =>
      '<option value="' + key + '">' + label + '</option>').join("") + '</select></label>' +
    '<label>Specific feedback<textarea id="reviewNote" maxlength="2000" rows="3" placeholder="Explain the learner improvement in your own words"></textarea></label></section>';
}
function actionButtons(thread) {
  const isLearner = state.bootstrap.user.role === "learner";
  const targetLabels = [];
  if (isLearner) {
    if (thread.status === "ACTION_REQUIRED") targetLabels.push(["IN_PROGRESS", "Start working"]);
    if (thread.status === "IN_PROGRESS") targetLabels.push(["READY_FOR_REVIEW", "Submit for tutor review"], ["ACTION_REQUIRED", "Move back"]);
    if (thread.status === "READY_FOR_REVIEW") targetLabels.push(["IN_PROGRESS", "Continue working"]);
  } else {
    if (thread.status === "READY_FOR_REVIEW") targetLabels.push(["CLOSED", "✓ Close feedback loop"], ["IN_PROGRESS", "Return for further work"]);
    if (thread.status === "INFORMATION") targetLabels.push(["CLOSED", "Mark as reviewed"]);
    if (thread.status === "CLOSED") targetLabels.push([thread.feedback_required ? "ACTION_REQUIRED" : "INFORMATION", "Reopen feedback"]);
  }
  return targetLabels.map(([key, label]) => '<button type="button" class="' + (key === "CLOSED" ? "button-primary" : "button-ghost") +
    '" data-status="' + key + '" data-id="' + thread.id + '">' + escapeHtml(label) + '</button>').join("");
}
async function openThread(fid, conflict = null) {
  const identity = state.bootstrap?.user.id;
  const t = await api("/api/threads/" + fid);
  if (!identity || identity !== state.bootstrap?.user.id) return;
  if (conflict && (!conflict.isConnected || !$("threadDialog").open)) return;
  const draft = conflict ? [["progressEvidence", "Progress"], ["reviewNote", "Review"], ["reviewJudgement", "Judgement"], ["commentText", "Comment"]]
    .map(([id, label]) => [id, label, $(id)?.value]).filter(([, , value]) => value) : [];
  state.selected = fid;
  state.selectedVersion = t.version;
  state.selectedRequiresAction = t.feedback_required;
  const activeForm = document.activeElement.closest("#threadDetail form")?.id;
  $("detailTitle").textContent = t.assignment;
  $("threadDetail").innerHTML =
    '<div class="detail-overview"><div class="detail-tags"><span class="tag tag-action">' + escapeHtml(labelFor(t.status)) + '</span><span class="tag tag-neutral">' + escapeHtml(t.module) + '</span></div><div class="detail-meta">Learner · ' + escapeHtml(t.learner) +
    ' · Updated ' + niceDate(t.updated_at) + '</div><div class="detail-section"><h3>Teacher feedback</h3>' +
    (t.criterion ? '<div class="criterion">' + escapeHtml(t.criterion) + '</div>' : '') +
    '<p>' + escapeHtml(t.feedback_text) + '</p>' +
    (t.judgement ? '<p class="detail-judgement">Judgement: ' + escapeHtml(t.judgement.replace(/_/g, ' ')) + '</p>' : '') + '</div>' +
    (t.feedback_required ? '<div class="detail-next"><span class="step-label">YOUR NEXT STEP</span><p>' + escapeHtml(t.next_step) + '</p></div>' : '<div class="detail-next info"><strong>No action required.</strong> This feedback is shared for information.</div>') +
    (t.work_url ? '<div class="teams-reference"><strong>Learner work</strong>' + teamsReference(t.work_url) + '</div>' : '') +
    '<div class="teams-reference"><strong>Initial feedback in Teams</strong>' + teamsReference(t.teams_reference) +
    '<small>' + (t.teams_publication ? 'Teams status: ' + escapeHtml(t.teams_publication.status) + ' · ' + escapeHtml(t.teams_publication.detail) : t.teams_handoff?.confirmed_at ? 'Teacher confirmed recording in Teams · ' + niceDate(t.teams_handoff.confirmed_at) : 'Legacy reference; no confirmed handoff') + '</small></div></div>' +
    (!state.bootstrap.teams_read_only && t.teams_publication && ["synced","action_needed"].includes(t.teams_publication.status) ? '<form class="feedback-form" id="republishForm"><label>Revised teacher feedback<textarea name="feedback_text" required maxlength="4000">' + escapeHtml(t.feedback_text) + '</textarea></label><button class="button-ghost">Save revision and request republication</button></form>' : '') +
    '<section class="evidence-section"><h3>Evidence of improvement</h3>' +
    (t.evidence.length
      ? '<ul class="evidence-list">' + t.evidence.map((e) => '<li><div><strong>' + escapeHtml(e.filename) +
          '</strong><small>' + escapeHtml(e.uploaded_by) + ' · ' + niceDate(e.created_at) + (e.caption ? ' · ' + escapeHtml(e.caption) : '') +
          '</small></div><button class="button-ghost" type="button" data-evidence="' + t.id + ':' + e.id + '" data-filename="' +
          escapeHtml(e.filename) + '">Download<span class="sr-only"> ' + escapeHtml(e.filename) + '</span></button></li>').join("") + '</ul>'
      : '<p class="quiet">No evidence attached yet.</p>') +
    (state.bootstrap.user.role === "learner" && (t.status === "IN_PROGRESS" || t.status === "READY_FOR_REVIEW")
      ? '<form id="evidenceForm" class="evidence-form"><label>Attach evidence <small>PDF, PNG, JPEG or TXT · up to 2 MiB each · maximum 5 files</small><input type="file" name="file" accept=".pdf,.png,.jpg,.jpeg,.txt" required></label><label>Short description (optional)<input type="text" maxlength="250" name="caption" placeholder="What does this file show?"></label><button class="button-ghost" type="submit">Attach evidence</button></form>'
      : '') + '</section>' +
    (state.bootstrap.user.role === "learner" && t.status === "IN_PROGRESS" ?
      '<label class="progress-prompt" for="progressEvidence">What have you changed?<textarea id="progressEvidence" rows="3" maxlength="2000" placeholder="Describe the changes you made and how they address the feedback."></textarea><small>This explanation is saved to your conversation when you submit for review.</small></label>' : '') +
    (state.bootstrap.user.role === "tutor" ? '<button type="button" class="button-ghost" data-document="/api/documents/feedback/' + t.id + '">Download feedback sheet</button>' : "") + reviewEditor(t) + '<div id="detailConflict" role="alert"></div>' +
    '<div class="detail-actions">' + actionButtons(t) + '</div>' +
    '<div class="timeline"><h3>Conversation and progress history</h3>' +
    (t.timeline.length ? t.timeline.map((entry) =>
      '<div class="timeline-entry"><span class="timeline-marker ' + (entry.type === "comment" ? "marker-comment" : "") + '"></span><div><div class="timeline-meta"><strong>' + escapeHtml(entry.actor) + '</strong><span>' + niceDate(entry.at) + '</span></div><p>' + escapeHtml(entry.text).replace(/\n/g, "<br>") + '</p></div></div>'
    ).join("") : '<p class="quiet">No updates recorded yet.</p>') +
    '</div><form id="commentForm" class="comment-form"><label for="commentText">Add to the conversation</label><textarea name="commentText" id="commentText" rows="3" maxlength="2000" required placeholder="Explain progress, ask for support, or offer guidance."></textarea><button class="button-primary" type="submit">Post comment</button></form>';
  if (!$("threadDialog").open) {
    $("threadDetail").scrollTop = 0;
    $("threadDialog").showModal();
  } else if (activeForm) {
    $(activeForm)?.querySelector("textarea, input, button")?.focus();
  }
  $("republishForm")?.addEventListener("submit", async event => {
    event.preventDefault();
    try {
      await api("/api/teams/publications/" + fid + "/republish",{method:"POST",body:JSON.stringify({expected_version:t.version,feedback_text:event.currentTarget.elements.feedback_text.value})});
      if (identity === state.bootstrap?.user.id) await openThread(fid);
    } catch(error) { if (identity === state.bootstrap?.user.id) notify(error.message); }
  });
  if ($("evidenceForm")) $("evidenceForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const form = new FormData(event.currentTarget);
      await api("/api/threads/" + fid + "/evidence", { method: "POST", body: form });
      await openThread(fid);
      notify("Evidence attached");
    } catch (error) { notify(error.message); }
  });
  $("commentForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await api("/api/threads/" + fid + "/comments", { method: "POST", body: JSON.stringify({ body: $("commentText").value }) });
      await openThread(fid);
      notify("Comment added");
    } catch (e) { notify(e.message); }
  });
  if (conflict) restoreDraft(draft, t.status);
}
function statusConflict(fid, conflict) {
  const detail = $("threadDetail");
  const actions = detail.querySelectorAll("button[data-status], form button");
  actions.forEach(button => { button.disabled = true; });
  const reload = document.createElement("button");
  reload.type = "button";
  reload.className = "button-ghost";
  reload.textContent = "Load latest feedback";
  conflict.textContent = "Another update was saved first. Load the latest decision to review it. Your draft text will stay here. ";
  conflict.append(reload);
  reload.focus();
  reload.addEventListener("click", async () => {
    reload.disabled = true;
    try {
      await openThread(fid, conflict);
    } catch (error) {
      if (conflict.isConnected && $("threadDialog").open) {
        reload.disabled = false;
        reload.focus();
        notify(error.message);
      }
    }
  });
}

function restoreDraft(draft, status) {
  const message = $("detailConflict");
  message.tabIndex = -1;
  message.textContent = "Latest status is " + labelFor(status) + ". Review the changes before submitting. Nothing was sent again.";
  for (const [id, label, value] of draft) {
    const field = $(id);
    if (field) {
      field.value = value;
    } else {
      const saved = document.createElement("p");
      saved.textContent = label + " (unsent) — " + value;
      message.append(saved);
    }
  }
  message.focus();
}

async function changeStatus(fid, status) {
  const conflict = $("detailConflict");
  const dialog = $("threadDialog");
  const identity = state.bootstrap?.user.id;
  const active = () => dialog.open && conflict?.isConnected && identity === state.bootstrap?.user.id;
  if (!active() || String(state.selected) !== String(fid)) return;
  const buttons = dialog.querySelectorAll("button[data-status]");
  if ([...buttons].some(button => button.disabled)) return;
  buttons.forEach(button => { button.disabled = true; });
  try {
    const progress_note = $("progressEvidence")?.value || "";
    const payload = { status, progress_note, expected_version: state.selectedVersion };
    if (status === "CLOSED" && state.selectedRequiresAction) {
      payload.judgement = $("reviewJudgement")?.value || null;
      payload.review_note = $("reviewNote")?.value || "";
    }
    await api("/api/threads/" + fid + "/status", { method: "POST", body: JSON.stringify(payload) });
    if (!active()) return;
    dialog.close();
    await refresh();
    focusThreadCard(fid);
    notify("Progress updated");
  } catch (error) {
    if (!active()) return;
    if (error.status === 409) {
      statusConflict(fid, conflict);
    } else {
      buttons.forEach(button => { button.disabled = false; });
      notify(error.message);
    }
  }
}
$("entraLogout").addEventListener("click", async () => {
  try {
    await api("/auth/logout", { method: "POST" });
    window.location.assign("/");
  } catch (error) { notify(error.message); }
});
$("identitySelect").addEventListener("change", async (event) => {
  const picker = event.currentTarget;
  const nextIdentity = picker.value;
  picker.disabled = true;
  const navButtons = [...document.querySelectorAll("[data-page]")];
  navButtons.forEach(button => { button.disabled = true; });
  try {
    if (state.page === "bulk") await window.bulkFeedback.flush();
    window.notifications?.stop();
    state.identity = nextIdentity;
    teamsLookup.clear();
    state.bootstrap = null;
    state.threads = [];
    state.targets = [];
    state.learnerFilter = "all";
    state.cohortFilter = "all";
    $("threadDialog").close();
    $("newDialog").close();
    $("app").innerHTML = '<p class="loading">Loading your workspace…</p>';
    await refresh();
  } finally {
    picker.disabled = false;
    if (document.activeElement === document.body) picker.focus();
    navButtons.forEach(button => { button.disabled = false; });
  }
});
document.addEventListener("keydown", event => {
  if (event.defaultPrevented || event.isComposing || event.repeat || event.key !== "Escape") return;
  const dialog = event.target.closest("dialog[open]");
  if (!dialog) return;
  event.preventDefault();
  dialog.close();
});
document.addEventListener("click", async (event) => {
  const page = event.target.closest("[data-page]");
  if (page) {
    if (state.page === "bulk") await window.bulkFeedback.flush();
    state.page = page.dataset.page;
    updateNavigation();
    await render();
    return;
  }
  const close = event.target.closest("[data-close]");
  if (close) { $(close.dataset.close).close(); return; }
  const open = event.target.closest("[data-open]");
  if (open) { try { await openThread(open.dataset.open); } catch (e) { notify(e.message); } return; }
  const check = event.target.closest("[data-reconcile]");
  if (check) { await checkReportIntegrity(check); return; }
  const documentButton = event.target.closest("[data-document]");
  if (documentButton) {
    const identity = state.bootstrap?.user.id;
    try {
      const response = await fetch(documentButton.dataset.document, {method:"POST", credentials:"same-origin",
        headers:state.mode === "demo" ? {"X-Demo-User":state.identity} : {"X-CSRF-Token":state.bootstrap?.csrf_token || ""}});
      if (!response.ok) throw new Error((await response.json()).detail || "Document unavailable.");
      const blob = await response.blob();
      if (state.bootstrap?.user.id !== identity) return;
      const url = URL.createObjectURL(blob);
      const link = window.document.createElement("a");
      link.href = url;
      link.download = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1] || "feedback.docx";
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) { if (state.bootstrap?.user.id === identity) notify(error.message); }
    return;
  }
  const evidence = event.target.closest("[data-evidence]");
  if (evidence) {
    const [fid, eid] = evidence.dataset.evidence.split(":");
    try {
      const res = await fetch("/api/threads/" + fid + "/evidence/" + eid, {
        credentials: "same-origin",
        headers: state.mode === "demo" ? { "X-Demo-User": state.identity } : {},
      });
      if (!res.ok) throw new Error("Evidence download was not permitted.");
      const blob = await res.blob();
      const link = window.document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = evidence.dataset.filename;
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (error) { notify(error.message); }
    return;
  }
  const targetReview = event.target.closest("[data-target-status]");
  if (targetReview) {
    const tid = targetReview.dataset.targetId;
    const reason = document.querySelector('[data-target-reason="' + tid + '"]')?.value.trim() || "";
    if (reason.length < 15) { notify("Explain your teacher review decision in at least 15 characters."); return; }
    try {
      await api("/api/targets/" + tid + "/status", {
        method: "POST",
        body: JSON.stringify({ status: targetReview.dataset.targetStatus, reason }),
      });
      await refresh();
      notify("Tutor target decision recorded");
    } catch (error) { notify(error.message); }
    return;
  }
  const targetLink = event.target.closest("[data-target-link]");
  if (targetLink) {
    const tid = targetLink.dataset.targetLink;
    const chosen = document.querySelector('[data-link-select="' + tid + '"]')?.value;
    if (!chosen) { notify("Choose a feedback action to link."); return; }
    try {
      await api("/api/targets/" + tid + "/links", {
        method: "POST", body: JSON.stringify({ feedback_id: Number(chosen) }),
      });
      await refresh();
      notify("Feedback linked to the long-term target");
    } catch (error) { notify(error.message); }
    return;
  }
  const status = event.target.closest("[data-status]");
  if (status) { await changeStatus(status.dataset.id, status.dataset.status); return; }
});
$("cohortSelect").addEventListener("change", populateFeedbackChoices);
$("assignmentSelect").addEventListener("change", () => populateFeedbackRubricsAndTargets());
$("learnerSelect").addEventListener("change", () => populateFeedbackRubricsAndTargets());
$("addCriterionButton").addEventListener("click", () => {
  const assignment = state.bootstrap.assignments.find((a) =>
    a.id === $("assignmentSelect").value && a.cohort_id === $("cohortSelect").value);
  if (!assignment) return notify("Select a teaching assignment first.");
  $("criterionForm").reset();
  $("criterionError").textContent = "";
  $("criterionContext").textContent = assignment.module + " · " + assignment.title;
  $("criterionDialog").showModal();
});
$("criterionForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const aid = $("assignmentSelect").value;
  const payload = Object.fromEntries(new FormData(event.currentTarget).entries());
  payload.cohort_id = $("cohortSelect").value;
  try {
    const criterion = await api("/api/assignments/" + encodeURIComponent(aid) + "/criteria", {
      method: "POST", body: JSON.stringify(payload),
    });
    state.bootstrap.criteria.push(criterion);
    populateFeedbackRubricsAndTargets(criterion.id);
    $("criterionDialog").close();
    notify("Assessment criterion added");
  } catch (error) { $("criterionError").textContent = error.message; $("criterionError").focus(); }
});
document.addEventListener("submit", async (event) => {
  if (event.target.id !== "targetForm") return;
  event.preventDefault();
  const payload = Object.fromEntries(new FormData(event.target).entries());
  try {
    await api("/api/targets", { method: "POST", body: JSON.stringify(payload) });
    await refresh();
    notify("Long-term learner target created");
  } catch (error) { notify(error.message); }
});

$("newForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("createError").textContent = "";
  const form = new FormData(event.currentTarget);
  const data = Object.fromEntries(form.entries());
  data.feedback_required = $("newForm").elements.feedback_required.checked;
  data.teams_recorded_confirmed = $("newForm").elements.teams_recorded_confirmed.checked;
  if (!data.judgement) delete data.judgement;
  if (!data.criterion_id) delete data.criterion_id;
  else data.criterion_id = Number(data.criterion_id);
  if (!data.target_id) delete data.target_id;
  else data.target_id = Number(data.target_id);
  try {
    await api("/api/threads", { method: "POST", body: JSON.stringify(data) });
    $("newDialog").close();
    await refresh();
    if (document.activeElement === document.body) $("createButton")?.focus();
    notify("Teacher feedback added to the board");
  } catch (error) { $("createError").textContent = error.message; $("createError").focus(); }
});
async function initialise() {
  try {
    const res = await fetch("/api/auth-mode");
    state.mode = (await res.json()).mode;
  } catch (_) { state.mode = "disabled"; }
  const isDemo = state.mode === "demo";
  $("identityLabel").hidden = !isDemo;
  $("identitySelect").hidden = !isDemo;
  $("entraLogin").hidden = state.mode !== "entra";
  await refresh();
}
initialise();
