"""Rotoist for Nuke — Nodes > Rotoist menu (auto-loaded from ~/.nuke/Rotoist via the marked init.py line)."""
import nuke

try:
    import rotoist_nuke
    import rotoist_simple

    _nodes = nuke.menu("Nodes")
    # The OFX engine plugin also registers under grouping "Rotoist"; addMenu returns that existing menu when present.
    # addCommand with the same name ("Rotoist") replaces the old complex-node command with the new simple workflow node
    # (do NOT remove() the OFX menu item: Nuke 17.1 can crash in its GUI menu handling).
    _m = _nodes.addMenu("Rotoist")
    _m.addCommand("Rotoist", "import rotoist_simple; rotoist_simple.create()")
    _m.addCommand("Select objects...", "import rotoist_simple; rotoist_simple.select_objects_selected()")
    _m.addSeparator()
    _m.addCommand("Unload CorridorKey", rotoist_nuke.unload_corridorkey)
    _m.addCommand("Set CorridorKey backend...", rotoist_nuke.set_corridorkey_backend)
    _m.addSeparator()
    _m.addCommand("Open logs", rotoist_nuke.open_logs)
    _m.addCommand("Open program cache", rotoist_nuke.open_cache)
    _m.addCommand("About Rotoist...", rotoist_nuke.diagnostics)
    nuke.tprint("[Rotoist] Nodes > Rotoist menu loaded")
except Exception as _exc:  # never break Nuke start-up
    nuke.tprint("[Rotoist] menu not loaded: %s" % _exc)
