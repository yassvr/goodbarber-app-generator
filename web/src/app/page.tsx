"use client";

import { useState } from "react";
import { feedUrl, gbPreviewQr, getGbPreview, getPlan, getSetup, previewUrl, startRun, streamRun } from "@/lib/api";
import type { GbPreview } from "@/lib/api";
import type { AppPlan } from "@/lib/types";

const STEPS = ["Sources", "Analyse", "Identité", "Sections", "GoodBarber"];

function stepIndex(lines: string[]): number {
  let idx = -1;
  for (const l of lines) {
    const m = l.match(/^(\d)\/5/);
    if (m) idx = Number(m[1]) - 1;
    if (l.startsWith("✔")) idx = STEPS.length;
  }
  return idx;
}

export default function Home() {
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [city, setCity] = useState("");
  const [description, setDescription] = useState("");
  const [refs, setRefs] = useState("");
  const [fresh, setFresh] = useState(false);

  const [running, setRunning] = useState(false);
  const [lines, setLines] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [plan, setPlan] = useState<AppPlan | null>(null);
  const [setup, setSetup] = useState("");
  const [tab, setTab] = useState<"overview" | "sections" | "goodbarber" | "logs">("overview");
  const [gb, setGb] = useState<GbPreview | null>(null);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setRunning(true);
    setLines([]);
    setError(null);
    setPlan(null);
    setGb(null);
    try {
      const id = await startRun({
        name,
        url: url || undefined,
        city: city || undefined,
        description,
        references: refs.split(/\s+/).filter(Boolean),
        fresh,
      });
      const status = await streamRun(id, (l) => setLines((prev) => [...prev, l]));
      if (status !== "ok") throw new Error(status);
      setPlan(await getPlan(id));
      setSetup(await getSetup(id));
      const g = await getGbPreview(id);
      setGb(g);
      if (g.url) openGbPreview(g.url);
      setTab("overview");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  }

  const current = stepIndex(lines);

  return (
    <main className="mx-auto max-w-7xl p-6">
      <header className="mb-6">
        <h1 className="text-3xl font-bold">AppGen <span className="text-indigo-600">× GoodBarber</span></h1>
        <p className="text-slate-600">Un nom d&apos;entreprise → une app mobile prête dans GoodBarber.</p>
      </header>

      <div className="grid gap-6 lg:grid-cols-[380px_1fr]">
        {/* Gauche : saisie + étapes en direct */}
        <div className="space-y-6">
          <form onSubmit={onSubmit} className="space-y-3 rounded-2xl bg-white p-5 shadow-sm">
            <Field label="Nom de l'entreprise *">
              <input required value={name} onChange={(e) => setName(e.target.value)} className="input" placeholder="U Fornu" />
            </Field>
            <Field label="Site web">
              <input value={url} onChange={(e) => setUrl(e.target.value)} className="input" placeholder="https://..." />
            </Field>
            <Field label="Ville">
              <input value={city} onChange={(e) => setCity(e.target.value)} className="input" placeholder="Ajaccio" />
            </Field>
            <Field label="Description">
              <textarea value={description} onChange={(e) => setDescription(e.target.value)} className="input h-20" />
            </Field>
            <Field label="Références (liens, un par ligne)">
              <textarea value={refs} onChange={(e) => setRefs(e.target.value)} className="input h-16" placeholder="https://instagram.com/..." />
            </Field>
            <label className="flex items-center gap-2 text-sm text-slate-600">
              <input type="checkbox" checked={fresh} onChange={(e) => setFresh(e.target.checked)} /> Ignorer le cache
            </label>
            <button disabled={running} className="w-full rounded-xl bg-indigo-600 py-2.5 font-semibold text-white hover:bg-indigo-700 disabled:opacity-50">
              {running ? "Génération en cours..." : "Générer l'app"}
            </button>
          </form>

          {(running || lines.length > 0) && (
            <div className="rounded-2xl bg-white p-5 shadow-sm">
              <ol className="space-y-2">
                {STEPS.map((s, i) => (
                  <li key={s} className="flex items-center gap-3">
                    <span className={`flex h-7 w-7 items-center justify-center rounded-full text-sm font-bold ${
                      i < current ? "bg-emerald-500 text-white" : i === current ? "animate-pulse bg-indigo-600 text-white" : "bg-slate-200 text-slate-500"}`}>
                      {i < current ? "✓" : i + 1}
                    </span>
                    <span className={i <= current ? "font-medium" : "text-slate-400"}>{s}</span>
                  </li>
                ))}
              </ol>
              <pre className="mt-4 max-h-64 overflow-y-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100 whitespace-pre-wrap">
                {lines.join("\n")}
              </pre>
            </div>
          )}
          {error && <p className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        </div>

        {/* Droite : résultat */}
        <div>
          {!plan && !running && (
            <div className="flex h-full min-h-96 items-center justify-center rounded-2xl border-2 border-dashed border-slate-300 text-slate-400">
              Le résultat apparaîtra ici
            </div>
          )}
          {plan && (
            <div className="grid gap-6 xl:grid-cols-[1fr_420px]">
              <div className="space-y-4">
                <nav className="flex gap-2">
                  {(["overview", "sections", "goodbarber", "logs"] as const).map((t) => (
                    <button key={t} onClick={() => setTab(t)}
                      className={`rounded-lg px-3 py-1.5 text-sm font-medium ${tab === t ? "bg-indigo-600 text-white" : "bg-white text-slate-600"}`}>
                      {{ overview: "Analyse", sections: "Sections", goodbarber: "GoodBarber", logs: "Sources" }[t]}
                    </button>
                  ))}
                </nav>
                {tab === "overview" && <Overview plan={plan} />}
                {tab === "sections" && <Sections plan={plan} />}
                {tab === "goodbarber" && (
                  <pre className="rounded-2xl bg-white p-5 text-sm whitespace-pre-wrap shadow-sm">{setup || "Pas encore publié"}</pre>
                )}
                {tab === "logs" && <SourcesView plan={plan} />}
              </div>
              <PreviewPanel runId={plan.run_id} gb={gb} onRefresh={async () => setGb(await getGbPreview(plan.run_id))} />
            </div>
          )}
        </div>
      </div>
    </main>
  );
}

/** Ouvre le vrai aperçu GoodBarber dans une fenêtre au format téléphone (GoodBarber interdit de l'intégrer dans un cadre). */
function openGbPreview(url: string) {
  window.open(url, "gbpreview", "width=430,height=900,left=40,top=40");
}

function PreviewPanel({ runId, gb, onRefresh }: { runId: string; gb: GbPreview | null; onRefresh: () => void }) {
  if (gb?.url) {
    return (
      <div className="space-y-4 rounded-2xl bg-white p-5 shadow-sm">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-emerald-600">Aperçu GoodBarber réel</p>
          <p className="mt-1 text-sm text-slate-600">
            L&apos;app a été créée dans GoodBarber. Son aperçu officiel s&apos;ouvre dans une fenêtre téléphone
            (GoodBarber n&apos;autorise pas son intégration dans cette page).
          </p>
        </div>
        <button onClick={() => openGbPreview(gb.url!)}
          className="w-full rounded-xl bg-indigo-600 px-4 py-3 font-semibold text-white hover:bg-indigo-700">
          Ouvrir l&apos;aperçu GoodBarber
        </button>
        <div className="flex flex-col items-center gap-2">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={`${gbPreviewQr(runId)}?t=${encodeURIComponent(gb.url)}`} alt="QR code de l'aperçu" className="h-56 w-56" />
          <p className="text-center text-xs text-slate-500">Scannez avec un téléphone pour voir l&apos;app en plein écran (lien valable 1 h).</p>
        </div>
        <button onClick={onRefresh} className="w-full text-xs text-slate-500 underline">Renouveler le lien</button>
        <details className="text-sm text-slate-500">
          <summary className="cursor-pointer">Voir la maquette générée (avant publication)</summary>
          <iframe src={previewUrl(runId)} className="mt-2 h-[760px] w-full rounded-2xl bg-slate-200" title="Maquette" />
        </details>
      </div>
    );
  }
  return (
    <div>
      <p className="mb-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
        Maquette générée{gb?.published === false ? " : l'app n'a pas été publiée dans GoodBarber (dry-run)" : ""}
        {gb?.error ? ` : aperçu GoodBarber indisponible (${gb.error})` : ""}
      </p>
      <iframe src={previewUrl(runId)} className="h-[840px] w-full rounded-2xl bg-slate-200" title="Maquette" />
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm font-medium text-slate-700">
      {label}
      <div className="mt-1">{children}</div>
    </label>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-2xl bg-white p-5 shadow-sm">
      <h3 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">{title}</h3>
      {children}
    </div>
  );
}

function Overview({ plan }: { plan: AppPlan }) {
  const id = plan.identity;
  const swatches: [string, string][] = [["Principale", id.primary], ["Secondaire", id.secondary], ["Accent", id.accent], ["Fond", id.background], ["Texte", id.text]];
  return (
    <div className="space-y-4">
      <Card title="L'app">
        <div className="flex items-center gap-3">
          {id.logo_url && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={id.logo_url} alt="logo" className="h-12 w-12 rounded-lg object-contain" />
          )}
          <div>
            <p className="text-xl font-bold">{plan.app_name}</p>
            <p className="text-slate-600">{plan.tagline}</p>
          </div>
        </div>
        <p className="mt-3 text-sm">{plan.profile.summary}</p>
        <p className="mt-2 text-xs text-slate-500">Catégorie : {plan.profile.category} · Ton : {plan.profile.tone}</p>
      </Card>
      <Card title="Publics cibles">
        <ul className="space-y-2">
          {plan.profile.audiences.map((a) => (
            <li key={a.name}><span className="font-medium">{a.name}</span> <span className="text-sm text-slate-500">: {a.needs.join(", ")}</span></li>
          ))}
        </ul>
      </Card>
      <Card title={`Identité visuelle (${id.found_or_proposed === "found" ? "trouvée" : "proposée"})`}>
        <div className="flex flex-wrap gap-3">
          {swatches.map(([label, c]) => (
            <div key={label} className="text-center text-xs">
              <div className="h-12 w-12 rounded-xl border" style={{ background: c }} />
              <div className="mt-1">{label}</div>
              <div className="font-mono text-slate-500">{c}</div>
            </div>
          ))}
        </div>
        <p className="mt-3 text-sm">Polices : <b>{id.font_heading}</b> / {id.font_body}</p>
        <p className="text-xs text-slate-500">{id.rationale}</p>
      </Card>
      {plan.warnings.length > 0 && (
        <div className="rounded-xl bg-amber-50 p-3 text-sm text-amber-800">⚠ {plan.warnings.join(" · ")}</div>
      )}
    </div>
  );
}

