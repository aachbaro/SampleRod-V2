# Atelier intégré — interface de SampleRod

L'atelier intégré rassemble les outils réels dans une seule fenêtre. Il ne remplace ni le moteur audio, ni les services métier, ni la base de samples. Le mode de travail du laboratoire visuel reste disponible pour expérimenter sans utiliser la banque.

## Utilisation

- Lancer SampleRod normalement : l'atelier intégré est le mode par défaut au premier lancement de cette version.
- Réserve à gauche (historique, explorateur, index et filtres), Atelier au milieu, bins à droite. Glisser les puces de modules ou leurs en-têtes pour bâtir une mosaïque. Les séparateurs sont réglables ; les panneaux se défilent lorsque l'espace devient insuffisant.
- Les modules Waveform, Break, Stems, Compositeur et Artefacts utilisent leurs vrais widgets et services. Les documents Waveform/Break gardent leur travail en session quand leur onglet est fermé puis rouvert ; les états légers compatibles sont restaurés au redémarrage. Stems garde ses sessions de travail indépendantes et ne relance pas une séparation uniquement parce que la vue est rouverte.
- Waveform conserve ses contrôles natifs. Break utilise le catalogue d'origine : menus par hit, abréviations quand la place le permet et raccourcis ↑/↓ (écouter), ←/→ (type), A/Z/E/R (Kick/Snare/Closed hat/Snare ghost) et Espace (réécouter), uniquement dans le marquage.
- Les deux boutons en haut à droite ouvrent les préférences réelles et rappellent l'enregistreur flottant existant sur l'écran de SampleRod. REC reste autonome, déplaçable et toujours au premier plan.
- Les captures d'écran, notifications et activités de fond restent accessibles dans la fenêtre. Fermer ou déplacer une tuile ne doit pas annuler un calcul.

## Mode de secours

Les modes classique et fenêtres modulaires sont conservés sans migration destructive. Le menu de mode dans le bandeau supérieur sélectionne le mode au **prochain démarrage**, sans redémarrage forcé et sans instancier deux ateliers audio dans un même processus. En cas de problème de démarrage, fermer normalement SampleRod puis choisir le mode classique.

Pour un démarrage ponctuel en développement sous PowerShell :

```powershell
$env:SAMPLEROD_UI_MODE = "classic" # ou "modular", "mosaic"
.\launch-samplerod.bat
```

Cette variable ne remplace pas la préférence sauvegardée. L'atelier intégré enregistre son arbre et ses sessions sous une clé distincte ; la session des fenêtres modulaires reste intacte.

## Validation

Les tests unitaires des anciennes fonctionnalités sont conservés. Les tests intégrés utilisent un profil Qt, une base SQLite et des fichiers WAV non musicaux temporaires ; aucune banque existante n'est nécessaire. Les essais de lecture utilisent une sortie simulée ; le matériel de capture physique et Demucs sur de vrais sons doivent être validés manuellement avec l'installation réelle. Aucun enregistreur réel n'est lancé par les tests.

La version visuelle intégrée ne modifie pas les paramètres de connexion Jardin, ni la synchronisation des originaux. Les évolutions d'association QR et de synchronisation automatique sont une proposition distincte, non implémentée dans ce chantier.
