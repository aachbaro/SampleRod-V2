# Plan final d'implémentation — refonte du module Artefacts

Statut : proposition finale à valider phase par phase.  
Branche prévue : `codex/refonte-artefacts`.  
Ce document ne lance aucune implémentation.

## 1. Résultat cible

Artefacts devient un **établi audio temporaire de session** : les résultats intermédiaires y restent disponibles pour être écoutés, renommés, retravaillés et réutilisés plusieurs fois. Le plateau n'est ni une bibliothèque ni un historique et n'est pas restauré au redémarrage.

Règles structurantes :

```text
drag vers un module ou la Réserve = copie logique, carte conservée
MOVE_TO_BIN réussi              = rangement physique, carte retirée
renommer l'artefact             = display_name uniquement
retirer du plateau              = fiche retirée, aucune source durable supprimée
sauvegarder sous                = copie durable, carte conservée
```

## 2. Architecture cible

```text
producteur historique ───────────────┐
                                     ├─> ArtifactCreationService ─> LabArtifactStore
MIME/URL/DragPayload -> adaptateur ──┘              │
                                                    ├─> vues classique + modulaire
                                                    ├─> ArtifactMutationService
                                                    └─> ArtifactPreviewController

ArtifactTrayRow -> ArtifactDragBuilder -> destinations de travail (non destructif)
                                      └─> Bin MOVE_TO_BIN (retrait après succès cible)
```

### Composants conservés

- `LabArtifactStore` demeure l'autorité de session et le registre partagé.
- `LabArtifact` évolue de manière additive et rétrocompatible.
- `ArtifactTrayWidget` et `ArtifactTrayRow` restent les renderers, puis sont simplifiés.
- `AppContext.audio_player` reste l'unique moteur audio.
- `ReserveImportService` reste l'autorité de `ARTIFACT → SOURCE`.
- `DragPayload`, les anciens MIME et les URL locales restent compatibles.
- Bins restent des dossiers physiques.

### Nouveaux composants proposés

```text
frontend/labo/artifacts/
├── creation.py       # ArtifactCreationRequest/Result + ArtifactCreationService
├── mutations.py      # ArtifactMutationResult + ArtifactMutationService
├── preview.py        # ArtifactPreviewKey + ArtifactPreviewController
├── drag.py           # construction du payload sortant, sans mutation
└── formatters.py     # labels humains et metadata de carte
```

Le sous-package peut être nommé autrement, mais ces responsabilités ne doivent pas retourner dans `ArtifactTrayRow`.

## 3. Évolution de `LabArtifact`

### Durabilité

Ajouter un enum technique :

```python
class ArtifactFileDurability(StrEnum):
    TEMPORARY = "temporary"  # rendu possédé par Samplerod
    DURABLE = "durable"      # fichier externe/source non possédé
```

Ajouter `file_durability: ArtifactFileDurability | None = None` à `LabArtifact`. Pendant la migration, `None` est inféré : `temp_path` présent → temporaire ; sinon durable. Le champ `persisted` reste lisible/écrit par compatibilité, mais cesse d'être l'autorité. Il pourra être déprécié après la refonte.

La présence dans le plateau reste entièrement indépendante de cette durabilité.

### Provenance légère

Ne pas ajouter de troisième objet de provenance. Les champs existants restent canoniques dans la fiche :

- `source_path` ;
- `start_time/end_time` ;
- `origin` ;
- `operation` ;
- `metadata` pour `previous_status`, `previous_kind` et données propres au producteur.

Des fonctions d'adaptation traduisent ces champs vers `MaterialOperation` et `DragProvenance` lors du drag. `parent_ids` reste historique, sans enrichissement ni graphe.

### Kinds

Conserver les valeurs techniques : `slice`, `current_file`, `stem`, `break_preview`, `break_pattern`. Centraliser seulement leurs labels UI : Sélection, Fichier, Stem, Break quantifié, Pattern.

## 4. Ownership et nettoyage

Décision recommandée : `remove_from_tray()` supprime également le fichier actif **uniquement** si toutes les conditions suivantes sont vraies :

