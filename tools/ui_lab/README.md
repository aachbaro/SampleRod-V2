# SampleRod — laboratoire visuel Python

Démarrage : double-cliquer sur `launch-samplerod-lab.bat` ou son raccourci Bureau. Utilise le venv déjà installé et importe uniquement PySide6 / la bibliothèque standard. Ne lance ni app.py, ni AppContext, ni SQLite, ni audio, ni indexation, ni Jardin, ni mise à jour. Toutes les valeurs et formes d'onde sont fictives.

- `lab.qss` : palette, rayons, poids et styles. Enregistrer pour appliquer automatiquement (500 ms), F5 pour forcer. Pas de redémarrage.
- `lab.py` : composants Qt natifs (boutons ronds SVG, waveform, disposition). Relancer le lab pour changements Python.
- `fonts/` : polices de la DA Fragment si disponibles, chargées localement sans installation système. Fallback Segoe UI.
- `launch-samplerod-lab.bat --smoke` : test de démarrage et interactions simulées.
- `launch-samplerod-lab.bat --screenshot <chemin.png>` : capture du prototype uniquement.

Ne pas publier ce lab comme version utilisateur. Il sert à valider rapidement un langage visuel commun avec Fragment/Jardin, puis à migrer les composants dans le vrai SampleRod. Les styles actifs sont pleins, contours neutres fins, icônes rondes, typographie 400–500, animations sans déplacements parasites. L'application réelle et les fichiers audio ne sont pas modifiés.


Polices officielles Google Fonts, SIL OFL : https://github.com/google/fonts/tree/main/ofl/spacegrotesk et https://github.com/google/fonts/tree/main/ofl/sora. Licences incluses. Mesures PC : premier chargement a froid des nouvelles polices variable (15-35 s) ; demarrages suivants 0,7-1,3 s. Ne pas promettre un delai a froid garanti.