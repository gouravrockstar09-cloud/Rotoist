import os, nuke, sys
print("=== OFX env ===")
for k, v in os.environ.items():
    if "OFX" in k.upper() or "NUKE" in k.upper():
        print(k, "=", v[:200])
print("=== nuke plugin api ===")
print([x for x in dir(nuke) if "PLUGIN" in x.upper()])
try:
    print("nuke.plugins doc:", nuke.plugins.__doc__)
except Exception as e:
    print("doc err", e)
try:
    r = nuke.plugins()
    print("nuke.plugins() ->", type(r), len(r) if hasattr(r, "__len__") else r)
except Exception as e:
    print("nuke.plugins() err:", repr(e))
try:
    r = nuke.plugins(nuke.OFX_PLUGIN if hasattr(nuke, "OFX_PLUGIN") else 0)
    print("ofx plugins ->", r)
except Exception as e:
    print("ofx query err:", repr(e))
# try finding any of our names
for nm in ("RotoistProbe", "Rotoist", "com.vfxtoolset.rotoist.probe"):
    try:
        n = nuke.createNode(nm, inpanel=False)
        print("CREATED:", nm, "->", n.name(), n.Class())
        nuke.delete(n)
    except Exception as e:
        print("create failed:", nm, repr(e))
print("=== ofx plugin dir listing via os ===")
p = os.environ.get("OFX_PLUGIN_PATH", "")
print("listing", p, "->", os.listdir(p) if p and os.path.isdir(p) else "missing")
try:
    nuke.scriptExit()
except Exception:
    pass
