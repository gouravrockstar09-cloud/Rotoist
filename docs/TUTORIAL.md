# Rotoist Picture Tutorial

A visual, end-to-end walkthrough of Rotoist in Nuke 17.1: add the node, select an object or key a
green/blue screen, review the automatic plan, bake, and bring the mattes back into your comp.

> **All screenshots and example images in this tutorial use generated random-shape demo clips.**
> No project frames or client footage are used. The demo plates are made only for illustration;
> the same workflow applies to your own plate.

![Example random green-screen plate used for the tutorial](images/tutorial/example_greenscreen.png)

*Example demo plate (generated random shapes on a green screen).*

---

## 1. Add Rotoist and set the cache folder

1. In Nuke, create a `Read` for your plate (or connect any Nuke graph output).
2. Choose **Nodes > Rotoist > Rotoist**, or create the `Rotoist` node from the toolbar.
3. Connect the plate to the Rotoist node's input.
4. In the **Rotoist** tab, set **cache folder**. Rotoist creates everything under this folder:
   `plate/`, `analysis/`, `work/`, `out/`, `logs/`. No output pattern or format knobs are needed.
5. Set the **frame range** (`from input` copies the connected clip's range; `in/out` uses the Viewer
   timeline range).

![Rotoist node properties](images/tutorial/01-node-panel.png)

**Main controls in the Rotoist tab**

| Control | What it does |
|---|---|
| **cache folder** + `open` | Required working folder. All caches, selection data and mattes live here. |
| **Select objects.** | Opens the Selector window (object selection, keying/hint mode, and the automatic plan). |
| **chroma keyer** | `Auto (detect)` asks when a green/blue screen is found. Manual choices: `CorridorKey (key screen)`, `CorridorKey + chroma hint`, `CorridorKey + subject hint`, `Separate mattes`. |
| **quality** | `Rough` / `Standard` / `Best` — your expectation only; Rotoist picks the refiner settings per object. |
| **preview matte** | Which cached result the node shows (`Combined` or a specific object). |
| **Run Rotoist** / **Cancel** | Starts or stops the bake. Cached frames are kept for resume. |
| **start fresh** | Ignores cached plate/engine frames and bakes from scratch. |
| **Create Reads** | Builds/updates a root-level AOV reader Group beside the node with every available matte as a layer. |
| **Progress** tab | Live progress, per-object state, elapsed/ETA, Cancel, and Open cache/logs/viewer. |

---

## 2. Select objects

Click **Select objects.** The Selector window opens on the current Viewer frame (or the saved
reference frame of an existing selection).

![Selector window with auto-detected candidates](images/tutorial/02-selector-objects.png)

1. **Auto-detect** runs when the window opens. Candidate objects appear in the list on the right;
   the selected candidate is highlighted in yellow on the canvas.
2. Click **Add selected candidate** (or double-click a candidate) to add it to the selected-objects
   table. You can rename the label/type in the table if needed.
3. Need a different region? Use **Click** or **Box** on the canvas. With an object selected,
   **Shift+click** adds a refinement point and **Alt+click** subtracts one.
4. Use the mouse wheel to zoom, middle/right-drag to pan, and `F` to fit the image.
5. Choose the output(s) you need:
   - **Combined matte** — one union matte of all selected objects;
   - **Separate matte for each object** — one sequence per object (both can be checked).
6. Click **Next: Quality →**.

*Tip: a new selection uses the current Viewer frame; to work on another frame, change the
reference frame at the top of the Selector first.*

---

## 3. Review the automatic quality plan

Step 2 shows the auto-chosen pipeline for each object and the expected outputs.

![Selector plan page](images/tutorial/03-selector-plan.png)

1. Pick **Quality**: `Rough`, `Standard`, or `Best`.
2. Read the plan table: object, type, chosen pipeline, reason, and output files. Rotoist may run a
   short automatic preset probe for `Standard`/`Best`; there are no manual tuning controls.
3. Choose one:
   - **Save selection** — stores the selection/plan and closes the window; press **Run Rotoist** on
     the node when ready.
   - **Start Bake** — saves and starts the bake immediately.

