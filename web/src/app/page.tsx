"use client";

import { useEffect, useState } from "react";
import { answerQuestion, cancelRun, feedUrl, gbPreviewQr, getGbPreview, getJudgeReport, getJudges, getPlan, getSetup, previewUrl, runJudges, startRun, streamRun } from "@/lib/api";
import type { GbPreview } from "@/lib/api";
import type { AppPlan, JudgePanelInfo, JudgeReport, JudgeVerdict } from "@/lib/types";

const STEPS = ["Sources", "Analyse", "Identité", "Sections", "Juges IA", "GoodBarber"];

function stepIndex(lines: string[]): number {
  let idx = -1;
  for (const l of lines) {
    const m = l.match(/^(\d)\/6/);
    if (m) idx = Number(m[1]) - 1;
    if (l.startsWith("✔")) idx = STEPS.length;
  }
  return idx;
}

type Question = { question: string; choices: string[] };

/** Question de l'agent encore sans réponse (dernière ligne « ❓ » non suivie d'une ligne « ↳ »). */
function pendingQuestion(lines: string[]): Question | null {
  for (let i = lines.length - 1; i >= 0; i--) {
    if (lines[i].trim().startsWith("↳")) return null;
    if (lines[i].startsWith("❓")) {
      try { return JSON.parse(lines[i].slice(1)); } catch { return null; }
    }
  }
  return null;
}

