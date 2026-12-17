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
- **PRJ-1** (changed) Un projet réunit l'entrée (image, SVG, G-code ou sketch) et tous les
  réglages, dans un dossier lisible : un fichier JSON, qui garde le nom de l'entrée, et une copie
  de l'entrée sous un nom fixe, qu'aucun autre fichier du projet ne peut écraser. Les noms de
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
