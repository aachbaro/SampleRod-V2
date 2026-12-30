"""French contextual help for the actual native generator parameter model.

Descriptions follow generator_pattern._pattern_params_payload, the generator's
skeleton/post-passes and drum_detector.preview render behavior; not UI guesses.
"""
from textwrap import fill
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QComboBox, QLabel

PARAMETER_HELP = {
    "mode_combo": "Choix du moteur de génération. Classic assemble les hits et leurs passes rythmiques ; Hybrid permet en plus de placer les motifs personnalisés quand Motifs est activé.",
    "profile_combo": "Détermine le budget de transformations par mesure et en fin de mesure. Safe en fait moins, Musical utilise le budget normal, Destructive en autorise davantage et laisse les effets tardifs modifier certaines ancres.",
    "fill_style_combo": "Choisit la famille de fill (variation de fin de mesure). Auto laisse le moteur choisir ; le knob Fill détermine sa probabilité et son ampleur.",
    "bars_spin": "Nombre de mesures de 16 steps chacune, de 1 à 4. Le prochain Generate adapte la longueur du pattern.",
    "target_bpm_spin": "Tempo cible du rendu et de la préécoute, de 40 à 300 BPM. Modifier le BPM recalcule le timing audio, pas le choix des hits.",
    "seed_value": "Graine aléatoire du pattern courant : elle identifie cette génération. Generate choisit une nouvelle graine ; les locks peuvent conserver leurs steps.",
    "energy_slider": "Intensité globale du groove : monte surtout la densité des hats, ghosts, fills et effets, plus légèrement celle des kicks et snares. À forte énergie, Breath est atténué et la vélocité varie davantage.",
    "kick_slider": "Poids des kicks dans les choix rythmiques. Plus haut, le moteur privilégie les grosses caisses et leurs positions structurantes ; cela dépend des kicks disponibles.",
    "snare_slider": "Poids des snares dans le squelette et les backbeats. Une valeur élevée privilégie les caisses claires et leurs variantes disponibles, sans imposer un nombre exact de coups.",
    "hat_slider": "Densité des charlestons dans les subdivisions. Plus haut, davantage de hats et de remplissage entre les temps forts, si le break contient ces hits.",
    "ghost_slider": "Probabilité d'insérer des ghost notes (coups discrets, kick/snare ghost ou ruff). Energy module cette densité ; les ghosts synthétiques peuvent compléter les hits sources.",
    "velocity_slider": "Dispersion aléatoire de la vélocité autour du niveau de chaque famille de hit. Augmenter rend les accents plus contrastés ; Energy contribue aussi à cette dispersion.",
    "swing_slider": "Décale les steps 3, 7, 11 et 15 de chaque mesure dans le rendu audio. À 100 %, le retard atteint 35 % de la durée d'un step, sans déplacer l'ordre des steps.",
    "anti_repeat_slider": "Pénalise la répétition de familles et de slices déjà utilisées à proximité. Plus haut, le moteur cherche des variations ; ce n'est pas le contrôle des répétitions glitch (Rpt dens.).",
    "breath_slider": "Favorise les silences et les espaces entre hits, surtout dans les subdivisions. Une énergie élevée réduit cet effet ; à faible Breath, le moteur préfère un groove plus rempli.",
    "position_slider": "Fidélité à la position rythmique du hit ou de la séquence dans le break source (temps fort, backbeat, contretemps, subdivision). À 0 %, aucun biais ; à 100 %, les positions similaires sont nettement préférées.",
    "sequence_density_slider": "Probabilité de réutiliser une séquence de hits détectée dans le break original plutôt que des hits isolés. À 0 %, aucune séquence réutilisée ; dépend de l'analyse du break et de Seq. max.",
    "motif_density_slider": "Probabilité d'insérer les motifs personnalisés enregistrés dans Motifs, pondérée par leur probabilité de base. Agit seulement en mode Hybrid ; à 0 %, aucun motif personnalisé.",
    "synth_ghost_check": "Autorise la création de ghost notes à partir de hits ordinaires du break lorsque nécessaire. Leur niveau, pitch et durée sont réglés par les quatre bornes et Ghost Gate ci-dessous.",
    "ghost_vel_min_spin": "Borne basse du multiplicateur de volume des ghost notes synthétiques (0 à 1). Le moteur tire une valeur entre Vel min et Vel max.",
    "ghost_vel_max_spin": "Borne haute du multiplicateur de volume des ghost notes synthétiques (0 à 1). Le moteur utilise l'intervalle entre les deux valeurs, quel que soit leur ordre.",
    "ghost_pitch_min_spin": "Borne basse du pitch ajouté aux ghost notes synthétiques, en demi-tons de −24 à +24. Une valeur négative descend la hauteur.",
    "ghost_pitch_max_spin": "Borne haute du pitch des ghost notes synthétiques, en demi-tons de −24 à +24. Le moteur tire au hasard dans l'intervalle min–max.",
    "ghost_gate_slider": "Durée propre aux ghost notes synthétiques, en pourcentage du fragment audio. 0 % désactive cette coupe spéciale ; entre 1 et 99 %, le fragment est raccourci proportionnellement.",
    "fill_slider": "Force des fills : une valeur élevée augmente leur probabilité, élargit la zone de fin de mesure et permet des variantes plus denses. Energy module aussi ce réglage.",
    "repeat_density_slider": "Fréquence des répétitions glitch de hits sur une ou plusieurs cases. Rpt span choisit la longueur de la zone ; Rpt rate règle le nombre de subdivisions répétées.",
    "repeat_span_slider": "Étendue de la zone de répétition glitch, d'une à quatre cases selon la place disponible. Plus haut, les zones longues deviennent plus probables.",
    "repeat_rate_slider": "Probabilité de découper une case répétée en quatre retriggers plutôt qu'en deux (x4 ou x2). Plus haut, davantage de x4 ; la famille de hit influence aussi ce choix.",
    "reverse_slider": "Probabilité d'appliquer la lecture inversée à certains hits après la génération. À 0 %, aucune mutation reverse de ce type ; distinct de Tail Reverse, qui prolonge la fin du son.",
    "kick_roll_density_slider": "Probabilité de déclencher des séries de kicks rapprochés. Plus haut, davantage de rolls dans les zones autorisées par le groove et les contraintes.",
    "kick_roll_span_slider": "Longueur des zones de kick roll. Plus haut, le moteur privilégie des rolls de 4 ou 6 steps plutôt que 2, lorsque la place est disponible.",
    "kick_roll_contrast_slider": "Contraste des accents du kick roll. Augmenter pousse notamment sa vélocité de base d'environ 84 vers 102 sur 127.",
    "snare_stretch_density_slider": "Probabilité de créer des zones de snare stretch : traitement glitch d'une caisse claire prolongée/retriggerée. Plus haut, davantage de zones candidates.",
    "snare_stretch_span_slider": "Longueur souhaitée d'une zone de snare stretch : de 2 à 16 steps, limitée par l'espace réellement disponible et les contraintes rythmiques.",
    "snare_stretch_amount_slider": "Intensité de l'effet de snare stretch. Influence le traitement audio et accentue notamment l'écart de niveau entre la caisse claire et sa fin ; à utiliser avec Stretch et Str. span.",
    "snare_stretch_curve_combo": "Évolution de la vélocité des retriggers de snare stretch : constante, décroissante, croissante ou aléatoire. Modifie la dynamique, pas la longueur de la zone.",
    "pitch_mode_combo": "Méthode de variation de hauteur : Off désactive, Random choisit des valeurs, Sequence parcourt une liste et Curve dessine une évolution. Amount dose le déplacement en demi-tons.",
    "pitch_scope_combo": "Familles de hits auxquelles appliquer le pitch. Snare inclut les ruffs ; Snare+Clap ajoute les claps ; All pillar inclut aussi les kicks ; All cible tous les hits admissibles (silences, reverses et certaines queues de stretch exclus).",
    "pitch_scale_combo": "Gamme utilisée pour choisir/quantifier le pitch en Random et Curve. La séquence manuelle utilise directement ses valeurs de demi-tons, sans cette quantification.",
    "pitch_root_combo": "Note fondamentale de la gamme de pitch (C à B), pour Random et Curve. Décale l'ensemble des hauteurs autorisées ; n'agit pas sur la séquence manuelle.",
    "pitch_range_min_spin": "Borne basse du pitch aléatoire, en demi-tons de −24 à +24. Random choisit dans la gamme dans cet intervalle.",
    "pitch_range_max_spin": "Borne haute du pitch aléatoire, en demi-tons de −24 à +24. Random utilise l'intervalle min–max, quel que soit leur ordre.",
    "pitch_sequence_input": "Liste cyclique de déplacements en demi-tons, séparés par des virgules (ex. 0, 3, −2, 7). Mode Sequence uniquement ; Rate détermine quand passer à la valeur suivante.",
    "pitch_rate_combo": "Fréquence de changement de pitch : chaque hit ciblé, chaque groupe de deux hits ciblés ou chaque mesure. En mode Curve, elle définit les groupes dans lesquels la courbe se déploie.",
    "pitch_curve_combo": "Forme du mouvement de pitch en mode Curve : ascendant, descendant, en cloche ou en creux. Les valeurs sont quantifiées selon Scale et Root.",
    "pitch_curve_min_spin": "Borne basse de la courbe de pitch, en demi-tons de −12 à +12. Utilisée seulement dans le mode Curve.",
    "pitch_curve_max_spin": "Borne haute de la courbe de pitch en demi-tons de −12 à +12. La courbe évolue entre les deux bornes, puis Amount dose l'écart.",
    "pitch_amount_slider": "Dose globale du pitch de tous les modes actifs : 0 % annule les déplacements, 100 % applique la valeur de demi-tons calculée sans réduction.",
    "gate_slider": "Durée de chaque hit au rendu, en proportion de sa durée normale (minimum effectif 5 %). Une valeur basse raccourcit les hits ; le snare stretch suit son traitement propre. Tail peut prolonger les fins. Modifiable pendant la lecture sans régénérer le pattern.",
    "mono_choke_check": "Limite le rendu à un son à la fois : un nouveau hit coupe la queue du précédent. Désactivé, les sons peuvent se chevaucher. Modifiable pendant la lecture sans régénérer le pattern.",
    "tail_mode_combo": "Traitement des fins de hits pendant le rendu. Cut garde la durée calculée ; Reverse prolonge avec la lecture inversée, Ping-pong alterne inverse/avant jusqu'au hit suivant. Modifiable pendant la lecture sans régénérer le pattern.",
    "sequence_max_len_spin": "Nombre maximal de hits d'une séquence originale réutilisable (1 à 8 dans l'interface, le moteur utilise au moins 2). Ne change pas la longueur totale du pattern. Pris en compte au prochain Generate, sans modifier la boucle actuelle.",
    "sequence_role_lock_check": "Contraint les séquences réutilisées à une zone rythmique compatible avec leur rôle d'origine. Désactiver permet davantage de combinaisons libres ; dépend de Sequences. Pris en compte au prochain Generate, sans modifier la boucle actuelle.",
    "motif_length_spin": "Longueur du motif personnalisé en steps (4 à 8). Les cases au-delà de cette longueur ne participent pas au motif.",
    "motif_name_input": "Nom lisible du motif sauvegardé. Il sert à le retrouver dans la liste et n'a pas d'effet sur le son.",
    "motif_base_prob_spin": "Probabilité de base de ce motif, de 0 à 100 %. Elle est ensuite multipliée par Motifs et modulée par le contexte rythmique, l'énergie et Anti-rpt.",
    "motif_role_combo": "Rôle rythmique du motif : il influence les positions et zones où Hybrid essaie de le placer (groove, fill, cadence ou anticipation).",
    "motif_add_button": "Enregistre le motif préparé pour le réutiliser dans de futurs patterns Hybrid. Il faut au moins un type de hit marqué.",
    "generate_button": "Génère un nouveau pattern avec les réglages actuels, en conservant les steps verrouillés et en tenant compte des ancres. Les variations suivent la nouvelle graine aléatoire.",
    "preview_button": "Écoute le pattern généré, ou la plage de steps sélectionnée, en boucle. Utilise le BPM et les paramètres de rendu actuels.",
    "stop_button": "Arrête la préécoute ou empêche la lecture d'un rendu de préécoute encore en préparation. La sélection du pattern est conservée.",
    "render_button": "Rend le pattern complet en fichier audio temporaire et l'ajoute aux artefacts de l'atelier. Pour une plage seule, sélectionner par clic gauche ou glissement gauche, puis cliquer droit sur ses numéros et choisir Exporter la boucle.",
    "motifs_table": "Liste des motifs enregistrés : nom, suite des steps, rôle et probabilité de base. Utilisés par Hybrid lorsque Motifs est supérieur à 0 %.",
}