1. `file_durability == TEMPORARY` ;
2. le chemin supprimé est exactement `temp_path` ;
3. la fiche déclare ce fichier comme possédé par Samplerod via la durabilité explicite ;
4. le fichier n'est pas le `source_path` durable ni `metadata.saved_path` ;
5. aucune mutation de déplacement n'a déjà déplacé ce chemin.

Une source durable déposée sur le plateau n'a pas de `temp_path` possédé et ne peut donc jamais être supprimée par retrait. Une copie produite par « Sauvegarder sous… » reste intacte. En cas de fiche historique ambiguë (`file_durability=None`), le garde-fou privilégie la conservation du fichier ; le cleanup normal pourra le traiter plus tard.

## 5. APIs cibles

### Création

```python
ArtifactCreationRequest(
    paths,
    kind=None,
    previous_status=None,
    operation=None,
    source_path=None,
    selection=None,
    display_name=None,
    metadata=None,
    file_durability=None,
)

ArtifactCreationService.create(request) -> ArtifactCreationResult
ArtifactCreationService.from_drag_payload(payload, paths) -> ArtifactCreationResult
ArtifactCreationService.from_legacy_paths(paths, origin=...) -> ArtifactCreationResult
```

Le service construit puis `upsert` via le store. Il déduplique par ID lorsqu'il est fourni, puis par chemin actif selon la politique historique.

### Mutations

```python
rename_display(artifact_id, new_name) -> ArtifactMutationResult
remove_from_tray(artifact_id, *, cleanup_owned_temp=True) -> ArtifactMutationResult
save_as(artifact_id, target_dir) -> ArtifactMutationResult
complete_move_to_bin(artifact_id, old_path, new_path) -> ArtifactMutationResult
rename_file(...)  # différé hors V1 sauf besoin confirmé
```

Résultat structuré : statut (`SUCCESS`, `NOOP`, `NOT_FOUND`, `INVALID`, `FAILED`), artefact, ancien/nouveau chemin, fichier supprimé/copied/moved, message technique. Aucun dialogue dans le service.

### Preview

```python
play_pause(artifact)
seek(artifact, milliseconds)
stop(artifact=None)
interrupt_for_mutation(artifact)
attach_renderer(owner_id, ...callbacks)
detach_renderer(owner_id)
is_active(artifact)
```

Clé de session : `(artifact_id, normalize(active_path))`. Aucun `hash()` Python comme identité conceptuelle.

## 6. Phase A — Verrouillage des comportements

### Objectif

Créer un filet de sécurité avant toute modification sémantique. Les tests décrivent séparément le comportement actuel et la cible validée ; les tests de cible peuvent d'abord être marqués comme attendus rouges dans une classe dédiée, sans fragiliser CI.

### Fichiers créés

- `tests/test_artifact_store_contract.py`
- `tests/test_artifact_drag_contract.py`
- `tests/test_artifact_mutation_contract.py`
- `tests/test_artifact_preview_contract.py`
- `tests/test_artifact_bin_contract.py`
- `tests/test_artifact_creation_contract.py`

### Fichiers modifiés

- éventuellement les fixtures de tests communes uniquement ;
- aucun fichier de production sauf injection minimale indispensable à l'observation.

### Classes/méthodes observées

- `LabArtifactStore.upsert/remove/rename_artifact/save_to_directory` ;
- `ArtifactTrayRow._start_drag` ;
- `ArtifactTrayWidget` preview/drop ;
- `LaboBinsPanel._on_move_here_requested` ;
- producteurs des cinq kinds ;
- `ReserveImportService` et adaptateurs.

### Tests à écrire avant

- upsert remplace par ID et émet une fois ; retrait et signaux ; deux plateaux synchronisés ;
- auto-drop refusé ; ancien MIME, URL et payload moderne résolus ;
- matrice Copy vers Waveform/Stem/Break/Compositeur/Réserve ; Move vers Bin ;
- source durable jamais supprimée ; temp_path actuel documenté ; saved_path conservé ; preview active arrêtée ;
- rename actuel fiche/temp/source/collision/exception ;
- save copie, suffixe collision, indexation et carte conservée ;
- provenance des cinq kinds et d'un drop moderne ;
- preview exclusive, seek, deux plateaux, renderer détruit ;
- Bin succès/collision/échec/indexé/preview active.

