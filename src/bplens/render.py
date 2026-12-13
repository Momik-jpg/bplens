"""Turn a Blueprint graph into readable, diff-friendly text.

The output follows the execution wires from each entry point (events,
function entries, input actions) and inlines pure nodes as expressions, so a
graph reads like a short script. Node positions are ignored on purpose:
moving nodes around in the editor does not change the text, only logic does.
"""

from __future__ import annotations

import re

from .blueprint import Blueprint, Component, Graph, Node
from .pins import Pin, PinType
from .properties import Ref

INDENT = "  "
MAX_EXPR_DEPTH = 12

ENTRY_CLASSES = {
    "K2Node_Event", "K2Node_CustomEvent", "K2Node_FunctionEntry", "K2Node_InputAction",
    "K2Node_InputAxisEvent", "K2Node_InputKey", "K2Node_InputTouch", "K2Node_EnhancedInputAction",
    "K2Node_ComponentBoundEvent", "K2Node_ActorBoundEvent", "K2Node_InputAxisKeyEvent",
    "K2Node_InputActionEvent", "K2Node_InputDebugKey", "K2Node_GeneratedBoundEvent",
    "K2Node_WidgetAnimationEvent",
}

BINARY_OPS = {
    "Add": "+", "Subtract": "-", "Multiply": "*", "Divide": "/", "Percent": "%",
    "Less": "<", "Greater": ">", "LessEqual": "<=", "GreaterEqual": ">=",
    "EqualEqual": "==", "NotEqual": "!=", "BooleanAND": "&&", "BooleanOR": "||",
    "And": "&", "Or": "|", "Xor": "^", "BooleanXOR": "xor",
}
UNARY_OPS = {"Not_PreBool": "!", "Negate": "-"}

LOOP_MACROS = {"ForEachLoop", "ForEachLoopWithBreak", "ForLoop", "ForLoopWithBreak", "WhileLoop",
               "ReverseForEachLoop"}

PRIMARY_EXEC = ("then", "Then", "Completed", "completed", "OutputDelegate", "exec")
HIDDEN_INPUTS = {"WorldContextObject", "__WorldContext", "LatentInfo"}


# ----------------------------------------------------------------------------
# type and value formatting


def type_str(bp: Blueprint, t: PinType | None) -> str:
    if t is None:
        return "?"
    cat = t.category
    sub = bp.ref_name(t.sub_object) if t.sub_object else ""
    if sub.endswith("_C"):
        sub = sub[:-2]
    if cat == "real":
        base = "float"
    elif cat in ("struct", "object", "interface", "enum"):
        base = sub or t.subcategory
    elif cat == "byte" and sub:
        base = sub
    elif cat == "class":
        base = f"Class<{sub}>" if sub else "Class"
    elif cat in ("softobject",):
        base = f"SoftObject<{sub}>"
    elif cat in ("softclass",):
        base = f"SoftClass<{sub}>"
    elif cat in ("delegate", "mcdelegate"):
        base = "Delegate"
    elif cat == "exec":
        base = "exec"
    else:
        base = cat
    if t.container == 1:
        base = f"Array<{base}>"
    elif t.container == 2:
        base = f"Set<{base}>"
    elif t.container == 3:
        vt = PinType(category=t.value_category, sub_object=t.value_sub_object)
        base = f"Map<{base}, {type_str(bp, vt)}>"
    if t.is_reference:
        base += "&"
    return base


_NUM = re.compile(r"^-?\d+\.\d+$")


def fmt_number(s: str) -> str:
    if _NUM.match(s):
        s = s.rstrip("0").rstrip(".") if "." in s else s
        if s in ("-0", ""):
            s = "0"
        if "." not in s:
            s += ".0"
    return s


def fmt_default(bp: Blueprint, pin: Pin) -> str | None:
    """Literal for an unconnected input pin, or None when nothing is set."""
    t = pin.type
    if pin.default_object:
        name = bp.ref_name(pin.default_object)
        return name[:-2] if name.endswith("_C") else name
    if t.category == "text":
        return f'"{pin.default_text}"' if pin.default_text else None
    v = pin.default_value
    if v == "" or v is None:
        if t.category in ("string", "name"):
            return '""' if t.category == "string" else None
        return None
    if t.category == "string":
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if t.category == "name":
        return f"'{v}'" if v != "None" else "None"
    if t.category == "real" or t.category == "float" or t.category == "double":
        return fmt_number(v)
    if t.category == "bool":
        return v.lower()
    if t.category == "struct":
        parts = re.findall(r"([A-Za-z]+)=(-?[\d.eE+-]+)", v)
        if parts and len(parts) == v.count("="):
            return "(" + ", ".join(fmt_number(p[1]) for p in parts) + ")"
        nums = v.split(",")
        if all(_NUM.match(x.strip()) or x.strip().lstrip("-").isdigit() for x in nums) and len(nums) > 1:
            return "(" + ", ".join(fmt_number(x.strip()) for x in nums) + ")"
        return v
    return v


