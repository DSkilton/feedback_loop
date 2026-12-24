describe("Conflicting feedback updates", () => {
  it("keeps a learner's explanation when another tab moves the action back", () => {
    const tutor = { "X-Demo-User": "tutor-1" };
    const learner = { "X-Demo-User": "learner-1" };
    cy.request({ method: "POST", url: "/api/threads", headers: tutor, body: {
      assignment_id: "java", learner_id: "learner-1", cohort_id: "computing-26",
      feedback_text: "Test the boundary", next_step: "Check zero", teams_reference: "Parallel test",
      teams_recorded_confirmed: true, feedback_required: true,
    }}).then(({ body }) => {
      const url = "/api/threads/" + body.id + "/status";
      const update = (status, version) => cy.request({ method: "POST", url, headers: learner,
        body: { status, expected_version: version } });
      update("IN_PROGRESS", body.version);
      cy.visit("/");
      cy.get("#identitySelect").should("be.visible").select("learner-1");
      cy.get("#bulkNav").should("not.be.visible");
      cy.get('[data-open="' + body.id + '"]').first().click();
      cy.get("#progressEvidence").type("I checked zero and negative values.");
      cy.get("#commentText").type("Draft question");
      update("ACTION_REQUIRED", body.version + 1);
      cy.get('[data-status="READY_FOR_REVIEW"]').click();
      cy.get("#detailConflict button").should("have.focus").click();
      cy.get("#detailConflict").should("contain", "Action required").and("contain", "I checked zero and negative values.");
      cy.get("#commentText").should("have.value", "Draft question");
      cy.get('[data-status="READY_FOR_REVIEW"]').should("not.exist");
      cy.request({ url: "/api/threads/" + body.id, headers: learner }).then(({ body: latest }) => {
        expect(latest.version).to.equal(body.version + 2);
        expect(latest.timeline.map(item => item.text).join(" ")).not.to.include("I checked zero");
      });
    });
  });
});