### Implémentation

Fixtures avec vrais fichiers temporaires et faux player/store. Capturer précisément `Qt.CopyAction`, `Qt.MoveAction`, signaux et effets filesystem. Ajouter un test explicitant le signal stem individuel non connecté sans le corriger.

### Tests après

Suite Phase A + tests artefacts/réserve/bins/drag existants.

### Critères d'acceptation

- tous les comportements à préserver sont verts ;
- chaque comportement dangereux est reproductible par un test ;
- aucune modification visuelle ou métier.

### Risques

Tests Qt fragiles ou dépendants de `QDrag.exec`.

### Rollback/garde-fous

Tester la décision post-drag via fonctions extraites ou doubles contrôlés, pas via une interaction OS complète.

### Non traité

Aucune correction, aucune nouvelle UI, aucune persistance.

## 7. Phase B — Durabilité et création centralisée

### Objectif

Introduire un modèle explicite de propriété du fichier et un chemin canonique de création/import, sans migrer tous les producteurs en une fois.

### Fichiers créés

- `frontend/labo/artifacts/__init__.py`
- `frontend/labo/artifacts/creation.py`
- `frontend/labo/artifacts/formatters.py`

### Fichiers modifiés

- `frontend/labo/lab_artifact.py`
- `frontend/labo/artifact_store.py`
- `frontend/labo/artifact_tray.py` pour son drop entrant uniquement
- `frontend/labo/audio_drop.py` si un adaptateur descriptif manque
- tests Phase A/B.

### Classes/méthodes touchées

- `LabArtifact` et helpers ;
- `LabArtifactStore.import_paths()` devient adaptateur vers `ArtifactCreationService` ;
- `ArtifactTrayWidget._handle_drop()` ;
- nouvelle `ArtifactCreationRequest/Result/Service`.

### Tests à écrire avant

- inférence rétrocompatible de durabilité ;
- source déposée = durable sans copie ;
- slice/stem/rendu produit = temporary ;
- payload moderne conserve précédent status/kind/opération/source/bornes/nom ;
- anciens MIME restent acceptés ;
- auto-drop et déduplication restent identiques.

### Implémentation

1. Ajouter enum/field avec helpers d'inférence.
2. Créer le service sans supprimer `import_paths()`.
3. Créer un adaptateur MIME qui ne fait que décoder.
4. Migrer uniquement le drop du plateau.
5. Migrer progressivement Waveform, mix stem et Break en commits séparés, en gardant leurs signaux `artifactCreated`.
6. Stocker dans metadata les éléments modernes qui n'ont pas de champ existant, sans graphe.

### Tests après

Contrats création + producteurs Waveform/Stem/Break + DnD/rétrocompatibilité.

### Critères d'acceptation

- tous les nouveaux artefacts ont une durabilité explicite ;
- un drop moderne ne devient plus aveuglément `manual_drop/current_file` si son type est connu ;
- les cinq kinds restent acceptés ;
- le store reste l'autorité et les producteurs peuvent migrer un par un.

### Risques

Confondre `DragKind.ARTIFACT` avec le kind métier réel ; modifier les noms produits ; déduplication inattendue.

### Rollback/garde-fous

Conserver `LabArtifactStore.import_paths()` comme façade et l'inférence historique quand le payload est absent.

### Non traité

Mutations, drag sortant, preview et cartes.

## 8. Phase C — Contrôleur de preview commun

### Objectif

Sortir l'état de lecture des plateaux avant de centraliser les mutations.

### Fichiers créés

- `frontend/labo/artifacts/preview.py`
- `tests/test_artifact_preview_controller.py`

### Fichiers modifiés

- `backend/models/AppContext.py` ou `ensure_artifact_preview()` paresseux ;
- `frontend/labo/artifact_tray.py` ;
- `frontend/labo/artifact_store.py` pour déléguer l'interruption ;
- `frontend/modular/artifact_module.py`, `frontend/labo/labo_widget.py` si nécessaire au cycle de vie.

