# Spec proposals

Rules already built but not yet approved, worded for `docs/specs/spec.md`. Each one waits for
the user's decision; once written in the spec (or refused), its entry here is deleted.

## Export and files (#41)

- **EXP-6** (changed) Avant l'export, une liste de contrôle montre si le dessin tient dans la
  feuille, le nombre de tracés courts au-delà du seuil d'alerte, le profil machine, le verdict du
  validateur, les calques masqués dans l'aperçu (ils sont tracés quand même) et si le dessin est
  vide ; chaque problème a son bouton de correction, et l'export G-code reste désactivé, avec sa
  raison, tant que le validateur le refuserait. Un dessin vide n'est exporté ni en G-code ni en
  SVG, et n'entre pas au carnet.
- **PRJ-1** (changed) Un projet réunit tous les réglages et les fichiers de ses couches (images,
  SVG, G-code, couches fusionnées, code d'un sketch), dans un dossier lisible : un fichier JSON et
  une copie de chaque fichier, qu'aucun autre fichier du projet ne peut écraser. Un projet d'une
  version antérieure s'ouvre avec le même dessin à la même place, et garde ses anciens fichiers. Les noms de
  dossiers et de fichiers tirés d'un nom (projet, entrée du carnet, sketch) tiennent en
  60 caractères et ne sont jamais un nom réservé de Windows (`con`, `nul`, `aux`, `prn`, `com1` à
  `com9`, `lpt1` à `lpt9`) ; un nom de fichier dans n'importe quelle écriture s'exporte sous ce
  nom.
- **TST-1** (addition) ... vitesse F strictement positive, et tous les nombres écrits sans
  exposant, que Grbl ne lit pas.

## Memory and cancellation (#43)

- **ENT-1** (addition) ... Une image plus grande que 4000 px sur son grand côté est ramenée à
  4000 px à l'import, deux fois la plus grande résolution de travail (PRE-4) ; le projet garde
  le fichier tel qu'il a été donné.
- **ARC-8** (new) Mémoire bornée : le serveur garde les 4 derniers documents ouverts, et tous
  leurs résultats intermédiaires ensemble tiennent en 2 Go, les moins récemment utilisés partant
  d'abord. Un document libéré revient en rouvrant son projet, sans perdre ses réglages. Le même
  fichier rouvert, un sketch compris, retrouve son document et ce qu'il a déjà calculé.

## Inputs (#44)

- **ENT-3** (changed) Import d'un G-code : les G1, et les arcs G2 et G3 (centre par I et J ou
  rayon R, cercle complet compris) suivis sur leur cercle à 0,01 mm près, tracés entre un M3 et
  un M5 (ou sous un Z de travail) deviennent des polylignes, les G0 sont ignorés. Un mot compte
  où qu'il soit sur sa ligne, jamais dans un commentaire ; les pouces (G20) et le mode relatif
  (G91) sont suivis. Le fichier peut ensuite être nettoyé, réordonné, replacé et réexporté avec
  le profil machine.

## One sheet, merging, retouching (feat/unified-flow)

- **Scope** (changed) Hors périmètre : le pilotage de la machine, ~~l'édition vectorielle à la
  main,~~ les comptes et le stockage en ligne. The eraser and the pencil (CMP-10) are editing by
  hand; editing the points of a line stays out.
- **CMP-7** (changed, replaces the two flows) Un seul type de document, la feuille : chaque couche
  y a sa source, une image, un effet, un sketch, un SVG, un G-code ou des traits faits à la main,
  et tout se mélange. Les étapes sont les mêmes pour tous : Couches, Nettoyage, Mise en page,
  Export. Un fichier déposé sur une feuille ouverte s'y ajoute comme une couche ; depuis
  l'accueil, il ouvre une nouvelle feuille. Une image ouverte reçoit une couche Gris tracé à 90 %
  de la plus grande taille qui tient sur la feuille. Chaque image a son traitement (PRE-1 à PRE-6,
  ENT-5) : les couches qui partagent une image partagent ses réglages, « Régler à part » en donne
  une copie à une couche. Un projet existant est converti à la lecture.
- **CMP-8** (changed) ... sa position, sa taille en pourcentage et sa rotation, appliquées après
  ses modificateurs ; sa surface et son image la suivent.
