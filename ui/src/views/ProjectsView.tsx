import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, navigate } from "../api";
import { ErrorBox, Loading } from "../components";
import type { Project } from "../types";

export default function ProjectsView() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [key, setKey] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api<Project[]>("/api/projects")
      .then(setProjects)
      .catch((reason: Error) => setError(reason.message));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function createProject(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api<Project>("/api/projects", {
        method: "POST",
        body: JSON.stringify({ key, name }),
      });
      setKey("");
      setName("");
      load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  if (!projects && !error) return <Loading />;

  return (
    <section>
      <h1>Projects</h1>
      {error && <ErrorBox message={error} />}

      <form className="inline-form" onSubmit={createProject}>
        <input
          placeholder="project-key"
          value={key}
          onChange={(event) => setKey(event.target.value)}
          required
          pattern="[a-z0-9][a-z0-9_-]{0,63}"
        />
        <input
          placeholder="Project name"
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <button type="submit" disabled={busy}>
          {busy ? "Creating…" : "New project"}
        </button>
      </form>

      <div className="grid">
        {(projects ?? []).map((project) => (
          <button
            key={project.key}
            className="tile"
            type="button"
            onClick={() => navigate(`#/projects/${project.key}`)}
          >
            <h2>{project.name}</h2>
            <p className="muted">{project.description || "No description"}</p>
            <p className="meta">
              <code>{project.key}</code> · {project.run_count} run
              {project.run_count === 1 ? "" : "s"} · {project.environments.length} environment
              {project.environments.length === 1 ? "" : "s"}
            </p>
          </button>
        ))}
        {projects && projects.length === 0 && <p className="muted">No projects yet.</p>}
      </div>
    </section>
  );
}
