from __future__ import annotations

import argparse
from pathlib import Path

from blf_player import list_default_logs, load_log_signals
from can_decoder import MultiDbcDecoder, discover_default_dbcs


def main() -> int:
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="List decoded BLF/ASC signal sample counts.")
    parser.add_argument("--log", type=Path, default=None, help="BLF or ASC file path. Defaults to first file in Log/.")
    parser.add_argument("--blf", type=Path, default=None, help="Legacy alias for --log.")
    parser.add_argument("--limit", type=int, default=40, help="Number of signals to print.")
    args = parser.parse_args()

    dbc_paths = discover_default_dbcs(root)
    log_path = args.log or args.blf or next(iter(list_default_logs(root)), None)
    if not dbc_paths:
        print("No DBC files found in DBC/")
        return 1
    if log_path is None:
        print("No BLF/ASC files found in Log/")
        return 1

    decoder = MultiDbcDecoder(dbc_paths)
    store, stats = load_log_signals(log_path, decoder)
    rows = []
    for info in store.signals:
        series = store.get(info.key)
        count = len(series.times) if series else 0
        if count:
            rows.append((count, info))
    rows.sort(reverse=True, key=lambda row: row[0])

    print(f"Log: {log_path}")
    print(f"DBC files: {', '.join(path.name for path in dbc_paths)}")
    print(f"Frames raw={stats.raw_frames} decoded={stats.decoded_frames} undecoded={stats.undecoded_frames}")
    print(f"Decoded values={stats.decoded_values} duration={stats.duration_s:.3f}s")
    print(f"Channels: {', '.join(sorted(stats.channel_counts)) or 'none'}")
    print("")
    for count, info in rows[: args.limit]:
        unit = f" [{info.unit}]" if info.unit else ""
        print(
            f"{count:8d}  {info.channel}  0x{info.frame_id:X}  "
            f"{info.dbc_name} / {info.message_name} / {info.signal_name}{unit}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
