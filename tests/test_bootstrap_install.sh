#!/usr/bin/env bash
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
work_dir=$(mktemp -d "${TMPDIR:-/tmp}/docking-universal-bootstrap.XXXXXX")
trap 'rm -rf "$work_dir"' EXIT HUP INT TERM
mock_bin="$work_dir/bin"
state_file="$work_dir/environments"
log_file="$work_dir/conda.log"
mock_scientific_prefix="$work_dir/mock-scientific-prefix"
mock_gui_prefix="$work_dir/mock-gui-prefix"
mock_pymol_prefix="$work_dir/mock-pymol-prefix"
mkdir -p "$mock_bin"
mkdir -p "$work_dir/desktop"
export DOCKING_UNIVERSAL_DESKTOP_DIR="$work_dir/desktop"
# The Mac branch is simulated on Linux in CI; sips is a macOS system utility.
if ! command -v sips >/dev/null 2>&1; then
  cat > "$mock_bin/sips" <<'EOF'
#!/usr/bin/env bash
set -eu
cp "$4" "$6"
EOF
  chmod +x "$mock_bin/sips"
fi
mkdir -p "$mock_scientific_prefix/share/docking-universal/p2rank-2.5.1"
mkdir -p "$mock_scientific_prefix/share/docking-universal/p2rank-2.6-alpha"
: > "$mock_scientific_prefix/share/docking-universal/p2rank-2.6-alpha/prank"
chmod +x "$mock_scientific_prefix/share/docking-universal/p2rank-2.6-alpha/prank"
mkdir -p "$mock_scientific_prefix/bin" "$mock_scientific_prefix/libexec/docking-universal"
mkdir -p "$mock_gui_prefix/bin" "$mock_pymol_prefix/bin"
: > "$mock_scientific_prefix/share/docking-universal/p2rank-2.5.1/prank"
: > "$mock_scientific_prefix/bin/python"
: > "$mock_scientific_prefix/libexec/docking-universal/docking-universal-desktop.py"
: > "$mock_gui_prefix/bin/python"
: > "$mock_pymol_prefix/bin/pymol"
chmod +x "$mock_scientific_prefix/share/docking-universal/p2rank-2.5.1/prank" \
  "$mock_scientific_prefix/bin/python" "$mock_gui_prefix/bin/python" "$mock_pymol_prefix/bin/pymol"
export BOOTSTRAP_TEST_SCIENTIFIC_PREFIX="$mock_scientific_prefix"
export BOOTSTRAP_TEST_GUI_PREFIX="$mock_gui_prefix"
export BOOTSTRAP_TEST_PYMOL_PREFIX="$mock_pymol_prefix"

fail() {
  printf 'FAIL: %s\n' "$1" >&2
  exit 1
}

cat > "$mock_bin/conda" <<'EOF'
#!/usr/bin/env bash
set -eu
printf '%s\n' "$*" >> "$BOOTSTRAP_TEST_LOG"

case "${1:-} ${2:-}" in
  "env list")
    printf '# conda environments:\n'
    if [ -f "$BOOTSTRAP_TEST_STATE" ]; then
      while IFS= read -r environment_name; do
        [ -n "$environment_name" ] || continue
        printf '%s /mock/envs/%s\n' "$environment_name" "$environment_name"
      done < "$BOOTSTRAP_TEST_STATE"
    fi
    ;;
  "env create")
    case "$*" in
      *environments/gui-next.yml*) environment_name=docking-universal-gui-next ;;
      *environments/pymol-next.yml*) environment_name=docking-universal-pymol-next ;;
      *environments/qvinaw.yml*) environment_name=docking-universal-qvinaw ;;
      *environments/vina.yml*) environment_name=docking-universal-vina ;;
      *environment.yml*) environment_name=docking-universal ;;
      *) exit 2 ;;
    esac
    if [ "$environment_name" = "docking-universal-qvinaw" ] && [ -n "${BOOTSTRAP_TEST_FAIL_ONCE:-}" ] && [ ! -e "$BOOTSTRAP_TEST_FAIL_ONCE" ]; then
      : > "$BOOTSTRAP_TEST_FAIL_ONCE"
      printf 'CondaHTTPError: transient mock download failure\n' >&2
      exit 1
    fi
    if [ "$environment_name" = "docking-universal-qvinaw" ] && [ "${BOOTSTRAP_TEST_ALWAYS_FAIL:-0}" = "1" ]; then
      printf 'CondaHTTPError: persistent mock download failure\n' >&2
      exit 1
    fi
    printf '%s\n' "$environment_name" >> "$BOOTSTRAP_TEST_STATE"
    ;;
  "env update")
    ;;
  "run --no-capture-output")
    ;;
  "run -n")
    if [ "${4:-}" = "printenv" ] && [ "${5:-}" = "CONDA_PREFIX" ]; then
      case "${3:-}" in
        docking-universal-gui-next) printf '%s\n' "$BOOTSTRAP_TEST_GUI_PREFIX" ;;
        docking-universal-pymol-next) printf '%s\n' "$BOOTSTRAP_TEST_PYMOL_PREFIX" ;;
        docking-universal) printf '%s\n' "$BOOTSTRAP_TEST_SCIENTIFIC_PREFIX" ;;
        *) printf 'Unexpected environment prefix request: %s\n' "$*" >&2; exit 2 ;;
      esac
    else
      printf 'Unexpected fake Conda run invocation: %s\n' "$*" >&2
      exit 2
    fi
    ;;
  *)
    printf 'Unexpected fake Conda invocation: %s\n' "$*" >&2
    exit 2
    ;;
