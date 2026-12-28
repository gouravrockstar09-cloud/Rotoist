import nuke
print("version", nuke.NUKE_VERSION_STRING)
try:
    print("nuke.env.nc=", nuke.env.nc)
except Exception as e:
    print("env read err", repr(e))
for nm in ("NeatVideo4","NeatVideo","RSMB","RSMB4","Twist","Monsters","BorisFX"):
    try:
        n = nuke.createNode(nm, inpanel=False); print("CREATED", nm, "->", n.name(), n.Class()); nuke.delete(n)
    except Exception as e:
        print("fail", nm, repr(e))
try: nuke.scriptExit()
except Exception: pass
