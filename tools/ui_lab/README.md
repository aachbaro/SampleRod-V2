# SampleRod — laboratoire visuel Python

Démarrage : double-cliquer sur `launch-samplerod-lab.bat` ou son raccourci Bureau. Utilise le venv déjà installé. Le labo a désormais le **vrai WaveformWidget** du checkout SampleRod (PySide6 + PyQtGraph), et les contrôleurs existants ; aucune duplication des gestes, du rendu, des raccourcis ou de l'historique.

La réserve est fictive, les signaux de test sont non musicaux, et la sortie est silencieuse (callback de lecture réel sur une sortie simulée). Tous les exports/écritures au format audio sont bornés au dossier temporaire, comme SQLite et les réglages Qt ; pas d'AppContext de production, pas de banque réelle, d'enregistrement, de Jardin, de stem worker ou de mise à jour. La séparation émet une requête locale de test, sans service de stems. Aucune modification du lanceur normal ou de ses modules. Les exports temporaires sont éphémères.

## Tester les commandes originales

- Souris : clic et glissé pour créer/ajuster la sélection ; poignées pour la redimensionner ; Maj+glissé pour déplacer la sélection entière ; Ctrl+double-clic pour sélectionner une slice puis drag ; Ctrl+clic en mode marqueurs ; clic molette pour positionner et lancer la lecture ; molette zoom, Maj+molette panoramique horizontale ; clic droit menu Cut / Export / marqueurs / propagation / stems.
- Clavier : Espace pause/reprise, Ctrl+Espace lecture depuis le début de la sélection, Alt+Espace arrêt, Ctrl+L boucle, Ctrl+G mode marqueurs, Ctrl+Maj+G bords de sélection, Ctrl+X coupe, Ctrl+E export, Ctrl+S sauvegarde, Ctrl+Z / Ctrl+Maj+Z annuler/rétablir.
- Le vrai tracé mono/stéréo, les marqueurs, la grille au tempo, les LUFS/crêtes et la grille live (si présente dans le checkout) sont les widgets d'origine. Le labo sert à tester leur ergonomie, pas à refaire leurs interactions. Les services qui nécessitent du matériel ou des traitements de production ne sont pas démarrés.

## Itération