esac
EOF
chmod +x "$mock_bin/conda"

bootstrap_output=$(env PATH="$mock_bin:$PATH" \
  BOOTSTRAP_TEST_STATE="$state_file" BOOTSTRAP_TEST_LOG="$log_file" \
  DOCKING_UNIVERSAL_CONDA=conda "$project_dir/install.sh") || fail "fresh bootstrap installation"

grep -q "env create -f $project_dir/environment.yml" "$log_file" || fail "main environment creation"
grep -q "env create -f $project_dir/environments/vina.yml" "$log_file" || fail "Vina environment creation"
grep -q "env create -f $project_dir/environments/qvinaw.yml" "$log_file" || fail "QuickVina-W environment creation"
grep -q "env create -f $project_dir/environments/gui-next.yml" "$log_file" || fail "PyQt6 GUI environment creation"
grep -q "env create -f $project_dir/environments/pymol-next.yml" "$log_file" || fail "PyMOL companion environment creation"
grep -q "run --no-capture-output -n docking-universal make -C $project_dir install-conda" "$log_file" || fail "command installation"
grep -q "run --no-capture-output -n docking-universal docking-universal check-install --full" "$log_file" || fail "full installation check"
case "$bootstrap_output" in
  *"Docking Universal installation completed successfully."*"docking-universal run"*"docking-universal prepare-ligand --help"*"conda activate docking-universal"*) ;;
  *) fail "completion guidance" ;;
esac
[ -x "$mock_bin/docking-universal" ] || fail "user-facing launcher installation"

: > "$log_file"
env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" DOCKING_UNIVERSAL_CONDA=conda \
  "$mock_bin/docking-universal" prepare-ligand --help >/dev/null || fail "all-command launcher"
grep -q 'run --no-capture-output -n docking-universal docking-universal prepare-ligand --help' "$log_file" || fail "all-command environment routing"

: > "$log_file"
env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" DOCKING_UNIVERSAL_CONDA=conda \
  "$mock_bin/docking-universal" desktop --help >/dev/null || fail "desktop environment launcher"
grep -q "run --no-capture-output -n docking-universal-gui-next $mock_gui_prefix/bin/python $mock_scientific_prefix/libexec/docking-universal/docking-universal-desktop.py --pymol $mock_pymol_prefix/bin/pymol --host-python $mock_scientific_prefix/bin/python --help" "$log_file" \
  || fail "desktop did not route GUI, PyMOL, and scientific runtimes separately"

# An explicitly registered embedded runtime must not be wrapped in the old
# GUI Conda environment or silently select the companion backend.
custom_python="$work_dir/embedded python"
cat > "$custom_python" <<'EOF'
#!/usr/bin/env bash
printf 'CUSTOM %s\n' "$*" >> "$BOOTSTRAP_TEST_LOG"
printf 'GPU_CONFIG %s\n' "${DOCKING_UNIVERSAL_ADGPU_CONFIG:-}" >> "$BOOTSTRAP_TEST_LOG"
EOF
chmod +x "$custom_python"
mkdir -p "$mock_scientific_prefix/share/docking-universal"
printf '%s\n' "$custom_python" > "$mock_scientific_prefix/share/docking-universal/desktop-python"
: > "$log_file"
env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" DOCKING_UNIVERSAL_CONDA=conda \
  "$mock_bin/docking-universal" desktop --help >/dev/null || fail "registered embedded launcher"
