# Building and releasing

GitHub Actions (`.github/workflows/build.yml`) builds and tests everything:

- **Push to `main`**: builds every package and tests it in simulator mode. Downloads are under the run's *Artifacts*.
- **Push a version tag** (`v0.1.6`): the same, then publishes the packages on the Releases page with the notes from `CHANGELOG.md`. If any build or test fails, nothing is published.

| Package | Built by | Runs on |
|---|---|---|
| `rfi-heatmap-VERSION-windows-x64-setup.exe` | `packaging\windows\build.ps1` | Windows 10/11 |
| `rfi-heatmap-VERSION-windows-x64-portable.zip` | `packaging\windows\build.ps1` | Windows 10/11 |
| `rfi-heatmap_VERSION_all.deb` | `packaging/linux/build-deb.sh` | Debian 12+, Ubuntu 24.04+, Raspberry Pi OS |
| `rfi-heatmap-VERSION-x86_64.AppImage` / `-aarch64.AppImage` | `packaging/linux/build-appimage.sh` | other 64-bit Linux |
| `rfi-heatmap.zip` | the workflow | source; used by `tools/install-latest.sh` on the Pi |

The packages are not code signed, so Windows SmartScreen may warn the first time.

## Build the Windows packages on a PC

```powershell
Set-Location -LiteralPath "E:\Software Projects\rfi-heatmap"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\packaging\windows\build.ps1"
```

The first run downloads its tools into `%LOCALAPPDATA%\rfi-heatmap-build`. Results are in `releases\`, which git ignores.

## Make a release

1. Set the version in `rfi_heatmap/__init__.py` and add a `## vX.Y.Z — date` section to `CHANGELOG.md`.
2. Push to `main` and wait for the build to pass.
3. Tag it:

```powershell
git -C "E:\Software Projects\rfi-heatmap" tag --annotate "v0.1.6" --message "rfi-heatmap v0.1.6"
git -C "E:\Software Projects\rfi-heatmap" push origin "v0.1.6"
```

Don't use *Draft a new release* on the website: it would publish before the packages are built.
