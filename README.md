# BiomeHunter

Cherche les grands déserts contigus de Minecraft **Java 1.21.1** dans un cercle de **100 000 blocs de rayon autour du spawn**. Le moteur classe les candidats par surface estimée. Un second classement accueille les superficies confirmées par le serveur vanilla.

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

Ouvrir **http://127.0.0.1:8765**. Cliquer sur **Démarrer une recherche**, puis **Essai borné · seed 42** et **Démarrer** pour un premier résultat. Le réglage initial hors essai recherche des seeds jusqu’à l’arrêt manuel. La compilation initiale récupère les sources Cubiomes épinglées depuis GitHub et valide leurs identifiants Git. Les entrées du moteur de recherche, les cartes et les classements restent sur la machine.

Sous Linux avec GCC/OpenMP, exécuter les deux commandes suivantes. Sous macOS, sélectionner un GCC récent avec OpenMP via la variable d’environnement CC. La validation matérielle publiée a été exécutée sous Windows.

~~~sh
python3 scripts/build.py
python3 hunt.py serve
~~~

Pour une compilation hors ligne, fournir `python scripts/build.py --source CHEMIN_CUBIOMES` avec le checkout exact de [Cubiomes](https://github.com/Cubitect/cubiomes/tree/e61f90580cbdd883214a8054670dacae655e59c0). Le moteur vérifie chaque fichier contre [la liste épinglée](engine/upstream.json).

## Lancer et retrouver un essai

~~~powershell
python hunt.py --db data/essai.sqlite scan --config config/smoke.json
python hunt.py --db data/essai.sqlite serve
~~~

Fermer l’interface avec Ctrl+C avant d’utiliser une commande sur la même base. Le serveur local n’exécute qu’une recherche à la fois. Après une fermeture imprévue, **Reprendre** repart de la dernière tuile validée. **Arrêter** termine la session et permet de créer une autre configuration. Le mode « plage consécutive » accepte une seed de départ et un nombre de seeds. En mode aléatoire, la seed maîtresse et l’index définissent une permutation reproductible des entiers sur 64 bits.

## Vérifier et ouvrir un monde

1. Sélectionner une seed dans le classement, puis **Vérifier et exporter le monde**. Lire et accepter le [CLUF Minecraft](https://www.minecraft.net/eula) dans la boîte de dialogue.
2. Le serveur 1.21.1 démarre sur la boucle locale avec un port éphémère. Le journal enregistre des réponses directes aux deux variantes de la commande de biome. Le ZIP et les preuves deviennent disponibles après l’arrêt propre du serveur.
3. Décompresser le dossier **BiomeHunter** du ZIP dans le dossier `saves` d’un profil Java 1.21.1 vanilla, sous un nom libre. Ouvrir le monde et passer en mode spectateur ou créatif avec les commandes autorisées. Coller **Copier /tp**, puis contrôler la ligne **Biome** avec **F3**. Le Y calculé se situe deux blocs au-dessus du bloc de surface. Confirmer le terrain avant de descendre.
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
| Tuile ouverte | Une partie du contour atteint la limite du raffinement. Le désert peut continuer dans des tuiles non échantillonnées. |
| Cercle atteint | Le composant atteint la limite de la fenêtre. La surface publiée se rapporte à l’intérieur du cercle. |
| Échantillon confirmé | Toutes les colonnes du carré testé ont été interrogées dans vanilla. Le point fait partie d’un désert et la fermeture du composant reste à établir. |
| Point rejeté | Le point représentatif ne correspond pas à un désert dans la fenêtre réelle. Le classement exact l’exclut. |
| Surface exacte | Chaque colonne nécessaire au composant et à sa frontière intérieure a reçu une réponse vanilla. L’aire vaut le nombre de colonnes de désert reliées aux quatre voisins à l’intérieur du cercle réel. |

Le spawn estimé sert au balayage initial. La preuve utilise le spawn de **level.dat**, la hauteur du bloc occupé le plus haut du `WORLD_SURFACE` (fluides, feuillage et structures inclus) et l’identifiant strict `minecraft:desert`. Un trou contribue zéro. Deux diagonales ne se rejoignent pas. Un km² vaut 1 000 000 blocs². Une seed terminée a terminé son plan heuristique. De fines connexions ou des déserts entiers peuvent échapper au balayage.

## Moteur et stockage

- **C / OpenMP** échantillonne des tuiles avec Cubiomes `MC_1_21_1`, Overworld par défaut. La première passe utilise Y=64. Les suivantes utilisent sa hauteur de surface approximative et le zoom de biome 1:1. L’API conserve les seeds en chaînes décimales.
- **Raffinement** par anneaux autour de plusieurs candidats, avec un halo du pas précédent et environ 1/8 du budget pour l’exploration reproductible. Les composantes sont recalculées à chaque pas par fusion des segments de lignes adjacentes, y compris entre tuiles. La mémoire de la passe dépend du nombre de points autorisés, indépendamment de la superficie au bloc près.
- **CUDA facultatif** pour le compactage sans perte de quatre cellules par octet. Le test mesure sur la machine le CPU et le GPU en incluant les transferts. Le CPU reste la configuration initiale. La topographie et les RNG sont toujours calculés sur CPU. Les budgets RAM et VRAM bornent les structures de calcul, et le budget disque contrôle le serveur temporaire. La JVM possède son propre tas de 1 Gio. Les exports finalisés occupent de la place supplémentaire.
- **Python standard, SQLite WAL, HTTP et SSE**. La base conserve les masques par tuile, les checkpoints, les candidats et les preuves. La rétention garde les meilleurs scans sans preuve selon la limite configurée et conserve les scans vérifiés. La suppression d’une mesure ne touche qu’aux artefacts gérés par BiomeHunter. Les dossiers de sauvegardes personnels de Minecraft ne sont jamais modifiés.
- **Interface HTML, CSS et JavaScript natif** pour supprimer l’étape de compilation du navigateur. Les cartes sont chargées par tuile visible et indiquent les points observés, le spawn, le cercle et le sous-ensemble vanilla. Export PNG de la vue, JSON de l’enregistrement et CSV des résultats. Utiliser un type texte pour la colonne seed dans un tableur.
- **Vérificateur indépendant**. Il lit les palettes de section, les heightmaps de 9 bits et les palettes compactées Anvil, puis reconstruit le zoom 3D par seed hachée et compare chaque décision désert/autre à une commande du serveur. Un écart interdit la certification. Le parcours de frontière est limité par la taille explicite du carré. Les très grands déserts peuvent rester au stade échantillonné.

## Tests et performances

~~~powershell
python -m unittest discover -s tests -v
python -m scripts.bench --radius 100000
$env:CHROME = "C:\Program Files\Google\Chrome\Application\chrome.exe"
node scripts/browser-smoke.mjs
~~~

Le dernier test nécessite Node 22+ et un navigateur Chromium disponible. Il ouvre un profil temporaire, exécute une recherche depuis le tableau de bord et teste aussi le format mobile. Consulter [les résultats des essais sur le Ryzen 5 5600](docs/validation.md), [les mesures brutes](docs/benchmark.json) et [les points de référence vanilla](tests/fixtures/vanilla.json).

Code du projet sous licence MIT. Cubiomes est sous [licence MIT](engine/CUBIOMES-LICENSE). Les binaires Java de Minecraft appartiennent à leurs titulaires et sont récupérés séparément.
