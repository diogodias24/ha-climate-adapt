# ADR 0001: The setpoint boost changes the setpoint that is sent, not the target

Status: accepted (2026-12-13), amended 2026-12-17 (see Amendments)

## Context

ClimateAdapt controls split units over one-way IR. Every decision tick re-sends one
command (mode, setpoint, fan), and nothing comes back: the unit's own display of the
setpoint is only what was last asked of it. Some units read closer to their own target
at their own sensor than the room sensor does. They then decide the room is warm (or
cool) enough and modulate down while the room is still short of the target, sometimes
for hours. The ladder's decision is right in that case (the room does need heat or
cooling); the command is what fails to deliver it.

## Decision

1. The sent setpoint may differ from the target. In a plain heat run or a plain cool
   run, ClimateAdapt may send `setpoint + level` (`setpoint_boost.py`, pure, one state
   per room). The level is signed: positive on heat, negative on cool. The decision
   (`Decision.setpoint`), the comfort temperature, the band, the effective target the
   sensors publish and the manual-change rules keep the unboosted setpoint. The command,
   the command ledger and the log carry the sent value, and the Comfort sensor shows
   both (`setpoint_boost`, `unit_setpoint`).
2. The only input is the room temperature (and the clock). The boost moves 0.5 K
   further on every 30 minutes while the room is more than 1.0 K short of the setpoint
   and has moved less than 0.3 K towards it in the window; it steps back 0.5 K per
   decision tick once the room is within 0.3 K of the setpoint. Cool is the exact
   mirror of heat. ClimateAdapt stays a "dry" controller: temperature, humidity, time
   and sun. No outside air, no power, no unit telemetry. A signal from the unit would
   be better, but there is none over IR, and a rule that reads only the room needs no
   new configuration.
3. The boost is capped by one user number for both directions (Setpoint boost max, 0
   to 3.0 K, default 2.0) and by the unit's own `max_temp` (heat) or `min_temp`
   (cool); the stored level is what was really sent after the clamp. There is no other
   limit. A cap is needed because the rule is open-loop: it cannot know whether the
   unit is slow, off-target, or the room is gaining or losing heat faster than the unit
   can handle (an open window), and a boost that grows without limit would overshoot
   when the unit finally catches up. 2.0 K is a deliberate ceiling: enough to defeat a
   sensor offset of a degree or two, small enough that a mistaken boost is a warm or
   cool room, not an unsafe one. The step back means the overshoot is bounded by the
   cap and by one tick's reaction.
4. The boost is not persisted. After a restart a running run starts again at 0 and
   steps again. A stored level could be applied to a room that has since changed, to a
   unit someone else is now driving, or to a run that no longer exists; the cost of
   forgetting is 30 minutes per step.
5. The boost ends with the run, a mode change, a manual change, a switch off or a
   lowered limit. It is never used for fan, dry or a held direction. It does act inside
   a night or dusk coast window: the coast decides whether a run starts, and the boost
   only acts on a run that is already going.

## Consequences

- The ledger, the sensors and the unit can show different numbers while a boost is on,
  and anything that compares the unit's setpoint with the target has to know about
  `unit_setpoint`. That is the price of keeping the target honest.
- The run verification ("has the room moved as expected after N minutes", and "is the
  room near the setpoint, so the run worked") still judges against the unboosted
  setpoint. It asks whether the room reached its target; against the boosted number the
  room would never count as near, and a successful boosted run would be reported as one
  where the unit did nothing.
- A noisy sensor can delay a step by one or two ticks, but cannot make the boost
  oscillate: the level only goes up on a flat room and only goes back near the target.
- Not boosting is always safe: with the switch off, or the number at 0, the unit gets
  the plain setpoint exactly as before this change.

## Amendments

2026-12-17, correcting or refining the decision above:

- Item 2: a step, up or down, is 0.5 K or the unit's own temperature step when that is larger, so 1.0 K
  on a whole-degree unit. The movement is measured over a sliding window, from the newest reading that is at
  least 30 minutes old, not from the start of the run. This catches a room that rose early and then stalled.
  The cost is that a coarse sensor (0.5 K steps) can make a steady climb look flat, and on a long climb
  the boost can then reach its cap. The cap and the step back bound the effect.
- Item 3: the user's number is also rounded down to the unit's temperature step.
- Item 5: a lowered limit does not end the boost, it brings the level down to the new limit. A limit of 0, or
  the boost switch off, brings it to 0. "A switch off" also covers the room's Enabled switch, and a fresh-air
  pause ends the boost too.
- Item 5: a climate entity that is missing, `unavailable` or `unknown` on a decision or an update also ends the
  boost, and the Comfort sensor shows none. The rule is open-loop: it reads the room, and a unit that cannot be
  reached cannot respond, so steps taken meanwhile would only pile up and the first command after the gap
  would carry all of them. The run starts again from 0 when the unit is back, and the next step comes no
  sooner than 30 minutes later. Whether a command is sent to an unavailable unit is not changed.