CHOICE_HELP = {
    "mode_combo": {"classic":"Génère le groove à partir des hits et des passes rythmiques classiques.","hybrid":"Autorise aussi les motifs personnalisés, en complément des hits et passes rythmiques."},
    "profile_combo": {"safe":"Budget réduit de transformations par mesure et fin de mesure.","musical":"Budget intermédiaire ; les ancres sont réappliquées après les effets.","destructive":"Budget accru ; les stretches et reverses sont appliqués après la réapplication des ancres."},
    "fill_style_combo": {"auto":"Le moteur choisit selon la force du fill et le contexte.","ghost_hat":"Variation légère mêlant ghosts et hats.","ruff":"Variation autour des ruffs de caisse claire.","crash_open":"Accent de fin de mesure avec crash ou charleston ouvert.","double_kick":"Variation avec double coup de kick.","dense":"Fill plus chargé, avec une zone potentiellement plus longue.","perc_burst":"Rafale de percussions, selon les hits disponibles.","kick_snare_alternance":"Alternance de kicks et snares dans la zone de fill.","silence_drop":"Crée un espace de silence dans la fin de mesure."},
    "tail_mode_combo": {"cut":"Conserve la durée calculée, sans répétition de queue.","reverse":"Prolonge avec des copies inversées et fondu enchaîné si nécessaire.","ping_pong":"Prolonge en alternant copie inversée et normale, avec fondu enchaîné."},
    "pitch_mode_combo": {"off":"Aucun mouvement de pitch.","random":"Tire une hauteur dans la gamme et l'intervalle choisis.","sequence":"Parcourt cycliquement les demi-tons de la liste Sequence.","curve":"Suit une courbe et quantifie les hauteurs sur la gamme."},
    "pitch_scope_combo": {"snare":"Snares et ruffs.","snare+clap":"Snares, ruffs et claps.","all_pillar":"Kicks, snares, ruffs et claps.","all":"Tous les hits admissibles, hors silence, reverse et certaines queues de stretch."},
    "pitch_scale_combo": {"chromatic":"Les douze demi-tons.","minor":"Gamme mineure naturelle.","major":"Gamme majeure.","pentatonic":"Cinq notes : 0, 2, 4, 7, 9 demi-tons.","diminished":"Huit notes alternant tons et demi-tons."},
    "pitch_rate_combo": {"every_hit":"Un groupe par hit ciblé.","every_2":"Un groupe pour deux hits ciblés successifs.","every_bar":"Un groupe par mesure de 16 steps."},
    "pitch_curve_combo": {"up":"Du bas vers le haut.","down":"Du haut vers le bas.","bell":"Monte puis redescend.","inv_bell":"Descend puis remonte."},
    "snare_stretch_curve_combo": {"flat":"Vélocité constante.","decay":"Atténuation progressive.","crescendo":"Montée progressive.","random":"Variations aléatoires de vélocité."},
    "motif_role_combo": {"groove":"Figure rythmique de groove.","fill":"Variation de fin de mesure.","cadence":"Figure de résolution/cadence.","anticipation":"Figure d'anticipation rythmique."},
}
TAB_HELP = {
    "Groove":"Densité, placement et dynamique des hits, séquences originales et ghosts synthétiques.",
    "Variations":"Fills, retriggers, reverse, kick rolls et snare stretch appliqués au pattern.",
    "Pitch":"Transposition des hits par tirage, séquence ou courbe, avec gamme et amplitude.",
    "Rendu":"Durée des hits, chevauchement, traitement des queues et contraintes de réutilisation des séquences.",
    "Motifs":"Créer et enregistrer des motifs rythmiques personnalisés utilisables en mode Hybrid.",
}

