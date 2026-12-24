const first = "#feedback-learner-1";
const second = "#feedback-learner-2";
const reference = '[data-global="teams_reference"]';

function writeDraft() {
  cy.get(reference).type("Synthetic reference");
  cy.get(first).type("An editable draft");
  cy.get("#draftStatus").should("contain", "Saved locally");
}

describe("Tutor browser draft retention", () => {
  beforeEach(() => {
    cy.visit("/");
    cy.window().then(win => win.feedbackDraftStore.execute("readwrite", store => store.clear()));
    cy.get("#bulkNav").click();
    cy.get("#discardDrafts").should("be.enabled");
    cy.intercept("POST", "/api/threads/bulk", () => { throw new Error("Discard must not publish feedback."); });
  });

  it("confirms the exact scope and cancels without changing local work", () => {
    writeDraft();
    cy.window().then(win => {
      const assignment = win.document.querySelector("#bulkAssignment").selectedOptions[0].text;
      const confirm = cy.stub(win, "confirm").as("confirmDiscard");
      confirm.onFirstCall().returns(false);
      confirm.onSecondCall().returns(true);
      cy.get("#discardDrafts").click();
      cy.get("@confirmDiscard").should("have.been.calledOnce").then(stub => {
        expect(stub.firstCall.args[0]).to.include("Jo Morgan").and.include("Computing Pilot A").and.include(assignment);
      });
    });
    cy.get(first).should("have.value", "An editable draft");
    cy.window().then(win => win.feedbackDraftStore.list(win.bulkFeedback.prefix())).should("have.length", 2);
    cy.get("#discardDrafts").click();
    cy.get("#draftStatus").should("contain", "drafts discarded");
    cy.get("#discardDrafts").should("have.focus");
    cy.get(reference).should("have.value", "");
    cy.get(first).should("have.value", "");
    cy.reload();
    cy.get("#bulkNav").click();
    cy.get(first).should("have.value", "");
    cy.window().then(win => win.feedbackDraftStore.list(win.bulkFeedback.prefix())).should("be.empty");
  });

  it("keeps uncertain submissions, their settings and other tutors, cohorts and assignments", () => {
    const retained = [];
    cy.window().then(async win => {
      const view = win.bulkFeedback;
      const row = view.getRow("learner-2");
      retained.push({ ...row, uncertain: true, submission: { client_key: row.client_key }, feedback_text: "Awaiting confirmation" });
      for (const part of [1, 2, 3]) {
        const scope = row.key.split("|");
        scope[part] = "other";
        retained.push({ ...row, key: scope.join("|"), feedback_text: "Unrelated draft" });
      }
      for (const draft of retained) await win.feedbackDraftStore.put(draft);
    });
    cy.reload();
    cy.get("#bulkNav").click();
    writeDraft();
    cy.get("#discardDrafts").click();
    cy.get("#draftStatus").should("contain", "drafts discarded");
    cy.get(first).should("have.value", "");
    cy.get(second).should("be.disabled").and("have.value", "Awaiting confirmation");
    cy.get(reference).should("have.value", "Synthetic reference");
    cy.window().then(async win => {
      for (const row of retained) expect(await win.feedbackDraftStore.get(row.key)).to.deep.equal(row);
      expect(await win.feedbackDraftStore.get(win.bulkFeedback.key("learner-1"))).to.be.undefined;
      expect((await win.feedbackDraftStore.get(win.bulkFeedback.key("__meta__"))).value.teams_reference).to.equal("Synthetic reference");
    });
  });

  it("rolls back the whole discard if a second tab edits a draft during confirmation", () => {
    writeDraft();
    cy.get(second).type("Original");
    cy.get("#draftStatus").should("contain", "Saved locally");
    cy.window().then(win => {
      const store = win.feedbackDraftStore, discard = store.discard.bind(store);
      cy.stub(store, "discard").callsFake(async (...args) => {
        const row = await store.get(win.bulkFeedback.key("learner-2"));
        await store.put({ ...row, feedback_text: "Newer draft from another tab" });
        return discard(...args);
      });
    });
    cy.get("#discardDrafts").click();
    cy.get("#draftStatus").should("contain", "Drafts changed");
    cy.reload();
    cy.get("#bulkNav").click();
    cy.get(first).should("have.value", "An editable draft");
    cy.get(second).should("have.value", "Newer draft from another tab");
    cy.get(reference).should("have.value", "Synthetic reference");
  });

  it("cancels if the active account changes during confirmation", () => {
    writeDraft();
    cy.window().then(win => {
      cy.stub(win, "confirm").callsFake(() => {
        const picker = win.document.querySelector("#identitySelect");
        picker.value = "learner-1";
        picker.dispatchEvent(new win.Event("change", { bubbles: true }));
        return true;
      });
    });
    cy.get("#discardDrafts").click();
    cy.get("#identitySelect").should("be.enabled").and("have.value", "learner-1");
    cy.get("#bulkNav").should("not.be.visible");
    cy.window().then(win => win.feedbackDraftStore.list("feedback-v1|tutor-1|")).should("have.length", 2);
  });
});
