"use client";

import { useEffect, useState } from "react";
import { feedUrl, gbPreviewQr, getGbPreview, getPlan, getSetup, guessTypeRemote, previewUrl, startRun, streamRun } from "@/lib/api";
import type { GbPreview } from "@/lib/api";
import type { AppPlan } from "@/lib/types";
import { APP_TYPES, guessType } from "@/lib/appTypes";
import type { TypeField } from "@/lib/appTypes";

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

/** Ce que l'utilisateur a tapé dans la grande barre : un nom, un site ou un @compte. */
function parseQuery(q: string): { kind: "name" | "url" | "handle"; name: string; url?: string; ref?: string } {
  const t = q.trim();
  if (/^@[\w.]+$/.test(t)) {
    const h = t.slice(1);
    return { kind: "handle", name: h.replace(/[._]/g, " "), ref: `https://instagram.com/${h}` };
  }
  if (/^https?:\/\//i.test(t) || /^[\w-]+(\.[\w-]+)+(\/\S*)?$/.test(t)) {
    const url = /^https?:/i.test(t) ? t : `https://${t}`;
    let host = "";
    try { host = new URL(url).hostname.replace(/^www\./, ""); } catch { /* lien incomplet */ }
    const social = /instagram\.com|facebook\.com|tiktok\.com|youtube\.com|helloasso\.com/i.test(host);
    const slug = social ? (new URL(url).pathname.split("/").filter(Boolean).pop() ?? "") : host.split(".")[0];
    const name = slug.replace(/[-_.]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
    return social ? { kind: "url", name, ref: url } : { kind: "url", name, url };
  }
  return { kind: "name", name: t };
}

type Glimpse = { kind: "search" | "page" | "ref" | "source" | "data" | "ai"; label: string; host?: string };

/** Transforme les lignes de log en « ce que l'agent est en train de regarder ». */
function glimpses(lines: string[]): Glimpse[] {
  const out: Glimpse[] = [];
  const host = (u: string) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return u; } };
  for (const l of lines) {
    let m;
    if ((m = l.match(/search '(.+)'/))) out.push({ kind: "search", label: m[1] });
    else if ((m = l.match(/◦ \[(\w+)\] (\S+)/))) out.push({ kind: "source", label: m[2], host: host(m[2]) });
    else if ((m = l.match(/(?:page|Exploration du site|site officiel trouvé :) (https?:\/\/\S+?)(?:\.\.\.)?(?: |$)/))) out.push({ kind: "page", label: m[1], host: host(m[1]) });
    else if ((m = l.match(/Référence (\S+?)\.\.\./))) out.push({ kind: "ref", label: m[1], host: host(m[1]) });
    else if (/SIRENE:/.test(l)) out.push({ kind: "data", label: l.trim() });
    else if ((m = l.match(/IA: (.+)/))) out.push({ kind: "ai", label: m[1] });
  }
  return out;
}

