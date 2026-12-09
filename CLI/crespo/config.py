"""
Crespo language configuration (tree-sitter queries).

Every query in this file was compiled and run against the pinned
tree-sitter-language-pack grammars (tree-sitter 0.25.x) on fixture files that
contain the edge cases listed beside each language, and against real
repositories (axios, express, flask, requests).

CAPTURE CONTRACT
----------------
Core query ("query"): the captures parse.py reads today. Nothing else is needed
to benefit from these.
    func_name + func_params   always captured TOGETHER in one pattern, so the
                              two sorted lists in parse.py stay aligned
    class_name, interface_name, type_name, impl_for
    struct_name, enum_name, jsx_component
    imp / imp_from            (Python, Java, Go, Rust, C, C++)
    imp_source / imp_require / imp_dynamic   (JS family)

Extra captures inside the core query (ignored by today's parse.py, there for
the unified model): imp_symbol, imp_alias, imp_default, imp_namespace,
imp_wildcard, imp_future, imp_reexport, func_owner, receiver, field_name,
const_name, enum_member, namespace_name, mod_name, macro_name, class_derived,
class_base, class_impl, jsx_component_member.

Optional queries, compiled on demand (get_query), so the cost is only paid
when a feature uses them:
    relations_query   call_name, call_member, new_name, macro_call
    entry_query       decorator, annotation, attribute, entry_main,
                      main_guard_*, route_call, export_name, default_export

Rules that make these queries safe to extend:
  1. Never capture func_name without a func_params in the same pattern.
  2. Field names are verified per node type; when unsure, test with
     get_query(ext) - a bad field name raises at compile time.
  3. Predicates (#eq?, #not-eq?, #match?) work in tree-sitter 0.25 and are
     used sparingly. Prefer filtering in Python if you must support older
     bindings.
"""

from functools import lru_cache

import tree_sitter_language_pack as lang_pack
from tree_sitter import Query

# .h is ambiguous. The C++ grammar is a near-superset of C and parses C++
# headers (classes, namespaces, templates) that the C grammar cannot.
# Set to "c" if your corpus is pure C.
HEADER_LANGUAGE = "cpp"


def _join(*parts):
    out = []
    for p in parts:
        if isinstance(p, (list, tuple)):
            out.extend(p)
        else:
            out.append(p)
    return "\n".join(x.strip() for x in out if x and x.strip())


# ═════════════════════════════════════════════════════════════════════════════
# PYTHON  (.py, .pyi)
# ═════════════════════════════════════════════════════════════════════════════
# Edge cases covered: import a, b / import a.b as c / from x import y, z as w /
# from . import x / from ..pkg import y / from x import * / from __future__ /
# try-except and TYPE_CHECKING imports / __import__() and import_module() /
# async def / nested defs / methods / decorators / lambdas bound to a name /
# class bases incl. dotted, subscripted (Generic[T]) and metaclass= /
# module constants, tuple unpacking, chained assignment, class fields /
# `if __name__ == "__main__"`.
PY_CORE = r"""
(import_statement name: (dotted_name) @imp)
(import_statement name: (aliased_import name: (dotted_name) @imp alias: (identifier) @imp_alias))
(future_import_statement name: (dotted_name) @imp_future)
(import_from_statement module_name: (dotted_name) @imp_from)
(import_from_statement module_name: (relative_import) @imp_from)
(import_from_statement name: (dotted_name) @imp_symbol)
(import_from_statement name: (aliased_import name: (dotted_name) @imp_symbol alias: (identifier) @imp_alias))
(import_from_statement (wildcard_import) @imp_wildcard)
(call function: (identifier) @_f (#eq? @_f "__import__") arguments: (argument_list . (string) @imp_dynamic))
(call function: (attribute attribute: (identifier) @_m (#eq? @_m "import_module")) arguments: (argument_list . (string) @imp_dynamic))

(class_definition name: (identifier) @class_name)
(type_alias_statement left: (type (identifier) @type_name))

(function_definition name: (identifier) @func_name parameters: (parameters) @func_params)
(assignment left: (identifier) @func_name right: (lambda parameters: (lambda_parameters) @func_params))

(module (assignment left: (identifier) @const_name))
(module (assignment left: (pattern_list (identifier) @const_name)))
(module (assignment right: (assignment left: (identifier) @const_name)))
(class_definition body: (block (assignment left: (identifier) @field_name)))

(class_definition name: (identifier) @class_derived superclasses: (argument_list (identifier) @class_base))
(class_definition name: (identifier) @class_derived superclasses: (argument_list (attribute) @class_base))
(class_definition name: (identifier) @class_derived superclasses: (argument_list (subscript value: (_) @class_base)))
"""