def strip_parens(s: str | None) -> str:
    if not s:
        return "?"
    if s.startswith("(") and s.endswith(")"):
        depth = 0
        for i, ch in enumerate(s):
            depth += ch == "("
            depth -= ch == ")"
            if depth == 0 and i < len(s) - 1:
                return s
        return s[1:-1]
    return s


def pin_label(pin: Pin) -> str:
    if pin.friendly_name and "{" not in pin.friendly_name:
        return pin.friendly_name
    return pin.name


def sub_pin_suffix(pin: Pin, parent: Pin | None) -> str:
    """'ReturnValue_Z' under 'ReturnValue' -> 'Z' (a pin of a split struct)."""
    if parent is not None and pin.name.startswith(parent.name + "_"):
        return pin.name[len(parent.name) + 1:]
    return pin.name.rsplit("_", 1)[-1]


def display_function(name: str) -> str:
    """Function names as the editor shows them (K2_GetActorLocation -> GetActorLocation)."""
    if name.startswith("K2_") and len(name) > 3:
        return name[3:]
    return name


def short_class(name: str) -> str:
    if name.endswith("_C"):
        name = name[:-2]
    return name


# ----------------------------------------------------------------------------
# node naming


def member_name(node: Node, prop: str) -> str:
    ref = node.props.get(prop)
    if isinstance(ref, dict):
        name = ref.get("MemberName")
        if isinstance(name, str) and name != "None":
            return name
    return ""


def event_name(node: Node, bp: Blueprint) -> str:
    cls = node.cls
    p = node.props
    if cls == "K2Node_CustomEvent":
        return str(p.get("CustomFunctionName", "CustomEvent"))
    if cls in ("K2Node_ComponentBoundEvent", "K2Node_ActorBoundEvent"):
        target = p.get("ComponentPropertyName") or bp.ref_name(p.get("EventOwner")) or "?"
        return f"{target}.{p.get('DelegatePropertyName', '?')}"
    if cls == "K2Node_WidgetAnimationEvent":
        action = str(p.get("Action", "Finished")).split("::")[-1]
        return f"Animation {p.get('AnimationPropertyName', '?')} {action}"
    if cls == "K2Node_EnhancedInputAction":
        ia = p.get("InputAction")
        name = bp.ref_name(ia) if isinstance(ia, Ref) else "?"
        return f"Input {name}"
    if cls in ("K2Node_InputAction", "K2Node_InputActionEvent"):
        return f"Input {p.get('InputActionName', '?')}"
    if cls in ("K2Node_InputAxisEvent",):
        return f"Input Axis {p.get('InputAxisName', '?')}"
    if cls in ("K2Node_InputKey", "K2Node_InputDebugKey"):
        key = p.get("InputKey")
        name = key.get("KeyName") if isinstance(key, dict) else None
        return f"Input Key {name or '?'}"
    if cls == "K2Node_FunctionEntry":
        return member_name(node, "FunctionReference") or str(p.get("SignatureName", "") or "Entry")
    name = member_name(node, "EventReference") or str(p.get("CustomFunctionName", "")) or "Event"
    if name.startswith("Receive") and len(name) > 7:
        name = name[7:]
    return name


def call_name(node: Node, bp: Blueprint) -> str:
    name = member_name(node, "FunctionReference") or str(node.props.get("CallFunctionName", "") or "")
    if not name:
        name = node.props.get("ProxyFactoryFunctionName") or node.cls.replace("K2Node_", "")
    return display_function(str(name))


