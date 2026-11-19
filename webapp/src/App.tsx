import React, { useState, useEffect } from "react";
import type {
  GatewayAnswer,
  BatchRunResponse,
  IngestionPreview,
  CommitResult,
  LawProfileResponse,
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
          style={{ marginRight: "0.5rem", fontWeight: view === "ingest" ? "bold" : "normal" }}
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

/* ─── Query view ──────────────────────────────────────────────────────────── */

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

/* ─── Shared helpers ──────────────────────────────────────────────────────── */

const CHIP_STYLE: React.CSSProperties = {
  background: "#e8e8e8",
  padding: "0.1rem 0.4rem",
  borderRadius: "3px",
  display: "inline-flex",
  alignItems: "center",
  gap: "0.25rem",
  fontSize: "0.9em",
};

const CHIP_BTN_STYLE: React.CSSProperties = {
  border: "none",
  background: "none",
  cursor: "pointer",
  padding: 0,
  color: "#666",
  lineHeight: 1,
};

const TagInput: React.FC<{
  tags: string[];
  onChange: (tags: string[]) => void;
  placeholder?: string;
}> = ({ tags, onChange, placeholder }) => {
  const [input, setInput] = useState("");

  const addTag = () => {
    const t = input.trim();
    if (t && !tags.includes(t)) onChange([...tags, t]);
    setInput("");
  };

  return (
    <div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.25rem", marginBottom: "0.4rem" }}>
        {tags.map((tag, i) => (
          <span key={i} style={CHIP_STYLE}>
            {tag}
            <button
              type="button"
              style={CHIP_BTN_STYLE}
              onClick={() => onChange(tags.filter((_, j) => j !== i))}
            >×</button>
          </span>
        ))}
      </div>
      <div style={{ display: "flex", gap: "0.4rem" }}>
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); addTag(); }
          }}
          placeholder={placeholder ?? "Type and press Enter"}
          style={{ flex: 1, minWidth: 0 }}
        />
        <button type="button" onClick={addTag}>Add</button>
      </div>
    </div>
  );
};

const PairInput: React.FC<{
  pairs: [string, string][];
  onChange: (pairs: [string, string][]) => void;
}> = ({ pairs, onChange }) => {
  const [a, setA] = useState("");
  const [b, setB] = useState("");

  const addPair = () => {
    const ta = a.trim(); const tb = b.trim();
    if (ta && tb) { onChange([...pairs, [ta, tb]]); setA(""); setB(""); }
  };

  return (
    <div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.25rem", marginBottom: "0.4rem" }}>
        {pairs.map(([la, lb], i) => (
          <span key={i} style={CHIP_STYLE}>
            {la} ↔ {lb}
            <button
              type="button"
              style={CHIP_BTN_STYLE}
              onClick={() => onChange(pairs.filter((_, j) => j !== i))}
            >×</button>
          </span>
        ))}
      </div>
      <div style={{ display: "flex", gap: "0.4rem", alignItems: "center" }}>
        <input type="text" value={a} onChange={(e) => setA(e.target.value)} placeholder="Law A" style={{ flex: 1, minWidth: 0 }} />
        <span style={{ color: "#666" }}>↔</span>
        <input type="text" value={b} onChange={(e) => setB(e.target.value)} placeholder="Law B" style={{ flex: 1, minWidth: 0 }} />
        <button type="button" onClick={addPair}>Add</button>
      </div>
    </div>
  );
};

/* ─── Law Profile Form ────────────────────────────────────────────────────── */

type ProvisionRow = {
  section_number: string;
  legal_topic: string;
  legal_function: string;
  legal_instrument: string;
};

type CitationPatternEntry = { pattern: string; testInput: string };

type ProfileFormState = {
  law_family: string;
  jurisdiction: string;
  legal_instrument: string;
  citation_patterns: CitationPatternEntry[];
  provision_rows: ProvisionRow[];
  iri_keywords: string[];
  query_label_aliases: string[];
  jurisdiction_aliases: string[];
  supersession_query_patterns: string[];
  conflict_law_pairs: [string, string][];
  consent_article_numbers: string[];
};

