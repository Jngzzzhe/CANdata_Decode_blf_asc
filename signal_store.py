from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import csv
import math


@dataclass(frozen=True)
class SignalInfo:
    key: str
    channel: str
    dbc_name: str
    message_name: str
    signal_name: str
    frame_id: int
    unit: str

    @property
    def display_name(self) -> str:
        unit = f" [{self.unit}]" if self.unit else ""
        return f"{self.dbc_name} / {self.message_name} / {self.signal_name}{unit}"


@dataclass
class SignalSeries:
    info: SignalInfo
    times: list[float] = field(default_factory=list)
    values: list[float] = field(default_factory=list)
    raw_values: list[object] = field(default_factory=list)
    frame_hex_values: list[str] = field(default_factory=list)

    def append(
        self,
        time_s: float,
        value: object,
        raw_value: object | None = None,
        frame_hex: str = "",
    ) -> bool:
        number = _to_float(value)
        if number is None:
            return False
        self.times.append(time_s)
        self.values.append(number)
        self.raw_values.append(raw_value)
        self.frame_hex_values.append(frame_hex)
        return True


@dataclass
class DecodeStats:
    raw_frames: int = 0
    selected_channel_frames: int = 0
    decoded_frames: int = 0
    undecoded_frames: int = 0
    decoded_values: int = 0
    decode_errors: int = 0
    channel_counts: dict[str, int] = field(default_factory=dict)
    start_timestamp: float | None = None
    end_timestamp: float | None = None

    @property
    def duration_s(self) -> float:
        if self.start_timestamp is None or self.end_timestamp is None:
            return 0.0
        return max(0.0, self.end_timestamp - self.start_timestamp)


class SignalStore:
    def __init__(self) -> None:
        self._series: dict[str, SignalSeries] = {}

    @property
    def signals(self) -> list[SignalInfo]:
        return sorted(
            (series.info for series in self._series.values() if series.times),
            key=lambda info: (
                info.channel.lower(),
                info.dbc_name.lower(),
                info.message_name.lower(),
                info.signal_name.lower(),
            ),
        )

    def append(
        self,
        info: SignalInfo,
        time_s: float,
        value: object,
        raw_value: object | None = None,
        frame_hex: str = "",
    ) -> bool:
        series = self._series.get(info.key)
        if series is None:
            series = SignalSeries(info=info)
            self._series[info.key] = series
        return series.append(time_s, value, raw_value, frame_hex)

    def get(self, key: str) -> SignalSeries | None:
        return self._series.get(key)

    def has_data(self, key: str) -> bool:
        series = self._series.get(key)
        return bool(series and series.times)

    def export_csv(self, keys: Iterable[str], output_path: str | Path) -> None:
        selected = [self._series[key] for key in keys if key in self._series and self._series[key].times]
        with Path(output_path).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                [
                    "channel",
                    "signal",
                    "time_s",
                    "decoded_value",
                    "raw_value",
                    "frame_data_hex",
                    "unit",
                    "dbc",
                    "message",
                    "frame_id_hex",
                ]
            )
            for series in selected:
                info = series.info
                for index, (time_s, value) in enumerate(zip(series.times, series.values)):
                    writer.writerow(
                        [
                            info.channel,
                            info.signal_name,
                            f"{time_s:.6f}",
                            value,
                            series.raw_values[index] if index < len(series.raw_values) else "",
                            series.frame_hex_values[index] if index < len(series.frame_hex_values) else "",
                            info.unit,
                            info.dbc_name,
                            info.message_name,
                            f"0x{info.frame_id:X}",
                        ]
                    )


def _to_float(value: object) -> float | None:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    return None
