#!/usr/bin/env bash
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
conda_command=${DOCKING_UNIVERSAL_CONDA:-conda}

usage() {
  cat <<'EOF'
Install Docking Universal and its five Conda environments.

Usage:
  ./install.sh [--with-gpu]

The installer creates missing environments, updates existing environments,
installs the public command into the main environment, and verifies the full
pipeline. It is safe to run again after updating the repository.

Apple Silicon macOS 15+ also receives the pinned embedded PyMOL viewer.
When Conda is unavailable, this Mac installer supplies a private Miniforge.
--with-gpu additionally installs the experimental accepted Apple OpenCL AD4
engine and AutoGrid (macOS 26.2+). Vina remains the default. Other platforms
retain the companion viewer; their GPU backends are not validated here.
EOF
}

with_gpu=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --with-gpu) with_gpu=1 ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'Unknown option: %s\n\n' "$1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

embedded_mac=0
if [ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ]; then
  mac_version=$(sw_vers -productVersion)
  mac_major=${mac_version%%.*}
  mac_minor=${mac_version#*.}; mac_minor=${mac_minor%%.*}
  [ "$mac_major" -lt 15 ] || embedded_mac=1
fi
if [ "$with_gpu" -eq 1 ]; then
  if [ "$embedded_mac" -ne 1 ] || [ "$mac_major" -lt 26 ] || \
     { [ "$mac_major" -eq 26 ] && [ "$mac_minor" -lt 2 ]; }; then
    printf 'Error: --with-gpu requires Apple-Silicon macOS 26.2+ for the pinned accepted build. No environments were changed.\n' >&2
    exit 1
  fi
fi

if ! command -v "$conda_command" >/dev/null 2>&1 && \
   { [ "$embedded_mac" -ne 1 ] || [ -n "${DOCKING_UNIVERSAL_CONDA:-}" ]; }; then
  cat >&2 <<'EOF'
Error: Conda was not found.

Recommended: install Miniforge for your operating system from:
  https://github.com/conda-forge/miniforge

After installation, open a new terminal (or initialize Conda as instructed by
the installer), return to this repository, and run:
  ./install.sh
EOF
  exit 1
fi

if [ ! -f "$project_dir/environment.yml" ] || \
   [ ! -f "$project_dir/environments/vina.yml" ] || \
   [ ! -f "$project_dir/environments/qvinaw.yml" ] || \
   [ ! -f "$project_dir/environments/gui-next.yml" ] || \
   [ ! -f "$project_dir/environments/pymol-next.yml" ]; then
  printf 'Error: installation environment files were not found beside install.sh.\n' >&2
  exit 1
fi

run_with_retry() {
  description=$1
  shift
  attempts=${DOCKING_UNIVERSAL_INSTALL_RETRIES:-3}
  delay=${DOCKING_UNIVERSAL_INSTALL_RETRY_DELAY:-3}
  attempt=1
  while ! "$@"; do
    if [ "$attempt" -ge "$attempts" ]; then
      printf '\nError: %s failed after %s attempts.\n' "$description" "$attempts" >&2
      printf 'Installation is resumable: check the network connection and run ./install.sh again.\n' >&2
      return 1
    fi
    printf '\nWarning: %s failed (attempt %s/%s); retrying in %s seconds.\n' \
      "$description" "$attempt" "$attempts" "$delay" >&2
    sleep "$delay"
    attempt=$((attempt + 1))
  done
}

if [ "$embedded_mac" -eq 1 ] && ! command -v "$conda_command" >/dev/null 2>&1; then
  if ! xcode-select -p >/dev/null 2>&1; then
    printf 'Click Install in the Apple Command Line Tools window. Setup will continue when it finishes.\n'
    xcode-select --install
    checks=0
    until xcode-select -p >/dev/null 2>&1; do
      if [ "$checks" -ge 180 ]; then
        printf 'Apple Command Line Tools did not finish. Run the same install command after they are ready.\n' >&2
        exit 1
      fi
      sleep 5
      checks=$((checks + 1))
    done
  fi
  private_prefix=${DOCKING_UNIVERSAL_MAC_INSTALL_ROOT:-"$HOME/.docking-universal"}/miniforge3
  conda_command="$private_prefix/bin/conda"
  unset CONDA_DEFAULT_ENV CONDA_EXE CONDA_PREFIX CONDA_PROMPT_MODIFIER CONDA_PYTHON_EXE CONDA_ROOT CONDA_SHLVL
  if [ ! -x "$conda_command" ]; then
    if [ -e "$private_prefix" ] || [ -L "$private_prefix" ]; then
      printf 'Setup found an incomplete Miniforge installation at %s. Use an empty install root or ask for help.\n' "$private_prefix" >&2
      exit 1
    fi
    printf 'Downloading the private Miniforge dependency manager.\n'
    bootstrap_dir=$(mktemp -d "${TMPDIR:-/tmp}/du-miniforge.XXXXXX")
    bootstrap_file="$bootstrap_dir/Miniforge.sh"
    trap 'rm -f "$bootstrap_file"; rmdir "$bootstrap_dir"' EXIT
    run_with_retry "Miniforge download" curl --fail --show-error --location --output "$bootstrap_file" \
      https://github.com/conda-forge/miniforge/releases/download/26.7.2-0/Miniforge3-MacOSX-arm64.sh
    actual_sha=$(shasum -a 256 "$bootstrap_file" | awk '{print $1}')
    if [ "$actual_sha" != d70bfa2e97afcda96927c9b9ca0e2316cb7750e4ce651c94388267cbe9588711 ]; then
      printf 'Error: Miniforge checksum mismatch. Setup stopped before running it.\n' >&2
      exit 1
    fi
    bash "$bootstrap_file" -b -p "$private_prefix"
    rm -f "$bootstrap_file"
    rmdir "$bootstrap_dir"
    trap - EXIT
  fi
  export CONDA_ENVS_PATH="$private_prefix/envs" CONDA_PKGS_DIRS="$private_prefix/pkgs"
  export CONDA_REGISTER_ENVS=false
fi

conda_path=$(command -v "$conda_command")
case "$conda_path" in
  */*) ;;
  *)
    if [ -n "${CONDA_EXE:-}" ] && [ -x "$CONDA_EXE" ]; then
      conda_path=$CONDA_EXE
    else
      printf 'Error: the Conda executable path could not be determined.\n' >&2
      exit 1
    fi
    ;;
esac
launcher_path=$(dirname -- "$conda_path")/docking-universal

environment_exists() {
  "$conda_command" env list | awk -v requested_name="$1" '
    $1 == requested_name { found = 1 }
    END { exit(found ? 0 : 1) }
  '
}

install_environment() {
  environment_name=$1
  environment_file=$2

  if environment_exists "$environment_name"; then
    printf '\nUpdating Conda environment: %s\n' "$environment_name"
    run_with_retry "Conda environment update for $environment_name" \
      "$conda_command" env update -f "$environment_file"
  else
    printf '\nCreating Conda environment: %s\n' "$environment_name"
    run_with_retry "Conda environment creation for $environment_name" \
      "$conda_command" env create -f "$environment_file"
  fi
}

printf 'Docking Universal setup\n'
printf 'Repository: %s\n' "$project_dir"

install_environment docking-universal "$project_dir/environment.yml"
install_environment docking-universal-vina "$project_dir/environments/vina.yml"
install_environment docking-universal-qvinaw "$project_dir/environments/qvinaw.yml"
install_environment docking-universal-gui-next "$project_dir/environments/gui-next.yml"
install_environment docking-universal-pymol-next "$project_dir/environments/pymol-next.yml"

printf '\nInstalling checksum-verified P2Rank 2.5.1\n'
scientific_prefix=$("$conda_command" run -n docking-universal printenv CONDA_PREFIX)
p2rank_parent="$scientific_prefix/share/docking-universal"
p2rank_target="$p2rank_parent/p2rank-2.5.1"
if [ ! -x "$p2rank_target/prank" ] && [ ! -f "$p2rank_target/prank.bat" ]; then
  p2rank_archive=$(mktemp "${TMPDIR:-/tmp}/p2rank_2.5.1.XXXXXX.tar.gz")
  trap 'rm -f "$p2rank_archive"' EXIT HUP INT TERM
  run_with_retry "P2Rank 2.5.1 download" \
    curl -L --fail --show-error --output "$p2rank_archive" \
    https://github.com/rdk/p2rank/releases/download/2.5.1/p2rank_2.5.1.tar.gz
  actual_sha=$(shasum -a 256 "$p2rank_archive" | awk '{print $1}')
  expected_sha=d243f2d9036ac053fefb9407b5fe1c85f4fe077c519fd975ac585e995feab274
  [ "$actual_sha" = "$expected_sha" ] || {
    printf 'Error: P2Rank archive checksum mismatch.\n' >&2
    exit 1
  }
  # The upstream archive uses p2rank_2.5.1/, while our runtime uses
  # p2rank-2.5.1/. Extract into the exact pinned destination on every host.
  mkdir -p "$p2rank_target"
  tar -xzf "$p2rank_archive" --strip-components=1 -C "$p2rank_target"
  chmod +x "$p2rank_target/prank" 2>/dev/null || true
  rm -f "$p2rank_archive"
  trap - EXIT HUP INT TERM
fi

printf '\nInstalling checksum-verified P2Rank 2.6-alpha visualization (stable prediction is unchanged)\n'
p2rank_visual_target="$p2rank_parent/p2rank-2.6-alpha"
if [ ! -x "$p2rank_visual_target/prank" ] && [ ! -f "$p2rank_visual_target/prank.bat" ]; then
  p2rank_visual_archive=$(mktemp "${TMPDIR:-/tmp}/p2rank_visual.XXXXXX.tar.gz")
  trap 'rm -f "$p2rank_visual_archive"' EXIT HUP INT TERM
  run_with_retry "P2Rank alpha visualization download" \
    curl -L --fail --show-error --output "$p2rank_visual_archive" \
    https://github.com/rdk/p2rank/releases/download/2.6-alpha/p2rank_2.6-alpha.tar.gz
  actual_sha=$(shasum -a 256 "$p2rank_visual_archive" | awk '{print $1}')
  [ "$actual_sha" = d0284cf47e2605c21c6285b30076f33cb7e509359fb9ed4b1808c3274f6f2592 ] || {
    printf 'Error: P2Rank visualization archive checksum mismatch.\n' >&2
    exit 1
  }
  mkdir -p "$p2rank_visual_target"
  tar -xzf "$p2rank_visual_archive" --strip-components=1 -C "$p2rank_visual_target"
  chmod +x "$p2rank_visual_target/prank" 2>/dev/null || true
  rm -f "$p2rank_visual_archive"
  trap - EXIT HUP INT TERM
fi

printf '\nInstalling the Docking Universal command into the main environment\n'
"$conda_command" run --no-capture-output -n docking-universal \
  make -C "$project_dir" install-conda

printf '\nInstalling the local PoseEdit-style renderer runtime\n'
poseedit_root="$scientific_prefix/libexec/docking-universal/docking_universal/poseedit_renderer"
run_with_retry "PoseEdit renderer dependency installation" \
  "$conda_command" run --no-capture-output -n docking-universal \
  npm install --prefix "$poseedit_root" --omit=dev --ignore-scripts
printf 'Checking the local diagram browser (private Chromium only when needed)\n'
"$conda_command" run --no-capture-output -n docking-universal \
  env PYTHONPATH="$scientific_prefix/libexec/docking-universal" \
  python -m docking_universal.browser_runtime --install-private "$scientific_prefix" \
    --renderer-root "$poseedit_root"

if [ "$embedded_mac" -eq 1 ]; then
  gui_prefix=$("$conda_command" run -n docking-universal-gui-next printenv CONDA_PREFIX)
  printf '\nBuilding the pinned Qt Cocoa accessibility repair (private app runtime)\n'
  printf 'CMake/Ninja coordinate Apple’s compiler; this repairs selected-table access, not scientific calculations.\n'
  "$conda_command" run --no-capture-output -n docking-universal-gui-next \
    env PYTHONPATH="$scientific_prefix/libexec/docking-universal" \
    python -m docking_universal.qt_cocoa_runtime --prefix "$gui_prefix" \
      --build-root "$gui_prefix/share/docking-universal/qt-cocoa-build" --install
  printf '\nInstalling relocatable embedded PyMOL (and optional GPU runtime)\n'
  if [ "$with_gpu" -eq 1 ]; then
    "$conda_command" run --no-capture-output -n docking-universal \
      python "$scientific_prefix/libexec/docking-universal/docking-universal-runtime-setup.py" \
      --assets "$project_dir/dependencies/runtime/macos-arm64" \
      --scientific-prefix "$scientific_prefix" --gui-prefix "$gui_prefix" --with-gpu
  else
    "$conda_command" run --no-capture-output -n docking-universal \
      python "$scientific_prefix/libexec/docking-universal/docking-universal-runtime-setup.py" \
      --assets "$project_dir/dependencies/runtime/macos-arm64" \
      --scientific-prefix "$scientific_prefix" --gui-prefix "$gui_prefix"
  fi
else
  printf '\nEmbedded Mac runtime not applicable; using the separate PyMOL companion.\n'
fi

printf '\nVerifying the complete pipeline installation\n'
"$conda_command" run --no-capture-output -n docking-universal \
  docking-universal check-install --full

printf '\nInstalling the user-facing launcher: %s\n' "$launcher_path"
cp "$project_dir/bin/docking-universal-launcher" "$launcher_path"
chmod +x "$launcher_path"

if [ "$(uname -s)" = Darwin ]; then
  # LaunchServices identifies a Python process by the enclosing .app bundle.
  # Keep the bundle private to this installation; do not alter Conda's Python.
  app_root="$scientific_prefix/share/docking-universal/Docking Universal.app"
  app_contents="$app_root/Contents"
  mkdir -p "$app_contents/MacOS" "$app_contents/Resources"
  cat > "$app_contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Docking Universal</string>
<key>CFBundleDisplayName</key><string>Docking Universal</string>
<key>CFBundleIdentifier</key><string>org.dockinguniversal.desktop</string>
<key>CFBundleExecutable</key><string>DockingUniversal</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundleIconFile</key><string>DockingUniversal.icns</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
EOF
  # Quote the installed path as shell syntax; spaces in Miniforge paths are valid.
  { printf '#!/usr/bin/env bash\nexport DOCKING_UNIVERSAL_MAC_BUNDLE=1\nexec '
    printf '%q' "$launcher_path"
    printf ' desktop "$@"\n'; } > "$app_contents/MacOS/DockingUniversal"
  chmod +x "$app_contents/MacOS/DockingUniversal"
  icon_source="$project_dir/libexec/docking_universal/gui/assets/branding/docking-universal-app-icon-white.png"
  sips -s format icns "$icon_source" --out "$app_contents/Resources/DockingUniversal.icns" >/dev/null
  desktop_dir=${DOCKING_UNIVERSAL_DESKTOP_DIR:-"$HOME/Desktop"}
  desktop_shortcut="$desktop_dir/Docking Universal.app"
  if [ -d "$desktop_dir" ]; then
    if [ ! -e "$desktop_shortcut" ] && [ ! -L "$desktop_shortcut" ]; then
      ln -s "$app_root" "$desktop_shortcut"
      printf 'Created desktop shortcut: %s\n' "$desktop_shortcut"
    elif [ -L "$desktop_shortcut" ] && [ "$(readlink "$desktop_shortcut")" = "$app_root" ]; then
      printf 'Desktop shortcut already points to this installation.\n'
    else
      printf 'Desktop shortcut already exists and was not replaced: %s\n' "$desktop_shortcut"
      printf 'Open this installation from: %s\n' "$app_root"
    fi
  else
    printf 'Desktop folder not found; application is available at %s\n' "$app_root"
  fi
fi

cat <<'EOF'

Docking Universal installation completed successfully.

On Mac, open the Docking Universal icon on your desktop. To start the app in Terminal:
  docking-universal desktop

Start the guided pipeline with:
  docking-universal run

Every command works the same way, for example:
  docking-universal prepare-ligand --help
  docking-universal check-install --full

If you are comfortable activating Conda environments, that remains supported:
  conda activate docking-universal
  docking-universal run

The launcher selects the scientific, PyQt6 GUI, PyMOL, Vina, and QuickVina-W
environments automatically. No environment needs to remain manually active.
EOF
