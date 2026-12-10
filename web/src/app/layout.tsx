import type { Metadata } from "next";
import { Bricolage_Grotesque, DM_Sans } from "next/font/google";
import "./globals.css";

// typographie propre au projet : titres expressifs, texte lisible
const display = Bricolage_Grotesque({ subsets: ["latin"], variable: "--font-display", display: "swap" });
const body = DM_Sans({ subsets: ["latin"], variable: "--font-body", display: "swap" });

export const metadata: Metadata = {
  title: "AppGen : de la présence en ligne à l'app",
  description: "Un agent qui lit le web d'une entreprise et construit son app GoodBarber",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr" className={`h-full antialiased ${display.variable} ${body.variable}`}>
      <body className="min-h-full bg-[#F3EEE4] text-[#10262B]">{children}</body>
    </html>
  );
}
