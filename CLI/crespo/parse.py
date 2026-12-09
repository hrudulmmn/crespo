import tree_sitter_language_pack as lang_pack
from . import config
from pathlib import Path
from tree_sitter import QueryCursor,Parser
from . import security
from . import cli
import os



COMMENT_CONFIG = {
    ".py": {
        "single": ["#"],
        "block": []
    },
    ".js": {
        "single": ["//"],
        "block": [("/*", "*/")]
    },
    ".jsx": {
        "single": ["//"],
        "block": [("/*", "*/")]
    },
    ".ts": {
        "single": ["//"],
        "block": [("/*", "*/")]
    },
    ".tsx": {
        "single": ["//"],
        "block": [("/*", "*/")]
    },
    ".java": {
        "single": ["//"],
        "block": [("/*", "*/")]
    },
    ".go": {
        "single": ["//"],
        "block": [("/*", "*/")]
    },
    ".rs": {
        "single": ["//"],
        "block": [("/*", "*/")]
    },
    ".c": {
        "single": ["//"],
        "block": [("/*", "*/")]
    },
    ".h": {
        "single": ["//"],
        "block": [("/*", "*/")]
    },
    ".cpp": {
        "single": ["//"],
        "block": [("/*", "*/")]
    },
    ".hpp": {
        "single": ["//"],
        "block": [("/*", "*/")]
    },
}
C_STYLE = {"single": ["//"], "block": [("/*", "*/")]}
for e in (".mjs", ".cjs", ".mts", ".cts", ".cc", ".cxx", ".hh", ".hxx"):
    COMMENT_CONFIG[e] = C_STYLE
COMMENT_CONFIG[".pyi"] = {"single": ["#"], "block": []}

FUNC_TYPES = {
    "function_definition", "function_declaration", "generator_function_declaration",
    "method_definition", "method_declaration", "constructor_declaration",
    "arrow_function", "function_expression", "generator_function",
    "function_item", "func_literal", "lambda",
}

# nodes that bind a name to a value; the function lives in that value
BINDING_FIELDS = {
    "variable_declarator": "value",
    "pair": "value",
    "public_field_definition": "value",
    "field_definition": "value",
    "assignment_expression": "right",
    "assignment": "right",            # Python
    "var_spec": "value",
    "short_var_declaration": "right",
}

STOP_TYPES = {"program", "module", "source_file", "translation_unit",
              "class_declaration", "class_definition", "class_specifier",
              "struct_specifier", "impl_item", "trait_item",
              "interface_declaration", "abstract_class_declaration", "class"}



def _unwrap_value(node, depth=0):
    """Find the function inside a value: x, memo(x), forwardRef(memo(x)), (x)."""
    if node is None or depth > 4:
        return None
    if node.type in FUNC_TYPES:
        return node
    if node.type == "call_expression":
        args = node.child_by_field_name("arguments")
        first = args.named_children[0] if args and args.named_children else None
        return _unwrap_value(first, depth + 1)
    if node.type in {"expression_list", "parenthesized_expression"}:
        first = node.named_children[0] if node.named_children else None
        return _unwrap_value(first, depth + 1)
    return None


def find_func_node(name_node):
    cur = name_node.parent
    for _ in range(5):                       # shallow walk only
        if cur is None or cur.type in STOP_TYPES:
            return None
        if cur.type in FUNC_TYPES:
            return cur                       # Python/Java/Rust/JS decls, C/C++ function_definition
        field = BINDING_FIELDS.get(cur.type)
        if field:
            return _unwrap_value(cur.child_by_field_name(field))
        cur = cur.parent                     # e.g. function_declarator -> pointer_declarator -> function_definition
    return None

def get_parent(node):
    CLASS_NODE_TYPES = {
    "class_definition", "class_declaration", "abstract_class_declaration",
    "class", "interface_declaration", "enum_declaration", "record_declaration",
    "class_specifier", "struct_specifier", "trait_item", "impl_item",
    }
    
    ROOT_NODE_TYPES = {
        "module",              # Python
        "program",             # JS, TS
        "source_file",         # Rust, Go
        "translation_unit",    # C, C++
    }

    current = node.parent

    while current is not None:
        if current.type in CLASS_NODE_TYPES:
            field = "type" if current.type=="impl_item" else "name"
            name_node = current.child_by_field_name(field)

            if name_node and name_node.type == "generic_type":
                name_node = name_node.child_by_field_name("type") or name_node

            if name_node:
                return name_node.text.decode("utf8",errors="ignore")
        
        if current.type in ROOT_NODE_TYPES:
            return None
        
        current=current.parent
        
    return None

