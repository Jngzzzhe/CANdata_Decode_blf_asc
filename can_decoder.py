from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import cantools

from signal_store import SignalInfo


@dataclass(frozen=True)
class DecodedSignal:
    info: SignalInfo
    value: object
    raw_value: object | None
    frame_hex: str


@dataclass
class DbcDatabase:
    path: Path
    database: object
    messages_by_frame_id: dict[int, object]


class MultiDbcDecoder:
    def __init__(self, dbc_paths: Iterable[str | Path]):
        self.databases: list[DbcDatabase] = []
        self.signal_infos: list[SignalInfo] = []
        self._signal_by_identity: dict[tuple[str, int, str], SignalInfo] = {}

        for dbc_path in dbc_paths:
            path = Path(dbc_path)
            database = cantools.database.load_file(path, strict=False)
            messages_by_frame_id = {int(message.frame_id): message for message in database.messages}
            dbc = DbcDatabase(path=path, database=database, messages_by_frame_id=messages_by_frame_id)
            self.databases.append(dbc)
            self._collect_signals(dbc)

    def _collect_signals(self, dbc: DbcDatabase) -> None:
        dbc_name = dbc.path.stem
        for message in dbc.database.messages:
            for signal in message.signals:
                info = SignalInfo(
                    key=_make_signal_key("", dbc_name, int(message.frame_id), message.name, signal.name),
                    channel="",
                    dbc_name=dbc_name,
                    message_name=message.name,
                    signal_name=signal.name,
                    frame_id=int(message.frame_id),
                    unit=signal.unit or "",
                )
                self.signal_infos.append(info)
                self._signal_by_identity[(dbc_name, int(message.frame_id), signal.name)] = info

    def decode_message(self, frame_id: int, data: bytes | bytearray, channel_label: str) -> list[DecodedSignal]:
        decoded_signals: list[DecodedSignal] = []
        payload = bytes(data)
        frame_hex = payload.hex(" ").upper()

        for dbc in self.databases:
            message = dbc.messages_by_frame_id.get(frame_id)
            if message is None:
                continue
            try:
                values = _decode_with_compat(dbc.database, message, frame_id, payload, scaling=True)
            except Exception:
                continue
            try:
                raw_values = _decode_with_compat(dbc.database, message, frame_id, payload, scaling=False)
            except Exception:
                raw_values = {}

            dbc_name = dbc.path.stem
            for signal_name, value in values.items():
                base_info = self._signal_by_identity.get((dbc_name, frame_id, signal_name))
                if base_info is None:
                    continue
                info = SignalInfo(
                    key=_make_signal_key(
                        channel_label,
                        dbc_name,
                        frame_id,
                        base_info.message_name,
                        signal_name,
                    ),
                    channel=channel_label,
                    dbc_name=dbc_name,
                    message_name=base_info.message_name,
                    signal_name=signal_name,
                    frame_id=frame_id,
                    unit=base_info.unit,
                )
                decoded_signals.append(
                    DecodedSignal(
                        info=info,
                        value=value,
                        raw_value=raw_values.get(signal_name),
                        frame_hex=frame_hex,
                    )
                )
        return decoded_signals


def discover_default_dbcs(root: str | Path) -> list[Path]:
    dbc_dir = Path(root) / "DBC"
    if not dbc_dir.exists():
        return []
    return sorted(dbc_dir.glob("*.dbc"))


def channel_key(channel: object) -> str:
    if channel is None or channel == "":
        return "none:"
    return f"{type(channel).__name__}:{channel}"


def channel_label(channel: object) -> str:
    if channel is None or channel == "":
        return "CH unknown"
    if isinstance(channel, int):
        return f"CH {channel + 1}"
    if isinstance(channel, str) and channel.isdigit():
        return f"CH {int(channel) + 1}"
    return f"CH {channel}"


def _decode_with_compat(database: object, message: object, frame_id: int, payload: bytes, scaling: bool) -> dict:
    length = getattr(message, "length", len(payload))
    attempts = [payload]
    if len(payload) != length:
        attempts.append(payload[:length])

    last_error: Exception | None = None
    for data in attempts:
        try:
            return database.decode_message(
                frame_id,
                data,
                decode_choices=False,
                scaling=scaling,
                allow_truncated=False,
                allow_excess=True,
            )
        except TypeError as exc:
            last_error = exc
            try:
                return database.decode_message(
                    frame_id,
                    data,
                    decode_choices=False,
                    scaling=scaling,
                    allow_truncated=False,
                )
            except Exception as inner_exc:
                last_error = inner_exc
        except Exception as exc:
            last_error = exc
    if last_error:
        raise last_error
    return {}


def _make_signal_key(channel: str, dbc_name: str, frame_id: int, message_name: str, signal_name: str) -> str:
    return f"{channel}|{dbc_name}|0x{frame_id:X}|{message_name}|{signal_name}"
