# Spec proposals waiting for approval

Rules already built (on `feat/polish`, then `feat/composition`), worded for `docs/specs/spec.md` but not
yet written there: the spec changes only with the user's approval. Once a proposal is
approved and copied into the spec, delete it from this file; delete the file when empty.

## Générateurs à partir d'une image (table after GEN-18)

| Règle | Générateur | Résultat | Paramètres principaux | Priorité |
|---|---|---|---|---|
| **GEN-19** | Trame de cercles | grille de disques plus grands dans les sombres, remplis de cercles ou d'une spirale | maille, cercles max, angle, en spirale, rangs décalés, contraste, blanc laissé vide | ensuite |
| **GEN-20** | Gribouillis | trait continu en boucles, plus larges dans les sombres, qui passe par les points du pointillisme | points, taille des boucles, avance par boucle, saut max | ensuite |
| **GEN-21** | Maillage | les points du pointillisme reliés en triangles, ou en cellules | points, cellules, arête max | ensuite |
| **GEN-22** | Relief | lignes horizontales soulevées par les sombres, lignes cachées effacées | espacement, hauteur, douceur, lignes cachées | ensuite |
| **GEN-23** | Traits au plus sombre | des gribouillis partent du plus sombre et vont vers les pixels les plus foncés en les éclaircissant, comme un croquis au crayon ; peu de levées | densité, longueur min et max des traits, essais d'angle, longueur des gribouillis, écart toléré, effacement et rayon, tonalité, directionnalité, courbes, graine | ensuite |
| **GEN-24** | Formes sur points | une forme (cercle, carré, triangle, étoile, croix, ×, spirale, au hasard) sur chaque point du pointillisme, plus grande et plus remplie dans les sombres | points, forme, taille min et max, remplissage, rotation (alignée, au hasard, selon le dégradé), graine | ensuite |
| **GEN-25** | Aplats | la zone du calque (bande de gris ou couleur séparée) remplie d'une couleur unie au feutre ou au surligneur : allers-retours de la largeur de la pointe, qui restent dans la forme, avec très peu de levées ; chaque couleur a son aplat | largeur de la pointe (mm), chevauchement, angle, contour, seuil, taches minimales (mm²) | ensuite |

## Machine, stylos et calques

- **MAC-3**, ajout : « Le profil donne aussi le S maximal du servo ($30). »
- **MAC-4** Un fichier d'essai de pression, pour le profil actif : trois traits de 120 mm étiquetés A, B, C. A fait varier S sur chaque G1, de S min à S max puis retour, et demande le mode laser $32=1. B change S par M3 tous les 10 mm sans lever le stylo. C est tracé au stylo baissé du profil. Il passe le validateur et n'entre pas au carnet.
- **CAL-5** Un calque peut fixer sa valeur S de M3 et sa vitesse de tracé ; sans elles, celles du profil machine s'appliquent. Un sketch les donne pour chacun de ses calques ; une couche qui garde les calques de son effet les garde, une couche qui force un calque les abandonne. La durée estimée et la simulation suivent la vitesse du calque.
- **TST-1**, ajout : « valeur S entre 0 et le S maximal du profil, vitesse F strictement positive ».

## Règles communes des générateurs

- **GEN-1**, ajout en fin de règle : « Un paramètre entier peut nommer ses valeurs : l'interface montre alors une liste de choix. »
- **GEN-1**, ajout : « Un paramètre peut être un texte, jusqu'à 100 000 caractères ; il se remplit aussi d'un fichier texte (.txt), choisi ou déposé sur le champ. »
- **GEN-5**, ajout : « Un sketch en cours de dessin s'arrête aussi à l'annulation, même au milieu d'une boucle de son propre code. Le chargement d'un sketch est limité à 10 s et son dessin à 120 s, pour qu'une boucle sans fin ne bloque pas l'application. »

## Atelier génératif

