"""Animation Blueprint graphs as text.

Anim graphs are not executed like event graphs: poses flow from leaf nodes
(sequence players, blend spaces, state machines) into the output pose. We
print them as a tree, starting at the output pose, and inline every state
machine with its states, conduits and transitions, so the whole animation
logic reads top to bottom:

    output pose:
      Slot(SlotName=DefaultSlot)
      state machine Locomotion:
        entry -> Idle
        state Idle:
          SequencePlayer(Sequence=MM_Idle)
        Idle -> Walk when Speed > 10.0

A node with one pose input takes it from the line below; a node with several
inputs lists each one under its pin name.
"""

from __future__ import annotations

from .blueprint import Blueprint, Graph, Node
from .pins import Pin
from .properties import Ref
from .render import GraphRenderer, fmt_number, pin_label, short_class, strip_parens

INDENT = "  "
POSE_STRUCTS = {"PoseLink", "ComponentSpacePoseLink", "PaperZDAnimDataLink"}

# Engine anim graph classes, plus the equivalents of the PaperZD 2D animation plugin.
ROOTS = {"AnimGraphNode_Root", "PaperZDAnimGraphNode_Sink"}
STATE_RESULTS = {"AnimGraphNode_StateResult", "PaperZDAnimGraphNode_Sink"}
TRANSITION_RESULTS = {"AnimGraphNode_TransitionResult", "PaperZDTransitionGraphNode_Result"}
STATE_MACHINES = {"AnimGraphNode_StateMachine": "EditorStateMachineGraph",
                  "PaperZDAnimGraphNode_StateMachine": "StateMachineGraph"}
ENTRIES = {"AnimStateEntryNode", "PaperZDStateGraphNode_Root"}
STATES = {"AnimStateNode", "PaperZDStateGraphNode_State"}
CONDUITS = {"AnimStateConduitNode", "PaperZDStateGraphNode_Conduit"}
ALIASES = {"AnimStateAliasNode"}
TRANSITIONS = {"AnimStateTransitionNode", "PaperZDStateGraphNode_Transition"}
NODE_PREFIXES = ("PaperZDAnimGraphNode_", "AnimGraphNode_")
MAX_DEPTH = 40

# Graph classes that only exist inside an anim graph and are printed inline.
INLINE_GRAPH_CLASSES = {
    "AnimationStateMachineGraph", "AnimationStateGraph", "AnimationTransitionGraph",
    "AnimationConduitGraph", "AnimationCustomTransitionGraph", "AnimationBlendSpaceSampleGraph",
    "BlendSpaceGraph", "PaperZDStateMachineGraph", "PaperZDAnimTransitionGraph",
}


def is_pose_graph(graph: Graph) -> bool:
    """A top-level anim graph (AnimGraph or an anim layer), not a state's own graph."""
    return graph.kind != "collapsed" and any(n.cls in ROOTS for n in graph.nodes)


def _short_enum(v: str) -> str:
    return v.split("::", 1)[1] if "::" in v else v