export default function Home() {
  const [q, setQ] = useState("");
  const [nameEdit, setNameEdit] = useState<string | null>(null);
  const [typePick, setTypePick] = useState<string | null>(null); // choix manuel ; sinon type deviné
  const [typeOpen, setTypeOpen] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  const [description, setDescription] = useState("");
  const [fresh, setFresh] = useState(false);
  const [dryRun, setDryRun] = useState(false); // « Tester sans publier » : l'app GoodBarber n'est pas modifiée

  const [running, setRunning] = useState(false);
  const [lines, setLines] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [plan, setPlan] = useState<AppPlan | null>(null);
  const [setup, setSetup] = useState("");
  const [tab, setTab] = useState<"overview" | "sections" | "goodbarber" | "logs">("overview");
  const [gb, setGb] = useState<GbPreview | null>(null);

  const parsed = parseQuery(q);
  const name = nameEdit ?? parsed.name;
  const localGuess = guessType(`${q} ${values.url ?? ""}`);
  // rien d'évident dans le nom : on demande au serveur (recherche web rapide), après une courte pause de frappe
  const [remote, setRemote] = useState<{ q: string; type: string } | null>(null);
  useEffect(() => {
    const term = name.trim();
    if (localGuess !== "auto" || term.length < 3 || remote?.q === term) return;
    const t = setTimeout(async () => setRemote({ q: term, type: await guessTypeRemote(term) }), 600);
    return () => clearTimeout(t);
  }, [name, localGuess, remote?.q]);
  const searching = localGuess === "auto" && name.trim().length >= 3 && remote?.q !== name.trim();
  const guessed = localGuess !== "auto" ? localGuess : remote?.q === name.trim() ? remote.type : "auto";
  const typeId = typePick ?? guessed;
  const appType = APP_TYPES.find((t) => t.id === typeId) ?? APP_TYPES[APP_TYPES.length - 1];
  // les champs déjà couverts par la barre principale ne sont pas redemandés
  const fields = appType.fields.filter((f) => !(parsed.url && f.to === "url"));

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setRunning(true);
    setLines([]);
    setError(null);
    setPlan(null);
    setGb(null);
    // chaque champ du type va au bon endroit : site, ville, liens à explorer ou précisions
    const val = (f: TypeField) => (values[f.id] ?? "").trim();
    const filled = fields.filter((f) => val(f));
    const pick = (to: TypeField["to"]) => filled.find((f) => f.to === to);
    const details: Record<string, string> = {};
    filled.filter((f) => f.to === "detail").forEach((f) => (details[f.label] = val(f)));
    try {
      const id = await startRun({
        name: name.trim(),
        url: parsed.url ?? (pick("url") ? val(pick("url")!) : undefined),
        city: pick("city") ? val(pick("city")!) : undefined,
        description,
        references: [...(parsed.ref ? [parsed.ref] : []), ...filled.filter((f) => f.to === "ref").map(val)],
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
  const started = running || lines.length > 0 || plan !== null;

  return (
    <main className="mx-auto max-w-7xl p-4 sm:p-6">
      {/* Bandeau : une seule question, l'agent fait le reste */}
      <form onSubmit={onSubmit} className="topo relative overflow-hidden rounded-[calc(var(--r-xl)*1.3)] px-6 py-10 text-on-hero sm:px-12 sm:py-14">
        <div className="flex items-center justify-between">
          <p className="font-display text-lg font-bold tracking-tight">
            AppGen<span className="text-accent">.</span>
          </p>
          <p className="text-xs uppercase tracking-[0.25em] text-on-hero/90">Agent · Web → App</p>
        </div>
        {!started && (<>
        <h1 className="font-display mt-10 max-w-3xl text-4xl leading-[1.05] font-extrabold tracking-tight sm:text-6xl">
          Une présence en ligne<span className="text-accent"> → </span>une app mobile.
        </h1>
        <p className="mt-4 max-w-2xl text-on-hero/90">
          Donnez un nom, un site ou un compte. L&apos;agent lit le web (site, réseaux, annuaires, presse, open data),
          comprend l&apos;activité et construit l&apos;app dans GoodBarber.
        </p>
        </>)}

        <div className={`${started ? "mt-6" : "mt-8"} flex flex-col gap-3 rounded-2xl bg-card p-2 shadow-2xl sm:flex-row`}>
          <input autoFocus value={q} onChange={(e) => { setQ(e.target.value); setNameEdit(null); }} disabled={running}
            placeholder="Nom, site web ou @compte… ex. U Fornu, fitnesspark.fr, @imuvrini"
            className="font-display min-w-0 flex-1 rounded-xl px-4 py-3 text-xl text-fg bg-transparent outline-none placeholder:text-slate-400" />
          <button disabled={running || !name.trim()}
            className="rounded-xl bg-accent px-6 py-3 font-display text-lg font-bold text-on-accent transition hover:brightness-105 disabled:opacity-40">
            {running ? "L'agent travaille…" : dryRun ? "Tester →" : "Lancer l'agent →"}
          </button>
        </div>

        {q.trim() && !running && (
          <div className="mt-5 space-y-5">
            {/* type deviné, modifiable */}
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-on-hero/85">{typePick ? "Type choisi :" : searching ? "L'agent cherche…" : "L'agent pense que c'est :"}</span>
              <button type="button" onClick={() => setTypeOpen((o) => !o)}
                className="flex items-center gap-2 rounded-full bg-on-hero/10 px-4 py-1.5 font-semibold ring-1 ring-accent/60 hover:bg-on-hero/15">
                <span>{appType.icon}</span>{appType.label}<span className="text-accent">▾</span>
              </button>
              <span className="text-on-hero/85">· rubriques visées : {appType.screens.join(", ")}</span>
            </div>
            {typeOpen && (
              <div className="flex flex-wrap gap-2">
                {APP_TYPES.map((t) => (
                  <button type="button" key={t.id} onClick={() => { setTypePick(t.id); setTypeOpen(false); }}
                    className={`rounded-full px-3 py-1 text-sm ring-1 transition ${t.id === typeId
                      ? "bg-accent font-semibold text-on-accent ring-accent" : "bg-on-hero/5 text-on-hero/90 ring-on-hero/40 hover:bg-on-hero/10"}`}>
                    {t.icon} {t.label}
                  </button>
                ))}
              </div>
            )}

            {/* champs utiles pour ce type, tous facultatifs sauf le nom */}
            <div>
              <p className="mb-2 text-sm font-semibold uppercase tracking-widest text-on-hero/85">Aidez l&apos;agent à viser juste (facultatif)</p>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {parsed.kind !== "name" && (
                  <DarkField label={`${appType.nameLabel} *`}>
                    <input required value={name} onChange={(e) => setNameEdit(e.target.value)} className="input-dark" />
                  </DarkField>
                )}
                {fields.map((f) => (
                  <DarkField key={f.id} label={f.label}>
                    <input value={values[f.id] ?? ""} onChange={(e) => setValues((v) => ({ ...v, [f.id]: e.target.value }))}
                      className="input-dark" placeholder={f.placeholder} />
                  </DarkField>
                ))}
                <DarkField label="En quelques mots">
                  <input value={description} onChange={(e) => setDescription(e.target.value)} className="input-dark"
                    placeholder="Ce qui rend l'activité unique" />
                </DarkField>
              </div>
            </div>
            <div className="flex flex-wrap gap-5 text-sm text-on-hero/90">
              <Toggle checked={dryRun} onChange={setDryRun} label="Tester sans publier" hint="l'app GoodBarber reste intacte" />
              <Toggle checked={fresh} onChange={setFresh} label="Repartir de zéro" hint="ignorer le cache" />
            </div>
          </div>
        )}
      </form>

      {!started && !plan && <HowItWorks />}
      <ThemePicker />

      {started && (
        <section className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]">
          <Radar name={name} items={glimpses(lines)} running={running} />
          <div className="space-y-4 rounded-[var(--r-xl)] bg-card p-6 shadow-sm">
            <ol className="grid grid-cols-5 gap-2">
              {STEPS.map((s, i) => (
                <li key={s} className="text-center">
                  <div className={`h-1.5 rounded-full ${i < current ? "bg-brand" : i === current ? "animate-pulse bg-accent" : "bg-slate-200"}`} />
                  <p className={`mt-2 text-xs ${i <= current ? "font-semibold text-fg" : "text-slate-500"}`}>{i < current ? "✓ " : ""}{s}</p>
                </li>
              ))}
            </ol>
            <pre className="max-h-72 overflow-y-auto rounded-2xl bg-hero p-4 text-xs leading-relaxed whitespace-pre-wrap text-on-hero/90">
              {lines.join("\n")}
            </pre>
            {error && <p className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p>}
          </div>
        </section>
      )}

      {plan && (
        <section className="mt-6 grid gap-6 xl:grid-cols-[1fr_420px]">
          <div className="space-y-4">
            <nav className="flex gap-2">
              {(["overview", "sections", "goodbarber", "logs"] as const).map((t) => (
                <button key={t} onClick={() => setTab(t)}
                  className={`rounded-full px-4 py-1.5 text-sm font-medium ${tab === t ? "bg-hero text-on-hero" : "bg-card text-slate-600"}`}>
                  {{ overview: "Analyse", sections: "Rubriques", goodbarber: "GoodBarber", logs: "Sources" }[t]}
                </button>
              ))}
            </nav>
            {tab === "overview" && <Overview plan={plan} />}
            {tab === "sections" && <Sections plan={plan} />}
            {tab === "goodbarber" && (
              <pre className="rounded-2xl bg-card p-5 text-sm whitespace-pre-wrap shadow-sm">{setup || "Pas encore publié"}</pre>
            )}
            {tab === "logs" && <SourcesView plan={plan} />}
          </div>
          <PreviewPanel runId={plan.run_id} gb={gb} onRefresh={async () => setGb(await getGbPreview(plan.run_id))} />
        </section>
      )}
    </main>
  );
}

const THEMES = [
  { id: "terracotta", label: "Méditerranée", colors: ["#9e4224", "#ffcf6e", "#0d5c75"] },
  { id: "editorial", label: "Éditorial", colors: ["#ffffff", "#111111", "#d4330a"] },
  { id: "maquis", label: "Corse maquis", colors: ["#0b1d22", "#f2b635", "#2f6b4f"] },
  { id: "neon", label: "Agent néon", colors: ["#07070c", "#39ff88", "#8b6cff"] },
];

/** Sélecteur de style de l'interface (aussi via ?theme=neon dans l'URL). */
function ThemePicker() {
  const [theme, setTheme] = useState("terracotta");
  useEffect(() => {
    const t = new URLSearchParams(window.location.search).get("theme");
    // eslint-disable-next-line react-hooks/set-state-in-effect -- lecture unique de l'URL au chargement
    if (t && THEMES.some((x) => x.id === t)) setTheme(t);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  function choose(id: string) {
    setTheme(id);
    const u = new URL(window.location.href);
    u.searchParams.set("theme", id); // lien partageable vers ce style
    window.history.replaceState(null, "", u);
  }
  return (
    <div className="fixed right-4 bottom-4 z-50 flex items-center gap-1 rounded-full bg-card/90 p-1.5 shadow-xl ring-1 ring-fg/10 backdrop-blur">
      <span className="px-2 text-xs font-semibold text-slate-500">Style</span>
      {THEMES.map((t) => (
        <button key={t.id} type="button" title={t.label} onClick={() => choose(t.id)}
          className={`flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs transition ${theme === t.id ? "bg-fg text-page font-semibold" : "text-slate-500 hover:bg-fg/5"}`}>
          <span className="flex -space-x-1">
            {t.colors.map((c) => <span key={c} className="h-3 w-3 rounded-full ring-1 ring-black/10" style={{ background: c }} />)}
          </span>
          {t.label}
        </button>
      ))}
    </div>
  );
}

function DarkField({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm font-semibold text-on-hero/90">
      {label}
      <div className="mt-1">{children}</div>
    </label>
  );
}

function Toggle({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint: string }) {
  return (
    <label className="flex cursor-pointer items-center gap-2">
      <span className={`relative h-5 w-9 rounded-full transition ${checked ? "bg-accent" : "bg-on-hero/35"}`}>
        <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-[#fff] transition ${checked ? "left-4" : "left-0.5"}`} />
      </span>
      <input type="checkbox" className="sr-only" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span className="font-medium text-on-hero">{label}</span>
      <span className="text-on-hero/85">({hint})</span>
    </label>
  );
}

function HowItWorks() {
  const steps = [
    ["01", "Collecter", "Site officiel, réseaux sociaux, annuaires, presse locale et données publiques (SIRENE)."],
    ["02", "Comprendre", "Activité, publics et leurs besoins, ton : l'IA ne garde que ce que les sources prouvent."],
    ["03", "Construire", "Identité visuelle, rubriques métier et contenus, publiés directement dans GoodBarber."],
  ];
  return (
    <section className="mt-6 grid gap-4 md:grid-cols-3">
      {steps.map(([n, t, d]) => (
        <div key={n} className="rounded-[var(--r-xl)] bg-card/70 p-6 ring-1 ring-fg/5">
          <p className="font-display text-sm font-bold text-brand">{n}</p>
          <p className="font-display mt-1 text-2xl font-bold">{t}</p>
          <p className="mt-2 text-sm text-slate-600">{d}</p>
        </div>
      ))}
    </section>
  );
}

const GLIMPSE_ICON: Record<Glimpse["kind"], string> = { search: "⌕", page: "◎", ref: "↗", source: "•", data: "▤", ai: "✦" };

/** Radar des sources : chaque site visité devient un point, le fil montre ce que l'agent regarde. */
function Radar({ name, items, running }: { name: string; items: Glimpse[]; running: boolean }) {
  const hosts = [...new Set(items.map((g) => g.host).filter(Boolean) as string[])].slice(0, 24);
  const pos = (h: string, i: number) => {
    let x = 0;
    for (const c of h) x = (x * 31 + c.charCodeAt(0)) >>> 0;
    const a = (x % 360) * (Math.PI / 180);
    const r = 22 + ((i * 7 + (x % 13)) % 24); // en % du rayon
    return { left: `${50 + r * Math.cos(a)}%`, top: `${50 + r * Math.sin(a)}%` };
  };
  return (
    <div className="rounded-[var(--r-xl)] bg-hero p-6 text-on-hero">
      <div className="flex items-baseline justify-between">
        <p className="font-display text-xl font-bold">L&apos;agent regarde…</p>
        <p className="text-xs text-on-hero/90">{hosts.length} sites · {items.length} lectures</p>
      </div>
      <div className="mt-4 grid gap-5 sm:grid-cols-[220px_1fr]">
        <div className="relative mx-auto aspect-square w-[220px] overflow-hidden rounded-full bg-disk/60 ring-1 ring-on-hero/25">
          {[25, 50, 75].map((p) => (
            <div key={p} className="absolute rounded-full ring-1 ring-on-hero/25" style={{ inset: `${p / 2}%` }} />
          ))}
          {running && <div className="radar-sweep absolute inset-0 rounded-full" />}
          {hosts.map((h, i) => (
            <span key={h} title={h} className="dot-in absolute h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-accent shadow-[0_0_10px_var(--t-accent)]"
              style={{ ...pos(h, i), animationDelay: `${i * 40}ms` }} />
          ))}
          <span className="absolute top-1/2 left-1/2 max-w-[120px] -translate-x-1/2 -translate-y-1/2 truncate rounded-full bg-accent px-3 py-1 text-xs font-bold text-on-accent">
            {name || "?"}
          </span>
        </div>
        <ul className="max-h-[220px] space-y-1.5 overflow-hidden text-sm">
          {items.slice(-9).reverse().map((g, i) => (
            <li key={`${g.label}-${i}`} className={`flex items-center gap-2 truncate ${i === 0 ? "text-on-hero" : "text-on-hero/90"}`}>
              <span className="w-4 text-center text-accent">{GLIMPSE_ICON[g.kind]}</span>
              <span className="truncate">{g.kind === "search" ? `« ${g.label} »` : g.host ?? g.label}</span>
            </li>
          ))}
          {items.length === 0 && <li className="text-on-hero/85">Démarrage…</li>}
        </ul>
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
      <div className="space-y-4 rounded-2xl bg-card p-5 shadow-sm">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-emerald-600">Aperçu GoodBarber réel</p>
          <p className="mt-1 text-sm text-slate-600">
            L&apos;app a été créée dans GoodBarber. Son aperçu officiel s&apos;ouvre dans une fenêtre téléphone
            (GoodBarber n&apos;autorise pas son intégration dans cette page).
          </p>
        </div>
        <button onClick={() => openGbPreview(gb.url!)}
          className="w-full rounded-xl bg-brand px-4 py-3 font-semibold text-on-hero hover:bg-disk">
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

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-2xl bg-card p-5 shadow-sm">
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
        <div key={s.id} className="rounded-2xl bg-card p-4 shadow-sm">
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
            <a href={feedUrl(plan.run_id, s.id)} target="_blank" className="mt-2 inline-block text-xs text-brand">Flux RSS ↗</a>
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
            <span key={k} className="rounded-full bg-brand/10 px-3 py-1 text-sm text-sea">{k} : {n}</span>
          ))}
          <span className="rounded-full bg-brand/10 px-3 py-1 text-sm text-sea">images : {ev.images}</span>
        </div>
        <ul className="mt-3 space-y-1 text-sm">
          {ev.urls.map((u) => <li key={u} className="truncate"><a href={u} target="_blank" className="text-brand">{u}</a></li>)}
        </ul>
      </Card>
      <Card title="Contact et réseaux">
        <ul className="text-sm">
          {Object.entries(ev.contact).map(([k, v]) => <li key={k}><b>{k}</b> : {v}</li>)}
          {Object.entries(ev.socials).map(([k, v]) => <li key={k}><b>{k}</b> : <a href={v} target="_blank" className="text-brand">{v}</a></li>)}
        </ul>
      </Card>
    </div>
  );
}