- **GNR-5**, nouvelle rédaction : « Une galerie de départ : champ de flux sur bruit, spirales, grille déformée, cercles concentriques perturbés (plusieurs groupes, en grille ou au hasard, qui se cachent), harmonographe, tuiles de Truchet, et trois shaders : interférences, métaballes, nuages tordus. »
- **GNR-6** La galerie livrée suit les mises à jour : un nouveau sketch arrive dans le dossier, une copie jamais modifiée prend la nouvelle version ; une copie modifiée ou supprimée n'est pas touchée.
- **GNR-7** L'atelier a un éditeur de code du sketch, à côté du dessin. Une pause dans la frappe enregistre le fichier et recalcule le dessin. Une erreur est signalée sur sa ligne. Un aide-mémoire et la complétion insèrent les fonctions des sketches et l'appel de chaque technique.
- **GNR-5**, ajout : « une mire de calibration : une ligne par valeur S, une colonne par vitesse ; chaque case est un calque à son S et sa vitesse (carré hachuré, trait, cercle, zigzag) ; les étiquettes sont tracées d'abord ; un cadre de la zone utile avec des croix d'angle est en option. »
- **GNR-5**, ajout : « une mire d'aplats au feutre : des carrés remplis, une colonne par chevauchement, une ligne par angle (0°, 45°, 90°) et une avec contour ; chaque carré est un calque à sa vitesse, les étiquettes sont sur le calque 1. »
- **GNR-8** Un sketch peut être un shader : une fonction donne le gris de chaque point de la feuille, et une technique des tracés (GEN-6 à GEN-22) le dessine comme une image. Un nouveau sketch part d'une feuille vide ou d'un shader.

## Composition de l'atelier

- **CMP-3**, ajout : « Le remplissage propose aussi l'aplat au feutre (largeur de la pointe, chevauchement, angle, contour) : des allers-retours qui restent dans la forme, en un seul trait par morceau. »
- **CMP-2**, ajout : « Les effets de texte proposent, en plus des polices Hershey (sans accents), des polices SVG d'un seul trait (EMS, licence SIL OFL) qui dessinent les accents du français. Une taille donne la même hauteur de capitales dans toutes les polices ; un caractère absent d'une police est dessiné sans son accent. »

## Interface (refonte, built on `feat/studio`)

- **APE-8**, ajout : « La variante des réglages en cours est signalée ; adopter une variante peut s'annuler, et un préréglage garde la mise en page et un nettoyage déjà réglé. »
- **APE-5**, ajout : « Les deux côtés montrent la même vue (dessin ou étape), avec le même zoom et le même déplacement, et leurs nombres clés. »
- **APE-8**, ajout : « Fermer la grille des variantes, ou en ouvrir une autre, arrête la vignette en cours de calcul. »
- **GEN-3**, ajout : « Les techniques, effets et modificateurs se choisissent sur des vignettes regroupées par famille, avec une recherche sur le nom et la description, sans tenir compte des accents ; Entrée choisit le premier résultat. »
- **PLA-4** Deux modes de taille : ajuster à la feuille (marges et alignement) ou taille libre ; déplacer le dessin ou saisir une taille ou un décalage passe en taille libre sans le faire bouger.
- **ENT-5**, nouvelle rédaction : « Recadrage en traçant un cadre sur l'image dans l'aperçu (poignées, déplacement), rotation par quart de tour, miroir horizontal et vertical. »
- **EXP-6** Avant l'export, une liste de contrôle montre si le dessin tient dans la feuille, le nombre de tracés courts au-delà du seuil d'alerte, le profil machine et le verdict du validateur ; chaque problème a son bouton de correction, et l'export G-code reste désactivé, avec sa raison, tant que le validateur le refuserait.
- **Écart à trancher, PLA-1** : la taille en pourcentage est construite en pourcentage de la taille du dessin (avec une largeur en mm), pas « de la zone utile ». PLA-2 (redimensionner à la main dans l'aperçu) et l'alerte « hors des marges » de PLA-3 ne sont pas construits.

## Projets et préréglages

- **PRJ-6** Tout document ouvert devient un projet, enregistré automatiquement à chaque pause dans les réglages, avec l'image jointe d'un sketch ; le dernier projet ouvert se rouvre au lancement. Un écran d'accueil propose de déposer un fichier, de créer un sketch, d'ouvrir la mire de calibration, les projets récents, la galerie et les exemples, avec leurs vignettes.

- **PRJ-2**, ajout à la liste des préréglages fournis : « trame de cercles, gribouillis, maillage, relief ».

## Feuille de route (section « Ensuite »)

- [ ] Trame de cercles, gribouillis, maillage, relief ; harmonographe, Truchet, cercles multiples (GEN-19 à GEN-22, GNR-5, GNR-6)
- [ ] Mire de calibration, essai de pression, S et vitesse par calque (MAC-3, MAC-4, CAL-5, TST-1, GNR-5)
- [ ] Refonte de l'interface : accueil, projets automatiques, listes et inspecteurs, choix sur vignettes, comparaison, liste de contrôle de l'export, mise en page (PRJ-6, APE-5, APE-8, PLA-4, ENT-5, EXP-6)
- [ ] Traits au plus sombre, formes sur points, aplats au feutre (GEN-23 à GEN-25, CMP-3, GNR-5)
- [ ] Éditeur de code et shaders dans l'atelier, arrêt des sketches qui bouclent (GNR-7, GNR-8, GEN-1, GEN-5)