PY_RELATIONS = r"""
(call function: (identifier) @call_name)
(call function: (attribute attribute: (identifier) @call_member))
"""

PY_ENTRY = r"""
(decorator (identifier) @decorator)
(decorator (attribute) @decorator)
(decorator (call function: (identifier) @decorator))
(decorator (call function: (attribute) @decorator))
(if_statement condition: (comparison_operator (identifier) @_n (#eq? @_n "__name__") (string) @main_guard))
"""


# ═════════════════════════════════════════════════════════════════════════════
# JAVASCRIPT / TYPESCRIPT FAMILY
#   .js .jsx .mjs .cjs   .ts .mts .cts   .tsx
# ═════════════════════════════════════════════════════════════════════════════
# Edge cases covered: default / namespace / named / aliased / side-effect
# imports, `export ... from` re-exports, require() incl. destructured,
# dynamic import(), TS `import x = require()` / `import type`;
# function / async / generator declarations; `var`/`let`/`const` bound
# arrow (parenthesised or bare-param), function-expression and generator
# values; HOC-wrapped components (memo, forwardRef, debounce...);
# CommonJS assignment style (exports.x =, module.exports.x =, app.use =,
# Foo.prototype.bar =, module.exports = function name(){}); module-level
# object-literal methods; class methods incl. static / get / set / async /
# generator / #private; class fields holding arrows; class expressions;
# TS: abstract classes, interfaces + their method signatures, type aliases,
# enums (incl. const / declare), namespaces, function overloads and
# `declare function`, constructor parameter properties.
def _js_value_variants():
    return [
        "(arrow_function parameters: (formal_parameters) @func_params)",
        "(arrow_function parameter: (identifier) @func_params)",
        "(function_expression parameters: (formal_parameters) @func_params)",
        "(generator_function parameters: (formal_parameters) @func_params)",
    ]


def _js_wrapped_variants():
    # first argument only (anchored) so a call yields at most one match
    return [
        "(call_expression arguments: (arguments . (arrow_function parameters: (formal_parameters) @func_params)))",
        "(call_expression arguments: (arguments . (function_expression parameters: (formal_parameters) @func_params)))",
    ]


def _js_module_decl(declarator):
    """Wrap a variable_declarator pattern in every module-level declaration form."""
    return [
        f"(program (lexical_declaration {declarator}))",
        f"(program (variable_declaration {declarator}))",
        f"(program (export_statement declaration: (lexical_declaration {declarator})))",
        f"(program (export_statement declaration: (variable_declaration {declarator})))",
    ]


