# catbot-common

The agreement surface between Catbot's two computers: the
Raspberry Pi (body control, in
[Catbot](https://github.com/RIT-MDRC/Catbot)) and the Jetson Orin
(policy, sensing, launch, in
[catbot-orin](https://github.com/RIT-MDRC/Catbot-orin)).

Common holds only what both machines must agree on or both
execute. If a value can differ per machine without breaking the
pair, it stays in that machine's repo.

## Packages

1. `catbot_interfaces` — ROS messages and services both sides
   speak. The wire contract.
2. `catbot_description` — hardware profile, actuator mapping,
   `ACTION_NAMES`, shared validators, cross-machine timing
   constants, firmware protocol values (`MotorState`, CAN
   command layout). Standard library only, Python 3.10+.
3. `catbot_supervisor` — supervisor core both nodes build on:
   mode/action-gate logic, jobs, health, heartbeat recovery,
   manual control, script error reporting, system-control
   constants, launch-argument helper, build-stamp reader.
   The Pi and Orin entry nodes live in their machine repos
   (`catbot_supervisor_pi`, `catbot_supervisor_orin`).

`tools/build-core.sh` (shared build logic, per-machine wrappers
in each repo) lands in a later phase.

## Consumption

Both machine repos consume this repo as a pinned submodule at
`external/catbot-common`, symlinking the three packages into
their `src/`. Pin bumps happen when common changes; a common
change is by definition an agreement-surface change both sides
adopt consciously. Machine-only changes need no cross-repo PR.

## Status

Phase 2 of the shared-core plan: populated inert. Consumers
switch in Phase 3; until then the machine repos still build
from their own copies and this repo affects nothing on the
robot.
