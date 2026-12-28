import nuke
def tryc(nm):
    try:
        n=nuke.createNode(nm, inpanel=False); print("CREATED", nm, "->", n.name(), n.Class()); nuke.delete(n); return True
    except Exception as e:
        print("fail", nm, repr(e)); return False
print("dir node/plugin funcs:", [x for x in dir(nuke) if any(k in x.lower() for k in ("command","plugin","nodeclass","getnode"))][:40])
for t in ("info commands *Rotoist*", "info commands RSMB*", "info commands OFX*"):
    try: print("tcl:", t, "=>", nuke.tcl(t)[:500])
    except Exception as e: print("tcl err", t, repr(e))
for nm in ("RotoistProbe","OFXcom.vfxtoolset.rotoist.probe_v0","OFXcom.vfxtoolset.rotoist.probe","OFXcom.vfxtoolset.rotoist.probe0","Rotoist Probe","RotoistProbe_v0"):
    tryc(nm)
try: nuke.scriptExit()
except Exception: pass
