---
name: floor-plan-walkthrough
description: Turn a floor plan image or PDF into a photoreal walkthrough video. Rebuild it in 3D (Blender), fly a camera along a line drawn over the plan, render a photoreal still of each room in one material style, then have Higgsfield Seedance 2.5 generate the finished walkthrough. Use when the user sends a floor plan and wants a 3D rebuild, walkthrough, room renders or a property tour video, or types /walkthrough or a style command (/brutalist /japandi /scandi /art-deco /coastal).
---

# Floor plan → walkthrough video

Four steps, each ending with something the user approves before the next one spends credits:

| Step | Output | Cost |
|---|---|---|
| 1. Rebuild in 3D | top-down preview + `.blend` | free |
| 2. Camera path | path overlay + rough camera-move video | free |
| 3. Photoreal stills | one image per room on the route | Higgsfield credits |
| 4. Walkthrough | Seedance 2.5 video | Higgsfield credits |

Always quote the cost (`estimate_video_cost` / `estimate_image_cost`) and get a yes before steps 3 and 4.

## Where Blender runs

Ask once, recommending the first option:

1. **Higgsfield 3D Jutsu (hosted Blender)**: free to build, nothing to install. Load `get_preset_instructions {"preset":"/3d-jutsu"}` once, then work through `scene_builder_3d_*`.
2. **The user's own Blender** via the `blender` MCP server (see README.md). Free, but needs a one-time setup.
3. **Headless Blender in this session**: `pip install bpy` and run the script directly. Good for tests and batch jobs.

## Step 1: Rebuild the floor plan

1. Read the plan image. Find the scale: a dimension line, the scale bar, or a known door width (0.8–0.9 m). State the scale you used.
2. Write `plan.json` in the format documented at the top of `scripts/floorplan_to_blender.py`: rooms as polygons in metres, doors and windows as points on walls. Walls are derived from the room edges. Keep the room names from the plan.
3. Build it:
   - 3D Jutsu: prepend `PLAN = {...}` to the contents of `scripts/floorplan_to_blender.py` (without its `__main__` block), and call `run(PLAN)` **with no `out_dir`** in one `scene_builder_3d_run_python`. That takes about 10 s. Then render in **separate** `scene_builder_3d_query_python` calls, publishing each PNG through `artifacts.file(...)`. Use `BLENDER_WORKBENCH` for the top view and one EEVEE still per call. Building and rendering everything in one operation goes over the 5-minute limit and commits nothing.
   - Local or headless: `blender -b -P scripts/floorplan_to_blender.py -- plan.json out/`. Without a GPU, set `RENDER_ENGINE=CYCLES`.
4. Look at the preview yourself, compare it to the plan (room count, proportions, door positions) and fix the JSON before showing the user. Return the preview: *"Rebuild this floor plan in Blender and return a preview."*

## Step 2: Camera path ("draw one line over the floor plan")

- The user draws a line on the plan image, or describes the route ("front door → living → kitchen → master bedroom"). Turn it into `path`: a list of points in plan metres that pass through door centres, never through walls.
- Default motion (from the reel): *"Rough camera move at 1.5 m, slowing down in every room."* That is `camera.height = 1.5`, `speed ≈ 0.9 m/s` in doorways and `room_speed ≈ 0.35 m/s` at each room's centre. The script eases between them.
- Re-run the script. Show `preview_path.png` (the route in red), plus the returned `route` and `seconds`.
- Render the rough camera move as a small MP4 (640×360, Workbench or low-sample EEVEE): this becomes the **driving video** in step 4. On 3D Jutsu, keep each operation under the five-minute limit. If it times out, render every 2nd frame or split the range.
- `walkthrough.stills` lists the slowest frame in each room, which gives the camera angles for step 3.

## Step 3: Photoreal stills of each room

- Render the step-2 camera at each `stills[].frame` (clay render, 1280×720). Use these as structure references so the AI images keep the real layout.
- Choose the material style: a style command (`/brutalist`, `/japandi`, `/scandi`, `/art-deco`, `/coastal`, see `styles.md`), the user's own words, or reference images they drop in (upload them with `media_upload`).
- Write **one shared material line** and repeat it word for word in every room prompt. The reel's example: *"charred timber, clay plaster, pale oak, morning sun."*
- Prompt template:
  `Photoreal interior photograph of the {room}, {room-specific furniture}. Exact layout, wall openings and camera angle of the reference render. Materials: {shared material line}. {lighting}. 24mm lens at eye height, architectural photography, no people, no text.`
- Generate with `generate_image_batch` (clay render as the reference image), pick the model with `models_explore` (`type: image`), then `jobs_wait` and `show_generation_by_ids` once. Ask the user to approve before step 4, and regenerate any room that drifts from the layout.

## Step 4: Seedance 2.5 walkthrough

The reel's prompt: *"Use Higgsfield MCP to generate the finished walkthrough with Seedance 2.5. Use the Blender camera move as the driving video, the first room still as the start frame and the last room still as the end frame. Follow the camera path and keep the layout, materials and lighting consistent."*

- **3D Jutsu route**: `scene_builder_3d_generate_video` with `mode: omni_reference`, and these medias: the rough camera-move video (`video`), the first room still (`start_image`), the last room still (`end_image`) and the middle rooms (`image`). Set `duration` from the route length (4–30 s; split longer routes into one clip per pair of rooms), `aspectRatio` 16:9 or 9:16 for Reels, and try `draft: true` (480p) first, then finalise with `draftJobId`. Keep one `requestId` per generation and reuse it on retry. Poll with `scene_builder_3d_get_generation`.
- **Without 3D Jutsu**: `generate_video` with the Seedance model from `models_explore` (search "seedance"), using the same media roles that model lists.
- Prompt: `Smooth steadicam walkthrough at eye height following the driving video's camera path exactly: {room A} → {room B} → … Slow down in each room. Keep the walls, openings, furniture placement, materials ({shared material line}) and {lighting} identical to the reference stills. No people, no cuts, no text.`
- For routes longer than 30 s: generate one clip per room-to-room segment (the end frame of one clip is the start frame of the next) and join them with the `video-montage` workflow.

## Quality checks before delivery

- No walls pass through the path and no door is missing (check the top preview).
- Every still shows the same materials and time of day.
- The video doesn't morph rooms into each other, and the door frames stay straight.
- Deliver the video, the stills, the `.blend` file and `plan.json` so the user can re-run in another style.