- **CMP-9** (new) Fusionner des couches : il n'en reste que les traits, à leur place et sur leurs
  calques, sans les réglages. « Fusionner avec celle du dessous », « Tout fusionner » (les couches
  masquées restent) et « Figer en simples traits » pour une seule couche. Le dessin ne change
  pas : si l'une des deux couches cache ou masque le dessous, la fusion prend toutes les couches
  du dessous. Le calcul se fait en taille réelle. La couche obtenue se déplace, se modifie et se
  retouche comme une autre. Ctrl+Z rend les couches.
- **CMP-10** (new) Retoucher à la main dans l'aperçu (touche G) : la gomme efface ce qu'elle
  couvre, « Traits » retire en entier chaque trait touché, le lasso vide une zone, le crayon trace
  dans une couche de dessin. Les trois premiers agissent sur tout ce qui est visible ou sur la
  couche choisie. Une retouche suit sa couche quand elle bouge et reste quand ses réglages
  changent ; elle ne change pas sa surface de cache ou de masque. Chaque geste s'annule avec
  Ctrl+Z, et les retouches d'une couche se retirent dans son inspecteur.
- **CMP-4, ENT-4** (changed) Une feuille vide remplace le sketch de composition vide. Un exemple
  prend la place des effets de la feuille ; les images et les dessins restent.
- **CMP-5** (addition) « Relancer » marche dans tout document : le hasard laisse les couches
  verrouillées, les images et les dessins.
- **GNR-4** (changed) Un sketch, comme tout effet, lit l'image de sa couche.
- **PLA-4** (addition) L'ajustement cadre les images et les fichiers ; dès qu'une couche
  peut tracer partout, la feuille entière. Ajouter ou déplacer une couche quitte l'ajustement sans
  faire bouger le dessin.
- **PRJ-2** (changed) Un préréglage garde des couches, avec leurs effets ; il s'applique à toute
  feuille, sur l'image déjà là, à sa place et à sa taille.

## Tonal control and the full-size computation (feat/unified-flow)

- **GEN-4** (added) ... Les gris se choisissent sur l'histogramme de l'image telle que la couche
  la voit (son contraste et son inversion compris), dessiné sous le réglage ; la part de l'image
  gardée est affichée. « Voir la zone », éteint tant qu'on ne l'allume pas, assombrit dans l'aperçu ce que la zone laisse. Une
  pipette prend la bande sur l'image : un clic garde les gris à 10 % de part et d'autre de celui
  du point cliqué.
- **GEN-4** (changed) La bande comprend sa borne claire et pas sa borne sombre, sauf 100 % : de 0 % elle
  garde le noir pur, jusqu'à 100 % le blanc pur, et deux bandes qui se touchent ne partagent aucun
  point.
- **GEN-12** (added) La couleur d'une zone peut avoir un écart (ΔE CIELAB) : la zone garde alors
  les points dont la couleur s'en écarte de moins de cet écart, quelles que soient les couleurs
  des autres couches. Sans écart, chaque point va à la couleur la plus proche parmi celles des
  couches de l'image et le papier, comme avant. La pipette prend la couleur de l'image au point
  cliqué, avec un écart de 20.
