#!/usr/bin/env bash
# Fixture harness for tools/build-core.sh. Builds throwaway
# workspaces in a temp dir and exercises the core functions the
# machine wrappers rely on. No ROS, no network.
set -uo pipefail

tools_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
common_root=$(cd -- "$tools_dir/.." && pwd -P)
core=$tools_dir/build-core.sh
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT

checks=0
failures=0
check() {
    checks=$((checks + 1))
    if eval "$2"; then
        printf 'ok %d - %s\n' "$checks" "$1"
    else
        failures=$((failures + 1))
        printf 'FAIL %d - %s\n' "$checks" "$1" >&2
    fi
}

# 1. Syntax.
check 'build-core.sh parses' 'bash -n "$core"'
check 'direct execution without subcommand fails' \
    '! bash "$core" 2>/dev/null'

# Fixture workspace: git repo with two packages and a fake common.
ws=$tmp/ws
mkdir -p "$ws/src/pkg_a" "$ws/src/pkg_b" "$ws/external/catbot-common"
printf '<package><name>pkg_a</name></package>\n' >"$ws/src/pkg_a/package.xml"
printf '<package><name>pkg_b</name></package>\n' >"$ws/src/pkg_b/package.xml"
touch "$ws/src/pkg_a/keep.txt" "$ws/src/pkg_a/deleted.txt"
git -C "$ws" init -q
git -C "$ws" config user.email fixture@example.invalid
git -C "$ws" config user.name fixture
git -C "$ws" add -A
git -C "$ws" commit -qm fixture
first_sha=$(git -C "$ws" rev-parse HEAD)
git -C "$ws" rm -q src/pkg_a/deleted.txt
git -C "$ws" commit -qm 'delete file'
head_sha_fixture=$(git -C "$ws" rev-parse HEAD)

# Source the core with a Pi-like profile in a subshell per check
# group so globals do not leak between groups.
run_core() {
    BUILD_WORKSPACE=$ws BUILD_CORE_PACKAGES='pkg_a pkg_b' \
        bash -c '
            BUILD_CORE_PACKAGES=(pkg_a pkg_b)
            source "$1"
            cd -- "$BUILD_WORKSPACE"
            eval "$2"
        ' _ "$core" "$1"
}

# 2. Argument parsing: help, unknown, invalid numbers, extra hook.
out=$(run_core 'parse_args --help' 2>&1)
check '--help exits 0 with usage' '[[ $out == Usage:* ]]'
check 'unknown option fails' '! run_core "parse_args --bogus" 2>/dev/null'
check 'invalid --jobs fails (validating profile)' \
    '! run_core "parse_args --jobs 0" 2>/dev/null'
