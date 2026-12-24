function createTeamsLookup(request) {
  const dialog = $("newDialog");
  const panel = $("teamsLookup");
  const button = $("checkSubmission");
  const status = $("submissionStatus");
  const links = $("submissionLinks");
  let current = null;
  let revision = 0;

  function refresh() {
    revision++;
    links.replaceChildren();
    status.textContent = "";
    button.disabled = false;
    panel.hidden = !current?.assignments.some(item =>
      item.cohort_id === $("cohortSelect").value && item.assignment_id === $("assignmentSelect").value);
  }

  function clear() {
    current = null;
    refresh();
  }

  function active(session) {
    return current === session && session.profile === state.bootstrap && dialog.open;
  }

  async function open(profile) {
    clear();
    if (profile.user.role !== "tutor" || !profile.teams_enabled || !profile.teams_read_only) return;
    const session = {profile, assignments: []};
    current = session;
    try {
      const result = await request("/api/teams/available");
      if (!active(session) || !result.read_only || !result.enabled) return;
      session.assignments = result.assignments;
      refresh();
    } catch {
      if (active(session)) notify("Teams is unavailable. You can still enter a work link.");
    }
  }

  function showLink(value) {
    let url;
    try { url = new URL(value); } catch { return; }
    const allowed = ["teams.microsoft.com", "teams.cloud.microsoft"].includes(url.hostname) || url.hostname.endsWith(".sharepoint.com");
    if (!allowed || url.protocol !== "https:" || url.username || url.password || url.port) return;
    const link = document.createElement("a");
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.referrerPolicy = "no-referrer";
    link.textContent = "Open submitted work " + (links.childElementCount + 1) + " in a new tab";
    const paragraph = document.createElement("p");
    paragraph.append(link);
    links.append(paragraph);
  }

  button.addEventListener("click", async () => {
    if (!current || panel.hidden || button.disabled) return;
    const session = current;
    const selection = ++revision;
    const valid = () => active(session) && selection === revision;
    const learner = $("learnerSelect").value;
    const query = new URLSearchParams({cohort_id: $("cohortSelect").value, assignment_id: $("assignmentSelect").value, learner_id: learner});
    links.replaceChildren();
    button.disabled = true;
    status.textContent = "Checking Teams…";
    try {
      const result = await request("/api/teams/submissions?" + query, {method: "POST"});
      if (!valid()) return;
      const row = result.rows.find(item => item.learner_id === learner);
      if (!row || row.status === "no_submission") {
        status.textContent = "No individual submission found. You can enter a work link manually.";
        return;
      }
      row.links.forEach(showLink);
      status.textContent = "Teams status — " + row.status + ". " +
        (links.childElementCount ? "Links are for viewing only." : "No work link available.");
    } catch {
      if (valid()) status.textContent = "Could not check this submission. You can enter a work link manually.";
    } finally {
      if (valid()) button.disabled = false;
    }
  });
  dialog.addEventListener("close", clear);
  return {open, refresh, clear};
}
