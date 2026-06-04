# BLF DBC Signal Viewer

Local desktop viewer for BLF logs decoded with DBC files. It is designed as a lightweight CANoe Graphic-style offline replay tool.

## What it does

- Loads BLF files from `Log/`.
- Scans BLF channels and lets each channel use its own DBC configuration.
- Decodes frames with `python-can` and `cantools`.
- Shows all DBC signals in a searchable list.
- Plots selected signals with zoom, pan, legend, playback, seek, and speed controls.
- Shows curves as points plus lines, points only, or lines only.
- Adds CANoe Graphic-style A/B vertical cursors that can snap to different signal samples and show decoded value, raw value, frame hex, sample index, and delta time/value.
- Supports shared Y-axis plotting and stacked per-signal Y-axis lanes.
- Exports selected plotted signals to CSV, including channel, decoded value, raw value, and frame data hex.

## Setup

Use the bundled Codex Python if system Python is not available:

```powershell
& 'C:\Users\Jngzzzhe\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If Python reports `module 'can' has no attribute 'Listener'`, remove the unrelated `can` package and reinstall `python-can`:

```powershell
.\.venv\Scripts\python.exe -m pip uninstall -y can
.\.venv\Scripts\python.exe -m pip install --force-reinstall python-can
```

## Run

```powershell
.\.venv\Scripts\python.exe app.py
```

or:

```powershell
.\run_viewer.ps1
```

## Smoke test

```powershell
.\.venv\Scripts\python.exe smoke_test.py
```

The smoke test decodes the first BLF in `Log/` with all DBC files in `DBC/` and prints frame counts plus sample counts for common AEB-related signals.

## BLF/DBC diagnosis

If Decode shows zero signals, compare BLF frame IDs with DBC message IDs:

```powershell
.\.venv\Scripts\python.exe diagnose_blf_dbc.py --limit 30
```

## GUI workflow

1. Select or open a BLF file.
2. Click `Scan Channels`.
3. Select one channel from the `Channel` dropdown.
4. Click `Load DBC` to bind DBC files to that channel.
5. Click `Decode`.
6. Select signals and plot them.
7. Use `Y Mode` to switch between `Shared Axis` and `Stacked Axes`.
8. Choose `A Signal` and `B Signal`, click `Set A` / `Set B`, then click or drag on the plot to snap each cursor to its configured signal.
