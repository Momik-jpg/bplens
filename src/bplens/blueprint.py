"""High-level Blueprint model built from a parsed package."""

from __future__ import annotations

from dataclasses import dataclass, field

from .package import Package, read_package
from .pins import Pin, PinType, read_node_pins
from .properties import PropertyReader, Raw, Ref
from .reader import ParseError

GRAPH_LISTS = (
    ("UbergraphPages", "event"),
    ("FunctionGraphs", "function"),
    ("MacroGraphs", "macro"),
    ("DelegateSignatureGraphs", "delegate"),
)


@dataclass
class Node:
    index: int
    name: str
    cls: str
    props: dict
    pins: list[Pin] = field(default_factory=list)
    pins_ok: bool = True

    @property
    def pos(self) -> tuple[int, int]:
        return (int(self.props.get("NodePosX", 0) or 0), int(self.props.get("NodePosY", 0) or 0))

    @property
    def comment(self) -> str:
        c = self.props.get("NodeComment", "")
        return c if isinstance(c, str) else ""

    def pin(self, pid: str) -> Pin | None:
        for p in self.pins:
            if p.id == pid:
                return p
        return None


@dataclass
class Graph:
    name: str
    kind: str  # event / function / macro / delegate / interface / other
    nodes: list[Node] = field(default_factory=list)


@dataclass
class Variable:
    name: str
    type: PinType | None
    default: str = ""
    category: str = ""
    flags: int = 0
    replication: str = ""
    rep_notify: str = ""
    tooltip: str = ""


@dataclass
class Component:
    name: str
    cls: str
    children: list["Component"] = field(default_factory=list)
    parent: str = ""


@dataclass
class Blueprint:
    path: str
    name: str
    asset_class: str
    parent: str
    engine: str
    pkg: Package
    variables: list[Variable] = field(default_factory=list)
    components: list[Component] = field(default_factory=list)
    interfaces: list[str] = field(default_factory=list)
    graphs: list[Graph] = field(default_factory=list)
    nodes_by_index: dict[int, Node] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def ref_name(self, ref) -> str:
        if isinstance(ref, Ref):
            ref = ref.index
        if not isinstance(ref, int):
            return ""
        return self.pkg.ref_name(ref)


class NotABlueprint(Exception):
    pass


def _read_export_props(pkg: Package, pr: PropertyReader, exp) -> tuple[dict, int]:
    r = pkg.reader(exp.serial_offset)
    end = exp.serial_offset + exp.serial_size
    if end > len(pkg.data):
        raise ParseError("export data past end of file")
    if pkg.file_version_ue5 >= 1011:
        # EClassSerializationControlExtension precedes the tagged properties.
        control = r.u8()
        if control & 0x02:
            r.u8()
    props = pr.read_tagged(r, end)
    return props, r.pos


def _refs(value) -> list[int]:
    if isinstance(value, list):
        return [v.index for v in value if isinstance(v, Ref) and v.index]
    return []


