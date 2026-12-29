# OG-coder : spécification

**Besoin prioritaire.** Voir ce que produit chaque étape, de l'image aux tracés, puis nettoyer ou fusionner les tracés trop petits, jusqu'à obtenir un nombre raisonnable de levées de stylo en sortie. La matière (stylos, papier, séchage) passe après.

## Objet et périmètre

OG-coder transforme une image ou un SVG en G-code prêt à tracer sur le CDLC 1035, avec un aperçu fidèle du résultat avant l'envoi.

- Utilisateur : une seule personne, en local, sous Windows.
- Entrées : images (PNG, JPG, WebP, BMP, TIFF), fichiers SVG, fichiers G-code à nettoyer, ou aucune entrée pour un dessin génératif.
- Sorties : G-code pour Grbl 1.1f avec servo, SVG organisé par calques, image PNG de l'aperçu.
- Priorité : voir et nettoyer les tracés produits, étape par étape. La matière (stylo, encre, papier) vient ensuite.
- Hors périmètre : le pilotage de la machine (UGS reste l'outil d'envoi), l'édition des points d'un trait (la gomme et le crayon de CMP-10 sont la retouche à la main), les comptes et le stockage en ligne.

## Machine et profil G-code

Le G-code produit suit le profil déjà validé sur la machine, et aucun fichier ne sort s'il risque d'envoyer la tête hors de la feuille.

| Paramètre | Valeur par défaut | Remarque |
|---|---|---|
| Zone utile | 300 × 210 mm | réglages Grbl $130 et $131 |
| Origine | coin bas gauche de la feuille | position de la tête à la mise à zéro, sans fin de course |
| Unités et mode | G21, G90 | millimètres, coordonnées absolues |
| Stylo baissé | M3 S1000 | valeur S réglable par stylo, de 100 à 1000, environ 19 positions réelles |
| Stylo levé | M5 | |
| Temporisation du servo | G4 P0.2 | après chaque M3 et chaque M5 |
| Vitesse de tracé | F1500 | réglable par stylo |
| Déplacements à vide | G0 | vitesse fixée par $110 dans Grbl |
| Axe Y | inversé par rapport au SVG | Y du SVG vers le bas, Y machine vers le haut |
| Fin de fichier | M5, G4 P0.2, G0 X0 Y0 | retour à l'origine stylo levé |

- **MAC-1** L'export est refusé, avec un message, si une coordonnée sort de la feuille ou de la zone utile.
- **MAC-2** Chaque suite de G1 est précédée d'un M3 et suivie d'un M5 avant le G0 suivant.
- **MAC-3** Le profil machine est modifiable et enregistré. Plusieurs profils peuvent coexister, pour une autre machine ou un autre firmware. Le profil donne aussi le S maximal du servo ($30).
- **MAC-4** Un fichier d'essai de pression, pour le profil actif : trois traits de 120 mm étiquetés A, B, C. A fait varier S sur chaque G1, de S min à S max puis retour, et demande le mode laser $32=1. B change S par M3 tous les 10 mm sans lever le stylo. C est tracé au stylo baissé du profil. Il passe le validateur et n'entre pas au carnet.

## Flux de travail

Une séance va de l'import au fichier ouvert dans UGS, et chaque réglage relance seulement les étapes situées après lui.

1. Entrée : importer une image, un SVG ou un G-code, ou partir d'une feuille vide pour un dessin génératif.
2. Pré-traitement : recadrer, tourner, régler luminosité, contraste et flou.
3. Calques : pour chaque calque, choisir un stylo, une zone de l'image et un ou plusieurs générateurs.
4. Nettoyage : supprimer les petits points, lisser, simplifier.
5. Placement : choisir le format de papier, la taille, la position et la rotation du dessin.
6. Optimisation : vpype fusionne et ordonne les tracés pour réduire les levées de stylo et les trajets à vide.
7. Contrôle : lire les statistiques, regarder l'aperçu à la largeur réelle des stylos, lancer la simulation.
8. Export : enregistrer le G-code, avec les pauses de changement de stylo, puis l'ouvrir dans UGS.

Les étapes 2 à 4 ne s'appliquent pas à un SVG ni à un G-code importés, qui entrent directement au nettoyage.

## Entrées et pré-traitement

Toute entrée devient soit une image en niveaux de gris, soit directement des tracés en millimètres, et la transparence compte toujours comme du blanc.

### Entrées