def _js_query(typescript=False, jsx=False):
    cls_id = "type_identifier" if typescript else "identifier"
    field_def = "public_field_definition" if typescript else "field_definition"
    field_key = "name" if typescript else "property"
    parts = []

    # ── imports ──
    parts += [
        "(import_statement source: (string) @imp_source)",
        "(export_statement source: (string) @imp_source @imp_reexport)",
        "(import_clause (identifier) @imp_default)",
        "(namespace_import (identifier) @imp_namespace)",
        "(import_specifier name: (identifier) @imp_symbol)",
        "(import_specifier alias: (identifier) @imp_alias)",
        '(call_expression function: (identifier) @_callee (#eq? @_callee "require") arguments: (arguments . (string) @imp_require))',
        "(call_expression function: (import) arguments: (arguments . (string) @imp_dynamic))",
    ]
    if typescript:
        parts.append("(import_require_clause source: (string) @imp_require)")

    # ── classes / types ──
    parts += [
        f"(class_declaration name: ({cls_id}) @class_name)",
        f"(class name: ({cls_id}) @class_name)",
        "(variable_declarator name: (identifier) @class_name value: (class))",
    ]
    if not typescript:
        parts += [
            "(class_declaration name: (identifier) @class_derived (class_heritage (identifier) @class_base))",
            "(class_declaration name: (identifier) @class_derived (class_heritage (member_expression) @class_base))",
        ]
    if typescript:
        parts += [
            "(abstract_class_declaration name: (type_identifier) @class_name)",
            "(class_declaration name: (type_identifier) @class_derived (class_heritage (extends_clause value: (identifier) @class_base)))",
            "(class_declaration name: (type_identifier) @class_derived (class_heritage (extends_clause value: (member_expression) @class_base)))",
            "(class_declaration name: (type_identifier) @class_derived (class_heritage (implements_clause (type_identifier) @class_impl)))",
            "(abstract_class_declaration name: (type_identifier) @class_derived (class_heritage (extends_clause value: (identifier) @class_base)))",
            "(interface_declaration name: (type_identifier) @interface_name)",
            "(interface_declaration name: (type_identifier) @class_derived (extends_type_clause type: (type_identifier) @class_base))",
            "(interface_declaration name: (type_identifier) @class_derived (extends_type_clause type: (generic_type name: (type_identifier) @class_base)))",
            "(type_alias_declaration name: (type_identifier) @type_name)",
            "(enum_declaration name: (identifier) @enum_name)",
            "(internal_module name: (identifier) @namespace_name)",
            "(module name: (_) @namespace_name)",
        ]

    # ── function declarations ──
    parts += [
        "(function_declaration name: (identifier) @func_name parameters: (formal_parameters) @func_params)",
        "(generator_function_declaration name: (identifier) @func_name parameters: (formal_parameters) @func_params)",
        "(method_definition name: [(property_identifier) (private_property_identifier)] @func_name parameters: (formal_parameters) @func_params)",
        f"({field_def} {field_key}: [(property_identifier) (private_property_identifier)] @func_name value: (arrow_function parameters: (formal_parameters) @func_params))",
        f"({field_def} {field_key}: [(property_identifier) (private_property_identifier)] @func_name value: (function_expression parameters: (formal_parameters) @func_params))",
        f"({field_def} {field_key}: [(property_identifier) (private_property_identifier)] @field_name)",
    ]
    if typescript:
        parts += [
            "(function_signature name: (identifier) @func_name parameters: (formal_parameters) @func_params)",
            "(method_signature name: (property_identifier) @func_name parameters: (formal_parameters) @func_params)",
            "(abstract_method_signature name: (property_identifier) @func_name parameters: (formal_parameters) @func_params)",
        ]

    # ── module-level variable-bound functions ──
    for value in _js_value_variants() + _js_wrapped_variants():
        parts += _js_module_decl(f"(variable_declarator name: (identifier) @func_name value: {value})")

    # module-level plain constants (declarators of any value; dedupe against func_name by node)
    parts += _js_module_decl("(variable_declarator name: (identifier) @const_name)")

    # ── CommonJS / prototype assignment style (module level) ──
    for value in _js_value_variants():
        parts.append(
            "(program (expression_statement (assignment_expression "
            f"left: (member_expression object: (_) @func_owner property: (property_identifier) @func_name) right: {value})) "
            '(#not-eq? @func_name "exports"))'
        )
        parts.append(
            f"(program (expression_statement (assignment_expression left: (identifier) @func_name right: {value})))"
        )
    # module.exports = function name(a) {}
    parts.append(
        "(program (expression_statement (assignment_expression "
        "left: (member_expression object: (identifier) @_o property: (property_identifier) @_p) "
        "right: (function_expression name: (identifier) @func_name parameters: (formal_parameters) @func_params)) "
        '(#eq? @_o "module") (#eq? @_p "exports")))'
    )

    # ── module-level object literals: module.exports = {...}, const api = {...}, export default {...} ──
    for value in _js_value_variants():
        pair = f"(object (pair key: (property_identifier) @func_name value: {value}))"
        parts += [
            f"(program (expression_statement (assignment_expression right: {pair})))",
            f"(program (lexical_declaration (variable_declarator value: {pair})))",
            f"(program (variable_declaration (variable_declarator value: {pair})))",
            f"(program (export_statement declaration: (lexical_declaration (variable_declarator value: {pair}))))",
            f"(program (export_statement value: {pair}))",
        ]

    # ── JSX ──
    if jsx:
        parts += [
            "(jsx_element open_tag: (jsx_opening_element name: (identifier) @jsx_component))",
            "(jsx_self_closing_element name: (identifier) @jsx_component)",
            "(jsx_element open_tag: (jsx_opening_element name: (member_expression) @jsx_component_member))",
            "(jsx_self_closing_element name: (member_expression) @jsx_component_member)",
        ]
    return _join(parts)


