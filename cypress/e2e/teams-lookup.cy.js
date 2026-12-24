describe("Tutor Teams lookup with synthetic responses", () => {
  function openLookup() {
    cy.intercept("GET", "/api/bootstrap", req => {
      req.continue(res => {
        res.body.teams_enabled = true;
        res.body.teams_read_only = true;
      });
    });
    cy.intercept("GET", "/api/teams/available", {
      enabled: true, read_only: true, assignments: [{ cohort_id: "computing-26", assignment_id: "java" }],
    }).as("available");
    cy.visit("/");
    cy.get("#createButton").click();
    cy.wait("@available");
    cy.get("#cohortSelect").select("computing-26");
    cy.get("#assignmentSelect").select("java");
    cy.get("#learnerSelect").select("learner-1");
  }

  it("shows only the selected learner’s links and preserves the manual handoff", () => {
    const url = "https://school.sharepoint.com/synthetic";
    cy.intercept("POST", "/api/teams/submissions?*", { rows: [
      {learner_id: "learner-2", status: "submitted", links: ["https://school.sharepoint.com/other"]},
      {learner_id: "learner-1", status: "submitted", links: [url, "http://teams.microsoft.com/link", "https://teams.microsoft.com.example.org", "https://user@teams.microsoft.com"]},
    ] }).as("lookup");
    openLookup();
    cy.get("@lookup.all").should("have.length", 0);
    cy.get("#checkSubmission").click();
    cy.wait("@lookup").its("request.query").should("deep.equal", {cohort_id: "computing-26", assignment_id: "java", learner_id: "learner-1"});
    cy.get("#submissionStatus").should("contain", "submitted");
    cy.get("#submissionLinks a").should("have.length", 1).and("have.attr", "href", url);
    cy.get("#submissionLinks a").should("have.attr", "rel", "noopener noreferrer");
    cy.get("#newForm [name=work_url]").should("have.value", "");
    cy.get("#newForm [name=teams_recorded_confirmed]").should("not.be.checked");
    cy.get("#learnerSelect").select("learner-2");
    cy.get("#submissionLinks").should("be.empty");
    cy.get("#submissionStatus").should("be.empty");
    cy.get("#assignmentSelect").find("option").then(options => {
      const other = [...options].find(option => option.value !== "java");
      expect(other).to.exist;
      cy.get("#assignmentSelect").select(other.value);
      cy.get("#teamsLookup").should("not.be.visible");
    });
  });

  it("discards a late response and handles an unavailable service", () => {
    openLookup();
    cy.intercept("POST", "/api/teams/submissions?*", {delay: 700, body: {rows: [
      {learner_id: "learner-1", status: "submitted", links: ["https://school.sharepoint.com/old"]},
    ]}}).as("delayedLookup");
    cy.get("#checkSubmission").click();
    cy.get("#learnerSelect").select("learner-2");
    cy.wait("@delayedLookup");
    cy.get("#submissionLinks").should("be.empty");
    cy.get("#submissionStatus").should("be.empty");
    cy.intercept("POST", "/api/teams/submissions?*", {statusCode: 503, body: {detail: "Test outage"}});
    cy.get("#checkSubmission").click();
    cy.get("#submissionStatus").should("contain", "manually");
    cy.get("#newForm [name=work_url]").should("be.enabled");
    cy.get("#newDialog .close-icon").click();
    cy.get("#submissionStatus").should("be.empty");
  });
});
