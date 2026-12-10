"use client";

import { useState } from "react";
import { feedUrl, gbPreviewQr, getGbPreview, getPlan, getSetup, previewUrl, startRun, streamRun } from "@/lib/api";
import type { GbPreview } from "@/lib/api";
import type { AppPlan } from "@/lib/types";
import { APP_TYPES, FILTERS } from "@/lib/appTypes";
import type { AppTypeDef, Filter, TypeField } from "@/lib/appTypes";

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
  // étape 1 : choix du type d'app ; étape 2 : formulaire adapté au type
  const [phase, setPhase] = useState<"type" | "form">("type");
  const [filter, setFilter] = useState<Filter | "all">("all");
  const [typeId, setTypeId] = useState("restaurant");
  const [hoverId, setHoverId] = useState<string | null>(null);
  const appType = APP_TYPES.find((t) => t.id === typeId)!;

  const [name, setName] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [description, setDescription] = useState("");
  const [refs, setRefs] = useState("");
  const [fresh, setFresh] = useState(false);
  const [dryRun, setDryRun] = useState(false); // « Tester sans publier » : l'app GoodBarber n'est pas modifiée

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
    // chaque champ du type va au bon endroit : site, ville, liens à explorer ou précisions
    const val = (f: TypeField) => (values[f.id] ?? "").trim();
    const filled = appType.fields.filter((f) => val(f));
    const details: Record<string, string> = {};
    filled.filter((f) => f.to === "detail").forEach((f) => (details[f.label] = val(f)));
    try {
      const id = await startRun({
        name,
        url: filled.find((f) => f.to === "url") ? val(filled.find((f) => f.to === "url")!) : undefined,
        city: filled.find((f) => f.to === "city") ? val(filled.find((f) => f.to === "city")!) : undefined,
        description,
        references: [...filled.filter((f) => f.to === "ref").map(val), ...refs.split(/\s+/).filter(Boolean)],
        app_type: appType.key ?? undefined,
        details,
        fresh,
        publish: !dryRun,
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
  const wizardStep = phase === "type" ? 0 : plan ? 3 : running || lines.length > 0 ? 2 : 1;

  return (
    <main className="mx-auto max-w-7xl p-6">
      <header className="mb-6 flex flex-wrap items-center justify-between gap-6">
        <div>
          <h1 className="text-3xl font-bold">AppGen <span className="text-[#F46A6A]">× GoodBarber</span></h1>
          <p className="text-slate-600">Un nom d&apos;entreprise → une app mobile prête dans GoodBarber.</p>
        </div>
        <Stepper step={wizardStep} />
      </header>

      {phase === "type" ? (
        <TypePicker filter={filter} setFilter={setFilter} selected={typeId} setSelected={setTypeId}
          hover={hoverId} setHover={setHoverId} onNext={() => setPhase("form")} />
      ) : (
      <div className="grid gap-6 lg:grid-cols-[380px_1fr]">
        {/* Gauche : saisie + étapes en direct */}
        <div className="space-y-6">
          <form onSubmit={onSubmit} className="space-y-3 rounded-2xl bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between rounded-xl px-3 py-2" style={{ background: `${appType.color}14` }}>
              <span className="font-semibold" style={{ color: appType.color }}>{appType.icon} {appType.label}</span>
              <button type="button" disabled={running} onClick={() => setPhase("type")}
                className="text-xs text-slate-500 underline disabled:opacity-40">Changer de type</button>
            </div>
            <Field label={`${appType.nameLabel} *`}>
              <input required value={name} onChange={(e) => setName(e.target.value)} className="input" placeholder={appType.namePlaceholder} />
            </Field>
            {appType.fields.map((f) => (
              <Field key={f.id} label={f.label}>
                <input value={values[f.id] ?? ""} onChange={(e) => setValues((v) => ({ ...v, [f.id]: e.target.value }))}
                  className="input" placeholder={f.placeholder} />
              </Field>
            ))}
            <Field label="Description">
              <textarea value={description} onChange={(e) => setDescription(e.target.value)} className="input h-20"
                placeholder="Quelques mots sur l'activité (facultatif)" />
            </Field>
            <Field label="Autres liens (un par ligne)">
              <textarea value={refs} onChange={(e) => setRefs(e.target.value)} className="input h-16" placeholder="Articles, annuaires, autres réseaux..." />
            </Field>
            <p className="text-xs text-slate-400">Seul le nom est obligatoire : chaque lien ajouté aide l&apos;IA à trouver les bonnes sources.</p>
            <label className="flex items-center gap-2 text-sm text-slate-600">
              <input type="checkbox" checked={fresh} onChange={(e) => setFresh(e.target.checked)} /> Ignorer le cache
            </label>
            <label className="flex items-center gap-2 text-sm text-slate-600">
              <input type="checkbox" checked={dryRun} onChange={(e) => setDryRun(e.target.checked)} />
              Tester sans publier <span className="text-xs text-slate-400">(l&apos;app GoodBarber reste intacte)</span>
            </label>
            <button disabled={running} className="w-full rounded-xl bg-[#F46A6A] py-2.5 font-semibold text-white hover:bg-[#e25858] disabled:opacity-50">
              {running ? "Génération en cours..." : dryRun ? "Générer (test sans publier)" : "Générer l'app"}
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
          {!plan && (
            <div className="flex h-full min-h-96 flex-col items-center justify-center gap-4 rounded-2xl bg-[#FDF3EA] p-8">
              <PhoneMock t={appType} name={name || appType.namePlaceholder} big />
              <p className="text-sm text-slate-500">
                {running ? "L'app se construit à partir des sources trouvées..." : "Aperçu indicatif : le résultat final apparaîtra ici."}
              </p>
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
      )}
    </main>
  );
}

const WIZARD = ["Type d'app", "Infos", "Génération", "Résultat"];

function Stepper({ step }: { step: number }) {
  return (
    <ol className="flex items-center gap-2">
      {WIZARD.map((s, i) => (
        <li key={s} className="flex items-center gap-2">
          <div className="flex flex-col items-center gap-1">
            <span className={`flex h-8 w-8 items-center justify-center rounded-full border-2 text-sm font-semibold ${
              i < step ? "border-[#F46A6A] bg-[#F46A6A] text-white" : i === step ? "border-[#F46A6A] bg-white text-[#F46A6A]" : "border-[#F9C9B6] text-[#F4A98C]"}`}>
              {i < step ? "✓" : i + 1}
            </span>
            <span className={`text-xs ${i === step ? "font-semibold text-[#F46A6A]" : "text-slate-500"}`}>{s}</span>
          </div>
          {i < WIZARD.length - 1 && <span className="mb-5 h-0.5 w-10 bg-[#F9DCCD] sm:w-16" />}
        </li>
      ))}
    </ol>
  );
}

function TypePicker({ filter, setFilter, selected, setSelected, hover, setHover, onNext }: {
  filter: Filter | "all"; setFilter: (f: Filter | "all") => void;
  selected: string; setSelected: (id: string) => void;
  hover: string | null; setHover: (id: string | null) => void; onNext: () => void;
}) {
  const shown = APP_TYPES.filter((t) => filter === "all" || t.tags.includes(filter));
  const preview = APP_TYPES.find((t) => t.id === (hover ?? selected))!;
  return (
    <div className="grid gap-8 rounded-3xl bg-[#FFF8F3] p-6 lg:grid-cols-[1fr_340px] lg:p-10">
      <div>
        <h2 className="text-3xl font-bold text-slate-900">
          Quel type d&apos;app voulez-vous <span className="text-[#F46A6A]">créer</span> ?
        </h2>
        <p className="mt-2 text-slate-600">
          Choisissez le plus proche : on adapte le formulaire, les rubriques et le style de départ. Tout reste modifiable ensuite.
        </p>
        <div className="mt-6 flex flex-wrap gap-2">
          {FILTERS.map((f) => (
            <button key={f.id} onClick={() => setFilter(f.id)}
              className={`rounded-full border px-5 py-1.5 font-semibold transition ${
                filter === f.id ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 bg-white text-slate-800 hover:border-slate-500"}`}>
              {f.label}
            </button>
          ))}
        </div>
        <div className="mt-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {shown.map((t) => (
            <button key={t.id} onClick={() => setSelected(t.id)} onDoubleClick={() => { setSelected(t.id); onNext(); }}
              onMouseEnter={() => setHover(t.id)} onMouseLeave={() => setHover(null)}
              className={`group overflow-hidden rounded-2xl border-2 bg-[#FDEBDD] pt-4 text-left transition hover:-translate-y-0.5 hover:shadow-md ${
                selected === t.id ? "border-[#F46A6A] shadow-md" : "border-transparent"}`}>
              <p className="flex items-center justify-center gap-2 text-lg font-semibold text-slate-900">
                <span className="text-xl">{t.icon}</span>{t.label}
              </p>
              <div className="relative mx-auto mt-3 h-40 w-[230px]">
                <div className="absolute left-[110px] top-3 origin-top-left scale-[0.42] opacity-90">
                  <PhoneMock t={t} name={t.namePlaceholder} variant={1} />
                </div>
                <div className="absolute left-2 top-8 origin-top-left scale-[0.42]">
                  <PhoneMock t={t} name={t.namePlaceholder} />
                </div>
              </div>
            </button>
          ))}
        </div>
        <div className="sticky bottom-4 mt-8 flex justify-center">
          <button onClick={onNext}
            className="rounded-full bg-[#F46A6A] px-16 py-4 text-xl font-semibold text-white shadow-lg hover:bg-[#e25858]">
            Suivant →
          </button>
        </div>
      </div>
      <div className="hidden lg:block">
        <div className="sticky top-6">
          <PhoneMock t={preview} name={preview.namePlaceholder} big />
          <p className="mt-3 text-center text-sm text-slate-500">Rubriques proposées : {preview.screens.join(" · ")}</p>
        </div>
      </div>
    </div>
  );
}

/** Maquette de téléphone illustrant un type d'app (pas l'app générée). */
function PhoneMock({ t, name, big = false, variant = 0 }: { t: AppTypeDef; name: string; big?: boolean; variant?: number }) {
  const rows = variant === 1 ? t.screens.slice(1).concat(t.screens[0]) : t.screens;
  return (
    <div className={`overflow-hidden rounded-[32px] border-[6px] border-white bg-[#FBF7F4] text-left shadow-xl ${big ? "w-[320px]" : "w-[260px]"}`}>
      <p className="truncate px-4 pt-4 text-center font-serif text-xl font-bold uppercase tracking-wide" style={{ color: t.color }}>{name}</p>
      {variant === 1 ? (
        <div className="mx-3 mt-3 grid grid-cols-2 gap-2">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="flex h-20 items-center justify-center rounded-xl text-3xl"
              style={{ background: `${t.color}${["33", "22", "44", "1a"][i]}` }}>{t.icon}</div>
          ))}
        </div>
      ) : (
        <div className="mx-3 mt-3 rounded-2xl bg-white p-4 shadow-sm">
          <p className="font-serif text-lg font-semibold text-slate-800">{t.hero}</p>
          <p className="mt-1 text-xs text-slate-500">Toutes les infos de {name}, au même endroit.</p>
          <span className="mt-3 inline-block rounded-full px-4 py-1.5 text-xs font-bold uppercase text-white" style={{ background: t.color }}>{t.cta}</span>
        </div>
      )}
      <div className="mx-3 mt-3 space-y-2">
        {rows.slice(0, 3).map((s, i) => (
          <div key={s} className="flex items-center gap-3 rounded-xl bg-white p-2 shadow-sm">
            <div className="flex h-12 w-14 shrink-0 items-center justify-center rounded-lg text-xl"
              style={{ background: `linear-gradient(135deg, ${t.color}${["55", "33", "44"][i]}, ${t.color}18)` }}>{t.icon}</div>
            <div className="min-w-0">
              <p className="truncate font-serif text-sm font-semibold text-slate-800">{s}</p>
              <div className="mt-1 h-1.5 w-24 rounded bg-slate-200" />
              <div className="mt-1 h-1.5 w-16 rounded bg-slate-100" />
            </div>
          </div>
        ))}
      </div>
      <div className="mt-3 flex justify-around border-t bg-white px-2 py-2 text-[10px] text-slate-500">
        {t.screens.map((s, i) => (
          <span key={s} className="truncate" style={i === 0 ? { color: t.color, fontWeight: 600 } : undefined}>{s}</span>
        ))}
      </div>
    </div>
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