JS_RELATIONS = r"""
(call_expression function: (identifier) @call_name)
(call_expression function: (member_expression property: (property_identifier) @call_member))
(new_expression constructor: (identifier) @new_name)
(new_expression constructor: (member_expression property: (property_identifier) @new_name))
"""

JS_ENTRY = r"""
(export_statement declaration: (_ name: (_) @export_name))
(export_statement (export_clause (export_specifier name: (identifier) @export_name)))
(export_statement value: (_) @default_export)
(program (expression_statement (assignment_expression left: (member_expression object: (identifier) @_o property: (property_identifier) @commonjs_export) (#eq? @_o "exports"))))
(program (expression_statement (assignment_expression left: (member_expression object: (member_expression object: (identifier) @_m property: (property_identifier) @_e) property: (property_identifier) @commonjs_export) (#eq? @_m "module") (#eq? @_e "exports"))))
(call_expression function: (member_expression object: (identifier) @_app property: (property_identifier) @route_call (#match? @route_call "^(get|post|put|delete|patch|use|all|listen|route)$")))
"""
JS_ENTRY_TS = JS_ENTRY + r"""
(decorator (identifier) @decorator)
(decorator (call_expression function: (identifier) @decorator))
"""

# ═════════════════════════════════════════════════════════════════════════════
# JAVA  (.java)
# ═════════════════════════════════════════════════════════════════════════════
# Edge cases: single-type / wildcard / static imports, package, class,
# interface, enum (with constants), record, @interface, nested types,
# constructors, generics, extends / implements, fields and constants,
# annotations (Spring), main().
JAVA_CORE = r"""
(import_declaration (scoped_identifier) @imp)
(import_declaration (asterisk) @imp_wildcard)
(package_declaration (scoped_identifier) @package_name)
(package_declaration (identifier) @package_name)

(class_declaration name: (identifier) @class_name)
(record_declaration name: (identifier) @class_name)
(interface_declaration name: (identifier) @interface_name)
(annotation_type_declaration name: (identifier) @interface_name)
(enum_declaration name: (identifier) @enum_name)
(enum_constant name: (identifier) @enum_member)

(class_declaration name: (identifier) @class_derived (superclass (type_identifier) @class_base))
(class_declaration name: (identifier) @class_derived (superclass (generic_type (type_identifier) @class_base)))
(class_declaration name: (identifier) @class_derived (super_interfaces (type_list (type_identifier) @class_impl)))
(class_declaration name: (identifier) @class_derived (super_interfaces (type_list (generic_type (type_identifier) @class_impl))))
(interface_declaration name: (identifier) @class_derived (extends_interfaces (type_list (type_identifier) @class_base)))
(record_declaration name: (identifier) @class_derived (super_interfaces (type_list (type_identifier) @class_impl)))

(method_declaration name: (identifier) @func_name parameters: (formal_parameters) @func_params)
(constructor_declaration name: (identifier) @func_name parameters: (formal_parameters) @func_params)

(field_declaration declarator: (variable_declarator name: (identifier) @field_name))
"""
JAVA_RELATIONS = r"""
(method_invocation name: (identifier) @call_name)
(object_creation_expression type: (type_identifier) @new_name)
(object_creation_expression type: (generic_type (type_identifier) @new_name))
"""
JAVA_ENTRY = r"""
(marker_annotation name: (identifier) @annotation)
(annotation name: (identifier) @annotation)
(method_declaration name: (identifier) @entry_main (#eq? @entry_main "main"))
"""

