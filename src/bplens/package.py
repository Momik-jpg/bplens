"""Reads the package summary, name map, import map and export map of a .uasset."""

from __future__ import annotations

from dataclasses import dataclass, field

from .reader import ParseError, Reader

PACKAGE_FILE_TAG = 0x9E2A83C1

# UE4 object versions
VER_UE4_OLDEST_LOADABLE_PACKAGE = 214
VER_UE4_PROPERTY_GUID_IN_PROPERTY_TAG = 503
VER_UE4_NAME_HASHES_SERIALIZED = 504
VER_UE4_ADDED_PACKAGE_SUMMARY_LOCALIZATION_ID = 516
VER_UE4_SERIALIZE_TEXT_IN_PACKAGES = 459
VER_UE4_TEMPLATEINDEX_IN_COOKED_EXPORTS = 508
VER_UE4_64BIT_EXPORTMAP_SERIALSIZES = 511
VER_UE4_NON_OUTER_PACKAGE_IMPORT = 520
VER_UE4_LOAD_FOR_EDITOR_GAME = 365
VER_UE4_COOKED_ASSETS_IN_EDITOR_SUPPORT = 485
VER_UE4_PRELOAD_DEPENDENCIES_IN_COOKED_EXPORTS = 507
VER_UE4_STRUCT_GUID_IN_PROPERTY_TAG = 441
VER_UE4_ADDED_SEARCHABLE_NAMES = 510
VER_UE4_ADDED_SOFT_OBJECT_PATH = 514

# UE5 object versions
VER_UE5_OPTIONAL_RESOURCES = 1003
VER_UE5_LARGE_WORLD_COORDINATES = 1004
VER_UE5_REMOVE_OBJECT_EXPORT_PACKAGE_GUID = 1005
VER_UE5_TRACK_OBJECT_EXPORT_IS_INHERITED = 1006
VER_UE5_FSOFTOBJECTPATH_REMOVE_ASSET_PATH_FNAMES = 1007
VER_UE5_ADD_SOFTOBJECTPATH_LIST = 1008
VER_UE5_SCRIPT_SERIALIZATION_OFFSET = 1010
VER_UE5_PROPERTY_TAG_EXTENSION = 1011
VER_UE5_PROPERTY_TAG_COMPLETE_TYPE_NAME = 1012
VER_UE5_METADATA_SERIALIZATION_OFFSET = 1014
VER_UE5_VERSE_CELLS = 1015
VER_UE5_PACKAGE_SAVED_HASH = 1016
VER_UE5_IMPORT_TYPE_HIERARCHIES = 1018

PKG_COOKED = 0x00000200
PKG_FILTER_EDITOR_ONLY = 0x80000000

# Best-effort mapping from object versions to engine releases, used only for display.
_UE5_RELEASES = [
    (1018, "5.7+"),
    (1017, "5.6"),
    (1013, "5.5"),
    (1012, "5.4"),
    (1009, "5.2-5.3"),
    (1008, "5.1"),
    (1004, "5.0"),
]


@dataclass
class Import:
    class_package: str
    class_name: str
    outer: int
    name: str


@dataclass
class Export:
    index: int  # 1-based package index
    class_index: int
    super_index: int
    outer: int
    name: str
    serial_offset: int
    serial_size: int
    class_name: str = ""
    obj: object = None  # parsed payload, filled in later


