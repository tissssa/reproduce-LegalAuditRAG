import React, { useState } from "react";
import type {
  GatewayAnswer,
  BatchRunResponse,
  IngestionPreview,
  CommitResult
} from "./types";

const DEFAULT_GATEWAY_URL =
  (globalThis as any).__LEGAL_AUDITOR_GATEWAY_URL__ ||
  "http://localhost:8000";

type View = "query" | "ingest" | "batch";

export const App: React.FC = () => {
  const [view, setView] = useState<View>("query");

  return (
    <div style={{ fontFamily: "system-ui, sans-serif", margin: "2rem" }}>
      <h1>Legal Rule Auditor</h1>
      <nav style={{ marginBottom: "1rem" }}>
        <button
          type="button"
          onClick={() => setView("query")}
          style={{
            marginRight: "0.5rem",
            fontWeight: view === "query" ? "bold" : "normal"
          }}
        >
          Query
        </button>
        <button
          type="button"
          onClick={() => setView("ingest")}
          style={{ fontWeight: view === "ingest" ? "bold" : "normal" }}
        >
          Ingest Laws
        </button>
        <button
          type="button"
          onClick={() => setView("batch")}
          style={{ fontWeight: view === "batch" ? "bold" : "normal" }}
        >
          Batch
        </button>
      </nav>

      {view === "query" ? (
        <QueryView />
      ) : view === "ingest" ? (
        <IngestView />
      ) : (
        <BatchView />
      )}
    </div>
  );
};

const QueryView: React.FC = () => {
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<GatewayAnswer | null>(null);

  const handleSubmit: React.FormEventHandler = async (e) => {
    e.preventDefault();
    setError(null);
    setResult(null);
    if (!query.trim()) {
      setError("Please enter a legal question first.");
      return;
    }
    setLoading(true);
    try {
      const resp = await fetch(`${DEFAULT_GATEWAY_URL}/query`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: query, language: "en" })
      });
      if (!resp.ok) {
        const text = await resp.text();
        throw new Error(text || resp.statusText);
      }
      const data: GatewayAnswer = await resp.json();
      setResult(data);
    } catch (err: any) {
      setError(err.message || "Failed to contact gateway.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <form onSubmit={handleSubmit}>
        <label htmlFor="query">Legal query</label>
        <textarea
          id="query"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          rows={4}
          style={{ display: "block", width: "100%", marginTop: "0.5rem" }}
          placeholder="Ask about data privacy, cross-border transfers, jurisdictions..."
        />
        <button
          type="submit"
          disabled={loading}
          style={{ marginTop: "0.75rem" }}
        >
          {loading ? "Analyzing..." : "Submit"}
        </button>
      </form>

      {error && (
        <div
          role="alert"
          style={{
            marginTop: "1rem",
            padding: "0.75rem",
            border: "1px solid #c00",
            color: "#c00"
          }}
        >
          {error}
        </div>
      )}

      {result && (
        <div style={{ marginTop: "1.5rem" }}>
          <ValidationSummary result={result} />
          <AnswerPanel result={result} />
          <AuditPanel result={result} />
        </div>
      )}
    </div>
  );
};

type ResultProps = {
  result: GatewayAnswer;
};

const ValidationSummary: React.FC<ResultProps> = ({ result }) => {
  const statusColor = result.allowed ? "#0a0" : "#c00";
  const statusText = result.allowed ? "Allowed" : "Blocked";
  return (
    <section aria-label="Validation summary">
      <h2>Validation</h2>
      <p>
        Status:{" "}
        <strong style={{ color: statusColor }} data-testid="validation-status">
          {statusText}
        </strong>
      </p>
      {result.reasons.length > 0 && (
        <ul>
          {result.reasons.map((r, idx) => (
            <li key={idx}>{r}</li>
          ))}
        </ul>
      )}
    </section>
  );
};

