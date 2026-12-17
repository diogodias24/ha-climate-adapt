# ADR 0002: The heat start point moves heating only, not the band

Status: accepted (2026-12-17)

## Context

Heat started at the comfort band's low edge, two kelvin under the comfort temperature,
less the heat dead-zone or the empty-room widening. Some rooms are cool at that edge and
users asked for heating to start sooner. Raising the low edge itself would do that, but
the low edge is read by more than heating: the night coast window (forecast under the
low edge), the coast rule that a room under the low edge never coasts, the direction
guard's bypass, the band shown to the user and the learning that reads it.

## Decision

1. A per-room number, Heat Start Below Comfort (K, default 2.0, 1.0 to 3.0 in 0.5 steps),
   sets a separate heat start edge, `comfort temperature - value` (`Band.heat_edge`). At
   2.0 it is the low edge, and every decision is what it was (checked by hashing a grid
   of decisions taken before the change, `tests/test_heat_start_default.py`).
2. The dead-zone and the empty-room widening are measured from that edge. In a coast
   window `heat_band()` resets heat to start at that edge, not at the low edge.
3. The low edge does not move. The coast window, "under the low edge never coasts", the
   direction guard's bypass, the band and the heat setpoint keep reading it.
4. The mild-weather early exit is measured from the higher of the two edges. Measured
   from the low edge, a start point of 1.0 K would start a run under `low + 1.0` and
   release it at `low + 0.5` on the next tick: start/stop flapping on every mild day.
5. Heat never starts closer than 0.5 K under the heat setpoint on the unit's step grid
   (`HEAT_START_GAP_C`), and this floor never moves the start under the low edge. On a
   unit that takes whole degrees, `Tc - 0.5` can round down by up to 1 K, and a start
   point of 1.0 K would then leave almost no gap between starting and stopping.

## Consequences

- A start point set above the low edge leaves the mild-weather exit nearly or wholly
  unused. That is the point of the setting. At 1.0 K the exit is `Tc - 0.5`: the heat
  setpoint when that is on the unit's step grid or rounds down to it (the 0.5 K floor
  then lowers the start edge to match), and up to half a step under the setpoint when it
  rounds up (Tc 21.3 on a 0.5 step unit: released at 20.8, setpoint 21.0).
- A start point under the low edge (2.5 or 3.0) leaves a room under the band without heat
  until it passes the start point. The exit still never releases a run under the band.
- `heat_band()` takes the unit's step, so the published heat start
  (`heat_starts_below`), the offers and the ladder agree.