grep -q "CUSTOM .*--viewer-backend embedded .*--host-python .*--help" "$log_file" \
  || fail "registered runtime did not default to embedded viewer"
if grep -q 'run --no-capture-output' "$log_file"; then fail "registered runtime was wrapped in another environment"; fi

# The Qt6 interpreter must receive the scientific prefix's descriptor, while an
# explicit override (even an absent file) must remain authoritative.
mkdir -p "$mock_scientific_prefix/share/docking-universal/adgpu"
: > "$mock_scientific_prefix/share/docking-universal/adgpu/runtime.json"
: > "$log_file"
env -u DOCKING_UNIVERSAL_ADGPU_CONFIG PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" DOCKING_UNIVERSAL_CONDA=conda \
  "$mock_bin/docking-universal" desktop --help >/dev/null || fail "prefix GPU descriptor routing"
grep -q "GPU_CONFIG $mock_scientific_prefix/share/docking-universal/adgpu/runtime.json" "$log_file" \
  || fail "GUI did not receive this installation's GPU descriptor"
: > "$log_file"
env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" DOCKING_UNIVERSAL_CONDA=conda \
  DOCKING_UNIVERSAL_ADGPU_CONFIG="$work_dir/explicit-absent.json" \
  "$mock_bin/docking-universal" desktop --help >/dev/null || fail "explicit GPU descriptor routing"
grep -q "GPU_CONFIG $work_dir/explicit-absent.json" "$log_file" || fail "explicit GPU override was replaced"
rm "$mock_scientific_prefix/share/docking-universal/desktop-python"

: > "$log_file"
background_out="$work_dir/background-validation"
background_output=$(env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" DOCKING_UNIVERSAL_CONDA=conda \
  "$mock_bin/docking-universal" validate quick --out "$background_out" --background) \
  || fail "background validation launcher"
attempt=0
while ! grep -q "docking-universal validate quick --out $background_out" "$log_file" && [ "$attempt" -lt 20 ]; do
  sleep 0.05
  attempt=$((attempt + 1))
done
grep -q "run --no-capture-output -n docking-universal docking-universal validate quick --out $background_out" "$log_file" \
  || fail "background validation environment routing"
case "$background_output" in
  *"Validation started in the background."*"Level: quick"*"Output: $background_out"*) ;;
  *) fail "background validation guidance" ;;
esac
[ -s "$background_out/pid" ] || fail "background validation PID"
[ -f "$background_out/status.json" ] || fail "background validation status"
[ -f "$background_out/run.log" ] || fail "background validation log"

: > "$log_file"
env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" DOCKING_UNIVERSAL_CONDA=conda \
  "$project_dir/install.sh" >/dev/null || fail "repeat bootstrap installation"

grep -q "env update -f $project_dir/environment.yml" "$log_file" || fail "main environment update"
grep -q "env update -f $project_dir/environments/vina.yml" "$log_file" || fail "Vina environment update"
grep -q "env update -f $project_dir/environments/qvinaw.yml" "$log_file" || fail "QuickVina-W environment update"
grep -q "env update -f $project_dir/environments/gui-next.yml" "$log_file" || fail "PyQt6 GUI environment update"
grep -q "env update -f $project_dir/environments/pymol-next.yml" "$log_file" || fail "PyMOL companion environment update"
if grep -q -- '--prune' "$log_file"; then
  fail "automatic update pruned user-added packages"
fi
if grep -q 'env create' "$log_file"; then
  fail "existing environment was recreated"
fi

retry_state="$work_dir/retry-environments"
retry_log="$work_dir/retry-conda.log"
retry_marker="$work_dir/transient-failure-used"
env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$retry_state" \
  BOOTSTRAP_TEST_LOG="$retry_log" BOOTSTRAP_TEST_FAIL_ONCE="$retry_marker" \
  DOCKING_UNIVERSAL_INSTALL_RETRY_DELAY=0 \
  DOCKING_UNIVERSAL_CONDA=conda "$project_dir/install.sh" >/dev/null \
  || fail "installer did not recover from one transient Conda failure"
[ "$(grep -c "env create -f $project_dir/environments/qvinaw.yml" "$retry_log")" -eq 2 ] \
  || fail "QuickVina-W environment creation was not retried exactly once"

