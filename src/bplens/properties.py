"""Tagged property stream reader (UE 4.x through 5.7+).

Values are decoded into plain Python objects. Anything that is not needed to
render a Blueprint is skipped using the size recorded in the property tag, so
an unknown type never derails the rest of the export.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .package import (
    VER_UE4_PROPERTY_GUID_IN_PROPERTY_TAG,
    VER_UE4_STRUCT_GUID_IN_PROPERTY_TAG,
    VER_UE5_LARGE_WORLD_COORDINATES,
    VER_UE5_PROPERTY_TAG_COMPLETE_TYPE_NAME,
    VER_UE5_PROPERTY_TAG_EXTENSION,
    Package,
    read_soft_object_path,
)
from .reader import ParseError, Reader

TAG_HAS_ARRAY_INDEX = 0x01
TAG_HAS_PROPERTY_GUID = 0x02
TAG_HAS_PROPERTY_EXTENSIONS = 0x04
TAG_BINARY_OR_NATIVE = 0x08
TAG_BOOL_TRUE = 0x10


@dataclass(frozen=True)
class Ref:
    """Reference to another object in the package (export > 0, import < 0)."""

    index: int

    def __bool__(self) -> bool:
        return self.index != 0


@dataclass
class TypeName:
    name: str
    inner: list["TypeName"] = field(default_factory=list)

    def arg(self, i: int) -> str:
        return self.inner[i].name if i < len(self.inner) else ""


@dataclass
class Raw:
    """Undecoded struct or value payload."""

    type: str
    size: int


# Structs serialized natively (not as tagged property lists).
_NATIVE_STRUCTS = {
    "Guid", "Vector", "Vector2D", "Vector4", "Rotator", "Quat", "LinearColor", "Color",
    "IntPoint", "IntVector", "Box", "Box2D", "Plane", "Matrix", "Transform",
    "DateTime", "Timespan", "FrameNumber", "SoftObjectPath", "SoftClassPath",
    "GameplayTagContainer", "GameplayTag", "PerPlatformFloat", "PerPlatformInt",
    "PerPlatformBool", "EdGraphPinType", "UniqueNetIdRepl", "RichCurveKey",
    "FloatRange", "Int32Range", "NavAgentSelector", "FontData", "SoftObjectPtr",
    "Vector3f", "Vector3d", "Vector2f", "Rotator3f", "Rotator3d", "Quat4f", "Quat4d",
    "Box3f", "Box3d", "MovieSceneFrameRange", "FrameRate",
}


class PropertyReader:
    def __init__(self, pkg: Package):
        self.pkg = pkg
        self.ue4 = pkg.file_version_ue4
        self.ue5 = pkg.file_version_ue5
        self.complete_types = self.ue5 >= VER_UE5_PROPERTY_TAG_COMPLETE_TYPE_NAME
        self.lwc = self.ue5 >= VER_UE5_LARGE_WORLD_COORDINATES

    # -- tag stream -------------------------------------------------------------
    def read_tagged(self, r: Reader, end: int, depth: int = 0) -> dict:
        """Read properties until the terminating None. Returns name -> value."""
        props: dict = {}
        if depth > 16:
            raise ParseError("property nesting too deep")
        while r.pos < end:
            name = r.fname()
            if name == "None":
                return props
            if self.complete_types:
                tname = self._read_type_name(r, 0)
                size = r.i32()
                flags = r.u8()
                array_index = r.i32() if flags & TAG_HAS_ARRAY_INDEX else 0
                if flags & TAG_HAS_PROPERTY_GUID:
                    r.skip(16)
                if flags & TAG_HAS_PROPERTY_EXTENSIONS:
                    ext = r.u8()
                    if ext & 0x02:
                        r.skip(2)
                bool_val = bool(flags & TAG_BOOL_TRUE)
                native = bool(flags & TAG_BINARY_OR_NATIVE)
            else:
                tname, size, array_index, bool_val = self._read_legacy_tag(r)
                native = None
            if size < 0 or r.pos + size > len(r.data):
                raise ParseError(f"bad size for property {name}")
            start = r.pos
            value_end = start + size
            try:
                value = self._read_value(r, tname, size, value_end, bool_val, native, depth, top=True)
            except ParseError:
                value = Raw(tname.name, size)
            r.pos = value_end
            if array_index:
                existing = props.get(name)
                if not isinstance(existing, _Indexed):
                    existing = _Indexed([existing] if name in props else [])
                    props[name] = existing
                existing.append(value)
            else:
                props[name] = value
        return props

    def _read_type_name(self, r: Reader, depth: int) -> TypeName:
        if depth > 8:
            raise ParseError("type name too deep")
        name = r.fname()
        count = r.i32()
        if count < 0 or count > 8:
            raise ParseError("bad type name")
        return TypeName(name, [self._read_type_name(r, depth + 1) for _ in range(count)])

    def _read_legacy_tag(self, r: Reader):
        type_name = r.fname()
        size = r.i32()
        array_index = r.i32()
        t = TypeName(type_name)
        bool_val = False
        if type_name == "StructProperty":
            t.inner.append(TypeName(r.fname()))
            if self.ue4 >= VER_UE4_STRUCT_GUID_IN_PROPERTY_TAG:
                r.skip(16)
        elif type_name == "BoolProperty":
            bool_val = r.u8() != 0
        elif type_name in ("ByteProperty", "EnumProperty"):
            t.inner.append(TypeName(r.fname()))
        elif type_name in ("ArrayProperty", "SetProperty", "OptionalProperty"):
            t.inner.append(TypeName(r.fname()))
        elif type_name == "MapProperty":
            t.inner.append(TypeName(r.fname()))
            t.inner.append(TypeName(r.fname()))
        if self.ue4 >= VER_UE4_PROPERTY_GUID_IN_PROPERTY_TAG:
            if r.u8():
                r.skip(16)
        if self.ue5 >= VER_UE5_PROPERTY_TAG_EXTENSION:
            ext = r.u8()
            if ext & 0x02:
                r.skip(2)
        return t, size, array_index, bool_val

    # -- values -------------------------------------------------------------------
    def _read_value(self, r, t: TypeName, size, end, bool_val, native, depth, top=False):
        n = t.name
        if n == "BoolProperty":
            if top:
                return bool_val
            return r.u8() != 0
        if n in ("IntProperty", "UInt32Property"):
            return r.i32() if n == "IntProperty" else r.u32()
        if n == "FloatProperty":
            return round(r.f32(), 6)
        if n == "DoubleProperty":
            return round(r.f64(), 9)
        if n in ("Int64Property", "UInt64Property"):
            return r.i64()
        if n in ("Int16Property", "UInt16Property"):
            return r.i16()
        if n == "Int8Property":
            return r.i8()
        if n == "NameProperty":
            return r.fname()
        if n == "StrProperty":
            return r.fstring()
        if n == "TextProperty":
            return read_text(r, 0, True, self.pkg.text_dev_notes)
        if n in ("ObjectProperty", "ClassProperty", "InterfaceProperty", "WeakObjectProperty",
                 "LazyObjectProperty"):
            if n == "LazyObjectProperty":
                return r.guid()
            return Ref(r.i32())
        if n in ("SoftObjectProperty", "SoftClassProperty"):
            return read_soft_object_path(r, self.ue4, self.ue5, self.pkg.soft_object_paths)
        if n == "ByteProperty":
            if top and size == 8:
                return r.fname()
            return r.u8()
        if n == "EnumProperty":
            return r.fname()
        if n == "StructProperty":
            return self._read_struct(r, t.arg(0), end, native, depth)
        if n == "ArrayProperty":
            return self._read_array(r, t, end, depth)
        if n == "SetProperty":
            inner = t.inner[0] if t.inner else TypeName("")
            if inner.name == "StructProperty":
                raise ParseError("sets of structs are not decoded")
            removed = r.i32()
            if removed < 0 or removed > 1 << 16:
                raise ParseError("bad set")
            for _ in range(removed):
                self._read_value(r, inner, 0, end, False, None, depth)
            return self._read_array(r, t, end, depth)
        if n in ("DelegateProperty",):
            obj = r.i32()
            return (Ref(obj), r.fname())
        raise ParseError(f"unsupported property type {n}")

    def _read_struct(self, r: Reader, struct: str, end: int, native, depth):
        if struct == "Guid":
            return r.guid()
        if struct in ("Vector", "Rotator", "Vector2D", "Vector4", "Quat"):
            count = {"Vector": 3, "Rotator": 3, "Vector2D": 2, "Vector4": 4, "Quat": 4}[struct]
            fn = r.f64 if self.lwc else r.f32
            return tuple(round(fn(), 4) for _ in range(count))
        if struct == "LinearColor":
            return tuple(round(r.f32(), 4) for _ in range(4))
        if struct == "Color":
            b, g, rr, a = r.u8(), r.u8(), r.u8(), r.u8()
            return (rr, g, b, a)
        if struct == "IntPoint":
            return (r.i32(), r.i32())
        if struct == "EdGraphPinType":
            from .pins import read_pin_type

            save = r.pos
            if not self.ue5 and self.ue4 < VER_UE4_LAST_STRING_PIN_TYPE:
                # Older engines store the pin category as strings.
                legacy = _read_string_pin_type(r, end)
                if legacy is not None:
                    return legacy
                r.pos = save
            for single in ((True, False) if self.ue5 else (False,)):
                r.pos = save
                try:
                    t = read_pin_type(r, self.pkg, ue5_layout=single)
                except ParseError:
                    continue
                if r.pos == end:
                    return t
            r.pos = end
            return Raw(struct, end - save)
        if struct in ("SoftObjectPath", "SoftClassPath"):
            return read_soft_object_path(r, self.ue4, self.ue5, self.pkg.soft_object_paths)
        if native is True or (native is None and struct in _NATIVE_STRUCTS):
            size = end - r.pos
            r.pos = end
            return Raw(struct, size)
        return self.read_tagged(r, end, depth + 1)

    def _read_array(self, r: Reader, t: TypeName, end: int, depth):
        count = r.i32()
        if count < 0 or count > 1 << 20:
            raise ParseError("bad array count")
        inner = t.inner[0] if t.inner else TypeName("")
        if inner.name == "StructProperty":
            struct = inner.arg(0)
            native = None
            if not self.complete_types and self.ue4 >= VER_UE4_INNER_ARRAY_TAG_INFO:
                # Legacy layout repeats a full tag for the inner struct.
                r.fname()
                r.fname()
                r.i64()  # size + array index
                struct = r.fname()
                if self.ue4 >= VER_UE4_STRUCT_GUID_IN_PROPERTY_TAG:
                    r.skip(16)
                if self.ue4 >= VER_UE4_PROPERTY_GUID_IN_PROPERTY_TAG and r.u8():
                    r.skip(16)
                if self.ue5 >= VER_UE5_PROPERTY_TAG_EXTENSION:
                    ext = r.u8()
                    if ext & 0x02:
                        r.skip(2)
            out = []
            for _ in range(count):
                out.append(self._read_struct(r, struct, end, native, depth))
            return out
        out = []
        for _ in range(count):
            out.append(self._read_value(r, inner, 0, end, False, None, depth))
        return out


# Up to about UE 4.18 FEdGraphPinType keeps its category as FString instead of FName.
VER_UE4_LAST_STRING_PIN_TYPE = 516
# Before this version an array of structs has no inner tag naming the struct.
VER_UE4_INNER_ARRAY_TAG_INFO = 500


def _read_string_pin_type(r: Reader, end: int):
    """FEdGraphPinType as written by old engines (categories as strings, bIsArray flag).

    Returns None when the bytes do not look like one, so the caller can try the
    newer layout."""
    from .pins import PinType

    start = r.pos
    for member_ref, const in ((True, True), (False, True), (False, False)):
        r.pos = start
        try:
            t = PinType(category=r.fstring(), subcategory=r.fstring(), sub_object=r.i32())
            if not t.category or not t.category.isprintable() or len(t.category) > 64:
                raise ParseError("not a pin category")
            t.container = 1 if r.bool32() else 0
            t.is_reference = r.bool32()
            r.bool32()  # weak pointer
            if member_ref:
                r.i32()
                r.fname()
                r.skip(16)
            if const:
                t.is_const = r.bool32()
        except ParseError:
            continue
        if r.pos == end or r.pos < end and member_ref and const:
            return t
    r.pos = start
    return None


class _Indexed(list):
    """Static array property (several values with ArrayIndex)."""


TEXT_FLAG_CULTURE_INVARIANT = 1 << 1


def read_text(r: Reader, depth: int = 0, invariant_flag: bool = True, dev_notes: bool = False) -> str:
    """Read an FText and return its source string (best effort)."""
    if depth > 16:
        raise ParseError("text nesting too deep")
    r.i32()  # flags
    history = r.i8()
    if history == -1:
        if not invariant_flag:
            return ""
        has = r.i32()
        return r.fstring() if has else ""
    if history == 0:
        r.fstring()  # namespace
        r.fstring()  # key
        source = r.fstring()
        if dev_notes:
            r.fstring()
        return source
    if history in (1, 2):
        fmt = read_text(r, depth + 1, invariant_flag, dev_notes)
        n = r.i32()
        if n < 0 or n > 256:
            raise ParseError("bad text format args")
        args = {}
        for i in range(n):
            key = r.fstring() if history == 1 else str(i)
            kind = r.u8()
            if kind == 0:
                val = str(r.i64())
            elif kind == 1:
                val = str(r.u64())
            elif kind == 2:
                val = str(r.f32())
            elif kind == 3:
                val = str(r.f64())
            elif kind == 4:
                val = read_text(r, depth + 1, invariant_flag, dev_notes)
            else:
                raise ParseError("unsupported text format argument")
            args[key] = val
        for k, v in args.items():
            fmt = fmt.replace("{" + k + "}", v)
        return fmt
    if history == 11:
        table = r.fname()
        key = r.fstring()
        return f"{table}:{key}"
    raise ParseError(f"unsupported FText history {history}")
