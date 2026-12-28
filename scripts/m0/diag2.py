import os, nuke
print("OFX_PLUGIN_PATH=", os.environ.get("OFX_PLUGIN_PATH"))
for nm in ("RotoistProbe","Rotoist","RotoistTest"):
    try:
        n = nuke.createNode(nm, inpanel=False); print("CREATED", nm, "->", n.name(), n.Class()); nuke.delete(n)
    except Exception as e:
        print("fail", nm, repr(e))
try: nuke.scriptExit()
except Exception: pass
