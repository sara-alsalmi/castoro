"""Minimal RFC 6902 JSON Patch (add, remove, replace, move, copy, test) with RFC 6901 pointers.

Pure function: apply_patch returns a new document; the input is never modified.
"""
from __future__ import annotations

import copy
from typing import Any


class PatchError(ValueError):
    pass


def escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def pointer(*tokens: Any) -> str:
    return "".join("/" + escape(str(t)) for t in tokens)


def _parse(path: str) -> list[str]:
    if path == "":
        return []
    if not path.startswith("/"):
        raise PatchError(f"invalid pointer '{path}'")
    return [t.replace("~1", "/").replace("~0", "~") for t in path[1:].split("/")]


def _walk(doc: Any, tokens: list[str]) -> Any:
    cur = doc
    for t in tokens:
        if isinstance(cur, list):
            if not t.isdigit() or int(t) >= len(cur):
                raise PatchError(f"index '{t}' out of range")
            cur = cur[int(t)]
        elif isinstance(cur, dict):
            if t not in cur:
                raise PatchError(f"member '{t}' not found")
            cur = cur[t]
        else:
            raise PatchError(f"cannot descend into scalar at '{t}'")
    return cur


def get(doc: Any, path: str) -> Any:
    return _walk(doc, _parse(path))


def _add(doc: Any, tokens: list[str], value: Any) -> Any:
    if not tokens:
        return value
    parent = _walk(doc, tokens[:-1])
    last = tokens[-1]
    if isinstance(parent, list):
        if last == "-":
            parent.append(value)
        elif last.isdigit() and int(last) <= len(parent):
            parent.insert(int(last), value)
        else:
            raise PatchError(f"bad array index '{last}'")
    elif isinstance(parent, dict):
        parent[last] = value
    else:
        raise PatchError("add target parent is not a container")
    return doc


def _remove(doc: Any, tokens: list[str]) -> Any:
    if not tokens:
        raise PatchError("cannot remove the whole document")
    parent = _walk(doc, tokens[:-1])
    last = tokens[-1]
    _walk(parent, [last])  # existence check
    if isinstance(parent, list):
        parent.pop(int(last))
    else:
        del parent[last]
    return doc


def apply_patch(doc: Any, patch: list[dict]) -> Any:
    """Apply all operations atomically (on a deep copy); raise PatchError on the first failure."""
    out = copy.deepcopy(doc)
    for i, op in enumerate(patch):
        kind = op.get("op")
        tokens = _parse(op["path"])
        try:
            if kind == "add":
                out = _add(out, tokens, copy.deepcopy(op["value"]))
            elif kind == "remove":
                out = _remove(out, tokens)
            elif kind == "replace":
                _walk(out, tokens)
                out = _remove(out, tokens) if tokens else out
                out = _add(out, tokens, copy.deepcopy(op["value"]))
            elif kind == "move":
                src = _parse(op["from"])
                val = copy.deepcopy(_walk(out, src))
                out = _add(_remove(out, src), tokens, val)
            elif kind == "copy":
                val = copy.deepcopy(_walk(out, _parse(op["from"])))
                out = _add(out, tokens, val)
            elif kind == "test":
                if _walk(out, tokens) != op["value"]:
                    raise PatchError(f"test failed at {op['path']}")
            else:
                raise PatchError(f"unknown op '{kind}'")
        except PatchError as exc:
            raise PatchError(f"op {i} ({kind} {op.get('path')}): {exc}") from exc
    return out
