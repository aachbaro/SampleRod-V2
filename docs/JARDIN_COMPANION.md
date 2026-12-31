# Compagnon Jardin intégré (appairage PC ↔ téléphone)

## Essai (aucun accès automatique par défaut)
- Ouvrir SampleRod, Préférences → Jardin. Créer un QR temporaire et le scanner
  dans le navigateur depuis le téléphone déjà connecté à Jardin. L'identifiant
  du PC seul est stocké, chiffré par DPAPI utilisateur Windows. Le secret
  n'est jamais dans le QR, jamais dans les journaux. Révoquer depuis Jardin ou
  avec « Dissocier ».
- Choisir le **même dossier racine** que l'ancien compagnon. La page n'utilise
  ni ne lit son jeton personnel ; une autre bibliothèque est bloquée.
- Actualiser l'aperçu. « Envoyer les nouveautés » n'envoie que les nouveaux
  fichiers compatibles stabilisés ; le protocole de blobs du compagnon est
  réutilisé avec reprise des gros fichiers. Identifiants déterministes et
  lots de 100 rendent les relances après interruption idempotentes.
- Opt-in : envoi au lancement et toutes les deux minutes, hors enregistrement.
  L'option distincte au démarrage Windows lance l'application normale à
  l'ouverture de session utilisateur ; le verrou existant évite les doublons.
  Elle est désactivée tant que l'utilisateur ne l'active pas. Pas de service
  système, aucune fenêtre de capture démarrée automatiquement.
- Opt-in distinct : autoriser REC depuis Jardin. La destination est le
  dossier sélectionné dans le widget REC normal, sans rétro-capture implicite.
  Le PC ne confirme que lorsque le worker réel a répondu ; les commandes
  expirées, répétées ou interrompues ne relancent pas de prise. La révocation
  ou la désactivation du contrôle ne stoppe pas une prise en cours.
- Les décisions distantes, collisions, changements/suppressions locaux ou
  états de récupération suspendent tout nouvel envoi. Le compagnon intégré
  ne touche jamais au catalogue SQL ni aux fichiers locaux existants. Un
  aperçu est affiché avant application. Pour appliquer les décisions risquées,
  fermer SampleRod et utiliser le compagnon historique à jour (aperçu, choix,
  sauvegarde et récupération). L'intégration de cette dernière opération
  est un chantier distinct ; aucun ACK ni snapshot historique automatique.
- Le serveur doit supporter /api/companion/... avec droit JardinDevice, et
  le nouvel endpoint /api/companion/sync/append/. Aucun listener LAN/public.
- La première version n'initialise pas une bibliothèque serveur vide : cette
  opération nécessite le propriétaire. Une bibliothèque déjà synchronisée,
  comme celle d'Adam, peut être utilisée sans nouvelle copie initiale.
