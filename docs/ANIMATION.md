# Animating a GeckoLib mob

For `mob/clips.py` and the springs in `mob/rig.py` of a `pipeline` project. The build order is in `guide mobs`. The facts below are
about export, contact and measurement; how the creature moves is yours to design.

## Before the first clip

How this creature moves comes from its body and character, not from this page. Two attacks that share a
wind-up are one attack to the player. The contact frame is a tick the server knows; everything around it is free. Look at
`anim sheet` for the pose and at client burst frames for the timing; a sheet cannot show timing.

## Clips

- Clips are functions of time returning offsets from rest (`mob/clips.py`): sums of easing curves and oscillators, not tables of keys. Sampling, key reduction, grounding and export are the toolkit's job.
- Ground locomotion and full-body clips on the legs; leave upper-body actions ungrounded and key only upper-body bones in them so the base controller keeps the legs. A hop that must stay planted is a heel-rise, not a root lift.
- `lib/ik.two_bone` points the middle joint toward `pole` (fixed in 1.5.0; before, a negative flex range pointed it away and projects mirrored the pole). Sweep the pole in from the rest direction as a squat deepens so the thigh twists continuously; key rotations are unwrapped to the nearest equivalent Euler triple, so IK output no longer makes controller transitions spin.
- Sample contact clips densely: interpolation between 20 Hz keys put a seated contact 0.78 px off its axis mid-bounce (gate 0.6); 60 Hz gave 0.31. One solver function per family of contact clips (all squats, all seat poses) with its own offline gate script keeps every clip exact.
- Contact is solved, not eyeballed: `lib/ik.py` puts a hand, paw or foot on a point of another bone for the body pose of that frame; when the target is out of reach, add a lean and a shoulder first. Props that change hands use two prop bones (one per owner) swapped at one key; check the swap error in pixels offline.
- A clip built around a fixed contact (a seat, a mount, a held partner or prop) is grounded once by its rest pose so the contact cannot drift; export the anchor points the entity code needs as constants alongside the clip ticks.
- Something that changes hands between the world and the rig (a block the mob uproots, rides or picks up) is one definition: the same shape and paint function build the block model, its texture and the prop bone, the mob faces a cardinal direction, and the hand-off is a visibility flip of identical pixels on one tick (the server removes the block while the prop appears). World-lock the prop bone in the model for the sequence (cancel root motion and the render lift) or easing out of idle moves it.
- Events carry timing: `events={"contact": [0.3]}` becomes a tick constant for the server and a timeline instruction for the client.
- A clip starts late by its controller's blend. A controller made with `transitionTicks` N first eases from the current pose to the
  clip's first frame for N ticks, then plays it, so frame c is on screen N + c ticks after the cause (GeckoLib 4.9.3 and 4.9.6
  bytecode). Timeline instructions do not wait for it: one at tick c fires c ticks after the cause, together with the server's tick
  constant and N ticks before the pose it was drawn on. One inside the first N ticks fires when the blend ends, at N. The kit blends 4 ticks on `base` and 2 on `action`. So:
  - a face, part swap or removal driven by a synced tick counter (`deathTime`, an action tick) adds N to thresholds read off the
    clip. A death face without it showed 4 ticks before the body got there; a body removed at `X_TICKS` loses its last N ticks.
  - where the hit has to land on the drawn pose, put the event N ticks (N / 20 s) after that pose in the clip, or give the
    controller 0 blend ticks and start the clip from a pose close to the idle.
- `keyed(t, [(time, value), ...])` eases between poses, numbers (how far into a squat) or points (an IK target).
- A channel whose keys all sit at rest is dropped, and the base loop then keeps moving that bone under a one-shot: name it in `@clip(..., keep=("prop",))` to hold it still for the clip.
- Legs that bend backward (a bird's hock, a hind leg's lower joint) need the other flex range: `two_bone(..., flex=(-45, 135), pole=(0, 0, 1))`;
  the default suits a knee. Hang the legs beside the body bone, not under it, when a lunge must not drag planted feet.
- `anim --validate` notes every clip that puts a part below the floor (bone, depth, time). It is not an error, because a burrower means it;
  for a death or a lunge, ground the clip (`"legs"`, or `"all"` when the body lies down) or lift the part.
- Foot speed against ground speed: the kit plays the walk clip at one speed. To follow the mob's real speed, chain
  `.setAnimationSpeedHandler(m -> m.walkAnimation.speed() > 0.05F ? m.walkAnimation.speed() / S : 1.0)` on the base controller, S being
  `min(4 x blocks per tick, 1)` at the speed the clip was drawn for. The base controller also plays idle and death, hence the 1.0.
- Sign conventions of the usual biped rig: arm forward +rotX and elbow flex +rotX (a negative forearm X bends the elbow backward), thigh forward +rotX, knee bend -rotX. `anim --validate` checks `REACH` (a hand ahead of the body at an event) and `JOINT_RANGES` from `mob/clips.py` on the posed rig.
- `anim sheet` frames every frame from the model's rest bounds, so a tall mob is shown whole (a fixed one-block
  framing showed a three-block mob from the hips down).
- `posecheck` (run by `all`) poses every cube on sampled frames of every clip and reports cube centres of one body
  group buried in another (a hand in a thigh, a thigh through the other one), the rest pose included. Groups are the
  subtrees under the trunk; set `POSE_TRUNK`, `POSE_JOINTS` and `POSE_CONTACTS` in `mob/rig.py` for joints and
  contacts a clip means. On a family of large mobs it found 27-29 buried pairs per mob, most at rest (arms sunk into
  the legs): opening the bind pose by 12 degrees and two clip fixes took all three to zero.