# ═════════════════════════════════════════════════════════════════════════════
# GO  (.go)
# ═════════════════════════════════════════════════════════════════════════════
# Edge cases: grouped imports, alias / dot / blank imports, raw-string paths,
# struct vs interface vs alias vs defined types, `type A = B`, generics,
# methods with pointer / value / generic receivers, interface methods,
# struct fields, embedded types, const / var blocks, func literals bound to
# vars, init / main.
GO_CORE = r"""
(package_clause (package_identifier) @package_name)
(import_spec path: (interpreted_string_literal) @imp)
(import_spec path: (raw_string_literal) @imp)
(import_spec name: [(package_identifier) (dot) (blank_identifier)] @imp_alias)

(type_spec name: (type_identifier) @struct_name type: (struct_type))
(type_spec name: (type_identifier) @interface_name type: (interface_type))
(type_spec name: (type_identifier) @type_name type: [(type_identifier) (qualified_type) (pointer_type) (slice_type) (array_type) (map_type) (channel_type) (function_type) (generic_type)])
(type_alias name: (type_identifier) @type_name)

(field_declaration name: (field_identifier) @field_name)
(field_declaration_list (field_declaration !name type: (type_identifier) @class_embed))
(field_declaration_list (field_declaration !name type: (pointer_type (type_identifier) @class_embed)))

(function_declaration name: (identifier) @func_name parameters: (parameter_list) @func_params)
(method_declaration receiver: (parameter_list) @receiver name: (field_identifier) @func_name parameters: (parameter_list) @func_params)
(method_elem name: (field_identifier) @func_name parameters: (parameter_list) @func_params)

(const_spec name: (identifier) @const_name)
(var_spec name: (identifier) @const_name)
(var_spec name: (identifier) @func_name value: (expression_list . (func_literal parameters: (parameter_list) @func_params)))
(short_var_declaration left: (expression_list (identifier) @func_name) right: (expression_list . (func_literal parameters: (parameter_list) @func_params)))
"""
GO_RELATIONS = r"""
(call_expression function: (identifier) @call_name)
(call_expression function: (selector_expression field: (field_identifier) @call_member))
(composite_literal type: (type_identifier) @new_name)
"""
GO_ENTRY = r"""
(function_declaration name: (identifier) @entry_main (#match? @entry_main "^(main|init)$"))
(call_expression function: (selector_expression field: (field_identifier) @route_call (#match? @route_call "^(HandleFunc|Handle|GET|POST|PUT|DELETE|PATCH|Group|Get|Post|Put|Delete|Patch)$")))
"""

