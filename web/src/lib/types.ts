// Reflet de gbgen/models.py (à garder synchronisé)
export type SectionType =
  | "home" | "article" | "custom_page" | "gallery" | "events" | "maps"
  | "contact" | "video" | "social" | "catalog" | "links";

export interface ContentItem {
  title: string;
  body?: string;
  summary?: string;
  image_url?: string | null;
  link?: string | null;
  date?: string | null;
  address?: string | null;
  price?: string | null;
  source_url?: string | null;
  generated?: boolean;
}

export interface Section {
  id: string;
  title: string;
  type: SectionType;
  icon?: string;
  description?: string;
  items: ContentItem[];
  why?: string;
}

export interface VisualIdentity {
  primary: string;
  secondary: string;
  accent: string;
  background: string;
  text: string;
  font_heading: string;
  font_body: string;
  logo_url?: string | null;
  found_or_proposed: string;
  rationale: string;
}

export interface AppPlan {
  run_id: string;
  app_name: string;
  tagline: string;
  input: { name: string; url?: string; description?: string; city?: string; app_type?: string | null };
  profile: {
    summary: string;
    category: string;
    activities: string[];
    audiences: { name: string; needs: string[] }[];
    tone: string;
    key_facts: string[];
  };
  identity: VisualIdentity;
  sections: Section[];
  evidence_summary: {
    sources: Record<string, number>;
    images: number;
    socials: Record<string, string>;
    contact: Record<string, string>;
    urls: string[];
  };
  warnings: string[];
}

export interface RunInput {
  name: string;
  url?: string;
  description?: string;
  city?: string;
  references: string[];
  app_type?: string;
  details?: Record<string, string>;
  fresh: boolean;
  publish?: boolean;
}

// Reflet de gbgen/judge.py (LLM-as-a-judge)
export type JudgeVerdict = "pret" | "a_retoucher" | "a_refaire";

export interface JudgeResult {
  id: string;
  label: string;
  provider: string;
  model: string;
  key: string;
  ok: boolean;
  skipped?: boolean;
  error?: string;
  seconds?: number;
  scores?: Record<string, { score: number; justification: string }>;
  suspect_facts?: string[];
  strengths?: string[];
  weaknesses?: string[];
  verdict?: JudgeVerdict;
  summary?: string;
}

export interface CriterionAggregate {
  description: string;
  mean: number;
  median: number;
  min: number;
  max: number;
  spread: number;
  by_judge: Record<string, number>;
  disagreement: boolean;
}

export interface JudgeAggregate {
  overall: number | null;
  overall_100: number | null;
  verdict: JudgeVerdict | null;
  votes: Record<string, number>;
  criteria: Record<string, CriterionAggregate>;
  disagreements: string[];
  suspect_facts: { fact: string; judges: string[] }[];
  judges_ok: number;
  judges_total: number;
  blocking?: boolean;
  blocking_reasons?: string[];
}

export interface JudgeCorrection {
  action: string; // "retrait" | "retrait rubrique" | "mise en forme"
  target: string;
  title?: string;
  field?: string;
  before?: string;
  after?: string;
  judges: string[];
  reason: string;
}

export interface JudgeReport {
  run_id: string;
  created_at: string;
  mode?: "gate" | "manual";
  criteria: Record<string, string>;
  before?: JudgeAggregate;
  corrections?: JudgeCorrection[];
  rejudged?: boolean;
  publish?: boolean;
  decision?: string;
  aggregate: JudgeAggregate;
  judges: JudgeResult[];
}

export interface JudgePanelInfo {
  gate: boolean;
  judges: { id: string; label: string; model: string; available: boolean; key: string }[];
}