def node_title(node: Node, bp: Blueprint) -> str:
    cls, p = node.cls, node.props
    if cls in ENTRY_CLASSES:
        return event_name(node, bp)
    if cls in ("K2Node_VariableGet", "K2Node_VariableSet"):
        return member_name(node, "VariableReference") or "?"
    if cls == "K2Node_MacroInstance":
        ref = p.get("MacroGraphReference")
        if isinstance(ref, dict) and isinstance(ref.get("MacroGraph"), Ref):
            return bp.ref_name(ref["MacroGraph"]) or "Macro"
        return "Macro"
    if cls == "K2Node_DynamicCast" or cls == "K2Node_ClassDynamicCast":
        tt = p.get("TargetType")
        return f"Cast to {short_class(bp.ref_name(tt))}" if isinstance(tt, Ref) else "Cast"
    if cls in ("K2Node_BreakStruct", "K2Node_MakeStruct", "K2Node_SetFieldsInStruct"):
        st = p.get("StructType")
        verb = {"K2Node_BreakStruct": "Break", "K2Node_MakeStruct": "Make"}.get(cls, "Set Fields In")
        return f"{verb} {bp.ref_name(st) if isinstance(st, Ref) else 'Struct'}"
    if cls in ("K2Node_CallDelegate", "K2Node_AddDelegate", "K2Node_RemoveDelegate",
               "K2Node_AssignDelegate", "K2Node_ClearDelegate"):
        verb = {"K2Node_CallDelegate": "Call", "K2Node_AddDelegate": "Bind",
                "K2Node_RemoveDelegate": "Unbind", "K2Node_AssignDelegate": "Bind",
                "K2Node_ClearDelegate": "Unbind all"}[cls]
        return f"{verb} {member_name(node, 'DelegateReference') or 'Delegate'}"
    if cls in ("K2Node_GetSubsystem", "K2Node_GetSubsystemFromPC", "K2Node_GetEngineSubsystem",
               "K2Node_GetEditorSubsystem"):
        c = p.get("CustomClass")
        return f"Get {bp.ref_name(c) if isinstance(c, Ref) else 'Subsystem'}"
    if cls == "K2Node_AddComponent":
        t = p.get("TemplateType")
        return f"AddComponent<{short_class(bp.ref_name(t))}>" if isinstance(t, Ref) else "AddComponent"
    if cls == "K2Node_AddComponentByClass":
        return "AddComponentByClass"
    if cls == "K2Node_CastByteToEnum":
        e = p.get("Enum")
        return f"To{bp.ref_name(e)}" if isinstance(e, Ref) else "ToEnum"
    if cls == "K2Node_Tunnel":
        return "Tunnel"
    if cls == "K2Node_Timeline":
        return f"Timeline {p.get('TimelineName', '')}".strip()
    if cls in CLASS_SPAWNERS:
        cpin = class_pin(node)
        if cpin is not None and cpin.default_object and not cpin.linked_to:
            return f"{CLASS_SPAWNERS[cls]}<{short_class(bp.ref_name(cpin.default_object))}>"
        return CLASS_SPAWNERS[cls]
    if cls == "EdGraphNode_Comment":
        return "Comment"
    if cls == "K2Node_Composite":
        g = p.get("BoundGraph")
        return bp.ref_name(g) if isinstance(g, Ref) and bp.ref_name(g) else "Collapsed"
    if "FunctionReference" in p or "ProxyFactoryFunctionName" in p:
        return call_name(node, bp)
    t = cls.replace("K2Node_", "").replace("AnimGraphNode_", "")
    return t


CLASS_SPAWNERS = {"K2Node_SpawnActorFromClass": "SpawnActor", "K2Node_SpawnActor": "SpawnActor",
                  "K2Node_CreateWidget": "CreateWidget", "K2Node_ConstructObjectFromClass": "ConstructObject",
                  "K2Node_AddComponentByClass": "AddComponentByClass"}


def class_pin(node: Node) -> Pin | None:
    return next((p for p in node.pins if p.is_input and p.name in ("Class", "ActorClass", "WidgetType")
                 and p.type.category == "class"), None)


def is_disabled(node: Node) -> bool:
    return "Disabled" in str(node.props.get("EnabledState", ""))


def has_exec(node: Node) -> bool:
    return any(p.is_exec for p in node.pins)


# ----------------------------------------------------------------------------
# graph renderer


