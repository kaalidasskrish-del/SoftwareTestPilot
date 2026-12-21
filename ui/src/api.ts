import type { Health } from "./types";

const TENANT_KEY = "qa-platform-tenant";

export function tenant(): string {
  return localStorage.getItem(TENANT_KEY) || "default";
}

export function setTenant(value: string): void {
  localStorage.setItem(TENANT_KEY, value || "default");
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Tenant": tenant(),
    ...(init?.headers as Record<string, string> | undefined),
  };
  const response = await fetch(path, { ...init, headers });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (body.detail) detail = JSON.stringify(body.detail);
    } catch {
      // keep the status text when the body is not JSON
    }
    throw new Error(`${response.status}: ${detail}`);
  }
  return (await response.json()) as T;
}

export function fetchHealth(): Promise<Health> {
  return api<Health>("/api/health");
}

export function navigate(hash: string): void {
  window.location.hash = hash;
}

/** Download a protected file: custom headers cannot be set on `<a>` clicks. */
export async function download(path: string, filename: string): Promise<void> {
  const response = await fetch(path, { headers: { "X-Tenant": tenant() } });
  if (!response.ok) {
    throw new Error(`${response.status}: could not download ${path}`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export function route(): string[] {
  return window.location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
}