### Classes/méthodes touchées

- nouveau `ArtifactPreviewController` ;
- `ArtifactTrayWidget._toggle_preview/_on_seek_requested/_sync_preview_state` deviennent adaptateurs puis sont retirés ;
- `ArtifactTrayRow` observe des callbacks, sans connaître le player.

### Tests à écrire avant

Exclusivité, play/pause, seek, fin de lecture, même artefact dans deux plateaux, autre audio global, retrait actif/non actif, renderer détruit, fermeture d'un plateau, absence de fichier.

### Implémentation

Un seul timer/signal de synchronisation pour tous les renderers. Identité `(artifact_id, path normalisé)`. `attach_renderer` utilise weakrefs ou contexte Qt sûr et `detach_renderer` au `destroyed`.

### Tests après

Nouveaux tests + non-régressions preview Réserve/audio global.

### Critères d'acceptation

- deux plateaux affichent exactement le même état ;
- aucun timer propre par plateau ;
- aucune identité hash ;
- un renderer détruit ne reçoit plus de callback.

### Risques

Double connexion, conflit avec ReservePreviewController, état pause mal reflété.

### Rollback/garde-fous

Garder les méthodes historiques comme adaptateurs pendant une phase ; ne jamais créer un second player.

### Non traité

UI compacte et comparaison A/B.

## 9. Phase D — Mutations sûres

### Objectif

Séparer nom de travail, ownership, retrait et sauvegarde de toute logique de widget.

### Fichiers créés

- `frontend/labo/artifacts/mutations.py`
- `tests/test_artifact_mutation_service.py`

### Fichiers modifiés

- `frontend/labo/artifact_store.py`
- `frontend/labo/artifact_tray.py`
- `frontend/labo/labo_widget.py`
- `frontend/modular/artifact_module.py`

### Classes/méthodes touchées

- nouveau `ArtifactMutationService` ;
- `rename_artifact()` devient alias de `rename_display()` pendant migration ;
- `remove()` reste alias/adaptateur ;
- `save_to_directory()` délègue à `save_as()` ;
- `_prompt_rename`, boutons/menu et orchestrateurs appellent le service.

### Tests à écrire avant

Matrice durabilité/temp/source/saved_path ; display rename sans filesystem ; collision de display name autorisée ou policy déterministe ; remove avec cleanup sûr ; save collision/indexation/échec ; preview interrompue seulement pour l'artefact concerné ; résultats structurés et aucun dialogue.

### Implémentation

- `rename_display` ne touche que `display_name` et émet upsert.
- `remove_from_tray` arrête la preview, retire la fiche, puis nettoie uniquement le temp possédé selon les cinq gardes d'ownership.
- `save_as` copie vers une cible unique, indexe via primitive existante, conserve fiche et temp, renseigne `saved_path` et durabilité de la copie sans prétendre persister la fiche.
- différer `rename_file` en V1 ; conserver l'ancien code derrière une méthode privée non exposée le temps de vérifier ses consommateurs.

### Tests après

Phase A–D + Réserve/Bins/SampleService rename.

### Critères d'acceptation

- renommer une fiche ne renomme aucun fichier ;
- retirer une source durable ne touche pas le disque ;
- retirer un temporaire possédé peut nettoyer uniquement ce temporaire ;
- sauvegarder conserve la carte et la copie.

### Risques

Temp utilisé ailleurs, échec entre retrait store et unlink, double indexation.

### Rollback/garde-fous

Ordre transactionnel : interruption preview → validation ownership → mutation store/filesystem avec résultat explicite. En cas d'échec filesystem, conserver ou réinsérer la fiche selon l'étape.

### Non traité

Renommage physique public, persistance du plateau, corbeille système.

## 10. Phase E — Drag non destructif et MOVE_TO_BIN explicite

### Objectif

Rendre tous les drags de travail non destructifs et faire de Bin la seule cible de rangement destructif explicite.

### Fichiers créés

