#!/usr/bin/env bash
# Shared workspace build core for the Pi (Catbot) and Orin
# (catbot-orin) build wrappers. Owned by catbot-common: both
# machines execute this, so it is agreement surface. Machine
# wrappers keep only their profile (below) and hooks; build-mode
# defaults stay in each machine's colcon_defaults.yaml.
#
# This file is SOURCED by a wrapper, not executed, except for the
# `prepare-runtime` subcommand used by Catbot's cli/ros-build.js.
# It must not import ROS packages.
#
# Profile contract: the wrapper sets these BEFORE sourcing.
#   BUILD_WORKSPACE        absolute workspace root (required)
#   BUILD_CORE_PACKAGES    bash array of packages verified after
#                          a full build (required)
#   BUILD_USAGE            usage text printed for -h/--help
# Optional profile variables (defaults preserve Pi behavior):
#   BUILD_DEFAULT_JOBS=4   BUILD_DEFAULT_MIN_FREE_GB=5
#   BUILD_VALIDATE_NUMBERS=1     validate --jobs/--min-free-gb
#   BUILD_VENV_FIRST=1           venv guard before root guard
#   BUILD_REQUIRE_FLOCK_PGREP=1  preflight flock/pgrep presence
#   BUILD_DISK_VALIDATE=1        fail if free space undeterminable
#   BUILD_PULL_FF_ALWAYS=1       git pull --ff-only even with REF
#   BUILD_SUBMODULE_RECURSIVE=0  update all submodules recursively
#   BUILD_PACKAGE_ROOTS=(src)    roots scanned for package.xml;
#                                first root wins name mapping for
#                                deleted-file cleans
#   BUILD_PACKAGE_NAME_FROM_XML=1  else package dir basename
#   BUILD_DEDUPE_CLEANS=1        clean each package at most once
#   BUILD_JOBS_ALWAYS_PASS=0     always pass --parallel-workers
#   BUILD_VERIFY_MODE=prefix     prefix|list (ros2 pkg prefix
#                                exact-path vs ros2 pkg list)
#   BUILD_STAMP_PARTIAL=skip     skip|write stamp on --packages
#   BUILD_LOG_PRUNE=0            keep newest 10 build logs
#   BUILD_PYTHON=/usr/bin/python3
#   BUILD_ROOT_FAIL_MSG / BUILD_VENV_FAIL_MSG /
#   BUILD_SETUPTOOLS_FAIL_MSG    guard messages
#   BUILD_FINAL_NOTE             printed after a verified build
# Hooks the wrapper may define before sourcing:
#   build_running_guard    refuse/warn while live processes run;
#                          reads $allow_running
#   build_parse_extra_arg  called with remaining args for an
#                          unrecognized option; return 0 and set
#                          BUILD_EXTRA_SHIFT to args consumed,
#                          return 1 to reject as unknown
#   build_post_verify      extra step after verify, before stamp
#   build_building_note    prints the "Building ..." line;
#                          $head_sha and $common_sha are set
#
# Fresh-clone bootstrap: the wrapper must work before
# external/catbot-common is initialized. If this file is missing,
# the wrapper runs `git submodule update --init
# external/catbot-common` first (offline no-op at the pin) and
# fails with a clear message if that cannot check out the pin.

ros_setup=${BUILD_ROS_SETUP:-/opt/ros/humble/setup.bash}
stamp_rel=install/.catbot-build-stamp
workspace=${BUILD_WORKSPACE:-}

pull=0
pull_ref=''
packages=''
jobs=${BUILD_DEFAULT_JOBS:-4}
full_clean=0
allow_running=0
min_free_gb=${BUILD_DEFAULT_MIN_FREE_GB:-5}
head_sha=''
common_sha=''

declare -A pkg_src=()
declare -A pkg_name_by_dir=()
declare -A cleaned_packages=()

usage() {
    printf '%s\n' "${BUILD_USAGE:-Usage: build.sh [options]}"
}

fail() {
    printf 'Error: %s\n' "$*" >&2
    exit 1
}

note() {
    printf '==> %s\n' "$*"
}

is_positive_integer() {
    [[ $1 =~ ^[1-9][0-9]*$ ]]
}

