import type { Outcome, Summary } from "./types";

export function OutcomeBadge({ outcome }: { outcome: Outcome | null }) {
  if (outcome === null) {
    return <span className="badge badge-none">NO RUN</span>;
  }
  return <span className={`badge badge-${outcome}`}>{outcome.replace("_", " ").toUpperCase()}</span>;
}

export function SummaryCards({ summary }: { summary: Summary }) {
  return (
    <div className="cards">
      <div className="card">
        <span className="card-value">{summary.total}</span>
        <span className="card-label">Total</span>
      </div>
      <div className="card card-passed">
        <span className="card-value">{summary.passed}</span>
        <span className="card-label">Passed</span>
      </div>
      <div className="card card-failed">
        <span className="card-value">{summary.failed}</span>
        <span className="card-label">Failed</span>
      </div>
      <div className="card card-not-run">
        <span className="card-value">{summary.not_run}</span>
        <span className="card-label">Not run</span>
      </div>
    </div>
  );
}

export function ErrorBox({ message }: { message: string }) {
  return (
    <div className="error-box" role="alert">
      {message}
    </div>
  );
}

export function Loading() {
  return <p className="muted">Loading…</p>;
}
