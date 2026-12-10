// Types d'app proposés à la première étape du formulaire.
// `key` = catégorie envoyée au pipeline (gbgen/ai : CATEGORIES) ; null = détection automatique.

export type Filter = "contenu" | "reservation" | "commerce";

/** Où va la valeur d'un champ dans la requête envoyée à l'API. */
export type FieldTarget = "url" | "city" | "ref" | "detail";

export interface TypeField {
  id: string;
  label: string;
  placeholder?: string;
  to: FieldTarget;
}

export interface AppTypeDef {
  id: string;
  key: string | null;
  label: string;
  icon: string;
  tags: Filter[];
  color: string;
  nameLabel: string;
  namePlaceholder: string;
  hero: string; // accroche affichée dans l'illustration
  cta: string; // bouton de l'illustration
  screens: string[]; // rubriques typiques (illustration + aperçu)
  fields: TypeField[];
}

const city = (placeholder = "Ajaccio"): TypeField => ({ id: "city", label: "Ville", placeholder, to: "city" });
const site = (label = "Site web"): TypeField => ({ id: "url", label, placeholder: "https://...", to: "url" });
const ref = (id: string, label: string, placeholder = "https://..."): TypeField => ({ id, label, placeholder, to: "ref" });
const detail = (id: string, label: string, placeholder: string): TypeField => ({ id, label, placeholder, to: "detail" });

export const FILTERS: { id: Filter | "all"; label: string }[] = [
  { id: "all", label: "Tous" },
  { id: "contenu", label: "Contenu" },
  { id: "reservation", label: "Réservation" },
  { id: "commerce", label: "Commerce" },
];

export const APP_TYPES: AppTypeDef[] = [
  {
    id: "restaurant", key: "restaurant", label: "Restaurant / Café", icon: "🍽️", tags: ["reservation", "commerce"],
    color: "#B23A48", nameLabel: "Nom du restaurant", namePlaceholder: "U Fornu",
    hero: "Une table vous attend", cta: "Réserver", screens: ["La carte", "Réserver", "Horaires", "Avis & photos"],
    fields: [city(), site(), ref("maps", "Lien Google Maps ou TripAdvisor"), ref("menu", "Page de la carte / du menu"),
      ref("insta", "Instagram", "https://instagram.com/..."), detail("spec", "Spécialité", "Cuisine corse, pizzas au feu de bois")],
  },
  {
    id: "sport", key: "sport", label: "Salle de sport / Club", icon: "🏋️", tags: ["reservation"],
    color: "#E63946", nameLabel: "Nom de la salle ou du club", namePlaceholder: "Fitness Park Ajaccio",
    hero: "Votre séance commence ici", cta: "Essai gratuit", screens: ["Planning", "Abonnements", "Coachs", "Essai gratuit"],
    fields: [city(), site(), ref("planning", "Page du planning des cours"), ref("social", "Instagram ou Facebook"),
      detail("disciplines", "Disciplines", "Crossfit, yoga, musculation")],
  },
  {
    id: "shop", key: "shop", label: "Commerce / Boutique", icon: "🛍️", tags: ["commerce"],
    color: "#3A0CA3", nameLabel: "Nom de la boutique", namePlaceholder: "Casa di u Pane",
    hero: "Nos nouveautés en boutique", cta: "Voir les produits", screens: ["Produits", "Nouveautés", "Horaires", "Nous trouver"],
    fields: [city(), site(), ref("eshop", "Boutique en ligne"), ref("maps", "Lien Google Maps"),
      ref("insta", "Instagram", "https://instagram.com/..."), detail("products", "Ce que vous vendez", "Produits corses, épicerie fine")],
  },
  {
    id: "person", key: "person", label: "Artiste / Personnalité", icon: "🎤", tags: ["contenu"],
    color: "#C2185B", nameLabel: "Nom de l'artiste ou de la personnalité", namePlaceholder: "I Muvrini",
    hero: "Nouvel album disponible", cta: "Écouter", screens: ["Actualités", "Concerts", "Vidéos", "Galerie"],
    fields: [ref("insta", "Instagram", "https://instagram.com/..."), ref("youtube", "YouTube", "https://youtube.com/@..."),
      ref("music", "Spotify / Deezer", "https://open.spotify.com/artist/..."), ref("dates", "Page des concerts / de l'agenda"),
      site("Site officiel"), detail("role", "Activité", "Chanteur, humoriste, sportif...")],
  },
  {
    id: "association", key: "association", label: "Association", icon: "🤝", tags: ["contenu"],
    color: "#2A9D8F", nameLabel: "Nom de l'association", namePlaceholder: "Les Amis du Patrimoine",
    hero: "Rejoignez l'aventure", cta: "Adhérer", screens: ["Nos actions", "Agenda", "Adhérer", "Actualités"],
    fields: [city(), site(), ref("helloasso", "Page HelloAsso", "https://www.helloasso.com/associations/..."),
      ref("facebook", "Facebook", "https://facebook.com/..."), detail("cause", "Domaine / cause", "Patrimoine, solidarité, sport...")],
  },
  {
    id: "municipality", key: "municipality", label: "Mairie / Collectivité", icon: "🏛️", tags: ["contenu"],
    color: "#1D3557", nameLabel: "Nom de la commune ou de la collectivité", namePlaceholder: "Mairie de Corte",
    hero: "Toute la vie de la commune", cta: "Démarches", screens: ["Actualités", "Démarches", "Agenda", "Contacts"],
    fields: [site("Site de la mairie"), ref("agenda", "Page agenda / événements"), ref("facebook", "Facebook", "https://facebook.com/...")],
  },
  {
    id: "event", key: "culture", label: "Événement / Festival", icon: "🎪", tags: ["contenu", "reservation"],
    color: "#E76F00", nameLabel: "Nom de l'événement", namePlaceholder: "Calvi on the Rocks",
    hero: "Le programme est en ligne", cta: "Billetterie", screens: ["Programme", "Billetterie", "Infos pratiques", "Galerie"],
    fields: [city("Calvi"), site(), detail("dates", "Dates", "12-14 juillet 2027"), ref("tickets", "Billetterie"),
      ref("insta", "Instagram", "https://instagram.com/...")],
  },
  {
    id: "brand", key: "brand", label: "Marque", icon: "🏷️", tags: ["commerce", "contenu"],
    color: "#1F1F1F", nameLabel: "Nom de la marque", namePlaceholder: "Mattei",
    hero: "La nouvelle collection", cta: "Découvrir", screens: ["Collections", "Boutique", "Notre histoire", "Actualités"],
    fields: [site(), ref("eshop", "Boutique en ligne"), ref("insta", "Instagram", "https://instagram.com/..."),
      ref("tiktok", "TikTok", "https://tiktok.com/@...")],
  },
  {
    id: "hotel", key: "hotel", label: "Hôtel / Hébergement", icon: "🏨", tags: ["reservation"],
    color: "#0B5394", nameLabel: "Nom de l'hôtel", namePlaceholder: "Hôtel Les Mouettes",
    hero: "Votre séjour face à la mer", cta: "Réserver", screens: ["Chambres", "Réserver", "Services", "La région"],
    fields: [city(), site(), ref("booking", "Booking / Airbnb"), ref("reviews", "TripAdvisor ou Google Maps")],
  },
  {
    id: "tourism", key: "tourism", label: "Tourisme / Loisirs", icon: "🧭", tags: ["reservation"],
    color: "#0096C7", nameLabel: "Nom de l'activité", namePlaceholder: "Nave Va Croisières",
    hero: "Partez à l'aventure", cta: "Réserver", screens: ["Activités", "Tarifs", "Réserver", "Avis"],
    fields: [city("Porto"), site(), ref("reviews", "TripAdvisor / GetYourGuide"), ref("insta", "Instagram", "https://instagram.com/..."),
      detail("activities", "Activités proposées", "Excursions en bateau, randonnées")],
  },
  {
    id: "health", key: "health", label: "Santé / Bien-être", icon: "🩺", tags: ["reservation"],
    color: "#168AAD", nameLabel: "Nom du cabinet ou de l'institut", namePlaceholder: "Cabinet de kiné du Cours",
    hero: "Prenez soin de vous", cta: "Prendre RDV", screens: ["Soins", "Rendez-vous", "Horaires", "Équipe"],
    fields: [city(), site(), ref("booking", "Doctolib / Planity"), detail("spec", "Spécialité", "Kinésithérapie, ostéopathie")],
  },
  {
    id: "auto", key: null, label: "Autre / Détection auto", icon: "✨", tags: [],
    color: "#6366F1", nameLabel: "Nom de l'entreprise ou de l'entité", namePlaceholder: "U Fornu",
    hero: "Votre app, en quelques minutes", cta: "Découvrir", screens: ["Accueil", "Actualités", "Galerie", "Contact"],
    fields: [city(), site()],
  },
];

