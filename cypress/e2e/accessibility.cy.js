const keys = Cypress.Keyboard.Keys;
const card = id => '.feedback-card [data-open="' + id + '"]';

function activate(selector) {
  cy.get(selector).focus().should("have.focus");
  cy.press(selector === ".skip-link" ? keys.ENTER : keys.SPACE);
}

function openCard(id) {
  activate(card(id));
  cy.get("#threadDialog").should("be.visible");
}

function switchView(id, heading) {
  cy.get("#identitySelect").select(id);
  cy.get("#identitySelect").should("be.enabled");
  cy.get("#pageStatus").should("contain", heading);
}

function expectStatus(id, status) {
  cy.get("#threadDialog").should("not.be.visible");
  cy.get(card(id)).should("contain", status).and("have.focus");
}

function fitsWidth(selector) {
  cy.get(selector).should(([element]) => {
    expect(element.scrollWidth, selector).to.be.at.most(element.clientWidth + 1);
  });
}

describe("Keyboard access to the feedback board", () => {
  beforeEach(() => {
    cy.visit("/");
    cy.get("#createButton").should("be.visible");
  });

  it("skips navigation and restores focus through both tutor dialogs", () => {
    activate(".skip-link");
    cy.get("#app").should("have.focus");
    cy.press(keys.TAB);
    cy.get("#createButton").should("have.focus").and("have.css", "outline-style", "solid");
    cy.press(keys.SPACE);
    cy.get("#cohortSelect").should("have.focus");
    cy.press(keys.TAB);
    cy.get("#assignmentSelect").should("have.focus");
    activate("#addCriterionButton");
    cy.get('#criterionForm [name="code"]').should("have.focus");
    cy.press(keys.ESC);
    cy.get("#criterionDialog").should("not.be.visible");
    cy.get("#addCriterionButton").should("have.focus");
    cy.press(keys.ESC);
    cy.get("#createButton").should("have.focus");
    cy.get("#boardNav").should("have.attr", "aria-current", "page");
    switchView("admin-1", "Learning progress overview");
    cy.get("#reportsNav").should("have.attr", "aria-current", "page");
    cy.get(".feedback-card").should("not.exist");
  });

  it("shares, discusses and closes one action, with only the tutor allowed to close it", () => {
    activate("#createButton");
    cy.get("#assignmentSelect").select("java");
    cy.get("#learnerSelect").select("learner-1");
    cy.get('#newForm [name="feedback_text"]').type("The class uses a clear constructor.");
    cy.get('#newForm [name="teams_reference"]').type("Synthetic Java assignment");
    cy.get('#newForm [name="teams_recorded_confirmed"]').check();
    activate('#newForm [type="submit"]');
    cy.get("#createError").should("contain", "next step").and("have.focus").and("have.attr", "role", "alert");
    cy.get('#newForm [name="next_step"]').type("Add a test for zero.");
    cy.intercept("POST", "/api/threads").as("createFeedback");
    activate('#newForm [type="submit"]');
    cy.wait("@createFeedback").then(({ response }) => {
      expect(response.statusCode).to.equal(201);
      const id = response.body.id;
      cy.get("#toast").should("contain", "Teacher feedback added");
      cy.get("#createButton").should("have.focus");
      switchView("learner-1", "My feedback board");
      openCard(id);
      cy.get('[data-close="threadDialog"]').should("have.focus");
      cy.get('[data-status="CLOSED"]').should("not.exist");
      activate('[data-status="IN_PROGRESS"]');
      expectStatus(id, "In progress");
      openCard(id);
      cy.get("#commentText").type("Should zero be allowed?");
      activate("#commentForm button");
      cy.get("#threadDialog [role=status].dialog-status").should("contain", "Comment added");
      cy.get("#commentText").should("have.focus");
      cy.get("#progressEvidence").type("Added the zero input test and checked the result.");
      activate('[data-status="READY_FOR_REVIEW"]');
      expectStatus(id, "Ready for review");
      const url = "/api/threads/" + id;
      const headers = { "X-Demo-User": "learner-1" };
      cy.request({ url, headers }).then(({ body }) => {
        cy.request({ method: "POST", url: url + "/status", headers, failOnStatusCode: false,
          body: { expected_version: body.version, status: "CLOSED" } }).its("status").should("eq", 403);
      });
      switchView("tutor-1", "Learner improvement board");
      openCard(id);
      cy.get(".timeline").should("contain", "Added the zero input test");
      cy.get("#reviewJudgement").select("good");
      cy.get("#reviewNote").type("The extra test covers the boundary case.");
      activate('[data-status="CLOSED"]');
      expectStatus(id, "Completed");
      switchView("learner-1", "My feedback board");
      openCard(id);
      cy.get(".timeline").should("contain", "The extra test covers the boundary case.");
      cy.get(".detail-actions button").should("not.exist");
      cy.press(keys.ESC);
      expectStatus(id, "Completed");
    });
  });

  it("keeps information-only feedback off the action board after reopening", () => {
    cy.request({ method: "POST", url: "/api/threads", headers: { "X-Demo-User": "tutor-1" },
      body: { assignment_id: "java", learner_id: "learner-1", cohort_id: "computing-26",
        feedback_text: "Well explained.", feedback_required: false, teams_reference: "Synthetic Java",
        teams_recorded_confirmed: true } }).then(({ body }) => {
      cy.reload();
      openCard(body.id);
      activate('[data-status="CLOSED"]');
      expectStatus(body.id, "Completed");
      openCard(body.id);
      activate('[data-status="INFORMATION"]');
      expectStatus(body.id, "For information");
      cy.get(".information-list " + card(body.id)).should("exist");
      cy.get(".kanban " + card(body.id)).should("not.exist");
    });
  });

  it("fits the tutor board, creation form and learner conversation at 320 CSS pixels", () => {
    cy.viewport(320, 640);
    fitsWidth("html");
    activate("#createButton");
    cy.get("#newDialog").should("be.visible");
    fitsWidth("#newForm");
    cy.press(keys.ESC);
    cy.get("#newDialog").should("not.be.visible");
    switchView("learner-1", "My feedback board");
    fitsWidth("html");
    openCard(2);
    fitsWidth("#threadDetail");
    cy.press(keys.ESC);
    cy.get(card(2)).should("have.focus");
  });
});
