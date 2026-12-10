import type { Metadata } from "next";
import { Bricolage_Grotesque, DM_Sans, Fraunces, Instrument_Serif, Inter, Karla, Space_Grotesk, Unbounded } from "next/font/google";
import "./globals.css";

// polices des différents thèmes (chaque thème choisit sa paire titre / texte dans globals.css)
const bricolage = Bricolage_Grotesque({ subsets: ["latin"], variable: "--f-bricolage", display: "swap" });
const dmSans = DM_Sans({ subsets: ["latin"], variable: "--f-dmsans", display: "swap" });
const instrument = Instrument_Serif({ subsets: ["latin"], weight: "400", variable: "--f-instrument", display: "swap" });
const inter = Inter({ subsets: ["latin"], variable: "--f-inter", display: "swap" });
const unbounded = Unbounded({ subsets: ["latin"], variable: "--f-unbounded", display: "swap" });
const space = Space_Grotesk({ subsets: ["latin"], variable: "--f-space", display: "swap" });
const fraunces = Fraunces({ subsets: ["latin"], variable: "--f-fraunces", display: "swap" });
const karla = Karla({ subsets: ["latin"], variable: "--f-karla", display: "swap" });
const fonts = [bricolage, dmSans, instrument, inter, unbounded, space, fraunces, karla].map((f) => f.variable).join(" ");

export const metadata: Metadata = {
  title: "AppGen : de la présence en ligne à l'app",
  description: "Un agent qui lit le web d'une entreprise et construit son app GoodBarber",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr" data-theme="terracotta" className={`h-full antialiased ${fonts}`} suppressHydrationWarning>
      <body className="min-h-full bg-page text-fg">{children}</body>
    </html>
  );
}