- `jointcheck` (run by `all`) is the opposite test: a part that touches the part it hangs on at rest must still touch it
  on every sampled clip frame and at every spring clamp. It prints the gap in pixels from the exact separation of the
  posed boxes, so a floating forearm or tail is a number, not something to notice in a sheet. `JOINT_FREE` in
  `mob/rig.py` names parts that may leave (a halo, a head that comes off in one clip).
- State changes that swap visible geometry (garments, forms, held items) are best driven procedurally from a synced value over a fixed number of ticks, with the server refusing a new change while one runs; a keyframed controller cannot swap geometry sets cleanly.
- Pose changes through a server choreographer: fire the exit one-shot while the synced state already holds the destination, so the base loop is already correct when the one-shot ends (no snap back).

## Secondary motion

`kit PROJECT springs` is the solver; `mob/rig.py` SPRINGS is the data. Measure in the template's opt-in `springs` scene (`verify --client --scenes springs`): the subject glides on a sine path, and `build_assets.py springs` reads that scene by default. A standing subject under-read (proposed gains 3-30x too high) and per-tick teleports with instant reversals over-read 10-80x; the sine path brought bones into 66-78 % of each clamp in one retune; a bone that starts far above its clamp (3.5x on the example's ears) lands near it and needs a second. A scripted track must also set the subject's motion (deltaMovement) every tick it moves, or GeckoLib never plays the walk loop and the springs measure a slide. A single bone moves up to 0.17 between identical runs: tune on the mean of several logs (`springs scene log=A log=B log=C`); `springs --validate` only reads; a bone still above the band at the gain floor is kick-dominated (lower the footfall kick, not the gain). Retuning from the last run alone ping-ponged under that noise (one bone 0.63 -> 1.36 -> ...), so `springs` keeps each bone's runs in `spring_history.json` and sets the gain from the mean sensitivity (peak per unit gain) over the last four runs (the first run is the plain proportional step); changing a spring's k, c or clamps starts its history again. Read the class comment for the rules. In short: sprung parts hang from `_phys` bones no clip keys; the drive is measured acceleration (animated parent motion per frame, entity translation per tick, turning), integrated in 4 ms steps with the filter inside the steps; long frames and teleports restart the estimators; outputs are soft-clamped; gains come from a traced, scripted client scene so ordinary motion peaks at 65-85 % of each clamp. A scene labels its trace lines with `s.tag("name")`; the client shows a short teleport as three ticks of fast travel, so the solver treats a large velocity step as a jump (a scene that teleports the subject once traced 27 times the clamp before it did).

Clamps of a spring are (rotation in degrees, position in px, scale as a fraction of the lever arm). The position clamp translates the part at its hinge, so it opens the joint by up to that many pixels: keep it 0 for hinged parts (tails, ears, hair, straps) and use it only for soft parts sunk in their host. A scale clamp of 0.1-0.2 is squash and stretch; read as pixels (12) it lets the part grow thirteen times. In one project tuples like `(20, 30, 12)` detached the tails of four mobs in motion and `(24, 0, 0)` fixed them; `jointcheck` now reports exactly that, with each spring's lever arm beside the centre of its cubes.

Cloth over a sprung part cannot be a child of it (it would squash with it) and cannot stay still (the part pokes through). `FOLLOWS` in `mob/rig.py` gives such a bone a share of one or two sprung bones' motion (`SpringBones.follow`, called by the kit model after `apply`): plates nearer the part take more (1.0, 0.75, 0.5, 0.25 by distance), and the bone shares the source's parent and pivot. In one project that took in-flesh clipping at the bounce extremes from 1.7 px to 0.1 px and seam gaps from 4.0 to 0.8 px. `covercheck` (run by `all`, rows in `COVERS`) is the offline gate: what must stay covered is probed against the cloth over it at rest and with the springs at their clamps, followers included.

Hanging parts (a chain on a lowered head, a pendant, a tassel) take a 7th SPRINGS element, the gravity hang (weight about x, weight about z, min and max degrees): the bone turns so what hangs from it points at world down whatever its parent does, eased over 0.09 s, and the spring swings on top. The turn is solved exactly for the Rz*Rx order GeckoLib applies (0 degrees of error up to 120 degrees of tilt inside the clamp), so a diagonal tilt hangs as true as a tilt about one axis. A chain strung between two points takes x only, with its pivot on the line through both ends.

Thin translucent cloth on a `SharedBoneLayer` is lit by its own normals, so a strip facing down (under a bulge) renders far darker than the panel hanging in front of it (98 against 148 in one in-game sample). `layer.flatLight = true` lights every face of that layer as one facing up, for cloth whose texture already carries its shading (203 against 200 after).

Chains that must reach somewhere (hoses, ropes, tethers) are a different tool: a verlet chain pinned at one or both ends, simulated in world space on the client, written to sibling segment bones with `BoneMath.writeSegment`. Lessons: a driven chain never carries slack (derive segment length from the arc you want), sub-step with the anchor travel (at most 0.5 px per step) so a snapping hand cannot stretch it, re-seed on a stall frame as on a teleport, trace stretch and gate it (0.9-1.15), and keep an analytic catenary as the fallback.