// Indices pour deviner le type à partir de ce que l'utilisateur tape (nom, domaine, compte).
const HINTS: [string, RegExp][] = [
  ["municipality", /mairie|commune|ville[- ]de|collectivit|communaut[ée] de communes|cdc|agglo/i],
  ["event", /festival|fest\b|nuits?\b|on the rocks|salon\b|foire|rencontres|concert/i],
  ["association", /\basso|association|helloasso|amicale|comit[ée]|f[ée]d[ée]ration/i],
  ["sport", /fitness|gym|salle de sport|crossfit|sport|club|yoga|pilates|muscu|basic.?fit|keep.?cool|vita ?libert|orange bleue|neoness|magic ?form|appart fitness|on ?air|wellness|boxe|dojo|aqua|piscine|danse/i],
  ["hotel", /h[oô]tel|camping|g[iî]te|r[ée]sidence|chambres? d'h[oô]tes|airbnb|booking\.com/i],
  ["restaurant", /restau|pizz|brasserie|bistro|caf[ée]|\bbar\b|trattoria|snack|boulangerie|p[aâ]tisserie|tripadvisor/i],
  ["tourism", /croisi|excursion|kayak|plong[ée]e|randonn|tour\b|visite|location de bateau|getyourguide/i],
  ["health", /kin[ée]|cabinet|dentist|ost[ée]o|m[ée]decin|pharmacie|institut|spa\b|doctolib|planity/i],
  ["shop", /boutique|shop|store|[ée]picerie|magasin|librairie|fleuriste|cave\b/i],
  ["person", /spotify|deezer|youtube\.com\/@|chanteu|artiste|official|officiel/i],
];

/** Type le plus probable d'après le texte saisi ; "auto" si rien ne ressort. */
export function guessType(text: string): string {
  const t = text.trim();
  if (!t) return "auto";
  const hit = HINTS.find(([, re]) => re.test(t));
  if (hit) return hit[0];
  if (/^@/.test(t) || /instagram\.com|tiktok\.com/i.test(t)) return "person";
  return "auto";
}
