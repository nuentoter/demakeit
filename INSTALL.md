# Install DemakeIt Studio

Download the installer for your system from [GitHub Releases](https://github.com/nuentoter/demakeit/releases/latest). Both installers include Python and the core rendering dependencies. You need a web browser to use Studio.

## Windows 10 or 11, x64

1. Download **DemakeItStudio-Windows-x64-Setup.exe** and run it. This release is unsigned, so Windows may show a publisher warning.
2. Finish Setup and open **DemakeIt Studio** from the Start menu. Studio opens at [127.0.0.1:8765](http://127.0.0.1:8765) in your default browser. Keep the Studio console open while you work.
3. Close the console or press **Ctrl+C** in it to stop Studio. To remove it, use **Settings → Apps → Installed apps** or the Start menu uninstaller.

## Linux, x86-64

The Linux installer is built on Ubuntu 22.04 for glibc-based systems with glibc 2.35 or newer. From the directory where you downloaded the installer, run:

```sh
sh DemakeItStudio-Linux-x64.run
~/.local/bin/demakeit-studio --open
```

The installer runs as your user and uses `~/.local/share/demakeit-studio` by default. Keep the terminal open while you work. Press **Ctrl+C** to stop Studio.

To uninstall, run the downloaded installer again with:

```sh
sh DemakeItStudio-Linux-x64.run --uninstall
```

## First bake and upgrades

Choose **Try sample** to preview the included cube. For your own assets, drop a model or an asset ZIP onto the source panel, choose a style, then select **Bake sprites**.

Optional COLLADA DAE, FBX, and older Blender imports require the [Assimp command-line tool](https://github.com/assimp/assimp), available as `assimp` on your PATH. The core formats work immediately after installation.

To open a GOG offline installer, install [innoextract](https://constexpr.org/innoextract/) and make it available on your PATH. Select the setup EXE and all matching BIN files together. Some installers also require `unar` and `lsar` for RAR data.

Open a game folder, archive, or GOG installer to browse its asset tree. Use **Add folder** to add a branch to the workshop, select models and textures, and adjust each model's position before baking. The **Folder assembly report** shows placement and movement information found in companion files.

Stop Studio before running a newer installer. Saved presets are stored in your browser under the local Studio address. GitHub releases also include `SHA256SUMS.txt` for checking the downloads.
