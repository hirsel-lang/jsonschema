#!/usr/bin/env python3
"""Writes corpus.hirsel from the vendored JSON-Schema-Test-Suite files in suite/tests.

Usage: tools/suite_corpus.py [--check] HIRSEL
HIRSEL is the hirsel executable that formats the output. --check compares the committed
corpus.hirsel with a fresh one instead of writing it.

Each test case that applies to release 2020 becomes either `expect` lines (the schema uses
only supported keywords, so every test must give the suite's verdict) or one `refuse` line
(compile must return Invalid). `refused` below is this tool's own reading of DESIGN.md
JS-3 to JS-5; the laws fail when it and `compile` disagree.
"""
import json
import pathlib
import subprocess
import sys
import tempfile

PIN = "e2a68a15cd490750fd6b95e604e4054d7d978d1f"
RELEASE = 2020
ROOT = pathlib.Path(__file__).resolve().parent.parent
TYPES = {"null", "boolean", "object", "array", "number", "string", "integer"}
IGNORED = {"title", "description", "$comment", "default", "examples", "deprecated",
           "readOnly", "writeOnly", "contentEncoding", "contentMediaType", "contentSchema"}
# The Unicode properties hirsel.ai/regex has data for (its RE-2): Decimal_Number and
# White_Space, under their UAX44-LM3 normalized names.
PROPERTIES = {"nd", "digit", "decimalnumber", "gc=nd", "gc=decimalnumber",
              "generalcategory=nd", "generalcategory=decimalnumber", "whitespace", "space",
              "wspace"}
DIALECT = "https://json-schema.org/draft/2020-12/schema"
# Format cases that need a format implementation. The package ships none (JS-6).
SKIPPED_TAG = "format-assertion"


class Num(str):
    """A JSON number kept as its spelling."""


def load(text):
    return json.loads(text, parse_float=Num, parse_int=Num)


def dump(value):
    if isinstance(value, Num):
        return str(value)
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        return "[" + ",".join(dump(x) for x in value) + "]"
    return "{" + ",".join(json.dumps(k) + ":" + dump(v) for k, v in value.items()) + "}"


def applies(compatibility):
    """The suite README's isCompatible, for RELEASE."""
    if compatibility is None:
        return True
    ok = True
    for part in compatibility.split(","):
        if part.startswith("<="):
            version = int(part[2:])
            ok = RELEASE <= version
        elif part.startswith("="):
            version = int(part[1:])
            ok = RELEASE == version
        else:
            version = int(part)
            ok = RELEASE >= version
        if RELEASE <= version:
            break
    return ok


def token(name):
    return "/" + name.replace("~", "~0").replace("/", "~1")


def percent_decode(text):
    out = bytearray()
    raw = text.encode()
    i = 0
    while i < len(raw):
        if raw[i] == 0x25:
            out.append(int(raw[i + 1:i + 3].decode(), 16))
            i += 3
        else:
            out.append(raw[i])
            i += 1
    return out.decode()


class Refused(Exception):
    pass


def property_name(name):
    name = "".join(c for c in name.lower() if c not in " _-")
    return name[2:] if name.startswith("is") else name


def pattern_refusal(pattern):
    """Why hirsel.ai/regex refuses a pattern after the ECMA-262 rewrite, or None (JS-6a)."""
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if c == "\\" and i + 1 < len(pattern):
            e = pattern[i + 1]
            if e in "123456789" or e == "k":
                return "a backreference"
            if e in "pP" and i + 2 < len(pattern) and pattern[i + 2] == "{":
                name = pattern[i + 3:pattern.index("}", i)]
                if property_name(name) not in PROPERTIES:
                    return "the Unicode property \\%s{%s}, which hirsel.ai/regex has no data for" % (e, name)
            i += 2
            continue
        if pattern.startswith(("(?=", "(?!", "(?<=", "(?<!"), i):
            return "look-around"
        i += 1
    return None