# ═════════════════════════════════════════════════════════════════════════════
# RUST  (.rs)
# ═════════════════════════════════════════════════════════════════════════════
# Edge cases: `use a;` `use a::b;` `use a::{b, c::d};` `use a::*;`
# `use a as b;` `pub use`, `mod x;` (file module), `extern crate`,
# struct / union / enum / trait / type alias, generic impls `impl<T> Foo<T>`,
# `impl Trait for Type`, trait method signatures, async / const / unsafe fn,
# consts and statics, fields, enum variants, macro_rules!, attributes,
# main.
RUST_CORE = r"""
(use_declaration argument: (identifier) @imp)
(use_declaration argument: (scoped_identifier) @imp)
(use_declaration argument: (use_as_clause path: (scoped_identifier) @imp alias: (identifier) @imp_alias))
(use_declaration argument: (use_as_clause path: (identifier) @imp alias: (identifier) @imp_alias))
(use_declaration argument: (use_wildcard (scoped_identifier) @imp @imp_glob))
(use_declaration argument: (use_wildcard (identifier) @imp @imp_glob))
(use_declaration argument: (scoped_use_list path: (_) @imp @imp_from))
(use_list (identifier) @imp_symbol)
(use_list (scoped_identifier) @imp_symbol)
(use_list (use_as_clause path: (_) @imp_symbol alias: (identifier) @imp_alias))
(scoped_use_list path: (_) @imp_from)
(mod_item name: (identifier) @imp @mod_name !body)
(mod_item name: (identifier) @mod_name body: (declaration_list))
(extern_crate_declaration name: (identifier) @imp)

(struct_item name: (type_identifier) @struct_name)
(union_item name: (type_identifier) @struct_name)
(enum_item name: (type_identifier) @enum_name)
(enum_variant name: (identifier) @enum_member)
(trait_item name: (type_identifier) @interface_name)
(type_item name: (type_identifier) @type_name)
(impl_item type: (type_identifier) @impl_for)
(impl_item type: (generic_type type: (type_identifier) @impl_for))
(impl_item type: (scoped_type_identifier name: (type_identifier) @impl_for))
(impl_item trait: (type_identifier) @impl_trait type: (type_identifier) @impl_for)
(impl_item trait: (generic_type type: (type_identifier) @impl_trait) type: (type_identifier) @impl_for)
(trait_item name: (type_identifier) @class_derived bounds: (trait_bounds (type_identifier) @class_base))

(function_item name: (identifier) @func_name parameters: (parameters) @func_params)
(function_signature_item name: (identifier) @func_name parameters: (parameters) @func_params)

(const_item name: (identifier) @const_name)
(static_item name: (identifier) @const_name)
(field_declaration name: (field_identifier) @field_name)
(macro_definition name: (identifier) @macro_name)
"""
RUST_RELATIONS = r"""
(call_expression function: (identifier) @call_name)
(call_expression function: (scoped_identifier name: (identifier) @call_name))
(call_expression function: (field_expression field: (field_identifier) @call_member))
(macro_invocation macro: (identifier) @macro_call)
(struct_expression name: (type_identifier) @new_name)
"""
RUST_ENTRY = r"""
(function_item name: (identifier) @entry_main (#eq? @entry_main "main"))
(attribute_item (attribute (identifier) @attribute))
(attribute_item (attribute (scoped_identifier) @attribute))
"""

# ═════════════════════════════════════════════════════════════════════════════
# C  (.c)  and  C++  (.cpp .cc .cxx .hpp .hh .hxx)  and headers (.h)
# ═════════════════════════════════════════════════════════════════════════════
# Edge cases: quote vs system includes; struct / union / enum DEFINITIONS only
# (not every `struct foo *p` use); typedefs; function definitions returning
# pointers / references; header prototypes; static / inline; macros and
# function-like macros; globals; fields; enum members.
# C++: in-class (field_identifier) methods, out-of-class Foo::bar() and
# Ns::Foo::bar(), constructors, destructors, operators, templates,
# namespaces (incl. a::b::c), using / using namespace / using X = Y,
# class / struct with base classes, enum class, in-class method declarations.
def _c_decl_variants(name_pattern, params_capture="@func_params"):
    """function_declarator wrapped in 0-2 pointer levels (char *f(), char **f())."""
    core = f"(function_declarator declarator: {name_pattern} parameters: (parameter_list) {params_capture})"
    return [
        core,
        f"(pointer_declarator declarator: {core})",
        f"(pointer_declarator declarator: (pointer_declarator declarator: {core}))",
    ]