def extract_body(func_node,source_bytes,ext)->str:
    if not func_node:
        return ""
    body_node = func_node.child_by_field_name("body")
    if not body_node:
        return source_bytes[func_node.start_byte:func_node.end_byte].decode("utf8",errors="ignore")
    
    body = source_bytes[body_node.start_byte:func_node.end_byte].decode("utf8",errors="ignore").strip()
    body = strip_body(body,ext)
    body = truncate_body(body,ext)
    return body



def extract_struct(file,mode:str,rel_path=None):
    ext = Path(file).suffix.lower()
    configs = config.get_config()
    lang_config = configs.get(ext)

    if not lang_config:
        return {"Fallback":True}
    
    if os.path.getsize(Path(file))>10*1024*1024:
        return {"Fallback":True}
    
    try:
        lang_obj  =lang_config["lang_obj"]
        parser = Parser(lang_obj)
        query = config.get_query(ext)
        if query is None:
            return {"Fallback":True}
    except Exception:
        return {"Fallback":True}
    
    try:
        with open(file, "rb") as f:
            source_bytes = f.read()
    except (FileNotFoundError, PermissionError):
        return {"Fallback": True}
    
    
    try:
        tree = parser.parse(source_bytes)
    except Exception:
        return {"Fallback":True}
    
    cursor = QueryCursor(query)
    captures = cursor.captures(tree.root_node)

    functions=[]
    imports=[]
    classes = {}
    struct=[]
    enum=[]

    seen = set()
    for _, caps in cursor.matches(tree.root_node):
        for node_name in caps.get("func_name", []):
            if node_name.id in seen:
                continue
            seen.add(node_name.id)

            name = node_name.text.decode("utf8",errors="ignore")

            p = caps.get("func_params", [None])[0]
            params = p.text.decode("utf8", errors="ignore") if p else ""
            params = "".join(params.split())

            owner = caps.get("func_owner", [None])[0]
            if owner is not None:
                parent = owner.text.decode("utf8", errors="ignore").replace(".prototype", "")
            else:
                parent = get_parent(node_name)

            func_node = find_func_node(node_name)
            body = extract_body(func_node, source_bytes, ext) if func_node else ""

            if mode =="summarize":
                body = security.redact(body)
                fn = {"name":name,"params":security.redact(params),"body":body}
            else:
                fn = {"name":name,"params":params}

            if parent:
                if parent not in classes:
                    classes[parent]=[]
                classes[parent].append(fn)
            else:
                functions.append(fn)  

    

    for capture in lang_config["import_captures"]:
        for  node in captures.get(capture,[]):
            text=node.text.decode("utf8",errors="ignore")
            if text and text not in imports:
                imports.append(text)
    
    for capture in ["class_name","interface_name","impl_for","type_name"]:
        for node in captures.get(capture,[]):
            text = node.text.decode("utf8",errors="ignore")
            if text not in classes:
                classes[text]=[]

    for node in captures.get("jsx_component",[]):
        text = node.text.decode("utf8",errors="ignore")
        if text and text[0].isupper() and text not in classes:
            classes[text] = []
                
    for node in captures.get("struct_name",[]):
        text = node.text.decode("utf8",errors="ignore")
        if text not in struct:
            struct.append(text)
        
    for node in captures.get("enum_name",[]):
        text=node.text.decode("utf8",errors="ignore")
        if text not in enum:
            enum.append(text)
        
    return {"file_name":rel_path or str(file),"ext":ext,"functions":functions,"classes":classes,"imports":imports,"struct":struct,"enum":enum}
    
    

def strip_body(body: str, extension: str) -> str:
    config = COMMENT_CONFIG.get(
        extension,
        {"single": ["#", "//"], "block": [("/*", "*/")]}
    )

    lines = body.splitlines()
    cleaned = []

    in_block = False
    block_end = None

    for line in lines:
        stripped = line.strip()

        if not stripped:
            continue

        # Currently inside block comment
        if in_block:
            if block_end in stripped:
                in_block = False
            continue

        # Single-line comments
        if any(stripped.startswith(marker) for marker in config["single"]):
            continue

        # Block comments
        started_block = False
        for start, end in config["block"]:
            if stripped.startswith(start):
                started_block = True

                # Multi-line block comment
                if end not in stripped[len(start):]:
                    in_block = True
                    block_end = end

                break

        if started_block:
            continue

        cleaned.append(line)

    return "\n".join(cleaned)

def truncate_body(body: str,ext=".py") -> str:
    marker = "# ..." if ext in {".py", ".pyi"} else "// ..."
    lines = body.split("\n")
    
    if len(lines) <= 35:
        return body
    
    head = lines[:20]  # core logic
    tail = lines[-10:]  # return value
    
    return (
        "\n".join(head) +
        f"\n{marker}\n" +
        "\n".join(tail)
    )