- **ENT-1** Import d'une image par bouton ou glisser-déposer : PNG, JPG, WebP, BMP, TIFF. Les zones transparentes sont hors du dessin : aucune technique n'y trace, et leur bord ne compte pas comme un saut de gris (une courbe de niveau ne s'y empile pas). Les couleurs (GEN-12) et l'image donnée à un sketch les comptent comme du blanc. Une image plus grande que 4000 px sur son grand côté est ramenée à 4000 px à l'import, deux fois la plus grande résolution de travail (PRE-4) ; le projet garde le fichier tel qu'il a été donné.
- **ENT-2** Import d'un SVG : chaque groupe de premier niveau devient un calque, les courbes sont converties en polylignes à 0,1 mm près.
- **ENT-3** Import d'un G-code : les G1, et les arcs G2 et G3 (centre par I et J ou rayon R, cercle complet compris) suivis sur leur cercle à 0,01 mm près, tracés entre un M3 et un M5 (ou sous un Z de travail) deviennent des polylignes, les G0 sont ignorés. Un mot compte où qu'il soit sur sa ligne, jamais dans un commentaire ; les pouces (G20) et le mode relatif (G91) sont suivis. Le fichier peut ensuite être nettoyé, réordonné, replacé et réexporté avec le profil machine.
- **ENT-4** Feuille vide : point de départ sans image, où empiler des couches ; elle remplace le sketch de composition vide.
- **ENT-5** Recadrage en traçant un cadre sur l'image dans l'aperçu (poignées, déplacement), rotation par quart de tour, miroir horizontal et vertical.
- **ENT-6** Retirée. La chaîne externe magick, autotrace, vpype est remplacée par les étapes intégrées (ENT-1, PRE-1 à PRE-6, GEN-6, GEN-10).

### Pré-traitement de l'image

- **PRE-1** Luminosité, contraste, gamma, inversion.
- **PRE-2** Égalisation locale du contraste (CLAHE), pour les images ternes ou mal éclairées.
- **PRE-3** Flou avant seuil, rayon en pixels, contre le bruit et les artefacts JPEG.
- **PRE-4** Résolution de calcul réglable de 200 à 2 000 px sur le grand côté. Plus elle est élevée, plus il y a de détails et de bruit.
- **PRE-5** Pipette : la valeur de gris sous le pointeur s'affiche, pour régler un seuil à partir d'une zone précise de l'image.
- **PRE-6** Vue du niveau de gris traité, en alternance avec l'image d'origine.

## Calques, stylos et papier

Un calque correspond à un stylo et à un passage de la machine. Le stylo choisi fixe le rendu de l'aperçu, l'espacement des hachures et les pauses du G-code.

### Stylos

- **STY-1** La boîte de stylos est enregistrée pour tous les projets : nom, couleur, largeur de trait en mm. Elle se modifie depuis le choix du stylo de n'importe quelle couche (« Gérer ma boîte de stylos… ») ; une boîte neuve a quatre stylos (noir 0,5, noir fin 0,1, rouge 0,5, bleu 0,5). Un projet garde une copie des stylos qu'il utilise : il se rouvre pareil si un stylo est retiré de la boîte, et suit la boîte quand un stylo y est modifié. Le type (bille, feutre, gel, pinceau), la valeur S de M3, la vitesse de tracé et le temps de séchage restent à faire.
- **STY-2** Chaque couche prend un stylo de la boîte, d'un clic sur sa pastille dans la liste des couches ou dans ses réglages ; une couche nouvelle prend celui de la couche sélectionnée, ou à défaut de la première couche qui en a un. L'aperçu dessine la couche à la couleur et à la largeur de son stylo. Les couches du même stylo sont tracées ensemble, un changement de stylo entre deux stylos : la notion de calque disparaît de l'interface. Une couche dont l'effet donne ses propres calques peut les garder (« Stylos de l'effet »). La liste « Stylos » de la feuille change le stylo de toutes les couches qui l'utilisent. L'export nomme chaque calque du nom de son stylo (SVG, fichiers séparés par calque). Une feuille trace avec 24 stylos au plus. Un calque que donne un effet a lui aussi un stylo de la boîte, d'une couleur différente des autres tant qu'il en reste ; on le change dans la liste « Stylos ». Seuls gardent leur propre aspect les couleurs d'un fichier et les calques dont un sketch règle le S ou la vitesse.
- **STY-3** L'espacement des hachures peut s'exprimer en multiple de la largeur du stylo (par exemple 1,5 ×), et se recalcule quand on change de stylo.

### Calques

- **CAL-1** Calques ajoutés, supprimés, renommés, masqués, réordonnés. L'ordre de la liste est l'ordre de tracé.
- **CAL-2** Changement de stylo : quand deux calques successifs utilisent des stylos différents, le G-code insère M5, un retour à la position de changement, un commentaire qui nomme le stylo suivant, puis M0.
- **CAL-3** Séchage : si le stylo du calque terminé a un temps de séchage, le G-code insère G4 P de cette durée avant le calque suivant.
- **CAL-4** Deux calques consécutifs avec le même stylo s'enchaînent sans pause, et vpype peut les ordonner ensemble.
- **CAL-5** Un calque peut fixer sa valeur S de M3 et sa vitesse de tracé ; sans elles, celles du profil machine s'appliquent. Un sketch les donne pour chacun de ses calques ; une couche qui garde les calques de son effet les garde, une couche qui force un calque les abandonne. La durée estimée et la simulation suivent la vitesse du calque.

### Papier

- **PAP-1** Formats proposés dans Mise en page : toute la zone utile de la machine (par défaut), A2 à A7, B3 à B6, carré 200 × 200, et format libre, en paysage ou en portrait. Le papier se pose dans le coin en bas à gauche de la zone utile, au point zéro ; le dessin, les marges et la validation du G-code s'y tiennent. Le format s'enregistre avec le projet ; un préréglage ne le change pas.
- **PAP-2** Un format plus grand que la zone utile du profil machine ne peut pas être choisi, ni dans le sens où il dépasse ; s'il dépasse après un changement de machine, le calcul et l'export sont refusés avec un message.

## Générateurs de tracés

Un générateur est un module qui déclare ses paramètres et renvoie des polylignes en millimètres. L'interface construit ses réglages à partir de cette déclaration, ce qui permet d'ajouter une technique sans toucher à l'interface.

### Règles communes

- **GEN-1** Chaque paramètre déclare son nom, son type, ses bornes, son pas, sa valeur par défaut et son unité. Un paramètre entier peut nommer ses valeurs : l'interface montre alors une liste de choix. Un paramètre peut être un texte, jusqu'à 100 000 caractères ; il se remplit aussi d'un fichier texte (.txt), choisi ou déposé sur le champ.
- **GEN-2** Un générateur est déterministe : même entrée, mêmes paramètres et même graine donnent le même résultat.
- **GEN-3** Une couche peut cumuler plusieurs générateurs, par exemple des contours et des hachures. Les techniques, effets et modificateurs se choisissent sur des vignettes regroupées par famille, avec une recherche sur le nom et la description, sans tenir compte des accents ; Entrée choisit le premier résultat.
- **GEN-4** La zone d'une couche est une bande de gris (plus sombre que A et plus claire que B), pour réserver une technique aux tons moyens par exemple. Les gris se choisissent sur l'histogramme de l'image telle que la couche la voit (son contraste et son inversion compris), dessiné sous le réglage ; la part de l'image gardée est affichée. « Voir la zone », éteint tant qu'on ne l'allume pas, assombrit dans l'aperçu ce que la zone laisse. Une pipette prend la bande sur l'image : un clic garde les gris à 10 % de part et d'autre de celui du point cliqué. La bande comprend sa borne sombre et pas sa borne claire, sauf 100 % : de 0 % elle garde le noir pur, jusqu'à 100 % le blanc pur, et deux bandes qui se touchent ne partagent aucun point.
- **GEN-5** Un calcul de plus d'une seconde affiche sa progression et peut être annulé. Un sketch en cours de dessin s'arrête aussi à l'annulation, même au milieu d'une boucle de son propre code. Le chargement d'un sketch est limité à 10 s et son dessin à 120 s, pour qu'une boucle sans fin ne bloque pas l'application.

### Générateurs à partir d'une image

| Règle | Générateur | Résultat | Paramètres principaux | Priorité |
|---|---|---|---|---|
| **GEN-6** | Contours par seuil | contours fermés des zones plus sombres qu'un seuil | seuil | lot 2 |
| **GEN-7** | Hachures | lignes parallèles dans la zone du calque | angle, espacement, croisées | ensuite |
| **GEN-8** | Courbes de niveau | N contours réguliers, comme une carte topographique | nombre de niveaux, plage de gris | ensuite |
| **GEN-9** | Lignes de flux | lignes qui suivent les formes, plus serrées dans les sombres | espacement min et max, longueur, poids des contours, bruit | ensuite |
| **GEN-10** | Ligne centrale | axe des traits d'un dessin au trait ou d'une gravure scannée | seuil, longueur minimale | lot 2 |
| **GEN-11** | Ondulations | lignes dont l'amplitude ou la fréquence suit le gris | pas, amplitude, fréquence | ensuite |
| **GEN-12** | Séparation des couleurs | une couche Gris tracé par couleur dominante, associée au stylo le plus proche | nombre de couleurs, stylos disponibles | ensuite |
| **GEN-13** | Point de croix | petites croix sur une grille, reliées en lignes continues | taille de maille, seuil | ensuite |
| **GEN-14** | Pointillisme | points plus serrés dans les sombres, espacés régulièrement, un petit cercle ou un tiret par point | nombre de points, marque, taille du point, sens et angle des tirets, régularité, contraste, blanc laissé vide, graine | ensuite |
| **GEN-15** | Ligne unique | un seul trait continu qui passe par des milliers de points (TSP art) | nombre de points, saut max, régularité, contraste, blanc laissé vide, graine | ensuite |
| **GEN-16** | Spirale | une seule spirale depuis un centre, qui ondule plus fort dans les sombres | pas, amplitude, fréquence, blanc laissé vide, centre | ensuite |
| **GEN-17** | Remplissage concentrique | zones plus sombres qu'un seuil, remplies de contours parallèles à leur bord | seuil, espacement, nombre de contours max | ensuite |
| **GEN-18** | Hachures tonales | une à quatre directions de hachures, ajoutées à mesure que le gris fonce, comme en gravure | angle, espacement, nombre de séries, blanc laissé vide | ensuite |
| **GEN-19** | Trame de cercles | grille de disques plus grands dans les sombres, remplis de cercles ou d'une spirale | maille, cercles max, angle, en spirale, rangs décalés, contraste, blanc laissé vide | ensuite |
| **GEN-20** | Gribouillis | trait continu en boucles, plus larges dans les sombres, qui passe par les points du pointillisme | points, taille des boucles, avance par boucle, saut max | ensuite |
| **GEN-21** | Maillage | les points du pointillisme reliés en triangles, ou en cellules | points, cellules, arête max | ensuite |
| **GEN-22** | Relief | lignes horizontales soulevées par les sombres, lignes cachées effacées | espacement, hauteur, douceur, lignes cachées | ensuite |
| **GEN-23** | Traits au plus sombre | des gribouillis partent du plus sombre et vont vers les pixels les plus foncés en les éclaircissant, comme un croquis au crayon ; peu de levées | densité, longueur min et max des traits, essais d'angle, longueur des gribouillis, écart toléré, effacement et rayon, tonalité, directionnalité, courbes, graine | ensuite |
| **GEN-24** | Formes sur points | une forme (cercle, carré, triangle, étoile, croix, ×, spirale, au hasard) sur chaque point du pointillisme, plus grande et plus remplie dans les sombres | points, forme, taille min et max, remplissage, rotation (alignée, au hasard, selon le dégradé), graine | ensuite |
| **GEN-25** | Aplats | la zone du calque (bande de gris ou couleur séparée) remplie d'une couleur unie au feutre ou au surligneur : allers-retours de la largeur de la pointe, qui restent dans la forme, avec très peu de levées ; chaque couleur a son aplat | largeur de la pointe (mm), chevauchement, angle, contour, seuil, taches minimales (mm²) | ensuite |

Précisions sur GEN-12 et GEN-14 à GEN-18 :

- **GEN-12** La couleur d'une zone peut avoir un écart (ΔE CIELAB) : la zone garde alors les points dont la couleur s'en écarte de moins de cet écart, quelles que soient les couleurs des autres couches. Sans écart, chaque point va à la couleur la plus proche parmi celles des couches de l'image et le papier. La pipette prend la couleur de l'image au point cliqué, avec un écart de 20 si la zone n'en a pas. Séparer les couleurs donne à chaque couleur le stylo de la boîte le plus proche, quand il y en a un assez proche ; sinon la couleur garde son encre et attend un stylo.
- **GEN-14** La densité de points suit le noir, élevé à la puissance du contraste ; au-dessus de 1, les points quittent les gris clairs pour les sombres. Les points sont ensuite espacés régulièrement par relaxation (pointillé de Voronoi pondéré) ; la régularité est le nombre de passes, 0 laisse les points tirés au hasard. Aucun point là où le gris est plus clair que le blanc laissé vide. Chaque point est une levée : l'interface le dit, et renvoie vers la ligne unique pour un tracé rapide. Sur chaque point, la marque est un petit cercle ou un tiret d'un seul trait (« Marque »), la taille du point étant le rayon du cercle ou la demi-longueur du tiret. Les tirets suivent les contours de l'image (là où le gris est uni, ils prennent l'angle choisi), sont tous parallèles à cet angle, ou tournés au hasard (« Sens des tirets »). Le cercle reste la marque par défaut.
- **GEN-15** Les points sont placés comme en GEN-14. Le trait les relie de proche en proche, puis se raccourcit en supprimant ses croisements. Le stylo ne se lève qu'au-dessus d'un écart plus long que le saut max (0 : jamais). Sur la gravure 04, l'image entière tient en quelques tracés.
- **GEN-16** Le centre se règle en pourcentage de la largeur et de la hauteur de l'image, et la spirale couvre l'image jusqu'à ses coins. L'onde est perpendiculaire au trait, d'amplitude proportionnelle au noir. Au-delà de la moitié du pas, deux tours voisins peuvent se toucher. La spirale se lève là où le gris est plus clair que le blanc laissé vide (100 : jamais).
- **GEN-17** Les contours suivent le bord de chaque zone à espacement constant, du bord vers l'intérieur. Un nombre de contours max de 0 remplit la zone entièrement ; une valeur N ne trace que les N premiers contours depuis le bord. Les taches isolées sont retirées comme en GEN-6 (NET-1).
- **GEN-18** Le gris est d'abord lissé à l'échelle de l'espacement, pour que les séries ne s'arrêtent pas sur chaque pixel. Avec N séries, la première couvre tout ce qui est plus sombre que le blanc laissé vide, et la k-ième ce qui est plus sombre que (blanc laissé vide) × (N − k + 1) / N. La première série suit l'angle réglé, les suivantes tournent de 90°, puis de 45° et de −45°.
- Comme les autres générateurs, GEN-14 à GEN-18 restent dans la zone du calque (GEN-4) et donnent le même résultat à même entrée et même graine (GEN-2).

### Atelier génératif

- **GNR-1** Un sketch est un fichier Python, sur le modèle de vsketch : une fonction qui dessine sur la feuille et une liste de paramètres déclarés comme pour les générateurs.
- **GNR-2** Les sketches sont rangés dans un dossier du projet. Un fichier modifié est rechargé et recalculé automatiquement.
- **GNR-3** Les paramètres d'un sketch apparaissent comme curseurs, avec un bouton pour tirer une nouvelle graine.
- **GNR-4** Un sketch, comme tout effet, lit l'image de sa couche.
- **GNR-5** Une galerie de départ : champ de flux sur bruit, spirales, grille déformée, cercles concentriques perturbés (plusieurs groupes, en grille ou au hasard, qui se cachent), harmonographe, tuiles de Truchet, et trois shaders : interférences, métaballes, nuages tordus. S'y ajoutent deux mires :
  - une mire de calibration : une ligne par valeur S, une colonne par vitesse ; chaque case est un calque à son S et sa vitesse (carré hachuré, trait, cercle, zigzag) ; les étiquettes sont tracées d'abord ; un cadre de la zone utile avec des croix d'angle est en option ;
  - une mire d'aplats au feutre : des carrés remplis, une colonne par chevauchement, une ligne par angle (0°, 45°, 90°) et une avec contour ; chaque carré est un calque à sa vitesse, les étiquettes sont sur le calque 1.
- **GNR-6** La galerie livrée suit les mises à jour : un nouveau sketch arrive dans le dossier, une copie jamais modifiée prend la nouvelle version ; une copie modifiée ou supprimée n'est pas touchée.
- **GNR-7** L'atelier a un éditeur de code du sketch, à côté du dessin. Une pause dans la frappe enregistre le fichier et recalcule le dessin. Une erreur est signalée sur sa ligne. Un aide-mémoire et la complétion insèrent les fonctions des sketches et l'appel de chaque technique.
- **GNR-8** Un sketch peut être un shader : une fonction donne le gris de chaque point de la feuille, et une technique des tracés (GEN-6 à GEN-25) le dessine comme une image. Un nouveau sketch part d'une feuille vide ou d'un shader.

### Composition de l'atelier

- **CMP-1** Une image ou un sketch reçoit des couches, empilées comme les calques d'un logiciel de dessin, la première de la liste par-dessus. Chaque couche trace un effet : le sketch ouvert, un autre sketch du dossier ou un effet intégré, avec ses réglages, une graine propre ajoutée à celle du sketch, et un calque de sortie. Son mode dit comment elle se combine avec les couches du dessous : tracer ; tracer et cacher le dessous sous sa surface ; masque qui garde le dessous dans sa surface ; masque qui efface le dessous dans sa surface. La surface d'une couche est l'intérieur de ses formes fermées et l'épaisseur de ses traits (un texte : ses traits seuls), élargie ou rétrécie d'un écart. Une couche peut être masquée ou repliée. Ctrl+Z annule.
- **CMP-2** Effets intégrés : forme (cercle, polygone, étoile, cœur, rectangle, goutte), zones d'un gris, trame (lignes, grille, cercles, spirale, rayons, zigzag, vagues, hexagones, damier), spirographe, labyrinthe ; texte en polices d'un seul trait, texte sur un chemin (spirale, cercles, vagues), mosaïque de caractères (pavage carré, en briques, hexagonal ou en cercles ; caractère au hasard, dans l'ordre ou selon le gris ; rotation), art ASCII, portrait typographique ; réaction-diffusion, croissance différentielle, attracteur étrange, ramifications ; empilement de cercles, subdivision ; gris tracé par une technique des tracés. Un effet qui suit un gris lit l'image jointe ou un motif calculé (bruit, nuages, anneaux, dégradés, interférences, métaballes, cellules). S'y ajoutent des grilles (carrés qui se dérèglent vers le bas, arcs tournants, quarts de cercle, cubes et rubans isométriques, maillage qui pulse depuis son centre, surface en vagues, les pleins hachurés) et des tranches : la feuille coupée en cellules, en bandes ou en rayons, chaque tranche tracée par une autre technique des tracés tirée au hasard, sur un stylo tiré au hasard parmi N. La réaction-diffusion peut prendre un autre motif là où le gris suivi est sombre, mêlé au premier dans les gris moyens. Les effets de texte proposent, en plus des polices Hershey (sans accents), des polices SVG d'un seul trait (EMS, licence SIL OFL) qui dessinent les accents du français. Une taille donne la même hauteur de capitales dans toutes les polices ; un caractère absent d'une police est dessiné sans son accent. S'y ajoute une bibliothèque rangée par familles. Chaos : flamme fractale (transformations tirées au hasard, courbure, symétrie), Buddhabrot, bifurcation de la suite logistique ; l'attracteur étrange prend huit familles, dont les icônes symétriques. Fractales : Mandelbrot et Julia (dégradé ou anneaux), fractale de Lyapunov (séquence de A et de B), courbes fractales (Hilbert, Peano, Moore, Gosper, dragon, courbe C de Lévy, flocon et île de Koch, Sierpiński), pavage de Penrose (losanges, ou cerfs-volants et fléchettes). Nature : Physarum, plantes et prairies par réécriture, arbre fractal, phyllotaxie, lignes de crête dont chaque ligne cache celles de derrière (pics, bruit ou gris de l'image), carte topographique (collines ou île). Trajectoires : attracteurs 3D (Lorenz, Rössler, Aizawa, Thomas, Halvorsen, Dadras, Chen, Sprott) vus sous l'angle choisi, double pendule, courbes harmoniques (Lissajous, rose, roue de Farris, harmonographe), billard, nœud torique. Physique : figures de Chladni, lignes de champ et équipotentielles, interférences, moiré. Géométrie : superformule, cellules de Voronoï (plus serrées dans les sombres de l'image), tourbillons, table de multiplication, fils tendus. Un effet qui calcule une densité ou un gris le fait tracer par un rendu au choix ; la flamme, le Buddhabrot et le Physarum ont en plus un seuil qui écarte la poussière de points autour de la figure. Textile : patchwork (pièces arrondies en damier, texture de toile, de rayures ou de contours emboîtés, une fleur à quatre pétales entre elles, quatre calques) et tartan (bandes de fils en diagonale, les mêmes en long et en large, cinq motifs dont un au hasard, jusqu'à trois calques) ; une pièce, une fleur ou une bande est un seul trait. Géométrie : s'y ajoutent la toile de fils (des fils tendus d'un bord à l'autre de la zone sombre de l'image, sans en sortir : éventails, au hasard, d'un bord à l'autre) ; les fils tendus sur image : un fil tendu de clou en clou (cercle, ovale, rectangle ou clous dans l'image), qui choisit chaque fois la corde la plus sombre et dessine ainsi l'image ; et la surface 3D : treize surfaces choisies sur des images (pendentif, tore, sphère, vase, ruban de Möbius, coquillage, bouteille de Klein, nœud, ressort, escalier en hélice, relief, fleur d'Enneper, superforme), chacune avec ses réglages ; rendue en maillage, points, lignes en travers ou en long, diagonales, spirale, tranches, ombré ou contour seul ; étirée, tordue, effilée, courbée ou rugueuse ; en perspective ou non, en une, trois ou quatre vues ou en rotation, l'arrière caché, visible ou d'une autre encre.
- **CMP-3** Modificateurs d'une couche, appliqués dans l'ordre de sa liste : déformation par bruit, tourbillon, ondulation, loupe, enroulement polaire, transformation, répétition, kaléidoscope, symétrie, main levée, pointillés, gras, remplissage des formes fermées (hachures, croisées, contours concentriques, points), cadre. Le remplissage propose aussi l'aplat au feutre (largeur de la pointe, chevauchement, angle, contour) : des allers-retours qui restent dans la forme, en un seul trait par morceau. S'y ajoutent : pavage en miroir (la part du dessin dans un triangle ou un carré reflétée de tuile en tuile sur toute la feuille, plis tracés en option) ; encre négative (les traits épaissis dont seul le bord est tracé, en points d'encre, d'un trait ou en tirets, avec un désordre) ; coordonnées (un repère tous les N mm de tracé, cercle pointé ou croix, et sa position X depuis la gauche, Y depuis le bas de la feuille, écrite à côté) ; suivre une image : les traits de n'importe quel effet montrent l'image de la couche (vagues, relief, traits effacés, tirets) selon ses contrastes. S'y ajoutent aussi : contours en écho (le bord du dessin répété vers l'extérieur ou l'intérieur) ; entrelacs (à chaque croisement un trait passe dessus et l'autre s'interrompt, en trait simple ou en ruban) ; ressort (chaque trait devient des boucles, une vague, un zigzag ou des créneaux qui le suivent) ; estompe (des morceaux de trait effacés, de plus en plus vers un côté, loin ou près du centre) ; dégradé de stylos (les traits de la couche répartis entre plusieurs stylos de la boîte, selon leur place, leur ordre, leur longueur ou au hasard ; il remplace le stylo de la couche).
- **CMP-4** Le code d'un sketch appelle les effets et le texte (`sheet.effect`, `sheet.text`) et déclare sa surface pour les masques (`sheet.set_region`).
- **CMP-5** Une composition au hasard : une à trois couches d'effets intégrés, toutes tracées (le hasard ne choisit jamais Cache, Masque ni Évide), chacune avec zéro à deux modificateurs, leurs réglages tirés autour de leur valeur par défaut sans alourdir le calcul (les réglages qui le rallongent ne montent pas, une case ou un pas ne descend pas) ; le tirage garde le cadrage d'une fractale (centre, zoom, constante de Julia), et ne monte jamais un ordre de récursion ni un nombre de branches. Elle s'ouvre depuis l'accueil (« Au hasard »). Dans tout document, « Relancer » (barre d'outils, touche R) tire à nouveau les couches non verrouillées, chacune à sa place, et laisse les images et les dessins ; sans couche verrouillée, toute la composition est retirée. Relancer les réglages seulement (Maj+R) garde les effets, les modes et les modificateurs, et en tire les réglages et la graine. Une planche montre neuf tirages côte à côte, un clic adopte le tirage. Un sketch sans couches tire une nouvelle graine. Ctrl+Z revient en arrière ; une même graine donne la même composition. Chaque réglage d'un effet, d'une technique ou d'un modificateur a, au survol, un cadenas et un dé. Le dé tire une valeur n'importe où entre son minimum et son maximum. Le dé du bloc (« Tout au hasard » à côté de « Réglages », une icône dans la tête d'une technique ou d'un modificateur) tire tous ses réglages non verrouillés, sauf le cadrage (marge, centre et zoom d'une fractale, gris suivi). Un réglage verrouillé garde son cadenas visible ; « Relancer les réglages » le garde, et « Relancer » garde l'effet d'une couche dont un réglage est verrouillé et en tire les autres réglages. Verrouiller ne recalcule rien ; les cadenas s'enregistrent avec le projet. « Au hasard » et « Relancer » tirent aussi les stylos dans la boîte ; les couches gardées gardent le leur, et « Relancer les réglages » n'en change aucun.
- **CMP-6** Couche Gris tracé : un gris — l'image du document, celle jointe au sketch ou un motif calculé — tracé dans une zone par une ou plusieurs techniques des tracés (GEN-6 à GEN-25), chacune avec tous ses réglages. La zone est une bande de gris (GEN-4) ou une couleur de l'image (GEN-12) ; c'est aussi sa surface pour les modes. Elle prend modificateurs et modes comme toute couche.
- **CMP-7** Un seul type de document, la feuille : chaque couche y a sa source, une image, un effet, un sketch, un SVG, un G-code ou des traits faits à la main, et tout se mélange. Les étapes sont les mêmes pour tous : Couches, Nettoyage, Mise en page, Export. Un fichier déposé sur une feuille ouverte s'y ajoute comme une couche ; depuis l'accueil, il ouvre une nouvelle feuille. Une image ouverte reçoit une couche Gris tracé à 90 % de la plus grande taille qui tient sur la feuille. Chaque image a son traitement (PRE-1 à PRE-6, ENT-5) : les couches qui partagent une image partagent ses réglages, « Régler à part » en donne une copie à une couche. Un projet existant est converti à la lecture, chaque calque devenant une couche Gris tracé en mode Tracer, dans le même ordre et avec son stylo.
- **CMP-8** Chaque couche se place sur la feuille : sa position (décalage horizontal et vertical en mm), sa taille en pourcentage et sa rotation, appliquées après ses modificateurs, se règlent dans son inspecteur, avec un retour à sa place, ou en glissant la couche choisie dans l'aperçu (bouton de la barre d'outils ou Alt + glisser) ; pendant le geste ses traits suivent le pointeur et le reste du dessin s'estompe. Le reste de la composition ne bouge pas ; la surface de la couche la suit, ses caches et masques avec. Déplacer une couche ne recalcule pas son effet. Sa surface et son image la suivent.
- **CMP-9** Fusionner des couches : il n'en reste que les traits, à leur place et sur leurs calques, sans les réglages. « Fusionner avec celle du dessous », « Tout fusionner en une couche de traits » (les couches masquées restent) et « Figer en simples traits » pour une seule couche. Le dessin ne change pas : si l'une des deux couches cache ou masque le dessous, la fusion prend toutes les couches du dessous. Le calcul se fait en taille réelle. La couche obtenue se déplace, se modifie et se retouche comme une autre. Ctrl+Z rend les couches.
- **CMP-10** Retoucher à la main dans l'aperçu (touche G) : la gomme efface ce qu'elle couvre, « Traits » retire en entier chaque trait touché, le lasso vide une zone, le crayon trace dans une couche de dessin. Les trois premiers agissent sur tout ce qui est visible ou sur la couche choisie. Une retouche suit sa couche quand elle bouge et reste quand ses réglages changent ; elle ne change pas sa surface de cache ou de masque. Chaque geste s'annule avec Ctrl+Z, et les retouches d'une couche se retirent dans son inspecteur.
- **CMP-11** Toute couche, effet ou sketch, peut être limitée à une zone d'une image de la feuille (« Limiter à une zone d'une image ») : une bande de gris (GEN-4) et une couleur (GEN-12), réglées et vues comme celles d'une couche Gris tracé. Ses traits ne sont gardés que là, avant ses modificateurs ; la zone est aussi sa surface pour les modes. Hors de l'image, rien n'est gardé. L'image suit la couche quand elle bouge.
- **CMP-12** Motif composé : une tuile faite d'éléments que l'utilisateur ajoute, règle, ordonne et déplace à la souris (bandes, formes, chacun avec son encre, sa place, sa taille, son remplissage et les tuiles où il est), répétée en grille, en briques, en colonnes décalées, en miroir ou en quarts de tour. Un élément peut cacher ceux du dessous. Des motifs de départ (tartan, vichy, patchwork, pois…) sont des listes d'éléments, modifiables comme les autres. « Tout au hasard » tire tout le motif : ses éléments, la taille de sa tuile, sa répétition et sa rotation, sauf les réglages verrouillés. « Élément au hasard » tire tous les réglages de l'élément choisi et laisse les autres. Le hasard ne donne jamais un élément sans remplissage ni contour. L'encre d'un élément est un stylo de la boîte ; « Tout au hasard » et « Élément au hasard » le tirent parmi eux.

