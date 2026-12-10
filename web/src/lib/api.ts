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

/** Diffuse les lignes de log ; se résout avec "ok" ou le message d'erreur. */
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

export type GbPreview = { published: boolean; url: string | null; error?: string };

/** Lien du vrai aperçu GoodBarber (null si le run n'a pas été publié via le MCP). */
export async function getGbPreview(runId: string): Promise<GbPreview> {
  const r = await fetch(`${API_URL}/runs/${runId}/gbpreview`);
  return r.ok ? r.json() : { published: false, url: null };
}

export const gbPreviewQr = (runId: string) => `${API_URL}/runs/${runId}/gbpreview-qr.svg`;

/** Type d'app deviné côté serveur (mots-clés + recherche web rapide). */
export async function guessTypeRemote(q: string): Promise<string> {
  try {
    const r = await fetch(`${API_URL}/guess?q=${encodeURIComponent(q)}`);
    return r.ok ? (await r.json()).type ?? "auto" : "auto";
  } catch {
    return "auto";
  }
}