parse_args() {
    while (( $# )); do
        case "$1" in
            --pull)
                pull=1
                if (( $# >= 2 )) && [[ $2 != --* ]]; then
                    pull_ref=$2
                    shift 2
                else
                    shift
                fi
                ;;
            --packages)
                (( $# >= 2 )) || fail '--packages requires a value'
                packages=$2
                shift 2
                ;;
            --jobs)
                (( $# >= 2 )) || fail '--jobs requires a value'
                jobs=$2
                shift 2
                ;;
            --full-clean)
                full_clean=1
                shift
                ;;
            --allow-running)
                allow_running=1
                shift
                ;;
            --min-free-gb)
                (( $# >= 2 )) || fail '--min-free-gb requires a value'
                min_free_gb=$2
                shift 2
                ;;
            -h|--help)
                usage
                exit 0
                ;;
            *)
                if declare -F build_parse_extra_arg >/dev/null &&
                    BUILD_EXTRA_SHIFT=0 build_parse_extra_arg "$@"; then
                    shift "${BUILD_EXTRA_SHIFT:-1}"
                else
                    fail "Unknown option: $1"
                fi
                ;;
        esac
    done

    if (( ${BUILD_VALIDATE_NUMBERS:-1} )); then
        is_positive_integer "$jobs" || fail "--jobs must be a positive integer, got: $jobs"
        is_positive_integer "$min_free_gb" || fail "--min-free-gb must be a positive integer, got: $min_free_gb"
    fi
}

check_environment() {
    local venv_msg=${BUILD_VENV_FAIL_MSG:-"A Python venv is active (${VIRTUAL_ENV:-}). Deactivate it: ROS Humble must build with the system Python, not a project venv."}
    local root_msg=${BUILD_ROOT_FAIL_MSG:-'Run as the normal workspace user, not root: root-owned build/install trees cannot be written by the robot account.'}
    if (( ${BUILD_VENV_FIRST:-1} )); then
        [[ -z ${VIRTUAL_ENV:-} ]] || fail "$venv_msg"
        (( EUID != 0 )) || fail "$root_msg"
    else
        (( EUID != 0 )) || fail "$root_msg"
        [[ -z ${VIRTUAL_ENV:-} ]] || fail "$venv_msg"
    fi
    [[ -r $ros_setup ]] || fail "ROS Humble is not installed ($ros_setup missing)."
    command -v colcon >/dev/null || fail 'colcon is missing (python3-colcon-common-extensions).'
    if (( ${BUILD_REQUIRE_FLOCK_PGREP:-1} )); then
        command -v flock >/dev/null || fail 'flock is missing (util-linux).'
        command -v pgrep >/dev/null || fail 'pgrep is missing (procps).'
    fi

    # Symlink installs run setup.py develop for ament_python
    # packages, and colcon undoes a previous develop install on
    # rebuilds. setuptools 80+ removed the legacy develop options
    # that path needs; the wrapper's message names its machine's
    # remedy (Pi: apt setuptools, no pin; Orin: pin 68.1.2).
    "${BUILD_PYTHON:-/usr/bin/python3}" - <<'PYEOF' || fail "${BUILD_SETUPTOOLS_FAIL_MSG:-The system Python setuptools lacks the legacy develop --uninstall/--editable options (setuptools 80+).}"
from setuptools import __version__
from setuptools.command.develop import develop

options = {name.rstrip("=") for name, _, _ in develop.user_options}
assert {"uninstall", "editable"} <= options, __version__
PYEOF
}

acquire_lock() {
    # Released automatically when this process exits for any reason.
    exec 9>"$workspace/.build.lock"
    flock -n 9 || fail 'Another build is already running in this workspace.'
}

check_disk_space() {
    local free_kb
    free_kb=$(df -Pk -- "$workspace" | awk 'NR==2 {print $4}')
    if (( ${BUILD_DISK_VALIDATE:-1} )); then
        is_positive_integer "$free_kb" || fail "Could not determine free disk space for $workspace."
    fi
    (( free_kb >= min_free_gb * 1024 * 1024 )) || fail "Only $(( free_kb / 1024 / 1024 )) GiB free in $workspace; builds need at least ${min_free_gb} GiB. Check recordings and old build trees."
}

update_sources() {
    if (( pull )); then
        note "${BUILD_PULL_NOTE:-Fetching and fast-forwarding sources...}"
        git fetch --prune origin
        if [[ -n $pull_ref ]]; then
            if (( ${BUILD_PULL_FF_ALWAYS:-1} )); then
                if git show-ref --verify --quiet "refs/heads/$pull_ref"; then
                    git checkout -- "$pull_ref"
                elif git show-ref --verify --quiet "refs/remotes/origin/$pull_ref"; then
                    git checkout -B "$pull_ref" "origin/$pull_ref"
                else
                    fail "--pull REF must name a local or origin branch, got: $pull_ref"
                fi
            else
                git checkout -- "$pull_ref" 2>/dev/null ||
                    git checkout -B "$pull_ref" "origin/$pull_ref"
            fi
        fi
        if (( ${BUILD_PULL_FF_ALWAYS:-1} )) || [[ -z $pull_ref ]]; then
            git pull --ff-only
        fi
    fi

    # Shared packages are symlinks into the pinned catbot-common
    # submodule; make sure the pin is checked out before building.
    # No-op (and no network) when it already is. The Orin profile
    # updates every submodule recursively to its recorded gitlink.
    if (( ${BUILD_SUBMODULE_RECURSIVE:-0} )); then
        git submodule update --init --recursive
    else
        git submodule update --init external/catbot-common ||
            fail 'Could not check out external/catbot-common at its pinned commit.'
    fi

    head_sha=$(git rev-parse HEAD)
    common_sha=$(git -C external/catbot-common rev-parse HEAD 2>/dev/null || true)
    if declare -F build_building_note >/dev/null; then
        build_building_note
    else
        note "Building $workspace at $head_sha"
    fi
}

load_package_map() {
    local manifest pkg_dir pkg_name root
    local -a roots=("${BUILD_PACKAGE_ROOTS[@]:-src}")
    pkg_src=()
    pkg_name_by_dir=()

    while IFS= read -r manifest; do
        pkg_dir=$(dirname -- "$manifest")
        if (( ${BUILD_PACKAGE_NAME_FROM_XML:-1} )); then
            pkg_name=$(sed -n 's:.*<name>[[:space:]]*\([^<]*\)[[:space:]]*</name>.*:\1:p' "$manifest" | head -n 1)
            [[ -n $pkg_name ]] || pkg_name=$(basename -- "$pkg_dir")
        else
            pkg_name=$(basename -- "$pkg_dir")
        fi
        pkg_src[$pkg_name]=$pkg_dir
        pkg_name_by_dir[$pkg_dir]=$pkg_name
    done < <(find "${roots[@]}" -name package.xml -not -path '*/.*' 2>/dev/null | sort)
}

clean_package() {
    local pkg=$1
    local reason=$2

    if (( ${BUILD_DEDUPE_CLEANS:-1} )); then
        [[ -z ${cleaned_packages[$pkg]:-} ]] || return 0
        cleaned_packages[$pkg]=1
    fi

    if [[ -d build/$pkg || -d install/$pkg ]]; then
        note "Cleaning stale build/install for $pkg ($reason)"
        rm -rf -- "build/$pkg" "install/$pkg"
    fi
}

targeted_cleans() {
    local link rel owner cache pkg expected cached stamp last_sha deleted pkg_dir dir
    local -a roots=("${BUILD_PACKAGE_ROOTS[@]:-src}")

    if (( full_clean )); then
        note 'Full clean: removing build/ and install/'
        rm -rf -- build install
        return 0
    fi

    # 1. Dangling symlinks in install/: a deleted source file can
    #    leave a dead symlink-install link behind. Clean only the
    #    owning package.
    if [[ -d install ]]; then
        while IFS= read -r -d '' link; do
            rel=${link#install/}
            owner=${rel%%/*}
            [[ -d install/$owner ]] || continue
            clean_package "$owner" 'dangling install symlink'
        done < <(find install -xtype l -print0 2>/dev/null)
    fi

    # 2. CMake cache pointing at a different source path: a moved
    #    checkout or a build through another base path poisons
    #    later builds.
    for cache in build/*/CMakeCache.txt; do
        [[ -f $cache ]] || continue
        pkg=$(basename -- "$(dirname -- "$cache")")
        expected=${pkg_src[$pkg]:-}
        [[ -n $expected ]] || continue
        cached=$(grep -m1 '^CMAKE_HOME_DIRECTORY:INTERNAL=' "$cache" | cut -d= -f2- || true)
        if [[ -n $cached && $cached != "$workspace/$expected" ]]; then
            clean_package "$pkg" "CMake cache source path is $cached"
        fi
    done

    # 3. Files deleted since the last successful build, even if no
    #    symlink dangled. The stamp records that build's HEAD.
    stamp=$workspace/$stamp_rel
    if [[ -r $stamp ]]; then
        last_sha=$(awk -F= '$1=="head" {print $2}' "$stamp")
        if [[ -n $last_sha && $last_sha != "$head_sha" ]] &&
            git cat-file -e "$last_sha^{commit}" 2>/dev/null; then
            while IFS= read -r deleted; do
                if (( ${BUILD_PACKAGE_NAME_FROM_XML:-1} )); then
                    [[ $deleted == src/*/* ]] || continue
                    rel=${deleted#src/}
                    pkg_dir=src/${rel%%/*}
                    pkg=${pkg_name_by_dir[$pkg_dir]:-$(basename -- "$pkg_dir")}
                    clean_package "$pkg" 'files deleted since last build'
                else
                    dir=$(dirname -- "$deleted")
                    while [[ $dir != '.' && $dir != '/' ]]; do
                        if [[ -f $dir/package.xml ]]; then
                            clean_package "$(basename -- "$dir")" 'files deleted since last build'
                            break
                        fi
                        dir=$(dirname -- "$dir")
                    done
                fi
            done < <(git diff --name-only --diff-filter=D "$last_sha" "$head_sha" -- "${roots[@]}" 2>/dev/null)
        fi
    fi
}

# The cleans above delete install/<pkg> dirs, but a shell that had
# this workspace sourced still lists them in the prefix-path
# variables it handed us, and colcon warns once per missing entry
# at startup. Drop entries that no longer exist; existing entries
# keep their order, so selective builds can still resolve
# already-installed sibling packages.
prune_missing_prefix_paths() {
    local var entry joined
    local -a kept=()
    for var in AMENT_PREFIX_PATH CMAKE_PREFIX_PATH COLCON_PREFIX_PATH; do
        [[ -n ${!var:-} ]] || continue
        kept=()
        while IFS= read -r entry; do
            if [[ -n $entry && -d $entry ]]; then
                kept+=("$entry")
            fi
        done <<< "${!var//:/$'\n'}"
        joined=$(IFS=:; echo "${kept[*]:-}")
        if [[ -n $joined ]]; then
            export "$var=$joined"
        else
            unset "$var"
        fi
    done
}

build_workspace() {
    local log_dir build_log pyver started build_rc failed
    local -a colcon_args=(build)

    log_dir=$workspace/log/catbot-build
    mkdir -p -- "$log_dir"
    build_log=$log_dir/build-$(date +%Y%m%d-%H%M%S).log
    note "Building (log: $build_log)"

    # ROS setup.bash references unset variables, fatal under set -u.
    set +u
    # shellcheck disable=SC1090
    source "$ros_setup"
    set -u
    prune_missing_prefix_paths

    pyver=$("${BUILD_PYTHON:-/usr/bin/python3}" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
    [[ $pyver == 3.10 ]] || note "WARNING: building with Python $pyver, not the ROS Humble 3.10 ABI."

    # Build mode comes from colcon_defaults.yaml. The Pi profile
    # keeps the default build flag-free; the Orin profile always
    # passes its worker cap. Only explicit operator choices and
    # the profile's worker rule are passed through.
    if (( ${BUILD_JOBS_ALWAYS_PASS:-0} )) || (( jobs != ${BUILD_DEFAULT_JOBS:-4} )); then
        colcon_args+=(--parallel-workers "$jobs")
    fi
    if [[ -n $packages ]]; then
        # shellcheck disable=SC2206 # intentional word splitting
        colcon_args+=(--packages-select $packages)
    fi

    started=$SECONDS
    set +e
    colcon "${colcon_args[@]}" 2>&1 | tee "$build_log"
    build_rc=${PIPESTATUS[0]}
    set -e

    if (( build_rc != 0 )); then
        failed=$(grep -oE 'Failed   <<< [^ ]+' "$build_log" | awk '{print $3}' | paste -sd' ' - || true)
        fail "colcon build failed (exit $build_rc)${failed:+ — failed package(s): $failed}. Full log: $build_log. The build stamp was not updated; fix and re-run (completed packages are skipped)."
    fi

    note "Build finished in $(( SECONDS - started ))s."
}

verify_install() {
    local dangling verify_out verify_rc required
    local -a verify_packages=()

    [[ -r install/setup.bash ]] || fail 'install/setup.bash missing after build.'

    if [[ ${BUILD_VERIFY_MODE:-prefix} == prefix ]]; then
        dangling=$(find install -xtype l -print 2>/dev/null | awk 'NR <= 20')
        [[ -z $dangling ]] || fail "Dangling symlinks remain in install/ after build:
$dangling"

        if [[ -n $packages ]]; then
            # shellcheck disable=SC2206 # intentional splitting
            verify_packages=($packages)
        else
            verify_packages=("${BUILD_CORE_PACKAGES[@]}")
        fi

        verify_rc=0
        verify_out=$(
            set +u
            # shellcheck disable=SC1090
            source "$ros_setup"
            # shellcheck disable=SC1091
            source "$workspace/install/setup.bash"
            set -u
            for pkg in "${verify_packages[@]}"; do
                prefix=$(ros2 pkg prefix "$pkg" 2>/dev/null) || {
                    printf '%s: ros2 pkg prefix failed\n' "$pkg"
                    exit 1
                }
                if [[ $prefix != "$workspace/install/$pkg" ]]; then
                    printf '%s: resolved to %s, expected %s\n' "$pkg" "$prefix" "$workspace/install/$pkg"
                    exit 1
                fi
                printf '%s: %s\n' "$pkg" "$prefix"
            done
        ) || verify_rc=$?
        printf '%s\n' "$verify_out"
        (( verify_rc == 0 )) || fail 'Post-build package verification failed; the build stamp was not updated.'
    else
        verify_out=$(
            set +u
            # shellcheck disable=SC1090
            source "$ros_setup"
            # shellcheck disable=SC1091
            source "$workspace/install/setup.bash"
            ros2 pkg list 2>/dev/null
        )
        for required in "${BUILD_CORE_PACKAGES[@]}"; do
            grep -qx "$required" <<<"$verify_out" ||
                fail "Package $required does not resolve from the new install tree."
        done
        if [[ -d install ]] && find install -xtype l -print -quit 2>/dev/null | grep -q .; then
            fail 'Dangling symlinks remain in install/ after the build; re-run (the targeted clean will remove the owning packages) or use --full-clean.'
        fi
        note 'Install tree verified: core packages resolve, no dangling symlinks.'
    fi
}

write_build_stamp() {
    local stamp tmp_stamp scope

    # A partial build must not claim the whole workspace is
    # current; the Pi profile skips the stamp, the Orin profile
    # records the package list as the scope.
    if [[ -n $packages && ${BUILD_STAMP_PARTIAL:-skip} == skip ]]; then
        return 0
    fi
    scope=${packages:-full}

    stamp=$workspace/$stamp_rel
    tmp_stamp=$stamp.tmp.$$
    mkdir -p -- "$(dirname -- "$stamp")"
    {
        printf 'head=%s\n' "$head_sha"
        printf 'common=%s\n' "$common_sha"
        printf 'built_at=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        printf 'scope=%s\n' "$scope"
        printf 'jobs=%s\n' "$jobs"
    } >"$tmp_stamp"
    mv -f -- "$tmp_stamp" "$stamp"
}

prune_build_logs() {
    (( ${BUILD_LOG_PRUNE:-0} )) || return 0
    # shellcheck disable=SC2012 # script-generated timestamps
    ls -1t "$workspace/log/catbot-build"/build-*.log 2>/dev/null |
        tail -n +11 | xargs -r rm -f --
}

build_main() {
    set -euo pipefail
    [[ -n $workspace ]] || fail 'BUILD_WORKSPACE must be set by the wrapper.'

    parse_args "$@"
    cd -- "$workspace"

    check_environment
    acquire_lock
    if declare -F build_running_guard >/dev/null; then
        build_running_guard
    fi
    check_disk_space
    update_sources
    load_package_map
    targeted_cleans
    build_workspace
    verify_install
    if declare -F build_post_verify >/dev/null; then
        build_post_verify
    fi
    write_build_stamp
    prune_build_logs

    if [[ ${BUILD_FINAL_NOTE:-} != none ]]; then
        note "${BUILD_FINAL_NOTE:-Build verified. Source the workspace with: source install/setup.bash}"
    fi
}

# Executed directly only for the cli/ros-build.js helper:
#   build-core.sh prepare-runtime RUNTIME_DIR
# Deletes the runtime build/install trees (old ament output can
# collide with new symlink installs) and prints the environment
# scrubbed of inherited ROS overlay variables as JSON.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    case ${1:-} in
        prepare-runtime)
            [[ -n ${2:-} ]] || { printf 'Error: prepare-runtime requires a runtime directory\n' >&2; exit 1; }
            rm -rf -- "$2/build" "$2/install"
            python3 - <<'PYEOF'
import json
import os

scrubbed = {
    name: value
    for name, value in os.environ.items()
    if name
    not in {
        "AMENT_PREFIX_PATH",
        "CMAKE_PREFIX_PATH",
        "COLCON_PREFIX_PATH",
        "PYTHONPATH",
        "LD_LIBRARY_PATH",
    }
}
print(json.dumps(scrubbed))
PYEOF
            ;;
        *)
            printf 'Error: build-core.sh is sourced by a machine wrapper; direct use is prepare-runtime only.\n' >&2
            exit 1
            ;;
    esac
fi