While baking, open the node's **Progress** tab to see the current phase/object, progress bar,
elapsed/ETA and logs. You can **Cancel** at any time; the next **Run Rotoist** resumes from cached
frames unless **start fresh** is checked.

---

## 4. Keying a green/blue screen

For a green/blue screen plate, Rotoist detects the screen in the Selector and offers **Key the
screen (CorridorKey)** or **Separate mattes (select objects)**.

![Selector keying mode with subject hint review](images/tutorial/04-selector-subject-hint.png)

1. Choose **Key the screen (CorridorKey)**. The object tools are disabled; the output is a combined
   keying matte.
2. Pick a **CorridorKey hint** mode in the banner:
   - **No hint** — plain CorridorKey screen keying;
   - **Chroma hint** — per-frame rough foreground hint from the detected screen colour;
   - **Subject hint** — per-frame rough **full-foreground** hint (everything that is not screen:
     character, door, props, set), with object-verified blue/green reflections on foreground
     surfaces protected.
3. With **Subject hint**, review the seed frame in the right-hand panel:
   - **Suggested frames** list and **Analyze frame** let you preview the hint on another frame;
   - **Re-detect foreground hint** rebuilds the preview on the current seed frame;
   - the mask overlay shows white = foreground to keep, black = screen to remove;
   - **Click / Box / Shift+Add** on the reflection or foreground region adds it to the tracked
     protection mask used by the bake (use this when a reflection on a door/set needs protecting).
4. Confirm/save the seed and click **Next: Quality →**, then **Start Bake**.

Rotoist automatically detects the frames that actually contain the screen and keys only that
keying range. Each hint + quality combination is preserved as its own output variant under
`out/keying/<hint>_<quality>/`, so trying another hint never overwrites an earlier bake.

> Example blue-screen demo plate (generated random shapes):
>
> ![Example random blue-screen plate](images/tutorial/example_bluescreen.png)

---

## 5. Outputs and Create Reads

Everything is stored under your **cache folder**:

```
<cache>/
  plate/                         cached plate frames
  analysis/                      reference frame, selection, plan, keying range, hints
  work/                          engine caches, job manifests, AOV bundle
  out/combined/                  object workflow: combined matte (if requested)
  out/objects/                   object workflow: one sequence per object (if requested)
  out/keying/<hint>_<quality>/   keying workflow: preserved matte per hint + quality
  logs/                          logs for troubleshooting
```

- **Preview**: the node's `preview matte` selects what the Group outputs to the Viewer.
- **Create Reads**: creates/updates a root-level reader Group (`Read_<node>_Mattes`) with a
  multi-layer AOV bundle containing every available matte as an RGBA layer, plus a backdrop beside
  the node. Add a **Shuffle** node after the reader to extract any layer (for example compare
  chroma-hint and subject-hint keying variants). **Create Reads** is repeatable and is refreshed
  automatically after a successful Run.

---

## 6. Quick reference

| Goal | Steps |
|---|---|
| Object matte | Connect plate → cache folder → **Select objects.** → add/click/box objects → **Next** → choose **Combined** and/or **Separate** → **Save selection** → **Run Rotoist**. |
| Green/blue screen key | **chroma keyer** = `CorridorKey (key screen)` / `CorridorKey + chroma hint` / `CorridorKey + subject hint` → **Run Rotoist** (or open Selector to review the hint and plan first). |
| Reflection on a door/set with subject hint | Use **Subject hint**, review the seed frame, **Add** the reflection region on the foreground preview if needed, then bake. |
| Resume after cancel/error | Press **Run Rotoist** again (keep **start fresh** unchecked). |
| Fresh bake | Tick **start fresh**, then **Run Rotoist**. |
| Bring mattes back into Nuke | **Create Reads**, then connect/shuffle the reader Group's AOV layers. |

For full installation, CLI, model and troubleshooting details see [README.md](../README.md) and
[USER_GUIDE.md](USER_GUIDE.md).