const EMPTY_FORM: ProfileFormState = {
  law_family: "",
  jurisdiction: "",
  legal_instrument: "",
  citation_patterns: [{ pattern: "", testInput: "" }],
  provision_rows: [],
  iri_keywords: [],
  query_label_aliases: [],
  jurisdiction_aliases: [],
  supersession_query_patterns: [],
  conflict_law_pairs: [],
  consent_article_numbers: [],
};

const sectionStyle: React.CSSProperties = {
  border: "1px solid #ddd",
  borderRadius: "4px",
  marginBottom: "0.75rem",
};

const summaryStyle: React.CSSProperties = {
  padding: "0.6rem 0.8rem",
  cursor: "pointer",
  fontWeight: 600,
  background: "#f5f5f5",
  userSelect: "none",
};

const sectionBodyStyle: React.CSSProperties = {
  padding: "0.75rem",
};

const fieldStyle: React.CSSProperties = {
  marginBottom: "0.6rem",
};

const labelStyle: React.CSSProperties = {
  display: "block",
  marginBottom: "0.2rem",
  fontSize: "0.9em",
  fontWeight: 500,
};

function _regexTest(pattern: string, input: string): boolean | null {
  if (!pattern || !input) return null;
  try { return new RegExp(pattern, "i").test(input); }
  catch { return null; }
}

