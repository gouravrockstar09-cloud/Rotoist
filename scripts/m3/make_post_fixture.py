#!/usr/bin/env python3
"""Rotoist M3 — prepare fixtures before the Nuke suite (run with tools\\refenv\\Scripts\\python.exe):
  * cache/Rotoist/m3/post/mask_clean.png / mask_dirty.png   (hint mask + injected speckles and holes)
  * cache/Rotoist/m3/ocio/cct/plate.000000.exr              (plate_2k frame 0 converted scene_linear -> ACEScct via CLI)
"""
import os
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXE = os.path.join(ROOT, "build", "core", "bin", "Release", "rotoist_cli.exe")
OIIOTOOL = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "tools", "openimageio", "oiiotool.exe")
OIIO_BIN = os.path.join(ROOT, "third_party", "vcpkg_installed", "x64-windows", "bin")
M0 = os.path.join(ROOT, "cache", "Rotoist", "m0", "ck_test")
M3 = os.path.join(ROOT, "cache", "Rotoist", "m3")
OCIO_CFG = os.path.join(ROOT, "config", "ocio", "studio-config-v4.0.0_aces-v2.0_ocio-v2.5.ocio")


def main():
    post = os.path.join(M3, "post")
    os.makedirs(post, exist_ok=True)
    env = dict(os.environ)
    env["PATH"] = OIIO_BIN + os.pathsep + env.get("PATH", "")
    hint_png = os.path.join(post, "hint0.png")
    subprocess.run([OIIOTOOL, os.path.join(M0, "hint_2k", "hint.000000.exr"), "--ch", "Y", "-d", "uint16", "-o", hint_png],
                   check=True, capture_output=True, env=env)
    m = np.asarray(Image.open(hint_png), dtype=np.float32) > 32767
    Image.fromarray((m.astype(np.uint8) * 255)).save(os.path.join(post, "mask_clean.png"))
    dirty = m.copy()
    for (x, y, s) in ((80, 120, 2), (1600, 200, 3), (300, 900, 2), (1750, 960, 4)):
        dirty[y:y + s, x:x + s] = True
    ys, xs = np.where(m)
    cy, cx = int(ys.mean()), int(xs.mean())
    dirty[cy - 3:cy + 3, cx - 3:cx + 3] = False
    dirty[cy + 40:cy + 45, cx + 20:cx + 26] = False
    Image.fromarray((dirty.astype(np.uint8) * 255)).save(os.path.join(post, "mask_dirty.png"))
    print("post fixtures ok: clean fg px %d, dirty fg px %d" % (int(m.sum()), int(dirty.sum())))

    ocio = os.path.join(M3, "ocio")
    lin, cct = os.path.join(ocio, "lin"), os.path.join(ocio, "cct")
    os.makedirs(lin, exist_ok=True)
    os.makedirs(cct, exist_ok=True)
    src = os.path.join(M0, "plate_2k", "plate.000000.exr")
    dst_lin = os.path.join(lin, "plate.000000.exr")
    shutil.copyfile(src, dst_lin)
    r = subprocess.run([EXE, "ocio", "convert", dst_lin, os.path.join(cct, "plate.000000.exr"),
                        "--from", "scene_linear", "--to", "ACEScct", "--config", OCIO_CFG, "--bits", "32"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit(1)
    print("ocio fixture ok:", os.path.join(cct, "plate.000000.exr"))


if __name__ == "__main__":
    main()
