# Validation sur le poste cible

Essais locaux du 10 décembre 2026. Windows 11, Ryzen 5 5600 (6 cœurs, 12 threads), RTX 4060 (8 Gio), pilote 610.88, Python 3.12.10, Java 21 et GCC/OpenMP. Le test Chromium utilise un profil temporaire distinct.

## Recherche et mesures

La recherche CLI bornée sur la seed 42, dans un rayon de 6 000 blocs, a persisté 4 candidats et 144 tuiles dans SQLite. Répartition des 129 681 échantillons : 6 902 au pas 128, 59 149 au pas 32 et 63 630 au pas 8. Le premier candidat regroupe 8 266 points de désert, soit **529 024 blocs² estimés**. Son raffinement atteint un bord de tuile non explorée. Son emprise échantillonnée va de (2816, 1792) à (3640, 2808).

Deux recherches indépendantes sur la seed 42 ont ensuite couvert la grille grossière du cercle de **rayon 100 000** autour du spawn estimé. Chaque résultat ci-dessous correspond à un seul passage avec le calcul sur GPU, 4 threads CPU, 64 tuiles par passe fine, 32 × 32 points par tuile. Le débit inclut la planification, SQLite, les deux raffinements et la fusion des composantes. La première ligne inclut aussi la compilation du noyau GPU et son auto-test (0,25 s, une fois par processus).

| Pas successifs | Points interrogés | Durée de bout en bout | Débit global | RAM processus à la fin |
|---|---:|---:|---:|---:|
| 256 → 32 → 8 | 610 467 | 0,40 s | 1 507 887 / s | 150,3 Mio |
| 128 → 32 → 8 | 2 048 567 | 0,38 s | 5 347 775 / s | 150,2 Mio |

Mesures refaites le 12 décembre 2026 avec le moteur v5 sur une RTX 4060. Le pilote OpenCL ajoute environ 100 Mio de RAM au processus. Sur CPU seul, le moteur v4 mettait 1,04 s et 2,71 s pour 52 Mio. Le 10 décembre, le moteur v2 mettait 2,78 s et 8,09 s ; le moteur v3, mesuré juste avant sur la même machine, 1,35 s et 3,58 s. Le moteur v3 doit son gain à SQLite en mode `synchronous=NORMAL`, à la répartition dynamique des lignes entre threads et à la compilation `-march=native`. Le moteur v4 évite la recherche dans l’arbre des biomes quand un biome voisin déjà trouvé est strictement plus proche des paramètres climatiques que toutes les feuilles du biome visé : le résultat ne peut alors pas être ce biome. En surface, il réutilise aussi le bruit de la colonne qui a servi à estimer la hauteur. Sur 7 636 288 points tirés au hasard (53 biomes de l’Overworld, surface et altitudes fixes, pas de 1 à 512 blocs), les masques du v4 sont identiques au bit près à ceux du v3.

Sur une recherche complète aux réglages par défaut (graines aléatoires, rayon 100 000, pas 256 → 32 → 8 → 4), l’ancienne version traitait 47,6 seeds par minute avec 6 threads. La nouvelle en traite 81 en scannant 2 seeds en parallèle avec 6 threads chacune, avec les mêmes zones trouvées. Le réglage **Seeds en parallèle** vaut 2 par défaut quand le processeur a au moins deux fois plus de threads logiques que le réglage **Threads CPU**.

Le moteur v5 calcule aussi le biome de l’Overworld sur GPU. `engine/gpu.cl` reprend ligne à ligne le calcul de Cubiomes (bruit de Perlin, spline de relief, zoom de Voronoï et recherche dans l’arbre des biomes) avec les mêmes types, le même ordre d’opérations et sans multiplication-addition fusionnée. Le pilote graphique le compile via OpenCL, sans kit de développement. Sur 6 107 072 points tirés au hasard dans les 53 biomes de l’Overworld, le GPU donne les mêmes masques que le CPU. Sur des recherches complètes de 8 biomes (surface, grottes, Nether et End) et 3 graines aléatoires, toutes les tuiles et tous les résultats sont identiques. Par lots de 256 tuiles, la RTX 4060 traite 7 à 11 millions de points par seconde, contre environ 1 million pour les 6 threads du CPU. Une recherche complète aux réglages par défaut passe de 91 seeds par minute sur CPU à 330–400 sur GPU. Au démarrage, BiomeHunter compare le GPU au CPU sur quelques tuiles et reste sur CPU au moindre écart. Le Nether et l’End restent calculés sur CPU.

