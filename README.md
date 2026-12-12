# BiomeHunter

BiomeHunter cherche les plus grandes zones contiguës du biome de ton choix dans Minecraft **Java 1.21.1**. Il compare les seeds dans un rayon allant jusqu'à **100 000 blocs**. La carte et le classement distinguent les estimations des surfaces entièrement vérifiées par le serveur vanilla.

## Choisir un biome

1. Clique sur **Démarrer une recherche**. Dans **Biome recherché**, tape un nom français ou un identifiant Minecraft, puis sélectionne le biome. Par exemple, `foret carmin`, `crimson_forest` et `minecraft:crimson_forest` conduisent au même choix.
2. Garde la hauteur proposée ou saisis une altitude **Y** pour mesurer une coupe horizontale. Clique sur **Essai borné · seed 42** pour un test rapide ou garde les paramètres de recherche continue, puis clique sur **Démarrer**.
3. Dans **Classement**, utilise le menu des biomes et altitudes pour retrouver les résultats. La carte, la commande de visite et les exports suivent la sélection. Les anciennes recherches sont conservées sous **Désert · Overworld · surface**.

| Groupe | Biomes | Mesure proposée | Centre du cercle en X/Z |
|---|---:|---|---|
| Overworld | 50 | Surface si Y est vide | Spawn du monde |
| Grottes | 3 | Y=0, ou Y=−40 pour les Abîmes | Spawn du monde |
| Nether | 5 | Y=64 | Coordonnées du spawn divisées par 8 et arrondies vers le bas |
| End | 5 | Y=64 | Entrée de l'End en (100, 0) |

Les **63 biomes naturels** du générateur par défaut sont disponibles. Le biome technique `minecraft:the_void` et les biomes ajoutés par des mods sont exclus. Le rayon est exprimé en blocs de la dimension choisie. À Y fixe, la mesure porte sur le biome de chaque position X/Z, y compris dans l'air ou au-dessus du vide. Elle ne mesure ni le volume des grottes ni la surface praticable des îles de l'End.

## Démarrer sur Windows

Prérequis : Python **3.11+** avec la commande Python dans le PATH, GCC avec OpenMP et, pour vérifier les mondes, **Java 21**. Le moteur fonctionne sans compte Minecraft et sans carte NVIDIA. Pour installer GCC avec MSYS2, ouvrir le terminal UCRT64 et exécuter :

~~~sh
pacman -S --needed mingw-w64-ucrt-x86_64-gcc
~~~

Dans le dossier du projet, depuis PowerShell :

~~~powershell
.\setup.cmd
.\start.cmd
~~~

Ouvrir **http://127.0.0.1:8765** et choisir un biome. Lors d'une mise à jour, `start.cmd` recompile le moteur si la nouvelle DLL manque. La compilation initiale récupère les sources Cubiomes épinglées depuis GitHub et valide leurs identifiants Git. Les entrées du moteur de recherche, les cartes et les classements restent sur la machine.

Pour obtenir un seul fichier à lancer d’un double-clic, construire `BiomeHunter.exe` après `setup.cmd` :

~~~powershell
python -m pip install pyinstaller
python -m scripts.package
~~~

Le fichier `dist\BiomeHunter.exe` (environ 11 Mio) contient Python, le moteur et le tableau de bord. Il fonctionne sans Python ni GCC sur un autre PC Windows 64 bits. Un double-clic démarre le serveur et ouvre le navigateur. Si BiomeHunter tourne déjà, il ouvre simplement la page. La base, les mondes vérifiés et les téléchargements Mojang sont rangés à côté du fichier : copier l’exe dans ce dossier reprend les recherches existantes. La vérification vanilla demande toujours Java 21.

Sous Linux avec GCC/OpenMP, exécuter les deux commandes suivantes. Sous macOS, sélectionner un GCC récent avec OpenMP via la variable d’environnement CC. La validation matérielle publiée a été exécutée sous Windows.

~~~sh
python3 scripts/build.py
python3 hunt.py serve
~~~

