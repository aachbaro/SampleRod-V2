# -----------------------------------------------------------------------------
# ROLE DANS L'ARCHITECTURE
# - Enregistre les TYPES de modules concrets dans un ModuleRegistry.
# - Point unique ou l'on branche un outil existant (widget autonome) dans
#   l'atelier modulaire, via une factory.
#
# AJOUTER UN MODULE
# - Ecrire une factory(ctx) -> QWidget (ctx : app_context, directory_service,
#   window_manager) et l'enregistrer avec un ModuleType.
#
# LIENS CLES
# - frontend/reserve/reserve_pane.py : ReservePane (1er module branche)
# -----------------------------------------------------------------------------

from __future__ import annotations

from .module_registry import ModuleRegistry, ModuleType


def _reserve_factory(ctx):
    # Import local : evite de charger les modules lourds tant qu'aucune
    # instance n'est creee (et allege les tests unitaires du manager).
    from frontend.reserve.reserve_pane import ReservePane

    return ReservePane(
        directory_service=ctx.directory_service,
        app_context=ctx.app_context,
    )


def _waveform_factory(ctx):
    from .waveform_module import WaveformModule

    return WaveformModule(ctx.app_context)


def _stems_factory(ctx):
    from frontend.labo.stem_separator_tool import StemSeparatorToolWidget

    return StemSeparatorToolWidget(ctx.app_context)


def _break_factory(ctx):
    from .break_module import BreakModule

    return BreakModule(ctx.app_context)


def _composer_factory(ctx):
    from .composer_module import ComposerModule

    return ComposerModule(ctx.app_context)


def _bins_factory(ctx):
    from PySide6.QtCore import QSettings
    from frontend.labo.bins_panel import LaboBinsPanel

    panel = LaboBinsPanel(ctx.app_context, QSettings("SampleRod", "Main"))
    # La fenetre du module affiche deja "Bins" dans sa barre de titre.
    panel.set_title_visible(False)
    panel.setContentsMargins(10, 8, 10, 10)
    return panel


def _artifacts_factory(ctx):
    from .artifact_module import ArtifactModule

    return ArtifactModule(ctx.app_context)


def _settings_factory(ctx):
    from frontend.settings_gui.settings_panel import SettingsPanelWidget

    # Le gestionnaire debloque la section "Atelier modulaire" (quadrillage).
    from frontend.settings_gui.jardin_companion_settings import attach_jardin_settings
    return attach_jardin_settings(
        SettingsPanelWidget(ctx.app_context, window_manager=ctx.window_manager), ctx.app_context)


def build_default_registry() -> ModuleRegistry:
    """Registre des modules disponibles dans l'atelier modulaire (v1)."""
    registry = ModuleRegistry()
    registry.register(
        ModuleType(
            type_id="reserve",
            label="Reserve",
            category="RESERVES",
            icon="folder",
            factory=_reserve_factory,
            default_title="Reserve principale",
            multi=True,
        )
    )
    registry.register(
        ModuleType(
            type_id="waveform",
            label="Waveform",
            category="WAVEFORMS",
            icon="wave",
            factory=_waveform_factory,
            default_title="Waveform",
            multi=True,
        )
    )
    registry.register(
        ModuleType(
            type_id="stems",
            label="Stem Lab",
            category="STEM LABS",
            icon="layers",
            factory=_stems_factory,
            default_title="Stem Lab",
            multi=True,
        )
    )
    registry.register(
        ModuleType(
            type_id="break",
            label="Break",
            category="BREAKS",
            icon="stack",
            factory=_break_factory,
            default_title="Break",
            multi=True,
        )
    )
    registry.register(
        ModuleType(
            type_id="composer",
            label="Compositeur",
            category="COMPOSITEURS",
            icon="music",
            factory=_composer_factory,
            default_title="Compositeur",
            multi=True,
        )
    )
    registry.register(
        ModuleType(
            type_id="bins",
            label="Bins",
            category="BINS",
            icon="box",
            factory=_bins_factory,
            default_title="Bins",
            multi=False,
        )
    )
    registry.register(
        ModuleType(
            type_id="artifacts",
            label="Artefacts",
            category="ARTEFACTS",
            icon="box",
            factory=_artifacts_factory,
            default_title="Artefacts",
            multi=False,
            workspace_creatable=False,
            renamable=False,
            duplicable=False,
            closable=False,
        )
    )
    registry.register(
        ModuleType(
            type_id="settings",
            label="Parametres",
            category="PARAMETRES",
            icon="settings",
            factory=_settings_factory,
            default_title="Parametres",
            multi=False,
            workspace_creatable=True,
            renamable=False,
            duplicable=False,
            closable=True,
        )
    )
    return registry
