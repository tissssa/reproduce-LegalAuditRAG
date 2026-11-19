describe("Gateway integration (mocked)", () => {
  it("submits a query and renders the mocked response", () => {
    cy.intercept("POST", "http://localhost:8000/query", {
      statusCode: 200,
      body: {
        allowed: true,
        reasons: [],
        violated_rules: [],
        audit_hash: "cypresshash",
        answer: {
          answer: "Cypress legal answer",
          citations: ["http://example.org/law1"],
          validity: "tentative"
        }
      }
    }).as("query");

    cy.visit("/");
    cy.findByLabelText(/legal query/i).type("Test Cypress query");
    cy.findByRole("button", { name: /submit/i }).click();

    cy.wait("@query");
    cy.findByText(/Cypress legal answer/).should("exist");
    cy.findByText(/cypresshash/).should("exist");
  });

  it("supports PDF ingest through upload then combined commit path", () => {
    cy.intercept("POST", "http://localhost:8000/ingest/upload", {
      statusCode: 200,
      body: {
        session_id: "sess-1",
        text: "Article 1 ... test content ...",
        jurisdiction_hint: "KSA",
        language: "en",
        file_path: "/tmp/uploaded.txt"
      }
    }).as("upload");

    cy.intercept("POST", "http://localhost:8000/ingest/commit/sess-1", {
      statusCode: 200,
      body: {
        session_id: "sess-1",
        reasoner_refreshed: true,
        statuses_synced: true,
        indexed_chunks: 12,
        vector_upserts: 34
      }
    }).as("commit");

    cy.visit("/");
    cy.findByRole("button", { name: /Ingest Laws/i }).click();

    cy.get("#file").selectFile(
      {
        contents: "dummy pdf content",
        fileName: "pdpl.pdf",
        mimeType: "application/pdf"
      },
      { force: true }
    );

    cy.findByRole("button", { name: /Upload PDF/i }).click();
    cy.wait("@upload");

    cy.findByText(/Session:/i).should("exist");
    cy.findByText("sess-1").should("exist");

    cy.findByRole("button", { name: /Commit PDF/i }).click();
    cy.wait("@commit");

    cy.findByText(/Indexed and committed/i).should("exist");
    cy.findByText("Indexed chunks: 12").should("exist");
    cy.findByText("Vector upserts: 34").should("exist");
    cy.findByRole("button", { name: /Commit ontology/i }).should("not.exist");
    cy.findByRole("button", { name: /Index vectors/i }).should("not.exist");
  });
});