Pour une compilation hors ligne, fournir `python scripts/build.py --source CHEMIN_CUBIOMES` avec le checkout exact de [Cubiomes](https://github.com/Cubitect/cubiomes/tree/e61f90580cbdd883214a8054670dacae655e59c0). Le moteur vérifie chaque fichier contre [la liste épinglée](engine/upstream.json).

## Lancer et retrouver un essai

~~~powershell
python hunt.py biomes
python hunt.py --db data/essai.sqlite scan --config config/smoke.json --biome cherry_grove
python hunt.py --db data/essai.sqlite scan --config config/smoke.json --biome deep_dark --y -40
python hunt.py --db data/essai.sqlite serve
~~~

La première commande liste les identifiants. Les deux recherches suivantes utilisent la même base et disposent chacune de leur classement. On peut aussi définir les champs `"biome": "minecraft:forest"` et `"y": null` dans le fichier JSON. Sans biome explicite, le moteur recherche le désert. L'option `--biome` rétablit la hauteur par défaut du biome, sauf si `--y` est précisé.

Fermer l’interface avec Ctrl+C avant d’utiliser une commande sur la même base. Le serveur local n’exécute qu’une recherche à la fois. Après une fermeture imprévue, **Reprendre** repart de la dernière tuile validée. **Arrêter** termine la session et permet de créer une autre configuration. Le mode « plage consécutive » accepte une seed de départ et un nombre de seeds. En mode aléatoire, la seed maîtresse et l’index définissent une permutation reproductible des entiers sur 64 bits.

## Vérifier et ouvrir un monde

1. Sélectionner une seed dans le classement, puis **Vérifier et exporter le monde**. Lire et accepter le [CLUF Minecraft](https://www.minecraft.net/eula) dans la boîte de dialogue.
2. Le serveur 1.21.1 démarre sur la boucle locale avec un port éphémère. Le journal enregistre des réponses directes aux deux variantes de la commande de biome. Le ZIP et les preuves deviennent disponibles après l’arrêt propre du serveur.
3. Décompresser le dossier **BiomeHunter** du ZIP dans le dossier `saves` d’un profil Java 1.21.1 vanilla, sous un nom libre. Ouvrir le monde avec les commandes autorisées et passer en mode spectateur avant toute téléportation. Utiliser **Copier /tp**, coller la commande dans le jeu, puis vérifier **Biome** avec **F3**. Pour le Nether et l'End, la commande change aussi de dimension. Sur une coupe, elle vise exactement le Y demandé, qui peut se trouver dans un bloc ou dans le vide. En surface, elle vise deux blocs au-dessus du point vérifié. Descendre au niveau mesuré pour comparer le biome.
4. Le serveur ne sauvegarde que le spawn, la zone visitée et les chunks voisins requis par vanilla. Le test par défaut porte sur 17 × 17 colonnes. Augmenter le côté dans la configuration de recherche pour de petits composants à vérifier exactement.

Équivalent CLI pour le premier enregistrement d’une **nouvelle** base d’essai, après acceptation personnelle du CLUF :

~~~powershell
python hunt.py --db data/essai.sqlite verify 1 --accept-eula
~~~

Le premier lancement du vérificateur utilise le manifeste officiel de Mojang et vérifie la taille et le SHA‑1 du serveur. Un JAR officiel déjà disponible peut être indiqué avec `BIOMEHUNTER_SERVER`. Le cache local standard de Fabric Loom peut aussi fournir le JAR vanilla original s’il correspond au SHA‑1 épinglé. Aucune modification du générateur ou installation de mod n’intervient.

## Interpréter une mesure

| Champ | Signification |
|---|---|
| Surface estimée | Nombre d’échantillons du même composant × pas². Le bord d’une maille introduit une erreur de discrétisation. |
| Tuile ouverte | Une partie du contour atteint la limite du raffinement. La zone peut continuer dans des tuiles non échantillonnées. |
| Cercle atteint | Le composant atteint la limite de la fenêtre. La surface publiée se rapporte à l’intérieur du cercle. |
| Échantillon confirmé | Toutes les colonnes du carré testé ont été interrogées dans vanilla. Le point appartient au biome choisi et la fermeture du composant reste à établir. |
| Point rejeté | Le point représentatif ne correspond pas au biome choisi dans la fenêtre réelle. Le classement exact l’exclut. |
| Surface exacte | Chaque colonne nécessaire au composant et à sa frontière intérieure a reçu une réponse vanilla. L’aire vaut le nombre de colonnes du biome choisi reliées aux quatre voisins à l’intérieur du cercle réel. |

Le balayage utilise le spawn estimé dans l'Overworld et sa projection dans le Nether. La vérification recalcule ces centres à partir de **level.dat**. Elle contrôle l'identifiant strict du biome à la hauteur demandée ou sur le bloc occupé le plus haut de `WORLD_SURFACE` (fluides, feuillage et structures inclus). Deux diagonales ne se rejoignent pas. Un km² vaut 1 000 000 blocs². Une recherche terminée a parcouru son plan d'échantillonnage. Des connexions étroites et des zones entières peuvent lui échapper.

## Moteur et stockage

- **C / OpenMP** échantillonne des tuiles avec Cubiomes `MC_1_21_1`, Overworld par défaut. En mode surface, la première passe utilise Y=64 et les suivantes estiment la hauteur du terrain. Les coupes utilisent la même altitude à chaque passe. Le zoom 3D détermine le biome au bloc près dans les trois dimensions. L’API conserve les seeds en chaînes décimales.
- **Raffinement** par anneaux autour de plusieurs candidats, avec un halo du pas précédent et environ 1/8 du budget pour l’exploration reproductible. Les composantes sont recalculées à chaque pas par fusion des segments de lignes adjacentes, y compris entre tuiles. La mémoire de la passe dépend du nombre de points autorisés, indépendamment de la superficie au bloc près.
- **Calcul sur GPU via OpenCL**, activé par défaut. Le pilote graphique compile `engine/gpu.cl`, copie exacte du calcul de biome de l’Overworld, sans kit de développement. Un auto-test compare le GPU au CPU au démarrage. S’il manque un GPU double précision ou si un seul point diffère, la recherche reste sur CPU. Le Nether, l’End et le compactage des masques restent sur CPU. Les budgets RAM et VRAM bornent les structures de calcul, et le budget disque contrôle le serveur temporaire. La JVM possède son propre tas de 1 Gio. Les exports finalisés occupent de la place supplémentaire.
- **Python standard, SQLite WAL, HTTP et SSE**. La base conserve les masques par tuile, les checkpoints, les candidats et les preuves. La rétention garde les meilleurs scans sans preuve selon la limite configurée et conserve les scans vérifiés. La suppression d’une mesure ne touche qu’aux artefacts gérés par BiomeHunter. Les dossiers de sauvegardes personnels de Minecraft ne sont jamais modifiés.
- **Interface HTML, CSS et JavaScript natif** pour supprimer l’étape de compilation du navigateur. Les cartes sont chargées par tuile visible et indiquent les points observés, le spawn, le cercle et le sous-ensemble vanilla. Export PNG de la vue, JSON de l’enregistrement et CSV des résultats. Utiliser un type texte pour la colonne seed dans un tableur.
- **Vérificateur indépendant**. Il lit les palettes de section, les heightmaps de 9 bits et les palettes compactées Anvil, puis reconstruit le zoom 3D par seed hachée et compare chaque décision sur le biome choisi à une commande du serveur. Un écart interdit la certification. Le parcours de frontière est limité par la taille explicite du carré. Les très grands composants peuvent rester au stade échantillonné.

## Tests et performances

~~~powershell
python -m unittest discover -s tests -v
python -m scripts.bench --radius 100000
$env:CHROME = "C:\Program Files\Google\Chrome\Application\chrome.exe"
node scripts/browser-smoke.mjs
~~~

Le dernier test nécessite Node 22+ et un navigateur Chromium disponible. Il ouvre un profil temporaire, enchaîne une recherche de désert et une de forêt carmin depuis le tableau de bord et teste aussi le format mobile. Consulter [les résultats des essais sur le Ryzen 5 5600](docs/validation.md), [les mesures brutes](docs/benchmark.json) et [les points de référence vanilla](tests/fixtures/vanilla.json).

Code du projet sous licence MIT. Cubiomes est sous [licence MIT](engine/CUBIOMES-LICENSE). Les binaires Java de Minecraft appartiennent à leurs titulaires et sont récupérés séparément.