const displayLine = (l: string) => {
  if (!l.startsWith("❓")) return l;
  try { return `❓ ${JSON.parse(l.slice(1)).question}`; } catch { return l; }
};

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
  const [description, setDescription] = useState("");
  const [fresh, setFresh] = useState(false);
  const [dryRun, setDryRun] = useState(false); // « Tester sans publier » : l'app GoodBarber n'est pas modifiée

  const [running, setRunning] = useState(false);
  const [lines, setLines] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [plan, setPlan] = useState<AppPlan | null>(null);
  const [setup, setSetup] = useState("");
  const [tab, setTab] = useState<"overview" | "sections" | "judges" | "goodbarber" | "logs">("overview");
  const [gb, setGb] = useState<GbPreview | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  // LLM-as-a-judge : panel de juges IA gratuits qui notent l'app générée
  const [judge, setJudge] = useState<JudgeReport | null>(null);
  const [judging, setJudging] = useState(false);
  const [judgeError, setJudgeError] = useState<string | null>(null);
  const [panelInfo, setPanelInfo] = useState<JudgePanelInfo | null>(null);

  useEffect(() => {
    getJudges().then(setPanelInfo).catch(() => setPanelInfo(null));
  }, []);

  async function evaluate(id: string, fresh = false) {
    setJudging(true);
    setJudgeError(null);
    try {
      setJudge(await runJudges(id, fresh));
    } catch (err) {
      setJudgeError(err instanceof Error ? err.message : String(err));
    } finally {
      setJudging(false);
    }
  }

  // le client donne seulement un nom (et une description) : l'agent trouve tout le reste, type compris
  const name = q;

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setRunning(true);
    setRunId(null);
    setStopping(false);
    setLines([]);
    setError(null);
    setPlan(null);
    setGb(null);
    setJudge(null);
    setJudgeError(null);
    try {
      const id = await startRun({
        name: name.trim(),
        description,
        references: [],
        fresh,
        publish: !dryRun,
      });
      setRunId(id);
      const status = await streamRun(id, (l) => setLines((prev) => [...prev, l]));
      if (status === "Arrêté") return; // arrêt demandé : le journal le montre déjà
      if (status !== "ok") throw new Error(status);
      setPlan(await getPlan(id));
      setSetup(await getSetup(id));
      const g = await getGbPreview(id);
      setGb(g);
      if (g.url) openGbPreview(g.url);
      setTab("overview");
      // rapport des juges IA, produit par le pipeline avant la publication
      setJudge(await getJudgeReport(id));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
      setStopping(false);
    }
  }

  async function stop() {
    if (!runId) return;
    setStopping(true);
    await cancelRun(runId).catch(() => setStopping(false));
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
          Donnez juste un nom. L&apos;agent trouve le site, les réseaux, les adresses, les images et les vidéos, comprend
          l&apos;activité et construit l&apos;app dans GoodBarber : couleurs, rubriques, carte et contenus.
        </p>
        </>)}

        <div className={`${started ? "mt-6" : "mt-8"} flex flex-col gap-3 rounded-2xl bg-card p-2 shadow-2xl sm:flex-row`}>
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} disabled={running}
            placeholder="Nom de l'entreprise, de l'association, de l'artiste… ex. U Fornu"
            className="font-display min-w-0 flex-1 rounded-xl px-4 py-3 text-xl text-fg bg-transparent outline-none placeholder:text-slate-400" />
          <button disabled={running || !name.trim()}
            className="rounded-xl bg-accent px-6 py-3 font-display text-lg font-bold text-on-accent transition hover:brightness-105 disabled:opacity-40">
            {running ? "L'agent travaille…" : dryRun ? "Tester →" : "Lancer l'agent →"}
          </button>
          {running && runId && (
            <button type="button" onClick={stop} disabled={stopping}
              className="rounded-xl border-2 border-fg/25 px-5 py-3 font-display text-lg font-bold text-fg transition hover:bg-fg/5 disabled:opacity-50">
              {stopping ? "Arrêt…" : "■ Arrêter"}
            </button>
          )}
        </div>

        {!running && (
          <div className="mt-4 space-y-4">
            <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={2}
              className="input-dark resize-none text-base"
              placeholder="Description (facultatif) : ce que fait l'entreprise, sa ville, ce que l'app doit mettre en avant…" />
            <div className="flex flex-wrap gap-5 text-sm text-on-hero/90">
              <Toggle checked={dryRun} onChange={setDryRun} label="Tester sans publier" hint="l'app GoodBarber reste intacte" />
              <Toggle checked={fresh} onChange={setFresh} label="Repartir de zéro" hint="ignorer le cache" />
            </div>
          </div>
        )}
      </form>

      {!started && !plan && <HowItWorks />}
      <ThemePicker />

      {running && runId && pendingQuestion(lines) && (
        <QuestionCard key={lines.length} q={pendingQuestion(lines)!} onAnswer={(a) => answerQuestion(runId, a)} />
      )}

      {started && (
        <section className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]">
          <Radar name={name} items={glimpses(lines)} running={running} />
          <div className="space-y-4 rounded-[var(--r-xl)] bg-card p-6 shadow-sm">
            <ol className="grid grid-cols-6 gap-2">
              {STEPS.map((s, i) => (
                <li key={s} className="text-center">
                  <div className={`h-1.5 rounded-full ${i < current ? "bg-brand" : i === current ? "animate-pulse bg-accent" : "bg-slate-200"}`} />
                  <p className={`mt-2 text-xs ${i <= current ? "font-semibold text-fg" : "text-slate-500"}`}>{i < current ? "✓ " : ""}{s}</p>
                </li>
              ))}
            </ol>
            <pre className="max-h-72 overflow-y-auto rounded-2xl bg-hero p-4 text-xs leading-relaxed whitespace-pre-wrap text-on-hero/90">
              {lines.map(displayLine).join("\n")}
            </pre>
            {error && <p className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p>}
          </div>
        </section>
      )}

      {plan && (
        <section className="mt-6 grid gap-6 xl:grid-cols-[1fr_420px]">
          <div className="space-y-4">
            <nav className="flex gap-2">
              {(["overview", "sections", "judges", "goodbarber", "logs"] as const).map((t) => (
                <button key={t} onClick={() => setTab(t)}
                  className={`rounded-full px-4 py-1.5 text-sm font-medium ${tab === t ? "bg-hero text-on-hero" : "bg-card text-slate-600"}`}>
                  {{ overview: "Analyse", sections: "Rubriques", judges: judging ? "Juges IA…" : judge?.aggregate.overall != null ? `Juges IA · ${judge.aggregate.overall}/10` : "Juges IA", goodbarber: "GoodBarber", logs: "Sources" }[t]}
                </button>
              ))}
            </nav>
            {tab === "overview" && <Overview plan={plan} />}
            {tab === "sections" && <Sections plan={plan} />}
            {tab === "judges" && (
              <JudgesView report={judge} judging={judging} error={judgeError} panel={panelInfo}
                onRun={(fresh) => evaluate(plan.run_id, fresh)} />
            )}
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
  { id: "terracotta", label: "Méditerranée", colors: ["#b9532f", "#ffcf6e", "#0d5c75"] },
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

/** L'agent a un doute : il pose la question et attend la réponse avant de continuer. */
function QuestionCard({ q, onAnswer }: { q: Question; onAnswer: (a: string) => void }) {
  const [text, setText] = useState("");
  const [sent, setSent] = useState(false);
  const send = (a: string) => { if (a.trim() && !sent) { setSent(true); onAnswer(a.trim()); } };
  return (
    <section className="mt-6 rounded-[var(--r-xl)] bg-card p-6 shadow-lg ring-2 ring-accent">
      <p className="text-sm font-semibold uppercase tracking-widest text-brand">L&apos;agent a une question</p>
      <p className="font-display mt-2 text-2xl font-bold">{q.question}</p>
      <div className="mt-4 flex flex-wrap gap-2">
        {q.choices.map((c) => (
          <button key={c} type="button" disabled={sent} onClick={() => send(c)}
            className="rounded-full bg-accent px-5 py-2 font-semibold text-on-accent hover:brightness-105 disabled:opacity-50">
            {c}
          </button>
        ))}
      </div>
      <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); send(text); }}>
        <input value={text} onChange={(e) => setText(e.target.value)} disabled={sent} className="input flex-1"
          placeholder={q.choices.length ? "Ou répondez librement…" : "Votre réponse (site, @compte, ville…)"} />
        <button disabled={sent || !text.trim()} className="rounded-xl bg-brand px-4 font-semibold text-page disabled:opacity-40">
          {sent ? "Envoyé" : "Répondre"}
        </button>
      </form>
    </section>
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
        <div className="rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <p className="font-semibold">À faire à la main dans GoodBarber</p>
          <p className="mt-1">
            Le titre de l&apos;accueil et la barre d&apos;onglets ne sont pas modifiables par l&apos;API : renommez
            l&apos;accueil dans Structure &gt; Accueil (détails dans l&apos;onglet GoodBarber).
          </p>
        </div>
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
        <p className="mt-3 flex flex-wrap items-center gap-2 text-sm text-slate-600">
          <span className="rounded-full bg-brand px-3 py-1 font-semibold text-page">Type détecté : {plan.profile.category}</span>
          <span>Ton : {plan.profile.tone}</span>
        </p>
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

const VERDICT: Record<JudgeVerdict, { label: string; cls: string }> = {
  pret: { label: "Prête à publier", cls: "bg-emerald-100 text-emerald-800" },
  a_retoucher: { label: "À retoucher", cls: "bg-amber-100 text-amber-800" },
  a_refaire: { label: "À refaire", cls: "bg-red-100 text-red-700" },
};

const CRITERION_LABEL: Record<string, string> = {
  bonne_entite: "Bonne entité (pas d'homonyme)",
  fidelite: "Fidélité aux sources",
  provenance: "Traçabilité (source / IA)",
  personnalisation: "Personnalisation",
  pertinence_rubriques: "Pertinence des rubriques",
  mise_en_forme: "Mise en forme",
  regles_design: "Règles de design",
  coherence_ux: "Cohérence et UX",
};

const scoreColor = (n: number) => (n >= 7.5 ? "bg-emerald-500" : n >= 5 ? "bg-amber-400" : "bg-red-500");

/** Évaluation par les juges IA : note du panel, détail par critère et par juge, désaccords, faits suspects. */
function JudgesView({ report, judging, error, panel, onRun }: {
  report: JudgeReport | null; judging: boolean; error: string | null; panel: JudgePanelInfo | null; onRun: (fresh: boolean) => void;
}) {
  const ag = report?.aggregate;
  const okJudges = report?.judges.filter((j) => j.ok) ?? [];
  const labelOf = (id: string) => report?.judges.find((j) => j.id === id)?.label.split(" (")[0] ?? id;
  return (
    <div className="space-y-4">
      <Card title="Évaluation par les juges IA">
        <p className="text-sm text-slate-600">
          Avant la publication, plusieurs modèles gratuits de familles différentes relisent indépendamment les sources
          et l&apos;app : bonne entité, fidélité, mise en forme, rubriques. Les corrections voulues par la majorité sont
          appliquées au plan, puis ils renotent. En cas de problème bloquant, l&apos;agent vous demande avant de publier.
        </p>
        <div className="mt-3 flex flex-wrap gap-2 text-xs">
          {(report?.judges ?? panel?.judges ?? []).map((j) => {
            const r = j as { ok?: boolean; skipped?: boolean; error?: string; available?: boolean };
            const state = report ? (r.ok ? "ok" : r.skipped ? "skip" : "err") : r.available ? "ready" : "skip";
            return (
              <span key={j.id} title={r.error ?? j.model}
                className={`rounded-full px-3 py-1 ${state === "ok" || state === "ready" ? "bg-brand/10 text-fg" : state === "err" ? "bg-red-50 text-red-700" : "bg-slate-100 text-slate-400 line-through"}`}>
                {state === "ok" ? "✓ " : state === "err" ? "✕ " : ""}{j.label}{state === "skip" ? ` (${j.key} manquante)` : state === "err" ? ` : ${r.error}` : ""}
              </span>
            );
          })}
        </div>
        <div className="mt-4 flex gap-2">
          <button type="button" disabled={judging} onClick={() => onRun(!!report)}
            className="rounded-xl bg-accent px-4 py-2 font-semibold text-on-accent hover:brightness-105 disabled:opacity-50">
            {judging ? "Les juges délibèrent…" : report ? "Renoter l'app (sans corriger)" : "Faire noter l'app"}
          </button>
        </div>
        {error && <p className="mt-3 rounded-xl bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      </Card>

      {ag && ag.overall != null && (
        <>
          <Card title="Verdict du panel">
            <div className="flex flex-wrap items-center gap-5">
              {report?.rejudged && report.before?.overall != null && report.before.overall !== ag.overall && (
                <div className="text-center text-slate-400">
                  <p className="font-display text-3xl font-bold line-through">{report.before.overall}</p>
                  <p className="text-xs">avant corrections</p>
                </div>
              )}
              <div className="text-center">
                <p className="font-display text-5xl font-extrabold">{ag.overall}<span className="text-xl text-slate-400">/10</span></p>
                <p className="text-xs text-slate-500">{ag.judges_ok} juge(s) sur {ag.judges_total}</p>
              </div>
              {ag.verdict && (
                <div>
                  <span className={`rounded-full px-4 py-1.5 font-semibold ${VERDICT[ag.verdict].cls}`}>{VERDICT[ag.verdict].label}</span>
                  <p className="mt-2 text-xs text-slate-500">
                    Votes : {Object.entries(ag.votes).map(([v, n]) => `${VERDICT[v as JudgeVerdict]?.label ?? v} ${n}`).join(" · ")}
                  </p>
                </div>
              )}
            </div>
            {report?.decision && (
              <p className={`mt-3 rounded-xl p-3 text-sm ${report.publish === false ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-800"}`}>
                {report.publish === false ? "⛔" : "✓"} Décision : {report.decision}
                {ag.blocking_reasons?.length ? ` (${ag.blocking_reasons.join(" ; ")})` : ""}
              </p>
            )}
            {ag.disagreements.length > 0 && (
              <p className="mt-3 rounded-xl bg-amber-50 p-3 text-sm text-amber-800">
                ⚠ Désaccord entre juges sur : {ag.disagreements.map((c) => CRITERION_LABEL[c] ?? c).join(", ")}
              </p>
            )}
          </Card>

          <Card title="Notes par critère">
            <ul className="space-y-3">
              {Object.entries(ag.criteria).map(([c, x]) => (
                <li key={c}>
                  <div className="flex items-baseline justify-between text-sm">
                    <span className="font-medium" title={x.description}>
                      {CRITERION_LABEL[c] ?? c}{x.disagreement && <span className="ml-2 text-xs text-amber-700">⚠ désaccord</span>}
                    </span>
                    <span className="font-mono font-semibold">{x.mean}/10</span>
                  </div>
                  <div className="mt-1 h-2 rounded-full bg-slate-100">
                    <div className={`h-2 rounded-full ${scoreColor(x.mean)}`} style={{ width: `${x.mean * 10}%` }} />
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    {Object.entries(x.by_judge).map(([j, n]) => `${labelOf(j)} ${n}`).join(" · ")}
                  </p>
                </li>
              ))}
            </ul>
          </Card>

          {!!report?.corrections?.length && (
            <Card title={`Corrections appliquées avant publication (${report.corrections.length})`}>
              <ul className="space-y-2 text-sm">
                {report.corrections.map((c, i) => (
                  <li key={i}>
                    <span className={`mr-2 rounded px-1.5 py-0.5 text-xs ${c.action.startsWith("retrait") ? "bg-red-50 text-red-700" : "bg-brand/10 text-fg"}`}>{c.action}</span>
                    {c.after ? (
                      <><span className="text-slate-400 line-through">{c.before}</span> → <b>{c.after}</b></>
                    ) : (
                      <b>{c.title}</b>
                    )}
                    <span className="ml-1 text-xs text-slate-500">
                      {c.reason ? `: ${c.reason} ` : ""}({c.judges.map(labelOf).join(", ")})
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          {ag.suspect_facts.length > 0 && (
            <Card title="Faits à vérifier (absents des sources selon les juges)">
              <ul className="space-y-1 text-sm">
                {ag.suspect_facts.map((f) => (
                  <li key={f.fact}>• {f.fact} <span className="text-xs text-slate-500">({f.judges.map(labelOf).join(", ")})</span></li>
                ))}
              </ul>
            </Card>
          )}

          <div className="grid gap-4 md:grid-cols-2">
            {okJudges.map((j) => (
              <div key={j.id} className="rounded-2xl bg-card p-5 shadow-sm">
                <div className="flex items-baseline justify-between">
                  <p className="font-semibold">{j.label}</p>
                  {j.verdict && <span className={`rounded-full px-2 py-0.5 text-xs ${VERDICT[j.verdict].cls}`}>{VERDICT[j.verdict].label}</span>}
                </div>
                <p className="text-xs text-slate-500">{j.model} · {j.seconds} s</p>
                {j.summary && <p className="mt-2 text-sm italic">« {j.summary} »</p>}
                <details className="mt-2 text-sm">
                  <summary className="cursor-pointer text-slate-500">Justifications</summary>
                  <ul className="mt-2 space-y-1.5">
                    {Object.entries(j.scores ?? {}).map(([c, s]) => (
                      <li key={c}><b>{CRITERION_LABEL[c] ?? c} : {s.score}/10</b> <span className="text-slate-600">{s.justification}</span></li>
                    ))}
                  </ul>
                  {!!j.strengths?.length && <p className="mt-2 text-emerald-700">+ {j.strengths.join(" · ")}</p>}
                  {!!j.weaknesses?.length && <p className="mt-1 text-red-700">− {j.weaknesses.join(" · ")}</p>}
                </details>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
