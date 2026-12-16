# Install and open Docking Universal

[Mac](#macos-apple-silicon) · [Windows](#windows-64-bit-intel-or-amd) · [Ubuntu](#ubuntu)

Setup needs internet access to download its dependencies.

## Download Docking Universal

Open the [Docking Universal repository](https://github.com/thomaslane79-creator/docking-universal) or the test-build link you received. Choose **Code → Download ZIP**. On Mac, double-click the ZIP. On Windows, right-click it and choose **Extract All…**. On Ubuntu, right-click it and choose **Extract Here**. Open the extracted folder.

## macOS (Apple Silicon)

For an Apple Silicon Mac with macOS 15 or later. See the [platform requirements](cross-platform-compatibility.md) for other Macs.

1. Open **Terminal** with Spotlight. Type `bash` followed by one space, then drag `install.sh` from the extracted folder into Terminal and press **Return**.
2. If macOS offers to install Apple Command Line Tools, click **Install** and let setup continue.
3. When setup reports success, double-click **Docking Universal** on your desktop.

## Windows (64-bit Intel or AMD)

1. In the extracted folder, double-click **install-windows.cmd**. It may appear as **install-windows**.
2. Press **Y** when prompted and leave the window open while setup runs.
3. When it says **Native preview installed**, double-click **Docking Universal** on your desktop.

## Ubuntu

1. Install [Miniforge for Linux](https://github.com/conda-forge/miniforge#unix-like-platforms-macos-linux--wsl) if needed, then reopen Terminal.
2. Right-click inside the extracted folder, choose **Open in Terminal**, and run `bash install.sh`.
3. When setup reports success, run `docking-universal desktop`. See the [Linux validation status](cross-platform-compatibility.md).

## Troubleshooting first launch

- **The Mac installer stopped for Apple Command Line Tools.** Let their installation finish, then rerun setup. If the prompt never appeared, see [manual setup](advanced-installation.md#mac-command-line-tools).
- **The Mac shortcut opens an older copy.** Find the path printed after **Open this installation from**. In Finder, choose **Go → Go to Folder**, paste that path without the final `Docking Universal.app` name, then open the app in that folder.
- **The Windows shortcut is missing or opens an older copy.** Press **Windows–R**, paste the line below, and press **Enter**. For a different destination, see the [Windows setup notes](advanced-installation.md#retry-or-update-on-windows).

  ```text
  "%LOCALAPPDATA%\DockingUniversalPreview\bin\docking-universal.cmd" desktop
  ```

- **Windows setup says Git is missing.** Install [Git for Windows](https://gitforwindows.org/), then run the installer again. See the [Git installation route](advanced-installation.md#windows-git-route) if you prefer to clone the repository.

Once the app opens, choose **New study** and follow the [desktop walkthrough](reference-study-walkthrough.md).

[Advanced setup and updates](advanced-installation.md) · [Optional Mac assistant](guided-workflow.md#optional-on-device-assistant)
