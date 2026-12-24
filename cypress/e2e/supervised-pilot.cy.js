const card = id => '.feedback-card [data-open="' + id + '"]';
const evidence = "Input 0 returned 0. Boundary test passed.";
const firstChange = "I added a test for zero and checked its output.";
const requestedChange = "Please also test an input below zero.";
const secondChange = "I confirmed the validator rejects negative input.";
const review = "Both boundary tests now pass and the validator handles negative input.";

function switchTo(identity) {
  cy.get("#identitySelect").select(identity);
  cy.get("#identitySelect").should("be.enabled").and("have.value", identity);
  cy.get("#pageStatus").should("contain", identity === "tutor-1" ? "Learner improvement board" : "My feedback board");
}

function openAction(id) {
  cy.get(card(id)).click();
  cy.get("#threadDialog").should("be.visible");
}

function moveAction(id, status, label) {
  cy.get('[data-status="' + status + '"]').click();
  cy.get("#threadDialog").should("not.be.visible");
  cy.get(card(id)).should("contain", label);
}

function comment(message) {
  cy.get("#commentText").type(message);
  cy.get("#commentForm button").click();
  cy.get("#threadDialog .dialog-status").should("contain", "Comment added");
  cy.get(".timeline").should("contain", message);
}

function checkEvidenceAccess(id) {
  const thread = "/api/threads/" + id;
  cy.get('.evidence-list [data-filename="boundary.txt"]').should("have.length", 1).then(button => {
    const [threadId, evidenceId] = button.attr("data-evidence").split(":");
    expect(threadId).to.equal(String(id));
    const url = thread + "/evidence/" + evidenceId;
    cy.intercept("GET", url).as("downloadEvidence");
    cy.wrap(button).click();
    cy.wait("@downloadEvidence").then(({ request, response }) => {
      expect(request.headers["x-demo-user"]).to.equal("tutor-1");
      expect(response.statusCode).to.equal(200);
      expect(response.headers["cache-control"]).to.equal("no-store");
      expect(response.headers["x-content-type-options"]).to.equal("nosniff");
      expect(Cypress.Buffer.from(response.body).toString("utf8")).to.equal(evidence);
    });
    cy.request({url: "/api/oversight/feedback/" + id, headers: {"X-Demo-User": "admin-1"}}).then(({body}) => {
      expect(body.read_only).to.equal(true);
      expect(body.feedback_text).to.equal("The validator handles positive input.");
      expect(body).not.to.have.property("evidence");
      expect(JSON.stringify(body)).not.to.include(evidence);
    });
    for (const [identity, status] of [["learner-2", 404], ["admin-1", 403]]) {
      for (const resource of [thread, url]) {
        cy.request({ url: resource, headers: { "X-Demo-User": identity }, failOnStatusCode: false })
          .its("status").should("eq", status);
      }
    }
  });
}

describe("Supervised pilot rehearsal", () => {
  it("keeps evidence private through a return, resubmission and tutor sign-off", () => {
    cy.request("/api/auth-mode").its("body.mode").should("eq", "demo");
    cy.request({ method: "POST", url: "/api/threads", headers: { "X-Demo-User": "tutor-1" },
      body: { assignment_id: "java", learner_id: "learner-1", cohort_id: "computing-26",
        feedback_text: "The validator handles positive input.", feedback_required: true,
        next_step: "Test the boundary at zero.", teams_reference: "Synthetic pilot rehearsal",
        teams_recorded_confirmed: true } }).then(({ status, body }) => {
      expect(status).to.equal(201);
      const id = body.id;
      cy.visit("/");
      cy.get(card(id)).should("contain", "Action required");
      switchTo("learner-1");
      openAction(id);
      moveAction(id, "IN_PROGRESS", "In progress");
      openAction(id);
      comment("I will start by testing zero.");
      cy.get('#evidenceForm input[type="file"]').selectFile({
        contents: Cypress.Buffer.from(evidence), fileName: "boundary.txt", mimeType: "text/plain",
      });
      cy.get("#evidenceForm button").click();
      cy.get("#threadDialog .dialog-status").should("contain", "Evidence attached");
      cy.get(".evidence-list").should("contain", "boundary.txt");
      cy.get("#progressEvidence").type(firstChange);
      moveAction(id, "READY_FOR_REVIEW", "Ready for review");

      switchTo("tutor-1");
      openAction(id);
      cy.get(".timeline").should("contain", firstChange);
      checkEvidenceAccess(id);
      comment(requestedChange);
      moveAction(id, "IN_PROGRESS", "In progress");

      switchTo("learner-1");
      openAction(id);
      cy.get(".timeline").should("contain", requestedChange);
      cy.get("#progressEvidence").type(secondChange);
      moveAction(id, "READY_FOR_REVIEW", "Ready for review");
      openAction(id);
      cy.get('[data-status="CLOSED"]').should("not.exist");
      cy.get('[data-close="threadDialog"]').click();

      switchTo("tutor-1");
      openAction(id);
      cy.get(".timeline").should("contain", secondChange);
      cy.get("#reviewJudgement").select("good");
      cy.get("#reviewNote").type(review);
      moveAction(id, "CLOSED", "Completed");

      switchTo("learner-1");
      cy.get(card(id)).should("contain", "Completed");
      openAction(id);
      cy.get(".timeline").should("contain", firstChange).and("contain", secondChange).and("contain", "Good: " + review);
      cy.get(".evidence-list").should("contain", "boundary.txt");
      cy.get(".detail-actions button, #evidenceForm").should("not.exist");
    });
  });
});

describe("Facilitator sheet", () => {
  it("excludes skips, prioritises stops and keeps no counts after reload", () => {
    cy.visit("/assets/pilot-session.html");
    cy.get("fieldset").should("have.length", 7);
    cy.get("#decision").should("contain", "Incomplete");
    cy.get("fieldset").first().within(() => {
      cy.get("input").eq(0).type("2");
      cy.get("input").eq(1).type("1");
      cy.get("input").eq(2).type("1");
      cy.get("input").eq(3).type("2");
    });
    cy.get("#summary").should("contain", "2 independent out of 4 attempts").and("contain", "2 skipped");
    cy.get("#decision").should("contain", "Resolve");
    cy.get("#stop").check();
    cy.get("#decision").should("contain", "Stop the session");
    cy.reload();
    cy.get("#summary").should("contain", "0 independent out of 0 attempts");
    cy.get("#stop").should("not.be.checked");
    cy.get("fieldset").each(field => cy.wrap(field).find("input").first().type("1"));
    cy.get("#access").check();
    cy.get("#decision").should("contain", "Review prompts");
    cy.get("#clear").click();
    cy.get("#summary").should("contain", "0 independent out of 0 attempts");
    cy.get("#access").should("not.be.checked");
  });
});
