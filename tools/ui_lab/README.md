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