- **CMP-11** (new) Toute couche, effet ou sketch, peut être limitée à une zone d'une image de la
  feuille (« Limiter à une zone d'une image ») : une bande de gris (GEN-4) et une couleur
  (GEN-12), réglées et vues comme celles d'une couche Gris tracé. Ses traits ne sont gardés que
  là, avant ses modificateurs ; la zone est aussi sa surface pour les modes. Hors de l'image, rien
  n'est gardé. L'image suit la couche quand elle bouge.
- **ARC-7** (changed) Un changement de réglage d'une image ou de ses techniques est calculé
  directement en taille réelle. Quand le dernier tel calcul a pris plus de 2,5 s, un aperçu sur une
  image réduite (mêmes règles qu'avant : réglages en pixels réduits d'autant, marqué « Aperçu
  rapide ») vient d'abord, et le calcul en taille réelle suit de lui-même, sans bouton ni touche.
  Les vignettes des variantes (APE-8) restent des aperçus rapides ; l'export n'utilise jamais
  l'aperçu.

## The pen box (feat/unified-flow)

- **STY-1** (built in part) La boîte de stylos est enregistrée pour tous les projets : nom,
  couleur, largeur de trait en mm. Elle se modifie depuis le choix du stylo de n'importe quelle
  couche (« Gérer ma boîte de stylos… ») ; une boîte neuve a quatre stylos (noir 0,5, noir fin
  0,1, rouge 0,5, bleu 0,5). Un projet garde une copie des stylos qu'il utilise : il se rouvre
  pareil si un stylo est retiré de la boîte, et suit la boîte quand un stylo y est modifié. Type,
  valeur S, vitesse et séchage restent à faire.
- **STY-2** (changed) Chaque couche prend un stylo de la boîte, d'un clic sur sa pastille dans la
  liste des couches ou dans ses réglages ; une couche nouvelle prend celui de la couche
  sélectionnée. Les couches du même stylo sont tracées ensemble, un changement de stylo entre
  deux stylos : la notion de calque disparaît de l'interface. Une couche dont l'effet donne ses
  propres calques peut les garder (« Stylos de l'effet »). La liste « Stylos » de la feuille
  change le stylo de toutes les couches qui l'utilisent. L'export nomme chaque calque du nom de
  son stylo (SVG, fichiers séparés par calque). Une feuille trace avec 24 stylos au plus.
- **GEN-12** (changed) Séparer les couleurs donne à chaque couleur le stylo de la boîte le plus
  proche, quand il y en a un assez proche ; sinon la couleur garde son encre et attend un stylo.

## Stippling with dashes (feat/unified-flow)

- **GEN-14** (changed) Sur chaque point, la marque est un petit cercle ou un tiret d'un seul
  trait (« Marque »), la taille du point étant le rayon du cercle ou la demi-longueur du tiret.
  Les tirets suivent les contours de l'image (là où le gris est uni, ils prennent l'angle
  choisi), sont tous parallèles à cet angle, ou tournés au hasard (« Sens des tirets »). Le
  cercle reste la marque par défaut.

## The library of effects (feat/unified-flow)

- **CMP-2** (addition) S'y ajoute une bibliothèque rangée par familles. Chaos : flamme fractale
  (transformations tirées au hasard, courbure, symétrie), Buddhabrot, bifurcation de la suite
  logistique ; l'attracteur étrange prend huit familles, dont les icônes symétriques. Fractales :
  Mandelbrot et Julia (dégradé ou anneaux), fractale de Lyapunov (séquence de A et de B), courbes
  fractales (Hilbert, Peano, Moore, Gosper, dragon, courbe C de Lévy, flocon et île de Koch,
  Sierpiński), pavage de Penrose (losanges, ou cerfs-volants et fléchettes). Nature : Physarum,
  plantes et prairies par réécriture, arbre fractal, phyllotaxie, lignes de crête dont chaque
  ligne cache celles de derrière (pics, bruit ou gris de l'image), carte topographique (collines
  ou île). Trajectoires : attracteurs 3D (Lorenz, Rössler, Aizawa, Thomas, Halvorsen, Dadras,
  Chen, Sprott) vus sous l'angle choisi, double pendule, courbes harmoniques (Lissajous, rose,
  roue de Farris, harmonographe), billard, nœud torique. Physique : figures de Chladni, lignes de
  champ et équipotentielles, interférences, moiré. Géométrie : superformule, cellules de Voronoï
  (plus serrées dans les sombres de l'image), tourbillons, table de multiplication, fils tendus.
  Un effet qui calcule une densité ou un gris le fait tracer par un rendu au choix, avec un seuil
  qui écarte la poussière de points autour de la figure.
- **CMP-5** (addition) ... Le tirage garde le cadrage d'une fractale (centre, zoom, constante de
  Julia), et ne monte jamais un ordre de récursion ni un nombre de branches.
- **APE-10** Le choix d'un effet range ses cartes par familles ; à partir de cinq familles, un
  index à gauche les liste avec leur nombre d'effets, mène à l'une d'un clic et marque celle qui
  est sous les yeux.

## Chance setting by setting

- **CMP-5** (changed) Une composition au hasard : une à trois couches d'effets intégrés, toutes
  tracées (le hasard ne choisit jamais Cache, Masque ni Évide), … (le reste sans changement).
- **CMP-5** (addition) Chaque réglage d'un effet, d'une technique ou d'un modificateur a, au survol,
  un cadenas et un dé. Le dé tire une valeur n'importe où entre son minimum et son maximum. Le dé
  du bloc (à côté de « Réglages », dans la tête d'une technique ou d'un modificateur) tire tous
  ses réglages non verrouillés, sauf le cadrage (marge, centre et zoom d'une fractale, gris
  suivi). Un réglage verrouillé garde son cadenas visible ; « Relancer les réglages » le garde,
  et « Relancer » garde l'effet d'une couche dont un réglage est verrouillé et en tire les autres
  réglages. Verrouiller ne recalcule rien ; les cadenas s'enregistrent avec le projet.
