# Floor plan → walkthrough video

A Claude skill that turns a floor plan into a photoreal walkthrough video:

1. **Rebuild in 3D.** Claude reads the plan and rebuilds it in Blender, then returns a preview.
2. **Camera path.** Draw one line over the plan. The camera flies along it at 1.5 m and slows down in every room.
3. **Photoreal stills.** One image per room, all in the same materials. Use a style command or drop in your own references.
4. **Walkthrough.** Higgsfield Seedance 2.5 follows the camera path, using the stills as its start and end frames.

## What's in this repo

```
.claude/
  skills/floor-plan-walkthrough/
    SKILL.md                      the workflow Claude follows
    styles.md                     material presets
    scripts/floorplan_to_blender.py   plan.json → walls/doors/windows + camera path + renders
    examples/sample_plan.json
  commands/
    walkthrough.md                /walkthrough <plan> [style]
    brutalist.md japandi.md scandi.md art-deco.md coastal.md
```

## Install

### 1. Connect Higgsfield (required for steps 3–4, optional for 1–2)
In Claude, open **Settings → Connectors** and add **Higgsfield**. This also gives you a hosted, free Blender (Higgsfield "3D Jutsu"), so you don't need Blender on your computer.

### 2. Add the skill

- **Claude Code**: clone this repo and run `claude` inside it. The skill and the slash commands load automatically. To use them in every project, copy `.claude/skills/floor-plan-walkthrough` to `~/.claude/skills/` and `.claude/commands/*` to `~/.claude/commands/`.
- **Claude app (claude.ai / desktop / Cowork)**: zip the `floor-plan-walkthrough` folder (`cd .claude/skills && zip -r floor-plan-walkthrough.zip floor-plan-walkthrough`), then upload it under **Settings → Capabilities → Skills**. In the app, type "japandi walkthrough" instead of `/japandi`.

### 3. Optional: use your own Blender instead of the hosted one
1. Install Blender 4.x or 5.x and [`uv`](https://docs.astral.sh/uv/).
2. Install the Blender MCP add-on (`addon.py` from github.com/ahujasid/blender-mcp) in Blender → Preferences → Add-ons, then click **Connect** in the sidebar.
3. Run `claude mcp add blender -- uvx blender-mcp` (or add it to the desktop app's MCP config).

You can also run the builder without Claude:
```
blender -b -P .claude/skills/floor-plan-walkthrough/scripts/floorplan_to_blender.py -- plan.json out/
# no GPU?  RENDER_ENGINE=CYCLES ...   also write the rough camera-move video:  RENDER_VIDEO=1 ...
```
This writes `preview_top.png`, `preview_path.png`, one `room_<name>.png` per room on the route, `walkthrough.blend` and, with `RENDER_VIDEO=1`, `camera_move.mp4`.

## Use

```
/walkthrough plans/apartment.png japandi
```
or just send a floor plan and say "make a walkthrough in the coastal style". Claude stops after each step, and quotes the Higgsfield credit cost before steps 3 and 4.

The prompts from the original workflow, which the skill uses:
1. `Rebuild this floor plan in Blender and return a preview.`
2. `Fly the camera along this line. Rough camera move at 1.5m, slowing down in every room.`
3. `Make a photoreal still of each room on this route. Same materials in every prompt: charred timber, clay plaster, pale oak, morning sun.`
4. `Use Higgsfield MCP to generate the finished walkthrough with Seedance 2.5. Use the Blender camera move as the driving video, the first room still as the start frame and the last room still as the end frame. Follow the camera path and keep the layout, materials and lighting consistent.`