- `lab.qss` : palette, rayons, poids et styles. Enregistrer pour appliquer automatiquement (500 ms), F5 pour forcer. Relancer le labo après changement Python.
- `native_waveform.py` : frontière de sécurité, données fictives, adaptation purement visuelle (icônes rondes compactes), test des commandes d'origine.
- `fonts/` : deux polices libres utilisées dans Fragment, chargées localement. Sources [Space Grotesk](https://github.com/google/fonts/tree/main/ofl/spacegrotesk) et [Sora](https://github.com/google/fonts/tree/main/ofl/sora) (licences SIL OFL incluses).
- `launch-samplerod-lab.bat --smoke` : vérifie la vraie sélection, déplacement Maj, raccourcis, boucle, play/pause/stop, cut/undo/redo, export et sauvegarde isolés, zoom/pan, mono et stéréo, sélection de bins.
- `launch-samplerod-lab.bat --screenshot <chemin.png>` : capture du prototype uniquement.

Le vrai moteur importe davantage de dépendances : démarrage chaud observé ~2,2–2,8 s contre ~0,7 s de la maquette fictive ; premier démarrage à froid variable. Ne pas publier ce lab comme version utilisateur. Intégrer ensuite progressivement les écrans et modules existants dans une interface unifiée, sans perdre leurs comportements.


## Disposition à trois panneaux et mosaïque

- Réserve à gauche : deux onglets réels, Historique et Explorateur. Dossiers imbriqués (dépliables récursivement), recherche, glisser-déposer uniquement des feuilles audio ou cartes de l'historique, double-clic pour ouvrir. Tout est fictif.
- Atelier : bandeau de puces Waveform, Artefacts, Break, Stems, Compose. Cliquer pour ajouter, ou glisser sur un bord d'un module. Le module présent se pré-réduit réellement pour laisser une place au futur module ; la prévisualisation disparaît à l'annulation, sans changer l'arbre. Au dépôt, un séparateur horizontal ou vertical crée la mosaïque, replaçable par drag du bandeau ou de l'en-tête du module. Les séparateurs sont réglables ; fermer un module ne touche pas aux fichiers. Une instance de chaque module dans cette maquette.
- Sauvegarde automatique de l'arbre des modules et proportions des séparateurs dans un fichier JSON propre au laboratoire, sous `%LOCALAPPDATA%/SampleRodVisualLab/workspace.json` (pas les réglages SampleRod). La sauvegarde se fait au dépôt, retrait et déplacement d'un séparateur ; les previews ne changent pas le fichier. Les captures et tests utilisent un fichier temporaire indépendant.
- Bins à droite : petits boutons, assignation fictive par clic ou dépôt. Pas d'enregistrement dans la fenêtre ; l'enregistreur flottant de production reste inchangé.
- Un pictogramme vert avec grip signale chaque son glissable (historique, feuilles audio, son courant, artefacts et stems). Déposer un son dans Stems affiche quatre résultats **simulés** (Voix, Drums, Bass, Autres). Chaque résultat peut être redéposé dans la waveform ou dans un bin ; aucun traitement stems réel. Les modules Break et Compose sont ici des emplacements visuels.
- `--demo-layout --explorer --screenshot <chemin.png>` : exemple à quatre modules. `--preview-drop --screenshot <chemin.png>` : prévisualisation d'un split droite avec waveform réellement réduite. `--smoke` vérifie les changements de l'arbre, ratios persistants, annulation/reflow, dossiers/drag MIME, stems et bins simulés, géométrie à 1024 px, raccourcis natifs.

### Démonstrations visuelles et mouvement

- Les panneaux de la mosaïque se redistribuent en douceur pendant le survol, l’ajout et la fermeture. La disposition finale seule est enregistrée.
- Les cartes et boutons du laboratoire sont dessinés avec antialiasing vectoriel ; les contrôles natifs de la waveform sont conservés.
- `--demo-module break` et `--demo-module stems` ouvrent les maquettes interactives silencieuses ; le générateur et les stems restent fictifs.
- La roue dentée au-dessus des bins ouvre les préférences fictives (Audio, Bibliothèques, Interface, Services). `--settings` ouvre directement cette fenêtre.
- `SAMPLEROD_LAB_REDUCE_MOTION=1` désactive les transitions.
- Aucun changement dans le moteur audio, la banque réelle ou Jardin. Vérifier avec `--smoke`.

### Onglets de travail

- Waveform, Stems et Break ouvrent un onglet par sample et conservent leurs documents indépendants pendant toute la session. Fermer un onglet ne détruit pas le document ; rouvrir le même son restaure le travail. Le dernier onglet reste ouvert ; fermer le module libère visuellement sa place.
- Les flèches Waveform parcourent toujours les sons de la réserve ; les onglets peuvent être réordonnés.
- Waveform mémorise sur disque les marqueurs, la sélection, la boucle, le zoom et les onglets des six sources fictives stables, séparément de la disposition. Les sons dérivés et les paramètres fictifs de Break/Stems restent propres à la session ; aucune donnée audio du prototype n'est persistée. Si une édition native a changé la durée, la sauvegarde des métadonnées n'écrase pas celles de la source initiale.
- `--demo-tabs` illustre trois onglets dans Waveform et Stems ; les tests de restauration sont inclus dans `--smoke`.

### Taille des modules et marquage des hits

- Atelier scrollable lorsque les dimensions minimales de la mosaïque ne tiennent plus ; chaque module a également un défilement interne, ses en-têtes restent accessibles. La waveform grandit avec la place disponible et ses contrôles restent sous le tracé.
- `--responsive-smoke` vérifie 42 configurations (7 tailles de 800×500 à 2560×1440, six dispositions dont cinq modules en ligne/colonne). `--size 800x500` fixe la taille d'un rendu.
- Dans Break → Découpage, flèches haut/bas pour sélectionner et écouter le hit suivant/précédent, gauche/droite pour changer le type, A/Z/E/R pour Kick/Snare/Hat/Ghost, Espace pour réécouter, clic sur la waveform ou le bouton de lecture. La classification reste liée au document.
- `--hits` ouvre directement la démo. Aperçus sonores isolés : transitoires de test originaux, non musicaux, faibles et temporaires, joués uniquement sur action explicite au clavier/souris. Tests et captures silencieux, aucun accès à la banque réelle ; le vrai moteur Break reste déconnecté.

### Catalogue de hits historique

- Les 12 classes et abréviations de SampleRod sont proposées dans les menus déroulants. À partir de 740 px dans le module de marquage, les lettres permettent également un accès direct par ligne ; en dessous, la colonne se masque sans perdre de fonctions.
- Les slices portent leur abréviation et couleur quand leur largeur le permet ; le début du hit écouté est brièvement surligné. Menu, raccourcis et repères se synchronisent. A/Z/E/R : Kick/Snare/Closed hat/Snare ghost ; les flèches latérales parcourent les 12 types.
- Le test de responsivité couvre maintenant 49 configurations, dont Break seul à toutes les tailles.