failure_state="$work_dir/failure-environments"
failure_log="$work_dir/failure-conda.log"
failure_output=""
if failure_output=$(env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$failure_state" \
  BOOTSTRAP_TEST_LOG="$failure_log" BOOTSTRAP_TEST_ALWAYS_FAIL=1 \
  DOCKING_UNIVERSAL_INSTALL_RETRIES=2 DOCKING_UNIVERSAL_INSTALL_RETRY_DELAY=0 \
  DOCKING_UNIVERSAL_CONDA=conda "$project_dir/install.sh" 2>&1); then
  fail "installer accepted exhausted Conda retries"
fi
case "$failure_output" in
  *"failed after 2 attempts"*"Installation is resumable"*"run ./install.sh again"*) ;;
  *) fail "exhausted retry guidance was incomplete" ;;
esac

missing_conda_output=""
if missing_conda_output=$(env PATH="$mock_bin:/usr/bin:/bin" DOCKING_UNIVERSAL_CONDA=missing-conda \
  "$project_dir/install.sh" 2>&1); then
  fail "missing Conda was accepted"
fi
case "$missing_conda_output" in
  *"Conda was not found"*"https://github.com/conda-forge/miniforge"*"./install.sh"*) ;;
  *) fail "missing Conda installation guidance" ;;
esac

: > "$log_file"
env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" DOCKING_UNIVERSAL_CONDA=conda \
  "$project_dir/start.sh" --help >/dev/null || fail "beginner launcher"
grep -q 'run --no-capture-output -n docking-universal docking-universal run --help' "$log_file" || fail "launcher environment routing"

# Apple-Silicon installs build the owned Cocoa fix with the GUI interpreter
# and installed application code, without replacing Conda's original plugin.
cat > "$mock_bin/uname" <<'EOF'
#!/usr/bin/env bash
case "$1" in -s) printf 'Darwin\n';; -m) printf 'arm64\n';; *) exit 2;; esac
EOF
cat > "$mock_bin/sw_vers" <<'EOF'
#!/usr/bin/env bash
printf '26.2\n'
EOF
chmod +x "$mock_bin/uname" "$mock_bin/sw_vers"
: > "$log_file"
env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" DOCKING_UNIVERSAL_CONDA=conda \
  "$project_dir/install.sh" >/dev/null || fail "Mac Cocoa repair installer routing"
grep -F "run --no-capture-output -n docking-universal-gui-next env PYTHONPATH=$mock_scientific_prefix/libexec/docking-universal python -m docking_universal.qt_cocoa_runtime --prefix $mock_gui_prefix --build-root $mock_gui_prefix/share/docking-universal/qt-cocoa-build --install" "$log_file" >/dev/null \
  || fail "Mac install omitted the pinned Cocoa repair or used the wrong runtime"
mac_app="$mock_scientific_prefix/share/docking-universal/Docking Universal.app"
[ -x "$mac_app/Contents/MacOS/DockingUniversal" ] || fail "Mac application bundle executable"
[ -s "$mac_app/Contents/Resources/DockingUniversal.icns" ] || fail "Mac application bundle icon"
[ "$(readlink "$DOCKING_UNIVERSAL_DESKTOP_DIR/Docking Universal.app")" = "$mac_app" ] || fail "Mac desktop shortcut"
grep -q '<string>Docking Universal</string>' "$mac_app/Contents/Info.plist" || fail "Mac application name"
cat > "$mock_bin/open" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$BOOTSTRAP_TEST_OPEN_LOG"
EOF
chmod +x "$mock_bin/open"
env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" BOOTSTRAP_TEST_OPEN_LOG="$work_dir/open.log" \
  DOCKING_UNIVERSAL_CONDA=conda DOCKING_UNIVERSAL_SAMPLE_OVERRIDE='value with spaces' \
  "$mock_bin/docking-universal" desktop --state-root 'folder with spaces' || fail "Mac bundle launch"
grep -Fxq "$mac_app" "$work_dir/open.log" || fail "Mac bundle launch path"
grep -Fxq 'DOCKING_UNIVERSAL_SAMPLE_OVERRIDE=value with spaces' "$work_dir/open.log" || fail "Mac launch lost environment override"
grep -Fxq 'folder with spaces' "$work_dir/open.log" || fail "Mac launch lost desktop arguments"

# A desktop shortcut owned by somebody else must survive a reinstall.
rm "$DOCKING_UNIVERSAL_DESKTOP_DIR/Docking Universal.app"
printf 'unrelated shortcut\n' > "$DOCKING_UNIVERSAL_DESKTOP_DIR/Docking Universal.app"
env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" DOCKING_UNIVERSAL_CONDA=conda \
  "$project_dir/install.sh" >/dev/null || fail "Mac installer with existing desktop item"
grep -q '^unrelated shortcut$' "$DOCKING_UNIVERSAL_DESKTOP_DIR/Docking Universal.app" || fail "Mac installer replaced an existing desktop item"