const LawProfileForm: React.FC<{ onSaved?: () => void }> = ({ onSaved }) => {
  const [form, setForm] = useState<ProfileFormState>(EMPTY_FORM);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitOk, setSubmitOk] = useState(false);

  const set = <K extends keyof ProfileFormState>(key: K, value: ProfileFormState[K]) =>
    setForm((f) => ({ ...f, [key]: value }));

  const handleSubmit: React.FormEventHandler = async (e) => {
    e.preventDefault();
    setSubmitError(null);
    setSubmitOk(false);
    if (!form.law_family.trim() || !form.jurisdiction.trim() || !form.legal_instrument.trim()) {
      setSubmitError("Law Family, Jurisdiction, and Legal Instrument are required.");
      return;
    }
    const provision_map: Record<string, { legal_topic: string; legal_function: string; legal_instrument?: string }> = {};
    for (const row of form.provision_rows) {
      if (row.section_number.trim()) {
        provision_map[row.section_number.trim()] = {
          legal_topic: row.legal_topic,
          legal_function: row.legal_function,
          legal_instrument: row.legal_instrument || undefined,
        };
      }
    }
    const payload = {
      law_family: form.law_family.trim(),
      jurisdiction: form.jurisdiction.trim(),
      legal_instrument: form.legal_instrument.trim(),
      citation_patterns: form.citation_patterns.map((e) => e.pattern).filter(Boolean),
      provision_map,
      iri_keywords: form.iri_keywords,
      query_label_aliases: form.query_label_aliases,
      jurisdiction_aliases: form.jurisdiction_aliases,
      supersession_query_patterns: form.supersession_query_patterns,
      conflict_law_pairs: form.conflict_law_pairs,
      consent_article_numbers: form.consent_article_numbers,
    };
    setSubmitting(true);
    try {
      const resp = await fetch(`${DEFAULT_GATEWAY_URL}/ingest/law-profile`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!resp.ok) {
        const text = await resp.text();
        throw new Error(text || resp.statusText);
      }
      setForm(EMPTY_FORM);
      setSubmitOk(true);
      onSaved?.();
    } catch (err: any) {
      setSubmitError(err.message || "Failed to save profile.");
    } finally {
      setSubmitting(false);
    }
  };

  const updatePattern = (i: number, field: keyof CitationPatternEntry, value: string) =>
    set("citation_patterns", form.citation_patterns.map((e, j) => j === i ? { ...e, [field]: value } : e));

  const updateProvisionRow = (i: number, field: keyof ProvisionRow, value: string) =>
    set("provision_rows", form.provision_rows.map((r, j) => j === i ? { ...r, [field]: value } : r));

  const previewPayload = {
    law_family: form.law_family,
    jurisdiction: form.jurisdiction,
    legal_instrument: form.legal_instrument,
    citation_patterns: form.citation_patterns.map((e) => e.pattern).filter(Boolean),
    provision_map: Object.fromEntries(
      form.provision_rows
        .filter((r) => r.section_number.trim())
        .map((r) => [r.section_number, { legal_topic: r.legal_topic, legal_function: r.legal_function, legal_instrument: r.legal_instrument || undefined }])
    ),
    iri_keywords: form.iri_keywords,
    query_label_aliases: form.query_label_aliases,
    jurisdiction_aliases: form.jurisdiction_aliases,
    supersession_query_patterns: form.supersession_query_patterns,
    conflict_law_pairs: form.conflict_law_pairs,
    consent_article_numbers: form.consent_article_numbers,
  };

  return (
    <form onSubmit={handleSubmit} aria-label="Law profile form">
      <h3>Add Law Profile</h3>

      {/* Section 1 — Basic Info */}
      <details open style={sectionStyle}>
        <summary style={summaryStyle}>1. Basic Info</summary>
        <div style={sectionBodyStyle}>
          <div style={fieldStyle}>
            <label style={labelStyle} htmlFor="lp-law-family">Law Family <span style={{ color: "#c00" }}>*</span></label>
            <input id="lp-law-family" type="text" value={form.law_family} onChange={(e) => set("law_family", e.target.value)} placeholder="e.g. CCPA" required style={{ width: "100%" }} />
          </div>
          <div style={fieldStyle}>
            <label style={labelStyle} htmlFor="lp-jurisdiction">Jurisdiction <span style={{ color: "#c00" }}>*</span></label>
            <input id="lp-jurisdiction" type="text" value={form.jurisdiction} onChange={(e) => set("jurisdiction", e.target.value)} placeholder="e.g. US_CCPA" required style={{ width: "100%" }} />
          </div>
          <div style={fieldStyle}>
            <label style={labelStyle} htmlFor="lp-instrument">Legal Instrument <span style={{ color: "#c00" }}>*</span></label>
            <input id="lp-instrument" type="text" value={form.legal_instrument} onChange={(e) => set("legal_instrument", e.target.value)} placeholder="e.g. California Consumer Privacy Act" required style={{ width: "100%" }} />
          </div>
        </div>
      </details>

      {/* Section 2 — Citation Detection */}
      <details style={sectionStyle}>
        <summary style={summaryStyle}>2. Citation Detection</summary>
        <div style={sectionBodyStyle}>
          <p style={{ marginTop: 0, fontSize: "0.85em", color: "#555" }}>Each regex is matched against text to extract article/section references. Test field shows ✓ / ✗.</p>
          {form.citation_patterns.map((entry, i) => {
            const result = _regexTest(entry.pattern, entry.testInput);
            return (
              <div key={i} style={{ display: "flex", gap: "0.5rem", alignItems: "center", marginBottom: "0.5rem" }}>
                <input
                  type="text"
                  value={entry.pattern}
                  onChange={(e) => updatePattern(i, "pattern", e.target.value)}
                  placeholder="Regex, e.g. \\b(1798\\.\\d+)\\b"
                  style={{ flex: 2, minWidth: 0 }}
                  aria-label={`Citation pattern ${i + 1}`}
                />
                <input
                  type="text"
                  value={entry.testInput}
                  onChange={(e) => updatePattern(i, "testInput", e.target.value)}
                  placeholder="Test string"
                  style={{ flex: 1, minWidth: 0 }}
                  aria-label={`Test input ${i + 1}`}
                />
                <span style={{ width: "1.2em", textAlign: "center" }}>
                  {result === true ? "✓" : result === false ? "✗" : ""}
                </span>
                <button type="button" onClick={() => set("citation_patterns", form.citation_patterns.filter((_, j) => j !== i))} disabled={form.citation_patterns.length === 1}>−</button>
              </div>
            );
          })}
          <button type="button" onClick={() => set("citation_patterns", [...form.citation_patterns, { pattern: "", testInput: "" }])}>+ Add pattern</button>
        </div>
      </details>

      {/* Section 3 — Provision Map */}
      <details style={sectionStyle}>
        <summary style={summaryStyle}>3. Provision Map</summary>
        <div style={sectionBodyStyle}>
          <p style={{ marginTop: 0, fontSize: "0.85em", color: "#555" }}>Maps extracted section numbers to legal metadata.</p>
          {form.provision_rows.length > 0 && (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85em", marginBottom: "0.5rem" }}>
              <thead>
                <tr>
                  {["Section #", "Legal Topic", "Legal Function", "Legal Instrument", ""].map((h) => (
                    <th key={h} style={{ textAlign: "left", padding: "0.2rem 0.3rem", borderBottom: "1px solid #ddd" }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {form.provision_rows.map((row, i) => (
                  <tr key={i}>
                    {(["section_number", "legal_topic", "legal_function", "legal_instrument"] as (keyof ProvisionRow)[]).map((field) => (
                      <td key={field} style={{ padding: "0.2rem 0.3rem" }}>
                        <input
                          type="text"
                          value={row[field]}
                          onChange={(e) => updateProvisionRow(i, field, e.target.value)}
                          style={{ width: "100%", minWidth: "5rem" }}
                          aria-label={`${field} row ${i + 1}`}
                        />
                      </td>
                    ))}
                    <td style={{ padding: "0.2rem 0.3rem" }}>
                      <button type="button" onClick={() => set("provision_rows", form.provision_rows.filter((_, j) => j !== i))}>Delete</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <button type="button" onClick={() => set("provision_rows", [...form.provision_rows, { section_number: "", legal_topic: "", legal_function: "", legal_instrument: "" }])}>+ Add row</button>
        </div>
      </details>

      {/* Section 4 — Jurisdiction Aliases */}
      <details style={sectionStyle}>
        <summary style={summaryStyle}>4. Jurisdiction Aliases</summary>
        <div style={sectionBodyStyle}>
          <div style={fieldStyle}>
            <label style={labelStyle}>IRI Keywords</label>
            <TagInput tags={form.iri_keywords} onChange={(t) => set("iri_keywords", t)} placeholder='e.g. ccpa' />
          </div>
          <div style={fieldStyle}>
            <label style={labelStyle}>Query Label Aliases</label>
            <TagInput tags={form.query_label_aliases} onChange={(t) => set("query_label_aliases", t)} placeholder='e.g. ccpa, california' />
          </div>
          <div style={fieldStyle}>
            <label style={labelStyle}>Jurisdiction Aliases</label>
            <TagInput tags={form.jurisdiction_aliases} onChange={(t) => set("jurisdiction_aliases", t)} placeholder='e.g. US_CCPA, CA, CALIFORNIA' />
          </div>
        </div>
      </details>

      {/* Section 5 — Safety Rules */}
      <details style={sectionStyle}>
        <summary style={summaryStyle}>5. Safety Rules</summary>
        <div style={sectionBodyStyle}>
          <div style={fieldStyle}>
            <label style={labelStyle}>Supersession Query Patterns <span style={{ fontWeight: 400, color: "#555" }}>(regex)</span></label>
            <TagInput tags={form.supersession_query_patterns} onChange={(t) => set("supersession_query_patterns", t)} placeholder='e.g. before ccpa 2018' />
          </div>
          <div style={fieldStyle}>
            <label style={labelStyle}>Conflict Law Pairs</label>
            <PairInput pairs={form.conflict_law_pairs} onChange={(p) => set("conflict_law_pairs", p)} />
          </div>
          <div style={fieldStyle}>
            <label style={labelStyle}>Consent Article Numbers</label>
            <TagInput tags={form.consent_article_numbers} onChange={(t) => set("consent_article_numbers", t)} placeholder='e.g. 1798.100' />
          </div>
        </div>
      </details>

      {/* Profile JSON preview */}
      <details style={{ marginBottom: "0.75rem" }}>
        <summary style={{ cursor: "pointer", fontSize: "0.85em", color: "#555" }}>Profile preview — this is what will be saved</summary>
        <pre style={{ background: "#f5f5f5", padding: "0.75rem", overflowX: "auto", fontSize: "0.8em", marginTop: "0.4rem", border: "1px solid #ddd", borderRadius: "4px" }}>
          {JSON.stringify(previewPayload, null, 2)}
        </pre>
      </details>

      {submitError && (
        <div role="alert" style={{ color: "#c00", marginBottom: "0.5rem" }}>{submitError}</div>
      )}
      {submitOk && (
        <div role="status" style={{ color: "#0a0", marginBottom: "0.5rem" }}>Profile saved successfully.</div>
      )}

      <button type="submit" disabled={submitting}>
        {submitting ? "Saving..." : "Save profile"}
      </button>
    </form>
  );
};

/* ─── Registered Profiles List ────────────────────────────────────────────── */

const RegisteredProfilesList: React.FC<{ refreshKey?: number }> = ({ refreshKey }) => {
  const [profiles, setProfiles] = useState<LawProfileResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchProfiles = async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch(`${DEFAULT_GATEWAY_URL}/ingest/law-profiles`);
      if (!resp.ok) throw new Error(resp.statusText);
      setProfiles(await resp.json());
    } catch (err: any) {
      setError(err.message || "Failed to load profiles.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchProfiles(); }, [refreshKey]);

  const handleDelete = async (law_family: string) => {
    setError(null);
    try {
      const resp = await fetch(
        `${DEFAULT_GATEWAY_URL}/ingest/law-profile/${encodeURIComponent(law_family)}`,
        { method: "DELETE" }
      );
      if (!resp.ok) {
        const text = await resp.text();
        throw new Error(text || resp.statusText);
      }
      await fetchProfiles();
    } catch (err: any) {
      setError(err.message || "Failed to delete profile.");
    }
  };

  return (
    <section aria-label="Registered law profiles" style={{ marginTop: "1.5rem" }}>
      <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", marginBottom: "0.5rem" }}>
        <h3 style={{ margin: 0 }}>Registered Profiles</h3>
        <button type="button" onClick={fetchProfiles} style={{ fontSize: "0.8em" }}>Refresh</button>
      </div>

      {error && <div role="alert" style={{ color: "#c00", marginBottom: "0.5rem" }}>{error}</div>}
      {loading ? (
        <p>Loading profiles…</p>
      ) : profiles.length === 0 ? (
        <p style={{ color: "#555" }}>No profiles found.</p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
          {profiles.map((p) => (
            <li key={p.law_family} style={{ borderBottom: "1px solid #eee", padding: "0.4rem 0", display: "flex", alignItems: "flex-start", gap: "0.75rem" }}>
              <details style={{ flex: 1 }}>
                <summary style={{ cursor: "pointer" }}>
                  <strong>{p.law_family}</strong>
                  <span style={{ marginLeft: "0.4rem", color: "#555" }}>({p.jurisdiction})</span>
                  {(p.is_builtin || p.builtin) && (
                    <span style={{ marginLeft: "0.5rem", background: "#007acc", color: "#fff", padding: "0.1rem 0.3rem", borderRadius: "3px", fontSize: "0.72em" }}>
                      built-in
                    </span>
                  )}
                  <span style={{ marginLeft: "0.5rem", color: "#888", fontSize: "0.82em" }}>
                    {Object.keys(p.provision_map || {}).length} provisions · {(p.iri_keywords || []).length + (p.query_label_aliases || []).length} aliases
                  </span>
                </summary>
                <div style={{ marginTop: "0.35rem", marginLeft: "1rem", fontSize: "0.88em", color: "#444" }}>
                  <p style={{ margin: "0.15rem 0" }}><strong>Legal instrument:</strong> {p.legal_instrument}</p>
                  {(p.jurisdiction_aliases || []).length > 0 && (
                    <p style={{ margin: "0.15rem 0" }}><strong>Jurisdiction aliases:</strong> {p.jurisdiction_aliases.join(", ")}</p>
                  )}
                  {(p.consent_article_numbers || []).length > 0 && (
                    <p style={{ margin: "0.15rem 0" }}><strong>Consent articles:</strong> {p.consent_article_numbers.join(", ")}</p>
                  )}
                </div>
              </details>
              {!(p.is_builtin || p.builtin) && (
                <button
                  type="button"
                  onClick={() => handleDelete(p.law_family)}
                  style={{ color: "#c00", border: "1px solid #c00", background: "none", cursor: "pointer", padding: "0.15rem 0.4rem", borderRadius: "3px", flexShrink: 0, fontSize: "0.85em" }}
                >
                  Delete
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
};

/* ─── Ingest view ─────────────────────────────────────────────────────────── */

const FALLBACK_LAW_PROFILE_OPTIONS = [
  { law_family: "HIPAA", jurisdiction: "US_HIPAA", label: "HIPAA (US_HIPAA)" },
  { law_family: "HITECH", jurisdiction: "US_HIPAA", label: "HITECH (US_HIPAA)" },
  { law_family: "GDPR", jurisdiction: "EU", label: "GDPR (EU)" },
  { law_family: "PDPL", jurisdiction: "KSA", label: "PDPL (KSA)" },
];

type IngestSubTab = "upload" | "profiles";

const IngestView: React.FC = () => {
  const [subTab, setSubTab] = useState<IngestSubTab>("upload");
  const [profileRefreshKey, setProfileRefreshKey] = useState(0);

  // Dynamic law profile list. The option value must be law_family, because
  // HIPAA and HITECH intentionally share the same US_HIPAA jurisdiction.
  const [lawProfileOptions, setLawProfileOptions] = useState(FALLBACK_LAW_PROFILE_OPTIONS);
  useEffect(() => {
    fetch(`${DEFAULT_GATEWAY_URL}/ingest/law-profiles`)
      .then((r) => (r.ok ? r.json() : Promise.reject(r.statusText)))
      .then((data: LawProfileResponse[]) => {
        const options = data.map((p) => ({
          law_family: p.law_family,
          jurisdiction: p.jurisdiction,
          label: `${p.law_family} (${p.jurisdiction})`,
        }));
        setLawProfileOptions(options.length > 0 ? options : FALLBACK_LAW_PROFILE_OPTIONS);
      })
      .catch(() => setLawProfileOptions(FALLBACK_LAW_PROFILE_OPTIONS));
  }, []);

  // PDF upload state
  const [file, setFile] = useState<File | null>(null);
  const [selectedLawFamily, setSelectedLawFamily] = useState("");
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

    if (!file) { setError("Please upload a PDF file for ingestion."); return; }
    if (!file.name.toLowerCase().endsWith(".pdf")) { setError("PDF files are required for this workflow."); return; }

    const formData = new FormData();
    formData.append("file", file, file.name);
    const selectedProfile = lawProfileOptions.find((p) => p.law_family === selectedLawFamily);
    if (selectedProfile?.jurisdiction) formData.append("jurisdiction_hint", selectedProfile.jurisdiction);
    if (selectedProfile?.law_family) formData.append("law_family_hint", selectedProfile.law_family);
    if (language) formData.append("language", language);

    setIsUploading(true);
    try {
      const resp = await fetch(`${DEFAULT_GATEWAY_URL}/ingest/upload`, { method: "POST", body: formData });
      if (!resp.ok) { const text = await resp.text(); throw new Error(text || resp.statusText); }
      setPreview(await resp.json());
    } catch (err: any) {
      setError(err.message || "Failed to upload for ingestion.");
    } finally {
      setIsUploading(false);
    }
  };

  const handleCommit = async () => {
    if (!preview) { setError("No ingestion session to commit. Upload first."); return; }
    setError(null);
    setCommitResult(null);
    setIsCommitting(true);
    try {
      const resp = await fetch(`${DEFAULT_GATEWAY_URL}/ingest/commit/${preview.session_id}`, { method: "POST" });
      if (!resp.ok) { const text = await resp.text(); throw new Error(text || resp.statusText); }
      setCommitResult(await resp.json());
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

  const subTabBtn = (tab: IngestSubTab, label: string) => (
    <button
      type="button"
      onClick={() => setSubTab(tab)}
      style={{
        marginRight: "0.5rem",
        fontWeight: subTab === tab ? "bold" : "normal",
        background: "none",
        border: "none",
        borderBottom: subTab === tab ? "2px solid #007acc" : "2px solid transparent",
        cursor: "pointer",
        padding: "0.3rem 0.5rem",
        fontSize: "1em",
      }}
    >
      {label}
    </button>
  );

  return (
    <div>
      {/* Fix 7.5: sub-tab navigation */}
      <div style={{ borderBottom: "1px solid #ddd", marginBottom: "1rem" }}>
        {subTabBtn("upload", "PDF Upload")}
        {subTabBtn("profiles", "Law Profiles")}
      </div>

      {subTab === "upload" && (
        <>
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
                <label htmlFor="law-profile">Law profile</label>
                <select
                  id="law-profile"
                  value={selectedLawFamily}
                  disabled={isBusy}
                  onChange={(e) => setSelectedLawFamily(e.target.value)}
                >
                  <option value="">(unspecified)</option>
                  {lawProfileOptions.map((p) => (
                    <option key={p.law_family} value={p.law_family}>{p.label}</option>
                  ))}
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
            <div role="alert" style={{ marginTop: "1rem", padding: "0.75rem", border: "1px solid #c00", color: "#c00" }}>
              {error}
            </div>
          )}

          {preview && (
            <section style={{ marginTop: "1.5rem" }} aria-label="Ingestion preview">
              <h2>Preview</h2>
              <p>Session: <code>{preview.session_id}</code></p>
              <p>Law profile hint: {preview.law_family_hint || "(unspecified)"}</p>
              <p>Jurisdiction hint: {preview.jurisdiction_hint || "(unspecified)"}</p>
              <p>Language: {preview.language || "(unspecified)"}</p>
              {preview.file_path && <p>Stored file: <code>{preview.file_path}</code></p>}
              <h3>Document snippet</h3>
              <p>{preview.text.length > 500 ? `${preview.text.slice(0, 500)}...` : preview.text}</p>
              <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.5rem" }}>
                <button type="button" onClick={handleCommit} disabled={!canCommit}>
                  {isCommitting ? "Committing..." : "Commit PDF (ontology + index)"}
                </button>
                {hasCommitted && <span role="status" style={{ color: "#0a0" }}>Indexed and committed.</span>}
              </div>
            </section>
          )}

          {commitResult && (
            <section style={{ marginTop: "1rem" }} aria-label="Ingestion commit">
              <h2>Commit result</h2>
              <p>Session: <code>{commitResult.session_id}</code></p>
              <p>Reasoner refreshed: <strong>{commitResult.reasoner_refreshed ? "Yes" : "No (check logs)"}</strong></p>
              {commitResult.indexed_chunks !== undefined && <p>Indexed chunks: {commitResult.indexed_chunks ?? "N/A"}</p>}
              {commitResult.vector_upserts !== undefined && <p>Vector upserts: {commitResult.vector_upserts ?? "N/A"}</p>}
              {commitResult.statuses_synced !== undefined && (
                <p>Statuses synced: <strong>{commitResult.statuses_synced ? "Yes" : "No (check logs)"}</strong></p>
              )}
              {commitResult.message && <p>{commitResult.message}</p>}
            </section>
          )}
        </>
      )}

      {/* Fix 7.5–7.8: Law Profiles sub-tab */}
      {subTab === "profiles" && (
        <>
          <LawProfileForm onSaved={() => setProfileRefreshKey((k) => k + 1)} />
          <RegisteredProfilesList refreshKey={profileRefreshKey} />
        </>
      )}
    </div>
  );
};

/* ─── Batch view ──────────────────────────────────────────────────────────── */

const BatchView: React.FC = () => {
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BatchRunResponse | null>(null);

  const handleSubmit: React.FormEventHandler = async (e) => {
    e.preventDefault();
    setError(null);
    setResult(null);
    if (!file) { setError("Please select a .jsonl file first."); return; }

    const formData = new FormData();
    formData.append("file", file, file.name);

    setLoading(true);
    try {
      const resp = await fetch(`${DEFAULT_GATEWAY_URL}/batch_query`, { method: "POST", body: formData });
      if (!resp.ok) { const text = await resp.text(); throw new Error(text || resp.statusText); }
      setResult(await resp.json());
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
              onChange={(e) => { const f = e.target.files?.[0] ?? null; setFile(f); }}
            />
            {file && <p style={{ marginTop: "0.25rem" }}>Selected: <strong>{file.name}</strong></p>}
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
        <div role="alert" style={{ marginTop: "1rem", padding: "0.75rem", border: "1px solid #c00", color: "#c00" }}>
          {error}
        </div>
      )}

      {result && (
        <section style={{ marginTop: "1.5rem" }} aria-label="Batch result">
          <h2>Batch summary</h2>
          <p>Run ID: <code>{result.run_id}</code></p>
          <ul>
            <li>Total: {result.summary.total}</li>
            <li>Allowed: {result.summary.allowed}</li>
            <li>Blocked: {result.summary.blocked}</li>
            <li>Failed: {result.summary.failed}</li>
            <li>RAG hit rate: {Math.round(result.summary.rag_hit_rate * 100)}%</li>
            <li>Validator allow rate: {Math.round(result.summary.validator_allow_rate * 100)}%</li>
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
                {result.summary.errors.map((e, idx) => (<li key={idx}>{e}</li>))}
              </ul>
            </details>
          )}
        </section>
      )}
    </div>
  );
};
