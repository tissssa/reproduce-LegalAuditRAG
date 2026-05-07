import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import "@testing-library/jest-dom";
import { App } from "./App";

describe("App", () => {
  let originalFetch: any;

  beforeEach(() => {
    originalFetch = (global as any).fetch;
  });

  afterEach(() => {
    (global as any).fetch = originalFetch;
  });

  it("shows validation and answer panes when a result is set", async () => {
    // Mock fetch to return a synthetic gateway response
    const mockFetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        allowed: true,
        reasons: [],
        violated_rules: [],
        audit_hash: "testhash",
        answer: {
          answer: "Test legal answer",
          citations: ["http://example.org/law1"],
          validity: "tentative"
        }
      })
    } as any);

    (global as any).fetch = mockFetch;

    render(<App />);

    const textarea = screen.getByLabelText(/legal query/i);
    fireEvent.change(textarea, { target: { value: "Test query" } });

    const button = screen.getByRole("button", { name: /submit/i });
    fireEvent.click(button);

    const status = await screen.findByTestId("validation-status");
    expect(status).toHaveTextContent(/allowed/i);
    expect(screen.getByText(/Test legal answer/)).toBeInTheDocument();
    expect(screen.getByTestId("answer-text")).toHaveStyle("white-space: pre-wrap");
    expect(screen.getByText(/testhash/)).toBeInTheDocument();
  });

  it("supports PDF ingest workflow: upload then commit", async () => {
    const mockFetch = jest.fn()
      .mockResolvedValueOnce({
        ok: true,
        text: async () => "",
        json: async () =>
          ({
            session_id: "sess-1",
            text: "Article 1 ... test content ...",
            jurisdiction_hint: "KSA",
            language: "en",
            file_path: "/tmp/uploaded.txt",
          }) as any
      })
      .mockResolvedValueOnce({
        ok: true,
        text: async () => "",
        json: async () =>
          ({
            session_id: "sess-1",
            reasoner_refreshed: true,
            statuses_synced: true,
            indexed_chunks: 12,
            vector_upserts: 34,
          }) as any
      });

    (global as any).fetch = mockFetch;

    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: /Ingest Laws/i }));

    const fileInput = screen.getByLabelText(/PDF File/i) as HTMLInputElement;
    const pdfFile = new File(["dummy pdf content"], "pdpl.pdf", {
      type: "application/pdf"
    });
    fireEvent.change(fileInput, { target: { files: [pdfFile] } });

    expect(screen.getByText(/Selected: pdpl.pdf/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Upload PDF/i }));

    expect(await screen.findByText(/Session:/)).toBeInTheDocument();
    expect(screen.getByText("sess-1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Commit PDF/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Commit PDF \(ontology \+ index\)/i }));
    expect(await screen.findByText("Indexed and committed.")).toBeInTheDocument();

    expect(screen.getByText(/Reasoner refreshed:/)).toBeInTheDocument();
    expect(screen.getByText("Indexed chunks: 12")).toBeInTheDocument();
    expect(screen.getByText("Vector upserts: 34")).toBeInTheDocument();

    expect(mockFetch).toHaveBeenCalledTimes(2);
    const firstUrl = String(mockFetch.mock.calls[0][0]);
    const secondUrl = String(mockFetch.mock.calls[1][0]);
    expect(firstUrl).toContain("/ingest/upload");
    expect(secondUrl).toContain("/ingest/commit/sess-1");

    expect(screen.queryByRole("button", { name: /Commit ontology/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Index vectors/i })).not.toBeInTheDocument();
  });
});