def _cpp_decl_variants(name_pattern):
    base = _c_decl_variants(name_pattern)
    core = base[0]
    return base + [
        f"(reference_declarator ({core}))",
        f"(reference_declarator (pointer_declarator declarator: {core}))",
    ]


def _c_query(cpp=False, header=False):
    parts = []
    parts += [
        "(preproc_include path: (string_literal) @imp)",
        "(preproc_include path: (system_lib_string) @imp_system)",
        "(preproc_def name: (identifier) @const_name)",
        "(preproc_function_def name: (identifier) @macro_name)",
    ]
    variants = _cpp_decl_variants if cpp else _c_decl_variants

    # definitions
    for d in variants("(identifier) @func_name"):
        parts.append(f"(function_definition declarator: {d})")
    # prototypes (headers only; in .c files they would duplicate the definition)
    if header:
        for d in variants("(identifier) @func_name"):
            parts.append(f"(declaration declarator: {d})")

    # types: definitions only (must have a body)
    parts += [
        "(struct_specifier name: (type_identifier) @struct_name body: (field_declaration_list))",
        "(union_specifier name: (type_identifier) @struct_name body: (field_declaration_list))",
        "(enum_specifier name: (type_identifier) @enum_name body: (enumerator_list))",
        "(enumerator name: (identifier) @enum_member)",
        "(type_definition declarator: (type_identifier) @type_name)",
        "(field_declaration declarator: (field_identifier) @field_name)",
        "(translation_unit (declaration declarator: (init_declarator declarator: (identifier) @const_name)))",
        "(translation_unit (declaration declarator: (identifier) @const_name))",
    ]

    if cpp:
        parts += [
            "(class_specifier name: (type_identifier) @class_name body: (field_declaration_list))",
            "(class_specifier name: (type_identifier) @class_derived (base_class_clause (type_identifier) @class_base))",
            "(struct_specifier name: (type_identifier) @class_derived (base_class_clause (type_identifier) @class_base))",
            "(namespace_definition name: (namespace_identifier) @namespace_name)",
            "(namespace_definition name: (nested_namespace_specifier) @namespace_name)",
            "(using_declaration (qualified_identifier) @imp_using)",
            "(using_declaration (identifier) @imp_using)",
            "(alias_declaration name: (type_identifier) @type_name)",
            "(namespace_alias_definition name: (namespace_identifier) @imp_alias)",
        ]
        # in-class methods defined inline: field_identifier declarator
        for d in _cpp_decl_variants("(field_identifier) @func_name"):
            parts.append(f"(function_definition declarator: {d})")
        # in-class method declarations (API of a class, common in headers)
        for d in _cpp_decl_variants("(field_identifier) @func_name"):
            parts.append(f"(field_declaration declarator: {d})")
        # out-of-class definitions: Foo::bar, ns::Foo::bar (owner = full scope)
        for d in _cpp_decl_variants("(qualified_identifier scope: (_) @func_owner name: (identifier) @func_name)"):
            parts.append(f"(function_definition declarator: {d})")
        for d in _cpp_decl_variants("(qualified_identifier scope: (_) @func_owner name: (destructor_name) @func_name)"):
            parts.append(f"(function_definition declarator: {d})")
        # destructors / operators / constructors with special name nodes
        for d in _cpp_decl_variants("(destructor_name) @func_name"):
            parts.append(f"(function_definition declarator: {d})")
            parts.append(f"(field_declaration declarator: {d})")
        for d in _cpp_decl_variants("(operator_name) @func_name"):
            parts.append(f"(function_definition declarator: {d})")
            parts.append(f"(field_declaration declarator: {d})")
        if header:
            for d in _cpp_decl_variants("(qualified_identifier scope: (_) @func_owner name: (identifier) @func_name)"):
                parts.append(f"(declaration declarator: {d})")
    return _join(parts)


