"""Read text buffers from the workspace shape verified in Sublime Text build 4215."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat


MAX_WORKSPACE_BYTES = 16 * 1024 * 1024
MAX_WORKSPACE_BUFFERS = 2048
_MAX_SIZE = 2**63 - 1


@dataclass(frozen=True)
class Buffer:
    identity: str
    title: str
    body: str | None
    size: int
    path: str | None
    digest: str


@dataclass(frozen=True)
class Workspace:
    identity: str
    buffers: tuple[Buffer, ...]


def _read_workspace(path: str) -> bytes:
    # A FIFO can block on open even before fstat can reject it.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Choose a regular file for the Sublime workspace.")
        if info.st_size > MAX_WORKSPACE_BYTES:
            raise ValueError(f"Workspace exceeds the size limit of {MAX_WORKSPACE_BYTES} bytes.")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(MAX_WORKSPACE_BYTES + 1)
        if len(raw) > MAX_WORKSPACE_BYTES:
            raise ValueError(f"Workspace exceeds the size limit of {MAX_WORKSPACE_BYTES} bytes.")
        return raw
    finally:
        os.close(fd)


def _parse_int(value: str) -> int:
    if len(value.lstrip("-")) > 20:  # A 64-bit integer has at most 20 decimal digits.
        raise ValueError("Workspace JSON contains an oversized integer.")
    return int(value)


def _reject_constant(value: str) -> None:
    raise ValueError(f"Workspace JSON contains an invalid number ({value}).")


def _utf8(value: str, field: str) -> bytes:
    if "\0" in value:
        raise ValueError(f"Workspace {field} contains a NUL character.")
    try:
        return value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"Workspace {field} contains invalid Unicode.") from exc


def _size(value: object, field: str) -> int:
    if type(value) is not int or not 0 <= value <= _MAX_SIZE:
        raise ValueError(f"Workspace has an invalid {field}.")
    return value


def _parse_buffers(records: list) -> tuple[Buffer, ...]:
    occurrences: Counter[str] = Counter()
    buffers = []
    for index, record in enumerate(records):
        if not isinstance(record, dict) or not isinstance(record.get("settings"), dict):
            raise ValueError(f"Workspace buffer {index + 1} has unsupported settings.")
        settings = record["settings"]
        if "buffer_size" in settings:
            _size(settings["buffer_size"], "buffer_size")

        path = None
        title = f"Untitled buffer {index + 1}"
        if "name" in settings:
            name = settings["name"]
            if not isinstance(name, str):
                raise ValueError(f"Workspace buffer {index + 1} has an invalid name.")
            _utf8(name, "buffer name")
            title = name or title
        identity = f"untitled:{index}"
        size = 0
        if "file" in record:
            path = record["file"]
            if not isinstance(path, str) or not path:
                raise ValueError(f"Workspace buffer {index + 1} has an invalid file path.")
            _utf8(path, "file path")
            size = _size(record.get("file_size"), "file_size")
            title = Path(path).name or path
            identity = f"file:{occurrences[path]}:{path}"
            occurrences[path] += 1

        body = None
        digest = ""
        if "contents" in record:
            body = record["contents"]
            if not isinstance(body, str):
                raise ValueError(f"Workspace buffer {index + 1} has non-text contents.")
            encoded = _utf8(body, "contents")
            size = len(encoded)
            digest = sha256(encoded).hexdigest()
        elif path is None:
            raise ValueError(f"Workspace buffer {index + 1} has no file or embedded contents.")

        buffers.append(Buffer(identity, title, body, size, path, digest))
    return tuple(buffers)


def _validate_sheets(groups: list, buffers: tuple[Buffer, ...]) -> None:
    referenced = set()
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("sheets"), list):
            raise ValueError("Workspace group has an unsupported sheet layout.")
        for sheet in group["sheets"]:
            if not isinstance(sheet, dict) or sheet.get("type") != "text":
                raise ValueError("Workspace contains a sheet outside the supported text sheet format.")
            index = sheet.get("buffer")
            if type(index) is not int or not 0 <= index < len(buffers):
                raise ValueError("Workspace sheet has an invalid buffer index.")
            if sheet.get("file") != buffers[index].path:
                raise ValueError("Workspace sheet and buffer file paths differ.")
            referenced.add(index)
    if len(referenced) != len(buffers):
        raise ValueError("Workspace contains a buffer without a corresponding text sheet.")


def load_workspace(path: str | os.PathLike[str]) -> Workspace:
    """Read one selected workspace, preserving embedded text and file labels."""
    identity = os.path.realpath(path, strict=True)
    _utf8(identity, "path")
    raw = _read_workspace(identity)
    try:
        document = json.loads(raw.decode("utf-8"), parse_int=_parse_int, parse_constant=_reject_constant)
    except UnicodeDecodeError as exc:
        raise ValueError("Workspace file is not valid UTF-8.") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Workspace contains invalid JSON at line {exc.lineno}.") from exc
    except RecursionError as exc:
        raise ValueError("Workspace JSON is too deeply nested.") from exc

    if (
        not isinstance(document, dict)
        or not isinstance(document.get("buffers"), list)
        or not isinstance(document.get("groups"), list)
    ):
        raise ValueError("Unsupported workspace shape. Expected Sublime text buffers and sheet groups.")
    records = document["buffers"]
    if len(records) > MAX_WORKSPACE_BUFFERS:
        raise ValueError(f"Workspace exceeds the {MAX_WORKSPACE_BUFFERS} buffer limit.")
    buffers = _parse_buffers(records)
    _validate_sheets(document["groups"], buffers)
    return Workspace(identity, buffers)
