# Règles de design des apps générées

Points communs des sites et applis grand public bien conçus (Airbnb, Apple, Stripe, Booking, Doctolib,
apps de restaurants et de clubs, recommandations WCAG, Material Design, Apple HIG, Nielsen Norman Group).
Ce fichier est injecté dans les consignes des IA (identité, rubriques, textes) et relu par les juges.
Les valeurs entre accolades sont remplies par `gbgen/design_rules.py`, qui applique aussi ces règles dans le code :
changer un seuil = changer la constante en haut de `design_rules.py`.

## couleurs
- Palette courte : 1 couleur de marque (principale) + 1 accent + des neutres (blanc, gris clairs, quasi-noir). Jamais plus de 3 couleurs franches.
- Fonds clairs et neutres : fond de l'app et des contenus blanc ou gris très clair (pas de rose, beige, bleu ou couleur pastel en fond de texte).
- La couleur de marque va sur la barre du haut, les boutons, les liens, les icônes actives ; jamais en grand fond de lecture.
- Contraste WCAG AA minimum : texte courant {CONTRAST_TEXT}:1 (visé {CONTRAST_BODY}:1), gros titres et icônes {CONTRAST_LARGE}:1. Texte blanc sur la couleur de marque, texte quasi-noir sur fond clair.
- Interdits : rouge sur rose, texte foncé sur bleu ou couleur moyenne, texte coloré sur fond coloré, deux couleurs vives de même teinte côte à côte.
- L'accent est une teinte nettement différente de la marque (au moins {ACCENT_HUE_GAP}° sur le cercle chromatique), réservé aux petits détails (badges, puces, soulignés).

## typographie
- 2 familles au maximum : une pour les titres (peut avoir du caractère), une sans empattement très lisible pour le texte (Inter, Open Sans, Lato, Roboto, Source Sans, Nunito, Work Sans).
- Jamais de police décorative (script, display, manuscrite) pour le texte courant.
- Hiérarchie nette : titre de page, sous-titre, texte ; pas de MAJUSCULES sur une phrase entière.

## textes
- Nom de l'app : {APP_NAME_MAX} caractères au plus. Accroche : {TAGLINE_MAX} caractères au plus, une phrase.
- Titre de rubrique (onglet) : 1 à 2 mots, {SECTION_TITLE_MAX} caractères au plus (« Tarifs », « Planning », « Nous trouver »).
- Titre d'élément : {ITEM_TITLE_MAX} caractères au plus, sans « Lire la suite », sans date ni nom de site collés.
- Résumé : {SUMMARY_MAX} caractères au plus (1 à 2 phrases).
- Paragraphes courts : {PARA_SENTENCES} phrases ou {PARA_MAX} caractères au plus ; jamais de pavé.
- Page de présentation : accroche de 2 à 3 phrases, puis {POINTS_MIN} à {POINTS_MAX} points courts ({POINT_MAX} caractères chacun), puis un seul appel à l'action. {PAGE_MAX} caractères au total.
- Article : {ARTICLE_MAX} caractères au plus, découpé en paragraphes.
- Un seul appel à l'action par page, verbe d'action en tête (« Réserver », « Appeler », « Adhérer »), {CTA_MAX} caractères au plus.
- Ton direct, phrases simples, vouvoiement, aucun fait inventé.

## images
- Photos réelles de l'entité, nettes : au moins {IMG_MIN_W} × {IMG_MIN_H} px, format entre {IMG_RATIO_MIN} et {IMG_RATIO_MAX} (largeur / hauteur).
- Bandeau d'accueil (héros) : photo paysage (ratio {HERO_RATIO_MIN} à {HERO_RATIO_MAX}, idéalement 16:9), au moins {HERO_MIN_W} px de large, sans texte incrusté.
- Pas de logo, badge App Store, capture d'écran, pictogramme ou visuel plein de texte comme photo.
- La même photo n'apparaît pas deux fois dans une même rubrique ; une image par élément de liste.

## structure
- {SECTIONS_MIN} à {SECTIONS_MAX} rubriques en tout, accueil compris ; les 4 premières sont les plus utiles au public (la barre d'onglets en montre 5).
- Pas deux rubriques au même rôle (une seule carte, un seul contact, une seule galerie, un seul agenda...).
- Pas de rubrique vide. Une rubrique de liste (actus, galerie, catalogue) a au moins {LIST_MIN} éléments, sinon elle est fusionnée ou retirée.
- Galerie : {GALLERY_MIN} photos au moins, {LIST_MAX} au plus. Listes : {LIST_MAX} éléments au plus.
- Accueil : héros (photo, nom, accroche, bouton principal) puis {HOME_BLOCKS_MIN} à {HOME_BLOCKS_MAX} blocs vers les rubriques clés (actus, galerie, agenda, infos pratiques), mentions légales en bas.
- Contact et accès toujours atteignables (téléphone en un clic, adresse avec carte) pour une activité locale.