- `frontend/labo/artifacts/drag.py`
- tests de matrice DnD complémentaires.

### Fichiers modifiés

- `frontend/labo/artifact_tray.py`
- `frontend/dragdrop/payload.py` seulement si extension additive nécessaire
- `frontend/labo/bins_panel.py`
- éventuellement `frontend/dragdrop/controller.py` si la cible doit exposer proprement son action finale.

### Classes/méthodes touchées

- `ArtifactTrayRow._start_drag()` ;
- nouveau builder de payload ;
- `LaboBinsPanel._on_move_here_requested()` ;
- `ArtifactMutationService.complete_move_to_bin()`.

### Tests à écrire avant

Copy vers chaque module/Réserve conserve fiche et fichier ; Ignore conserve ; auto-drop conserve ; Bin Move retire après succès seulement ; collision suffixée ; erreur conserve fiche/path ; actif preview arrêté ; indexé déplacé via SampleService ; payload historique et moderne.

### Implémentation

1. `_start_drag()` ne déclenche plus aucun retrait après `drag.exec`, quel que soit `Qt.CopyAction`.
2. Le payload garde `DragKind.ARTIFACT`, ARTIFACT_MIME, URL et `MaterialStatus.ARTIFACT`.
3. Enrichir de façon additive la provenance, les bornes et metadata pertinente via les champs déjà sérialisables.
4. La cible Bin détecte explicitement l'ID artefact, exécute le move, puis appelle `complete_move_to_bin` uniquement après succès.
5. Si le chemin est indexé, utiliser `SampleService.move` ou une primitive path-aware ; sinon `shutil.move` reste local au chantier Bins minimal.
6. Mettre à jour/émettre l'ancien et le nouveau chemin avant retrait pour les modules connectés.

### Tests après

Matrice complète A–E, RéserveImportService et Bins.

### Critères d'acceptation

- aucune cible de travail ne retire la carte ;
- Bin est la seule cible pouvant la retirer et seulement après move réussi ;
- ARTIFACT → Réserve → SOURCE fonctionne et garde l'artefact original ;
- aucun comportement destructif ne dépend de `Qt.CopyAction`.

### Risques

Certaines cibles retournent MoveAction sans être Bin ; race si le fichier est déplacé avant notification ; cible externe impossible à identifier.

### Rollback/garde-fous

Principe sûr : en cas d'action inconnue, conserver la carte. Seul `DropAction.MOVE_TO_BIN` traité par la cible autorise le retrait.

### Non traité

Refonte générale de Bins, sidecars, copies multi-Bins.

## 11. Phase F — Cartes compactes et nomenclature

### Objectif

Moderniser l'affichage seulement après sécurisation du modèle et des effets de bord.

### Fichiers créés

- éventuellement `frontend/labo/artifacts/card.py` si l'extraction réduit réellement `artifact_tray.py` ;
- tests UI ciblés.

### Fichiers modifiés

- `frontend/labo/artifact_tray.py`
- `frontend/labo/artifacts/formatters.py`
- thème/icônes existants uniquement si nécessaire.

### Classes/méthodes touchées

`ArtifactTrayRow._build_ui/refresh/_update_compact_layout/contextMenuEvent`.

### Tests à écrire avant

Labels des cinq kinds, nom prioritaire/élision/tooltip, menu exact, absence de badge ART, retrait wording, responsive à trois largeurs, play/menu toujours visibles, statut « Persiste » absent.

### Implémentation

Carte : Play, zone nom fixe/prioritaire, seconde ligne kind/détail/durée, menu `⋮`. Provenance complète en tooltip. Actions : Waveform, Renommer l'artefact, Sauvegarder sous, Révéler, Retirer du plateau. Pas de bouton par destination. Slider visible en largeur moyenne/large, durée masquée ensuite, nom/Play/menu toujours présents.

### Tests après

UI artefacts + tests theme/responsive/drag.

### Critères d'acceptation

Carte complète non crop, aucune ambiguïté « supprimer », aucune répétition ARTEFACT, tous les kinds lisibles humainement.

### Risques

