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

4. `tools/build-core.sh` — shared workspace build logic both
   machines execute: guards, lock, targeted stale-tree cleans,
   prefix-path prune, colcon invocation, install verification,
   build stamp. Each machine repo keeps a thin wrapper
   (`build.sh` on the Pi, `services/build.sh` on the Orin) that
   sets only its profile (workspace, verify packages, jobs,
   guard messages, hooks) and sources the core from the pinned
   submodule. The profile contract is documented in the core's
   header; `tools/test-build-core.sh` is its fixture harness.
   Build-mode defaults stay per-machine in `colcon_defaults.yaml`.

## Consumption

Both machine repos consume this repo as a pinned submodule at
`external/catbot-common`, symlinking the three packages into
their `src/`. Pin bumps happen when common changes; a common
change is by definition an agreement-surface change both sides
adopt consciously. Machine-only changes need no cross-repo PR.

## Status

Phases 2-3 of the shared-core plan are done: both machine repos
consume this repo as their pinned submodule. Phase 4 adds the
shared build core above; on-robot full-clean verification is
Phase 5.
