# Description agreement

Run from rust/ with Python 3 available. Source JSON remains in
src/catbot_description/catbot_description. No ROS or hardware is needed.
A standalone common checkout and the Pi checkout each own their Cargo.lock.

    cargo fmt --all -- --check
    cargo clippy --workspace --all-targets --locked -- -D warnings
    cargo test --workspace --locked
    RUSTDOCFLAGS="-D warnings" cargo doc --workspace --no-deps --locked
    cargo build --release --workspace --locked

Use Rust 2024 with Rust 1.89.0 as the pinned toolchain and MSRV. CI uses
native ARM64 Linux for both workspaces. Deploy future executables built on
a Humble-compatible ARM64 image, with version and checksum. Do not rely on
the runner's libc for deployment. No executable is deployed in Phase 1.
Review lock changes, licenses, provenance and advisories before adding crates.
Use crates.io and checked-in paths only. Keep serde_json order and float
round trips, SHA-256, ryu and thiserror. Vendor from the lock for offline
builds when needed. No dependency downloads at robot startup.

Use standard threads and bounded channels. Revisit Tokio only with measured
I/O contention and explicit cancellation tests. Logic returns typed errors.
Map errors to the stable wire text in the adapter. Log context separately
via ROS logging at info for transitions, warn for degradation, error for
faults and debug for samples. Use monotonic time passed into logic and
inject timestamps in tests. Use launch parameters for operational values.
Do not panic on control errors. An unexpected panic terminates the worker,
invalidates readiness and requires supervised recovery before forwarding.
Hardware fail-safe behavior must be verified separately.

CI denies warnings from both clippy::all and clippy::pedantic. Nursery-only
lints stay off until promoted or individually reviewed.
Workspace lints forbid unsafe and unchecked results. No inline exemptions.
Review generated ROS code separately. Use named units and thresholds,
snake_case functions, PascalCase types, small modules by responsibility,
and concise comments for invariants. Every behavioral change needs normal,
boundary and rejection tests where applicable. Use Cargo's test runner.
The parity test launches the Python oracle with synthetic fixtures. It
reports the first divergent field and includes negative controls. Review
trace changes against both the source JSON and Python before accepting.



## Mandatory dependency audit

From this workspace run `cargo deny --locked --config deny.toml check advisories licenses bans sources`
with cargo-deny 0.22.3. CI fails on vulnerabilities, yanked versions,
unapproved licenses or sources, duplicate versions, wildcard registry
dependencies and Tokio. Local path dependencies are permitted. Review
new exceptions in the common policy together with the affected lockfiles.

## Coverage

From rust/ with cargo-llvm-cov 0.9.4 and llvm-tools-preview installed:

```sh
cargo llvm-cov --locked --package catbot_description \
  --ignore-filename-regex '/(tests|benchmarks|target)/' \
  --fail-under-lines 95 --fail-under-functions 100 --fail-under-regions 90 \
  --show-missing-lines
```

CI checks production code in this crate independently. Preserve parity,
boundary and rejection cases. Review missed lines and regions before
changing behavior. Coverage does not establish hardware correctness.