@dataclass
class Package:
    path: str
    data: bytes
    file_version_ue4: int = 0
    file_version_ue5: int = 0
    package_flags: int = 0
    saved_by: str = ""
    names: list[str] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    exports: list[Export] = field(default_factory=list)
    soft_object_paths: list[str] = field(default_factory=list)
    custom_versions: dict[str, int] = field(default_factory=dict)

    @property
    def text_dev_notes(self) -> bool:
        # FFortniteMainBranchObjectVersion::AddDevNotesToFText (UE 5.8)
        return self.custom_versions.get("86181d60844f64acded316aad6c7ea0d", -1) >= 260

    # -- version helpers ------------------------------------------------------
    @property
    def engine_label(self) -> str:
        if self.saved_by and self.saved_by.split(".")[0] in ("4", "5"):
            return self.saved_by.split("-")[0]
        if self.file_version_ue5:
            for ver, label in _UE5_RELEASES:
                if self.file_version_ue5 >= ver:
                    return label
            return "5.x"
        return "4.x"

    @property
    def is_cooked(self) -> bool:
        return bool(self.package_flags & (PKG_COOKED | PKG_FILTER_EDITOR_ONLY))

    def reader(self, pos: int = 0) -> Reader:
        return Reader(self.data, pos, self.names)

    # -- object references -----------------------------------------------------
    def ref_name(self, index: int) -> str:
        """Short object name for a package index (0 = None)."""
        if index > 0 and index <= len(self.exports):
            return self.exports[index - 1].name
        if index < 0 and -index <= len(self.imports):
            return self.imports[-index - 1].name
        return ""

    def ref_class(self, index: int) -> str:
        if index > 0 and index <= len(self.exports):
            return self.exports[index - 1].class_name
        if index < 0 and -index <= len(self.imports):
            return self.imports[-index - 1].class_name
        return ""

    def ref_path(self, index: int) -> str:
        """Full path like /Script/Engine.KismetSystemLibrary for an import."""
        parts = []
        seen = 0
        while index != 0 and seen < 32:
            seen += 1
            if index < 0 and -index <= len(self.imports):
                imp = self.imports[-index - 1]
                parts.append(imp.name)
                index = imp.outer
            elif index > 0 and index <= len(self.exports):
                exp = self.exports[index - 1]
                parts.append(exp.name)
                index = exp.outer
            else:
                break
        if not parts:
            return ""
        parts.reverse()
        if len(parts) == 1:
            return parts[0]
        return parts[0] + "." + ":".join(parts[1:])

    def export_by_index(self, index: int) -> Export | None:
        if 0 < index <= len(self.exports):
            return self.exports[index - 1]
        return None


def _read_engine_version(r: Reader) -> str:
    major, minor, patch = r.u16(), r.u16(), r.u16()
    changelist = r.u32()
    branch = r.fstring()
    return f"{major}.{minor}.{patch}-{changelist}+{branch}"