class GraphRenderer:
    def __init__(self, bp: Blueprint, graph: Graph):
        self.bp = bp
        self.graph = graph
        self.nodes = {n.index: n for n in graph.nodes}
        self.lines: list[str] = []
        self.printed: set[int] = set()
        self.reached: set[int] = set()
        self.comment_boxes = self._comment_boxes()
        self.boxes_shown: set[str] = set()
        incoming: dict[int, int] = {}
        for n in graph.nodes:
            for p in n.pins:
                if p.is_exec and not p.is_input:
                    for owner, _ in p.linked_to:
                        incoming[owner] = incoming.get(owner, 0) + 1
        self.merge_nodes = {k for k, v in incoming.items() if v > 1}

    # -- helpers ---------------------------------------------------------------
    def node(self, index: int) -> Node | None:
        return self.nodes.get(index) or self.bp.nodes_by_index.get(index)

    def resolve(self, link: tuple[int, str]) -> tuple[Node, Pin] | None:
        """Follow a link, stepping through reroute (knot) nodes."""
        seen = 0
        while seen < 64:
            seen += 1
            n = self.node(link[0])
            if n is None:
                return None
            pin = n.pin(link[1])
            if pin is None:
                return None
            if n.cls == "K2Node_Knot":
                other = [p for p in n.pins if p.direction != pin.direction]
                if other and other[0].linked_to:
                    link = other[0].linked_to[0]
                    continue
                return None
            return n, pin
        return None

    def label(self, node: Node) -> str:
        m = re.search(r"_(\d+)$", node.name)
        return f"{node_title(node, self.bp)}#{m.group(1) if m else node.index}"

    def _comment_boxes(self):
        boxes = []
        for n in self.graph.nodes:
            if n.cls == "EdGraphNode_Comment" and n.comment.strip():
                x, y = n.pos
                w = int(n.props.get("NodeWidth", 400) or 400)
                h = int(n.props.get("NodeHeight", 100) or 100)
                boxes.append((x, y, x + w, y + h, n.comment.strip().splitlines()[0]))
        boxes.sort(key=lambda b: ((b[2] - b[0]) * (b[3] - b[1])))
        return boxes

    def box_for(self, node: Node) -> str | None:
        x, y = node.pos
        for x0, y0, x1, y1, text in self.comment_boxes:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return text
        return None

    # -- expressions ---------------------------------------------------------------
    def input_expr(self, pin: Pin, depth: int) -> str | None:
        if pin.linked_to:
            res = self.resolve(pin.linked_to[0])
            if res is None:
                return "?"
            src, out = res
            return self.output_expr(src, out, depth + 1)
        return fmt_default(self.bp, pin)

    def output_expr(self, node: Node, pin: Pin, depth: int) -> str:
        self.reached.add(node.index)
        if depth > MAX_EXPR_DEPTH:
            return "…"
        cls = node.cls
        if pin.parent_pin:  # one field of a split struct pin
            parent = node.pin(pin.parent_pin[1])
            if parent is not None and parent is not pin:
                return f"{self.output_expr(node, parent, depth + 1)}.{sub_pin_suffix(pin, parent)}"
        if cls in ENTRY_CLASSES or cls == "K2Node_Tunnel":
            if pin.type.category in ("delegate", "mcdelegate") and cls in ENTRY_CLASSES:
                return event_name(node, self.bp)  # the event itself, bound to a dispatcher
            return pin_label(pin)
        if cls == "K2Node_VariableSet" and not pin.parent_pin:
            return self.target_prefix(node, depth) + node_title(node, self.bp)
        if cls == "K2Node_VariableGet" and not pin.parent_pin:
            return self.pure_expr(node, depth)
        if has_exec(node):
            if cls == "K2Node_DynamicCast" or (
                    cls == "K2Node_MacroInstance" and node_title(node, self.bp) in LOOP_MACROS):
                return pin_label(pin)
            name = pin_label(pin)
            title = node_title(node, self.bp)
            if name in ("ReturnValue", "Return Value", "Output", "Result"):
                return f"{title}()"
            return f"{title}.{name}"
        # pure node: render as an expression
        outputs = [p for p in node.pins if not p.is_input and not p.is_exec and not p.parent_pin]
        if cls == "K2Node_CallFunction" and call_name(node, self.bp).startswith("Break") and len(outputs) > 1:
            ins = [p for p in node.pins if p.is_input and not p.hidden and p.name not in HIDDEN_INPUTS
                   and p.name != "self"]
            if len(ins) == 1:  # BreakVector(InVec=v).X -> v.X
                return f"{self.input_expr(ins[0], depth) or '?'}.{pin_label(pin)}"
        expr = self.pure_expr(node, depth)
        if len(outputs) > 1 and cls not in ("K2Node_VariableGet", "K2Node_BreakStruct"):
            return f"{expr}.{pin_label(pin)}"
        if cls == "K2Node_BreakStruct" or (cls == "K2Node_VariableGet" and pin.parent_pin):
            return f"{expr}.{pin_label(pin)}"
        return expr

    def args(self, node: Node, depth: int, named: bool = True) -> list[str]:
        out = []
        for p in node.pins:
            if not p.is_input or p.is_exec or p.hidden or p.name in HIDDEN_INPUTS:
                continue
            if p.sub_pins:  # split struct pin: sub pins carry the values
                continue
            if p.name == "self":
                continue
            if node.cls in CLASS_SPAWNERS and p.type.category == "class" and p.default_object \
                    and not p.linked_to and p is class_pin(node):
                continue  # already in the title: SpawnActor<BP_Enemy>
            if not p.linked_to and p.default_value == p.autogen_default and not p.default_object \
                    and not p.default_text:
                continue
            v = self.input_expr(p, depth)
            if v is None:
                continue
            label = pin_label(p)
            if p.parent_pin:
                parent = node.pin(p.parent_pin[1])
                if parent is not None:
                    label = f"{pin_label(parent)}.{sub_pin_suffix(p, parent)}"
            out.append(f"{label}={v}" if named else v)
        return out

    def target_prefix(self, node: Node, depth: int) -> str:
        for p in node.pins:
            if p.is_input and p.name == "self" and p.linked_to:
                t = self.input_expr(p, depth)
                if t and t != "self":
                    return t + "."
        return ""

    def pure_expr(self, node: Node, depth: int) -> str:
        cls = node.cls
        if cls == "K2Node_VariableGet":
            return self.target_prefix(node, depth) + node_title(node, self.bp)
        if cls == "K2Node_Self":
            return "self"
        if cls.endswith("K2Node_AnimGetter") and isinstance(node.props.get("CachedTitle"), str):
            return node.props["CachedTitle"]  # e.g. "Time Remaining (Jump)"
        if cls in ("K2Node_CallFunction", "K2Node_CommutativeAssociativeBinaryOperator",
                   "K2Node_PromotableOperator", "K2Node_CallArrayFunction", "K2Node_CallFunctionOnMember",
                   "K2Node_AnimGetter"):
            fn = call_name(node, self.bp)
            ins = [p for p in node.pins if p.is_input and not p.is_exec and not p.hidden
                   and p.name not in HIDDEN_INPUTS and p.name not in ("self",)]
            op_key = fn.split("_")[0]
            if fn in UNARY_OPS and len(ins) == 1:
                return f"{UNARY_OPS[fn]}{self._paren(self.input_expr(ins[0], depth))}"
            if op_key in BINARY_OPS and len(ins) >= 2 and ("_" in fn or fn == op_key) or (
                    cls == "K2Node_PromotableOperator" and op_key in BINARY_OPS and len(ins) >= 2):
                vals = [self._paren(self.input_expr(p, depth) or "0") for p in ins]
                return "(" + f" {BINARY_OPS[op_key]} ".join(vals) + ")"
            if fn.startswith("Conv_") or fn.startswith("Conv"):
                if len(ins) == 1:
                    return self.input_expr(ins[0], depth) or "?"
            return self.target_prefix(node, depth) + f"{fn}(" + ", ".join(self.args(node, depth)) + ")"
        if cls == "K2Node_GetArrayItem":
            ins = [p for p in node.pins if p.is_input]
            if len(ins) >= 2:
                return f"{self.input_expr(ins[0], depth)}[{self.input_expr(ins[1], depth) or 0}]"
        if cls == "K2Node_MakeArray":
            ins = [p for p in node.pins if p.is_input]
            return "[" + ", ".join(self.input_expr(p, depth) or "?" for p in ins) + "]"
        if cls == "K2Node_Literal":
            obj = node.props.get("ObjectRef")
            return self.bp.ref_name(obj) if isinstance(obj, Ref) else "literal"
        if cls == "K2Node_EnumLiteral":
            ins = [p for p in node.pins if p.is_input]
            return self.input_expr(ins[0], depth) if ins else "enum"
        if cls == "K2Node_BreakStruct":
            ins = [p for p in node.pins if p.is_input and not p.is_exec]
            return self.input_expr(ins[0], depth) if ins else "?"
        if cls in ("K2Node_EnumEquality", "K2Node_EnumInequality"):
            ins = [p for p in node.pins if p.is_input and not p.hidden]
            if len(ins) >= 2:
                op = "==" if cls == "K2Node_EnumEquality" else "!="
                return f"({self.input_expr(ins[0], depth) or '?'} {op} {self.input_expr(ins[1], depth) or '?'})"
        if cls == "K2Node_Select":
            index = next((p for p in node.pins if p.is_input and p.name == "Index"), None)
            opts = [p for p in node.pins if p.is_input and p is not index and not p.is_exec and not p.hidden]
            idx = self.input_expr(index, depth) if index is not None else None
            vals = [self.input_expr(p, depth) for p in opts]
            if index is not None and index.type.category == "bool" and len(opts) == 2:
                return f"({strip_parens(idx)} ? {vals[1] or 'default'} : {vals[0] or 'default'})"
            parts = [f"{pin_label(p)}={v if v is not None else 'default'}" for p, v in zip(opts, vals)]
            return f"select({strip_parens(idx)}, " + ", ".join(parts) + ")"
        if cls == "K2Node_CreateDelegate":
            fn = str(node.props.get("SelectedFunctionName", "") or "?")
            return self.target_prefix(node, depth) + fn
        if cls == "K2Node_CastByteToEnum":
            ins = [p for p in node.pins if p.is_input and not p.hidden]
            return f"{node_title(node, self.bp)}({self.input_expr(ins[0], depth) if ins else '?'})"
        title = node_title(node, self.bp)
        return f"{title}(" + ", ".join(self.args(node, depth)) + ")"

    @staticmethod
    def _paren(s: str | None) -> str:
        return s if s is not None else "?"

    # -- statements -------------------------------------------------------------------
    def emit(self, indent: int, text: str) -> None:
        self.lines.append(INDENT * indent + text)

    def exec_outputs(self, node: Node) -> list[Pin]:
        return [p for p in node.pins if p.is_exec and not p.is_input]

    def follow(self, pin: Pin) -> Node | None:
        if not pin.linked_to:
            return None
        res = self.resolve(pin.linked_to[0])
        return res[0] if res else None

    def follow_pin(self, pin: Pin | None) -> Pin | None:
        if pin is None or not pin.linked_to:
            return None
        res = self.resolve(pin.linked_to[0])
        return res[1] if res else None

    def statement(self, node: Node, depth: int = 0) -> str:
        cls = node.cls
        title = node_title(node, self.bp)
        if cls == "K2Node_VariableSet":
            ins = [p for p in node.pins if p.is_input and not p.is_exec and p.name not in ("self",)]
            val = self.input_expr(ins[0], depth) if ins else "?"
            return f"{self.target_prefix(node, depth)}{title} = {val if val is not None else 'default'}"
        if cls == "K2Node_FunctionResult":
            vals = self.args(node, depth)
            return "return" + (" " + ", ".join(vals) if vals else "")
        if cls == "K2Node_Tunnel":  # exit of a collapsed graph
            vals = self.args(node, depth)
            return ("return " + ", ".join(vals)) if vals else ""
        if cls == "K2Node_DynamicCast":
            obj = [p for p in node.pins if p.is_input and not p.is_exec]
            src = self.input_expr(obj[0], depth) if obj else "?"
            return f"{title}({src})"
        if cls in ("K2Node_CallDelegate", "K2Node_AddDelegate", "K2Node_RemoveDelegate",
                   "K2Node_AssignDelegate", "K2Node_ClearDelegate"):
            verb, _, name = title.partition(" ")
            if verb == "Unbind" and name.startswith("all "):
                verb, name = "Unbind all", name[4:]
            prefix = self.target_prefix(node, depth)
            if verb == "Call":
                return f"{prefix}{name}(" + ", ".join(self.args(node, depth)) + ")"
            return f"{verb} {prefix}{name}(" + ", ".join(self.args(node, depth)) + ")"
        if cls == "K2Node_Composite":
            return f"{title}(" + ", ".join(self.args(node, depth)) + ")"
        if "FunctionReference" in node.props or cls.startswith("K2Node_Call"):
            fn = call_name(node, self.bp)
            if cls == "K2Node_CallParentFunction":
                fn = f"Parent.{fn}"
            return self.target_prefix(node, depth) + f"{fn}(" + ", ".join(self.args(node, depth)) + ")"
        args = self.args(node, depth)
        return f"{title}(" + ", ".join(args) + ")"

    def walk(self, node: Node | None, indent: int, chain: set[int], box: str | None = None,
             via: Pin | None = None) -> None:
        while node is not None:
            if via is not None and not via.name in ("execute", "exec") and \
                    sum(1 for p in node.pins if p.is_exec and p.is_input) > 1:
                self.reached.add(node.index)
                self.emit(indent, f"{self.label(node)}.{pin_label(via)}()")
                return
            via = None
            self.reached.add(node.index)
            if node.index in chain or (node.index in self.printed and node.index in self.merge_nodes):
                self.emit(indent, f"goto {self.label(node)}")
                return
            chain.add(node.index)
            self.printed.add(node.index)
            nb = self.box_for(node)
            if nb and nb != box:
                if nb not in self.boxes_shown:  # name each comment box once per entry point
                    self.emit(indent, f"// {nb}")
                    self.boxes_shown.add(nb)
                box = nb
            anchor = f"  @{self.label(node)}" if node.index in self.merge_nodes else ""
            outs = self.exec_outputs(node)
            cls = node.cls
            comment = f"  // {node.comment.strip().splitlines()[0]}" if node.comment.strip() else ""

            if cls == "K2Node_IfThenElse":
                cond = [p for p in node.pins if p.is_input and not p.is_exec]
                c = strip_parens(self.input_expr(cond[0], 0) if cond else "?")
                self.emit(indent, f"if {c}:{anchor}{comment}")
                t = next((p for p in outs if p.name == "then"), None)
                f = next((p for p in outs if p.name == "else"), None)
                tn = self.follow(t) if t else None
                fn = self.follow(f) if f else None
                if tn:
                    self.walk(tn, indent + 1, set(chain), box, self.follow_pin(t))
                else:
                    self.emit(indent + 1, "pass")
                if fn:
                    self.emit(indent, "else:")
                    self.walk(fn, indent + 1, set(chain), box, self.follow_pin(f))
                return

            valid_check = None
            if cls == "K2Node_VariableGet" and outs:
                valid_check = self.target_prefix(node, 0) + node_title(node, self.bp)
            elif cls == "K2Node_MacroInstance" and node_title(node, self.bp) == "IsValid":
                obj = [p for p in node.pins if p.is_input and not p.is_exec]
                valid_check = (self.input_expr(obj[0], 0) if obj else None) or "?"
            if valid_check is not None:
                yes = next((p for p in outs if p.name in ("then", "Is Valid")), None)
                no = next((p for p in outs if p.name in ("else", "Is Not Valid")), None)
                yn, nn = (self.follow(yes) if yes else None), (self.follow(no) if no else None)
                if yn is None and nn is not None:
                    self.emit(indent, f"if not IsValid({valid_check}):{anchor}{comment}")
                    self.walk(nn, indent + 1, set(chain), box, self.follow_pin(no))
                    return
                self.emit(indent, f"if IsValid({valid_check}):{anchor}{comment}")
                if yn:
                    self.walk(yn, indent + 1, set(chain), box, self.follow_pin(yes))
                else:
                    self.emit(indent + 1, "pass")
                if nn:
                    self.emit(indent, "else:")
                    self.walk(nn, indent + 1, set(chain), box, self.follow_pin(no))
                return

            if cls == "K2Node_ExecutionSequence" or cls == "K2Node_MultiGate":
                self.emit(indent, f"{'sequence' if cls == 'K2Node_ExecutionSequence' else 'multigate'}:{anchor}{comment}")
                for i, p in enumerate(outs):
                    nxt = self.follow(p)
                    if nxt:
                        self.emit(indent + 1, f"[{i}]:")
                        self.walk(nxt, indent + 2, set(chain), box, self.follow_pin(p))
                return

            if cls in ("K2Node_SwitchEnum", "K2Node_SwitchInteger", "K2Node_SwitchString",
                       "K2Node_SwitchName", "K2Node_SwitchGameplayTag"):
                sel = [p for p in node.pins if p.is_input and not p.is_exec]
                s = self.input_expr(sel[0], 0) if sel else "?"
                self.emit(indent, f"switch {s}:{anchor}{comment}")
                for p in outs:
                    nxt = self.follow(p)
                    if nxt:
                        self.emit(indent + 1, f"case {pin_label(p)}:")
                        self.walk(nxt, indent + 2, set(chain), box, self.follow_pin(p))
                return

            title = node_title(node, self.bp)
            if cls == "K2Node_MacroInstance" and title in LOOP_MACROS:
                ins = self.args(node, 0)
                self.emit(indent, f"{title}({', '.join(ins)}):{anchor}{comment}")
                body = next((p for p in outs if "Body" in p.name), None)
                done = next((p for p in outs if p.name == "Completed"), None)
                bn = self.follow(body) if body else None
                if bn:
                    self.walk(bn, indent + 1, set(chain), box, self.follow_pin(body))
                else:
                    self.emit(indent + 1, "pass")
                via = self.follow_pin(done) if done else None
                node = self.follow(done) if done else None
                continue

            off = "  // disabled" if is_disabled(node) else ""
            text = self.statement(node)
            if text or anchor or comment or off:
                self.emit(indent, (text or "pass") + anchor + comment + off)
            primary = None
            for name in PRIMARY_EXEC:
                primary = next((p for p in outs if p.name == name and p.linked_to), None)
                if primary:
                    break
            linked = [p for p in outs if p.linked_to]
            if primary is None and len(outs) == 1:
                primary = outs[0]
            for p in linked:
                if p is primary:
                    continue
                self.emit(indent + 1, f"on {pin_label(p)}:")
                self.walk(self.follow(p), indent + 2, set(chain), box, self.follow_pin(p))
            via = self.follow_pin(primary) if primary else None
            node = self.follow(primary) if primary else None

    # -- entry points --------------------------------------------------------------------
    def entries(self) -> list[Node]:
        out = []
        for n in self.graph.nodes:
            if is_disabled(n) and not any(p.linked_to for p in n.pins if p.is_exec):
                continue  # ghost nodes the editor adds to new Blueprints
            outs = [p for p in n.pins if p.is_exec and not p.is_input]
            ins = [p for p in n.pins if p.is_exec and p.is_input]
            if n.cls in ENTRY_CLASSES or (outs and not ins and n.cls != "K2Node_Knot"):
                out.append(n)
        return sorted(out, key=lambda n: (n.cls != "K2Node_FunctionEntry", event_name(n, self.bp).lower(), n.name))

    def entry_header(self, node: Node) -> str:
        params = []
        for p in node.pins:
            if p.is_exec or p.is_input or p.parent_pin or p.name in ("OutputDelegate",):
                continue
            if p.hidden and not p.sub_pins:  # a split struct pin is hidden but still a parameter
                continue
            params.append(f"{pin_label(p)}: {type_str(self.bp, p.type)}")
        name = event_name(node, self.bp)
        if node.cls == "K2Node_FunctionEntry" and name == "Entry":
            name = self.graph.name
        kw = "on"
        if node.cls == "K2Node_FunctionEntry":
            kw = "function" if self.graph.kind != "macro" else "macro"
        elif node.cls == "K2Node_Tunnel":
            kw, name = ("macro" if self.graph.kind == "macro" else "collapsed"), self.graph.name
        return f"{kw} {name}({', '.join(params)}):"

    def render(self) -> list[str]:
        entries = self.entries()
        for e in entries:
            if self.lines:
                self.lines.append("")
            header = self.entry_header(e)
            if e.cls == "K2Node_FunctionEntry":
                header = header[:-1] + self.returns_suffix() + ":"
            if e.comment.strip():
                self.emit(0, f"// {e.comment.strip().splitlines()[0]}")
            self.emit(0, header)
            if e.cls == "K2Node_FunctionEntry":
                for v in e.props.get("LocalVariables", []) or []:
                    if isinstance(v, dict):
                        vt = v.get("VarType")
                        d = v.get("DefaultValue")
                        line = f"local {v.get('VarName', '?')}: {type_str(self.bp, vt) if not isinstance(vt, dict) else '?'}"
                        if isinstance(d, str) and d:
                            line += f" = {d}"
                        self.emit(1, line)
            self.reached.add(e.index)
            self.printed.add(e.index)
            outs = [p for p in e.pins if p.is_exec and not p.is_input]
            start = None
            for p in outs:
                start = self.follow(p)
                if start:
                    break
            if start is None:
                self.emit(1, "pass")
            else:
                self.boxes_shown = set()
                self.walk(start, 1, {e.index})
        # Nodes whose exec input is not wired anywhere (dead code).
        orphans = [n for n in self.graph.nodes if n.index not in self.reached and has_exec(n)
                   and n.cls not in ENTRY_CLASSES and n.cls != "K2Node_Knot"
                   and not any(p.is_exec and p.is_input and p.linked_to for p in n.pins)]
        for n in sorted(orphans, key=lambda n: n.name):
            if n.index in self.reached:
                continue
            if self.lines:
                self.lines.append("")
            self.emit(0, f"unconnected {self.label(n)}:")
            self.walk(n, 1, set())
        return self.lines

    def returns_suffix(self) -> str:
        for n in self.graph.nodes:
            if n.cls == "K2Node_FunctionResult":
                rets = [f"{pin_label(p)}: {type_str(self.bp, p.type)}" for p in n.pins
                        if p.is_input and not p.is_exec and not p.hidden]
                if rets:
                    return " -> (" + ", ".join(rets) + ")"
                return ""
        return ""


