from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import can

from can_decoder import MultiDbcDecoder, channel_key, channel_label
from signal_store import DecodeStats, SignalStore

ProgressCallback = Callable[[int, str], None]


@dataclass(frozen=True)
class ChannelInfo:
    key: str
    label: str
    frames: int


def load_blf_signals(
    blf_path: str | Path,
    decoder: MultiDbcDecoder,
    channel_filter_key: str | None = None,
    progress_callback: ProgressCallback | None = None,
) -> tuple[SignalStore, DecodeStats]:
    path = Path(blf_path)
    store = SignalStore()
    stats = DecodeStats()

    with can.LogReader(path) as reader:
        for index, message in enumerate(reader, start=1):
            timestamp = float(message.timestamp)
            if stats.start_timestamp is None:
                stats.start_timestamp = timestamp
            stats.end_timestamp = timestamp
            stats.raw_frames += 1

            raw_channel = getattr(message, "channel", None)
            current_key = channel_key(raw_channel)
            current_label = channel_label(raw_channel)
            stats.channel_counts[current_label] = stats.channel_counts.get(current_label, 0) + 1

            if channel_filter_key is not None and current_key != channel_filter_key:
                continue
            stats.selected_channel_frames += 1

            relative_time = timestamp - stats.start_timestamp
            decoded = decoder.decode_message(int(message.arbitration_id), message.data, current_label)
            if decoded:
                stats.decoded_frames += 1
                for item in decoded:
                    if store.append(item.info, relative_time, item.value, item.raw_value, item.frame_hex):
                        stats.decoded_values += 1
            else:
                stats.undecoded_frames += 1

            if progress_callback and index % 5000 == 0:
                progress_callback(index, f"Loaded {index:,} frames")

    if progress_callback:
        progress_callback(stats.raw_frames, f"Loaded {stats.raw_frames:,} frames")
    return store, stats


def list_default_blfs(root: str | Path) -> list[Path]:
    log_dir = Path(root) / "Log"
    if not log_dir.exists():
        return []
    return sorted(path for path in log_dir.iterdir() if path.is_file() and path.suffix.lower() in {".blf", ".asc"})


def list_default_logs(root: str | Path) -> list[Path]:
    return list_default_blfs(root)


def load_log_signals(
    log_path: str | Path,
    decoder: MultiDbcDecoder,
    channel_filter_key: str | None = None,
    progress_callback: ProgressCallback | None = None,
) -> tuple[SignalStore, DecodeStats]:
    return load_blf_signals(log_path, decoder, channel_filter_key, progress_callback)


def scan_blf_channels(blf_path: str | Path, progress_callback: ProgressCallback | None = None) -> list[ChannelInfo]:
    counts: dict[str, int] = {}
    labels: dict[str, str] = {}
    with can.LogReader(Path(blf_path)) as reader:
        for index, message in enumerate(reader, start=1):
            raw_channel = getattr(message, "channel", None)
            key = channel_key(raw_channel)
            counts[key] = counts.get(key, 0) + 1
            labels[key] = channel_label(raw_channel)
            if progress_callback and index % 20000 == 0:
                progress_callback(index, f"Scanned {index:,} frames")
    if progress_callback:
        progress_callback(sum(counts.values()), f"Found {len(counts)} channel(s)")
    return [
        ChannelInfo(key=key, label=labels[key], frames=counts[key])
        for key in sorted(counts, key=lambda item: labels[item])
    ]


def scan_log_channels(log_path: str | Path, progress_callback: ProgressCallback | None = None) -> list[ChannelInfo]:
    return scan_blf_channels(log_path, progress_callback)
