import nuke
r = nuke.plugins(nuke.REGISTERED)
print("registered ops:", len(r))
for x in r:
    if any(k in x.lower() for k in ("neat","rsmb","monster","boris","rotoist","ofx","twist","sapphire")):
        print("  REG:", x)
try: nuke.scriptExit()
except Exception: pass
