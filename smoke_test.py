from __future__ import annotations

from pathlib import Path

from blf_player import list_default_logs, load_log_signals
from can_decoder import MultiDbcDecoder, discover_default_dbcs


def main() -> int:
    root = Path(__file__).resolve().parent
    dbc_paths = discover_default_dbcs(root)
    log_paths = list_default_logs(root)
    if not dbc_paths:
        print("No DBC files found in DBC/")
        return 1
    if not log_paths:
        print("No BLF/ASC files found in Log/")
        return 1

    decoder = MultiDbcDecoder(dbc_paths)
    store, stats = load_log_signals(log_paths[0], decoder)
    wanted = ["AEB_AXTAR", "VSO", "BSTERPRE", "yrs_LgtAcce"]

    print(f"DBC files: {len(dbc_paths)}")
    print(f"Signals: {len(decoder.signal_infos)}")
    print(f"Log: {log_paths[0].name}")
    print(f"Frames: raw={stats.raw_frames} decoded={stats.decoded_frames} undecoded={stats.undecoded_frames}")
    print(f"Decoded values: {stats.decoded_values}")
    print(f"Channels: {', '.join(sorted(stats.channel_counts)) or 'none'}")
    print(f"Duration: {stats.duration_s:.3f}s")
    for name in wanted:
        matches = [info for info in store.signals if info.signal_name == name]
        counts = [len(store.get(info.key).times) for info in matches if store.get(info.key)]
        print(f"{name}: {sum(counts)} samples")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