def _wrapped(text):
    return fill(text, width=74, break_long_words=False, break_on_hyphens=False)


def apply_generator_tooltips(widget):
    for name, description in PARAMETER_HELP.items():
        control = getattr(widget,name,None)
        if control is None: continue
        if name.endswith("_slider"):
            description += " Glisser verticalement pour ajuster, double-clic pour réinitialiser."
        tip = _wrapped(description)
        control.setToolTip(tip)
        # Both the parameter and its compact adjacent caption/number offer
        # help. Do not blanket-label a common ancestor with unrelated help.
        parent = control.parentWidget()
        if parent is not None:
            labels = [label for label in parent.findChildren(QLabel, options=Qt.FindChildOption.FindDirectChildrenOnly) if label is not control]
            if parent.objectName()=="KnobCell" or (len(labels)==1 and labels[0].objectName() in {"BreakGeneratorFieldLabel","KnobLabel"}):
                for label in labels: label.setToolTip(tip)
        if isinstance(control,QComboBox):
            options = CHOICE_HELP.get(name,{})
            for i in range(control.count()):
                detail = options.get(control.itemData(i), description)
                control.setItemData(i,_wrapped(detail),Qt.ItemDataRole.ToolTipRole)
            def refresh_combo(_index=0,c=control,base=description,details=options):
                detail = details.get(c.currentData())
                c.setToolTip(_wrapped(base + (" Actuellement : " + detail if detail else "")))
            control.currentIndexChanged.connect(refresh_combo)
            refresh_combo()
    for combo_name, chips_name in (("mode_combo","mode_chips"),("profile_combo","profile_chips")):
        combo = getattr(widget,combo_name,None); chips = getattr(widget,chips_name,None)
        if combo is None or chips is None: continue
        for i, button in enumerate(chips.buttons):
            button.setToolTip(_wrapped(CHOICE_HELP[combo_name][combo.itemData(i)]))
        for label in chips.parentWidget().findChildren(QLabel,options=Qt.FindChildOption.FindDirectChildrenOnly):
            label.setToolTip(_wrapped(PARAMETER_HELP[combo_name]))
    for i, button in enumerate(widget.motif_step_buttons):
        button.setToolTip(_wrapped(f"Step {i+1} du motif : cliquer pour cycler entre libre, kick, snare, hat, ghost et silence. Le type choisi sert d'ancre lors du placement Hybrid."))
    for label in widget.findChildren(QLabel):
        if label.text().strip().rstrip(":").strip() == "Steps" and not label.toolTip():
            label.setToolTip(_wrapped("Les cases définissent les types de hits du motif. Cliquer sur une case pour choisir une famille ou laisser le step libre."))
    tabs = widget.tab_widget
    for i in range(tabs.count()):
        tip = _wrapped(TAB_HELP[tabs.tabText(i)])
        tabs.tabBar().setTabToolTip(i,tip)
        if hasattr(tabs,"_groups"): tabs._groups[i][2].setToolTip(tip)

    def refresh_motif_actions():
        table = widget.motifs_table
        for row in range(table.rowCount()):
            action = table.cellWidget(row,4)
            if action is not None:
                action.setToolTip("Retirer ce motif de la liste des motifs enregistrés.")
    widget.motifs_table.model().rowsInserted.connect(lambda *_: QTimer.singleShot(0,refresh_motif_actions))
    QTimer.singleShot(0,refresh_motif_actions)
