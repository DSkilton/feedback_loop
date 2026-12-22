describe("Independent assignment verification", () => {
  it("requires independent revision approval before a learner can see an assignment", () => {
    cy.request({method:"PUT", url:"/api/organisation/staff/tutor-2/allocations/2026/27", headers:{"X-Demo-User":"admin-1"}, body:{iv_course_ids:["computing"]}});
    cy.visit("/");
    cy.get("#identitySelect").select("tutor-1");
    cy.get("#identitySelect").should("not.be.disabled");
    cy.get("#verificationNav").click();
    cy.get("#ivCreate select").select("computing-26");
    cy.get('#ivCreate input[name="title"]').type("Independent IV browser test");
    cy.get('#ivCreate input[name="module"]').type("Programming");
    cy.get('#ivCreate textarea[name="brief"]').type("Create a synthetic test application.");
    cy.get("#ivCreate button").click();
    cy.contains("h2", "Independent IV browser test").closest("section").within(() => {
      cy.contains("Draft").should("exist");
      cy.get('[data-iv-action="submit"] select').select("tutor-2");
      cy.get('[name="review_due"]').type("2099-01-01");
      cy.contains("Submit for IV").click();
    });
    cy.contains("Awaiting IV").should("exist");
    cy.get("#identitySelect").select("learner-1");
    cy.get("#identitySelect").should("not.be.disabled");
    cy.get("#verificationNav").click();
    cy.contains("Released assignments").should("exist");
    cy.contains("Independent IV browser test").should("not.exist");
    cy.get("#identitySelect").select("tutor-2");
    cy.get("#identitySelect").should("not.be.disabled");
    cy.get("#verificationNav").click();
    cy.contains("h2", "Independent IV browser test").closest("section").within(() => {
      cy.get('[data-iv-action="decision"] textarea').type("Independent review complete.");
      cy.contains("Record decision").click();
    });
    cy.contains("Approved").should("exist");
    cy.get("#identitySelect").select("tutor-1");
    cy.get("#identitySelect").should("not.be.disabled");
    cy.get("#verificationNav").click();
    cy.contains("h2", "Independent IV browser test").closest("section").contains("Release to learners").click();
    cy.contains("h2", "Independent IV browser test").closest("section").should("contain", "Released");
    cy.get("#identitySelect").select("learner-1");
    cy.get("#identitySelect").should("not.be.disabled");
    cy.get("#verificationNav").click();
    cy.contains("h2", "Independent IV browser test").should("exist");
    cy.contains("Independent review complete.").should("not.exist");
  });
});