def walk(schema, path, root, found, refs):
    found.add(path)
    if schema is True or schema is False:
        return
    if not isinstance(schema, dict):
        raise Refused("a schema that is not an object or boolean")
    for key, value in schema.items():
        here = path + token(key)
        if key in IGNORED:
            continue
        if key == "$schema":
            if not root or value != DIALECT:
                raise Refused("$schema")
        elif key == "$id":
            if not root or not isinstance(value, str) or "#" in value:
                raise Refused("$id")
        elif key == "$ref":
            if not isinstance(value, str) or not value.startswith("#"):
                raise Refused("external $ref")
            refs.append(percent_decode(value[1:]))
        elif key in ("properties", "$defs", "definitions"):
            for name, sub in value.items():
                walk(sub, here + token(name), False, found, refs)
        elif key in ("prefixItems", "allOf", "anyOf", "oneOf"):
            for i, sub in enumerate(value):
                walk(sub, here + "/" + str(i), False, found, refs)
        elif key in ("additionalProperties", "items", "not"):
            walk(value, here, False, found, refs)
        elif key == "pattern":
            why = pattern_refusal(value)
            if why is not None:
                raise Refused("pattern: " + why)
        elif key == "type":
            names = value if isinstance(value, list) else [value]
            if not all(name in TYPES for name in names):
                raise Refused("type")
        elif key in ("const", "enum", "minimum", "maximum", "exclusiveMinimum",
                     "exclusiveMaximum", "minLength", "maxLength", "format", "minItems",
                     "maxItems", "required"):
            pass
        else:
            raise Refused(key)


def refused(schema):
    """The keyword that makes compile refuse the schema, or None."""
    found, refs = set(), []
    try:
        walk(schema, "", True, found, refs)
    except Refused as e:
        return str(e)
    for ref in refs:
        if ref not in found:
            return "$ref to a location that is not a subschema"
    return None


def quote(text):
    assert all(32 <= ord(c) < 127 for c in text), text
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def law_name(path):
    stem = path.relative_to(ROOT / "suite" / "tests").with_suffix("")
    return "suite_" + "_".join(stem.parts).replace("-", "_").lower()


def restates_a_law(path, lines):
    """A file left out of the corpus because each of its cases repeats one branch a law in
    laws.hirsel already pins. Without a format check every `format-*` test is the no-op of
    js6_format_is_the_callers_check. A file with no compiling case only repeats a refusal:
    an unsupported keyword or nested `$id` (js8_first_error_path), an external `$ref`
    (js5_external_ref_is_refused), or a `$schema` that is not 2020-12, which `vocabulary`
    keeps."""
    if path.name.startswith("format-"):
        return True
    return path.name != "vocabulary.json" and not any(
        line.startswith("    expect(") for line in lines)


def generate():
    out = [
        "// Generated by tools/suite_corpus.py from JSON-Schema-Test-Suite " + PIN + ".",
        "// Do not edit. `expect` and `refuse` are in laws.hirsel.",
    ]
    for path in sorted((ROOT / "suite" / "tests").rglob("*.json")):
        lines = []
        for case in load(path.read_text())["tests"]:
            if not applies(case.get("compatibility")):
                continue
            if SKIPPED_TAG in case.get("tags", []):
                continue
            schema = dump(case["schema"])
            why = refused(case["schema"])
            if why is None and "externalSchemas" in case:
                raise SystemExit("%s: %s needs external schemas" % (path, case["description"]))
            if why is not None:
                lines.append("    // " + why)
                lines.append("    refuse(%s, %s)?" % (quote(schema), quote(case["description"])))
                continue
            for test in case["tests"]:
                label = case["description"] + ": " + test["description"]
                lines.append("    expect(%s, %s, %s, %s)?" % (
                    quote(schema), quote(dump(test["data"])),
                    "true" if test["valid"] is True else "false", quote(label)))
        if not lines:
            raise SystemExit("%s has no case for release %d; remove it" % (path, RELEASE))
        if restates_a_law(path, lines):
            continue
        out += ["", "@test", "fn %s() -> Result[(), String] {" % law_name(path)]
        out += lines
        out += ["    Ok(())", "}"]
    return "\n".join(out) + "\n"


def main(argv):
    check = "--check" in argv
    args = [a for a in argv if a != "--check"]
    if len(args) != 1:
        raise SystemExit(__doc__)
    with tempfile.TemporaryDirectory() as scratch:
        fresh = pathlib.Path(scratch) / "corpus.hirsel"
        fresh.write_text(generate())
        subprocess.run([args[0], "fmt", str(fresh)], check=True)
        text = fresh.read_text()
    target = ROOT / "corpus.hirsel"
    if check:
        if target.read_text() != text:
            raise SystemExit("corpus.hirsel is stale; run tools/suite_corpus.py")
    else:
        target.write_text(text)


if __name__ == "__main__":
    main(sys.argv[1:])
