# ffmpeg-ui

A user friendly desktop GUI for [ffmpeg](https://ffmpeg.org/) that makes
transcoding and manipulating media files easy, without needing to know
ffmpeg's command line.

> **Status:** early development. The core (ffmpeg installs, option parsing,
> ffprobe, background jobs) is in place, along with the Settings window and
> creating, opening and editing projects. Option controls and running jobs
> from the UI are still to come.

## What makes it different

- **Project based.** Start a project by choosing a source directory, a
  destination directory and the ffmpeg/ffprobe install the project is built
  for. The source files are listed for you, each with the operation to run
  on it (for now: transcode the whole file), outputs land in the destination,
  and the project is saved as a `.ffproj` file you can reopen later.
- **Adapts to your ffmpeg build.** The app reads what your ffmpeg supports by
  running `ffmpeg -encoders`, `-filters`, `-h encoder=…` and friends, and
  builds its option controls from that. You only see encoders, formats and
  filters your build actually has.
- **Multiple ffmpeg installs.** Point the app at different ffmpeg/ffprobe
  binaries (system, static builds, custom builds) and switch between them.
  Each install's capabilities are cached separately.
- **Multiple audio tracks.** Every audio (and subtitle) stream in a file can
  be kept or dropped, reordered, copied or re-encoded on its own, and given
  its own language, title and default flag.
- **Friendly presets.** Build a set of options once, save it as a named
  preset, and reuse it for common tasks. Starter presets are included.
- **Never freezes.** Probing, transcoding and batch jobs run in background
  threads, with a progress area showing the current job, speed, time
  remaining, a live log and a cancel button.
- **Shows its work.** The exact ffmpeg command is always previewed, so you
  can learn from it or copy it.

## Requirements

- Python 3.10 or newer
- ffmpeg and ffprobe (any recent build; on PATH or chosen in settings)
- PySide6 (installed from `requirements.txt`)

## Getting started

```bash
git clone https://github.com/centove/ffmpeg-ui.git
cd ffmpeg-ui
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pip install -e .

ffmpeg-ui                        # or: python -m ffmpeg_ui
```

Run the tests and linter:

```bash
pytest
ruff check .
```

## Project layout

```
src/ffmpeg_ui/
  app.py            Application entry point; loads the main window, wires menus
  core/             No GUI code here
    binaries.py     Finding and managing ffmpeg/ffprobe installs
    project.py      Project model (source, destination, install, source files
                    and their operations), saved as .ffproj
    capabilities.py Parsing `ffmpeg -h` output into an option model
    cache.py        Per-build on-disk cache of ffmpeg help output
    probe.py        Reading media file info with ffprobe
    command.py      Output plan (per-stream mapping and settings) to ffmpeg args
    jobs.py         Threaded job runner and progress parsing
    settings.py     App preferences (default folders, scan on select, recent projects)
  ui/               Qt Designer .ui layouts, loaded at runtime
    main_window.ui  Welcome page and project workspace, with placeholder containers
    main_window.py  New/open/save project, project settings, recent projects list
    new_project_dialog.ui  Name, folders, ffmpeg install, source files and operations
    project_dialog.py      New Project dialog (prefilled from Settings), also edits a project
    file_options_dialog.ui/.py  File options: file details (ffprobe), operation, output format
    settings_dialog.ui/.py Settings window: default folders, ffmpeg installs
  presets/          Starter presets (JSON)
tests/              pytest suite; fixtures/ holds saved ffmpeg output
docs/PLAN.md        Development plan
```

### How the UI is built

Static parts of the interface (windows, dialogs, panels) are designed in Qt
Designer and loaded at runtime with `QUiLoader`. Each layout contains named
placeholder containers (for example `videoOptionsPlaceholder`), and the
controls generated from the ffmpeg option model are inserted into them. A
numeric range becomes a slider or spin box, a set of named values becomes a
dropdown, and a flag becomes a checkbox.

Edit `.ui` files with Qt Designer, which ships with PySide6:

```bash
pyside6-designer src/ffmpeg_ui/ui/main_window.ui
```

## Roadmap

See [docs/PLAN.md](docs/PLAN.md).

1. Core: ffmpeg install management, capability parser, ffprobe, threaded job runner
2. Projects (new/open/save), main window with dynamic option controls, command preview, single jobs
3. Preset builder, plus trim, crop, rotate and audio handling
4. Batch queue, readable errors, packaging with PyInstaller

## License

ffmpeg-ui is free software, licensed under the
[GNU General Public License v3.0](LICENSE) or (at your option) any later version.