C_RELATIONS = r"""
(call_expression function: (identifier) @call_name)
(call_expression function: (field_expression field: (field_identifier) @call_member))
"""
CPP_RELATIONS = C_RELATIONS + r"""
(call_expression function: (qualified_identifier name: (identifier) @call_name))
(new_expression type: (type_identifier) @new_name)
"""
C_ENTRY = r"""
(function_definition declarator: (function_declarator declarator: (identifier) @entry_main (#eq? @entry_main "main")))
"""


# ═════════════════════════════════════════════════════════════════════════════
# Assembly
# ═════════════════════════════════════════════════════════════════════════════
def _entry(grammar, query, relations=None, entry=None, imports=("imp",), extra=None):
    cfg = {
        "grammar": grammar,
        "parser": lang_pack.get_parser(grammar),
        "lang_obj": lang_pack.get_language(grammar),
        "query": query,
        "relations_query": relations or "",
        "entry_query": entry or "",
        # which captures hold "what this file imports" (parse.py should read this
        # instead of hard-coding extensions)
        "import_captures": list(imports),
    }
    if extra:
        cfg.update(extra)
    return cfg


@lru_cache(maxsize=1)
def get_config():
    JS_IMPORTS = ("imp_source", "imp_require", "imp_dynamic")
    cfg = {}

    py = _entry("python", _join(PY_CORE), PY_RELATIONS, PY_ENTRY, ("imp", "imp_from", "imp_dynamic"))
    cfg[".py"] = py
    cfg[".pyi"] = dict(py)

    js = _entry("javascript", _js_query(False, False), JS_RELATIONS, JS_ENTRY, JS_IMPORTS)
    jsx = _entry("javascript", _js_query(False, True), JS_RELATIONS, JS_ENTRY, JS_IMPORTS)
    for ext in (".js", ".mjs", ".cjs"):
        cfg[ext] = dict(js)
    cfg[".jsx"] = jsx

    ts = _entry("typescript", _js_query(True, False), JS_RELATIONS, JS_ENTRY_TS, JS_IMPORTS)
    for ext in (".ts", ".mts", ".cts"):
        cfg[ext] = dict(ts)
    cfg[".tsx"] = _entry("tsx", _js_query(True, True), JS_RELATIONS, JS_ENTRY_TS, JS_IMPORTS)

    cfg[".java"] = _entry("java", JAVA_CORE, JAVA_RELATIONS, JAVA_ENTRY, ("imp",))
    cfg[".go"] = _entry("go", GO_CORE, GO_RELATIONS, GO_ENTRY, ("imp",))
    cfg[".rs"] = _entry("rust", RUST_CORE, RUST_RELATIONS, RUST_ENTRY, ("imp", "imp_from"))

    c = _entry("c", _c_query(cpp=False, header=False), C_RELATIONS, C_ENTRY, ("imp",))
    cfg[".c"] = c

    cpp = _entry("cpp", _c_query(cpp=True, header=False), CPP_RELATIONS, C_ENTRY, ("imp", "imp_using"))
    for ext in (".cpp", ".cc", ".cxx"):
        cfg[ext] = dict(cpp)

    hpp = _entry("cpp", _c_query(cpp=True, header=True), CPP_RELATIONS, C_ENTRY, ("imp", "imp_using"))
    for ext in (".hpp", ".hh", ".hxx"):
        cfg[ext] = dict(hpp)

    if HEADER_LANGUAGE == "cpp":
        cfg[".h"] = dict(hpp)
    else:
        cfg[".h"] = _entry("c", _c_query(cpp=False, header=True), C_RELATIONS, C_ENTRY, ("imp",))

    return cfg


@lru_cache(maxsize=None)
def get_query(ext, kind="query"):
    """Compiled Query for a file extension. kind: query | relations_query | entry_query."""
    c = get_config().get(ext)
    if not c or not c.get(kind):
        return None
    return Query(c["lang_obj"], c[kind])      # Query() replaces the deprecated Language.query()