function Sections({ plan }: { plan: AppPlan }) {
  return (
    <div className="space-y-3">
      {plan.sections.map((s, i) => (
        <div key={s.id} className="rounded-2xl bg-white p-4 shadow-sm">
          <div className="flex items-baseline justify-between">
            <p className="font-semibold">{i + 1}. {s.title} <span className="ml-2 rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600">{s.type}</span></p>
            <span className="text-xs text-slate-500">{s.items.length} élément(s)</span>
          </div>
          {s.why && <p className="mt-1 text-sm text-slate-600">💡 {s.why}</p>}
          <ul className="mt-2 list-inside list-disc text-sm text-slate-700">
            {s.items.slice(0, 4).map((it, k) => (
              <li key={k}>{it.title}{it.generated && <span className="ml-1 rounded bg-amber-100 px-1 text-xs">IA</span>}</li>
            ))}
          </ul>
          {s.items.length > 0 && (
            <a href={feedUrl(plan.run_id, s.id)} target="_blank" className="mt-2 inline-block text-xs text-indigo-600">Flux RSS ↗</a>
          )}
        </div>
      ))}
    </div>
  );
}

function SourcesView({ plan }: { plan: AppPlan }) {
  const ev = plan.evidence_summary;
  return (
    <div className="space-y-4">
      <Card title="Sources trouvées">
        <div className="flex flex-wrap gap-2">
          {Object.entries(ev.sources).map(([k, n]) => (
            <span key={k} className="rounded-full bg-indigo-50 px-3 py-1 text-sm text-indigo-700">{k} : {n}</span>
          ))}
          <span className="rounded-full bg-indigo-50 px-3 py-1 text-sm text-indigo-700">images : {ev.images}</span>
        </div>
        <ul className="mt-3 space-y-1 text-sm">
          {ev.urls.map((u) => <li key={u} className="truncate"><a href={u} target="_blank" className="text-indigo-600">{u}</a></li>)}
        </ul>
      </Card>
      <Card title="Contact et réseaux">
        <ul className="text-sm">
          {Object.entries(ev.contact).map(([k, v]) => <li key={k}><b>{k}</b> : {v}</li>)}
          {Object.entries(ev.socials).map(([k, v]) => <li key={k}><b>{k}</b> : <a href={v} target="_blank" className="text-indigo-600">{v}</a></li>)}
        </ul>
      </Card>
    </div>
  );
}
