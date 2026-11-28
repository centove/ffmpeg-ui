# Development plan

## Goals

A user friendly PySide6 desktop interface to ffmpeg that makes transcoding and
manipulating media files easy, and that adapts to whichever ffmpeg build it is
pointed at.

## Architecture

- **Projects.** All work happens inside a project. A new project asks for a
  name, a source directory, a destination directory and which registered
  ffmpeg/ffprobe install it is built for. The main window opens on a welcome
  page (new, open, recent projects); once a project is open it shows the
  project details and the source files on the left and the options, command
  preview and Start on the right. Projects are saved as `.ffproj` JSON files.
  The project's install decides which options the UI offers.
- **Static layout from .ui files.** Main window, dialogs and panels are
  designed in Qt Designer and loaded at runtime with `QUiLoader`. Each has
  named placeholder containers ("format options", "video options", "audio
  options", "filter options") that generated controls are inserted into.
- **Capability model.** Parsed from `ffmpeg -encoders`, `-decoders`,
  `-muxers`, `-demuxers`, `-filters`, `-hwaccels`, `-pix_fmts`, and
  `ffmpeg -h encoder=X | muxer=X | filter=X`. Each option records its type,
  range, default and named choices. Cached per install, keyed by binary path,
  version and build configuration.
- **Multiple installs.** Several ffmpeg/ffprobe pairs can be registered (found
  on PATH or chosen by hand) and switched in settings; the options UI rebuilds
  for the selected build.
- **Background work.** ffprobe calls, capability scans, transcodes and batch
  runs happen off the UI thread, using `QProcess` and worker objects on
  `QThread`s, reporting back through signals.
- **Progress area.** A docked panel shows the current job: file name, progress
  bar (from ffmpeg's `-progress` output), speed, time remaining, an expandable
  live log, a cancel button and, for batches, queue position.
- **Multiple streams.** Files often carry several audio (and subtitle) tracks.
  Every input stream gets its own row in an output plan: keep or drop it,
  reorder it, copy it or encode it with its own codec and options, and set its
  language, title and default flag. The plan becomes `-map` arguments plus
  per-stream specifiers (`-c:a:1`, `-b:a:1`, `-metadata:s:a:1`,
  `-disposition:a:1`), so each audio track is handled independently.
- **Presets.** Users build and save named presets (JSON in the user config
  directory). Starter presets ship with the app.

## Steps

1. **Core and capability parser.** Install management, `-h` output parsing to
   an option model with per-install cache, ffprobe wrapper, threaded job
   runner with progress parsing. Tests run against saved ffmpeg outputs.
2. **Projects, main window and dynamic options.** New/open/save project
   flow with the New Project dialog and recent projects list. Load the .ui layout, fill placeholders
   from the option model, list and probe the project's source files, a streams panel listing
   every video, audio and subtitle stream with per-stream settings, command preview, run a
   single job through the progress area.
3. **Presets and editing.** Preset builder (save, load, edit, delete) with
   starter presets. Trim with preview, crop, rotate, audio handling.
4. **Batch queue and packaging.** Queue many files with a preset, background
   processing with per-item status, readable error messages, PyInstaller
   packaging for Windows, macOS and Linux.