def load(path: str, data: bytes | None = None) -> Blueprint:
    pkg = read_package(path, data)
    pr = PropertyReader(pkg)

    bp_export = None
    for exp in pkg.exports:
        if exp.outer == 0 and exp.class_name.endswith("Blueprint") and "Generated" not in exp.class_name:
            bp_export = exp
            break
    if bp_export is None:
        kinds = sorted({e.class_name for e in pkg.exports if e.outer == 0})
        raise NotABlueprint(f"no Blueprint in package (top-level: {', '.join(kinds) or 'none'})")

    cache: dict[int, tuple[dict, int]] = {}

    def props_of(index: int) -> dict:
        if index not in cache:
            exp = pkg.export_by_index(index)
            if exp is None:
                cache[index] = ({}, 0)
            else:
                try:
                    cache[index] = _read_export_props(pkg, pr, exp)
                except ParseError as e:
                    bp.warnings.append(f"{exp.name}: {e}")
                    cache[index] = ({}, 0)
        return cache[index][0]

    bp_props_holder: dict = {}
    bp = Blueprint(
        path=path,
        name=bp_export.name,
        asset_class=bp_export.class_name,
        parent="",
        engine=pkg.engine_label,
        pkg=pkg,
    )
    bp_props_holder = props_of(bp_export.index)
    parent = bp_props_holder.get("ParentClass")
    if isinstance(parent, Ref):
        bp.parent = pkg.ref_name(parent.index)
    if bp.parent.endswith("_C"):
        bp.parent = bp.parent[:-2]

    # Variables
    for v in bp_props_holder.get("NewVariables", []) or []:
        if not isinstance(v, dict):
            continue
        vt = v.get("VarType")
        flags = v.get("PropertyFlags", 0)
        bp.variables.append(
            Variable(
                name=str(v.get("VarName", "?")),
                type=vt if isinstance(vt, PinType) else None,
                default=v.get("DefaultValue", "") if isinstance(v.get("DefaultValue"), str) else "",
                category=v.get("Category", "") if isinstance(v.get("Category"), str) else "",
                flags=flags if isinstance(flags, int) else 0,
                replication=str(v.get("ReplicationCondition", "") or ""),
                rep_notify=str(v.get("RepNotifyFunc", "") or ""),
                tooltip=_metadata(v, "tooltip"),
            )
        )

    # Interfaces
    iface_graphs: list[int] = []
    for it in bp_props_holder.get("ImplementedInterfaces", []) or []:
        if isinstance(it, dict):
            iface = it.get("Interface")
            if isinstance(iface, Ref):
                n = pkg.ref_name(iface.index)
                bp.interfaces.append(n[:-2] if n.endswith("_C") else n)
            iface_graphs += _refs(it.get("Graphs"))

    # Components (Simple Construction Script)
    scs = bp_props_holder.get("SimpleConstructionScript")
    if isinstance(scs, Ref) and scs.index > 0:
        scs_props = props_of(scs.index)

        def build(idx: int, depth=0) -> Component | None:
            if depth > 64:
                return None
            p = props_of(idx)
            if not p:
                return None
            cls = p.get("ComponentClass")
            comp = Component(
                name=str(p.get("InternalVariableName", pkg.ref_name(idx))),
                cls=pkg.ref_name(cls.index) if isinstance(cls, Ref) else "?",
                parent=str(p.get("ParentComponentOrVariableName", "") or ""),
            )
            for c in _refs(p.get("ChildNodes")):
                child = build(c, depth + 1)
                if child:
                    comp.children.append(child)
            return comp

        for root in _refs(scs_props.get("RootNodes")):
            comp = build(root)
            if comp:
                bp.components.append(comp)

    # Graphs
    seen_graphs: set[int] = set()

    def add_graph(idx: int, kind: str):
        if idx in seen_graphs or idx <= 0:
            return
        seen_graphs.add(idx)
        exp = pkg.export_by_index(idx)
        gp = props_of(idx)
        graph = Graph(name=exp.name, kind=kind)
        node_refs = _refs(gp.get("Nodes"))
        if not node_refs:
            node_refs = [e.index for e in pkg.exports if e.outer == idx]
        for ni in node_refs:
            nexp = pkg.export_by_index(ni)
            if nexp is None:
                continue
            props = props_of(ni)
            end = nexp.serial_offset + nexp.serial_size
            node = Node(index=ni, name=nexp.name, cls=nexp.class_name, props=props)
            after = cache.get(ni, ({}, 0))[1]
            if after:
                pins = read_node_pins(pkg, after, end)
                if pins is None:
                    node.pins_ok = False
                    if not nexp.class_name.startswith("EdGraphNode_Comment"):
                        bp.warnings.append(f"{graph.name}/{nexp.name}: pins not decoded")
                else:
                    node.pins = pins
            graph.nodes.append(node)
            bp.nodes_by_index[ni] = node
        # Sub graphs (collapsed nodes, composite graphs) appear as nested exports.
        for sub in _refs(gp.get("SubGraphs")):
            add_graph(sub, "collapsed")
        bp.graphs.append(graph)

    for prop, kind in GRAPH_LISTS:
        for gi in _refs(bp_props_holder.get(prop)):
            add_graph(gi, kind)
    for gi in iface_graphs:
        add_graph(gi, "interface")
    # Graphs that are not referenced from the lists above (e.g. anim graphs).
    for exp in pkg.exports:
        if exp.class_name in ("EdGraph",) and exp.index not in seen_graphs:
            outer = pkg.export_by_index(exp.outer)
            if outer is not None and outer.class_name.endswith("Blueprint"):
                add_graph(exp.index, "other")
    return bp


def _metadata(var: dict, key: str) -> str:
    md = var.get("MetaDataArray")
    if isinstance(md, list):
        for entry in md:
            if isinstance(entry, dict) and str(entry.get("DataKey", "")).lower() == key:
                val = entry.get("DataValue", "")
                return val if isinstance(val, str) else ""
    return ""