Perte d'une action cachée, régression drag sur enfants interactifs, hauteur instable.

### Rollback/garde-fous

Conserver le menu historique derrière les mêmes signaux/services jusqu'à validation manuelle.

### Non traité

Sélection multiple, pagination, A/B, tags.

## 12. Phase G — Intégrations optionnelles validées séparément

### Objectif

Traiter uniquement les intégrations devenues évidentes après stabilisation.

### Fichiers créés

Tests spécifiques stem ; aucun composant obligatoire.

### Fichiers modifiés

- potentiellement `frontend/labo/stem_widgets.py` ;
- `frontend/labo/stem_separator_tool.py` ;
- factory de création.

### Investigation/test avant

Confirmer l'intention du bouton de `StemTile`, le chemin attendu, la différence avec le mixer et la double émission éventuelle. Vérifier si son absence de connexion est un oubli ou une suppression volontaire.

### Implémentation

Si validé : connecter le signal individuel vers une création `kind=stem`, `operation=stem_separation`, durabilité déterminée par le workspace, sans modifier le fichier. Sinon supprimer uniquement le bouton/signal après preuve de code mort dans Phase H.

Composition → Artefacts reste documentée comme extension future ; aucune implémentation automatique.

Comparaison successive précédent/suivant reste hors V1, sauf demande séparée après validation terrain.

### Critères d'acceptation

Aucun comportement ajouté sans décision explicite.

### Risques/rollback

Double carte ou ownership incorrect du stem ; phase indépendante et revertable.

### Non traité

A/B synchronisé, rendu automatique Compositeur.

## 13. Phase H — Nettoyage confirmé

### Objectif

Retirer seulement les adaptateurs devenus inutiles après une période de validation.

### Fichiers modifiés

`artifact_store.py`, `artifact_tray.py`, anciens helpers/commentaires et éventuellement stem mort confirmé.

### Tests à écrire avant

Recherche statique des consommateurs, tests de compatibilité MIME/API, tests de démarrage Labo classique/modulaire.

### Implémentation

Supprimer polling local, hash IDs, branches rename physique dangereuses non exposées, commentaires « un seul endroit », alias uniquement lorsqu'aucun appel ne subsiste. Conserver les anciens MIME.

### Critères d'acceptation

Pas de suppression spéculative ; API publique documentée ; suite verte.

### Rollback

Commit isolé exclusivement de nettoyage.

### Non traité

Migration DB, persistance, provenance avancée.

## 14. Ordre de commits recommandé

1. `test(artifacts): verrouiller le cycle de vie actuel`
2. `feat(artifacts): formaliser la durabilite des fichiers`
3. `feat(artifacts): centraliser la creation et les drops entrants`
4. `refactor(artifacts): migrer les producteurs waveform`
5. `refactor(artifacts): migrer les producteurs stems et break`
6. `feat(artifacts): centraliser la preview de session`
7. `feat(artifacts): securiser rename retrait et sauvegarde`
8. `fix(artifacts): rendre les drags de travail non destructifs`
9. `fix(bins): finaliser explicitement MOVE_TO_BIN`
10. `refactor(artifacts): compacter les cartes et labels`
11. `feat(stems): restaurer l'envoi individuel vers artefacts` — seulement si validé
12. `chore(artifacts): retirer les adaptateurs obsoletes confirmes`

Chaque commit doit être vert isolément et ne pas mélanger modèle, comportement destructif et cosmétique.

## 15. Rétrocompatibilité

- `LabArtifact` accepte les anciennes constructions sans `file_durability`.
- `persisted`, `rename_artifact`, `remove`, `save_to_directory` restent temporairement comme alias/adaptateurs.
- Les signaux `artifactUpserted`, `artifactRemoved`, `artifactFileRenamed`, `artifactCreated` restent.
- ARTIFACT_MIME, URL, sample-card, slice historique et DragPayload restent décodés.
- Les valeurs techniques des kinds ne changent pas.
- Les modules classiques et modulaires continuent d'observer le même store.
- Aucun changement de schéma DB ou de données persistées.

## 16. Performances