def read_package(path: str, data: bytes | None = None) -> Package:
    if data is None:
        with open(path, "rb") as fh:
            data = fh.read()
    pkg = Package(path=path, data=data)
    r = pkg.reader()
    if len(data) < 32:
        raise ParseError("file too small to be a .uasset")
    tag = r.u32()
    if tag != PACKAGE_FILE_TAG:
        if data[:40].startswith(b"version https://git-lfs.github.com/spec/"):
            raise ParseError("this is a Git LFS pointer, not the asset itself (run `git lfs pull` first)")
        raise ParseError("not an Unreal asset file (.uasset/.umap)")
    legacy = r.i32()
    if legacy > -3 or legacy < -9:
        raise ParseError(f"unsupported legacy file version {legacy}")
    if legacy != -4:
        r.i32()  # legacy UE3 version
    pkg.file_version_ue4 = r.i32()
    pkg.file_version_ue5 = r.i32() if legacy <= -8 else 0
    r.i32()  # licensee version
    ue4, ue5 = pkg.file_version_ue4, pkg.file_version_ue5
    if ue4 == 0 and ue5 == 0:
        raise ParseError(
            "unversioned (cooked) package: bplens reads editor assets from your project's Content folder"
        )
    if ue5 >= VER_UE5_PACKAGE_SAVED_HASH:
        r.skip(20)  # saved hash
        r.i32()  # total header size
    n_custom = r.i32()
    if n_custom < 0 or n_custom > 4096:
        raise ParseError("invalid custom version count")
    for _ in range(n_custom):
        key = r.raw(16).hex()
        pkg.custom_versions[key] = r.i32()
    if ue5 < VER_UE5_PACKAGE_SAVED_HASH:
        r.i32()  # total header size
    r.fstring()  # folder name
    pkg.package_flags = r.u32()
    if pkg.is_cooked:
        raise ParseError(
            "cooked package: bplens reads editor assets (Content folder), not cooked game files"
        )
    name_count, name_offset = r.i32(), r.i32()
    soft_count = soft_offset = 0
    if ue5 >= VER_UE5_ADD_SOFTOBJECTPATH_LIST:
        soft_count, soft_offset = r.i32(), r.i32()
    if ue4 >= VER_UE4_ADDED_PACKAGE_SUMMARY_LOCALIZATION_ID:
        r.fstring()
    if ue4 >= VER_UE4_SERIALIZE_TEXT_IN_PACKAGES:
        r.i32(), r.i32()
    export_count, export_offset = r.i32(), r.i32()
    import_count, import_offset = r.i32(), r.i32()
    # The rest of the summary is only needed for the engine version string.
    try:
        if ue5 >= VER_UE5_VERSE_CELLS:
            r.skip(16)
        if ue5 >= VER_UE5_METADATA_SERIALIZATION_OFFSET:
            r.i32()
        r.i32()  # depends offset
        r.i32(), r.i32()  # soft package references
        if ue4 >= VER_UE4_ADDED_SEARCHABLE_NAMES:
            r.i32()  # searchable names offset
        r.i32()  # thumbnail table offset
        if ue5 >= VER_UE5_IMPORT_TYPE_HIERARCHIES:
            r.i32(), r.i32()
        if ue5 < VER_UE5_PACKAGE_SAVED_HASH:
            r.guid()
        if ue4 >= 518:
            r.guid()  # persistent guid
        if 518 <= ue4 < VER_UE4_NON_OUTER_PACKAGE_IMPORT:
            r.guid()
        gens = r.i32()
        if 0 <= gens < 10000:
            r.skip(gens * 8)
            pkg.saved_by = _read_engine_version(r)
    except ParseError:
        pass

    for label, count, offset in (
        ("name", name_count, name_offset),
        ("import", import_count, import_offset),
        ("export", export_count, export_offset),
    ):
        if count < 0 or offset < 0 or offset > len(data) or count > len(data):
            raise ParseError(f"invalid {label} table")

    # Names
    r.pos = name_offset
    names = []
    for _ in range(name_count):
        names.append(r.fstring())
        if ue4 >= VER_UE4_NAME_HASHES_SERIALIZED:
            r.skip(4)
    pkg.names = names
    r.names = names

    # Soft object paths (UE 5.1+)
    if soft_count and soft_offset:
        r.pos = soft_offset
        try:
            for _ in range(soft_count):
                pkg.soft_object_paths.append(read_soft_object_path(r, ue4, ue5, None))
        except ParseError:
            pass

    # Imports
    r.pos = import_offset
    for _ in range(import_count):
        class_package = r.fname()
        class_name = r.fname()
        outer = r.i32()
        name = r.fname()
        if ue4 >= VER_UE4_NON_OUTER_PACKAGE_IMPORT:
            r.fname()
        if ue5 >= VER_UE5_OPTIONAL_RESOURCES:
            r.i32()
        pkg.imports.append(Import(class_package, class_name, outer, name))

    # Exports
    r.pos = export_offset
    for i in range(export_count):
        class_index = r.i32()
        super_index = r.i32()
        if ue4 >= VER_UE4_TEMPLATEINDEX_IN_COOKED_EXPORTS:
            r.i32()
        outer = r.i32()
        name = r.fname()
        r.u32()  # object flags
        if ue4 >= VER_UE4_64BIT_EXPORTMAP_SERIALSIZES:
            size, offset = r.i64(), r.i64()
        else:
            size, offset = r.i32(), r.i32()
        r.skip(12)  # forced export, not for client, not for server
        if ue5 < VER_UE5_REMOVE_OBJECT_EXPORT_PACKAGE_GUID:
            r.skip(16)
        if ue5 >= VER_UE5_TRACK_OBJECT_EXPORT_IS_INHERITED:
            r.i32()
        r.u32()  # package flags
        if ue4 >= VER_UE4_LOAD_FOR_EDITOR_GAME:
            r.i32()
        if ue4 >= VER_UE4_COOKED_ASSETS_IN_EDITOR_SUPPORT:
            r.i32()
        if ue5 >= VER_UE5_OPTIONAL_RESOURCES:
            r.i32()
        if ue4 >= VER_UE4_PRELOAD_DEPENDENCIES_IN_COOKED_EXPORTS:
            r.skip(20)
        if ue5 >= VER_UE5_SCRIPT_SERIALIZATION_OFFSET:
            r.skip(16)
        pkg.exports.append(Export(i + 1, class_index, super_index, outer, name, offset, size))

    for exp in pkg.exports:
        exp.class_name = pkg.ref_name(exp.class_index)
    return pkg


def read_soft_object_path(r: Reader, ue4: int, ue5: int, table: list[str] | None) -> str:
    if table:
        idx = r.i32()
        if 0 <= idx < len(table):
            return table[idx]
        raise ParseError("soft object path index out of range")
    if ue4 < VER_UE4_ADDED_SOFT_OBJECT_PATH:
        return r.fstring()
    first = r.fname()
    if ue5 >= VER_UE5_FSOFTOBJECTPATH_REMOVE_ASSET_PATH_FNAMES:
        asset = r.fname()
        path = "" if first == "None" else (first if asset == "None" else f"{first}.{asset}")
    else:
        path = "" if first == "None" else first
    sub = r.fstring()
    return f"{path}:{sub}" if sub else path