# A clean Mac can run the same installer without Conda on PATH.
mv "$mock_bin/conda" "$work_dir/conda-fixture"
mkdir "$work_dir/private-desktop"
cat > "$mock_bin/xcode-select" <<'EOF'
#!/usr/bin/env bash
[ "$1" = "-p" ]
EOF
cat > "$mock_bin/curl" <<'EOF'
#!/usr/bin/env bash
set -eu
while [ "$1" != "--output" ]; do shift; done
cat > "$2" <<'INSTALLER'
#!/usr/bin/env bash
set -eu
case "$0" in *.sh) ;; *) exit 2;; esac
[ "$1" = "-b" ] && [ "$2" = "-p" ]
[ -z "${CONDA_SHLVL:-}" ] && [ -z "${CONDA_PREFIX:-}" ]
mkdir -p "$3/bin"
cp "$BOOTSTRAP_TEST_CONDA_FIXTURE" "$3/bin/conda"
INSTALLER
printf 'downloaded\n' >> "$BOOTSTRAP_TEST_DOWNLOADS"
EOF
cat > "$mock_bin/shasum" <<'EOF'
#!/usr/bin/env bash
if [ "${BOOTSTRAP_TEST_BAD_CHECKSUM:-0}" = 1 ]; then
  printf 'invalid  %s\n' "$3"
else
  printf 'd70bfa2e97afcda96927c9b9ca0e2316cb7750e4ce651c94388267cbe9588711  %s\n' "$3"
fi
EOF
chmod +x "$mock_bin/xcode-select" "$mock_bin/curl" "$mock_bin/shasum"
private_mac_setup() {
  env -u DOCKING_UNIVERSAL_CONDA PATH="$mock_bin:/usr/bin:/bin" \
    BOOTSTRAP_TEST_STATE="$state_file" BOOTSTRAP_TEST_LOG="$log_file" CONDA_SHLVL=1 CONDA_PREFIX=/other-conda \
    BOOTSTRAP_TEST_CONDA_FIXTURE="$work_dir/conda-fixture" BOOTSTRAP_TEST_DOWNLOADS="$work_dir/downloads" \
    DOCKING_UNIVERSAL_DESKTOP_DIR="$work_dir/private-desktop" DOCKING_UNIVERSAL_MAC_INSTALL_ROOT="$1" \
    "$project_dir/install.sh"
}
if BOOTSTRAP_TEST_BAD_CHECKSUM=1 private_mac_setup "$work_dir/bad-integrity" > "$work_dir/miniforge-error.log" 2>&1; then
  fail "Mac installer ran an unverified Miniforge download"
fi
grep -q 'Miniforge checksum mismatch' "$work_dir/miniforge-error.log" || fail "missing Miniforge integrity error"
[ ! -e "$work_dir/bad-integrity/miniforge3" ] || fail "bad Miniforge download changed the install root"
: > "$work_dir/downloads"
private_mac_setup "$work_dir/private" >/dev/null || fail "single-command Mac install"
private_mac_setup "$work_dir/private" >/dev/null || fail "private Mac install retry"
[ "$(cat "$work_dir/downloads")" = downloaded ] || fail "reinstall downloaded Miniforge again"
[ -x "$work_dir/private/miniforge3/bin/docking-universal" ] || fail "private Mac launcher"
[ "$(readlink "$work_dir/private-desktop/Docking Universal.app")" = "$mac_app" ] || fail "private Mac shortcut"
mv "$work_dir/conda-fixture" "$mock_bin/conda"

# A GPU request must fail before any Conda invocation on unsupported platforms.
cat > "$mock_bin/uname" <<'EOF'
#!/usr/bin/env bash
printf 'Linux\n'
EOF
chmod +x "$mock_bin/uname"
: > "$log_file"
if env PATH="$mock_bin:$PATH" BOOTSTRAP_TEST_STATE="$state_file" \
  BOOTSTRAP_TEST_LOG="$log_file" DOCKING_UNIVERSAL_CONDA=conda \
  "$project_dir/install.sh" --with-gpu > "$work_dir/unsupported-gpu.log" 2>&1; then
  fail "unsupported GPU installation was allowed"
fi
grep -q 'requires Apple-Silicon macOS 26.2+' "$work_dir/unsupported-gpu.log" \
  || fail "unsupported GPU explanation missing"
[ ! -s "$log_file" ] || fail "unsupported GPU request changed Conda environments"

printf 'PASS: Conda bootstrap installer checks\n'