La cible est 1–100 artefacts. Pas de virtualisation. La suppression du double timer améliore le coût constant. Les refreshs doivent rester unitaires via upsert/remove ; éviter `set_artifacts()` complet hors initialisation. Un avertissement ou compteur peut être envisagé au-delà d'un seuil élevé, sans bloquer.

## 17. Validation manuelle globale

- produire chacun des cinq kinds ;
- ouvrir simultanément Labo classique et module Artefacts ;
- jouer/seek/pause depuis les deux ;
- draguer successivement le même artefact vers chaque module puis Réserve ;
- vérifier qu'il reste présent et jouable ;
- ranger dans une Bin et vérifier déplacement/retrait ;
- renommer la fiche et vérifier que le fichier ne bouge pas ;
- retirer source durable, temporaire non sauvegardé et temporaire sauvegardé ;
- tester collisions save/Bin ;
- fermer/réouvrir seulement la fenêtre puis fermer/redémarrer l'application ;
- tester tailles étroite, moyenne et large.

## 18. Risques transversaux

| Risque | Protection |
|---|---|
| suppression de source durable | durabilité explicite + tests filesystem réels |
| perte d'un temp encore utilisé | clé preview + ownership + ordre mutationnel |
| Bin retire avant échec | retrait uniquement après move confirmé |
| provenance incompatible | adaptation additive, anciens champs conservés |
| deux stores accidentels | `ensure_lab_artifact_store` et test double plateau |
| double player/timer | contrôleur unique sur `AppContext` |
| régression anciens drags | matrice MIME/URL/payload à chaque phase |
| refonte trop large | commits par responsabilité, Réserve/Bins touchés minimalement |

## 19. Stratégie de rollback

- Une phase = un ou plusieurs commits atomiques revertables.
- Les alias historiques permettent de revenir renderer par renderer.
- La durabilité `None` garde l'inférence ancienne.
- En cas d'ambiguïté, conserver carte et fichier est toujours le fallback.
- Le chantier ne touche aucune DB : rollback sans migration de données.
- La refonte visuelle arrive après les changements métier, donc peut être revertée seule.

## 20. Vérification finale obligatoire

| Question | Réponse du plan |
|---|---|
| Drag vers Waveform conserve la carte ? | **Oui.** |
| Drag vers Stem Lab conserve la carte ? | **Oui.** |
| Drag vers Break conserve la carte ? | **Oui.** |
| Drag vers Compositeur conserve la carte ? | **Oui.** |
| Drag vers Réserve conserve la carte ? | **Oui.** |
| Move vers Bin peut retirer la carte ? | **Oui, uniquement après `MOVE_TO_BIN` réussi.** |
| Renommer la fiche peut renommer silencieusement une source durable ? | **Non.** |
| Retirer du plateau peut supprimer silencieusement une source durable ? | **Non.** |
| Un temporaire reste matérialisé pendant son usage ? | **Oui.** Il n'est nettoyé qu'au retrait sûr ou cleanup normal. |
| `LabArtifactStore` reste l'autorité de session ? | **Oui.** |
| Plateau session-only ? | **Oui.** |
| Anciens MIME supportés ? | **Oui.** |
| ARTIFACT → Réserve → SOURCE fonctionnel ? | **Oui.** |
| Preview basée sur player global ? | **Oui.** |
| Deux plateaux cohérents ? | **Oui**, via store et contrôleur partagés. |
| Cinq kinds préservés ? | **Oui.** |
| Provenance moderne mieux conservée au drop ? | **Oui**, via création centralisée et adaptation additive. |
| Graphe de provenance créé ? | **Non.** |
| V1 adaptée à quelques dizaines ? | **Oui**, sans virtualisation prématurée. |

Toutes les réponses sont conformes aux décisions validées. Aucun arbitrage bloquant n'est requis avant la Phase A. L'intégration du stem individuel reste volontairement soumise à une validation distincte en Phase G.

## 21. Point d'arrêt

Ne commencer aucune phase sans validation explicite. La première autorisation attendue doit porter uniquement sur la **Phase A — Verrouillage des comportements**.
