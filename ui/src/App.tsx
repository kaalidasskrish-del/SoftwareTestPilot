import { useEffect, useState, type ReactNode } from "react";
import { fetchHealth, navigate, route, setTenant, tenant } from "./api";
import { ErrorBox } from "./components";
import type { Health } from "./types";
import ProjectView from "./views/ProjectView";
import ProjectsView from "./views/ProjectsView";
import RunView from "./views/RunView";

export default function App() {
  const [path, setPath] = useState<string[]>(route());
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [tenantInput, setTenantInput] = useState<string>(tenant());

  useEffect(() => {
    const onHashChange = () => setPath(route());
    window.addEventListener("hashchange", onHashChange);
    fetchHealth()
      .then(setHealth)
      .catch((error: Error) => setHealthError(error.message));
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  let view: ReactNode;
  if (path[0] === "projects" && path[1] && path[2] === undefined) {
    view = <ProjectView projectKey={path[1]} />;
  } else if (path[0] === "runs" && path[1]) {
    view = <RunView runId={path[1]} />;
  } else {
    view = <ProjectsView />;
  }

  return (
    <div className="app">
      <header className="topbar">
        <button className="brand" onClick={() => navigate("#/projects")} type="button">
          QA Platform
        </button>
        <nav className="crumbs">
          <button onClick={() => navigate("#/projects")} type="button">
            Projects
          </button>
        </nav>
        <div className="topbar-right">
          {healthError && <span className="chip chip-warn">API offline</span>}
          {health && (
            <>
              <span className="chip">v{health.version}</span>
              <span className="chip">{health.database}</span>
              <span className="chip">{health.auth_mode}</span>
            </>
          )}
          <label className="tenant">
            Tenant
            <input
              value={tenantInput}
              onChange={(event) => setTenantInput(event.target.value)}
              onBlur={() => {
                setTenant(tenantInput);
                window.location.reload();
              }}
              spellCheck={false}
            />
          </label>
        </div>
      </header>

      <main className="content">
        {healthError && <ErrorBox message={`Control API unreachable: ${healthError}`} />}
        {view}
      </main>

      <footer className="footer">
        Deterministic verdicts from code. AI may explain results, never decide them.
      </footer>
    </div>
  );
}