# ----------------------------------------------------------------------------
# whole blueprint

GRAPH_KIND_TITLES = {
    "event": "Event Graph",
    "function": "Function",
    "macro": "Macro",
    "delegate": "Event Dispatcher",
    "interface": "Interface",
    "collapsed": "Collapsed Graph",
    "other": "Graph",
}

CPF_NET = 0x20
CPF_EDIT = 0x1
CPF_BLUEPRINT_VISIBLE = 0x4
CPF_BLUEPRINT_READONLY = 0x10
CPF_EXPOSE_ON_SPAWN = 0x0001000000000000
CPF_DISABLE_EDIT_ON_INSTANCE = 0x0000000000010000


def _component_lines(c: Component, indent: int, out: list[str]) -> None:
    out.append(INDENT * indent + f"{c.name}: {short_class(c.cls)}")
    for ch in sorted(c.children, key=lambda x: x.name):
        _component_lines(ch, indent + 1, out)


def render_blueprint(bp: Blueprint, graph: str | None = None) -> str:
    out: list[str] = []
    kind = bp.asset_class
    out.append(f"{kind} {bp.name}" + (f" : {bp.parent}" if bp.parent else ""))
    if bp.interfaces:
        out.append("implements " + ", ".join(sorted(bp.interfaces)))
    if bp.components:
        out.append("")
        out.append("components:")
        for c in bp.components:
            _component_lines(c, 1, out)
    if bp.variables:
        out.append("")
        out.append("variables:")
        for v in sorted(bp.variables, key=lambda v: (v.category, v.name)):
            line = f"{v.name}: {type_str(bp, v.type)}"
            if v.default:
                line += f" = {v.default}"
            tags = []
            if v.category and v.category != "Default":
                tags.append(f"category={v.category}")
            if v.flags & CPF_NET:
                tags.append("replicated" + (f" notify={v.rep_notify}" if v.rep_notify and v.rep_notify != "None" else ""))
            if v.flags & CPF_EXPOSE_ON_SPAWN:
                tags.append("expose-on-spawn")
            if v.flags & CPF_EDIT and not v.flags & CPF_DISABLE_EDIT_ON_INSTANCE:
                tags.append("instance-editable")
            if v.flags & CPF_BLUEPRINT_READONLY:
                tags.append("read-only")
            if tags:
                line += "  [" + ", ".join(tags) + "]"
            out.append(INDENT + line)
    from .anim import INLINE_GRAPH_CLASSES, AnimRenderer, is_pose_graph

    order = {"event": 0, "function": 1, "macro": 2, "delegate": 3, "interface": 4, "collapsed": 5, "other": 6}
    graphs = sorted(bp.graphs, key=lambda g: (order.get(g.kind, 9), g.name.lower()))
    anim = AnimRenderer(bp)
    pose_bodies = {g.index: anim.render(g) for g in graphs if is_pose_graph(g)}
    for g in graphs:
        if g.index in anim.inlined and g.index not in pose_bodies:
            continue  # printed inside its anim graph
        if not any(n.cls != "EdGraphNode_Comment" for n in g.nodes) and g.kind != "function":
            continue
        if graph and graph.lower() not in g.name.lower():
            continue
        if g.index in pose_bodies:
            body = pose_bodies[g.index]
            title = "Anim Graph" if g.name == "AnimGraph" else "Anim Layer"
        else:
            body = GraphRenderer(bp, g).render()
            title = GRAPH_KIND_TITLES.get(g.kind, "Graph")
            if g.cls in INLINE_GRAPH_CLASSES:
                title = g.cls.replace("Animation", "Anim ").replace("Graph", " Graph").replace("  ", " ")
        out.append("")
        out.append(f"=== {title}: {g.name} ===")
        if not body:
            out.append("(empty)")
        out.extend(body)
    if bp.warnings:
        out.append("")
        out.append(f"# {len(bp.warnings)} item(s) could not be fully decoded")
    return "\n".join(out).rstrip() + "\n"
