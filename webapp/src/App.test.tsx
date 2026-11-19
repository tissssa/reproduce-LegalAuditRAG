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
    // IngestView fetches /ingest/law-profiles on mount (Fix 7.9) — mock that first.
    const mockFetch = jest.fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => [] as any // law-profiles response (empty — triggers fallback list)
      })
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

    // 3 fetches: law-profiles (on mount), upload, commit.
    expect(mockFetch).toHaveBeenCalledTimes(3);
    const allUrls = mockFetch.mock.calls.map((c: any[]) => String(c[0]));
    expect(allUrls.some((u: string) => u.includes("/ingest/law-profiles"))).toBe(true);
    expect(allUrls.some((u: string) => u.includes("/ingest/upload"))).toBe(true);
    expect(allUrls.some((u: string) => u.includes("/ingest/commit/sess-1"))).toBe(true);

    expect(screen.queryByRole("button", { name: /Commit ontology/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Index vectors/i })).not.toBeInTheDocument();
  });

  it("submits distinct HIPAA and HITECH law family hints", async () => {
    const mockFetch = jest.fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => [
          { law_family: "HIPAA", jurisdiction: "US_HIPAA", legal_instrument: "HIPAA", citation_patterns: [], provision_map: {}, iri_keywords: [], query_label_aliases: [], jurisdiction_aliases: [], supersession_query_patterns: [], conflict_law_pairs: [], consent_article_numbers: [], builtin: true },
          { law_family: "HITECH", jurisdiction: "US_HIPAA", legal_instrument: "HITECH Act", citation_patterns: [], provision_map: {}, iri_keywords: [], query_label_aliases: [], jurisdiction_aliases: [], supersession_query_patterns: [], conflict_law_pairs: [], consent_article_numbers: [], builtin: true },
        ] as any
      })
      .mockResolvedValueOnce({
        ok: true,
        text: async () => "",
        json: async () => ({
          session_id: "sess-hitech",
          text: "Sec. 13402 breach notification",
          jurisdiction_hint: "US_HIPAA",
          law_family_hint: "HITECH",
          language: null,
          file_path: "/tmp/hitech.txt",
        }) as any
      });

    (global as any).fetch = mockFetch;

    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: /Ingest Laws/i }));

    const fileInput = screen.getByLabelText(/PDF File/i) as HTMLInputElement;
    const pdfFile = new File(["dummy pdf content"], "hipaa2009.pdf", {
      type: "application/pdf"
    });
    fireEvent.change(fileInput, { target: { files: [pdfFile] } });

    const lawProfileSelect = await screen.findByLabelText(/Law profile/i);
    fireEvent.change(lawProfileSelect, { target: { value: "HITECH" } });
    fireEvent.click(screen.getByRole("button", { name: /Upload PDF/i }));

    expect(await screen.findByText("sess-hitech")).toBeInTheDocument();
    const uploadBody = mockFetch.mock.calls[1][1].body as FormData;
    expect(uploadBody.get("law_family_hint")).toBe("HITECH");
    expect(uploadBody.get("jurisdiction_hint")).toBe("US_HIPAA");
  });
});
