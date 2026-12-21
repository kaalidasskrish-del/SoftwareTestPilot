import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, navigate } from "../api";
import { ErrorBox, Loading, OutcomeBadge } from "../components";
import type { Project, RunSummary, Traceability } from "../types";

interface Props {
  projectKey: string;
}

export default function ProjectView({ projectKey }: Props) {
  const [project, setProject] = useState<Project | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [trace, setTrace] = useState<Traceability | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [baseUrl, setBaseUrl] = useState("http://127.0.0.1:8000");
  const [reqKey, setReqKey] = useState("");
  const [reqText, setReqText] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    Promise.all([
      api<Project>(`/api/projects/${projectKey}`),
      api<RunSummary[]>(`/api/projects/${projectKey}/runs`),
      api<Traceability>(`/api/projects/${projectKey}/traceability`),
    ])
      .then(([nextProject, nextRuns, nextTrace]) => {
        setProject(nextProject);
        setRuns(nextRuns);
        setTrace(nextTrace);
      })
      .catch((reason: Error) => setError(reason.message));
  }, [projectKey]);

  useEffect(() => {
    load();
  }, [load]);

  async function startRun(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const created = await api<{ run_id: string }>(`/api/projects/${projectKey}/runs`, {
        method: "POST",
        body: JSON.stringify({ base_url: baseUrl }),
      });
      navigate(`#/runs/${created.run_id}`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  async function addRequirement(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await api(`/api/projects/${projectKey}/requirements`, {
        method: "POST",
        body: JSON.stringify({ key: reqKey, text: reqText, source: "UI" }),
      });
      setReqKey("");
      setReqText("");
      load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  }

  async function linkTest(requirementKey: string, testKey: string) {
    if (!testKey) return;
    setError(null);
    try {
      await api(`/api/projects/${projectKey}/requirements/${requirementKey}/tests`, {
        method: "POST",
        body: JSON.stringify({ test_key: testKey }),
      });
      load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  }

  if (!project && !error) return <Loading />;

  const linkedTests = new Set(
    (trace?.requirements ?? []).flatMap((requirement) =>
      requirement.tests.map((test) => test.test_key),
    ),
  );
  const availableTests = (trace?.unlinked_tests ?? []).filter(
    (test) => !linkedTests.has(test.test_key),
  );

  return (
    <section>
      <h1>{project?.name ?? projectKey}</h1>
      <p className="muted">{project?.description}</p>
      {error && <ErrorBox message={error} />}

      <div className="panel">
        <h2>Start a check</h2>
        <form className="inline-form" onSubmit={startRun}>
          <input
            value={baseUrl}
            onChange={(event) => setBaseUrl(event.target.value)}
            required
            spellCheck={false}
          />
          <button type="submit" disabled={busy}>
            {busy ? "Running…" : "Run checks"}
          </button>
        </form>
        <p className="muted">
          Targets are restricted to localhost. Every failed test is recorded once and never
          retried.
        </p>
      </div>

      <div className="panel">
        <h2>Runs</h2>
        {runs.length === 0 && <p className="muted">No runs stored yet.</p>}
        <table>
          <thead>
            <tr>
              <th>Run</th>
              <th>Started</th>
              <th>Target</th>
              <th>Spec</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <tr
                key={run.run_id}
                className="clickable"
                onClick={() => navigate(`#/runs/${run.run_id}`)}
              >
                <td>
                  <code>{run.run_id.slice(0, 8)}</code>
                </td>
                <td>{run.started_at ? new Date(run.started_at).toLocaleString() : "—"}</td>
                <td>
                  <code>{run.base_url}</code>
                </td>
                <td>{run.spec_title}</td>
                <td>
                  <OutcomeBadge outcome={run.summary.failed > 0 ? "failed" : "passed"} />
                  <span className="muted">
                    {" "}
                    {run.summary.passed}/{run.summary.total}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {trace && (
        <div className="panel">
          <h2>Traceability</h2>
          <p className="muted">
            {trace.run_count} stored run{trace.run_count === 1 ? "" : "s"} ·{" "}
            {trace.requirements.length} requirement{trace.requirements.length === 1 ? "" : "s"} ·{" "}
            {trace.unlinked_tests.length} test{trace.unlinked_tests.length === 1 ? "" : "s"} not yet
            linked
          </p>

          <form className="inline-form" onSubmit={addRequirement}>
            <input
              placeholder="req-key"
              value={reqKey}
              onChange={(event) => setReqKey(event.target.value)}
              required
              pattern="[a-z0-9][a-z0-9_-]{0,63}"
            />
            <input
              placeholder="Requirement text"
              value={reqText}
              onChange={(event) => setReqText(event.target.value)}
              required
            />
            <button type="submit">Add requirement</button>
          </form>

          <table>
            <thead>
              <tr>
                <th>Requirement</th>
                <th>Covered tests</th>
                <th>Latest outcome</th>
              </tr>
            </thead>
            <tbody>
              {trace.requirements.map((requirement) => (
                <tr key={requirement.key}>
                  <td>
                    <code>{requirement.key}</code>
                    <div>{requirement.text}</div>
                  </td>
                  <td>
                    {requirement.tests.length === 0 && <span className="muted">None</span>}
                    <ul className="tight">
                      {requirement.tests.map((test) => (
                        <li key={test.test_key}>
                          <code>{test.test_key}</code>
                        </li>
                      ))}
                    </ul>
                    <select
                      defaultValue=""
                      onChange={(event) => {
                        void linkTest(requirement.key, event.target.value);
                        event.target.value = "";
                      }}
                    >
                      <option value="" disabled>
                        Link a test…
                      </option>
                      {availableTests.map((test) => (
                        <option key={test.test_key} value={test.test_key}>
                          {test.test_key}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    {requirement.tests.map((test) => (
                      <div key={test.test_key}>
                        <OutcomeBadge outcome={test.latest_outcome} />
                      </div>
                    ))}
                  </td>
                </tr>
              ))}
              {trace.requirements.length === 0 && (
                <tr>
                  <td colSpan={3} className="muted">
                    No requirements yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {project && project.environments.length > 0 && (
        <div className="panel">
          <h2>Environments</h2>
          <ul className="tight">
            {project.environments.map((environment) => (
              <li key={environment.id}>
                <strong>{environment.kind}</strong> — <code>{environment.base_url}</code>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
