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

## Règles communes des générateurs

- **GEN-1**, ajout en fin de règle : « Un paramètre entier peut nommer ses valeurs : l'interface montre alors une liste de choix. »
- **GEN-5**, ajout : « Un sketch en cours de dessin s'arrête aussi à l'annulation, même au milieu d'une boucle de son propre code. Le chargement d'un sketch est limité à 10 s et son dessin à 120 s, pour qu'une boucle sans fin ne bloque pas l'application. »

## Atelier génératif

- **GNR-5**, nouvelle rédaction : « Une galerie de départ : champ de flux sur bruit, spirales, grille déformée, cercles concentriques perturbés (plusieurs groupes, en grille ou au hasard, qui se cachent), harmonographe, tuiles de Truchet, et trois shaders : interférences, métaballes, nuages tordus. »
- **GNR-6** La galerie livrée suit les mises à jour : un nouveau sketch arrive dans le dossier, une copie jamais modifiée prend la nouvelle version ; une copie modifiée ou supprimée n'est pas touchée.
- **GNR-7** L'atelier a un éditeur de code du sketch, à côté du dessin. Une pause dans la frappe enregistre le fichier et recalcule le dessin. Une erreur est signalée sur sa ligne. Un aide-mémoire et la complétion insèrent les fonctions des sketches et l'appel de chaque technique.
- **GNR-8** Un sketch peut être un shader : une fonction donne le gris de chaque point de la feuille, et une technique des tracés (GEN-6 à GEN-22) le dessine comme une image. Un nouveau sketch part d'une feuille vide ou d'un shader.

### Composition (built on `feat/composition`)

- **CMP-1** Un sketch peut recevoir des couches, empilées comme les calques d'un logiciel de dessin, la première de la liste par-dessus. Chaque couche trace un effet : le sketch ouvert, un autre sketch du dossier ou un effet intégré, avec ses réglages, une graine propre ajoutée à celle du sketch, et un calque de sortie. Son mode dit comment elle se combine avec les couches du dessous : tracer ; tracer et cacher le dessous sous sa surface ; masque qui garde le dessous dans sa surface ; masque qui efface le dessous dans sa surface. La surface d'une couche est l'intérieur de ses formes fermées et l'épaisseur de ses traits (un texte : ses traits seuls), élargie ou rétrécie d'un écart. Une couche peut être masquée ou repliée. Ctrl+Z annule.
- **CMP-2** Effets intégrés : forme (cercle, polygone, étoile, cœur, rectangle, goutte), zones d'un gris, trame (lignes, grille, cercles, spirale, rayons, zigzag, vagues, hexagones, damier), spirographe, labyrinthe ; texte en polices d'un seul trait, texte sur un chemin (spirale, cercles, vagues), mosaïque de caractères (pavage carré, en briques, hexagonal ou en cercles ; caractère au hasard, dans l'ordre ou selon le gris ; rotation), art ASCII, portrait typographique ; réaction-diffusion, croissance différentielle, attracteur étrange, ramifications ; empilement de cercles, subdivision ; gris tracé par une technique des tracés. Un effet qui suit un gris lit l'image jointe ou un motif calculé (bruit, nuages, anneaux, dégradés, interférences, métaballes, cellules).
- **CMP-3** Modificateurs d'une couche, appliqués dans l'ordre de sa liste : déformation par bruit, tourbillon, ondulation, loupe, enroulement polaire, transformation, répétition, kaléidoscope, symétrie, main levée, pointillés, gras, remplissage des formes fermées (hachures, croisées, contours concentriques, points), cadre.
- **CMP-4** Des exemples de compositions se chargent en un clic. Un nouveau sketch peut partir d'une composition vide. Le code d'un sketch appelle aussi les effets et le texte (`sheet.effect`, `sheet.text`) et déclare sa surface pour les masques (`sheet.set_region`).
- **GEN-1**, ajout : « Un paramètre peut être un texte. »

## Projets et préréglages

- **PRJ-2**, ajout à la liste des préréglages fournis : « trame de cercles, gribouillis, maillage, relief ».

## Feuille de route (section « Ensuite »)

- [ ] Trame de cercles, gribouillis, maillage, relief ; harmonographe, Truchet, cercles multiples (GEN-19 à GEN-22, GNR-5, GNR-6)
- [ ] Éditeur de code et shaders dans l'atelier, arrêt des sketches qui bouclent (GNR-7, GNR-8, GEN-1, GEN-5)
- [ ] Composition de l'atelier : couches, masques, effets intégrés, texte, modificateurs, exemples (CMP-1 à CMP-4)
