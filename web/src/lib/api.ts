import type { AppPlan, RunInput } from "./types";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export async function startRun(input: RunInput): Promise<string> {
  const r = await fetch(`${API_URL}/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (!r.ok) throw new Error(`POST /runs ${r.status}`);
  return (await r.json()).run_id;
}

/** Streams log lines; resolves with "ok" or the error string. */
export function streamRun(runId: string, onLine: (l: string) => void): Promise<string> {
  return new Promise((resolve, reject) => {
    const es = new EventSource(`${API_URL}/runs/${runId}/events`);
    es.onmessage = (e) => onLine(e.data);
    es.addEventListener("done", (e) => {
      es.close();
      resolve((e as MessageEvent).data);
    });
    es.onerror = () => {
      es.close();
      reject(new Error("Connexion au backend perdue"));
    };
  });
}

export async function getPlan(runId: string): Promise<AppPlan> {
  const r = await fetch(`${API_URL}/runs/${runId}`);
  if (!r.ok) throw new Error(`GET plan ${r.status}`);
  return r.json();
}

export async function getSetup(runId: string): Promise<string> {
  const r = await fetch(`${API_URL}/runs/${runId}/setup`);
  return r.ok ? r.text() : "";
}

export const previewUrl = (runId: string) => `${API_URL}/runs/${runId}/preview`;
export const feedUrl = (runId: string, sectionId: string) => `${API_URL}/feeds/${runId}/${sectionId}.xml`;
