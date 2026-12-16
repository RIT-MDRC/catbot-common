# catbot-common

Shared agreement surface between the Pi repo (Catbot) and the
Orin repo (catbot-orin). Read the README for the boundary rule:
common holds what both machines must agree on or both execute;
machine-local setup, defaults, and deploy files stay in the
machine repos.

## Boundaries

- `catbot_description` is standard library only, Python 3.10+.
  No ROS, no torch, no hardware imports.
- `catbot_supervisor` core is standard library only at import
  time. ROS launch imports stay inside functions
  (`launch_helpers.py` is the pattern). Entry nodes live in
  the machine repos; do not add Pi/Orin node code here.
- Interface changes are wire-contract changes: coordinate both
  consumers, and expect a pin bump in both machine repos.
- Policy and simulation command real joint angles only; no
  motor-space math in common. Exact transmission kinematics
  lives in Foundation in the Pi repo.
- `tests/fixtures/contract.json` stays authoritative in the Pi
  repo; do not fork a copy here.
- `tools/build-core.sh` is the shared build logic both machine
  wrappers source. It must not import ROS packages. The profile
  contract (variables and hooks a wrapper sets) is documented in
  its header; changing it means updating both wrappers in the
  same pin bump. Machine build-mode defaults stay in each
  repo's `colcon_defaults.yaml`, not here.

## Verification

CI (`.github/workflows/policy.yml`) is authoritative: unit
tests for description and supervisor core, the build-core
fixture harness (`tools/test-build-core.sh`), plus a ROS Humble
build of all three packages standalone. Run the unit suite
locally with:

```sh
python3 -m pytest src/catbot_description/test src/catbot_supervisor/test
```

Pair-integration tests (both supervisor nodes together) live in
catbot-orin CI with a test-only Catbot checkout, not here.
