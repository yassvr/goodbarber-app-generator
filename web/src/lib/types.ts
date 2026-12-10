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
