# Design Decisions Log

Project: LLM-Grounded Semantic Object Search in a Known Floorplan (CSC 591 Advanced Robotics)
Scope: Ansh's part (LLM grounding, scene graph, detector node) and the interfaces shared with Kristika.

**How to use this file.** Every design decision gets an entry, whether it was made in chat or in Claude Code. Claude Code should append new entries here whenever it makes or changes a design choice. Status is one of: `Agreed`, `Proposed` (needs Kristika's confirmation), `Open` (not decided), `Superseded`, `Accepted` (decided by Ansh as a project outcome, for work that is finished as built; not reviewed by Kristika, so not `Agreed`).

Entry format: ID, date, status, decision, why, alternatives considered.

---

## Phase 0: Alignment

### D-001 Floorplan
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** Use the team's floorplan screenshot (rooms E, K, LR, D, B1, B2; about 12 x 9 m by the 3 m scale bar; robot starts in E).
- **Room IDs and names:** E = entry hall, K = kitchen, LR = living room, D = dining area, B1 = bedroom 1, B2 = bedroom 2.

### D-002 Meaning of "neighbors"
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** Two rooms are neighbors if they are connected by a door. Walls shared without a door do not count.
- **Resulting adjacency (from the floorplan):** E: K, LR | K: E, LR | B1: LR | B2: LR | D: LR | LR: E, K, B1, B2, D. The entry hall E also has an exterior door.
- **Consequence:** K and D share a wall but have no door, so they are not neighbors. The grounding prompt must define "next to" as "connected by a door," and the E1 plausibility labels must follow the same definition.
- **Why:** it matches how a robot actually moves between rooms, and it is unambiguous.
- **Alternative:** shared-wall adjacency (rejected: includes pairs the robot cannot walk between directly).

### D-003 Scene graph schema
- **Date:** 2026-11-12 | **Status:** Agreed
- See "Interface specs" below.

### D-004 Grounding output format
- **Date:** 2026-11-12 | **Status:** Agreed
- See "Interface specs" below.
- **Note (2026-11-15):** Kristika confirmed on Nov 15 that the planner uses `room_prior` only and that the detector computes `room_id`.

### D-005 Detection message
- **Date:** 2026-11-12 | **Status:** Agreed
- See "Interface specs" below.
- **Note (2026-11-15):** Kristika confirmed on Nov 15 that the planner uses `room_prior` only and that the detector computes `room_id`.

### D-006 Planner input from grounding
- **Date:** 2026-11-15 | **Status:** Agreed (proposed by Ansh, agreed by Kristika; answers former open point 2)
- **Decision:** The room-order planner uses `room_prior` only. `room_constraint` is informational: logged and used for E1 scoring, not for search decisions.
- **Why:** matches the proposal's planner rule, which ranks rooms by P(r | u); for relational commands the LLM already puts most of the probability on the constrained rooms, and the floor keeps every room searchable.
- **Alternatives:** restricting the search to `room_constraint` (search no longer complete if the constraint is wrong).

### D-007 Room of a detection
- **Date:** 2026-11-15 | **Status:** Agreed (proposed by Ansh, agreed by Kristika; answers former open point 3)
- **Decision:** The detector node fills `room_id` in `Detection.msg` with a point-in-polygon test of the detection's map-frame position against the scene graph rooms (empty if outside all rooms). The planner uses it as given.
- **Why:** the detector already has the map-frame position and the loaded scene graph.
- **Alternatives:** the planner computes the room (duplicate geometry code in two nodes).

---

## Grounding node design

### D-008 Planner behavior on grounding failure and fallback
- **Date:** 2026-11-17 | **Status:** Agreed (asked by Ansh in D-128/D-130, decided by Kristika; amended by Kristika on 2026-11-29, see Amendment)
- **Amendment (2026-11-29, Kristika):** a trial whose `/ground_command` call returns `success: false` ends at once as a failure (the task manager's `error` with reason `grounding_failed`, D-160) and counts as a failed trial in the success rate; it is not searched with a uniform prior. Reason: without grounding there is no target list, so there is nothing to search for (Ansh's point in D-160). The rest of D-008 stands: a `fallback` answer is used like an LLM prior, and `source` is recorded with every trial. `room_order.planner_prior()` keeps its uniform-prior branch for offline use; the task manager does not reach it.
- **Decision (original):** When `/ground_command` returns `success: false` (no prior), the room-order planner uses a uniform prior over all rooms, so the cost term alone orders the rooms; every room is still searched, the trial continues, and the failure is logged with the trial. When it returns `success: true` with `source: fallback`, the planner uses that keyword-table prior exactly like an LLM prior. The planner records `source` (`llm`, `cache`, `fallback`, or none for a failure) with every trial, so E2/E3 results can be split by it.
- **Why:** the search stays complete (proposal: zero-probability rooms are still visited); the fallback prior is validated and exists for this case (D-014); recording the source keeps LLM and fallback trials distinguishable.
- **Alternatives:** the fixed-sweep baseline order for a failed call (mixes a baseline into the method's results); aborting the trial (a grounding outage would count as a search failure); treating a fallback prior as no prior (throws away a usable prior).

### D-010 Library plus thin ROS wrapper
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** Grounding logic is a plain Python module with no ROS dependency. A small ROS 2 node wraps it as a service.
- **Why:** E1 needs hundreds of LLM calls without Gazebo, and unit tests are easier without ROS.

### D-011 Hosted LLM: Gemini free tier
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** Use a Gemini API model from the free tier. The model name is a config setting, not hardcoded. The API key comes from an environment variable and is never committed.
- **Notes:** The free-tier quota should be checked in the AI Studio console (Google no longer publishes per-model limits on its docs page). Free-tier requests may be used by Google to improve its products, so prompts contain only made-up commands and the floorplan. Exact model ID to be copied from AI Studio. Final E1 results report one named model.
- **Note (2026-11-15):** quota checked in AI Studio for `gemini-3.5-flash-lite` (free tier): 15 RPM, 250K TPM, 500 RPD.

### D-012 Local fallback: Llama via Ollama
- **Date:** 2026-11-12 | **Status:** Open (model size depends on hardware)
- **Decision:** `llama3.1:8b` if the hardware allows, otherwise `llama3.2:3b`. Use Ollama's JSON-schema `format` parameter.

### D-013 Enums in the output schema
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** The detector vocabulary and the room IDs are enums in the output JSON schema, so the model cannot name an unknown target or a nonexistent room. Validation still runs afterwards, because enums do not guarantee a sensible ranking.

### D-014 Validation, retry, fallback
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** After each LLM response, check: JSON parses and matches the schema; every target is in the vocabulary; every room ID exists; probabilities are normalized, then every room below a small floor (default 0.001) is held exactly at the floor and the remaining rooms are rescaled so the total is 1 (repeated if the rescaling pushes another room below the floor; details in D-103), so no room is exactly zero (search stays complete); any room constraint names real rooms. On failure, retry once with the error appended. If that fails, fall back to the keyword-to-room table (also an E1 baseline).

### D-015 Relational commands
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** The LLM resolves relational commands directly from the scene graph. The with/without scene graph ablation in E1 measures its value.

### D-016 Cache and logging
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** Cache key = command + hash of scene graph + vocabulary + model name. Every call is logged to a JSONL file (command, output, latency, model, cache hit).
- **Why:** Grounding depends only on the command and the scene graph, so E2 and E3 reuse cached answers, and the JSONL log is the E1 data.
- **Note (2026-11-26):** the decision above is unchanged. The implemented key (D-113, Proposed) is a superset of it: it also hashes the fully rendered system prompt (so prompt and few-shot edits invalidate cached answers) and the validator floor, and it leaves `viewpoints` out of the scene graph hash. The JSONL log has the fields of D-114.

### D-017 Prompt examples vs. test set
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** Few-shot examples in the prompt must be different from the E1 test commands.

---

## Interface specs (D-003 to D-005, Agreed; the `source` field of `GroundCommand.srv` was added by D-128, Agreed)

All coordinates are in meters in the Nav2 `map` frame, which equals the Gazebo world frame of `house_sim`: origin at the bottom-left outer corner of the house, x to the right, y up (D-050).

### Scene graph (`scene_graph.json`)

Design: rooms are nodes, doors are edges. Neighbors are derived from doors, so there is one source of truth. The scene graph contains no object information, because object locations are unknown to the robot.

```json
{
  "schema_version": 1,
  "frame": "map",
  "units": "m",
  "rooms": [
    {
      "id": "K",
      "name": "kitchen",
      "polygon": [[0.0, 0.0], [4.0, 0.0], [4.0, 3.0], [0.0, 3.0]],
      "centroid": [2.0, 1.5],
      "area": 12.0
    }
  ],
  "doors": [
    { "id": "d_K_LR", "between": ["K", "LR"], "position": [4.0, 1.5] },
    { "id": "d_E_out", "between": ["E", "outside"], "position": [1.0, 9.0] }
  ]
}
```

Notes (the numbers above are illustrative only, not from the real layout):
- `polygon`: counter-clockwise list of [x, y] vertices.
- `centroid` and `area` are computed from the polygon by the generator; the loader checks they are consistent.
- `neighbors` is computed by the loader from `doors`, and `outside` is excluded from the neighbor lists.
- `name` is the semantic label the LLM reads. Optional field `viewpoints` can be added later by Kristika's viewpoint generator.

### Grounding output (LLM result)

```json
{
  "targets": ["banana", "apple", "sandwich"],
  "room_prior": { "K": 0.55, "D": 0.30, "LR": 0.10, "E": 0.02, "B1": 0.015, "B2": 0.015 },
  "room_constraint": null,
  "rationale": "Food is most likely in the kitchen, then the dining area."
}
```

- `targets`: non-empty, from the detector vocabulary, most likely first.
- `room_prior`: one entry for every room, sums to 1, none exactly zero.
- `room_constraint`: `null`, or a non-empty list of room IDs for explicit or relational commands (e.g., "the cup in the room next to the kitchen" gives `["E", "LR"]` under D-002).
- `rationale`: one short sentence, for logs and E1 failure analysis only. The planner ignores it.
- The planner uses `room_prior` only. `room_constraint` is for logging and scoring.

### ROS 2 interfaces (package `semantic_msgs`)

`RoomProb.msg`
```
string room_id
float32 prob
```

`GroundCommand.srv` (service `/ground_command`)
```
string command
---
bool success
string error
string[] targets
semantic_msgs/RoomProb[] room_prior
string[] room_constraint        # empty means none
string rationale
float32 latency_s
string model
bool cache_hit
string source                   # "llm", "cache" or "fallback" (added by D-128)
```

`Detection.msg` (topic `/semantic/detections`)
```
std_msgs/Header header          # frame_id = "map"
string label                    # from the detector vocabulary
float32 confidence
geometry_msgs/Point position    # object position in the map frame
string room_id                  # room containing the point; empty if outside all rooms
string source                   # "yolo" or "oracle"
```

- Only confirmed detections (3 consecutive frames) are published.
- `source` makes it possible to report clearly when the oracle detector was used.

---

## Phase 1: Scene graph

### D-020 Placeholder scene graph
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** A placeholder `scene_graph.placeholder.json` is derived by hand from the floorplan screenshot, using the 3 m scale bar (about 62.3 px per metre). Origin is the bottom-left outer corner, x to the right, y up, coordinates rounded to 0.1 m. Door positions are estimated from the screenshot (roughly +/- 0.2 m).
- **Checks done:** total room area 108.9 m^2 matches the 12.1 x 9.0 m outline; every door lies on the boundary of the rooms it connects; neighbors derived from doors match D-002.
- **Notes:** LR is L-shaped (6 vertices, non-convex) because K cuts into its lower-left corner, so code must not assume convex rooms. The placeholder is replaced by the graph generated from Kristika's world once it exists.
- **Update 2026-11-14:** the placeholder is now test data only. The real scene graph is the generated `data/scene_graph.json` (D-054), and the origin convention was settled by D-050. `tests/test_scene_graph.py` and `tests/test_grounding_output.py` still read the placeholder as a stable fixture.

### D-021 Phase 1 division of work
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** The placeholder data is produced in chat. Claude Code writes the JSON Schema file, the loader/validator, the prompt renderer, and tests. The generator from Kristika's world is deferred until her layout exists.

### D-022 Loader validation rules
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** The loader rejects a graph unless: `schema_version` is supported; room IDs are unique and `outside` is not used as a room ID; each polygon has at least 3 vertices, does not self-intersect, and is counter-clockwise; stored `area` and `centroid` match the polygon within 0.05; every door's `between` names two different known rooms (or one room plus `outside`); every door position lies on the boundary of each room it connects (tolerance 0.05 m). Neighbors are derived from doors, with `outside` excluded.

## Phase 2: Project skeleton

### D-030 Python version and packaging
- **Date:** 2026-11-12 | **Status:** Proposed
- **Decision:** Target Python 3.12 (`requires-python >=3.12`), setuptools backend, `src/` layout, package `lang_grounding`, dev extras `pytest` and `ruff`. No runtime dependencies yet; they are added with the features that need them.
- **Why:** ROS 2 Jazzy on Ubuntu 24.04 ships Python 3.12; the pure-Python package should run under the same interpreter as the ROS wrappers. `src/` layout prevents accidentally importing uninstalled code in tests.
- **Alternatives:** Poetry/hatch (more tooling than needed); flat layout (tests can import the source tree without installing).

### D-031 Tooling config
- **Date:** 2026-11-12 | **Status:** Proposed
- **Decision:** pytest (`testpaths = tests`) and ruff (line length 100, rules E, F, I, B, UP, W) configured in `pyproject.toml`. `.env` is gitignored, `.env.example` holds `GEMINI_API_KEY` and `GEMINI_MODEL` placeholders. `data/` is not ignored, so the scene graph is versioned.
- **Why:** one config file; sensible defaults without over-restricting.
- **Alternatives:** separate `pytest.ini` / `ruff.toml` (more files).

## Phase 1 (continued): scene graph implementation

### D-040 pydantic as runtime dependency
- **Date:** 2026-11-12 | **Status:** Proposed
- **Decision:** Add `pydantic>=2` to `dependencies` in `pyproject.toml`. Nothing else beyond the standard library. Re-run `pip install -e ".[dev]"` to get it.
- **Why:** structural parsing and typed models for the scene graph with little code; the same models are reusable for the grounding output later.
- **Alternatives:** dataclasses with hand-written parsing (more code, worse error messages); `jsonschema` package (extra dependency, see D-041).

### D-041 JSON Schema file: location and role
- **Date:** 2026-11-12 | **Status:** Proposed
- **Decision:** `data/scene_graph.schema.json` (draft 2020-12) is hand-written and describes structure only (fields, types, `schema_version`/`frame`/`units` constants, `minItems`). D-022 geometric rules are enforced in code, not in the schema. No `jsonschema` dependency: the pydantic models do the enforcement, and a test checks that the schema's required fields and property names match the pydantic models and the placeholder file. No fields were added or changed relative to "Interface specs".
- **Why:** gives Kristika and other tools a language-neutral definition without a new dependency; the consistency test prevents drift.
- **Alternatives:** generate the schema from pydantic (less readable, no hand-written descriptions); validate files with `jsonschema` (extra dependency, duplicate validation).

### D-042 Loaded object and error handling
- **Date:** 2026-11-12 | **Status:** Proposed
- **Decision:** `scene_graph.py` exposes pydantic models `Room`, `Door`, `SceneGraph`, plus `parse_scene_graph(data)` and `load_scene_graph(path)`. Neighbors are a computed property `SceneGraph.neighbors` (room ID to tuple of IDs, in file order, `outside` excluded, never stored in JSON); `exterior_rooms` lists rooms with a door to `outside`. All failures raise `SceneGraphError` (a `ValueError`). D-022 rules are checked in plain code after structural parsing, so messages name the room or door and the rule; structural errors from pydantic are reported with their JSON path (for example `rooms.0.name`). Unknown extra fields are ignored (so an optional `viewpoints` field can be added later without breaking the loader). `frame` must be `"map"` and `units` `"m"`. An empty `rooms` list is rejected; an empty `doors` list is allowed.
- **Why:** clear errors matter for debugging Kristika's generated graphs; tolerant of additive fields.
- **Alternatives:** pydantic validators for everything (messages less specific); rejecting unknown fields (would break on `viewpoints`).

### D-043 Geometry check details for D-022
- **Date:** 2026-11-12 | **Status:** Proposed
- **Decision:** Polygon checks run in this order: at least 3 vertices; no repeated consecutive vertices; no adjacent edges doubling back; no touching or crossing between non-adjacent edges; non-zero area; counter-clockwise (positive shoelace area); stored area within 0.05 of the shoelace area; each centroid coordinate within 0.05 of the area centroid (standard formula, valid for non-convex polygons). Doors must be within 0.05 m of the boundary of each real room they connect (distance to nearest edge segment). Orientation tests treat values below 1e-9 as zero. Duplicate door IDs are rejected (see D-046). Two doors with different IDs between the same pair of rooms are allowed; the pair appears once in the neighbor list.
- **Why:** implements D-022 as written; the order reports the most fundamental problem first (a self-intersecting polygon has no meaningful orientation or area).
- **Alternatives:** Euclidean centroid tolerance (equivalent in spirit, stricter on diagonals); requiring unique door IDs (reasonable, but beyond D-022; flagged to the user).

### D-044 Prompt rendering format
- **Date:** 2026-11-12 | **Status:** Proposed
- **Decision:** `render_for_prompt(graph)` returns plain text: a header stating that "next to", "adjacent to", "neighboring" and "beside" mean "connected by a door" and that rooms sharing only a wall are not next to each other, then one line per room: ID, name, area (1 decimal, m^2), door-connected neighbors as `ID (name)`, and a note if the room has a door to the outside. No polygons, door coordinates, or object information.
- **Why:** compact, unambiguous for the model, consistent with D-002.
- **Alternatives:** embedding the full JSON (longer, adds geometry the LLM does not need); an adjacency table only (less readable).

### D-045 CLI
- **Date:** 2026-11-12 | **Status:** Proposed
- **Decision:** `python -m lang_grounding.scene_graph validate <file>` prints `OK: <file> (N rooms, M doors)` and each room's neighbors and exits 0; on failure prints `ERROR: <message>` to stderr and exits 1.
- **Why:** quick check of generated graphs.
- **Alternatives:** none considered.

### D-046 Duplicate door IDs rejected (addition to D-022)
- **Date:** 2026-11-12 | **Status:** Agreed
- **Decision:** In addition to the D-022 rules, the loader rejects a graph in which two doors share the same `id`, with the error `duplicate door ID '<id>'`. The check runs over doors in file order, before each door's other checks.
- **Why:** door IDs are references in errors and logs; duplicates make them ambiguous. Requested by the user.
- **Alternatives:** allowing duplicates (rejected by the user).

### D-047 Optional `viewpoints` field on rooms (addition to D-022)
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** `Room` has an optional `viewpoints` field: a list of `[x, y]` map-frame points (`None` when absent; an empty list is accepted). The loader rejects a viewpoint that is not inside its room's polygon. "Inside" uses an even-odd ray-casting point-in-polygon test, so non-convex rooms (the L-shaped LR) are handled; a point within 0.05 m of the polygon boundary (`VIEWPOINT_TOL`) also counts as inside. The error names the room and the viewpoint index. `data/scene_graph.schema.json` lists `viewpoints` as an optional property of `Room` (not in `required`). `render_for_prompt` does not mention viewpoints. D-022 itself is unchanged.
- **Why:** Kristika's generator writes viewpoints into every room (D-080) and the planner may read them through this loader; a viewpoint outside its room would send the robot to the wrong place.
- **Alternatives:** keep ignoring the field (no validation of generated data); a stricter check with no boundary tolerance (rejects points exactly on a wall line due to rounding); checking viewpoint clearance from walls (that is the generator's job, D-081).

## Phase 3: Simulated house (Kristika, step 1)

### D-050 Map frame (answers former open point 1)
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** The Nav2 `map` frame equals the Gazebo world frame of `house_sim`. Origin at the bottom-left outer corner of the house, x to the right, y up, meters. The map yaml origin is `[-margin, -margin, 0]` (margin 0.5 m in the layout, so `[-0.5, -0.5, 0.0]`), i.e. the bottom-left pixel of the map image starts at (-margin, -margin).
- **Why:** set by Kristika's world; it is the same convention as the placeholder (D-020), so the scene graph, the map and Gazebo share coordinates with no extra transform.
- **Alternatives:** map origin at the image corner with a separate map-to-world transform (one more TF to keep in sync).

### D-051 Room polygons are the layout source of truth; floor rectangles are derived
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** In `layout/house_layout.yaml` each room is a counter-clockwise polygon on wall center-lines (so a door lies on the boundary of both rooms it connects), with axis-aligned edges only. LR is the 6-vertex L shape. The generator derives the Gazebo floor tiles by vertical-strip decomposition (cut at every vertex x; inside a strip, pair the crossing horizontal edges in y order). The map does not need room rectangles (the house footprint is filled free, then walls are drawn occupied). The generator rejects non-axis-aligned or clockwise polygons; a test checks that the derived rectangles cover each polygon exactly.
- **Why:** one room format, the one the scene graph needs; derived rectangles cannot drift from the polygons.
- **Alternatives:** keep rectangle lists and compute polygons from their union (harder, and the L-shape vertex order would be implicit); list polygons and rectangles separately with a coverage test (two things to edit); allow arbitrary polygons (not needed for this house, and floor tiles would need triangulation).

### D-052 Exterior door `d_E_out` is closed in the simulation
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** `d_E_out` (between E and `outside`) is at (1.8, 9.0) on E's north outer wall, 1.0 m wide; the position is taken from the placeholder (D-020). The scene graph lists it as a normal door. In Gazebo the gap is filled with a static, door-colored (brown) panel with collision, in model `house_doors`, link `door_d_E_out`: length = width - wall thickness (the clear opening between the wall ends), thickness = wall thickness, height = wall height. On the map the panel is occupied. Rule: every door to `outside` is generated closed (no per-door flag).
- **Why:** D-002 requires the exterior door in the scene graph, but the robot must not be able to leave the house or plan through it.
- **Alternatives:** leave it out of the world (world and scene graph disagree); open door (robot and Nav2 can leave the house); explicit `closed: true` flag per door (unnecessary while the only exterior door is always closed).

### D-053 Door IDs and door data
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** Door IDs are derived from the layout's `connects` pair as `d_<A>_<B>`, in the listed order, with `outside` written as `out` as in the spec example (giving d_E_LR, d_E_K, d_K_LR, d_LR_D, d_LR_B1, d_LR_B2, d_E_out, the same IDs as the placeholder). The door `center` must lie on a wall center-line, and its whole width must lie on one wall segment (the generator rejects it otherwise). Door width stays in the layout only; the scene graph keeps the spec fields `id`, `between`, `position`. Note: wall pieces are extended by half the wall thickness at both ends (unchanged existing behavior), so the clear opening is width - 0.15 m (0.85 m, or 1.25 m for d_LR_D).
- **Why:** one source for IDs; the spec format stays unchanged.
- **Alternatives:** explicit IDs in the layout (a second value that can disagree with `connects`).

### D-054 Generated scene graph file
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** The generator writes `data/scene_graph.json` at the repository root in the "Interface specs" format. Rooms appear in D-001 order (E, K, LR, D, B1, B2), doors in layout order. Polygons are copied from the layout; `area` (shoelace) and `centroid` (area centroid) are computed by the generator and rounded to 4 decimals (well inside the loader's 0.05 tolerance). Format: 2-space indented JSON with each coordinate pair and each `between` pair on one line, LF line endings, trailing newline. All generated files are written as bytes, so the output is identical on Linux and Windows. The centroid of a non-convex room is not guaranteed to lie inside it (for the current LR it does); code that uses centroids as navigation goals must check this.
- **Why:** Ansh's loader consumes it unchanged; stable formatting makes the drift test byte-exact.
- **Alternatives:** write into the ROS package and copy (two copies); full precision floats (noisy diffs such as 16.169999999999998).

### D-055 `config/rooms.yaml` removed
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** `config/rooms.yaml` is no longer generated and is deleted. Its rooms, areas, centroids, doors and door adjacency are in `data/scene_graph.json`. The launch file now reads `robot_start` from `layout/house_layout.yaml`. Dropped fields: `rects` (derivable, D-051), `shares_wall_with` (not used under D-002), door `width` (stays in the layout). `CMakeLists.txt` no longer installs `config/`. A test checks the file stays gone.
- **Why:** two room formats would drift apart.
- **Alternatives:** keep it and add a test that it agrees with the scene graph (more to maintain, no consumer needs it).

### D-056 Generator location and test import
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** The generator stays at `ros/house_sim/scripts/generate_house.py` (the package root is `ros/house_sim/`, flattened from the earlier nested `ros/house_sim/house_sim/` on 2026-11-13), next to the layout and the outputs it owns. It has no ROS imports (standard library + PyYAML; Pillow only for `--preview`). `tests/test_house_sim.py` loads it by file path with `importlib`, so plain `pytest` runs it without ROS sourced and without installing anything new. `pyyaml>=6` is added to the `dev` extras in `pyproject.toml`.
- **Why:** keeps simulation code out of `lang_grounding` and keeps the ROS package self-contained, while the tests stay ROS-free.
- **Alternatives:** move it into `src/lang_grounding` (mixes world generation into the grounding library); a second installable package under `src/` (more packaging for one script); pytest `pythonpath` setting (puts the scripts folder on the import path of every test).

### D-057 Drift test
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** A test generates into a temporary directory and compares byte-for-byte with the committed `worlds/house.sdf`, `maps/house_map.pgm`, `maps/house_map.yaml` and `data/scene_graph.json`. Text files are compared after converting CRLF to LF (so a Windows checkout with `core.autocrlf` passes); the PGM is compared exactly. `maps/house_map_preview.png` is excluded: Pillow output is not guaranteed byte-stable across versions, and the preview is a visual aid only.
- **Why:** committed outputs can never silently disagree with the layout.
- **Alternatives:** do not commit generated files (the ROS build and Ansh's tests would then depend on running the generator first).

## Phase 3 (continued): AMCL + Nav2 on the known map (Kristika, step 2)

### D-060 Navigation launch structure
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** `ros/house_sim/launch/house_nav.launch.py` includes `house_world.launch.py` (Gazebo + robot at `robot_start`), `nav2_bringup/bringup_launch.py` (map_server with `maps/house_map.yaml`, AMCL, planner, controller, behaviors, BT navigator; `use_sim_time:=true`, `autostart:=true`) and, optionally, `nav2_bringup/rviz_launch.py`. Arguments: `gui`, `rviz`. No SLAM. Nav2 is used as shipped; only its parameters are changed (D-061).
- **Why:** smallest launch that gives localization and navigation on the known map; reuses the maintained Nav2 bringup instead of re-listing its nodes.
- **Alternatives:** own launch listing every Nav2 node (more code, easy to miss a lifecycle node); `nav2_bringup/tb3_simulation_launch.py` (starts its own world and robot).

### D-061 Nav2 parameters: committed copy of the Jazzy default with marked edits
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** `ros/house_sim/config/nav2_params.yaml` is a copy of `/opt/ros/jazzy/share/nav2_bringup/params/nav2_params.yaml`, committed to the repo. Every change made for this house is marked with a `# house_sim:` comment, and a ROS-free test checks the edited values. The edits are made after the copy exists, so they start from the real installed default. Edits so far (base: nav2_bringup 1.3.13): AMCL `set_initial_pose`/`initial_pose` (D-062) and `laser_max_range` 3.5 (TurtleBot3 LDS); MPPI `vx_max`/`vx_min` ±0.26 and `wz_max` 1.82, and velocity smoother limits [±0.26, 0, ±1.82] (Waffle limits; the default 0.5 m/s makes MPPI plan for speeds the robot cannot reach); `enable_stamped_cmd_vel: true` on every node that publishes velocity (the TurtleBot3 Jazzy bridge takes TwistStamped on `/cmd_vel`). Unchanged on purpose: `robot_radius` 0.22, inflation radius 0.7 and cost scaling 3.0 (the narrowest clear opening, 0.85 m, still leaves a 0.35 m corridor for the robot center); tuning comes with the clutter step.
- **Why:** reproducible (the file used in experiments is versioned); later tuning (inflation, MPPI or DWB, recoveries; proposal Nov 20–25) edits the same file.
- **Alternatives:** writing the file from scratch (easy to miss a required key, e.g. the Jazzy docking server); rewriting the installed default at launch time with `RewrittenYaml` (small, but the base file can change with a package update, unnoticed).

### D-062 Initial pose comes from the layout
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** AMCL starts at the layout's `robot_start` through `set_initial_pose`/`initial_pose` in `nav2_params.yaml`; a test checks that the two agree. The room tour script also sets the same pose through `BasicNavigator.setInitialPose`, because `waitUntilNav2Active` otherwise republishes a zero initial pose.
- **Why:** the robot is localized at launch without clicking "2D Pose Estimate", and the spawn pose, AMCL and the tour can not disagree.
- **Alternatives:** manual pose estimate in RViz (not repeatable for headless trials).

### D-063 One goal per room for navigation checks
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** `ros/house_sim/scripts/room_goals.py` (ROS-free) picks, for each room polygon, the 0.05 m grid point that is farthest from the polygon boundary (wall center-lines), ties broken by distance to the area centroid. Goals are computed at run time from the layout polygons, not stored. Tests check that every goal is inside its own room only and at least 0.5 m from every wall surface and the closed exterior door.
- **Why:** the centroid of the L-shaped LR is not guaranteed to be inside it (D-054); this point always is, with maximum clearance.
- **Alternatives:** centroids (can fall outside non-convex rooms); hand-picked goals (another list to keep in sync). Viewpoints for the search (proposal Step 2) are a separate later step and may replace these goals.

### D-064 Room tour as the Nav2 acceptance check
- **Date:** 2026-11-13 | **Status:** Agreed
- **Decision:** `ros2 run house_sim room_tour.py` (needs `house_nav.launch.py` running, robot at the start) sends goals to K, LR, D, B2, B1, E in that order with `nav2_simple_commander`, prints the result and time for each room, and exits 1 if any goal fails or times out (default 180 s per goal). This passes through every interior door at least once. It is a manual ROS check, not part of `pytest`.
- **Why:** the proposal's milestone for this step is reliable navigation into every room on the known map.
- **Alternatives:** clicking goals in RViz (not repeatable); a launch_testing test (needs Gazebo in CI, too heavy for now).

## Phase 3 (continued): target objects (Kristika, step 3)

### D-070 Placeholder target objects per COCO class
- **Date:** 2026-11-14 | **Status:** Agreed (class list updated 2026-11-15)
- **Decision:** `ros/house_sim/objects/catalog.yaml` has one entry for every class of the detector vocabulary (`configs/vocabulary.json`, D-100), keyed by exact COCO name: banana, apple, orange, sandwich, bottle, cup, bowl, book, laptop, remote, cell phone, teddy bear. A test checks that the catalog and the vocabulary have the same classes. Each is a simple shape (box, cylinder or sphere) at about real size with a distinct color. Objects are static models with one collision and one visual, so the robot cannot push them away and the touch step can register contact. Realistic models (Gazebo Fuel where available) replace the shapes with the YOLO switch (proposal Nov 20–25).
- **Note (2026-11-30):** superseded in part by D-170 and D-173 (Kristika, Proposed): 10 of the 12 classes now have a realistic Fuel model drawn over the simple collision shape (banana, orange, sandwich, bottle, cup, bowl, book, laptop, cell phone, teddy bear). **Apple and remote are still plain shapes** (no Fuel model, D-170). Any YOLO claim must therefore name the classes it covers (D-167); the shape sizes are now the measured sizes of the models (D-172).
- **Why:** the oracle detector (used first) does not need realistic appearance; no dependency on downloading models now.
- **Alternatives:** Fuel models now (network at run time, availability per class not checked yet); dynamic objects (can be pushed or knocked over by the robot, which moves the ground truth).

### D-071 Scenario files
- **Date:** 2026-11-14 | **Status:** Agreed
- **Decision:** A scenario is `ros/house_sim/objects/scenarios/<name>.yaml` with a list of objects: `label` (catalog class), `room`, `xy` (map frame) and `yaw`. The room is stored for readability and for later plausible/implausible bookkeeping, and is checked against the polygons. `demo.yaml` places one object of every class in a plausible room. Per-trial random placement (80% plausible, 20% implausible, fixed seeds) belongs to the evaluation harness and is not part of this step.
- **Why:** a fixed, readable placement for the first end-to-end runs and for Ansh's oracle detector; the harness can later write files in the same format.
- **Alternatives:** objects baked into `house.sdf` (every placement change needs a regenerated world); random placement now (harness work, out of scope).

### D-072 Object placement rules
- **Date:** 2026-11-14 | **Status:** Agreed
- **Decision:** Each object (its footprint circle) must be inside its declared room and at least 0.3 m from wall surfaces and the closed exterior door, 0.5 m from every door gap, 0.6 m from every room tour goal (D-063), 0.8 m from the robot start, and 0.3 m from every other object. `scripts/house_objects.py` checks this before spawning; tests cover each rule.
- **Why:** most objects are lower than the Waffle's lidar plane, so Nav2's costmaps cannot see them; keeping them off doorways, tour goals and the start keeps navigation from driving into them. 0.5 m from doorways is the proposal's clutter rule.
- **Alternatives:** no rules (a placement can block a doorway or sit on a goal); adding the depth camera to the costmap (a Nav2 tuning change for the clutter step).

### D-073 Spawning objects and model names
- **Date:** 2026-11-14 | **Status:** Agreed
- **Decision:** `ros2 launch house_sim spawn_objects.launch.py scenario:=demo` spawns a scenario into the running world (`house`) with `ros_gz_sim create`, one call per object, after the placement check. Gazebo model names are `obj_<label>_<k>`, with spaces in the label replaced by underscores and `k` counting objects of the same class from 0 (e.g. `obj_teddy_bear_0`); `house_objects.label_from_model_name` maps a name back to the COCO label.
- **Why:** objects change per trial without regenerating the world; the name alone tells the oracle detector the class.
- **Alternatives:** spawning from a Python node through the Gazebo service (more code than the existing `create` tool); names without the class (the oracle would need the scenario file to know the label).

### D-074 Truth files for the oracle detector
- **Date:** 2026-11-15 | **Status:** Agreed (proposed by Ansh, agreed by Kristika; answers former open point 4)
- **Decision:** `python ros/house_sim/scripts/house_objects.py [scenario ...]` writes `data/objects_<scenario>.json` (default: every scenario in `objects/scenarios/`) from the same scenario file and placement code the spawner uses. Format: `scenario`, `frame` (`"map"`), `units` (`"m"`) and `objects`, in spawn order, each with `name` (Gazebo model name, D-073), `label` (COCO class), `room`, `position` [x, y, z] (center of the object; z is half its height), `yaw`, `height` and `radius` (footprint circle). Ansh's oracle detector reads this file and filters by the camera's field of view. A test checks that the committed `data/objects_demo.json` matches the generator.
- **Why:** target objects are static (D-070), so the file stays true for the whole trial; no Gazebo pose bridge needed.
- **Seeding:** target placements are fixed scenario files, so every method sees the same targets; clutter is seeded (D-092). Random 80/20 target placement (evaluation harness) must also be seeded and write a scenario file, so this truth file covers it.
- **Alternatives:** object poses from Gazebo through a pose bridge (more moving parts; only needed if objects could move).

## Phase 3 (continued): search viewpoints (Kristika, step 4)

### D-080 Viewpoints in the scene graph
- **Date:** 2026-11-14 | **Status:** Agreed
- **Decision:** The generator adds `"viewpoints": [[x, y], ...]` to every room in `data/scene_graph.json`: 1–3 map-frame positions, sorted by x then y, rounded to 1 mm. At each viewpoint the robot turns 360°; viewpoints have no heading. The loader already ignores unknown fields (D-042), and the JSON Schema does not forbid extra properties, so the graph still validates. Settings live in a `viewpoints` section of `house_layout.yaml` (camera range, wall clearance, maximum per room, grid sizes). `maps/house_map_preview.png` marks viewpoints as green squares.
- **Why:** the "Interface specs" note reserves this optional field for Kristika's viewpoint generator; one file holds everything the planner needs about rooms.
- **Alternatives:** a separate viewpoints file (another file to keep in sync with the graph); storing the robot heading too (not needed for a 360° turn).
- **Loader side:** D-047 (Ansh) reads the field and checks each viewpoint is inside its room. Order has no meaning (the planner chooses the visiting order); no heading.

### D-081 Viewpoint coverage model and selection
- **Date:** 2026-11-14 | **Status:** Agreed
- **Decision:** A floor point counts as seen from a viewpoint if it is within `camera_range` (3.0 m) and the straight line to it stays inside the room polygon (matters for the L-shaped LR). Floor points are sampled every 0.2 m, at least 0.05 m beyond the wall surfaces; candidate viewpoints every 0.25 m, at least 0.5 m from wall surfaces so the robot can turn in place. Selection: the fewest viewpoints (up to 3) that see every floor sample; among those, the set that does so with the smallest range (tried in 0.25 m steps up to 3.0 m), so each viewpoint sits near the middle of what it covers; ties go to the set whose viewpoint closest to a wall is farthest from it, then to grid order. Search is exhaustive over candidate sets, so the result is deterministic and the count is minimal on the grid. Result for this house: E 1, K 2, LR 2, D 1, B1 2, B2 2 (10 in total). The generator stops with an error if a room needs more than 3.
- **Why:** follows the proposal ("1–3 viewpoints per room, chosen from its polygon so the camera covers the room during a 360° rotation"); the count feeds the planner's search cost.
- **Assumptions to revisit:** 3.0 m is an assumed detection range for small COCO objects, not measured; occlusion by furniture and clutter is ignored; the camera's minimum range and floor visibility close to the robot are ignored. Tune `camera_range` once the detector is tested.
- **Alternatives:** greedy set cover (fewer computations, but in K it picks the center first and then needs two more viewpoints for the corners: 3 where 2 suffice); fixed viewpoints by hand (another list to keep in sync).

## Phase 3 (continued): clutter (Kristika, step 5)

### D-090 Clutter types
- **Date:** 2026-11-14 | **Status:** Agreed
- **Decision:** `ros/house_sim/objects/clutter.yaml` defines three clutter types as static placeholder shapes: box (0.4 m cube), bin (cylinder, 0.15 m radius, 0.5 m tall) and chair (0.45 × 0.45 × 0.85 m box). All are at least 0.3 m tall, above the Waffle's lidar plane, so Nav2's obstacle layers see them. Clutter is never written to the static map. Gazebo model names are `clutter_<type>_<k>`.
- **Why:** proposal Step 3 ("boxes, chairs, bins", only in the costmaps through the lidar); static so a collision cannot push clutter out of the way unnoticed.
- **Alternatives:** Fuel furniture models (later, with the realistic target models); dynamic clutter (pushable, changes the trial).

### D-091 Clutter placement rules and reachability check
- **Date:** 2026-11-14 | **Status:** Agreed
- **Decision:** Each clutter object (footprint circle) must be inside a room and at least 0.15 m from walls, 0.5 m from every door gap (proposal), 0.5 m from every viewpoint and room tour goal (the robot stops and turns there), 0.8 m from the start, 0.6 m from target objects, and 0.3 m from other clutter. In addition, after each object is placed, a flood fill on a 0.1 m grid (robot radius 0.22 m, the Nav2 value, plus 0.03 m margin) checks that every viewpoint and room tour goal is still reachable from the start, and that every target still has a reachable cell within 0.7 m; a candidate that breaks this is rejected.
- **Why:** proposal: "kept at least 0.5 m from doorways, so no room becomes unreachable"; the door rule alone does not guarantee this (clutter could close off part of a room or a viewpoint), the flood fill does.
- **Consequence:** viewpoints are never blocked, so the proposal's recovery case "viewpoint blocked: try the next viewpoint, then skip the room" is not exercised by placed clutter. Narrow passages between clutter can still be costly for Nav2.
- **Alternatives:** only the doorway rule (rooms can be cut off); allowing clutter on viewpoints (exercises recovery, but makes success rates depend on placement luck).

### D-092 Random, seeded clutter spawning
- **Date:** 2026-11-14 | **Status:** Agreed
- **Decision:** `scripts/clutter.py` (ROS-free) draws positions uniformly over the house footprint, a type uniformly from the catalog and a uniform yaw from `random.Random(seed)`, and rejects candidates that break D-091 (up to 1000 tries per object, then an error). The same count and seed give the same placement. `ros2 launch house_sim spawn_clutter.launch.py count:=N seed:=S scenario:=demo` spawns 0–10 objects into the running world and logs where they went; `scenario` names the target objects to keep clear of (`none` for no targets). Collision counting from Gazebo contact events and the per-trial seed list belong to the evaluation harness.
- **Why:** proposal: "0–10 clutter objects spawned at random free locations", "fixed seed list, so every method sees identical conditions".
- **Alternatives:** hand-made clutter scenarios (not random); sampling per room (uneven density in small rooms).

## Phase 3 (continued): trial launch and touch acceptance (Kristika, step 8)

### D-093 One-command trial setup
- **Date:** 2026-11-16 | **Status:** Proposed
- **Decision:** `ros2 launch house_sim trial.launch.py scenario:=<name|none> clutter_count:=<0-10> clutter_seed:=<n> [spawn_delay:=20.0] [gui:=…] [rviz:=…]` includes `house_nav.launch.py` and, after `spawn_delay` seconds (wall clock, so Gazebo is up), `spawn_objects.launch.py` (unless `scenario:=none`) and `spawn_clutter.launch.py` (only if `clutter_count` > 0, keeping clear of the same scenario's targets). Defaults: demo targets, no clutter.
- **Why:** every trial of E2–E4 must start from the same world for a given scenario and seed (proposal: fixed seed list); one command removes the forgotten-respawn mistake seen after restarts.
- **Alternatives:** separate commands per trial (easy to forget a step); spawning inside the evaluation harness (not built yet; it can call this launch).

### D-094 Touch acceptance against Gazebo ground truth
- **Date:** 2026-11-16 | **Status:** Proposed
- **Decision:** `touch_target.py --truth` reads the robot's true pose with `gz model -m waffle -p` right after the touch (before the back-off) and prints `TRUTH <name>: gap … m, bearing … deg, PASS|FAIL`. The true gap is the distance from the robot's front-face center (0.0685 m ahead of `base_link`) to the nearest point of the object's real footprint (`scripts/touch_check.py`, ROS-free: a rotated rectangle for boxes, a circle for cylinders and spheres); PASS means gap ≤ 0.15 m and that point within 15° of the robot's heading (proposal: within 0.15 m while facing the target). `ros2 run house_sim touch_all.py [--scenario demo] [--names …]` runs `touch_target.py --truth` for every object in turn (with back-off between them) and prints a summary; exit 0 if all pass. Tests reproduce the two verified runs from their Gazebo poses (bottle 0.136 m, banana 0.047 m).
- **Why:** the controller's own gap comes from its estimate; acceptance must not rely on the thing it checks. Gazebo's pose is the simulator's ground truth.
- **Note:** this checks touches in the simulator only; in E2–E4 the harness should use the same check for the touch-success metric.
- **Note (2026-11-30):** with `--position` (a detection, D-164) the target's real pose is now read from Gazebo (D-176) instead of being taken from the scenario file or the given position; the TRUTH line says `from gazebo` or `given`.
- **Alternatives:** comparing with the AMCL pose (4–15 cm off near targets); the circle footprint for boxes (wrong by up to 7 cm for the banana).

## Phase 3 (continued): contact sensor (Kristika, step 6)

### D-095 Robot model copy with a contact sensor
- **Date:** 2026-11-15 | **Status:** Proposed
- **Decision:** `ros/house_sim/models/turtlebot3_waffle_bumper/model.sdf` is a copy of `turtlebot3_gazebo` 2.3.7 `models/turtlebot3_waffle/model.sdf` (Apache-2.0, attribution kept), with one marked change: a contact sensor `bumper` on `base_link`, watching the body box `base_collision` (0.265 × 0.265 × 0.089 m), publishing `gz.msgs.Contacts` on gz topic `bumper` at 50 Hz. It reports every contact of the body: targets (touch step), clutter and walls (collision counting in E3). Meshes still come from `model://turtlebot3_common`. The world already loads `gz-sim-contact-system`.
- **Limit:** the body box starts 0.0135 m above the floor, so the 0.01 m cell phone cannot touch it (the wheels hit it instead); a test lists such classes. For those, the touch step must use the proposal's other criterion (stop within 0.15 m while facing the target).
- **Why:** proposal Step 4 ("until the bumper reports contact"); the stock simulated Waffle has no contact sensor. Same pattern as D-061: a committed copy with marked edits.
- **Alternatives:** patching the installed model at launch (depends on the installed file silently); contact sensors on the wheels too (wheel contacts with the floor are constant noise).

### D-096 Own spawn and bridge for the robot
- **Date:** 2026-11-15 | **Status:** Proposed
- **Decision:** `house_world.launch.py` no longer includes `turtlebot3_gazebo/spawn_turtlebot3.launch.py`. It runs the same three nodes itself: `ros_gz_sim create` with the model copy (name `waffle`, z 0.01, and now also the layout's start `yaw`), `ros_gz_bridge parameter_bridge` with `config/robot_bridge.yaml`, and `ros_gz_image image_bridge` for `/camera/image_raw`. `robot_bridge.yaml` is a copy of the upstream `turtlebot3_waffle_bridge.yaml` (marked as such) plus `/bumper` (`ros_gz_interfaces/msg/Contacts`). `robot_state_publisher` still comes from `turtlebot3_gazebo`.
- **Why:** the upstream spawn launch hard-codes the stock model and its bridge file.
- **Alternatives:** a second bridge node only for `/bumper` next to the upstream spawn (the upstream spawn would still spawn the stock model without the sensor).

### D-097 Depth camera on the robot
- **Date:** 2026-11-15 | **Status:** Proposed (new topics for Ansh's detector)
- **Decision:** The model copy (D-095) gets a second camera sensor, `depth_camera` (type `depth_camera`), in the same link as the RGB camera (`camera_rgb_frame`), at the link origin like the RGB sensor, with the same horizontal FOV (1.02974 rad) and the same 16:9 aspect, at 640 × 360 and 15 Hz, clip 0.05–10 m. Depth is in meters (32-bit float). ROS topics: `/camera/depth/image_raw` (`sensor_msgs/Image`, through `ros_gz_image image_bridge`) and `/camera/depth/camera_info`. RGB pixel (u, v) corresponds to depth pixel (u/3, v/3). The RGB camera and its topics are unchanged.
- **Frame convention (for Ansh):** both images carry `frame_id` `camera_rgb_frame`, the TurtleBot3 body-style frame (x forward, y left, z up), not an optical frame (z forward). Projecting a pixel with depth into the map needs that rotation applied.
- **Why:** proposal: the detector projects detections "to the map frame using depth and TF", and the touch step stops when "the depth reading is below 0.15 m"; the stock simulated Waffle camera is RGB only.
- **Alternatives:** replacing the RGB camera with an `rgbd_camera` sensor (one sensor, but it renames the existing RGB topic); depth at the full 1920 × 1080 (exact pixel match, but much heavier to render under WSL).

## Phase 3 (continued): approach and touch (Kristika, step 7)

### D-098 Approach-and-touch logic
- **Date:** 2026-11-15, revised 2026-11-16 | **Status:** Proposed
- **Decision:** `ros/house_sim/scripts/touch_logic.py` (ROS-free).
  - *Standoff* (map frame, Nav2): 16 poses on a circle of radius (target footprint radius + 0.5 m) around the target, facing it, kept only if inside a room and at least 0.32 m from known walls (robot radius 0.22 + 0.1), closest to the robot first.
  - *Final approach in the odom frame:* the target's known map position is moved into the odom frame once (through the robot's AMCL and odometry poses at that instant) and then tracked. Each new depth image is searched in a ±60 px column band around the estimate's expected column (bearing seen from the camera, which sits 0.069 m ahead of and 0.047 m right of `base_link`), every 4th pixel. Floor pixels are ignored: a pixel counts as an object only if it is at least 0.03 m closer than the floor would be in its row (camera 0.117 m above the floor, square pixels). A sighting closer than 0.02 m beyond the depth at which the target's near side leaves the bottom of the image ((0.117 m − near-side height) × focal length / half image height; near-side height = height of a box or cylinder, radius of a sphere, from the catalog; e.g. 0.24 m for the banana, never for objects taller than the camera) is ignored: it can only be the far part of a low object, and using it pushed the simulated banana's estimate about 6 cm too far. The nearest object pixel gives the target center (one radius beyond it along the camera axis); a sighting within 0.25 m of the estimate is blended in with weight 0.5, others (walls, clutter) are ignored. Between sightings, and after a small object drops below the image at close range, wheel odometry carries the estimate. Until the first sighting, the whole image width is searched, a sighting up to 0.40 m from the estimate is accepted, and it replaces the estimate outright instead of being blended (half-blending left the estimate 0.1 m off, outside the narrow band, and the target was lost again) (the starting estimate carries the full AMCL error; in the acceptance run the cup was ~0.25 m to the side, outside the ±60 px band, and was never seen).
  - *Servo* (about 20 Hz, on the tracked estimate): turn in place while the bearing error is above 0.1 rad (turn rate 1.5 × error, at most 0.5 rad/s); otherwise drive at 0.4 × remaining gap, clamped to 0.03–0.08 m/s, with the same heading correction.
  - *Stop rules,* in order: bumper contact with the target (success, `contact`); bumper contact with anything else (failure, `blocked:<model>`); facing the target (bearing error ≤ 15°) and this cycle's accepted target depth ≤ 0.14 m (success, `depth`; 1 cm under the proposal's 0.15 m because the true gap is slightly larger than the depth when not square-on); facing and the estimated gap from the body's front face (0.0685 m ahead of `base_link`) to the target footprint ≤ 0.05 m (success, `gap`). Before those: if the camera has never confirmed the target by the time the estimated gap is 0.30 m, stop with `unseen` (failure): the estimate is then only AMCL's guess, and in the acceptance run that reported a false success 0.19 m from the cup, beside it.
- **Why:** proposal Step 4 ("standoff pose 0.5 m from it", "drives forward slowly until the bumper reports contact or the depth reading is below 0.15 m"; touch success is contact or ≤ 0.15 m while facing). The camera is 0.117 m above the floor with a 17.7° half vertical field of view, so near the end small objects (banana, book, remote, laptop, sandwich, cell phone) drop below the image; the 0.01 m cell phone is also below the bumper (D-095); the gap stop covers those cases.
- **Revision (2026-11-16):** the first version took the minimum depth over a narrow column band and the gap from AMCL. In the Gazebo runs the band minimum was the floor (0.37 m at the bottom rows) until the target was closer than that, and AMCL was 4–11 cm off near the targets, so the depth stop never fired and the gap stop ended up to ~16 cm short. Hence the floor filter, the odom frame and the depth-corrected estimate. A test renders the depth image of a cylinder and starts the estimate 0.11 m off: a tall bottle stops on depth within 0.15 m, a low banana on the gap stop within 0.07 m.
- **Simplification:** the target is found by its expected position and the nearest object pixel, not by centering a bounding box as the proposal describes; the oracle detector gives positions, not boxes. With YOLO, the box can choose the column band instead.
- **Alternatives:** AMCL-only gap (5–10 cm error, too coarse for a 0.15 m tolerance); bumper only (misses the cell phone, and contact with a static object can push the robot sideways); centering on the nearest pixel without a position prior (can lock onto walls or clutter).

### D-099 Touch command for one target
- **Date:** 2026-11-15 | **Status:** Proposed
- **Decision:** `ros2 run house_sim touch_target.py --name <model name> [--scenario demo]` takes the target from the scenario (the same `place_objects` data as `data/objects_<scenario>.json`, D-074), drives to the standoff with Nav2 (up to 4 candidates, 300 s simulated time each), then runs the servo of D-098 for at most 60 s simulated time, publishing `TwistStamped` on `/cmd_vel` directly, reading `/bumper` and `/camera/depth/image_raw`, and the robot pose from TF (`map` → `base_link` for the standoff, `odom` → `base_link` for the final approach and back-off, D-098). It prints `RESULT <name>: SUCCEEDED|FAILED (<outcome>)` with the final gap and bearing error (both from the tracked estimate), the number of accepted depth sightings and how far the estimate moved from its AMCL-based start, and exits 0 on success. It assumes AMCL is already localized and does not reset the initial pose. It does not call `BasicNavigator.waitUntilNav2Active()` (a lost lifecycle `get_state` reply under WSL hung a run forever); `goToPose()` waits for the `NavigateToPose` action server instead. TF is received on a separate node with its own spin thread, and the servo loop handles all waiting messages each cycle; with TF on the navigator node the pose went stale behind the depth images and the first bottle run oscillated and timed out (2026-11-15). The servo prints its state once per simulated second. After the result, the robot backs off straight at 0.05 m/s until the gap is 0.30 m (at most 20 s simulated time; stops if the bumper touches anything else; `--no-back-off` skips it): next to a tall target the robot is inside the target's lethal costmap zone, and Nav2 could not plan the next goal from there (seen 2026-11-15: the bowl run after the bottle hung in recoveries). Later the planner calls the same logic with the target from a `Detection` message (D-005) instead of a name.
- **Why:** user choice (2026-11-15): start with the truth data now rather than wait for Ansh's `semantic_msgs`.
- **Alternatives:** waiting for `Detection.msg`; a plain x y argument (no link to object names).

## Phase 4: Grounding output schema and validator

### D-100 Vocabulary config and loader
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** The detector vocabulary lives in `configs/vocabulary.json` as an object with a `"vocabulary"` list of COCO class names: banana, apple, orange, sandwich, bottle, cup, bowl, book, laptop, remote, cell phone, teddy bear (12 classes, as specified by the user). `load_vocabulary(path=None)` reads it (default: the repo's `configs/vocabulary.json`, found relative to the source tree, so it assumes an editable install or a source checkout). The override is a `path` argument; `build_output_schema` and `validate_grounding` also accept any list of names directly. A vocabulary that is empty, has duplicates, or has non-string entries raises `VocabularyError`.
- **Why:** D-011/D-013 say the vocabulary is configuration; accepting a list lets tests and experiments swap it without files.
- **Note:** Kristika's `objects/catalog.yaml` (D-070) now contains all 12 vocabulary classes: orange, bowl and cell phone were added on 2026-11-15, and a test checks that the catalog and the vocabulary have the same classes.
- **Alternatives:** hardcoded constant (violates D-013's config intent); a bare JSON list (no room for a description); environment variable for the path (not needed yet).

### D-101 Output JSON Schema form
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** `build_output_schema(graph, vocabulary)` returns a plain JSON Schema dict. `targets`: array of strings with the vocabulary as `enum`, `minItems` 1, `uniqueItems`. `room_prior`: object whose property names are the room IDs (all required, `additionalProperties: false`), values numbers in [0, 1]; JSON Schema cannot put enums on object keys, so the IDs are fixed property names. `room_constraint`: `anyOf` null or a non-empty unique array of room-ID enum values. `rationale`: string, `maxLength` 300. Required: `targets`, `room_prior`, `room_constraint`; `rationale` is optional. Top level has `additionalProperties: false`. No `$schema` key.
- **Why:** D-013 (enums so the model cannot name unknown targets or rooms); matches "Interface specs".
- **Open for the backend step:** Gemini's structured-output mode accepts only a subset of JSON Schema (for example, it may not accept `anyOf` with null or `additionalProperties`), and Ollama's `format` takes standard JSON Schema. The Gemini adapter will convert this schema if needed; the validator below is the real gate (D-013).
- **Alternatives:** `room_prior` as a list of `{room, prob}` objects with a room enum (an enum on the room is possible, but it allows duplicates and omissions, which the schema cannot forbid); pydantic-generated schema (less control over the wording).

### D-102 Validator interface
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** `validate_grounding(data, graph, vocabulary, *, floor=0.001)` returns a `GroundingResult` (frozen pydantic model: `targets`, `room_prior`, `room_constraint`, `rationale`) or a non-empty `list[str]` of errors. Callers check with `isinstance`. All problems found are reported together, each prefixed with the field (for example `room_prior[D]: must be between 0 and 1, got 1.5`) and, where useful, naming the valid choices, so the list can be appended to a retry prompt (D-014). The response must be a JSON object; unexpected top-level keys are errors; `targets`, `room_prior` and `room_constraint` must be present (`room_constraint` may be `null`); `rationale` may be absent or `null` (stored as an empty string). Bad `vocabulary` or `floor` arguments are programming errors and raise instead of returning errors. Duplicate keys inside `room_prior` cannot be detected after JSON parsing (the parser keeps the last value); only the schema and the backend's parser can prevent them.
- **Why:** one retry prompt can fix everything at once; strict presence of `room_constraint` matches the schema.
- **Alternatives:** stop at the first error (more retries); raise an exception carrying the error list (callers must catch); lenient defaults for missing fields (hides model mistakes in E1 failure analysis).

### D-103 Probability handling
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** Each probability must be a finite number (not a boolean) in [0, 1]. If the sum is within 0.05 of 1 (inclusive), the values are divided by the sum; otherwise the response is rejected. The floor (default 0.001, configurable, must satisfy floor times the number of rooms < 1) is then applied: every room below the floor is set to exactly the floor and the remaining rooms are rescaled so the total is 1; if the rescaling pushes another room below the floor, that room is lifted too, repeating until none is (at most one pass per room). The result sums to 1 and no room is below the floor. A floor of 0 disables flooring.
- **Why:** D-014 ("normalized with a small floor so no room is exactly zero"). A single clamp-then-renormalize step would leave floored rooms slightly under the floor (for example 0.00099); holding them at the floor avoids that and keeps the ranking order.
- **Alternatives:** clamp then renormalize once (as literally worded; floored rooms end marginally below the floor); mixing with a uniform distribution (changes every probability, even when no room is near zero).

## Phase 4 (continued): grounding loop, backends, cache, logging

### D-104 HTTP with the standard library; no new dependencies
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** Both LLM backends talk to their servers with `urllib.request` through one injectable function (`HttpPost`), so no client library is added. `pyproject.toml` is unchanged (pydantic remains the only runtime dependency).
- **Why:** the two APIs need one JSON POST each; the injectable function makes every test network-free; fewer packages to install on the Ubuntu/ROS machine.
- **Alternatives:** the `google-genai` SDK and the `ollama` Python package (convenient, but extra dependencies with their own version churn, and harder to mock precisely); `requests` (extra dependency for one POST).

### D-105 Settings in `configs/grounding.json`
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** `configs/grounding.json` holds the settings (loaded and validated by `config.py`, unknown keys rejected): Gemini (`model`, `timeout_s`, `temperature`), Ollama (`model` = `llama3.1:8b`, `host`, `timeout_s`, `temperature`), `floor`, and the paths of the scene graph, vocabulary, keyword table, prompt files, cache directory (`.cache/grounding`) and log file (`logs/grounding.jsonl`; both directories are gitignored). Relative paths resolve against the repository root. The Gemini model is `null` in the file and comes from the `GEMINI_MODEL` environment variable (as in `.env.example`) or from that setting; no Gemini model ID is written in code. The key comes only from `GEMINI_API_KEY`. A missing key or model raises `ConfigError` at start-up; it does not fall back silently. `.env` is not read automatically (it would need another dependency); export the variables (see the README commands in the hand-off).
- **Why:** D-011 (model name is a config setting; key from the environment) and D-012 (Ollama default is a setting, still Open).
- **Alternatives:** a `.env` loader such as python-dotenv (extra dependency); defaults inside the code (hardcoded model names).
- **Note (2026-11-15):** the sentence ".env is not read automatically" is amended by D-120: `.env` is now read automatically by a small standard-library loader, so the export step is no longer needed.

### D-106 Backend interface and typed errors
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** A backend has a `model` attribute and `generate(system_prompt, user_prompt, json_schema) -> BackendResponse(text, latency_s, model)`. Errors: `BackendError` (base: network failure, other HTTP errors), `BackendTimeoutError` (socket timeout, HTTP 408 or 504), `BackendRateLimitError` (HTTP 429, quota exhausted), `BackendResponseError` (answer arrived but is not in the expected format: not JSON, no candidates, no text, no `message.content`). Missing configuration is a separate `ConfigError`, not a `BackendError`.
- **Why:** the grounding loop treats every `BackendError` the same (fallback), but logs the type; setup mistakes must not hide behind the fallback.
- **Alternatives:** one generic error (loses the reason in E1 logs); retrying on timeouts or rate limits (not asked; a rate-limited retry rarely helps).

### D-107 Gemini backend and schema conversion
- **Date:** 2026-11-14 | **Status:** Agreed
- **Decision:** REST call `POST {base}/v1beta/models/{model}:generateContent` with the key in the `x-goog-api-key` header (never in the URL, body, repr, errors or logs), `systemInstruction`, one user `contents` entry, and `generationConfig` with `temperature` 0, `responseMimeType: application/json` and `responseSchema`. Thought parts in the answer are ignored. `to_gemini_schema()` (pure function, `backends.py`) converts our JSON Schema to the `responseSchema` subset: **kept** `type`, `enum`, `properties`, `required`, `items`, `description`, `minItems`, `maxItems`, `minimum`, `maximum`, `minLength`, `maxLength`; **dropped silently** `$schema`, `$id`, `title`, `additionalProperties`, `uniqueItems`; **rewritten** type names to upper case (`string` to `STRING`) and `anyOf: [{type: null}, X]` to X with `nullable: true`; **rejected with an error** anything else (other `anyOf` shapes, `const`, `$ref`, `oneOf`, `not`, unknown keywords). Enums are kept everywhere. The validator still enforces what the dropped keywords expressed (no extra properties, unique entries).
- **Verified live on 2026-11-15** with one easy command ("find the banana") against `gemini-3.5-flash-lite`: `responseSchema` was accepted, upper-case type names were accepted, `nullable` was accepted, the dropped keywords were harmless, and the answer was valid on the first try. Still untested: relational commands, the retry path against the real API, and free-tier rate limits.
- **Why:** D-013 (enums in the schema) and the open point in D-101 about Gemini's subset.
- **Alternatives:** `responseJsonSchema` (accepts more of JSON Schema, but its support depends on model and API version); keeping `anyOf` (not reliably supported); dropping unknown keywords silently (hides schema changes).

### D-108 Ollama backend
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** `POST {host}/api/chat` with `model`, a system and a user message, `format` set to the full unconverted JSON Schema, `stream: false` and `options.temperature` 0; the answer is `message.content`. Default model `llama3.1:8b` from the config (D-012 stays Open). Connection refused is a `BackendError`; the timeout is `ollama.timeout_s`.
- **Why:** D-012; Ollama's structured outputs take standard JSON Schema.
- **Alternatives:** `/api/generate` (no separate system message in the same shape).

### D-109 Fake backend
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** `FakeBackend(script=None, model="fake-model", latency_s=0)` consumes one scripted item per call (text, dict or list as JSON, or an exception instance that is raised) and records every call. An exhausted script raises `BackendError`. Without a script it returns a valid uniform response built from the schema (first vocabulary class, equal probability per room), so the CLI works offline.
- **Why:** tests of the loop need exact control over answers and errors.
- **Alternatives:** unittest.mock objects (more verbose, no offline CLI use).

### D-110 Prompt builder and prompt files
- **Date:** 2026-11-14, body brought up to date 2026-11-26 | **Status:** Proposed (amended by D-116; the text below is the current state)
- **Decision:** `configs/prompts/system.md` is the system template and must contain `{scene_graph}` and `{vocabulary}`; `{examples}` is optional (D-116), and a template missing one of the two required placeholders is a `ConfigError`. Filling is single-pass, so inserted text is never substituted again. `configs/prompts/fewshot.json` holds the user's real few-shot examples, as a list or as an object with an `examples` list of `{command, response}` (D-116); the examples are rendered into the system prompt as `Example N / Command / Response (JSON)`, in place of `{examples}` or appended under a `## Examples` heading. The user prompt is `Command: <command>`. The scene graph text is `render_for_prompt` (D-044; `render_names_only` for the ablation, D-124) and the vocabulary a comma-separated list from the config. The retry prompt is the original user prompt plus the validator's errors as a bullet list and a request for a corrected JSON object. The few-shot examples are checked against the E1 commands by `tests/test_e1_data.py` (D-017, D-117).
- **Why:** D-017; the backend interface carries only a system and a user prompt, so examples go in the system prompt.
- **Alternatives:** examples as chat turns (needs a message list in the backend interface); Python `str.format` (clashes with JSON braces).

### D-111 The grounding loop
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** `ground(command, graph, vocabulary, backend, cache, logger, *, prompts, keyword_table, floor)` (the last three default to the config files): reject an empty command; render the prompts; look up the cache; otherwise call the backend with the response schema, parse the text as JSON (a Markdown code fence around it is tolerated), validate with `validate_grounding` (unchanged); on invalid output, one retry whose user prompt has the errors appended (D-014); if the second answer is also invalid, or any `BackendError` occurs (no retry for those), use the keyword fallback (D-112). The result, `GroundOutcome`, carries `source` (`llm`, `cache` or `fallback`), `attempts` (backend calls, 0 for a cache hit, at most 2), `latency_s` (wall-clock time of the whole call, retries included), `model` (always the backend's model name, also for cache and fallback), `errors` (every backend or validation error, prefixed with its attempt number) and `no_keyword_match`. Per-attempt backend latencies are in the log.
- **Why:** D-014, D-015, D-016.
- **Alternatives:** retrying backend errors (not asked); reporting `model` as `keyword-table` on fallback (the source field already says it).

### D-112 Keyword table, fallback and E1 baseline
- **Date:** 2026-11-14 | **Status:** Proposed (the table content needs the user's review)
- **Decision:** `configs/keyword_rooms.json` has entries of `keywords`, `targets` and a `room_prior` over the six room IDs. It has one entry for each of the 12 vocabulary classes plus categories: food (food, eat, hungry, snack, fruit to banana, apple, orange, sandwich), drink (cup, bottle), electronics (laptop, remote, cell phone), toy (teddy bear), reading (book). Priors are plausible-room guesses (kitchen and dining for food and drink, living room and bedrooms for books and electronics, bedrooms for the teddy bear). Matching is case-insensitive on whole words (an optional plural `s` or `es` is allowed; `cupboard` does not match `cup`). All matched entries combine: targets in order of appearance in the command, prior averaged, then validated, normalized and floored with the same validator as LLM output. With no match: all vocabulary classes as targets, a uniform prior, `no_keyword_match` true. Entries whose targets are not in the current vocabulary are skipped. `keyword_ground()` and `check_keyword_table()` work without any backend, so the same table is the E1 keyword baseline. `room_constraint` is always null (the baseline ignores relational commands).
- **Why:** D-014 (fallback table, also an E1 baseline); class names live in the config, not in code.
- **Alternatives:** first match only (loses multi-object commands); embeddings (not a keyword baseline).

### D-113 Cache
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** One JSON file per key in the cache directory, written atomically. Key = SHA-256 of: the normalized command (whitespace collapsed, case folded), the scene graph (full dump but without `viewpoints`, since they never reach the prompt, D-047), the vocabulary (order-sensitive), the model name, the fully rendered system prompt (so template, few-shot examples, graph text and vocabulary edits all invalidate it), and the validator floor (it changes the stored prior). Only validated results from the backend are stored; fallback results never are. A missing or corrupt file is a miss.
- **Why:** D-016, plus the requirement that prompt edits invalidate cached answers.
- **Alternatives:** hashing the full graph including viewpoints (regenerating viewpoints would throw away valid answers); keying only on the command (stale after any change).

### D-114 JSONL log
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** One line per `ground()` call (cache hits and fallbacks included) with `timestamp` (UTC), `command`, `model`, `cache_hit`, `source`, `attempts`, `latency_s`, `backend_latencies_s`, `raw_responses`, `validation_errors` (per attempt), `backend_errors`, `no_keyword_match` and the final `result`. The API key is never part of a record; as a safeguard, any string equal to the `GEMINI_API_KEY` value (read at write time) is replaced by `[REDACTED]`. The log directory is created on demand.
- **Why:** D-016 (the log is the E1 data); the result is included so E1 scoring does not need to re-run anything.
- **Alternatives:** logging only metadata (cannot reproduce E1 failures).

### D-115 CLI
- **Date:** 2026-11-14 | **Status:** Proposed
- **Decision:** `python -m lang_grounding.ground "<command>" --backend gemini|ollama|fake` (default `fake`, so a bare call never uses the network) prints the outcome as JSON. Options: `--config`, `--graph`, `--vocabulary`, `--no-cache`, `--no-log`. Defaults use the real `data/scene_graph.json` and the files named in the config. Configuration, scene graph, vocabulary and empty-command errors print `ERROR: ...` to stderr and exit 2.
- **Why:** quick manual check and demo of each backend.
- **Alternatives:** human-readable output (harder to script).

### D-116 Prompt builder follows the real prompt files (amends D-110)
- **Date:** 2026-11-15 | **Status:** Agreed
- **Decision:** The builder was changed to match the user's `configs/prompts/system.md` and `fewshot.json` (the files are not edited). The system template must contain `{scene_graph}` and `{vocabulary}`; `{examples}` is now optional. When the template has no `{examples}`, the few-shot examples are appended to the end of the filled system prompt under a heading `## Examples` plus one line ("Each example shows a command and the complete JSON response expected for it."), then each example as `Example N`, `Command: ...`, `Response: <JSON>`; with no examples nothing is appended. `fewshot.json` is a JSON list of `{command, response}` objects, or (amended 2026-11-15, after the user's file changed to this layout) an object `{"examples": [...]}` holding that list; both are accepted, and `response` is the full expected JSON output. An empty list is allowed. The cache key uses the rendered system prompt, so it still changes when the examples change (D-113).
- **Why:** the user's files define the format; the backend interface carries only a system and a user prompt, so the examples stay in the system prompt.
- **Alternatives:** editing the user's files to add `{examples}` (not allowed); sending the examples as chat turns (needs a message list in the backend interface); appending them without a heading (the model could not tell where the rules end).

### D-117 E1 command file and its automated checks
- **Date:** 2026-11-15 | **Status:** Proposed
- **Decision:** `data/e1_commands.json` holds the E1 commands (`id`, `type` of explicit, category, need or relational, `command`, `expected_constraint` as a list of room IDs or null). Tests in `tests/test_e1_data.py` check: (1) D-017: no few-shot command equals an E1 command after lowercasing, removing punctuation and collapsing whitespace, and none has a token-set Jaccard similarity of 0.6 or more with one, after removing a fixed list of English stop words (the threshold is inclusive); (2) every vocabulary class is named in at least one E1 command (whole word or phrase, optional plural `s`/`es`); (3) every `expected_constraint` room ID exists in `data/scene_graph.json`. A further test checks that every few-shot response passes the validator against `data/scene_graph.json` and `configs/vocabulary.json`. The checking helpers live in the test file, not in the package.
- **Why:** D-017 must be enforced by a check, not by memory; the other checks catch typos and coverage gaps in the test set.
- **Alternatives:** a similarity measure over embeddings (not deterministic, extra dependency); exact-match only (misses reworded duplicates).

### D-118 E1 plausibility labels
- **Date:** 2026-11-15 | **Status:** Proposed
- **Decision:** E1 labels live in `data/e1_labels_<person>.csv`, one file per labeler, with the columns `id, command, E, K, LR, D, B1, B2, notes`; a room column holds 1 if the room is plausible for the command and is empty or 0 otherwise. For commands that name or describe rooms, only rooms that satisfy the description may be labeled plausible. `expected_constraint` in `e1_commands.json` follows D-002 (neighbors are door-connected).
- **Why:** labels are made independently and then reconciled; one fixed format makes them comparable and scriptable, and the room-description rule keeps labels consistent with the constraint the grounding is supposed to produce.
- **Alternatives:** labels inside `e1_commands.json` (an earlier draft; separate files keep the two labelers independent).

### D-119 E1 set: strict vocabulary coverage, 39 commands
- **Date:** 2026-11-15 | **Status:** Agreed
- **Decision:** Every vocabulary class must be named (as a word or phrase, optional plural) by at least one command in `data/e1_commands.json`; the test `test_every_vocabulary_class_appears_in_an_e1_command` stays strict, with no allowance for classes that are only implied by a category command. The E1 set is now 39 commands (the original 36 plus explicit commands for apple, sandwich and bowl). The count is recorded here for reference only: no test or document asserts it, so adding or removing a command needs no test change.
- **Why:** an E1 set that never names a class cannot show whether the grounding handles it; the explicit commands close the gap found by the coverage test (D-117).
- **Alternatives:** counting implied coverage through category commands (cannot be checked automatically); asserting the exact count in a test (breaks on every edit of the set).

### D-120 `.env` loader (amends D-105)
- **Date:** 2026-11-15 | **Status:** Agreed
- **Decision:** `src/lang_grounding/env.py` provides `load_env_file(path=None)` (standard library only). It reads `NAME=value` lines; blank lines and full-line `#` comments are ignored; an optional `export ` prefix is accepted; matching single or double quotes around a value are removed (no escape processing); an unquoted value ends at whitespace followed by `#` (inline comment); there is no variable expansion; a value may contain `=`. Variables already set in the environment are never overridden (even if set to an empty string); within one file a later line for the same name wins. A missing file is not an error. A malformed line (no `=`, invalid name, unterminated quote, text after a closing quote) raises `ConfigError` naming the file and line number only: the message never contains the line, the name or the value, since a malformed line can be a secret pasted without its name. The whole file is parsed before anything is set, so a malformed file changes nothing. The default file is `.env` at the repository root; a relative `--env-file` path is relative to the repository root too (as in D-105). `load_config()` calls the loader first (so library users and the CLI both get it), and the CLI passes `--env-file`. `tests/conftest.py` redirects the default path during tests so that a developer's real `.env` is never read by the test suite.
- **Why:** removes the manual export step without adding python-dotenv; keeping secrets out of error messages matters because the file holds the API key.
- **Alternatives:** python-dotenv (extra dependency, more features than needed); loading only in the CLI (library callers would still need exports); letting `.env` override the shell (surprising, and makes one-off overrides impossible).

### D-121 E1 label tool: validation and comparison
- **Date:** 2026-11-15 | **Status:** Agreed
- **Decision:** `src/lang_grounding/e1_labels.py` (pure Python) with `python -m lang_grounding.e1_labels validate <file>` and `compare <A> <B>`; options `--commands` (default `data/e1_commands.json`) and `--graph` (default from the config). A label CSV needs the columns `id`, `command` and exactly the scene graph's room IDs (any order); `notes` is optional; any other column, a duplicate column, or an empty file is an error. Cells are read with whitespace stripped. **Errors:** a command ID without a row, an unknown ID (wrong ID), a duplicate row, a command text that differs from `e1_commands.json` (compared after collapsing whitespace, case-sensitive), a cell other than `1` or blank, a row with no room labeled, a row with more cells than the header, and a labeled room outside `expected_constraint` (the message names the room and says that "next to" means connected by a door, D-002, and that rooms that only share a wall do not count). **Warning, not error:** more than 3 rooms labeled in a row. `compare` first validates both files and refuses to compare if either has errors; it then reports overall cell agreement (agreeing room cells over commands times rooms), the per-command Jaccard (and its mean, and the number of identical commands), and a table of the disagreeing commands (id, command, rooms only in A, rooms only in B, Jaccard). Neither command writes any file. Exit codes: 0 fine (warnings allowed), 1 a label file is invalid or unreadable, 2 the command file or scene graph cannot be loaded.
- **Why:** D-118 (one label file per labeler, then reconciled) needs a check that catches typos and violations of the room-description rule before agreement is computed, and the comparison feeds the reconciliation.
- **Alternatives:** an `id`-only match without the command text (misses rows pasted in the wrong order); treating more than 3 rooms as an error (the guideline is "aim for", not a limit); computing agreement with Cohen's kappa (cells are mostly blank, so kappa is unstable here; raw agreement plus Jaccard is easier to read).

### D-122 E1 labeling guideline and reconciled file
- **Date:** 2026-11-15 | **Status:** Agreed
- **Decision:** A room is labeled plausible (`1`) where you would expect the object in an ordinary home, not merely where it could be; aim for 1 to 3 rooms per command. For category and need commands, the labels are the union of the rooms of all matching objects. For relational commands, the labels are that union restricted to the rooms the description allows (`expected_constraint`, D-002), or the allowed rooms themselves if the union and the allowed rooms do not overlap. The reconciled labels, after the two labelers compare their files, are `data/e1_labels_final.csv` (same format as D-118).
- **Why:** consistent labels across labelers and command types; the restriction keeps relational labels in line with the constraint the grounding is supposed to produce (D-118).
- **Alternatives:** labeling every room where the object could possibly be (nearly every room, so the labels would say little); a separate file per command type (harder to compare).

### D-123 `GroundOutcome` reports the fallback reason and the backend latency
- **Date:** 2026-11-15 | **Status:** Proposed
- **Decision:** `GroundOutcome` has two new fields, also in `to_dict()` and in every JSONL log record: `fallback_reason` (only when `source` is `fallback`: `backend_error` if the last thing that happened was a backend error of any kind, including a malformed response envelope or a backend error during the retry; `invalid_output` if the backend answered twice and both answers failed validation) and `backend_latency_s` (only for `source` `llm`: the backend latency of the successful attempt, without a failed first attempt). `latency_s` stays the wall-clock time of the whole call. Cache hits have neither. The validator and the flow of `ground()` are unchanged.
- **Why:** E1 must re-run commands that failed for backend reasons but count invalid output as a real LLM failure, and it must report the latency of the answer itself, not of the retries.
- **Alternatives:** parsing the `errors` strings (fragile); summing or averaging the per-attempt latencies (mixes failed and successful calls).

### D-124 `names_only` scene-graph rendering (the E1 ablation)
- **Date:** 2026-11-15 | **Status:** Proposed
- **Decision:** `PromptBuilder` has a `scene_graph_style`, `"full"` (default, the existing `render_for_prompt`, unchanged) or `"names_only"` (new `render_names_only`), selected with `PromptBuilder.with_scene_graph_style()`. `names_only` renders "The building has N rooms:" and one `- ID: name` line per room: no areas, no doors or adjacency, no exterior-door note, and no definition of "next to". Everything else in the system prompt (the template text, vocabulary, few-shot examples) is the same, so the ablation changes only the building description. The few-shot examples are not changed for the ablation, so they still show the answers for the real layout.
- **Why:** the proposal's E1 ablation (the LLM with and without the scene graph).
- **Alternatives:** dropping the building description entirely (the model would not even know the room IDs); also removing adjacency text from the template (would change the template, not just the description).

### D-125 E1 methods, scoring and aggregation
- **Date:** 2026-11-15 | **Status:** Proposed
- **Decision:** `src/lang_grounding/e1.py`, CLI `python -m lang_grounding.e1 run`. Methods: `keyword` (the keyword table, no backend), `uniform` (equal prior), and `gemini_full`, `gemini_names_only`, `ollama_full`, `ollama_names_only`; the order given is the order run. Inputs: `data/e1_commands.json` and `--labels` (default `data/e1_labels_final.csv`); the label validator (D-121) runs first and the experiment refuses to run, writing nothing, if it reports errors (warnings are printed). Scoring per command and method: rooms ranked by `room_prior`; top-1 hit = the top room is labeled plausible; top-2 hit = at least one of the top two is. Tied rooms at the cut-off are scored with the expected value under random tie-breaking, in one function (`topk_hit`; ties within 1e-9): a uniform prior with 2 labeled rooms of 6 scores 2/6 for top-1 and 0.6 for top-2. Constraint check, LLM methods only: for a command with an `expected_constraint`, the LLM's `room_constraint` must equal it as a set; for any other command it must be null. Both rates are reported ("constraint match" and "constraint null"). Latency is the backend latency of the successful attempt (D-123). Aggregates per method, overall and per command type: top-1, top-2, both constraint rates, mean, median and p95 latency (linear interpolation, answered commands only), number of fallback rows, and number and rate of invalid-output rows. A command that never gets an LLM answer (invalid output, or backend errors through the last pass) is a miss in every rate, and is listed separately; the keyword-fallback result of such a call is never scored as an LLM result (its row has no ranking, targets or latency). The summary also has a full-versus-names-only table per provider and a hosted-versus-local latency table (all answered calls of a provider pooled).
- **Why:** the E1 definition in the proposal, with misses counted honestly; expected-value tie handling makes the uniform baseline well defined.
- **Alternatives:** breaking ties by room order (would make the uniform baseline depend on the order of the room list); counting fallback results as LLM answers (hides LLM failures).

### D-126 Pacing, re-runs and the cache in E1
- **Date:** 2026-11-15 | **Status:** Proposed
- **Decision:** E1 LLM runs never read or write the cache (`ground()` is called with `cache=None`), so latency is real. Calls to one provider start at least `--min-interval-s` (default 6) apart, tracked per provider and counted from the start of the previous call (a slow call already used up the wait); the clock and the sleep function are injectable. If `ground()` returns a fallback with `fallback_reason` `backend_error` (timeout, rate limit, network, malformed response), the command is re-run after a wait of `--backoff-s` (default 30, my choice) doubled for every further pass, up to `--max-passes` (default 3) passes in total. A fallback with `invalid_output` is not re-run: it is a real LLM failure, counted as a miss and reported through the invalid-output rate. Passes are visible in the per-command CSV and in `calls.jsonl`. With `--dry-run` there is no waiting.
- **Why:** the Gemini free tier limits the request rate; re-running only transport failures keeps the LLM's own mistakes in the results.
- **Alternatives:** pacing all providers together (would slow the local model for no reason); re-running invalid output (would hide an unreliable model).

### D-127 E1 outputs and dry run
- **Date:** 2026-11-15 | **Status:** Proposed
- **Decision:** Each run writes `results/e1/<UTC timestamp>/` (`--out-dir` changes the parent; the folder is meant to be tracked in git): `calls.jsonl` (one record per call, written as the run goes: the `ground()` log record, with raw responses and validation errors, plus the method, command ID, type and pass; baseline rows are included), `per_command.csv` (columns id, type, method, source, attempts, top1, top2, constraint_ok, latency_s, ranked_rooms, targets, rationale, and two extra columns, fallback_reason and passes; fractional top-1/top-2 values are tie scores), `summary.md` (the tables above, the settings, the models used, the commands without an LLM answer, and the scoring rules) and `failures.md` (every top-1 miss with the command, the labeled rooms, the ranking with probabilities, the rationale, a constraint mismatch if any, or the reason there was no LLM answer). The paths are printed at the end. `--dry-run` replaces the LLM backends by the fake backend and says "DRY RUN" in the summary; it is for checking the pipeline and its numbers mean nothing. Exit codes: 0 done, 1 the label file failed validation, 2 setup or option errors.
- **Why:** the outputs named in the E1 request; a log written as the run goes survives an interrupted run.
- **Alternatives:** one summary file only (no data for the failure analysis); writing the CSV incrementally too (only `calls.jsonl` is, to keep the writing simple).

## Phase 5: ROS 2 interfaces and the grounding service

### D-128 Package `semantic_msgs` and the `source` field
- **Date:** 2026-11-17 | **Status:** Agreed (`source` field confirmed by Kristika on 2026-11-17; the rest implements the Agreed D-003 to D-005)
- **Decision:** `ros/semantic_msgs` (ament_cmake, interfaces only, dependencies `std_msgs` and `geometry_msgs`) defines `msg/RoomProb.msg` (`room_id`, `prob`), `msg/Detection.msg` (`header` with frame `map`, `label`, `confidence`, `position`, `room_id`, `source` of `yolo` or `oracle`) and `srv/GroundCommand.srv` with the fields of "Interface specs" plus one new response field, `string source`, with values `llm`, `cache` or `fallback`. `cache_hit` stays (it equals `source == "cache"`). No other field changed.
- **Why:** the planner and the evaluation can then tell a keyword-fallback answer from an LLM answer, which the proposal's recovery rules and E2/E3 reporting need; `cache_hit` alone cannot say that.
- **Alternatives:** not exposing the source (a fallback prior would look like an LLM prior); replacing `cache_hit` by `source` (would change an Agreed interface for no gain).
- **To confirm with Kristika:** the new `source` field of `GroundCommand.srv`, and that her planner treats a `fallback` answer as a usable prior. (Both done: see the 2026-11-17 history entries and D-008.)
- **Evidence:** the package builds and generates the messages in both verified environments (Kristika's apt/WSL, 2026-11-17; Ansh's Mac/pixi, 2026-11-26, D-132). `GroundCommand` answers with `source` `llm` and `cache` were seen live, and `Detection` messages with source `oracle` were published by the oracle detector and read by the task manager. Not seen live: `source: fallback`, and a `Detection` with source `yolo`.

### D-129 Package `lang_grounding_ros` and the thin node
- **Date:** 2026-11-17 | **Status:** Proposed (verified live for the fake and Gemini backends on two setups; the rest is unverified, see Evidence)
- **Evidence:** Kristika's WSL setup, 2026-11-17: `backend:=fake`, `ros2 service call` returned `success=True`, target `banana`, six room probabilities, `source` `llm` then `cache`. Ansh's Mac/pixi, 2026-11-26: `backend:=fake` and `backend:=gemini` both work; the second identical call was a cache hit (`source` `cache`, 0.0004 s); the Gemini call took 1.2 s. Not exercised: `backend:=ollama` through the node, the start-up failure exit code 1, `log_dir` and `timeout_s` other than their defaults.
- **Decision:** `ros/lang_grounding_ros` (ament_python) provides the node `/ground_command` (service type `semantic_msgs/srv/GroundCommand`, executable `ground_command_node`) and `launch/ground_command.launch.py`. Only `ground_command_node.py` imports rclpy and `semantic_msgs`. The rest is plain Python so it can be tested in the `.venv`: `mapping.py` (library result to response fields), `handler.py` (timeout and failure handling) and `grounder.py` (loads the files once and calls `lang_grounding.ground.ground()`); no library code is copied. Parameters: `scene_graph_file`, `vocabulary_file`, `config_file`, `env_file`, `log_dir`, `timeout_s` (default 20) and one addition, `backend` (`gemini` default, `ollama` or `fake`), because the library needs to know which backend to use. An empty file parameter means the library default; a relative path is relative to the repository root (D-105). The config (and `.env`, through the library's loader, D-120), scene graph, vocabulary, prompts, keyword table, backend, cache (the library's cache directory) and log (`<log_dir>/grounding.jsonl`) are loaded or created once at start; a setup problem (missing key or model, bad file) is logged and the node exits with code 1. The launch file uses repository-relative defaults (the repository found from the launch file in a symlink install, from `SEMANTIC_ROOM_SEARCH_ROOT`, or from the `repo_root` argument) and arguments `repo_root`, `backend`, `timeout_s`.
- **Why:** D-010 (library plus thin wrapper); loading once keeps a call to the cost of the grounding itself; keeping the logic in plain modules makes it testable without ROS.
- **Alternatives:** logic inside the node class (untestable without rclpy); calling `ground()` with its defaults (reloads the config and prompts on every call); a service that selects the backend per request (not needed, and the key would have to be available for every backend).

### D-130 Failure behavior and the call timeout
- **Date:** 2026-11-17 | **Status:** Proposed (unit-tested only; not exercised live)
- **Evidence:** covered by `tests/test_ros_node.py` (mapping, failure, timeout and a timeout error raised by the library). Not exercised live: any `success: false` path (timeout, library exception, empty command), and a `source: fallback` answer.
- **Decision:** A call returns `success: false` with a short one-line `error` (`ExceptionType: message`, at most 200 characters), `latency_s` set to the time spent, `source` empty and all other fields empty, when: the command is empty (the library is not called), the library raises, the call is not finished after `timeout_s` (`timed out after N s`), or the library result has an unexpected shape. The node never raises out of the callback. A result from the keyword fallback is not a failure: the library already answers backend errors and invalid output with the fallback (D-014), so that call returns `success: true` with `source: fallback`, the fallback prior and an empty `error`; the fallback reason stays in the JSONL log. A timed-out library call cannot be killed; it keeps running in a worker thread until the backend's own timeout (a start-up warning says when that is longer than `timeout_s`). `GroundingHandler` also cancels the call if it has not started.
- **Why:** the planner always gets either a usable prior or a clear "no prior"; an exception inside an rclpy callback would stop the executor.
- **Alternatives:** `success: false` for fallback answers (the planner would lose the prior that D-014 exists to provide); killing the worker (not possible for a thread; a process pool would cost more than it saves).
- **To confirm with Kristika:** that her planner handles `success: false` (no prior: for example, search rooms in a default order) and `source: fallback`.

### D-131 Threading
- **Date:** 2026-11-17 | **Status:** Proposed (the node ran under the real executor; concurrency itself is unit-tested only)
- **Evidence:** the node served the calls above under the `MultiThreadedExecutor` on both setups. Not exercised live: a slow call while another is served, and worker threads saturated by abandoned calls (`tests/test_ros_node.py` covers a slow call not blocking another).
- **Decision:** The node spins in a `MultiThreadedExecutor` with 4 threads and the service is in a `ReentrantCallbackGroup`. Each request waits, with the timeout, for a library call that runs in a worker thread pool of 4 threads (`GroundingHandler`), so a slow call neither blocks other callbacks nor lasts longer than `timeout_s` for its caller. The library calls share the cache (one file per key, written atomically), the logger (one appended line per call) and the backend objects (no mutable state in the Gemini and Ollama backends), which is safe for concurrent use. If calls keep timing out, the worker threads can all be busy with abandoned calls; later requests then time out too until those calls end.
- **Why:** the planner and other nodes must keep running while a call is slow.
- **Alternatives:** an asyncio service callback (support depends on the ROS distribution); calling the library directly in the callback (no timeout possible).

### D-132 Import path and the two verified ROS environments
- **Date:** 2026-11-17, updated 2026-11-26 | **Status:** Proposed (verified in both environments below; promote when you agree)
- **Decision:** The ROS packages run in a ROS 2 Jazzy environment that is separate from the repository's Python 3.12 `.venv`. Two environments have been verified. (a) Kristika's apt ROS 2 Jazzy on Ubuntu 24.04 in WSL, system Python 3.12: the first verified build (2026-11-17), `colcon build --symlink-install --base-paths <repo>/ros` from `~/ros2_ws`, and `pip install --user --break-system-packages "pydantic>=2"` (Ubuntu's own python3-pydantic is 1.x). (b) Ansh's Mac, ROS 2 Jazzy in a pixi (RoboStack) workspace `~/Desktop/sem3/Robotics/ros_sim`, Python 3.12.14, Gazebo GUI on (verified 2026-11-26): `pixi add pydantic`; symlinks `ros_sim/src/{semantic_msgs,lang_grounding_ros,house_sim}` to `<repo>/ros/...`; `colcon build --symlink-install --packages-select semantic_msgs lang_grounding_ros house_sim` from inside `ros_sim`; every command is run as `pixi run bash -c "source install/setup.bash && <command>"` from inside `ros_sim` (not a login shell); `SEMANTIC_ROOM_SEARCH_ROOT=<repo>` is exported for the launch files. In both, the node imports the library from the repository through `PYTHONPATH` (`<repo>/src`, set for the node by the launch files; the task manager also gets `<repo>/ros/house_sim/scripts`) instead of installing it, and pydantic must be installed in the environment. Both Pythons are 3.12, so the library's `requires-python >= 3.12` holds, although `PYTHONPATH` use does not check it. With `--symlink-install` the installed scripts of `house_sim` are symlinks to the sources, so `ros2 run house_sim ...` needs the source files to be executable: `chmod +x ros/house_sim/scripts/*.py` was needed on the Mac because git had them non-executable (committing the executable bit would remove this step). If the library cannot be imported, the node's import error says to set `PYTHONPATH` and install pydantic. `docs/ROS.md` has the steps. The Mac setup steps above do not export `PYTHONPATH`, so it was the launch files' `additional_env` that supplied the import path there (including `<repo>/ros/house_sim/scripts` for the task manager); `ros2 run` without the launch file was not tried.
- **Why:** D-010 and "do not duplicate library code into the ROS package".
- **Alternatives:** `pip install -e .` in the pixi environment (fails if its Python is older than 3.12); copying the library into the ROS package (two copies to keep in sync).

## Phase 6: Room-order planner and E2 baselines (both; written by Kristika's side)

### D-140 Planner module: ROS-free, in `house_sim`
- **Date:** 2026-11-20 | **Status:** Proposed (needs Ansh's review: planner and baselines are a "Both" item in the proposal)
- **Decision:** The room-order planner and the three E2 baselines live in `ros/house_sim/scripts/room_order.py`, standard library only, tested with plain pytest in `tests/test_room_order.py` (importlib loading, like `touch_logic.py`). The task manager will call `next_room()` once per room, after each room is searched, because travel costs depend on the robot's current pose (greedy rule of the proposal, Step 2).
- **Why:** the task manager will run next to the touch controller in `house_sim`, and the scripts there already share ROS-free helpers this way; no new package or `PYTHONPATH` setup.
- **Alternatives:** `src/lang_grounding/planner.py` (puts search logic into the grounding library; the ROS side would need D-132's `PYTHONPATH` route); a new Python package (more setup for one module).

### D-141 Cost terms of the ratio rule
- **Date:** 2026-11-20 | **Status:** Proposed
- **Decision:** `r* = argmax over unvisited r of P(r | u) / (c_travel(r) + c_search(r))`, both costs in meters. `c_travel(r)` is the path length from the robot's current pose to the room's nearest viewpoint: in the task manager from Nav2 (path to each viewpoint), offline and in tests the straight line (`straight_line_travel`, ignores walls). `c_search(r) = k × (number of viewpoints)`, with `k = search_cost_per_viewpoint = 2.5` m as a first guess for one 360° turn plus the short moves around it. To be replaced by the measured turn time × the robot's mean speed once the task manager runs.
- **Why:** the proposal defines `c_travel` as the Nav2 path length and `c_search` as growing with area via the number of viewpoints; the viewpoint count already reflects area and line of sight (D-080). One unit (meters) keeps the ratio meaningful.
- **Alternatives:** `c_search` proportional to room area (ignores walls and shape; viewpoints already cover that); both costs in seconds (needs speeds we have not measured yet); `c_travel` to the room centroid (the centroid of LR is not guaranteed to be inside it).

### D-142 Ties, zero probability and unreachable rooms
- **Date:** 2026-11-20 | **Status:** Proposed
- **Decision:** Ties are broken by smaller `c_travel`, then by room ID, so every run is deterministic. A room with probability 0 scores 0 and is searched last, but it is still searched (completeness). A room with infinite travel cost (no Nav2 path) also scores 0 and comes last; skipping a blocked room ("try the next viewpoint, then skip the room", proposal Step 3) is the task manager's job: it marks the room as visited. The planner prior follows D-008: `success: false` gives a uniform prior, any successful answer (`llm`, `cache` or `fallback`) is used as returned, renormalized (`planner_prior`). **Note (2026-11-30):** since the D-008 amendment the task manager never reaches the uniform-prior branch: a trial whose grounding call fails ends at once as `error` / `grounding_failed` (D-160) and counts as a failed trial; the branch stays for offline use of `room_order.py`. Rooms in `no_target_rooms` (E) are removed before `next_room()` is called (D-161), so the planner only sees searchable rooms.
- **Why:** reproducible trials (same seed, same order); the proposal requires that zero-probability rooms are still visited.
- **Alternatives:** random tie-breaking (trials no longer repeatable); dropping zero-probability rooms (search not complete).

### D-143 E2 baselines
- **Date:** 2026-11-20 | **Status:** Proposed
- **Decision:** `nearest`: the unvisited room with the smallest `c_travel` (same tie rule). `sweep`: the fixed order E, K, LR, D, B2, B1 for every trial, a parameter (`sweep_order`) checked to list each room once; it follows the doors from the start in E (E–K, K–LR, then the rooms off LR). `oracle`: the room that really holds the target first (from the scenario's truth file), then nearest-first if the target is somehow not found there.
- **Why:** the four strategies of E2 in the proposal; all use the same `next_room()` call, so the task manager and the harness need no strategy-specific code.
- **Alternatives:** a sweep order by room ID (drives back and forth across the house, an unfairly weak baseline); an oracle that stops after the true room (a missed detection would end the trial instead of continuing).

### D-144 Viewpoint order inside a room
- **Date:** 2026-11-20 | **Status:** Proposed
- **Decision:** The robot visits a room's viewpoints in the order of the shortest open path from its current position (straight-line distances, all orders tried: at most 3! = 6 for 1–3 viewpoints). After a room, the planner's next choice starts from the last viewpoint visited.
- **Why:** the order inside a room is not part of the proposal's rule; exhaustive search is exact and trivial at this size.
- **Alternatives:** the order stored in the scene graph (it has no meaning, D-047/D-080); nearest-neighbor (not always the shortest).

## Phase 7: Oracle detector (Ansh)

### D-150 Oracle detector: pure library plus thin node
- **Date:** 2026-11-26 | **Status:** Proposed (verified live on the Mac/pixi setup, 2026-11-26; partly, see Evidence)
- **Evidence:** the detections published match `data/objects_demo.json`: positions, `room_id`, frame `map`, source `oracle`, confidence 1.0; the task manager received them and acted on them (D-160). From K and LR no bedroom objects were detected, so walls block the view. The TF warning printed before AMCL is initialized is expected: the `map` frame appears once the initial pose is set. Not exercised or measured live: the 3-tick confirmation and the 2 Hz re-publish limit (unit-tested), `noise_std` above 0, `use_sim_time` false, the first-confirmation log lines.
- **Decision:** The logic is `src/lang_grounding/oracle_detector.py` (standard library plus the scene graph loader, no ROS): `load_objects`, `CameraPose` and `in_view`, `OccupancyGrid` and `VisibilityChecker`, `ConfirmationFilter`, and `OracleDetector.tick(cam_pose, now)`. The ROS part is in `ros/lang_grounding_ros`, next to the `/ground_command` node: `oracle_detector_node.py` (executable `oracle_detector_node`, node `oracle_detector`), a plain glue module `oracle.py` that loads the files, and `launch/oracle_detector.launch.py`. A timer ticks at 5 Hz (`hz`). Each tick takes the camera pose from TF, finds the objects that are in view and visible (D-151, D-152), and an object is published only after 3 consecutive such ticks (0.6 s at 5 Hz; the counter resets as soon as it is not in view or visible, or if TF is missing, so a detection is never confirmed across a gap; D-005 requires confirmed detections only). A confirmed object is published on `/semantic/detections` (`semantic_msgs/Detection`, queue depth 10) at once and then at most every 0.5 s (2 Hz) while it stays confirmed; after leaving view and being confirmed again it is published at once. Each message: `header.frame_id` `map`, `header.stamp` the current (simulated) time, `label`, `confidence` 1.0, `position` the object's centre in the map frame, `room_id` (D-154), `source` `oracle`. The first confirmation of each object is logged at info level. Optional gaussian noise (`noise_std`, default 0, per axis, seeded by `seed`) is added to the published position only; visibility uses the true position, and `room_id` is that of the published position. Parameters: `objects_file`, `scene_graph_file`, `vocabulary_file`, `map_file`, `max_range`, `min_range`, `hz`, `noise_std`, `use_sim_time`, plus extras `seed`, `hfov`, `camera_frame`, `tf_max_age_s`.
- **Why:** the same pattern as D-010: the detector logic is testable without ROS, and the E2 to E4 experiments and the task manager can run before YOLO exists (proposal: oracle detector first).
- **Alternatives:** logic inside the node (untestable without rclpy); publishing every tick (floods the topic and skips the confirmation rule); a detection per object edge instead of a periodic re-publish (a late subscriber would miss it).

### D-151 Visibility: walls block the view
- **Date:** 2026-11-26 | **Status:** Proposed (the map assumptions need Kristika's confirmation)
- **Evidence:** on the Mac, ray casting on `house_map.yaml` ran: from K and LR no objects of the bedrooms were detected. Not exercised live: the same-room fallback without a map, and lines of sight through a doorway (checked in `tests/test_oracle_detector.py` on the real map only).
- **Decision:** An object is visible if the straight line from the camera to the object's centre crosses no occupied cell of the static occupancy map (`ros/house_sim/maps/house_map.yaml` and the PGM it names, parameter `map_file`): the map is read like `map_server` does (resolution, origin, `negate`, `occupied_thresh`; 8-bit P5 or P2 PGM; the image is top row first, the grid is bottom-up), the line is traversed cell by cell, the cells holding the camera and the object are not tested, and a point outside the map is never visible. If the map is not given, missing or unreadable, visibility falls back to "same room only" (point-in-polygon on the scene graph; a camera within 0.1 m of a room boundary, for example in a doorway, counts as in both rooms) and one clear warning is logged at start-up; in that mode objects in another room are never detected, even through an open door. Targets and clutter are not in the static map (D-090), so they do not block the view. Doors are not closed in the simulation except the exterior one (D-052), which is an occupied panel on the map. A test checks the map orientation and three lines of sight on the real map (K to K clear, K to D blocked, K to LR clear through the doorway).
- **Why:** the proposal's oracle must not see through walls; ray casting on the same map Nav2 uses needs no new data and handles doorways; the fallback keeps the node usable without the map.
- **Alternatives:** same room only as the only rule (blind to objects visible through a doorway); casting rays in Gazebo (needs the simulator); occlusion by clutter and targets (they are not in the map; adding them would need their footprints).
- **To confirm with Kristika:** the map location and that it is the static map with walls and the closed exterior door occupied and no objects or clutter on it.

### D-152 Field of view, range and the body-style camera frame
- **Date:** 2026-11-26 | **Status:** Proposed (the range default was settled by D-155, 3.0 m)
- **Evidence:** detections came from the camera pose in TF (nothing hardcoded) and the objects seen were the expected ones. The field-of-view and range limits were not measured live (no object was placed at an edge).
- **Decision:** The camera frame is `camera_rgb_frame` (D-097), body-style: x forward, y left, z up, not an optical frame. The camera pose is the TF `map` to `camera_rgb_frame`; no offset from `base_link` is hardcoded. A point in the camera frame is in view if x > 0, the azimuth `atan2(y, x)` is within half the horizontal field of view (positive azimuth is the left of the image centre), the elevation `atan2(z, x)` is within half the vertical one, and the distance (3D, to the object's centre) is between `min_range` (default 0.3 m) and `max_range` (default 3.0 m since D-155, was 5.0 m; both parameters). hfov = 1.02974 rad (D-097); the picture is 16:9, so vfov = 2·atan(tan(hfov/2)·9/16), about 35°. Only the object's centre is tested, not its extent. The camera sits 0.117 m above the floor, so floor objects drop out of the vertical field of view when closer than about 0.3 m (as D-098 notes for the depth camera); `min_range` 0.3 m has the same effect.
- **Why:** these are the specified rules; using TF keeps the oracle consistent with the robot's real camera pose.
- **Resolved (2026-11-30):** the first default, 5.0 m, was more generous than the 3.0 m camera range that D-081 assumed for the viewpoint coverage; D-155 agreed on 3.0 m for E2 and E3 and it is now the default. Both numbers are still untested guesses for a real detector.
- **Alternatives:** an optical frame (not what the model publishes); testing the object's footprint (more realistic at the image border, more code); a depth-image check instead of the map (needs the depth camera and a model of occlusion).

### D-153 Objects file, vocabulary filter and decor
- **Date:** 2026-11-26 | **Status:** Proposed (the file assumptions need Kristika's confirmation)
- **Evidence:** `data/objects_demo.json` was read live and its objects published with the right labels, positions and rooms. Decor entries (labels outside the vocabulary) were not exercised: the demo file has none.
- **Decision:** The detector reads `data/objects_<scenario>.json` exactly as written by `house_objects.py` (D-074): `scenario`, `frame` (`map`), `units` (`m`), and `objects`, each with `name`, `label`, `room`, `position` [x, y, z] (centre of the object), `yaw`, `height`, `radius`. Only `name`, `label`, `position` (and `height` for a position without z) are used for detection; a position of only [x, y] gets z = height / 2. An object is kept only if its label is in `configs/vocabulary.json`; all others (decor) are ignored, and their labels are listed in the start-up log. For an ignored label only `name` and `label` have to be present. A frame other than `map`, units other than `m`, duplicate names and a malformed kept entry stop the node at start-up. At the time of writing the demo file has the 12 target objects in K, D, LR, B1 and B2; the entry hall E has no entries (decor only, as planned), so nothing is detected there until decor is added.
- **Why:** the detector must not invent fields or publish objects it has no class for.
- **Alternatives:** reading the scenario YAML (it holds no heights and needs the placement code); detecting decor too (the vocabulary is the detector's contract).
- **To confirm with Kristika:** that decor, if added, goes into the same file with labels outside the vocabulary, and that the `position` of every entry is the object's centre in the map frame.

### D-154 `room_id`, TF lookup, launch and node conventions
- **Date:** 2026-11-26 | **Status:** Proposed (verified live on the Mac/pixi setup; the stale-TF case is not)
- **Evidence:** `room_id` in the live detections matched the objects' rooms; the latest-transform TF lookup worked once AMCL had published `map`; `oracle_detector.launch.py` with its repository-relative defaults started the node. Not exercised: a TF older than `tf_max_age_s`.
- **Decision:** `room_id` (D-007) comes from `SceneGraph.room_at(x, y)` (new, in `scene_graph.py`): the first room whose polygon contains the point (even-odd test, so the L-shaped LR is handled), `""` if none; `SceneGraph.rooms_at(x, y, tol)` returns all rooms containing the point or within `tol` metres of its boundary. TF: the node asks for the latest `map` to `camera_rgb_frame` transform and treats it as missing if it is older than `tf_max_age_s` (default 0.5 s) in the node's clock, instead of asking for an exact time (which fails with an extrapolation error whenever TF is slightly behind). With no usable TF the tick has nothing in view (counters reset) and a throttled warning is logged. Simulated time comes from `use_sim_time` (launch argument, default `true`, as in `house_world.launch.py`). The launch file follows `ground_command.launch.py` (D-129): repository found from the launch file in a symlink install, from `SEMANTIC_ROOM_SEARCH_ROOT` or from `repo_root`; `<repo>/src` is put on the node's `PYTHONPATH`; defaults are repository-relative because `objects_<scenario>.json` and the scene graph are in `data/`, not in an installed share directory; the map default is the committed `ros/house_sim/maps/house_map.yaml`, identical to the installed copy under the `house_sim` share directory. The node never raises out of the timer callback.
- **Why:** consistency with D-007 and with the existing launch files; robust TF handling.
- **Alternatives:** the installed share path for the map (requires `house_sim` to be built and sourced); an exact-time TF lookup with a timeout (stalls the timer).

### D-155 Oracle detection range for E2 and E3
- **Date:** 2026-11-26 | **Status:** Agreed (3.0 m; Kristika, 2026-11-29). Code default changed to 3.0 m on 2026-11-30 (library, node parameter and launch argument); `max_range` stays a parameter. Still to do: run E2/E3 and say in the results that they used 3.0 m.
- **Decision:** use `max_range` 3.0 m for the oracle detector in E2 and E3, the same number as the viewpoint coverage `camera_range` (D-081). It is now the default in `oracle_detector.py` (`DEFAULT_MAX_RANGE`), in `oracle_detector_node.py` and in `oracle_detector.launch.py`; a run with another value (for example `max_range:=5.0`, the former default) must say so, because `max_range` is a parameter of `oracle_detector.launch.py`. `tests/test_oracle_detector.py` checks the default and that it can still be overridden.
- **Why:** the viewpoints were chosen so that a 360° turn covers a room within 3.0 m; with 5.0 m the oracle would see objects the viewpoint plan did not count on, which makes the search look better than the plan promises. Neither number has been measured against a real detector.
- **Alternatives:** keep 5.0 m (more generous to every strategy, but disagrees with D-081); change `camera_range` in the layout to 5.0 m (changes the viewpoints Kristika generated).

## Phase 8: Task manager (one search trial)

### D-160 Task manager: trial loop without ROS, thin node, end states
- **Date:** 2026-11-26 | **Status:** Proposed (two trials verified live on the Mac/pixi setup; other end states unverified)
- **Evidence:** t001 "find the banana" (`ours`): `found_touched`, 40.6 s simulated, path 7.0 m, 0 collisions, touch gap 0.049 m, Gazebo check PASS; the banana was detected at 10.3 s while the robot was still driving to the viewpoint. t002 "find the teddy bear" (`ours`): rooms LR then B2, `found_touched`, 92.2 s, path 14.9 m, 0 collisions, gap 0.134 m, PASS. Not exercised live: the end states `found_touch_failed`, `not_found`, `timeout` and `error`, the exit codes, and the start-up check (exit code 2).
- **Decision:** `ros/lang_grounding_ros/lang_grounding_ros/trial.py` (no ROS) holds the loop and the bookkeeping; `task_manager_node.py` (executable `task_manager_node`, node `task_manager`) is the robot side and `launch/task_manager.launch.py` the launch file. One process runs one trial and exits. Inputs are ROS parameters: `command`, `strategy` (ours, nearest, sweep, oracle, as in `room_order.py`), `scenario`, `trial_id`, `seed` (recorded only: the planner is deterministic, D-142), `timeout_s` (600 simulated seconds), `output_dir`, and the settings in docs/ROS.md. The loop calls a `Robot` interface (time, pose, grounding, Nav2 costs and goals, turning, stopping, touching), so a fake robot tests it in the `.venv`; `room_order.py` is passed in as a module and is not rewritten. Flow: ground the command once (all strategies, D-162) → prior over the searchable rooms (D-161) → `next_room()` one room at a time with costs (D-163) → drive to the room's viewpoints in the shortest order (D-144) and turn 360° at each → any qualifying detection cancels the motion and starts the touch (D-162, D-164) → record. End states: `found_touched`, `found_touch_failed`, `not_found` (all rooms searched), `timeout`, `error`. Exit code: 0 for the first four, 1 for `error` (a record is written), 2 for bad inputs or when TF, Nav2 or `/ground_command` are not available within `startup_timeout_s` (no record). A grounding failure (`success: false` or no targets) is `error` with reason `grounding_failed`: the trial has no target list. Per the D-008 amendment (Kristika, 2026-11-29) this is a failed trial, not a search with a uniform prior: the E2/E3 summaries must count it as a failure in the success rate, not drop it as an infrastructure error (exit code 1, the record is written). The searched rooms exclude `no_target_rooms` (D-161); the same rule binds the harness, which must never place a target there. An exception anywhere in the loop is `error`, never a crash.
- **Why:** the harness for E2 to E4 needs one reliable call per trial; the split keeps the logic testable and Kristika's planner and touch code the single source.
- **Alternatives:** a long-running node taking trials over a service (more state to reset between trials); one script mixing ROS and logic (untestable without Gazebo); `error` also exiting 0 (the harness could not tell a broken run from a result).

### D-161 Rooms never searched: `no_target_rooms`, default E
- **Date:** 2026-11-26 | **Status:** Proposed (the E exclusion confirmed by Kristika on 2026-11-29, with the rule below; other parts unverified)
- **Rule added (Kristika, 2026-11-29):** because E is never searched, the E2/E3 placement (80% plausible, 20% implausible) must never put a target in E or any other room in `no_target_rooms`; the trial runner should check this when it writes a scenario.
- **Evidence:** E was not visited in t001 or t002. Not exercised: other `no_target_rooms` values, and the sweep baseline without E.
- **Decision:** The rooms in `no_target_rooms` (parameter, comma-separated, default `E`) are removed from the planner's room list: they are not searched or visited. The grounding prior for the other rooms is renormalized to sum to 1 (uniform if it has no mass there). The sweep baseline uses the planner's fixed order without those rooms. All four strategies use the same list, so E2 compares them on the same rooms. Unknown room IDs, or excluding every room, stop the trial before it starts.
- **Why:** the entry hall holds decor only (D-153), so it cannot hold a target; searching it would only add time to every strategy.
- **Alternatives:** keep E and rely on the prior to rank it last (the baselines would still waste a visit); exclude E in the planner (changes Kristika's code).

### D-162 Grounding, targets, and the success rule
- **Date:** 2026-11-26 | **Status:** Proposed (the success rule ran live once per trial; baselines and multi-target are unverified)
- **Evidence:** in t001 the first qualifying detection (banana) cancelled the motion and started the touch. Not exercised live: multi-target commands, a detection below the threshold, `nearest`, `sweep` or `oracle` using the same target list, and the oracle strategy's room choice.
- **Decision:** Every strategy calls `/ground_command` once with the command, so all methods search for the same target list (`response.targets`, logged with the grounding source and latency, `targets_source` `ground_command`); only `ours` uses the prior. A trial is a success candidate when a detection arrives with a label in the target list (any of them for a multi-target command) and `confidence` at least `confidence_threshold` (default 0.5; the oracle sends 1.0, a detector with real scores will need tuning); the earliest such detection wins. Detections that arrived before the trial started are ignored. Two rules from Kristika's answers (2026-11-29): a failed grounding call is a failed trial for every strategy (D-008 amendment, D-160), because without a target list there is nothing to search for; and E is never searched, so the E2/E3 trial runner must never place a target in E (D-161), which keeps every trial solvable by every strategy. No further confirmation is added: the detector already requires 3 consecutive ticks (D-150). The oracle strategy needs the true room: the candidate room of the first object in the objects file whose label is the first-listed target that exists there; if there is none it uses nearest-first and notes it in the record.
- **Why:** the same targets for every method make E2 a comparison of room orders only; the threshold keeps a low-confidence YOLO detection from stopping a search.
- **Alternatives:** baselines with the command's own keyword targets (different target lists would confound E2); requiring two detections (more time, and the detector already confirms).

### D-163 Moving: costs, viewpoints, turning, interruptions
- **Date:** 2026-11-26 | **Status:** Proposed (Nav2 costs, Nav2 spin and the interrupt verified live; the fallbacks are not)
- **Evidence:** `travel_cost_source` was `nav2`; in t002 the planner chose B2 over B1 on cost (3.755 m against 4.181 m); the Nav2 spin worked; a detection cancelled the Nav2 goal while driving to the viewpoint; `room_order.py` was found through `PYTHONPATH`. Not exercised live: `spin_method` `cmd_vel` and the repeat after a failed Nav2 spin, a skipped viewpoint or room, the straight-line cost fallback, and the other strategies.
- **Decision:** `c_travel` is the Nav2 path length (`getPath`) from the robot to each unvisited room's nearest viewpoint; rooms Nav2 gives no path for count as infinite (score 0, last, D-142), and if Nav2 gives nothing at all the straight line of `straight_line_travel` is used; the record says which (`nav2`, `straight_line`, `mixed`), counted over the room choices actually made (the last check, which finds no room left, records nothing). The robot drives to the room's viewpoints in the shortest order (`viewpoint_order`), `goToPose` with a timeout (`goto_timeout_s`, 180 s simulated), then turns 360° in place. The turn uses the Nav2 spin behavior by default (`spin_method` `nav2`; `cmd_vel` is the alternative, an own rotation of 0.6 rad/s measured with odometry); if the Nav2 spin fails the turn is repeated with `cmd_vel` and the record's `spin_method` becomes `nav2+cmd_vel`. A viewpoint that cannot be reached is skipped; if none of a room's can, the room is skipped and marked visited (proposal Step 3; `rooms_skipped`). A room is marked visited after its viewpoints are done. A qualifying detection cancels the Nav2 task or the turn within about 0.1 s (the interrupt is checked while waiting), then the touch step starts. `room_order.py` is imported from `<repo>/ros/house_sim/scripts` through the node's `PYTHONPATH` (the launch file sets it) because `house_sim` does not install it.
- **Why:** D-141 and D-144 as written; the Nav2 spin is the standard behavior and a simple fallback keeps a trial from failing on it.
- **Alternatives:** straight-line costs only (ignores walls); `cmd_vel` turning only (open-loop timing, not logged by Nav2).

### D-164 Touch step reuses `touch_target.py`; change to Kristika's file
- **Date:** 2026-11-26 | **Status:** Agreed (reviewed and accepted by Kristika on 2026-11-29, with the truth-check change of D-176; the unexercised outcomes below are still unverified live)
- **Evidence:** the touch ran live through the task manager with `--position`: t001 gap 0.049 m, Gazebo check PASS; t002 gap 0.134 m, PASS. `ros2 run house_sim touch_target.py` needed the source scripts to be executable (`chmod +x`, D-132). Not exercised: `no_object_match`, `truth_fail`, `no_result`, `touch_timeout`, and a missing Gazebo verdict.
- **Decision:** The touch is `touch_target.py` run as a process (`ros2 run house_sim touch_target.py ...`), so its logic is reused unchanged. `touch_target.py` got three optional arguments: `--position X Y Z` (the target position in the map frame, replacing the scenario lookup; z is not used), `--label` (the class, needed to get the footprint radius and near-side height from the catalog) and `--yaw` (for the `--truth` check). `--name` stays required: it is the Gazebo model name that identifies the target in `/bumper` contacts. Without `--position` the script behaves as before. The task manager identifies the model from the detection: the object of the same label in the objects file nearest to the detected position, within 0.5 m (this uses the ground-truth file, which is fine for the oracle detector; a YOLO detector will need another way to name the touched model, or contacts matched by label). If no object matches, the trial ends `found_touch_failed` (`touch:no_object_match`). The process is started with `--no-back-off` (the trial ends at the touch) and `--truth` (D-094, parameter `touch_truth`, default true) and the node keeps spinning meanwhile, so bumper and odometry still reach the counters. Its `RESULT` and `TRUTH` lines are parsed: the touch succeeds only if the controller says SUCCEEDED and, when the Gazebo check printed a verdict, it is PASS (outcome `truth_fail` otherwise); without a verdict the controller's result stands. Since D-176 that check reads the target's real pose from Gazebo (`gz model -m <name> -p`), not the position the task manager passed or the scenario file, so it stays an independent check with a noisy or YOLO detector; the `TRUTH` line now ends with `; target <x> <y> <yaw> from gazebo|given)`, which `_TRUTH_RE` still matches. A touch that prints no `RESULT` is `no_result`; one that exceeds `touch_wall_timeout_s` (600 real seconds) is stopped and is `touch_timeout`. The record has outcome, gap, bearing and the Gazebo check.
- **Why:** do not rewrite Kristika's logic; D-094 says the acceptance must not rest on the controller's own estimate.
- **Alternatives:** importing a refactored `touch_target` function (a larger change to her file, and it needs ROS in the caller); a position-only mode without a name (the servo needs the name for contacts).
- **Told to Kristika and accepted (2026-11-29):** `touch_target.py` changed (the new options, and its import of `footprint_radius` from `house_objects`); `room_order.py` is not in the CMake install list.

### D-165 Collision count and path length
- **Date:** 2026-11-26 | **Status:** Proposed (recorded live; the counting of real contacts is unverified)
- **Evidence:** both trials recorded 0 collisions and a path length (7.0 m and 14.9 m, not compared with an independent measure). The counter's positive cases (episodes, the ignored target) are unit-tested only; no real bumper contact other than the touch was exercised.
- **Decision:** The task manager subscribes to `/bumper` (as `touch_target.py` does) and counts collisions as contact episodes: a model that appears in the contact set after not touching the robot for 0.3 s (the hold time used in `touch_target.py`) is one new collision, however long it stays in contact; the robot's own links do not count. During the touch step the target model is ignored (the final touch contact with it is not a collision), while contacts with anything else still count. A contact with the target model before the touch step counts as a collision, because it is not the touch. The record has the count and the list of models. Path length is the sum of distances between successive wheel-odometry poses sampled every 0.1 s (simulated), ignoring steps over 0.5 m as pose glitches (a sample step at the top speed of 0.26 m/s is 0.026 m, so 0.5 m allows about 2 s of missed samples at full speed but rejects a pose reset or jump; changed from 1 m after a test showed that a 5 m jump must not count). Both run for the whole trial, including the touch process.
- **Why:** E3 needs a collision metric that does not punish a successful touch; odometry is continuous where AMCL jumps.
- **Alternatives:** counting every bumper message (inflated by one long contact); ignoring the target for the whole trial (hides accidental bumps into it).

### D-166 Timeouts, never hanging, and the trial record
- **Date:** 2026-11-26 | **Status:** Proposed (the record is verified live; the timeouts are not)
- **Evidence:** the record of both trials had the times, path length, collisions, room order, touch gap and bearing. Not exercised live: the simulated and real overall timeouts, the per-wait limits, an `error` record, and the exit codes.
- **Decision:** The trial has an overall simulated-time limit (`timeout_s`, 600) and a real-time limit (`wall_timeout_s`, 1800) so that a stalled simulation cannot hang it; every wait inside has its own limit (`/ground_command` call in real seconds, Nav2 goal and turn in simulated seconds, with a real-time guard on a cancel that Nav2 never confirms, the touch process in real seconds). At a timeout the motion is stopped and the end state is `timeout`. The record (one JSON line in `<output_dir>/trials.jsonl`, default `<repo>/results/trials`) holds: trial_id, strategy, command, scenario, seed, timeout, no_target_rooms, threshold, start time (UTC) and simulated start; targets and their source; grounding (success, source, latency, model, error, constraint); the prior over the searched rooms; the room order visited; skipped rooms; arrival time per room (simulated seconds since the start); per-decision log (time, room, cost source, travel costs, infinite as null); simulated time to the first detection and to the finish; path length; collision count and models; detections received; the qualifying detection; the touch (model, success, outcome, gap, bearing, Gazebo check); spin method; travel cost source; result and failure reason; notes. One summary line is printed. Infrastructure errors (exit code 2) write no record.
- **Why:** the harness needs one parseable record per trial and no stuck processes.
- **Alternatives:** a record also for infrastructure errors (the harness would have to filter them out of the statistics).

### D-167 YOLO detector: realistic models exist for 10 of 12 classes
- **Date:** 2026-11-26 | **Status:** Accepted (2026-11-30: closed by D-187; the YOLO spike was NO-GO with off-the-shelf weights, so E2/E3 use the oracle detector and YOLO is a negative result; the node, evaluator and docs stay in the repository)
- **Outcome (2026-11-30):** the detector was built (D-180 to D-186) and run: recall 0 of 4 on the covered classes, best raw scores 0.50 (laptop, once), 0.16 (cup), 0.06, 0.05; domain gap and small size are the likely causes (D-187, docs/YOLO.md). The follow-ups listed below (retuning the confidence threshold, naming the touched model without the objects file) are moot unless a fine-tuned detector is built.
- **Update (2026-11-30, later):** the detector node, its tracker and the spike evaluator are written (D-180 to D-185) but have not run; the go/no-go for E2/E3 with YOLO comes from the spike (D-185), run on the Mac by Ansh. Still open: which classes to name in a YOLO result, retuning `confidence_threshold` of the task manager (D-162) for real scores, and naming the touched model without the objects file (D-164): the task manager still looks it up there, which is fine for the spike but is a ground-truth lookup.
- **Update (2026-11-30):** realistic Fuel models are in for 10 of the 12 classes (D-170 to D-175): banana, orange, sandwich, bottle, cup, bowl, book, laptop, cell phone and teddy bear. **Apple and remote are still plain shapes** (no Fuel model), so a COCO detector will not find them: any YOLO result must name the classes it covers (the 10, or fewer if some are not detected reliably), and E2 to E4 with YOLO either use only those classes or say that apple and remote were detected by the oracle only. Banana and sandwich are weak matches (D-170) and teddy bear lies on its back, so recognition per class has to be measured, not assumed. The trials and touch runs on the Mac were made with the plain shapes and have not been repeated on the realistic models.
- **Decision (open, original wording):** the YOLO detector (`source: yolo`) could not be built or tested because the objects in the simulation were the placeholder shapes of `objects/catalog.yaml` (colored boxes, cylinders and spheres, D-070), which a COCO-trained detector will not recognize. The proposal's switch from the oracle to YOLO needs realistic models first (D-070 names Gazebo Fuel models as the intended replacement). Two follow-ups when it is built: the confidence threshold of the task manager (D-162) must be tuned for real scores, and the touched model can no longer be named from the objects file (D-164): contacts will have to be matched by label, or the detector will have to give the model name.
- **Why:** recorded so that the missing piece is visible; the oracle detector covers E2 to E4 until then, and the proposal's dates for the YOLO switch (Nov 20 to 25) have passed.
- **Alternatives:** texture the placeholder shapes so that YOLO may detect them (unlikely to work for plain shapes); skip YOLO and report E2 to E4 with the oracle only (a deviation from the proposal, to be decided with Kristika).

## Phase 9: Realistic object models (Kristika)

### D-170 Candidate Fuel models and a gallery world to choose them
- **Date:** 2026-11-29 | **Status:** Proposed
- **Decision:** Realistic models are chosen from Gazebo Fuel before any placeholder in `objects/catalog.yaml` is replaced. A search of the Fuel API on 2026-11-29 (class names and synonyms) found candidates for 10 of the 12 classes: banana (mjcarroll/Banana for Scale), orange (Gambit/Orange), sandwich (GoogleResearch/SANDWICH_MEAL, a play-food meal set, not a single sandwich), bottle (iche033/Water Bottle; the alternative Gambit/Mustard Bottle was dropped from the gallery on 2026-11-29 because its download names `mustard_bottle.sdf`, which it does not contain, and that stops the whole world from loading), cup (GoogleResearch/ACE_Coffee_Mug_Kristen_16_oz_cup; alternative Cole_Hardware_Mug_Classic_Blue), bowl (GoogleResearch/Threshold_Porcelain_Serving_Bowl_Coupe_White; alternative Room_Essentials_Bowl_Turquiose), book (a GoogleResearch scanned book), laptop (GoogleResearch/Travel_Mate_P_series_Notebook), cell phone (OpenRobotics/Samsung J8 Black), teddy bear (GoogleResearch/Lovable_Huggable_Cuddly_Boutique_Teddy_Bear_Beige). Apple and remote: none found. Licenses are CC-BY 4.0 or CC0 (attribution in the final report). Whether each one looks realistic, its real size and its origin were not visible in the API; `worlds/model_gallery.sdf` places all candidates in two rows (first choice, alternatives) so they can be checked by eye in Gazebo. The gallery is not part of the house world or the experiments; `tests/test_model_gallery.py` checks its names and URIs without network access.
- **Why:** the YOLO switch (D-167) needs objects a COCO detector can recognize; looking at the models first avoids changing the catalog, the placement checks (footprint radius, height) and the touch logic for models that turn out unusable.
- **Alternatives:** replacing the catalog directly (sizes and origins unknown, so placement and touch could break); modelling objects ourselves (no time); photo-textured flat cards (YOLO might detect them head-on, but they vanish from the side during the 360° turn).
- **Open:** apple and remote have no model, and banana and sandwich are weak matches: they keep their placeholder shapes, so a YOLO run cannot find them. Whether E2–E4 with YOLO then use only the classes that have models, or stay with the oracle, is to be decided with Ansh (D-167).

### D-171 Unique texture names in the local Fuel cache
- **Date:** 2026-11-29 | **Status:** Proposed
- **Verified 2026-11-29:** after the script, the laptop, book, both bowls and both mugs show their own textures (14 models changed in Kristika's cache). Gazebo now prints `Could not resolve file [<model>_texture.png]` once per renamed model, server and GUI, yet the textures render correctly; left as is.
- **Evidence:** in the gallery (Kristika's WSL setup, Gazebo Harmonic), the banana, orange, sandwich, front mug and phone rendered with their own textures, but the laptop, book, both bowls, the blue mug and the teddy bear all showed the sandwich's texture. The Google Scanned Objects models all name their texture `texture.png`; the sandwich is loaded first. Not yet verified that renaming fixes it.
- **Decision:** `ros/house_sim/scripts/fix_fuel_textures.py` (standard library, no ROS) renames every texture image in the local Fuel cache (default `~/.gz/fuel`) to `<model>_<old name>` and updates the references in the model's text files (.sdf, .config, .mtl, .dae, .material, .gltf; binary .glb meshes untouched). It changes only the cache on the machine it runs on, is safe to run again, and has `--dry-run`. Every machine that runs the simulation (Kristika's WSL, Ansh's Mac) runs it once after the models are downloaded. Tested in `tests/test_fix_fuel_textures.py` on a fake cache.
- **Why:** keeps the Fuel URIs (no copies of the models in the repository: about 60 MB, and the licenses ask for attribution, not redistribution) and fixes the clash where it happens.
- **Alternatives:** copying the models into the repository with renamed textures (large files in git); the one re-upload with a fixed texture path (exists for one mug only).
- **Also (gallery poses):** the Water Bottle lies along y (corrected from x after a test) with its origin in the middle and the Samsung phone stands upright; both are rotated in the gallery. The teddy bear lies on its back as scanned; it is left that way (a bear lying on the floor is still a teddy bear for the detector).

### D-172 Chosen models and measuring their size
- **Date:** 2026-11-29 | **Status:** Proposed
- **Decision:** Chosen by Kristika in the gallery (2026-11-29): the first-choice models of D-170 for banana, orange, sandwich, bottle, book, laptop, cell phone and teddy bear; for the cup the red ACE mug (GoogleResearch/ACE_Coffee_Mug_Kristen_16_oz_cup); for the bowl the turquoise bowl (GoogleResearch/Room_Essentials_Bowl_Turquiose). Apple and remote keep their placeholder shapes. Before the catalog changes, `ros/house_sim/scripts/model_sizes.py` (standard library, no ROS) measures each chosen model in the local Fuel cache: the axis-aligned box of its visual meshes in the model frame, in meters (.obj vertices, .dae positions times the file's unit, .glb accessor bounds; times the `<scale>` in model.sdf, shifted by the visual pose). Node transforms inside a mesh file and rotated visuals are not applied; the script prints a warning for them, and those boxes are checked against the gallery. Tested in `tests/test_model_sizes.py` with small hand-made meshes.
- **Why:** placement (footprint clearances, D-072), the touch servo (footprint radius and near-side height, D-098), the Gazebo truth check (footprint, D-094) and the oracle's truth file (height, radius, D-074) all use the catalog's shape sizes; with a realistic visual they must describe the real model, or the robot stops at the wrong distance.
- **Alternatives:** reading the sizes off the Gazebo GUI (no exact numbers); guessing sizes from the class (a 5 cm error is a third of the touch tolerance).
- **Plan, to be decided once the sizes are known:** keep each class's simple shape as its collision and as the geometry the code uses, sized to the measured box, and add the Fuel model as the visual (nested in the same Gazebo model, so bumper contacts keep the name `obj_<label>_<k>`, which `touch_target.py` reads from the first part of the contact name).

### D-173 Catalog: measured shapes as collision, Fuel models as visuals
- **Date:** 2026-11-29 | **Status:** Proposed (not yet run in Gazebo)
- **Decision:** In `objects/catalog.yaml` each class keeps one simple shape (box, cylinder, sphere): it is the object's only collision in our model and the geometry all code uses (placement D-072, touch servo D-098, truth check D-094, truth file D-074). For the 10 classes with a chosen Fuel model (D-172) the shape is sized to the measured box and a `visual` entry (`uri`, `pose` [x, y, z, roll, pitch, yaw] from the floor point below the object's center) draws the Fuel model instead of the plain shape: `object_sdf` puts the Fuel model into the same static Gazebo model as a nested `<include>` (name `visual_model`, static), with z shifted by half the shape's height because the model origin is the shape's center. Bumper contacts with the nested model still begin with `obj_<label>_<k>::`, which is all `touch_target.py` reads. Sizes: orange sphere r 0.036; sandwich box 0.128 x 0.138 x 0.049; bottle cylinder r 0.0545, length 0.26; cup box 0.126 x 0.091 x 0.135 (mug with handle); bowl cylinder r 0.079, length 0.083; book box 0.141 x 0.051 x 0.21 (upright); laptop box 0.333 x 0.375 x 0.194 (open); cell phone box 0.076 x 0.16 x 0.008; teddy bear box 0.269 x 0.371 x 0.124 (lying). The banana keeps its placeholder box 0.18 x 0.04 x 0.04: its own box cannot be measured (rotations inside its mesh file). The visual poses of banana, bottle and phone are the ones checked in the gallery (D-171); the others only re-center the mesh on its measured box. Apple and remote have no visual and are drawn as before. The SDF numbers are written with 4 decimals (was 3; r 0.0545 needs it). Demo scenario: the larger laptop and teddy bear broke the 0.3 m wall clearance, so the laptop moved from (8.2, 5.5) to (8.15, 5.45) and the teddy bear from (11.4, 0.6) to (11.35, 0.65); `data/objects_demo.json` has to be regenerated. Tests: the recorded bottle run of 2026-11-16 now uses the bottle size of that time; the footprint bound in the plausibility test is 0.3 m (open laptop 0.25 m); new tests check the nested visual and that the catalog's Fuel models are the measured ones.
- **Why:** a realistic look for the detector without touching the touch controller, the placement rules or the truth check, which all keep working on simple shapes; one shape per class is also what the oracle's truth file describes.
- **Alternatives:** the Fuel model's own mesh collision only (the code would need mesh geometry for placement and the truth check); keeping the old placeholder sizes (the robot would stop at the wrong distance from a 0.37 m teddy bear sized as a 0.12 m sphere).
- **Verified 2026-11-29 (Kristika's WSL setup):** `trial.launch.py` spawned all 12 targets; the Fuel models (laptop, bottle, banana, orange, bowl, teddy bear and the others) appear in their rooms through the nested `<include>`, upright and on the floor; apple and remote are drawn as plain shapes. The collision shapes were not yet compared with the models in the GUI.
- **Touch acceptance with the new objects, 2026-11-29 (`touch_all.py`, demo scenario, no clutter): 10/12 PASS.** All twelve controller results SUCCEEDED. Passed: apple 0.047 m, bottle 0.135 m (depth stop), orange 0.047 m, bowl 0.136 m (depth), sandwich 0.007 m, cup 0.133 m (depth, 5.1°), remote 0.047 m, book 0.133 m (depth), cell phone 0.045 m, teddy bear 0.023 m (contact, 14.1°, close to the facing limit; the depth estimate moved 0.32 m). Failed the Gazebo check: banana (controller gap stop at 0.05 m, true gap 0.112 m at -16.5°: the robot tracked the drawn banana, which is probably not centered on its collision box; the banana's visual pose is the one part not derived from a measured box) and laptop (bumper contact, true gap 0.023 m but 17.4° off: the depth estimate moved 0.26 m and the robot ended beside the box's left edge, touching it at an angle; the open lid is the nearest surface the camera sees). Cause of both still to be confirmed with the collision view.
- **Consequences, to verify:** the 12/12 touch acceptance (D-094) and the two task-manager trials (D-160) were done with the old shapes and have to be repeated; the bumper can reach every target except the phone, as before. Open laptop: the depth camera sees the lid behind the keyboard, so the stop on the front of the box will usually be a bumper contact. Not yet verified that `ros_gz_sim create` resolves a Fuel `<include>` in a spawned SDF string.

### D-174 LF line endings for Python and shell scripts
- **Date:** 2026-11-29 | **Status:** Proposed
- **Evidence:** in Kristika's WSL setup `ros2 run house_sim touch_all.py` failed with `/usr/bin/env: 'python3\r': No such file or directory`: every script in `ros/house_sim/scripts` had Windows line endings in the Windows checkout (the `--symlink-install` build runs the checkout's files directly).
- **Decision:** a `.gitattributes` at the repository root checks out `*.py` and `*.sh` with LF on every machine (`text eol=lf`). Files already checked out with CRLF are converted once by hand.
- **Why:** the same checkout is used from Windows (pytest) and WSL (ROS); Python on Windows reads LF files without problems.
- **Alternatives:** converting by hand after every pull (the error comes back); `core.autocrlf false` on each machine (a per-machine setting that is easy to forget).

### D-175 Banana box from the collision view; laptop turned lid toward the approach
- **Date:** 2026-11-29 | **Status:** Proposed (verified in Gazebo, see Re-run)
- **Re-run 2026-11-29 (`touch_target.py --truth`, after a full restart):** the collision view shows the new banana box covering the drawn banana. Banana: SUCCEEDED (gap), true gap 0.035 m at 10.0°, PASS. Laptop: SUCCEEDED (contact), true gap 0.002 m at 1.9°, PASS; this time the standoff chosen was west of the laptop, (7.46, 5.16), not south, because the candidates are ordered by distance from where the robot stood (it came from the banana), so the run approached the side of the laptop, not the lid. With the ten objects that passed the full run and were not changed, all 12 demo targets pass the Gazebo check; a single full `touch_all.py` run with the final catalog has not been done.
- **Evidence:** the collision view (top-down screenshots, 2026-11-29) showed the banana's box 0.18 x 0.04 overlapping only one end of the drawn banana, which is shifted about 0.12 m along the box's x axis and curves about 0.1 m to one side (as predicted: its mesh lies about 0.12 m above its own origin, and the 90° pitch turns that into +x). The laptop's box matches the open laptop; the robot approached from the keyboard side, and its depth estimate followed the raised lid behind the keyboard (estimate moved 0.26 m, contact at 17.4°).
- **Decision:** banana box 0.21 x 0.11 x 0.04 (covers the curved banana; read off the screenshot, about ±2 cm) and visual pose x -0.125 m to center the drawn banana on it. Demo laptop yaw π, so that an approach from the south (the standoff used, (8.15, 4.70)) sees the back of the lid, which forms the near face of the box. The recorded banana run of 2026-11-16 now uses the banana size of that time. `data/objects_demo.json` has to be regenerated.
- **Why:** the truth check and the servo use the box, the camera sees the drawn model; they have to coincide.
- **Alternatives:** keeping the 0.18 x 0.04 box and only moving the visual (the curved banana would stick out up to 0.08 m to one side); a flat laptop (no closed laptop model was found).
- **Limits:** the laptop fix helps the approach from the lid side only; the task manager may approach from another side, where the lid can again pull the estimate. The teddy bear passed with a contact at 14.1°, close to the facing limit.

### D-176 Truth check uses the target's pose from Gazebo
- **Date:** 2026-11-29 | **Status:** Proposed (verified in Gazebo on 2026-11-29: `touch_target.py --name obj_orange_0 --truth` printed `TRUTH obj_orange_0: gap 0.048 m, bearing 0.3 deg, PASS (Gazebo pose 2.591 0.722 -2.222; target 2.500 0.600 0.000 from gazebo)`; the fallback to the given position was not exercised live)
- **Decision:** with `--truth`, `touch_target.py` now also runs `gz model -m <name> -p` for the target and measures the true gap to the footprint at that pose (`touch_check.true_target`); only if Gazebo gives no pose does it use the given position (scenario, or `--position`/`--yaw`). The TRUTH line ends with `; target <x> <y> <yaw> from gazebo|given)`; the part before is unchanged, so `touch_check.parse_truth` and the task manager's `_TRUTH_RE` (D-164) still parse it.
- **Why:** found in the review of D-164: with `--position` the target position is the detection, so the "truth" check measured against the detector's own estimate. Same result with the oracle (its position is the truth file's), wrong with YOLO or `noise_std` > 0. D-094 says the acceptance must not rest on estimates.
- **Alternatives:** reading the truth file (the task manager's objects file could differ from what was spawned; Gazebo is what is there).

## Phase 10: YOLO detector and the spike evaluator (Ansh)

D-180 to D-186 were proposed on 2026-11-30 before anything had run; after the spike (result: NO-GO with off-the-shelf weights) they are **Accepted** as built, and D-187 records the outcome. Accepted does not mean every part was verified: the z-depth assumption, position accuracy, flicker and the touch step with a YOLO detection were never exercised because no YOLO detection was confirmed (docs/YOLO.md, "Result of the spike" and section 4).

### D-180 Model, export and dependencies
- **Date:** 2026-11-30 | **Status:** Accepted (2026-11-30, outcome in D-187; the exported YOLOv8n ONNX loaded and ran on the Mac)
- **Decision:** The detector model is YOLOv8n (COCO, 80 classes), exported once to ONNX outside ROS, in the repository `.venv`: `pip install ultralytics`, then `yolo export model=yolov8n.pt format=onnx imgsz=640 opset=12` run in `models/`. The weights are `models/yolov8n.onnx`, gitignored (`/models/`, `*.pt`, `*.onnx`); the node's `model_path` parameter overrides the path (empty: that file). Neither torch nor ultralytics is installed or imported in the ROS environment; the node needs only numpy, OpenCV and cv_bridge (all in the pixi environment) and optionally onnxruntime. numpy is added to the `dev` extra of `pyproject.toml` because the library module `yolo_detector.py` uses it and its tests run in the `.venv`. The model name is a parameter (CLAUDE.md rule), not hardcoded; the exact export steps are in docs/YOLO.md.
- **Why:** the ROS environment is separate and fragile (D-132); an ONNX file needs no deep-learning framework at run time. YOLOv8n is the smallest COCO model, to keep the frame rate usable on the Mac without a GPU. The proposal names YOLO and the 12 target classes are COCO classes.
- **Alternatives:** ultralytics inside the ROS environment (pulls in torch, large and not verified there); a larger model (slower, only worth it if the nano model fails the spike, D-185); training our own detector (no time).

### D-181 Inference backend, preprocessing and decoding
- **Date:** 2026-11-30 | **Status:** Accepted (2026-11-30, D-187; on the real model the decoder produced boxes with sensible scores, and the OpenCV dnn backend ran at 40 to 70 ms per frame)
- **Decision:** The model is loaded with onnxruntime if it can be imported, otherwise with `cv2.dnn.readNetFromONNX` (`backend` parameter: `auto`, `onnxruntime`, `opencv`; `auto` is that order). Preprocessing is a letterbox to 640x640 (aspect ratio kept, grey 114 border, RGB, 0..1, NCHW float32; a 1920x1080 image becomes 640x360 with 140 rows of border above and below, scale 1/3). Decoding reads the output [1, 84, 8400] (or [1, 8400, 84]): cx, cy, w, h in letterbox pixels and 80 class scores, with no separate objectness score in YOLOv8. Only the 12 vocabulary classes (exact COCO names, `configs/vocabulary.json`) are looked at: an anchor takes the best of those 12, so a COCO class outside the vocabulary (person, chair, dining table) never hides a vocabulary class; every other class is ignored. Anchors below the score threshold (0.25) are dropped, NMS runs per label (IoU 0.45), and boxes are clipped to the image. The labels must be COCO names, otherwise start-up fails. **Note (2026-11-30):** the pixi environment on the Mac has no onnxruntime, so the OpenCV dnn path is the one that runs there; its speed and its support for this ONNX file (opset 12) have never been exercised, because the first run never reached an inference (D-184, Revision). It is the first thing to check once frames flow (`ms each` in the log); installing onnxruntime in pixi is the alternative.
- **Why:** the specified order; the restriction to the vocabulary matches "ignore all other COCO classes" and avoids losing a cup because the model's top class for that anchor is "vase".
- **Alternatives:** the usual argmax over all 80 classes (a vocabulary object can disappear behind another class); multi-label NMS (more boxes of one object); torch or ultralytics for pre- and post-processing (D-180).

### D-182 Depth sampling, projection and rejection
- **Date:** 2026-11-30 | **Status:** Accepted (2026-11-30, D-187; the projection placed boxes in the map frame in the spike, but the z-depth assumption below and the position accuracy were not checked, because no YOLO detection was confirmed)
- **Decision:** The depth image is 640x360 `32FC1` in metres with the same field of view as the RGB image, so an RGB pixel maps to the depth pixel at one third (D-097); the code scales by the image sizes instead of using the constant 3. A box's depth is the median of the valid values (finite and above zero) in the central 50% of the box's width and height; with nothing valid the box is rejected (`no_depth`), and a depth above `max_range` (default 3.0 m, D-155) is rejected (`beyond_range`). The box centre pixel (u, v) of the depth image at depth d gives the point in the body-style camera frame (x forward, y left, z up): `X = d`, `Y = -(u - cx)/fx * d`, `Z = -(v - cy)/fy * d`, with fx, fy, cx, cy from the depth `camera_info` (fallback: square pixels from the 1.02974 rad field of view, principal point at the image centre, one warning). `CameraPose.to_map` (new, in `oracle_detector.py`, the inverse of `to_camera`) puts it in the map frame with the TF pose of `camera_rgb_frame` at the image time. A point is rejected if its map z is below -0.1 m or above 2.0 m (`z_range`) or if it is outside all rooms (`outside_rooms`, `SceneGraph.room_at`).
- **Assumption, unverified:** the Gazebo depth camera reports the z-depth (distance along the optical axis, the x axis of this frame), not the ray length. If it reports the ray length, X is too large by 1/cos(angle) off the axis (at most about 15% at the image edge). Check: look at a flat wall straight on and at an angle in `/camera/depth/image_raw`.
- **Limits:** the point is on the object's front surface along the ray through the box centre, not at the object centre: it is nearer to the robot by about half the object's depth (up to about 0.15 m for the laptop and teddy bear). That is inside the 0.5 m matching distance (D-183, D-185) and the touch servo's first-sighting tolerance of 0.40 m (D-098), but the oracle's position is the object centre, so the mean error in the spike report includes this bias. The median over the central part can include floor pixels for a small, low object (banana, cell phone).
- **Why:** the specified method; TF gives the camera pose at the image time without hardcoding the camera offset.
- **Alternatives:** the lowest quartile of the depth in the box (less floor, more noise); adding a per-class radius along the ray (needs the catalog sizes in the detector); an optical-frame convention (not what the model publishes, D-097).

### D-183 Tracker and confirmation
- **Date:** 2026-11-30 | **Status:** Accepted (2026-11-30, D-187; unit-tested only: no object was ever confirmed on real frames, so its behaviour under flicker is unmeasured)
- **Decision:** Located boxes of one inference are associated with the tracks of the same label whose running-mean map position (x and y) is within `match_distance` (0.5 m), nearest pairs first, one observation per track; a track without an observation in an inference is dropped, so an object is confirmed after `confirm_frames` (3) consecutive inferences, the same rule as the oracle's 3 ticks. A confirmed object is published at once and then at most `republish_hz` (2 Hz) times a second; after it was lost and found again it is published at once, and the first confirmation of an object (no earlier confirmed object of that label within 0.5 m) is logged. The published `confidence` is the mean score and `position` the mean position of the consecutive run; `room_id` is `SceneGraph.room_at` of that position (D-007); `source` is `yolo`.
- **Consequence:** at 3 Hz three consecutive inferences take about 1 s of continuous sight, against 0.6 s for the oracle, and a single missed frame resets the count (detector flicker will delay or prevent confirmations). The spike (D-185) shows how often that happens.
- **Why:** a drop-in replacement with the same confirmation, republish and room logic as the oracle (D-150, D-154); the tracker is ROS-free and tested.
- **Alternatives:** tolerating one missed frame (slower to drop a lost object, and differs from the oracle); filtering with a Kalman filter (more code, no evidence it is needed).

### D-184 The YOLO node
- **Date:** 2026-11-30 | **Status:** Accepted (2026-11-30, D-187; frames flow with RELIABLE image QoS, no callback errors, TF at the image time worked)
- **Decision:** `yolo_detector_node` (node `yolo_detector`, `launch/yolo_detector.launch.py`, glue `lang_grounding_ros/yolo.py`) subscribes to `/camera/image_raw` (RGB), `/camera/depth/image_raw` and `/camera/depth/camera_info` (sensor-data QoS, so it matches a reliable or best-effort publisher) and publishes `semantic_msgs/Detection` on `/semantic/detections` (frame `map`, `source` `yolo`, header stamp = the image stamp), the topic and message of the oracle node. The newest RGB frame is taken at `infer_hz` (3 Hz; older waiting frames are dropped), paired with the depth frame closest in time (at most `max_pair_dt_s` = 0.2 s apart, otherwise skipped), and the TF `map` to `camera_rgb_frame` is looked up at the image stamp without waiting (see Revision 2026-11-30; the timer keeps the last 6 RGB frames and takes the newest one TF already covers); without a pose nothing runs and every confirmation resets (a throttled warning), like the oracle. `use_sim_time` is true. Optional annotated image on `/semantic/yolo_debug` (`publish_debug`, half size). Logs: the first confirmation of each object, and every 10 s per label the boxes, those located, the messages sent, the rejections by reason, the skipped frames and the mean time per frame. Parameters: `model_path`, `score_threshold`, `nms_threshold`, `infer_hz`, `max_range`, `match_distance`, `scene_graph_file`, `vocabulary_file`, `publish_debug`, plus `backend`, `confirm_frames`, `republish_hz`, `camera_frame`, `hfov`, `max_pair_dt_s`, `stats_period_s` (a `tf_timeout_s` of the first version was removed, see Revision). Package `lang_grounding_ros` gets the dependencies sensor_msgs, cv_bridge, numpy and OpenCV.
- **Revision (2026-11-30, first run on the Mac: no frame was ever processed, log `yolo: 0 frames ... no boxes` forever, no warning):** the first version called `TransformListener(buffer, self, spin_thread=True)` on the node that `rclpy.spin()` also spins, and did a blocking `lookup_transform` in the timer. With `spin_thread=True` rclpy adds the given node to a second executor in a new thread; a node can be in only one executor, so the two executors take it from each other, which is unsupported and can silently starve subscriptions. This is the most likely cause (not confirmed; the statistics timer kept firing, which it does not explain). Ranked next: no samples reaching the RGB subscription (6 MB at 30 Hz through DDS on macOS), the inference timer not ticking, and the model path (cannot explain zero frames). Also, the node returned silently when it held no RGB frame and `frames` counted only finished inferences, so the log could not tell. Changed: the listener lives on its own node `yolo_detector_tf` (`use_global_arguments=False` so the launch file's node-name remap does not rename it) with `spin_thread=True`, exactly as `touch_target.py` does; the lookups never wait, and `tf_timeout_s` was removed. Instrumentation: the 10 s line always prints messages received (period and total) for RGB, depth and camera info, timer ticks, ticks without an RGB frame, skipped frames and rejected boxes by reason, and callback errors; one INFO line the first time each topic delivers (size, encoding, frame); `waiting for images` (with the publishers the node sees and their reliability) every 5 s while no RGB frame has arrived after the first 5 s; every callback is wrapped so that an exception is logged once with its text and traceback. See docs/YOLO.md, section 2b, for the ranking, the evidence that tells the candidates apart and what to look for in the log.
- **Revision 2 (2026-11-30, second run on the Mac, instrumented node):** camera_info (small) arrived about 150 times per 10 s, depth (0.9 MB) once in 100+ s and RGB (6 MB) never; timer ticks on schedule, no callback errors. So the executor, timer and callbacks are healthy, and the two-executor explanation of the first Revision is **refuted** as the cause (the changes stay as a precaution). The publishers are RELIABLE; the node subscribed with `qos_profile_sensor_data` (best-effort, depth 5), whereas `touch_target.py` (which gets depth correctly) uses the default profile, reliable. **Hypothesis, confirmed by the spike run (2026-11-30: frames flow with RELIABLE QoS):** on macOS large messages are lost under best-effort QoS (one lost UDP fragment drops the whole sample, nothing repairs it). Changed: the RGB and depth subscriptions use RELIABLE, VOLATILE, KEEP_LAST 10, chosen by the new parameter `image_qos_reliability` (`reliable`, the default, or `best_effort`; launch argument of the same name) so both can be compared without a code edit; the start-up line logs the value; camera_info keeps the sensor-data QoS. The earlier observation that another process received the topic with best-effort came from `ros2 topic`, not from this node, so it does not contradict the hypothesis. Open: whether reliable delivery of 6 MB at 30 Hz slows the simulation. This replaces the "sensor-data QoS" wording of the Decision for the two images.
- **Why:** drop-in for the oracle (the task manager and E2 to E4 are unchanged); the timer decouples the camera rate from the inference rate; TF at the image stamp matters because the robot turns while the model runs.
- **Alternatives:** running inference in each image callback (queues up at 30 Hz); TF at the latest time (the pose can be up to a frame behind the image; fine when the robot stands, wrong while it turns); a second topic for YOLO detections (the task manager would need a change).

### D-185 The spike evaluator and the go/no-go rule
- **Date:** 2026-11-30 | **Status:** Accepted (2026-11-30, D-187; it scored the spike: the oracle confirmed 5 objects, YOLO matched 0, recall 0 of 4 on the covered classes, NO-GO; the thresholds are still a first guess, but the result is far below any of them)
- **Decision:** `yolo_vs_oracle_node` (`launch/yolo_vs_oracle.launch.py`; pure logic in `src/lang_grounding/detector_compare.py`) runs next to both detector nodes while the robot drives through the house. It does not need a topic remapping: both detectors publish on `/semantic/detections` and the node splits the messages by `source`. It collects distinct objects per source (a detection joins the same-label object within 0.25 m for the oracle, 0.5 m for YOLO, as a running mean) and matches YOLO objects to oracle objects one to one, nearest first, with the same label within 0.5 m (horizontal distance). Per label it reports: objects the oracle confirmed, how many of them YOLO also confirmed (recall), YOLO objects with no oracle object of that label within 0.5 m (false positives), and the mean horizontal position error of the matches; totals for all labels and for the covered labels (all except apple and remote, which are plain shapes, D-167). It prints the table every 30 s and when stopped with Ctrl-C, and can write it as JSON (`output_file`). The verdict line says GO if the covered classes reach recall 0.8 and precision (matched YOLO objects over all YOLO objects) 0.8, else NO-GO, and warns when fewer than 5 oracle objects were confirmed. It is advice for the decision whether E2/E3 run with YOLO or with the oracle only (and which classes to name), not an automatic gate. It is the detector benchmark for the report.
- **Why:** the oracle is the ground truth for what a perfect camera would see from the same poses, so the comparison does not depend on where the robot drives; one topic and the `source` field mean the spike also exercises the real message flow.
- **Limits:** a YOLO object can be a "false positive" only because the oracle's rules differ (the oracle tests the object centre against the field of view, YOLO sees partly visible objects; the oracle's minimum range is 0.3 m); the 0.5 m distance and the thresholds are not tuned; a wrong label at the right place counts as one miss and one false positive (the table does not show confusions).
- **Alternatives:** the evaluator as a script under `tools/` (CLAUDE.md puts ROS code in `ros/` as thin wrappers, so it is a node there); a remapped oracle topic (not needed); scoring against `data/objects_<scenario>.json` directly (ignores what a camera at those poses could see).

### D-186 Detector diagnostics: raw scores, debug JPEGs and the scale line
- **Date:** 2026-11-30 | **Status:** Accepted (2026-11-30, D-187; the raw scores and saved frames are the evidence for the domain-gap and scale reading)
- **Decision:** To tell "objects too small in the 640 letterbox" from "the model scores Gazebo renders low", the YOLO pipeline decodes down to a score of 0.05 (`DEBUG_SCORE_FLOOR`) and keeps, besides the boxes above `score_threshold` (0.25 by default, a node parameter and launch argument), (1) every box from 0.05 up (`FrameResult.candidates`) and (2) the highest raw score of each vocabulary class on any anchor (`top_scores`, before any threshold or NMS). The 10 s statistics line prints the second as `raw top scores` (classes above 0.05, else `none`). The node parameter and launch argument `debug_dir` (empty = off) saves one JPEG every 5 s of simulated time (960 px wide, all candidate boxes with class and score, green above the threshold and orange below, named by sim time, at most 60 files, the oldest deleted); a failure to save is logged once and never stops the detector. Once camera_info and the first RGB image are known the node logs one `scale:` line: the height in pixels of a 5 cm object at 1 m and at 2 m in the 640 letterbox (`letterbox_object_px`), with a labelled rule of thumb that YOLOv8 rarely finds objects below about 10 to 15 px.
- **Why:** the first comparison with the oracle showed boxes only for the laptop; without the raw scores a low-scoring object and an invisible one look the same. Decoding at the floor and filtering gives the same boxes above the threshold as decoding at the threshold (NMS only lets a higher score suppress a lower one), so the detector's behaviour is unchanged.
- **How to read it:** docs/YOLO.md, section 2c.
- **Alternatives:** logging only boxes above the threshold (hides weak detections); a separate diagnostic node running its own inference (doubles the cost); saving every frame (disk).

### D-187 The oracle detector is used for E2 and E3; YOLO is a negative spike result
- **Date:** 2026-11-30 | **Status:** Accepted (decided by Ansh; to be told to Kristika, who owns the proposal's YOLO milestone)
- **Evidence (YOLO vs oracle spike, one tour of K, LR and D from a fresh world on the Mac; off-the-shelf YOLOv8n ONNX, OpenCV dnn backend, score threshold 0.25 and 0.1):** the oracle confirmed 5 objects (orange, apple, bowl, laptop, cup); YOLO matched 0, recall 0 of 4 on the covered classes. Best raw scores: laptop 0.50 (once, up close), cup 0.16, orange 0.06, bowl 0.05. Saved frames: the cup is large and close (about 70 px tall in the 640 letterbox) and has no box above 0.05, which points to a domain gap on the Gazebo renders; apple and orange are about 10 to 15 px tall at range, which points to scale. The pipeline itself is sound: frames flow, no errors, 40 to 70 ms per inference, the depth projection located boxes in the map frame. The earlier "0 frames" problem was best-effort QoS losing the large messages on macOS (D-184).
- **Decision:** (1) E2 and E3 (and E4) run with the **oracle detector**; YOLO is reported as a negative spike result (docs/YOLO.md has the result and wording for the report). (2) The detector is a **flag: `oracle` by default, `yolo` optional**. It is chosen by which node is launched (`oracle_detector.launch.py`, `yolo_detector.launch.py`; one at a time during a trial, both only for the spike evaluator); every trial record already carries the source of the qualifying detection (`detection.source`, D-166), and the E2/E3 trial runner (D-191, written, not run) takes `--detector` (default `oracle`), starts only that node, writes it into every result line, and says in its results which detector produced them. (3) The YOLO node, the spike evaluator, their tests and docs/YOLO.md stay in the repository, working and documented. (4) Fine-tuning a detector on simulation images is possible future work, out of scope for the deadline (Dec 3).
- **Why:** NO-GO is clear: recall 0 against a 0.8 bar (D-185), and the two causes (domain gap, scale) are not fixable by threshold or tuning within the time left. The oracle is what the proposal specifies as the first detector and what D-155 set the range for.
- **Added later the same day (2026-11-30), as the two items flagged here:** (a) the trial record written by the task manager has a `detector` field (`oracle`, `yolo`, or null if not stated) and a `detection_source` field, set by the new task manager parameters `detector` and `detection_source` (launch arguments of the same names in `task_manager.launch.py`); the runner passes its `--detector` flag as both, and `detector` is also in every runner result line and in a column of the merge coverage table (a group that mixes detectors, and a merge of lines from different detectors, print a warning). (b) `detection_source` (default empty: any source, so existing behaviour is unchanged) makes the task manager's detection inbox ignore every detection whose `source` differs; the ignored ones are counted (`detections_ignored` in the record), so a stray second detector can never leak into a trial and a leak would be visible. Values other than empty, `oracle` and `yolo` are rejected at start-up.
- **Alternatives:** E2/E3 with YOLO on the laptop only (not representative); a larger model, tiling or upscaling (may help scale, not the domain gap; untested); fine-tuning now (no time); dropping YOLO from the repository (loses a documented negative result and the starting point).

## Phase 11: E2/E3 plan and trial runner (Ansh)

All Proposed, written on 2026-11-30 without running anything. Code: `src/lang_grounding/e23_plan.py`, `e23_results.py`, `e23_run.py` (no ROS imports: ROS is only started as processes, so the logic is testable in the `.venv`), settings `configs/e2_e3.json`, tests `tests/test_e23_plan.py` and `tests/test_e23_run.py`, commands `docs/EXPERIMENTS.md`. Starting and stopping the simulation has never run (listed in docs/EXPERIMENTS.md, section 7).

### D-190 The E2/E3 plan: placements, trials and counts
- **Date:** 2026-11-30 | **Status:** Proposed
- **Decision:** `python -m lang_grounding.e23_run plan` builds the plan from `configs/e2_e3.json` with a fixed seed (20261201) and writes `results/plans/e2_e3_plan.json` plus, per placement, a scenario file and a truth file under `results/plans/scenarios/`; the same settings give the same plan on every machine (`plan --check` compares). A **placement** is the base scenario (`demo`) with one target class moved into a chosen room; the other 11 objects stay where they are, and the class keeps its yaw from the base scenario. The position is a random point of the room that passes the simulation's own placement rules (`house_objects.place_objects`: walls, door gaps, room goals, robot start, spacing). **Plausible** means a room with a prior of at least 0.20 for that class in the keyword table (D-112; the scene graph holds no object information), **implausible** a room with a prior of at most 0.075; room E is never used (and `no_target_rooms` stays `E`, D-161). Ten placements with ten different classes, exactly 8 plausible and 2 implausible (80/20), shuffled; each has one command text from five single-target phrasings ("find the cup", "where is the cell phone?", ...), restricted to plain characters because the text goes to the task manager as `-p command:=...`.
  - **E2:** every placement under every strategy (ours, nearest, sweep, oracle): 10 x 4 = 40 trials, paired design.
  - **E3:** strategy `ours` on 5 of the E2 placements (4 plausible and 1 implausible, in placement order), clutter 5 and 10 with 2 clutter seeds each: 5 x 2 x 2 = 20 trials. Clutter 0 has no seed and is the same world as the E2 `ours` trial, so level 0 is those 5 E2 trials (`e3.level0_trial_ids`), not separate runs.
  - **Total 60 trials.** The design in the task (3 levels x 3 seeds x 5 placements = 45 for E3) would make 85; that is more than the time to Dec 3 allows, so E3 is reduced as above. `e3.clutter_seeds` and `e3.placements` in the settings change it (then run `plan` again and commit).
  - Trial ids: `e2_p03_ours`, `e3_c10_s2_p01`. The trial `seed` is derived from the plan seed and the trial id (recorded only: the planner is deterministic, D-142). The truth check uses the real Gazebo pose of the target (D-176).
- **Why:** the proposal's 80/20 plausible/implausible placements, fixed seeds, paired strategies; reusing the simulation's placement rules and the scenario mechanism (`trial.launch.py scenario:=<file>` already takes a path) means no new spawn code.
- **Limits:** the plausibility comes from the proposed keyword table, not from an independent judgement; classes without a low-prior room (the cell phone) cannot be the implausible target; the other objects stay in the scene as distractors; single-target commands only (a category command such as "I'm thirsty" has several valid objects); a target class sits in the same place for every strategy.
- **Alternatives:** priors from the LLM (not reproducible offline); random yaw (the laptop approach depends on its yaw, D-175); separate clutter-0 trials in E3 (5 extra identical trials); one scenario file per trial (many identical files).

### D-191 The runner: one fresh headless simulation per trial
- **Date:** 2026-11-30 | **Status:** Proposed (never run)
- **Decision:** `run` goes through the selected trials one by one. For each: cleanup of leftover gz/ruby/ros2 processes of this user; `ros2 launch house_sim trial.launch.py scenario:=<scenario file> clutter_count:=N clutter_seed:=S gui:=false rviz:=false`; poll (4 s) until the camera, depth, camera_info, lidar, odometry, bumper and clock topics exist and the Nav2 `bt_navigator` is active (`ros2 topic list --no-daemon`, `ros2 lifecycle get`), then until every target object and the clutter exist in Gazebo (`gz model --list`; a fixed 45 s wait if the gz command is not usable); then `ros2 run lang_grounding_ros ground_command_node` (backend and `cache_dir` from D-193) and wait for `/ground_command`; then the detector (`oracle_detector_node` with `max_range` 3.0, D-155, and the placement's truth file as `objects_file`, or `yolo_detector_node` with `image_qos_reliability:=reliable`, D-187) and wait for its node; a settle time; then `ros2 run lang_grounding_ros task_manager_node` (command, strategy, scenario, truth file, trial id, seed, `timeout_s` 600, `output_dir` of the attempt, `no_target_rooms`) as a process whose exit code and record are read. Everything is shut down afterwards (Ctrl-C to the process group, then SIGTERM, then SIGKILL; then the leftover cleanup and `ros2 daemon stop`), so the robot always starts at spawn and no state leaks between trials. No launch file was changed: the nodes are started with `ros2 run` and parameters (the oracle node and the task manager already take `objects_file`).
  - **Launcher:** one small function (`detect_launcher`): a sourced ROS 2 (`ROS_DISTRO` set and `ros2` on the PATH: WSL) runs the commands as they are; otherwise a pixi workspace (a folder with `pixi.toml`: `$ROS_SIM_DIR`, `ros_sim` next to the project folder, `~/ros_sim`) runs `pixi run bash -c "source install/setup.bash && exec <command>"` from there (the Mac, docs/ROS.md); `--launcher ros|pixi|pixi:<dir>|source:<setup.bash>` overrides.
  - **Environment:** `PYTHONPATH` with `<repo>/src` and `<repo>/ros/house_sim/scripts`, `SEMANTIC_ROOM_SEARCH_ROOT`, the runner's `.venv` removed from `PATH`, and a private network setup so two machines on one network, or a second ROS session, cannot see the simulation: `ROS_DOMAIN_ID` 77, `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`, `ROS_LOCALHOST_ONLY=1`, `GZ_PARTITION=e23-<machine>`.
  - **Logs:** per attempt the output of each process goes to `results/e2_e3/<machine>/trials/<trial_id>/a<n>/<process>.log`, compressed and cut to the last 20000 lines when the attempt ends; those folders are gitignored.
  - **Flags:** `--plan`, `--shard i/n`, `--only <ids>` (ignores `--shard`), `--limit N`, `--dry-run` (prints what would run and the commands of the first trial, starts nothing; exit 1 if the pre-flight finds problems), `--detector oracle|yolo` (default oracle), `--out`, `--machine`, `--launcher`, `--grounding`, `--no-cleanup`. One progress line per trial: index/total, trial id, outcome, wall time, estimated time left.
- **Why:** unattended runs of 60 trials need each trial to start from the same world and to leave nothing behind; the exit code of the task manager is the harness interface that D-160 promised.
- **Alternatives:** one long simulation with respawned objects (the robot would not start at spawn, state leaks); launching through one launch file per trial (no exit code, no control of the order); Docker (not available on both machines).

### D-192 Failure classes, retries, resume and the result line
- **Date:** 2026-11-30 | **Status:** Proposed
- **Decision:** each trial ends in one line of `results/e2_e3/<machine>/trials.jsonl` with `status` `finished` or `infra_failure`. A trial is **finished** when the task manager wrote a record with an end state of D-160 (`found_touched`, `found_touch_failed`, `not_found`, `timeout`) or when the grounding call failed (`grounding_failed`: a failed grounding call is a failed trial, D-008). Everything else is an **infrastructure failure**: the simulation did not start or die, Nav2 or a topic never became ready, a process crashed, the task manager exited with code 2 (TF, Nav2 or `/ground_command` missing) or without a record, or the trial ended in `error` for another reason (an exception, no robot pose). An infrastructure failure is retried once (`run.retries`, a completely fresh attempt), then recorded as `infra_failure` with the reason of each attempt; **no summary counts it as a task failure** (`coverage`, `merge`). The line holds: trial id, experiment, status, outcome, failure reason, infra reason, the attempts (status, reason, exit code, wall seconds), machine, detector, grounding mode, model and source, total wall time, simulated time, finish time (UTC), the plan entry and the task manager's complete record. A line is written and flushed when the trial ends, and a line is started on a fresh line after a torn last line. **Resume:** a trial with a `finished` line is skipped; a trial that only has an `infra_failure` line is run again; re-running after a crash never duplicates a finished trial. "Wrong object" has no class of its own: a touch that failed or matched no known object is `found_touch_failed` with its reason (`touch:no_object_match`, `touch:truth_fail`, ...).
- **Why:** infrastructure problems must not look like search failures in E2/E3; the proposal's success rate is over trials that ran.
- **Alternatives:** counting an infrastructure failure after two attempts as a task failure (hides setup problems in the results); one retry per process instead of per trial (partial states).

### D-193 Grounding without a key or network
- **Date:** 2026-11-30 | **Status:** Proposed
- **Decision:** the grounding cache (D-113) already stores validated model answers keyed on the model name, the rendered prompt, the scene graph and the vocabulary, but its folder `.cache/grounding` is gitignored. For E2/E3: `warm-cache` (once, on a machine with `GEMINI_API_KEY` and `GEMINI_MODEL`) grounds the plan's distinct command texts (10) with the real model into the committed folder `data/grounding_cache/` and writes `MANIFEST.json` (backend, model, commands); it refuses to write the manifest if any command fell back to the keyword table. The runner reads the manifest, checks for every command that its cache key is present (the same key `ground()` computes, no backend needed) and starts the grounding node with `-p backend:=<manifest backend> -p cache_dir:=data/grounding_cache`, `GEMINI_MODEL=<manifest model>` and, if the machine has no key, a placeholder `GEMINI_API_KEY` (never used when every answer is cached). A trial's `grounding_source` is then `cache` (the answer came from the model named in the manifest); the node got a new parameter `cache_dir` (and the launch file an argument) for this. A missing manifest or a command that is not cached stops the run at the pre-flight check, so a trial never silently uses the keyword table; if the cache is somehow missed during a trial, the answer is `fallback` and is printed and recorded as such. `--grounding fake` (scripted backend, its own cache folder) exists to test the pipeline and is labelled in every result line (`grounding_mode`); it must not be used for results.
- **Why:** Kristika's machine has no key; honest labelling (`cache`, with the model in the record) beats a scripted backend whose answers would be reported as `llm`; the cache mechanism, key and statistics already exist.
- **Alternatives:** the fake backend for all trials (scripted answers labelled as model answers); the keyword fallback (a different grounding method in half the trials); copying the key to the other machine (a secret).

### D-194 Shards, merge and the coverage table
- **Date:** 2026-11-30 | **Status:** Proposed
- **Decision:** `--shard i/n` takes every n-th trial of the plan starting at the i-th (1-based), so the shards together are the plan, without overlap or gap, and sizes differ by at most one; Ansh runs `1/2`, Kristika `2/2`. `merge` combines the `trials.jsonl` files of the output folders (default: every folder under `results/e2_e3/` except `merged`) into `results/e2_e3/merged/trials.jsonl`, one line per plan trial in plan order: the earliest `finished` line wins and further ones are reported as duplicates; a trial with only infrastructure failures is shown by its latest line and reported; ids not in the plan are left out and reported; plan ids with no line are listed as missing. It prints the coverage table: per E2 strategy and per E3 clutter level (level 0 = the E2 `ours` trials of the E3 placements) the planned, finished, infrastructure-failed and missing trials, `found_touched`, the other task outcomes and the success rate over finished trials only. `--strict` exits 1 if anything is missing, duplicated or unknown. The analysis itself (E2/E3 tables and figures) is not part of this.
- **Why:** two machines must be able to split and recombine the plan without agreeing anything else; infrastructure failures need to stay visible but out of the success rates.
- **Alternatives:** balancing shards by expected duration (not known yet); merging by appending (duplicates).

## Open points to confirm with Kristika
1. ~~The assumptions of D-151 and D-153~~ Confirmed by Kristika on 2026-11-29 from the house_sim code: the map Nav2 and the oracle use is the static map `ros/house_sim/maps/house_map.yaml`, generated from the layout with walls and the closed exterior door occupied and no targets or clutter on it (D-052, D-090); `position` in `objects_<scenario>.json` is the object's center (z = half its height, `house_objects.truth`); there is no decor yet, and decor, if added, goes into the same file with labels outside the vocabulary.
2. That the task manager can consume `/semantic/detections` as D-150 describes: reliable QoS with queue depth 10, a detection every 0.5 s per confirmed object, `confidence` always 1.0, and `position` being the object's centre.
3. ~~Open (D-155)~~ Decided 2026-11-29: 3.0 m for E2 and E3.
4. ~~Open (D-164)~~ Reviewed and accepted by Kristika on 2026-11-29, with the truth-check change D-176; `room_order.py` read through `PYTHONPATH` and the committed executable bit are fine. Was: the new `--position`, `--label` and `--yaw` options and the import of `footprint_radius` (it works live, but it is her file); and that `room_order.py` is not installed by `house_sim` (the task manager reads it from the repository through `PYTHONPATH`); and that the executable bit of `ros/house_sim/scripts/*.py` should be committed (it was needed on the Mac).
5. ~~E exclusion and touched-model lookup~~ Confirmed by Kristika on 2026-11-29: E is excluded for every strategy, and the E2/E3 placement must never put a target in E (rule added to D-161); identifying the touched model from the objects file is fine for the oracle detector (D-167 covers YOLO).
6. ~~D-167~~ Closed 2026-11-30 by D-187 (YOLO spike NO-GO; E2/E3 use the oracle detector; to tell Kristika). Was: realistic models are in for 10 of 12 classes (D-170 to D-175); apple and remote are still plain shapes, so YOLO can be tried, but not for those two. To decide with Kristika: whether E2 to E4 with YOLO use only the classes that are detected reliably, or stay with the oracle; the camera topics (RGB `/camera/image_raw`, depth `/camera/depth/image_raw`, frame `camera_rgb_frame`, D-097); and that the 3-tick confirmation and the task manager's threshold (D-162) are retuned for real scores.
7. ~~D-008 amended~~ Done in the code and docs (2026-11-30): a failed grounding call ends the trial as a failure (`error`, `grounding_failed`), recorded and counted as a failed trial (D-008, D-160, D-162).
8. ~~Open (E2/E3 harness)~~ Written 2026-11-30 as the E2/E3 plan and runner (D-190 to D-194, docs/EXPERIMENTS.md), not run yet; Kristika to run her shard (`2/2`) and check `plan --check` and `run --dry-run` first. Was: the trial runner must write seeded 80/20 scenario files that never place a target in E (D-161); who writes it ("Both" item) and how many trials are possible before Dec 3 are not decided.
9. **Open (D-173 consequences):** the 12/12 touch acceptance and the two task-manager trials predate the realistic objects; both are to be repeated on the Mac after `fix_fuel_textures.py` (D-171) and the new `objects_demo.json`.

Former points 1–4 were answered by D-050, D-006, D-007 and D-074; former Phase 5 points 1–3 by D-128 (`source` field agreed), D-008 (planner behavior) and the 2026-11-17 build check in Kristika's setup (see the decision history).

## Next steps
The answers of Kristika's 2026-11-29 push (D-155 range, D-008 amendment, D-161 placement rule, D-164 accepted, D-151/D-153 confirmed) are done in code and docs as of 2026-11-30. Remaining, in the order that blocks the final deliverable (Dec 3):
1. Pull-compatibility check on the Mac: run `pytest` and `ruff check .` (`objects_demo.json` and `touch_target.py` changed), run `fix_fuel_textures.py` (D-171), and repeat the touch acceptance (`touch_all.py --truth`) and the two task-manager trials on the realistic objects (D-173).
2. E2/E3 harness: **written 2026-11-30** as the plan and runner of D-190 to D-194 (60 trials; E4 is not covered), not run; next: one trial per machine (`run --only e2_p01_ours`), then the two shards (docs/EXPERIMENTS.md). Scope as planned: seeded 80/20 plausible/implausible target placement written as scenario files that never put a target in E (D-161), seeded clutter, one `task_manager_node` call per trial with the oracle detector (a `detector` setting, `oracle` by default, `yolo` optional, written into the run metadata, D-187) at `max_range` 3.0 (D-155), the touch metric with the Gazebo check (D-094, D-176), a failed grounding call counted as a failed trial (D-008), and the summary tables. A "Both" item; the planner side (D-140) also needs Ansh's review.
3. Exercise the paths that have not run live (each is listed as unverified in its decision): the `nearest`, `sweep` and `oracle` strategies, a failed grounding call, the timeouts, a `found_touch_failed` and a `not_found` trial, the `cmd_vel` turn, a real collision, and the `ollama` backend through the node.
4. Run E2 to E4 with the oracle detector.
5. YOLO is done as a spike (D-180 to D-187): NO-GO with off-the-shelf weights, so E2 to E4 use the oracle detector. Nothing more to run; put the result in the report (docs/YOLO.md section 5 has suggested wording) and tell Kristika.
6. The final report and the demo: E1 (two result folders, `results/e1`), E2 to E4, the failure analysis, and the Fuel model attributions (CC-BY, D-170).
7. Promote the Proposed decisions that have evidence (D-129, D-132, D-150, D-154, D-160 to D-163, D-165, D-166 are candidates) once the unverified parts they list have run or been accepted as out of scope.

## Decision history
- 2026-11-30: D-187 follow-up: the task manager's trial record gets `detector` and `detection_source` fields, a new parameter `detection_source` (default empty = any source) makes the detection inbox ignore other sources (counted as `detections_ignored`), the runner passes `--detector` as both, and the merge coverage table has a detector column. One 101-character line in `e23_run.py` wrapped. No decision promoted.
- 2026-11-30: E2/E3 plan and trial runner (D-190 to D-194) proposed, written without running anything: `e23_plan.py` (deterministic plan: 10 placements, 8 plausible and 2 implausible, never room E; E2 40 trials; E3 reduced to 20 trials, 60 in all, level 0 reusing the E2 `ours` trials), `e23_results.py` (outcome classes, resume, merge, coverage), `e23_run.py` (fresh headless simulation per trial, pixi or sourced-ROS launcher, shards, retry once, per-trial logs), `configs/e2_e3.json`, docs/EXPERIMENTS.md; grounding replayed from a committed warm cache (`data/grounding_cache/`, new `cache_dir` parameter of the ground node). Tests: `tests/test_e23_plan.py`, `tests/test_e23_run.py`.
- 2026-11-30: YOLO vs oracle spike result recorded (one tour of K, LR, D; off-the-shelf YOLOv8n, OpenCV dnn): the oracle confirmed 5 objects, YOLO matched 0 (recall 0 of 4 covered), best raw scores laptop 0.50, cup 0.16, orange 0.06, bowl 0.05; domain gap and scale are the likely causes. NO-GO. D-187 (Accepted): E2/E3 use the oracle detector, the detector is a flag (`oracle` default, `yolo` optional), YOLO is reported as a negative spike result. D-180 to D-186 set to Accepted as built, D-167 closed; the best-effort QoS hypothesis of D-184 confirmed. New status `Accepted` described in "How to use this file". docs/YOLO.md has a Result section and suggested report wording; ROS.md and README point to them. Nothing else promoted.
- 2026-11-30: Third YOLO run: frames flow (40 to 70 ms) but only the laptop produced boxes while the oracle confirmed orange, apple, bowl, laptop and cup. D-186 proposed: raw top scores in the statistics line, `debug_dir` JPEGs with all boxes from 0.05, a start-up `scale:` line; docs/YOLO.md section 2c says how to tell scale from domain gap. Nothing run.
- 2026-11-30: Second YOLO run on the Mac: camera_info arrived, depth once, RGB never; executor, timer and callbacks healthy, so the two-executor explanation is refuted. D-184 Revision 2 (hypothesis, unconfirmed): large messages lost under best-effort QoS; RGB and depth subscriptions now RELIABLE/VOLATILE/KEEP_LAST 10 with the parameter and launch argument `image_qos_reliability`. docs/YOLO.md section 2b updated. Nothing run.
- 2026-11-30: First run of the YOLO node on the Mac processed no frame (silent `0 frames`). D-184 revised without running anything: the TF listener moved to its own node (the node had been handed to a second executor by `spin_thread=True`, the most likely cause, unconfirmed), non-blocking TF lookups on the newest RGB frame TF covers, `YoloPipeline.skip_frame`, and instrumentation (always-printed counters, first-message lines, `waiting for images`, once-logged callback exceptions); D-181 notes the unexercised OpenCV dnn path. docs/YOLO.md section 2b has the ranked diagnosis. Statuses unchanged (Proposed).
- 2026-11-30: Phase 10 YOLO detector and spike evaluator (D-180 to D-185) proposed, written without building or running anything: ROS-free `yolo_detector.py` (letterbox, YOLOv8 decoding, depth, projection, tracker, ONNX loader) and `detector_compare.py`; `yolo_detector_node` and `yolo_vs_oracle_node` with launch files in `lang_grounding_ros`; `CameraPose.to_map` added to `oracle_detector.py`; numpy added to the `dev` extra; `/models/`, `*.pt` and `*.onnx` gitignored; docs/YOLO.md. D-167 updated, still Open.
- 2026-11-30: Housekeeping after Kristika's push (nothing run). D-155: code default of `max_range` changed to 3.0 m (library, node, launch; tests, ROS.md, README updated; D-152 text corrected). D-164 set to Agreed (accepted by Kristika). D-008 amendment, D-161 placement rule and D-164/D-176 reflected in D-142, D-160, D-162, D-164, D-094, ROS.md; D-070 and D-167 say 10 of 12 classes have realistic models and that YOLO claims must name the classes; open points and Next steps rewritten. `.gitignore` now ignores `results/trials/` and `results/trials_test/` (`results/e1` stays tracked). No other decision promoted.
- 2026-11-29: Kristika's answers to Ansh's open points: D-155 agreed (oracle 3.0 m); D-008 amended (failed grounding ends the trial as a failure); D-161 E exclusion confirmed with a placement rule; D-164 reviewed and accepted, with D-176 (truth check reads the target's pose from Gazebo) proposed; D-151/D-153 assumptions confirmed.
- 2026-11-29: Touch acceptance with the realistic objects: 10/12 (banana and laptop failed the Gazebo check). D-175 proposed: banana box and visual offset from the collision view, laptop turned lid toward the approach. D-174 (LF line endings) proposed after `python3\r` stopped the scripts in WSL.
- 2026-11-29: D-173 proposed: catalog shapes resized to the measured models and drawn as nested Fuel models (10 classes); laptop and teddy bear moved 5 cm in the demo scenario; touch acceptance to be repeated.
- 2026-11-29: D-172 proposed: models chosen (red ACE mug, turquoise bowl, the other first choices); `model_sizes.py` measures them before the catalog changes. Gallery bottle verified upright on the floor.
- 2026-11-29: D-171 proposed: the Google scanned models showed the sandwich's texture (all are named `texture.png`); `fix_fuel_textures.py` renames them in the local Fuel cache. Gallery poses fixed for the bottle and the phone.
- 2026-11-29: Phase 9 realistic object models: D-170 proposed (Fuel candidates for 10 of 12 classes, none for apple and remote; `worlds/model_gallery.sdf` to check them by eye). Catalog unchanged.
- 2026-11-26: Verification on Ansh's Mac (ROS 2 Jazzy in pixi, Python 3.12.14, Gazebo GUI): `house_world` topics present; `/ground_command` with `backend:=fake` and `backend:=gemini` (1.2 s; cache hit on the second call, 0.0004 s); the oracle detector's detections match `data/objects_demo.json`; two task-manager trials found and touched their targets (t001 banana 40.6 s, gap 0.049 m; t002 teddy bear 92.2 s, gap 0.134 m; both Gazebo check PASS, 0 collisions; Nav2 costs and Nav2 spin worked). Evidence added to D-128 to D-132, D-150 to D-154 and D-160 to D-166; none promoted. D-132 rewritten for the two verified environments (Kristika's apt/WSL, Ansh's Mac/pixi) with the symlink, `chmod +x` and `pixi run` notes. D-155 (oracle range for E2/E3, Ansh proposes 3.0 m) and D-167 (YOLO blocked on realistic models) added as Open. Stale text fixed: the Interface specs heading and `GroundCommand.srv` (`source`), the D-110 body, a note on D-016 versus D-113.
- 2026-11-26: Phase 8 task manager (D-160 to D-166) proposed, written without building or running anything: ROS-free `trial.py` with tests, `task_manager_node` and launch file in `lang_grounding_ros`, and optional `--position`, `--label` and `--yaw` arguments added to Kristika's `touch_target.py` (D-164, to be confirmed with her).
- 2026-11-26: Phase 7 oracle detector (D-150 to D-154) proposed, written without building or running anything: ROS-free `oracle_detector.py`, `oracle_detector_node` in `lang_grounding_ros`, `SceneGraph.room_at`. Three points for Kristika added to the open points.
- 2026-11-20: Phase 6 room-order planner and E2 baselines (D-140 to D-144) proposed: ROS-free `room_order.py` with tests, no ROS node yet. Planner and baselines are a "Both" item, so they need Ansh's review.
- 2026-11-17: Phase 5 build verified in Kristika's setup (ROS 2 Jazzy from apt, Ubuntu 24.04 in WSL, system Python 3.12; workspace `~/ros2_ws` outside the repository): `colcon build --symlink-install --base-paths /mnt/c/Users/krist/semantic-room-search/ros` builds `semantic_msgs`, `lang_grounding_ros` and `house_sim`; `ros2 interface show` lists the `source` field; the launch file finds the repository through the symlink and sets `PYTHONPATH`; after `pip install --user --break-system-packages "pydantic>=2"` (Ubuntu's own python3-pydantic is 1.x) the node starts with `backend:=fake` and `ros2 service call /ground_command` returns `success=True`, target `banana`, six room probabilities, `source` `llm` then `cache`. Open point 3 closed. Not yet checked: the Gemini and Ollama backends through the node.
- 2026-11-17: Kristika confirmed the `source` field (D-128 set to Agreed) and decided the planner behavior for `success: false` and `source: fallback` (D-008, Agreed). Open point 3 (build in her WSL/apt setup) stays open until the smoke test there.
- 2026-11-17: Phase 5 (ROS 2 interfaces and the `/ground_command` node): D-128 to D-132 proposed, written without building or running anything. New `source` field of `GroundCommand.srv` awaits Kristika.
- 2026-11-16: Touch acceptance run (D-094) on the demo scenario: 11/12 passed against Gazebo truth (true gaps 0.046–0.048 m on the gap stop, 0.135–0.136 m on the depth stop, cell phone 0.000 m). The cup failed with 0 sightings and a false `gap` success; D-098 amended: whole-width first search and an `unseen` failure.
- 2026-11-16: Step 7 verified in Gazebo (bottle true gap 0.136 m on the depth stop, banana ~0.047 m on the gap stop). Phase 3 step 8: D-093 (one-command trial launch) and D-094 (touch acceptance against Gazebo ground truth) proposed.
- 2026-11-16: D-098 revised (floor-filtered depth tracking in the odom frame; depth stop 0.14 m) and D-099 updated after the Gazebo runs: depth showed the floor, and AMCL was 4–11 cm off at the targets.
- 2026-11-15: Phase 3 step 7 (approach and touch) decisions D-098, D-099 proposed. D-097 verified in Gazebo (center depth 1.507 m against 1.51 m expected).
- 2026-11-15: D-097 (depth camera, new topics `/camera/depth/image_raw` and `/camera/depth/camera_info`) proposed. Step 6 verified in Gazebo (bumper contacts with `obj_bottle_0` and a wall).
- 2026-11-15: D-116, D-119, D-120, D-121 and D-122 set to Agreed. The vocabulary note in D-100 fixed (the catalog now has all 12 classes).
- 2026-11-15: E1 experiment runner (D-125 to D-127), the `names_only` ablation rendering (D-124) and the fallback reason and backend latency fields (D-123) proposed.
- 2026-11-15: D-107 set to Agreed (Gemini schema conversion verified live with one easy command; relational commands, retries and free-tier rate limits still untested). E1 label tool (D-121) and labeling guideline (D-122) proposed.
- 2026-11-15: E1 set is 39 commands with strict vocabulary coverage (D-119); `.env` is now read automatically by a standard-library loader (D-120, amends the ".env is not read" sentence in D-105). Both Proposed.
- 2026-11-15: D-004 and D-005 set to Agreed (Kristika confirmed on Nov 15 that the planner uses `room_prior` only and that the detector computes `room_id`). Prompt builder amended to the real prompt files (D-116). E1 command checks (D-117) and E1 label format (D-118) proposed.
- 2026-11-15: Phase 3 step 6 (contact sensor) decisions D-095, D-096 proposed. Found: the simulated Waffle camera is RGB only (no depth), although the proposal assumes RGB-D.
- 2026-11-15: Kristika's answers to Ansh's interface questions: D-006 (planner uses `room_prior` only) and D-007 (detector computes `room_id`) agreed; D-074 (oracle truth files `data/objects_<scenario>.json`) agreed; open points 2–4 closed. D-051 to D-092 promoted to Agreed by Kristika. D-070 updated: catalog extended to the 12-class vocabulary (orange, bowl, cell phone added), so the vocabulary note in D-100 is resolved.
- 2026-11-14: Phase 4 grounding loop, backends, cache and logging (D-104 to D-115) proposed. Prompt files and the keyword table are placeholders or drafts awaiting the user's text and review.
- 2026-11-14: D-003, D-020, D-022, D-046 set to Agreed. D-014 wording updated to match D-103 (floored rooms held exactly at the floor; status unchanged). D-047 (optional `viewpoints` field with point-in-polygon check) proposed. Log entries put in numeric order.
- 2026-11-14: Phase 4 grounding output schema and validator (D-100 to D-103) proposed.
- 2026-11-14: Phase 3 step 5 (clutter) decisions D-090 to D-092 proposed. Step 4 verified (viewpoints E 1, K 2, LR 2, D 1, B1 2, B2 2).
- 2026-11-14: Phase 3 step 4 (search viewpoints) decisions D-080, D-081 proposed. Step 3 verified in Gazebo (objects on the floor, clear of doorways, robot stops on contact).
- 2026-11-14: Phase 3 step 3 (target objects) decisions D-070 to D-073 proposed; open point 4 (oracle ground-truth source) added. Step 2 verified: room tour reached all 6 rooms.
- 2026-11-13: Phase 3 step 2 (AMCL + Nav2) decisions D-060 to D-064 proposed. Step 1 verified in Gazebo (spawn in E, lidar, E-K door, closed exterior door).
- 2026-11-13: D-050 (map frame = Gazebo world frame, origin at the bottom-left outer corner, map yaml origin [-margin, -margin, 0]) agreed; open point 1 closed. Phase 3 simulated house decisions D-051 to D-057 proposed.
- 2026-11-12: Phase 1 scene graph implementation (D-040 to D-045) proposed.
- 2026-11-12: Phase 2 skeleton (D-030, D-031) proposed.
- 2026-11-12: Phase 1 started (D-020 to D-022); Phase 0 started; D-001, D-002 agreed; D-003 to D-005 proposed; grounding node decisions D-010 to D-017 recorded from the design discussion.