class AnimRenderer:
    def __init__(self, bp: Blueprint):
        self.bp = bp
        self.graphs = {g.index: g for g in bp.graphs if g.index}
        self.inlined: set[int] = set()
        self._renderers: dict[int, GraphRenderer] = {}

    # -- helpers ---------------------------------------------------------------
    def renderer(self, graph: Graph) -> GraphRenderer:
        if graph.index not in self._renderers:
            self._renderers[graph.index] = GraphRenderer(self.bp, graph)
        return self._renderers[graph.index]

    def graph_of(self, ref) -> Graph | None:
        if isinstance(ref, Ref):
            return self.graphs.get(ref.index)
        return None

    def is_pose(self, pin: Pin) -> bool:
        return pin.type.category == "struct" and self.bp.ref_name(pin.type.sub_object) in POSE_STRUCTS

    def value(self, v) -> str | None:
        """Short literal for a property value found in an anim node's Node struct."""
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int,)):
            return str(v)
        if isinstance(v, float):
            return fmt_number(f"{v:.6f}")
        if isinstance(v, Ref):
            name = self.bp.ref_name(v)
            return short_class(name) if name else None
        if isinstance(v, str):
            return _short_enum(v) if v and v != "None" else None
        if isinstance(v, tuple) and all(isinstance(x, (int, float)) for x in v):
            return "(" + ", ".join(fmt_number(f"{x:.6f}") if isinstance(x, float) else str(x) for x in v) + ")"
        return None

    # -- pose tree ---------------------------------------------------------------
    def node_args(self, gr: GraphRenderer, node: Node) -> list[str]:
        out = []
        settings = node.props.get("Node", node.props.get("AnimNode"))
        if isinstance(settings, dict):
            for k, v in settings.items():
                text = self.value(v)
                if text is not None:
                    out.append(f"{k}={text}")
        for key, label in (("BoundEnum", "Enum"), ("BlendSpace", "BlendSpace")):
            ref = node.props.get(key)
            if isinstance(ref, Ref) and self.bp.ref_name(ref):
                out.append(f"{label}={short_class(self.bp.ref_name(ref))}")
        if node.cls == "AnimGraphNode_Slot" and not any(a.startswith("SlotName=") for a in out):
            out.insert(0, "SlotName=DefaultSlot")
        for p in node.pins:
            if not p.is_input or p.is_exec or p.hidden or self.is_pose(p) or p.sub_pins:
                continue
            if not p.linked_to and p.default_value == p.autogen_default and not p.default_object:
                continue
            v = gr.input_expr(p, 0)
            if v is not None:
                out.append(f"{pin_label(p)}={strip_parens(v)}")
        return out

    def pose_input(self, gr: GraphRenderer, pin: Pin, indent: int, depth: int) -> list[str]:
        if not pin.linked_to:
            return [INDENT * indent + "(reference pose)"]
        res = gr.resolve(pin.linked_to[0])
        if res is None:
            return [INDENT * indent + "?"]
        return self.pose_node(gr, res[0], indent, depth + 1)

    def pose_node(self, gr: GraphRenderer, node: Node, indent: int, depth: int = 0) -> list[str]:
        pad = INDENT * indent
        if depth > MAX_DEPTH:
            return [pad + "…"]
        cls, p = node.cls, node.props
        comment = f"  // {node.comment.strip().splitlines()[0]}" if node.comment.strip() else ""
        if cls in STATE_MACHINES:
            g = self.graph_of(p.get(STATE_MACHINES[cls]))
            name = g.name if g else "?"
            lines = [f"{pad}state machine {name}:{comment}"]
            if g is not None:
                lines += self.state_machine(g, indent + 1, depth)
            return lines
        if cls == "AnimGraphNode_UseCachedPose":
            return [f"{pad}cached pose '{p.get('NameOfCache', '?')}'{comment}"]
        if cls == "AnimGraphNode_LinkedInputPose":
            name = p.get("Node", {}).get("Name") if isinstance(p.get("Node"), dict) else None
            return [f"{pad}input pose {name or 'InPose'}{comment}"]
        if cls == "AnimGraphNode_BlendSpaceGraph":
            # The blend space lives inside the node; its sample graphs are not logic.
            for ref in [p.get("BlendSpaceGraph")] + list(p.get("Graphs", []) or []):
                sg = self.graph_of(ref)
                if sg is not None:
                    self.inlined.add(sg.index)
        title = cls
        for prefix in NODE_PREFIXES:
            if title.startswith(prefix):
                title = title[len(prefix):]
                break
        lines = [f"{pad}{title}({', '.join(self.node_args(gr, node))}){comment}"]
        poses = [x for x in node.pins if x.is_input and self.is_pose(x)]
        if len(poses) == 1:
            # A chain of single-input nodes reads as a list: each line takes its pose
            # from the line below, which keeps long chains from drifting right.
            lines += self.pose_input(gr, poses[0], indent, depth)
        else:
            for x in poses:
                lines.append(f"{pad}{INDENT}{pin_label(x)}:")
                lines += self.pose_input(gr, x, indent + 2, depth)
        return lines

    def result_pose(self, graph: Graph, result_cls: set[str], indent: int, depth: int) -> list[str]:
        gr = self.renderer(graph)
        for n in graph.nodes:
            if n.cls in result_cls:
                pins = [x for x in n.pins if x.is_input and self.is_pose(x)]
                if pins:
                    return self.pose_input(gr, pins[0], indent, depth)
        return [INDENT * indent + "(reference pose)"]

    # -- state machines -------------------------------------------------------------
    def state_name(self, node: Node | None) -> str:
        if node is None:
            return "?"
        if node.cls in ENTRIES:
            return "entry"
        if node.cls in ALIASES:
            return str(node.props.get("StateAliasName", "Alias"))
        g = self.graph_of(node.props.get("BoundGraph"))
        if g is not None:
            return g.name
        return self.bp.ref_name(node.props.get("BoundGraph")) or node.name

    def condition(self, graph: Graph | None, result_cls: set[str]) -> str:
        if graph is None:
            return "?"
        self.inlined.add(graph.index)
        gr = self.renderer(graph)
        for n in graph.nodes:
            if n.cls in result_cls:
                pins = [x for x in n.pins if x.is_input and not x.is_exec]
                if pins:
                    v = gr.input_expr(pins[0], 0)
                    return strip_parens(v) if v is not None else (pins[0].default_value or "false").lower()
        return "?"

    def state_machine(self, g: Graph, indent: int, depth: int) -> list[str]:
        self.inlined.add(g.index)
        pad = INDENT * indent
        nodes = {n.index: n for n in g.nodes}
        lines: list[str] = []
        for n in g.nodes:
            if n.cls in ENTRIES:
                for x in n.pins:
                    if not x.is_input and x.linked_to:
                        lines.append(f"{pad}entry -> {self.state_name(nodes.get(x.linked_to[0][0]))}")
        for n in g.nodes:
            name = self.state_name(n)
            comment = f"  // {n.comment.strip().splitlines()[0]}" if n.comment.strip() else ""
            if n.cls in STATES:
                bg = self.graph_of(n.props.get("BoundGraph"))
                events = [f"{label}: {n.props[key]}" for key, label in (
                    ("OnStateEnterEventName", "on enter"), ("OnStateExitEventName", "on exit"))
                    if n.props.get(key) and n.props.get(key) != "None"]
                tail = f"  [{', '.join(events)}]" if events else ""
                lines.append(f"{pad}state {name}:{tail}{comment}")
                if bg is not None:
                    self.inlined.add(bg.index)
                    lines += self.result_pose(bg, STATE_RESULTS, indent + 1, depth + 1)
            elif n.cls in CONDUITS:
                cond = self.condition(self.graph_of(n.props.get("BoundGraph")), TRANSITION_RESULTS)
                lines.append(f"{pad}conduit {name} when {cond}{comment}")
            elif n.cls in ALIASES:
                sources = [self.state_name(nodes.get(r.index)) for r in n.props.get("AliasedStateNodes", []) or []
                           if isinstance(r, Ref)] if isinstance(n.props.get("AliasedStateNodes"), list) else []
                scope = "any state" if n.props.get("bGlobalAlias") else (", ".join(sources) or "selected states")
                lines.append(f"{pad}alias {name} (from {scope}){comment}")
        for n in g.nodes:
            if n.cls not in TRANSITIONS:
                continue
            src = dst = None
            for x in n.pins:
                if x.linked_to:
                    if x.is_input:
                        src = nodes.get(x.linked_to[0][0])
                    else:
                        dst = nodes.get(x.linked_to[0][0])
            p = n.props
            bg = self.graph_of(p.get("BoundGraph"))
            if p.get("bAutomaticRuleBasedOnSequencePlayerInState"):
                cond = "animation finishes"
                if bg is not None:
                    self.inlined.add(bg.index)
            else:
                cond = self.condition(bg, TRANSITION_RESULTS)
            extras = []
            if "CrossfadeDuration" in p:
                extras.append(f"blend={self.value(p['CrossfadeDuration'])}s")
            if "PriorityOrder" in p:
                extras.append(f"priority={p['PriorityOrder']}")
            if p.get("Bidirectional"):
                extras.append("both ways")
            for key in ("CustomTransitionGraph", "AnimTransitionalGraph"):
                extra = self.graph_of(p.get(key))
                if extra is not None:
                    self.inlined.add(extra.index)
            tail = f"  [{', '.join(extras)}]" if extras else ""
            comment = f"  // {n.comment.strip().splitlines()[0]}" if n.comment.strip() else ""
            lines.append(f"{pad}{self.state_name(src)} -> {self.state_name(dst)} when {cond}{tail}{comment}")
        if not lines:
            lines.append(pad + "(empty)")
        return lines

    # -- whole graph ----------------------------------------------------------------
    def render(self, graph: Graph) -> list[str]:
        self.inlined.add(graph.index)
        gr = self.renderer(graph)
        lines: list[str] = []
        saves = [n for n in graph.nodes if n.cls == "AnimGraphNode_SaveCachedPose"]
        for n in sorted(saves, key=lambda n: str(n.props.get("CacheName", ""))):
            lines.append(f"cached pose '{n.props.get('CacheName', '?')}' =")
            pins = [x for x in n.pins if x.is_input and self.is_pose(x)]
            lines += self.pose_input(gr, pins[0], 1, 0) if pins else ["  (reference pose)"]
            lines.append("")
        for n in graph.nodes:
            if n.cls in ROOTS:
                name = n.props.get("Node", {}).get("Name") if isinstance(n.props.get("Node"), dict) else None
                lines.append(f"output pose{' ' + str(name) if name and name != 'None' else ''}:")
                pins = [x for x in n.pins if x.is_input and self.is_pose(x)]
                lines += self.pose_input(gr, pins[0], 1, 0) if pins else ["  (reference pose)"]
        return lines
