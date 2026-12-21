import { Fragment, useCallback, useEffect, useState } from "react";
import { api, download, navigate } from "../api";
import { ErrorBox, Loading, OutcomeBadge, SummaryCards } from "../components";
import type { Evidence, Report, TestResult } from "../types";

interface Props {
  runId: string;
}

export default function RunView({ runId }: Props) {
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [evidence, setEvidence] = useState<Evidence | null>(null);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Report>(`/api/runs/${runId}`)
      .then(setReport)
      .catch((reason: Error) => setError(reason.message));
  }, [runId]);

  useEffect(() => {
    load();
  }, [load]);

  async function toggleEvidence(result: TestResult) {
    if (expanded === result.test_id) {
      setExpanded(null);
      setEvidence(null);
      return;
    }
    setExpanded(result.test_id);
    setEvidence(null);
    setEvidenceError(null);
    try {
      const payload = await api<{ evidence: Evidence }>(
        `/api/runs/${runId}/results/${encodeURIComponent(result.test_id)}/evidence`,
      );
      setEvidence(payload.evidence);
    } catch (reason) {
      setEvidenceError(reason instanceof Error ? reason.message : String(reason));
    }
  }

  async function saveReport(kind: "json" | "md") {
    setDownloading(kind);
    setError(null);
    try {
      await download(
        `/api/runs/${runId}/report.${kind}`,
        `report-${runId.slice(0, 8)}.${kind}`,
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setDownloading(null);
    }
  }

  if (!report && !error) return <Loading />;
  if (!report) return <ErrorBox message={error ?? "Report unavailable"} />;

  return (
    <section>
      <div className="run-header">
        <div>
          <h1>{report.title}</h1>
          <p className="muted">
            {report.project_key && (
              <>
                <button
                  className="link"
                  type="button"
                  onClick={() => navigate(`#/projects/${report.project_key}`)}
                >
                  {report.project_key}
                </button>{" "}
                ·{" "}
              </>
            )}
            target <code>{report.base_url}</code> · generated{" "}
            {new Date(report.generated_at).toLocaleString()}
          </p>
        </div>
        <div className="actions">
          <button type="button" onClick={() => void saveReport("json")} disabled={!!downloading}>
            {downloading === "json" ? "Saving…" : "Download JSON"}
          </button>
          <button type="button" onClick={() => void saveReport("md")} disabled={!!downloading}>
            {downloading === "md" ? "Saving…" : "Download Markdown"}
          </button>
        </div>
      </div>

      {error && <ErrorBox message={error} />}

      <SummaryCards summary={report.summary} />

      <div className="panel">
        <h2>Results</h2>
        <table>
          <thead>
            <tr>
              <th>Test</th>
              <th>Check</th>
              <th>Outcome</th>
              <th>Expected</th>
              <th>Actual</th>
            </tr>
          </thead>
          <tbody>
            {report.results.map((result) => (
              <Fragment key={result.test_id}>
                <tr className="clickable" onClick={() => void toggleEvidence(result)}>
                  <td>
                    <div>{result.name}</div>
                    <code className="muted">{result.test_id}</code>
                  </td>
                  <td>
                    <code>{result.check}</code>
                  </td>
                  <td>
                    <OutcomeBadge outcome={result.outcome} />
                  </td>
                  <td>{result.expected}</td>
                  <td>
                    {result.actual}
                    {result.reason && <div className="reason">{result.reason}</div>}
                  </td>
                </tr>
                {expanded === result.test_id && (
                  <tr>
                    <td colSpan={5}>
                      <EvidencePanel
                        evidence={evidence}
                        error={evidenceError}
                        expected={result}
                      />
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>

      {report.gaps.length > 0 && (
        <div className="panel">
          <h2>Coverage notes</h2>
          <ul className="tight">
            {report.gaps.map((gap) => (
              <li key={gap}>{gap}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="panel meta-panel">
        <h2>Provenance</h2>
        <ul className="tight">
          <li>
            Spec SHA-256: <code>{report.spec_sha256}</code>
          </li>
          <li>
            Plan SHA-256: <code>{report.plan_hash}</code>
          </li>
          <li>
            Spec: {report.spec_title} v{report.spec_version}
          </li>
        </ul>
      </div>
    </section>
  );
}

function EvidencePanel({
  evidence,
  error,
  expected,
}: {
  evidence: Evidence | null;
  error: string | null;
  expected: TestResult;
}) {
  if (error) return <ErrorBox message={error} />;
  if (!evidence) return <Loading />;

  return (
    <div className="evidence">
      <h3>Evidence</h3>
      {evidence.request && (
        <p>
          <strong>Request:</strong> <code>{evidence.request.method}</code>{" "}
          <code>{evidence.request.url}</code>
          {evidence.request.json_body != null && (
            <pre>{JSON.stringify(evidence.request.json_body, null, 2)}</pre>
          )}
        </p>
      )}
      {evidence.response ? (
        <>
          <p>
            <strong>Response:</strong> HTTP {evidence.response.status_code ?? "—"}
            {evidence.response.elapsed_ms != null && ` · ${evidence.response.elapsed_ms.toFixed(1)} ms`}
            {evidence.response.error && ` · ${evidence.response.error}`}
          </p>
          <pre>
            {typeof evidence.response.body === "string"
              ? evidence.response.body
              : JSON.stringify(evidence.response.body, null, 2)}
          </pre>
        </>
      ) : (
        <p className="muted">No response was recorded.</p>
      )}
      <p className="muted">
        Expected: {expected.expected} · Actual: {expected.actual}
      </p>
    </div>
  );
}