const AnswerPanel: React.FC<ResultProps> = ({ result }) => {
  const answer = result.answer;
  return (
    <section aria-label="LLM answer">
      <h2>Answer</h2>
      <div
        data-testid="answer-text"
        style={{
          whiteSpace: "pre-wrap",
          lineHeight: 1.55,
          overflowWrap: "anywhere"
        }}
      >
        {answer.answer}
      </div>
      {answer.citations.length > 0 && (
        <>
          <h3>Citations</h3>
          <ul>
            {answer.citations.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
};

const AuditPanel: React.FC<ResultProps> = ({ result }) => {
  return (
    <section aria-label="Audit">
      <h2>Audit</h2>
      <p>
        Audit hash: <code>{result.audit_hash || "N/A"}</code>
      </p>
    </section>
  );
};

const IngestView: React.FC = () => {
  const [file, setFile] = useState<File | null>(null);
  const [jurisdictionHint, setJurisdictionHint] = useState("");
  const [language, setLanguage] = useState("");
  const [isUploading, setIsUploading] = useState(false);
  const [isCommitting, setIsCommitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<IngestionPreview | null>(null);
  const [commitResult, setCommitResult] = useState<CommitResult | null>(null);

  const handleUpload: React.FormEventHandler = async (e) => {
    e.preventDefault();
    setError(null);
    setPreview(null);
    setCommitResult(null);

    if (!file) {
      setError("Please upload a PDF file for ingestion.");
      return;
    }
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setError("PDF files are required for this workflow.");
      return;
    }

    const formData = new FormData();
    if (file) {
      formData.append("file", file, file.name);
    }
    if (jurisdictionHint) {
      formData.append("jurisdiction_hint", jurisdictionHint);
    }
    if (language) {
      formData.append("language", language);
    }

    setIsUploading(true);
    try {
      const resp = await fetch(`${DEFAULT_GATEWAY_URL}/ingest/upload`, {
        method: "POST",
        body: formData
      });
      if (!resp.ok) {
        const text = await resp.text();
        throw new Error(text || resp.statusText);
      }
      const data: IngestionPreview = await resp.json();
      setPreview(data);
    } catch (err: any) {
      setError(err.message || "Failed to upload for ingestion.");
    } finally {
      setIsUploading(false);
    }
  };

  const handleCommit = async () => {
    if (!preview) {
      setError("No ingestion session to commit. Upload first.");
      return;
    }
    setError(null);
    setCommitResult(null);
    setIsCommitting(true);

    try {
      const resp = await fetch(
        `${DEFAULT_GATEWAY_URL}/ingest/commit/${preview.session_id}`,
        {
          method: "POST"
        }
      );
      if (!resp.ok) {
        const text = await resp.text();
        throw new Error(text || resp.statusText);
      }
      const data: CommitResult = await resp.json();
      setCommitResult(data);
    } catch (err: any) {
      setError(err.message || "Failed to commit/index ingestion.");
    } finally {
      setIsCommitting(false);
    }
  };

  const isPdf = Boolean(file && file.name.toLowerCase().endsWith(".pdf"));
  const canUpload = Boolean(file && isPdf && !isUploading);
  const canCommit = Boolean(preview && !isCommitting);
  const hasCommitted = commitResult !== null;
  const isBusy = isUploading || isCommitting;

  return (
    <div>
      <form onSubmit={handleUpload}>
        <fieldset style={{ marginBottom: "1rem" }}>
          <legend>Upload law document</legend>
          <div style={{ marginBottom: "0.5rem" }}>
            <label htmlFor="file">PDF File</label>
            <input
              id="file"
              type="file"
              accept=".pdf,application/pdf"
              disabled={isBusy}
              onChange={(e) => {
                const f = e.target.files?.[0] ?? null;
                setFile(f);
                setPreview(null);
                setCommitResult(null);
                if (f && !f.name.toLowerCase().endsWith(".pdf")) {
                  setError("PDF files are required for this workflow.");
                } else {
                  setError(null);
                }
              }}
            />
          </div>
          <div style={{ marginBottom: "0.5rem" }}>
            <label htmlFor="jurisdiction">Jurisdiction</label>
            <select
              id="jurisdiction"
              value={jurisdictionHint}
              disabled={isBusy}
              onChange={(e) => setJurisdictionHint(e.target.value)}
            >
              <option value="">(unspecified)</option>
              <option value="KSA">KSA</option>
              <option value="EU">EU</option>
              <option value="US">US</option>
              <option value="US_HIPAA">US HIPAA</option>
            </select>
          </div>
          <div style={{ marginBottom: "0.5rem" }}>
            <label htmlFor="language">Language</label>
            <input
              id="language"
              type="text"
              value={language}
              disabled={isBusy}
              onChange={(e) => setLanguage(e.target.value)}
              placeholder="e.g. en, ar"
            />
          </div>
        </fieldset>
        <p style={{ marginTop: "0.25rem", minHeight: "1.25rem" }}>
          {file ? `Selected: ${file.name}` : "No PDF selected."}
        </p>
        <button type="submit" disabled={!canUpload}>
          {isUploading ? "Uploading PDF..." : "Upload PDF"}
        </button>
      </form>

      {error && (
        <div
          role="alert"
          style={{
            marginTop: "1rem",
            padding: "0.75rem",
            border: "1px solid #c00",
            color: "#c00"
          }}
        >
          {error}
        </div>
      )}

      {preview && (
        <section style={{ marginTop: "1.5rem" }} aria-label="Ingestion preview">
          <h2>Preview</h2>
          <p>
            Session: <code>{preview.session_id}</code>
          </p>
          <p>
            Jurisdiction hint:{" "}
            {preview.jurisdiction_hint || "(unspecified)"}
          </p>
          <p>Language: {preview.language || "(unspecified)"}</p>
          {preview.file_path && (
            <p>
              Stored file: <code>{preview.file_path}</code>
            </p>
          )}
          <h3>Document snippet</h3>
          <p>
            {preview.text.length > 500
              ? `${preview.text.slice(0, 500)}...`
              : preview.text}
          </p>
          <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.5rem" }}>
            <button type="button" onClick={handleCommit} disabled={!canCommit}>
              {isCommitting ? "Committing..." : "Commit PDF (ontology + index)"}
            </button>
            {hasCommitted && (
              <span role="status" style={{ color: "#0a0" }}>
                Indexed and committed.
              </span>
            )}
          </div>
        </section>
      )}

      {commitResult && (
        <section style={{ marginTop: "1rem" }} aria-label="Ingestion commit">
          <h2>Commit result</h2>
          <p>
            Session: <code>{commitResult.session_id}</code>
          </p>
          <p>
            Reasoner refreshed:{" "}
            <strong>
              {commitResult.reasoner_refreshed ? "Yes" : "No (check logs)"}
            </strong>
          </p>
          {commitResult.indexed_chunks !== undefined && (
            <p>Indexed chunks: {commitResult.indexed_chunks ?? "N/A"}</p>
          )}
          {commitResult.vector_upserts !== undefined && (
            <p>Vector upserts: {commitResult.vector_upserts ?? "N/A"}</p>
          )}
          {commitResult.statuses_synced !== undefined && (
            <p>
              Statuses synced:{" "}
              <strong>
                {commitResult.statuses_synced ? "Yes" : "No (check logs)"}
              </strong>
            </p>
          )}
          {commitResult.message && <p>{commitResult.message}</p>}
        </section>
      )}

    </div>
  );
};

const BatchView: React.FC = () => {
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BatchRunResponse | null>(null);

  const handleSubmit: React.FormEventHandler = async (e) => {
    e.preventDefault();
    setError(null);
    setResult(null);
    if (!file) {
      setError("Please select a .jsonl file first.");
      return;
    }

    const formData = new FormData();
    formData.append("file", file, file.name);

    setLoading(true);
    try {
      const resp = await fetch(`${DEFAULT_GATEWAY_URL}/batch_query`, {
        method: "POST",
        body: formData
      });
      if (!resp.ok) {
        const text = await resp.text();
        throw new Error(text || resp.statusText);
      }
      const data: BatchRunResponse = await resp.json();
      setResult(data);
    } catch (err: any) {
      setError(err.message || "Batch run failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <form onSubmit={handleSubmit}>
        <fieldset style={{ marginBottom: "1rem" }}>
          <legend>Batch queries</legend>
          <div style={{ marginBottom: "0.5rem" }}>
            <label htmlFor="batchFile">JSONL file</label>
            <input
              id="batchFile"
              type="file"
              accept=".jsonl"
              onChange={(e) => {
                const f = e.target.files?.[0] ?? null;
                setFile(f);
              }}
            />
            {file && (
              <p style={{ marginTop: "0.25rem" }}>
                Selected: <strong>{file.name}</strong>
              </p>
            )}
          </div>
          <p style={{ color: "#555" }}>
            Upload a JSONL file where each line is {"{\"text\": \"...\", \"language\": \"en\"}"}.
          </p>
        </fieldset>
        <button type="submit" disabled={loading}>
          {loading ? "Running batch..." : "Run batch"}
        </button>
      </form>

      {error && (
        <div
          role="alert"
          style={{
            marginTop: "1rem",
            padding: "0.75rem",
            border: "1px solid #c00",
            color: "#c00"
          }}
        >
          {error}
        </div>
      )}

      {result && (
        <section style={{ marginTop: "1.5rem" }} aria-label="Batch result">
          <h2>Batch summary</h2>
          <p>
            Run ID: <code>{result.run_id}</code>
          </p>
          <ul>
            <li>Total: {result.summary.total}</li>
            <li>Allowed: {result.summary.allowed}</li>
            <li>Blocked: {result.summary.blocked}</li>
            <li>Failed: {result.summary.failed}</li>
            <li>RAG hit rate: {Math.round(result.summary.rag_hit_rate * 100)}%</li>
            <li>
              Validator allow rate:{" "}
              {Math.round(result.summary.validator_allow_rate * 100)}%
            </li>
            <li>
              Total latency (ms): p50 {Math.round(result.summary.latency_total_ms.p50)} | p95{" "}
              {Math.round(result.summary.latency_total_ms.p95)} | p99{" "}
              {Math.round(result.summary.latency_total_ms.p99)}
            </li>
          </ul>
          <p>
            Download:{" "}
            <a href={`${DEFAULT_GATEWAY_URL}${result.download_url}`} target="_blank" rel="noreferrer">
              {result.download_url}
            </a>
          </p>
          {result.summary.errors.length > 0 && (
            <details>
              <summary>Errors ({result.summary.errors.length})</summary>
              <ul>
                {result.summary.errors.map((e, idx) => (
                  <li key={idx}>{e}</li>
                ))}
              </ul>
            </details>
          )}
        </section>
      )}
    </div>
  );
};