out=$(BUILD_WORKSPACE=$ws bash -c '
    BUILD_CORE_PACKAGES=(pkg_a)
    build_parse_extra_arg() {
        [[ $1 == --extra ]] || return 1
        BUILD_EXTRA_SHIFT=1
        extra_seen=1
    }
    source "$1"
    parse_args --extra --jobs 2
    printf "extra=%s jobs=%s" "${extra_seen:-0}" "$jobs"
' _ "$core")
check 'extra-arg hook consumes its flag' '[[ $out == "extra=1 jobs=2" ]]'

# 3. Lock contention.
mkdir -p "$ws"
( flock -x "$ws/.build.lock" sleep 2 ) &
lock_pid=$!
sleep 0.3
check 'second lock acquisition fails' '! run_core acquire_lock 2>/dev/null'
wait "$lock_pid" 2>/dev/null
check 'lock acquisition succeeds when free' 'run_core acquire_lock'

# 4. Targeted cleans: dangling symlink, CMake cache, deleted file.
mkdir -p "$ws/install/pkg_a/share" "$ws/build/pkg_a" \
    "$ws/install/pkg_b/share" "$ws/build/pkg_b"
ln -s /nonexistent/target "$ws/install/pkg_a/share/dead-link"
printf 'CMAKE_HOME_DIRECTORY:INTERNAL=/elsewhere/src/pkg_b\n' \
    >"$ws/build/pkg_b/CMakeCache.txt"
mkdir -p "$ws/install"
printf 'head=%s\nbuilt_at=2026-01-01T00:00:00Z\nscope=full\njobs=4\n' \
    "$first_sha" >"$ws/install/.catbot-build-stamp"
run_core "head_sha=$head_sha_fixture; load_package_map; targeted_cleans" >/dev/null
check 'dangling symlink package cleaned' \
    '[[ ! -d $ws/install/pkg_a && ! -d $ws/build/pkg_a ]]'
check 'stale CMake cache package cleaned' \
    '[[ ! -d $ws/install/pkg_b && ! -d $ws/build/pkg_b ]]'

# Deleted-file clean alone (no dangling link): pkg_a deleted.txt.
mkdir -p "$ws/install/pkg_a" "$ws/build/pkg_a"
printf 'head=%s\n' "$first_sha" >"$ws/install/.catbot-build-stamp"
run_core "head_sha=$head_sha_fixture; load_package_map; targeted_cleans" >/dev/null
check 'deleted-since-stamp package cleaned' '[[ ! -d $ws/install/pkg_a ]]'

# Full clean.
mkdir -p "$ws/build/x" "$ws/install/x"
run_core 'full_clean=1; targeted_cleans' >/dev/null
check 'full clean removes build and install' \
    '[[ ! -d $ws/build && ! -d $ws/install ]]'

# 5. Prefix-path prune keeps existing, drops missing, unsets empty.
mkdir -p "$tmp/exists"
out=$(run_core "
    AMENT_PREFIX_PATH=$tmp/exists:$tmp/missing
    CMAKE_PREFIX_PATH=$tmp/missing
    prune_missing_prefix_paths
    printf '%s|%s' \"\$AMENT_PREFIX_PATH\" \"\${CMAKE_PREFIX_PATH-unset}\"
")
check 'prefix prune drops missing entries only' \
    '[[ $out == "$tmp/exists|unset" ]]'

# 6. Stamp write/read round-trip through supervisor stamp.py,
#    plus perturbed-stamp negative control.
run_core "head_sha=$head_sha_fixture; common_sha=abc123; jobs=4; write_build_stamp"
stamp_head=$(PYTHONPATH=$common_root/src/catbot_supervisor \
    python3 -c 'import sys; from catbot_supervisor.stamp import stamp_head; print(stamp_head(sys.argv[1]))' "$ws")
check 'stamp round-trips through stamp.py' '[[ $stamp_head == $head_sha_fixture ]]'
check 'stamp records common and scope' \
    'grep -qx "common=abc123" "$ws/install/.catbot-build-stamp" && grep -qx "scope=full" "$ws/install/.catbot-build-stamp"'
sed -i 's/^head=.*/head=0000000000000000000000000000000000000000/' \
    "$ws/install/.catbot-build-stamp"
stamp_head=$(PYTHONPATH=$common_root/src/catbot_supervisor \
    python3 -c 'import sys; from catbot_supervisor.stamp import stamp_head; print(stamp_head(sys.argv[1]))' "$ws")
check 'perturbed stamp head is detectable (negative control)' \
    '[[ $stamp_head != $head_sha_fixture ]]'
run_core "head_sha=$head_sha_fixture; packages=pkg_a; write_build_stamp"
check 'partial build skips stamp (Pi profile)' \
    'grep -qx "head=0000000000000000000000000000000000000000" "$ws/install/.catbot-build-stamp"'

# 7. prepare-runtime subcommand: deletes trees, scrubs env JSON.
runtime=$tmp/runtime
mkdir -p "$runtime/build/x" "$runtime/install/x"
json=$(AMENT_PREFIX_PATH=/old PYTHONPATH=/old KEEP_ME=yes \
    bash "$core" prepare-runtime "$runtime")
check 'prepare-runtime deletes build/install' \
    '[[ ! -d $runtime/build && ! -d $runtime/install ]]'
check 'prepare-runtime scrubs overlay env, keeps the rest' \
    'python3 -c "import json,sys; e=json.loads(sys.argv[1]); assert \"AMENT_PREFIX_PATH\" not in e and \"PYTHONPATH\" not in e and e[\"KEEP_ME\"]==\"yes\"" "$json"'

# 8. Fresh-clone bootstrap failure message: wrapper snippet with a
#    submodule that cannot check out must name the fix.
fresh=$tmp/fresh
mkdir -p "$fresh"
git -C "$fresh" init -q
cat >"$fresh/build.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
workspace=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
core=$workspace/external/catbot-common/tools/build-core.sh
if [[ ! -r $core ]]; then
    git -C "$workspace" submodule update --init external/catbot-common ||
        { printf 'Error: could not check out external/catbot-common at its pinned commit. Check network access, then run: git submodule update --init external/catbot-common\n' >&2; exit 1; }
fi
EOF
chmod +x "$fresh/build.sh"
out=$(bash "$fresh/build.sh" 2>&1) && rc=0 || rc=$?
check 'bootstrap failure exits nonzero' '[[ $rc -ne 0 ]]'
check 'bootstrap failure names the fix' \
    '[[ $out == *"git submodule update --init external/catbot-common"* ]]'

printf '%d checks, %d failures\n' "$checks" "$failures"
(( failures == 0 ))
