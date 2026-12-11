"""Little-endian binary reader for Unreal package files."""

from __future__ import annotations

import struct


class ParseError(Exception):
    """Raised when bytes do not match the expected Unreal layout."""


_I8 = struct.Struct("<b")
_U8 = struct.Struct("<B")
_I16 = struct.Struct("<h")
_U16 = struct.Struct("<H")
_I32 = struct.Struct("<i")
_U32 = struct.Struct("<I")
_I64 = struct.Struct("<q")
_U64 = struct.Struct("<Q")
_F32 = struct.Struct("<f")
_F64 = struct.Struct("<d")


class Reader:
    __slots__ = ("data", "pos", "names")

    def __init__(self, data: bytes, pos: int = 0, names: list[str] | None = None):
        self.data = data
        self.pos = pos
        self.names = names or []

    # -- primitives -------------------------------------------------------
    def _unpack(self, s: struct.Struct):
        end = self.pos + s.size
        if end > len(self.data):
            raise ParseError(f"unexpected end of data at offset {self.pos}")
        (value,) = s.unpack_from(self.data, self.pos)
        self.pos = end
        return value

    def i8(self) -> int:
        return self._unpack(_I8)

    def u8(self) -> int:
        return self._unpack(_U8)

    def i16(self) -> int:
        return self._unpack(_I16)

    def u16(self) -> int:
        return self._unpack(_U16)

    def i32(self) -> int:
        return self._unpack(_I32)

    def u32(self) -> int:
        return self._unpack(_U32)

    def i64(self) -> int:
        return self._unpack(_I64)

    def u64(self) -> int:
        return self._unpack(_U64)

    def f32(self) -> float:
        return self._unpack(_F32)

    def f64(self) -> float:
        return self._unpack(_F64)

    def bool32(self) -> bool:
        v = self.i32()
        if v not in (0, 1):
            raise ParseError(f"invalid bool {v} at offset {self.pos - 4}")
        return v == 1

    def raw(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise ParseError(f"cannot read {n} bytes at offset {self.pos}")
        b = self.data[self.pos : self.pos + n]
        self.pos += n
        return b

    def skip(self, n: int) -> None:
        self.raw(n)

    def guid(self) -> str:
        a, b, c, d = struct.unpack_from("<IIII", self.raw(16))
        return f"{a:08X}{b:08X}{c:08X}{d:08X}"

    def fstring(self) -> str:
        n = self.i32()
        if n == 0:
            return ""
        if n > 0:
            if n > 1 << 20:
                raise ParseError(f"string too long ({n}) at offset {self.pos - 4}")
            b = self.raw(n)
            if b[-1:] != b"\x00":
                raise ParseError(f"unterminated string at offset {self.pos - n}")
            return b[:-1].decode("latin-1")
        n = -n
        if n > 1 << 20:
            raise ParseError(f"string too long ({n}) at offset {self.pos - 4}")
        b = self.raw(n * 2)
        if b[-2:] != b"\x00\x00":
            raise ParseError(f"unterminated string at offset {self.pos - 2 * n}")
        return b[:-2].decode("utf-16-le", errors="replace")

    def fname(self) -> str:
        idx = self.i32()
        num = self.i32()
        if idx < 0 or idx >= len(self.names) or num < 0:
            raise ParseError(f"invalid name index {idx} at offset {self.pos - 8}")
        base = self.names[idx]
        return f"{base}_{num - 1}" if num > 0 else base

    def peek_fname_is_none(self) -> bool:
        save = self.pos
        try:
            return self.fname() == "None"
        except ParseError:
            return False
        finally:
            self.pos = save