## Nettoyage, placement et optimisation

Les petits points sont traités à trois niveaux (taches de l'image, tracés trop courts, segments superposés), et l'utilisateur voit leur nombre avant d'exporter.

### Nettoyage

- **NET-1** Suppression des taches isolées de moins de N px² et bouchage des trous de même taille, calque par calque.
- **NET-2** Suppression des tracés plus courts qu'une longueur minimale en mm, pour tous les générateurs et pour les fichiers importés.
- **NET-3** Lissage des contours et simplification à une tolérance en mm.
- **NET-4** Suppression des segments superposés, par exemple un contour qui repasse sur une hachure.
- **NET-5** Compteur des tracés de moins de 2 mm, en alerte au-delà d'un seuil réglable, et mise en évidence de ces tracés dans l'aperçu.
- **NET-6** Histogramme des longueurs de tracés, avec la longueur minimale placée dessus : on voit combien de tracés chaque réglage supprime.
- **NET-7** Regroupement : relier en un seul trait les petits tracés voisins dont les extrémités sont à moins de X mm, au lieu de les supprimer.
- **NET-8** Objectif de levées : l'utilisateur fixe un nombre maximal de levées de stylo, et l'app propose la longueur minimale et la tolérance de regroupement qui l'atteignent, avec la longueur de trait perdue.

### Placement

- **PLA-1** Taille du dessin en pourcentage de sa propre taille ou par sa largeur en mm, décalage horizontal et vertical, rotation libre, alignement (centré, bords, coins).
- **PLA-2** Déplacement et redimensionnement à la main dans l'aperçu, avec mise à jour des valeurs numériques.
- **PLA-3** Le dessin est ce qui est affiché : rien n'est coupé avant la mise en page ; ajuster à la feuille cadre le contenu (PLA-4) dans les marges, et ce qui en dépasse reste tant qu'il est sur la feuille. Un tracé qui sort de la feuille est coupé à son bord : ce qui dépasse n'est ni affiché sur le dessin ni exporté, et seule la vue « Hors feuille » du nettoyage le montre, avec ce que coupe le cadre. Une note dit combien de tracés ont été coupés au bord de la feuille et propose de ramener le dessin dans la feuille. Le validateur refuse toujours une coordonnée hors feuille (MAC-1).
- **PLA-4** Deux modes de taille : ajuster à la feuille (marges et alignement) ou taille libre ; déplacer le dessin ou saisir une taille ou un décalage passe en taille libre sans le faire bouger. L'ajustement cadre les images et les fichiers ; dès qu'une couche peut tracer partout, la feuille entière. Ajouter ou déplacer une couche quitte l'ajustement sans faire bouger le dessin.

### Optimisation avec vpype

- **OPT-1** Fusion des tracés qui se touchent (tolérance réglable) : bout à bout, et aussi quand le bout de l'un touche le milieu d'un autre. Chaque réseau de tracés qui se touchent est dessiné avec le moins de levées possible sans repasser deux fois sur le même trait, en allant au plus droit à chaque croisement.
- **OPT-2** Ordre des tracés pour réduire les trajets à vide (linesort), avec inversion du sens si besoin, calque par calque.
- **OPT-3** Point de départ des contours fermés choisi au plus près du tracé précédent (reloop).
- **OPT-4** Statistiques par calque et au total : nombre de tracés et de levées, longueur tracée, longueur à vide, durée estimée (vitesses, temporisations du servo, pauses et séchages compris).
- **OPT-5** Les étapes qui ne changent pas ce qui est tracé sur le papier (superpositions, fusion, ordre des tracés) ont chacune un budget de 10 s : au-delà, l'étape est abandonnée, le dessin s'affiche sans elle et un message dit laquelle a été sautée.

## Aperçu et export

L'aperçu montre exactement les tracés qui partiront dans le G-code, dessinés à la largeur et à la couleur réelles des stylos.

### Aperçu

- **APE-1** Rendu sur la feuille, à la largeur et à la couleur de chaque stylo, avec l'image source en transparence réglable.
- **APE-2** Zoom et déplacement de la vue, et une vue à l'échelle 1 où 1 mm à l'écran vaut 1 mm sur le papier, pour juger la densité.
- **APE-3** Couches masquables une par une, trajets à vide affichables.
- **APE-4** Simulation : lecture animée du tracé dans l'ordre réel, avec un curseur de temps et les pauses de changement de stylo.
- **APE-5** Instantané : garder un réglage pour le comparer côte à côte avec le réglage en cours. Les deux côtés montrent la même vue (dessin ou étape), avec le même zoom et le même déplacement, et leurs nombres clés.
- **APE-6** Mise à jour en moins d'une seconde pour les contours et les hachures à 600 px.
- **APE-7** Vue par étape : l'aperçu montre la sortie de chaque étape (image pré-traitée, tracés vectorisés, nettoyage, optimisation) avec ses compteurs. Ce qu'une étape supprime ou fusionne apparaît en couleur.
- **APE-8** Variantes : une grille d'aperçus réduits du même document, un par préréglage ou par valeur d'un paramètre choisi (par exemple le seuil de 30 à 70 %) ; un clic adopte la variante, qui reste ensuite réglable champ par champ. La variante des réglages en cours est signalée ; adopter une variante peut s'annuler, et un préréglage garde la mise en page et un nettoyage déjà réglé. Fermer la grille des variantes, ou en ouvrir une autre, arrête la vignette en cours de calcul.
- **APE-9** Plein écran : l'aperçu occupe tout l'écran, sans barre ni panneaux, avec ses commandes de zoom et de lecture ; la touche F l'ouvre et la referme, Échap le referme.
- **APE-10** Le choix d'un effet range ses cartes par familles ; à partir de cinq familles et de plus de 24 cartes, un index à gauche les liste avec leur nombre d'effets, mène à l'une d'un clic et marque celle qui est sous les yeux.

### Export

- **EXP-1** G-code au profil machine, en un seul fichier avec les pauses de changement de stylo, ou en un fichier par stylo.
- **EXP-2** En-tête de commentaires : nom du projet, date, liste des stylos dans l'ordre, durée estimée.
- **EXP-3** SVG avec un groupe par calque, relisible par vpype et Inkscape.
- **EXP-4** PNG de l'aperçu, pour garder une trace ou partager.
- **EXP-5** Chaque export passe par le validateur de G-code (MAC-1, MAC-2). En cas d'erreur, rien n'est écrit.
- **EXP-6** Avant l'export, une liste de contrôle montre si le dessin tient dans la feuille, le nombre de tracés courts au-delà du seuil d'alerte, le profil machine, le verdict du validateur, les calques masqués dans l'aperçu (ils sont tracés quand même) et si le dessin est vide ; chaque problème a son bouton de correction, et l'export G-code reste désactivé, avec sa raison, tant que le validateur le refuserait. Un dessin vide n'est exporté ni en G-code ni en SVG, et n'entre pas au carnet.

## Projets et préréglages

Un projet se rouvre exactement dans l'état où on l'a laissé, et le carnet garde la trace de ce qui a marché sur le papier.

- **PRJ-1** Un projet réunit tous les réglages et les fichiers de ses couches (images, SVG, G-code, couches fusionnées, code d'un sketch), dans un dossier lisible : un fichier JSON et une copie de chaque fichier, qu'aucun autre fichier du projet ne peut écraser. Un projet d'une version antérieure s'ouvre avec le même dessin à la même place, et garde ses anciens fichiers. Les noms de dossiers et de fichiers tirés d'un nom (projet, entrée du carnet, sketch) tiennent en 60 caractères et ne sont jamais un nom réservé de Windows (`con`, `nul`, `aux`, `prn`, `com1` à `com9`, `lpt1` à `lpt9`) ; un nom de fichier dans n'importe quelle écriture s'exporte sous ce nom.
- **PRJ-2** Préréglages nommés, enregistrés par l'utilisateur à partir de ses propres réglages ; aucun n'est livré avec l'application. Un préréglage garde des couches, avec leurs effets ; il s'applique à toute feuille, sur l'image déjà là, à sa place et à sa taille.
- **PRJ-3** Annuler et rétablir sur tous les réglages, y compris l'ajout ou la suppression d'un calque.
- **PRJ-4** Carnet : chaque export enregistre ses réglages, les stylos, le papier et une note libre sur le rendu obtenu. Une photo du tracé peut y être jointe.
- **PRJ-5** Projets récents listés à l'ouverture, avec une vignette de l'aperçu.
- **PRJ-6** Tout document ouvert devient un projet, enregistré automatiquement à chaque pause dans les réglages, avec l'image jointe d'un sketch ; le dernier projet ouvert se rouvre au lancement. Un écran d'accueil propose de déposer un fichier, de créer un sketch, d'ouvrir la mire de calibration, les projets récents, les dessins programmés, avec leurs vignettes.

## Architecture technique

Tout tourne en local : le navigateur sert d'interface, un serveur Python fait les calculs, et vpype assure l'optimisation et l'écriture du G-code.

Le frontend envoie les réglages ; le backend renvoie des tracés en millimètres et leurs statistiques, que l'aperçu dessine tels quels.

- **ARC-1** API : la liste des générateurs avec leurs paramètres, le calcul (entrée et réglages vers calques et statistiques), l'export (G-code, SVG, PNG), les projets.
- **ARC-2** Cache par étape : un changement de placement ne relance ni le pré-traitement ni les générateurs.
- **ARC-3** Calculs longs en tâche de fond, avec progression et annulation ; un calcul annulé s'arrête en moins d'une seconde, à n'importe quelle étape.
- **ARC-4** Une commande démarre le serveur et ouvre l'interface dans le navigateur.
- **ARC-5** Dépôt organisé en backend/, frontend/, sketches/ et docs/specs/.
- **ARC-6** Environnement : développement et exécution sous WSL (Ubuntu). Le serveur écoute sur localhost et s'ouvre dans le navigateur Windows. Les fichiers Windows sont lus via /mnt/c. vpype est une dépendance Python du backend ; l'app n'appelle aucun outil externe.
- **ARC-7** Un changement de réglage d'une image ou de ses techniques est calculé directement en taille réelle. Quand le dernier tel calcul a pris plus de 2,5 s, un aperçu sur une image réduite (ses réglages en pixels réduits d'autant, même densité en mm, moins de détail, marqué « Aperçu rapide ») vient d'abord, et le calcul en taille réelle suit de lui-même, sans bouton ni touche. Les vignettes des variantes (APE-8) restent des aperçus rapides ; l'export n'utilise jamais l'aperçu.
- **ARC-8** Mémoire bornée : le serveur garde les 4 derniers documents ouverts, et tous leurs résultats intermédiaires ensemble tiennent en 2 Go, les moins récemment utilisés partant d'abord. Un document libéré revient en rouvrant son projet, sans perdre ses réglages. Le même fichier rouvert, un sketch compris, retrouve son document et ce qu'il a déjà calculé.

## Qualité et tests

Le G-code est la seule sortie qui peut abîmer la machine ou le papier, donc il est vérifié par un validateur à chaque export et par des fichiers de référence en intégration continue.

- **TST-1** Validateur de G-code, partagé entre l'export et les tests : coordonnées dans la feuille (MAC-1), alternance M3 / G1 / M5 (MAC-2), aucune commande hors du profil, vitesse présente, fin stylo levé, valeur S entre 0 et le S maximal du profil, vitesse F strictement positive, et tous les nombres écrits sans exposant, que Grbl ne lit pas.
- **TST-2** Tests des générateurs sur des images de synthèse : un carré noir donne un seul contour fermé de périmètre attendu, une image blanche ne donne aucun tracé, un dégradé donne des hachures dont la densité suit le gris.
- **TST-3** Propriétés vérifiées sur toutes les sorties : aucun tracé hors feuille, aucun tracé plus court que la longueur minimale, même résultat à même entrée (GEN-2).
- **TST-4** Fichiers de référence : une image et un préréglage donnent un G-code attendu, comparé à chaque modification.
- **TST-5** Temps de calcul mesuré en test sur des dessins lourds de référence (une composition dense, un nuage d'attracteur) : chacun reste sous une limite de temps, pour qu'un ralentissement ne passe pas inaperçu.
- **TST-6** Interface : tests des réglages générés à partir des paramètres, et un parcours de bout en bout (importer, régler, exporter) avec Playwright.
- **TST-7** Intégration continue GitHub Actions : tests backend, tests frontend, lint et typage.

## Ancienne chaîne (référence)

L'app ne l'exécute plus. Ses réglages servent de point de départ aux étapes intégrées. Commandes utilisées sur la gravure 04 :

```sh
magick 04.jpg -strip -colorspace Gray -resize 300% -threshold 55% -depth 8 -type TrueColor 04.ppm
autotrace -centerline -output-format svg -output-file 04.svg 04.ppm
vpype read 04.svg filter --min-length 0.5mm linemerge --tolerance 0.2mm linesort layout --fit-to-margins 15mm a4 gwrite --profile plotter 04.gcode
```

Profil vpype (`~/.vpype.toml`) :

```toml
[gwrite.plotter]
unit = "mm"
invert_y = true
document_start = "G21\nG90\nM5\nG4 P0.2\n"
layer_start = "(LAYER {layer_index1})\n"
segment_first = "G0 X{x:.3f} Y{y:.3f}\nM3 S1000\nG4 P0.2\n"
segment = "G1 X{x:.3f} Y{y:.3f} F1500\n"
segment_last = "G1 X{x:.3f} Y{y:.3f} F1500\nM5\nG4 P0.2\n"
document_end = "M5\nG4 P0.2\nG0 X0 Y0\n"
```

Valeurs de référence sur la gravure 04 (sortie de cette chaîne) : 1 926 levées de stylo, dont 811 tracés de moins de 2 mm et 441 de moins de 1 mm.

## Feuille de route

Le lot 1 rend visible et nettoyable ce que produit la chaîne actuelle, le lot 2 la remplace par des étapes intégrées, sans outil externe, la matière et les nouvelles techniques viennent ensuite. Chaque ligne ci-dessous correspond à une issue, avec les règles qu'elle couvre.

### Lot 1 : voir et nettoyer

- [x] Socle : backend Python (uv, FastAPI, pytest), frontend Vite, React et TypeScript, CI, CLAUDE.md, structure et lancement (ARC-1, ARC-4 à ARC-6, TST-6, TST-7)
- [x] Import d'un SVG ou d'un G-code, aperçu des tracés et statistiques (ENT-2, ENT-3, APE-1 à APE-3, OPT-4)
- [x] Repérage des petits tracés : compteur, mise en évidence, histogramme des longueurs (NET-5, NET-6)
- [x] Nettoyage interactif avec le compte avant et après : longueur minimale, regroupement, simplification, segments superposés, ordre (NET-2 à NET-4, NET-7, OPT-1 à OPT-3, TST-3)
- [x] Objectif de nombre de levées (NET-8)
- [x] Profil machine, validateur, export G-code et SVG (MAC-1 à MAC-3, TST-1, TST-4, EXP-1, EXP-3, EXP-5)

### Lot 2 : de l'image aux tracés, sans outil externe

- [x] Import d'image et pré-traitement intégrés, pour se passer de magick (ENT-1, PRE-1, PRE-3, PRE-4)
- [x] Contours par seuil intégrés (GEN-1, GEN-2, GEN-6, NET-1, APE-6, TST-2, TST-5)
- [x] Ligne centrale intégrée, pour remplacer autotrace (GEN-10, ARC-3)
- [x] Vue par étape : image pré-traitée, tracés vectorisés, nettoyage, optimisation, et ce que chaque étape ajoute ou retire (APE-7, ARC-2)

### Ensuite : la matière et les techniques

- [ ] Stylos, calques, changement de stylo et séchage (STY-1 à STY-3, CAL-1 à CAL-4, EXP-2)
- [ ] Papier et placement complet (PAP-1, PAP-2, PLA-1 à PLA-3)
- [x] Hachures, courbes de niveau, zones par bande de gris (GEN-3, GEN-4, GEN-7, GEN-8)
- [x] Projets, préréglages, annuler et rétablir (PRJ-1 à PRJ-3, PRJ-5)
- [x] Lignes de flux, ondulations, séparation des couleurs, point de croix (GEN-5, GEN-9, GEN-11 à GEN-13)
- [x] Atelier génératif (ENT-4, GNR-1 à GNR-5)
- [x] Simulation, échelle 1, instantanés, carnet (APE-4, APE-5, PRJ-4, EXP-4)
- [x] Pré-traitement avancé (ENT-5, PRE-2, PRE-5, PRE-6)
- [x] Variantes : plusieurs rendus du même document côte à côte, à partir des préréglages ou d'un paramètre (APE-8)
- [x] Pointillisme, ligne unique, spirale, remplissage concentrique, hachures tonales (GEN-14 à GEN-18, PRJ-2)
- [x] Aperçu en plein écran (APE-9)
- [x] Composition de l'atelier : couches, masques, effets intégrés, texte, modificateurs, exemples (CMP-1 à CMP-4)
- [x] Refonte de l'interface, techniques de texture, aplats et calibration (GEN-19 à GEN-25, MAC-4, CAL-5, GNR-6 à GNR-8, PLA-4, EXP-6, PRJ-6)
- [x] Grilles, tranches, pavage en miroir, encre négative, coordonnées et compositions au hasard (CMP-2, CMP-3, CMP-5)
- [x] Déplacer chaque couche sur la feuille (CMP-8)
- [x] Ne jamais rester bloqué dans un calcul : annulation partout, budget des étapes d'optimisation, cas lourds en test (ARC-3, OPT-5, TST-5)

## Questions ouvertes

- [ ] Lancement : une page dans le navigateur ouverte par une commande suffit-elle, ou faut-il une fenêtre d'application (pywebview ou Tauri) ?
- [ ] Position de changement de stylo : l'origine X0 Y0, ou une position de parking plus accessible ?
- [ ] La pause M0 interrompt-elle bien le flux dans UGS sur cette machine ? À vérifier avec un petit fichier avant d'en faire le fonctionnement par défaut.
- [ ] Valeur S par stylo : utile une fois la bague de butée en place, ou une seule valeur suffit-elle ?
- [ ] Formats de papier réellement utilisés, pour fixer la liste de PAP-1.
- [ ] L'Atelier de tracé publié sert-il de référence pour l'interface et les résultats des premiers générateurs ?