Pour le compactage de 1 024 points, les médianes de 31 exécutions ont donné 2,2 µs sur CPU et respectivement 28,6 et 28,4 µs sur GPU, transferts inclus, lors des essais du 10 décembre. Le compactage reste donc sur CPU. Les chiffres dépendent du pilote, des tâches en arrière-plan et du nombre de points dans les tuiles. Ce benchmark mesure la RAM résidente après le calcul. Les valeurs brutes incluent aussi le temps CPU et le travail des tuiles par passe. [Résultats JSON](benchmark.json)

## Monde réel

Le SHA‑1 du JAR officiel local correspond à **59353fb40c36d304f2035d51e7d6e6baa98dc05c** (51 627 615 octets). Le serveur a démarré avec le générateur par défaut, puis sauvegardé les chunks et quitté proprement. Les régions et les mondes générés sont exclus de Git.

| Essai | Résultat vanilla |
|---|---|
| Seed 42, point (3168, 2592), côté 17 | 289 réponses directes confirmant le désert. Hauteurs de surface de Y=58 à Y=65. Spawn réel (−32, 81, 0), spawn Cubiomes estimé (−24, 8) en X/Z. La composante continue hors du carré. |
| Seed 42, point (3532, 2592), côté 25 | 625 classifications concordantes entre Anvil et vanilla. 214 colonnes de désert et 411 de rivière, surface à Y=62. Le point central est une rivière et a été rejeté. |
| Seed 55, cercle de rayon 5 autour du spawn réel (16, 73, 16), côté 15 | 225 requêtes de contrôle. **81 blocs² exacts** à l’intérieur du cercle, composante coupée par sa limite. Il s’agit d’un test de frontière sur une toute petite fenêtre. |

Sur le premier essai, la génération et le premier arrêt ont pris 18,15 s. Le décodage a pris 0,022 s, la deuxième session de requêtes directes et sa fermeture 9,79 s, et la création de l’export 0,16 s. Le ZIP a été extrait dans une nouvelle instance puis **rechargé avec le serveur vanilla 1.21.1**. Le serveur a de nouveau confirmé le biome de désert au point (3168, 63, 2592). La commande de visite est `/tp @s 3168 65 2592`. Le chargement sur le client graphique reste un contrôle manuel.

## Contrôles sur plusieurs biomes du 12 décembre 2026

Le moteur a résolu et échantillonné les 63 identifiants naturels distincts. Sur la seed 42, six carrés de 9 × 9 ont ensuite été contrôlés avec le serveur officiel Java 1.21.1 dans un rayon de 6 000 blocs. Les **486 décisions** lues dans les sauvegardes Anvil concordent avec les réponses directes du serveur.

| Biome recherché | X / Z | Mesure | Verdict du serveur au centre |
|---|---|---|---|
| Forêt | 64 / −2048 | Surface | Confirmé |
| Rivière | 3532 / 2592 | Surface | Confirmé, au point rejeté pour le désert lors du premier test |
| Cavernes luxuriantes | 1120 / −2048 | Y=0 | Confirmé |
| Forêt carmin | −1216 / −2048 | Y=64 | Confirmé |
| Hautes terres de l'End | −1624 / −2060 | Y=64 | Confirmé |
| Hautes terres de l'End | −1632 / −2048 | Y=64 | Rejeté, le point appartient aux terres moyennes |

Le dernier carré traverse une frontière. Il a servi à corriger le choix de la cellule de biome dans l'End. Après correction, le moteur reproduit les 81 classifications de ce carré. Aucun de ces six essais ne ferme tout le contour de la zone. Les [références](../tests/fixtures/vanilla.json) gardent des échantillons et une empreinte de chaque carré complet.

## Reproduire

- `python -m unittest discover -s tests -v` couvre les 64 bits, les indices négatifs, les migrations, le verrou interprocessus, le masque compact, les jointures de tuiles, les trous, les diagonales, la fermeture de frontière, les comparaisons à un parcours de référence, l’arrêt/reprise, les requêtes HTTP et la parité CUDA lorsque le pilote est disponible.
- `node scripts/browser-smoke.mjs` enchaîne connexion SSE, soumission d’une recherche manuelle, chargement des tuiles, classement, sélection et affichage mobile à 375 px.
- `python -m scripts.bench --radius 100000` répète les deux mesures sur une base temporaire.
- `python hunt.py --db data/essai.sqlite scan --config config/smoke.json`, puis `python hunt.py --db data/essai.sqlite verify 1 --accept-eula` après acceptation du CLUF, régénèrent le premier résultat et son export dans une base neuve. Pour rejouer les neuf essais et comparer les références enregistrées, utiliser `python -m scripts.check_vanilla --accept-eula`.

Les recherches sont heuristiques. Aucune mesure de ces essais ne détermine la plus grande zone du jeu pour un biome donné.
