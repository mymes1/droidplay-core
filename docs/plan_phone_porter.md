# Plan: porting a game on the phone

Status: the extraction half is being built (below), the rest is a plan. Today a game is ported on a computer: `scripts/build_android_from_nsp.py` takes
the base NSP, its update and its DLC, extracts them, splits and translates the shaders, builds the game's host, packs the app and installs it. The goal here
is the same pipeline with the phone as the only machine: pick the files in the app, watch it work, play.

## What a port is made of, and what each part needs

| Part | Today | On the phone |
|---|---|---|
| Extracting the NSP / XCI, update merged, DLC unpacked | `dm/tools/nx_extract` (C# over LibHac, 538 lines, one executable, `--manifest` / `--code-only` / `--romfs-image` / `--aoc` / `--contents` / `--keys`) | the same program built for `linux-bionic-arm64` by NativeAOT, shipped in the APK's `lib/arm64-v8a/libnx_extract.so` and run as a child process. Nothing to rewrite |
| Surveying a game with no profile | the same tool's `--manifest`, then a provisional profile | the same, on the phone. The profile is a text file; the app writes it into `files/games/<id>/` |
| Splitting and translating the shaders | `shader_split.py`, `dmsh_xlate` (C#, Ryujinx's translator), `spv_android.py` | [plan_on_device_shaders.md](../dm/android/plan_on_device_shaders.md): `dmsh_xlate` as `libdmsh.so` by the same NativeAOT route, called from the host |
| Building the game's host, `libdmhost_<id>.so` | the NDK's clang, at packing time | **not possible on a phone**: there is no compiler in the APK. See below |
| Packing and installing | `build_apk.py`, `apksigner`, `adb install` | an APK is not what a game needs on the phone: the launcher runs a game from `files/games/<id>/` and picks its host out of the APK's `lib/`. So the app has to write the game folder and copy in the host it already has |

## The host is the one hard part

The host is compiled per profile (`-DGAME=<title ID>`, the profile header `dm/games/game.py header`): the profile's memory map, allocation sizes, module
list and shader tables are compile-time constants throughout `dm/host` and the replay. A phone cannot compile it, so a game can only start if the APK
already carries `libdmhost_<title ID>.so` for it.

The repository has 151 profiles under `dm/games/`, and the APK's packer builds a host for each game it is packing, so:

- **A game the app ships a host for** — every registered profile — ports and runs entirely on the phone once extraction, the shader translation and the
  game folder are done. This is the whole of the work below, and it is where 151 of the profiles are.
- **A game with only a provisional profile**, or one nobody has brought up yet, needs a host built after the survey. On a phone that means either a
  computer once, or an app update that carries the host: the launcher already lists such a game as needing an app update, which is the honest state.

Making the host profile-agnostic (the profile read at run time instead of compiled in) is the change that would remove even that limit. It is a large
refactor of `dm/host`'s compile-time constants and is deliberately not part of this plan; the survey path above is what a new game gets first anyway,
since a provisional profile has to be tried on a device before it is registered.

## Phases

1. **Extraction on the phone (in progress).** Build `dm/tools/nx_extract` for `linux-bionic-arm64` with NativeAOT (`dm/tools/nx_extract/android/`), and
   have `.github/workflows/porter.yml` build and check it. The checks are that the binary is an aarch64 Android ELF, that it links only bionic's
   `libc`/`liblog`/`libdl`/`libm`, and that it runs `--contents` and `--keys` on a made-up package and reports the error it should. Ship it in the APK as
   `lib/arm64-v8a/libnx_extract.so` (a `lib*.so` name is what the package manager extracts into an executable place; the file itself is an executable).
2. **The port screen.** `Porter.java` in the launcher: the file picker (base NSP / XCI, update NSP, DLC NSPs, one at a time), `--contents` on each file to
   name the game and its version before anything is written, the free-space check (`build_android_from_nsp.py`'s, already tested), then `nx_extract
   --romfs-image` into `files/games/<id>/` with a progress bar fed by its own lines, `--aoc` per DLC, and a stop button that kills the process group.
   The launcher then lists the game as it lists any other.
3. **Shaders on the phone.** `plan_on_device_shaders.md`'s phases 1 to 3, which the port screen needs for a game whose shaders were never translated. Until
   then the port screen leaves `spv/` empty and says so: a game the app's own packer has already translated (its `spv` is in the app) plays; a game's
   untranslated shaders are skipped as they are today.
4. **The transfer path.** `--manifest` on the phone can upload a few megabytes (the manifest and the NROs) instead of the game, so a computer can write and
   register the profile for a game the phone surveyed. That is the survey loop of `docs/android.md` without the 30 GB cable copy.

## What the app must never do

- Write into another app's folder or ask for storage permissions: the picker's URI is read directly (`ParcelFileDescriptor`), and the game folder is the
  app's own `files/games/<id>/`.
- Port without the free-space pre-check: the extracted RomFS is the game's own size, and the phone has no trash to recover from.
- Report a game as ported before its host is in the APK: the launcher's "needs an app update" state is the truth, not a failure to hide.
