from __future__ import annotations

import os
from collections.abc import Callable


def _path_key(path: str | None) -> str:
    if not path:
        return ""
    return os.path.normcase(os.path.normpath(os.path.abspath(str(path))))


def release_playback_for_mutation(
    app_context,
    *,
    path: str | None = None,
    sample_id: int | None = None,
    local_stop: Callable[[], object] | None = None,
) -> bool:
    """Libère les lecteurs qui utilisent la matière avant une mutation I/O.

    La correspondance se fait par id ou chemin normalisé. Une mutation sur B
    ne coupe donc pas une lecture indépendante de A.
    """
    released = False
    if callable(local_stop):
        local_stop()
        released = True

    player = getattr(app_context, "audio_player", None)
    if player is None:
        return released

    target_path = _path_key(path)
    current_path = _path_key(getattr(player, "current_sample_path", "") or "")
    current_id = getattr(player, "current_sample_id", None)
    id_matches = False
    if sample_id is not None and current_id is not None:
        try:
            id_matches = int(sample_id) == int(current_id)
        except (TypeError, ValueError):
            pass
    path_matches = bool(target_path and current_path and target_path == current_path)
    if not (id_matches or path_matches):
        return released

    clear = getattr(player, "clear_audio", None) or getattr(player, "stop_playback", None)
    if callable(clear):
        clear()
        released = True

    # Les contrôleurs partagés constatent immédiatement la libération et
    # nettoient leurs états/renderers sans créer de deuxième autorité audio.
    for name in ("reserve_preview", "artifact_preview"):
        sync = getattr(getattr(app_context, name, None), "sync_now", None)
        if callable(sync):
            sync()
    return released
