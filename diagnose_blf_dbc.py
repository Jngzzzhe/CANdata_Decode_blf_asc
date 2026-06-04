from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import can
import cantools

from blf_player import list_default_logs
from can_decoder import channel_label, discover_default_dbcs


def main() -> int:
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Diagnose BLF/ASC frame IDs against DBC frame IDs.")
    parser.add_argument("--log", type=Path, default=None, help="BLF or ASC file path. Defaults to first file in Log/.")
    parser.add_argument("--blf", type=Path, default=None, help="Legacy alias for --log.")
    parser.add_argument("--dbc", type=Path, action="append", default=None, help="DBC file path. Can be repeated.")
    parser.add_argument("--limit", type=int, default=30, help="Number of IDs to print.")
    args = parser.parse_args()

    log_path = args.log or args.blf or next(iter(list_default_logs(root)), None)
    dbc_paths = args.dbc or discover_default_dbcs(root)
    if log_path is None:
        print("No BLF/ASC files found in Log/")
        return 1
    if not dbc_paths:
        print("No DBC files found in DBC/")
        return 1

    blf_counter: Counter[int] = Counter()
    channel_counter: Counter[str] = Counter()
    extended_counter: Counter[bool] = Counter()
    fd_counter: Counter[bool] = Counter()
    dlc_counter: Counter[int] = Counter()

    with can.LogReader(log_path) as reader:
        for message in reader:
            frame_id = int(message.arbitration_id)
            blf_counter[frame_id] += 1
            channel_counter[channel_label(getattr(message, "channel", None))] += 1
            extended_counter[bool(getattr(message, "is_extended_id", False))] += 1
            fd_counter[bool(getattr(message, "is_fd", False))] += 1
            dlc_counter[len(message.data)] += 1

    dbc_messages = []
    for dbc_path in dbc_paths:
        db = cantools.database.load_file(dbc_path, strict=False)
        for message in db.messages:
            dbc_messages.append((int(message.frame_id), dbc_path.name, message.name, bool(message.is_extended_frame)))

    blf_ids = set(blf_counter)
    dbc_ids = {frame_id for frame_id, _dbc_name, _message_name, _extended in dbc_messages}
    overlap = sorted(blf_ids & dbc_ids)

    print(f"Log: {log_path}")
    print(f"DBC: {', '.join(path.name for path in dbc_paths)}")
    print(f"Log frames: {sum(blf_counter.values()):,}")
    print(f"Log unique IDs: {len(blf_ids):,}")
    print(f"DBC message IDs: {len(dbc_ids):,}")
    print(f"ID overlap: {len(overlap):,}")
    print(f"Channels: {dict(channel_counter)}")
    print(f"Extended frames: {dict(extended_counter)}")
    print(f"CAN FD frames: {dict(fd_counter)}")
    print(f"Payload lengths: {dict(sorted(dlc_counter.items()))}")
    print("")

    print("Top Log IDs:")
    for frame_id, count in blf_counter.most_common(args.limit):
        marker = "*" if frame_id in dbc_ids else " "
        print(f"{marker} {count:8d}  dec={frame_id:<6d} hex=0x{frame_id:X}")
    print("")

    print("DBC IDs:")
    for frame_id, dbc_name, message_name, extended in sorted(dbc_messages)[: args.limit]:
        marker = "*" if frame_id in blf_ids else " "
        ext = "extended" if extended else "standard"
        print(f"{marker} dec={frame_id:<6d} hex=0x{frame_id:<6X} {ext:<8} {dbc_name} / {message_name}")
    print("")

    if overlap:
        print("Matching IDs:")
        for frame_id in overlap[: args.limit]:
            names = [f"{dbc_name}/{message_name}" for mid, dbc_name, message_name, _extended in dbc_messages if mid == frame_id]
            print(f"* dec={frame_id:<6d} hex=0x{frame_id:<6X} log_count={blf_counter[frame_id]:<8d} {', '.join(names)}")
    else:
        print("No direct ID overlap. This usually means the selected DBC does not match the BLF network,")
        print("or the BLF IDs use a different representation than the DBC IDs.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
