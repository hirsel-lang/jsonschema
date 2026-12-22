# hirsel.ai/jsonschema

A bounded JSON Schema draft 2020-12 validator for Hirsel, for schemas a program loads while
it runs. The package is `hirsel.ai/jsonschema@1`: pure Hirsel, `authority: []`, and it
depends on `std@1` and `hirsel.ai/regex@2`. [DESIGN.md](DESIGN.md) is the full contract, rules JS-1 to JS-9.

## Validating

```hirsel
fn load(text: String) -> Result[jsonschema.Schema, String] {
    region r {
        let Ok(document) = std.json.parse(r, text) else {
            return Error("the schema is not JSON")
        }
        match jsonschema.compile(document, jsonschema.defaults()) {
            Ok(take schema) => Ok(take schema),
            Error(invalid) => Error("invalid schema at `\(invalid.path)`: \(invalid.reason)"),
        }
    }
}

fn accepts(schema: jsonschema.Schema, value: std.json.Json) -> bool {
    match jsonschema.check(schema, value, None) {
        Ok(_) => true,
        Error(Violation(path: _, reason: _)) => false,
        Error(Exceeded(_)) => false,
    }
}
```

Parse the schema text with `std.json.parse` and pass the document to `compile`. It checks
the whole document once and returns a `Schema`, or `Invalid` with the JSON Pointer and
reason of the first error. A `Schema` owns its tables, outlives the document's region and
is `shareable + send`, so a program compiles a schema once and checks with it from any task.

`check(schema, value, format)` applies the schema to one parsed value. It returns `Ok(())`,
or the first error: `Violation(path, reason)` with a JSON Pointer into the value, or
`Exceeded(Depth)` or `Exceeded(Work)` when a bound stopped the check. `Exceeded` is not a
verdict on the value.

## Bounds

Schemas are untrusted input. `defaults()` allows 64 levels of schema application and one
million work units. Build a `Bounds(depth, work)` to lower either. A `$ref` counts as a
level, so a reference cycle that consumes no input ends with `Exceeded(Depth)`. Every loop
in `check` pays a work unit for each step, so nested `anyOf` and `oneOf` end with
`Exceeded(Work)`. A bound reached inside `anyOf`, `oneOf` or `not` ends the whole check; it
never counts as a branch that failed.

## Keywords

`type`, `const`, `enum`, `required`, `properties`, `additionalProperties`, `items`,
`prefixItems`, `minLength`, `maxLength`, `minimum`, `maximum`, `exclusiveMinimum`,
`exclusiveMaximum`, `minItems`, `maxItems`, `allOf`, `anyOf`, `oneOf`, `not`, `format`,
`pattern`, `$defs`, `definitions` and `$ref`. Boolean schemas and object schemas are supported.

- A `$ref` is `#` or `#` and a JSON Pointer to a subschema of the same document, such as
  `#/$defs/name`. Every other `$ref` names another document and is an invalid schema.
- `title`, `description`, `$comment`, `default`, `examples`, `deprecated`, `readOnly` and
  `writeOnly` are ignored, and so are the annotations `contentEncoding`,
  `contentMediaType` and `contentSchema`. `$schema` naming 2020-12 and a `$id` without a
  fragment are accepted at the root.
- **Every other keyword is an invalid schema.** That covers the 2020-12 keywords this
  package does not implement, such as `patternProperties`, `if`, `contains`, `uniqueItems`,
  `multipleOf`, `dependentSchemas`, `unevaluatedProperties`, `$anchor` and `$dynamicRef`,
  and every keyword it does not know. An ignored misspelling of `maxLength` would accept
  values the author meant to reject.
- `format` accepts every string unless the caller passes a check. With
  `Some(f)`, `check` calls `f(name, text)` for each `format` keyword applied to a string.
  The package ships no format checks.
- Numbers are compared as exact decimals, never as floats. `1.0` is an integer. Lengths
  count Unicode code points.

- `pattern` is compiled once with `hirsel.ai/regex` and is not anchored. The package
  rewrites the ECMA-262 escapes whose meaning differs from Rust's (`\d`, `\w`, `\s`, `\b`,
  `.`, `\cX` and a few class forms) so they keep their ECMA-262 meaning. Look-around,
  backreferences, Unicode properties other than `Decimal_Number` and `White_Space`, and a
  pattern over the regex size limit are an invalid schema. DESIGN.md JS-6a lists each
  difference.

`std_json_schema_shapes_compile` in `laws.hirsel` compiles every shape `std.json.schema`
writes and checks it against values std encodes and values it never writes.

## Laws

`suite.hirsel` reads the vendored
[JSON-Schema-Test-Suite](https://github.com/json-schema-org/JSON-Schema-Test-Suite) at
`e2a68a15cd490750fd6b95e604e4054d7d978d1f` (MIT, `suite/LICENSE`) at test time. `suite/tests`
holds every file of the suite's `validation/tests` that has a case for release 2020, except
`optional/format-regex.json` (6 cases) and `optional/format-time.json` (1 case): each of their
cases is tagged `format-assertion`, so the law would skip them all. The suite's `annotations`
tests are not used, since the package returns no annotations. The law `json_schema_test_suite`
walks all 68 files, `optional/` included, and puts every case in exactly one row:

| Outcome | Count | Rule |
|---|---|---|
| Checked | 760 tests | The schema uses only supported keywords, so each test must get the suite's verdict. |
| Refused | 240 cases | `refusal` in `suite.hirsel` names a keyword JS-3 to JS-6a refuse, and `compile` must refuse the schema too. |
| Skipped: not for 2020-12 | 98 cases | The case's `compatibility` excludes release 2020. |
| Skipped: `format-assertion` | 22 cases | The case needs a format implementation. The package ships none (JS-6). |

A file with no checked or refused case fails the law, and so does a case that needs
`externalSchemas`. The refused cases use `patternProperties`, `$anchor`, a nested `$id`, a
`$ref` to another document, `multipleOf`, look-around or backreferences in `pattern`, or
another unsupported keyword, or they use a `$ref` to a location that is not a subschema.
The law needs the read-only `suite` directory: `hirsel test . --all --grant Fs --fixture suite=suite`.

`laws.hirsel` holds the cases the suite cannot state, with expectations derived by hand
from DESIGN.md: a `$ref` cycle that reaches the depth bound, nested `oneOf` that reaches
the work bound at an exact unit count, references to other documents, the JSON Pointer of
the first error in an instance and in a schema, malformed `$ref` percent escapes, a root
`$id` with a fragment, the depth bound in `compile`, the caller's format check, `pattern`
refusals, `.` against every ECMA-262 line terminator, ASCII word boundaries and the work
charge, and every schema shape `std.json.schema` writes.
