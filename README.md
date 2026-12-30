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

`conforms(schema, value, format)` gives only the verdict: `Ok(true)` for exactly the values that
`check` accepts. Call it when the program doesn't need to know where a value fails, because it stops
at the failure and builds no path or reason. `check` costs the same for a value it accepts.

## Bounds

Schemas are untrusted input. `defaults()` allows 64 levels of schema application and one
million work units. Build a `Bounds(depth, work)` to lower either. A `$ref` counts as a
level, so a reference cycle that consumes no input ends with `Exceeded(Depth)`. Every loop
in `check` pays a work unit for each step, so nested `anyOf` and `oneOf` end with
`Exceeded(Work)`. A bound reached inside `anyOf`, `oneOf`, `not`, `if` or `contains` ends the whole
check; it never counts as a branch that failed.

## Keywords

Every keyword of draft 2020-12 but `$vocabulary`:

- for every value: `type`, `const`, `enum`, `$ref`, `$dynamicRef`, `allOf`, `anyOf`, `oneOf`, `not`,
  `if`, `then` and `else`;
- numbers: `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum` and `multipleOf`;
- strings: `minLength`, `maxLength`, `pattern` and `format`;
- arrays: `prefixItems`, `items`, `contains`, `minContains`, `maxContains`, `minItems`, `maxItems`,
  `uniqueItems` and `unevaluatedItems`;
- objects: `properties`, `patternProperties`, `additionalProperties`, `propertyNames`, `required`,
  `minProperties`, `maxProperties`, `dependentRequired`, `dependentSchemas` and
  `unevaluatedProperties`;
- to hold and name subschemas: `$defs`, `definitions`, `$anchor` and `$dynamicAnchor`.

Boolean schemas and object schemas are supported. The annotations `title`, `description`,
`$comment`, `default`, `examples`, `deprecated`, `readOnly`, `writeOnly`, `contentEncoding`,
`contentMediaType` and `contentSchema` are ignored. `$schema` naming 2020-12 and a `$id` without a
fragment are accepted at the root.

`compile` refuses these, each with the place in the schema:

| Refused | Why |
|---|---|
| A reference to another document or to a `$id` | The package fetches nothing. A `$ref` is `#`, `#` and a JSON Pointer to a subschema, or `#` and an anchor. |
| `$id` below the root | It starts a second document inside the first. |
| `$vocabulary`, and `$schema` naming another dialect | They change what the keywords mean. |
| Every keyword the package doesn't know, `dependencies` of older drafts included | An ignored misspelling of `maxLength` would accept values the author meant to reject. |
| Look-around, backreferences, and Unicode properties other than `Decimal_Number` and `White_Space` in a pattern | `hirsel.ai/regex` searches in linear time and doesn't have them. |
| A pattern over the regex size limit | It would take too much memory. |
| A `multipleOf` with more than 19 digits | Its exact remainder doesn't fit a machine word. |

- `format` accepts every string unless the caller passes a check. With
  `Some(f)`, `check` calls `f(name, text)` for each `format` keyword applied to a string.
  The package ships no format checks.
- Numbers are compared as exact decimals, never as floats. `1.0` is an integer. Lengths
  count Unicode code points.
- `uniqueItems`, `const` and `enum` compare by value: `1`, `1.0` and `10e-1` are equal.
- `pattern` is compiled once with `hirsel.ai/regex` and is not anchored. The package
  rewrites the ECMA-262 escapes whose meaning differs from Rust's (`\d`, `\w`, `\s`, `\b`,
  `.`, `\cX` and a few class forms) so they keep their ECMA-262 meaning. The names in
  `patternProperties` are patterns too. DESIGN.md JS-6a lists each difference.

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
| Checked | 1,325 tests | The schema uses only supported keywords, so each test must get the suite's verdict. |
| Refused | 73 cases | `refusal` in `suite.hirsel` names a keyword JS-3 to JS-6a refuse, and `compile` must refuse the schema too. |
| Skipped: not for 2020-12 | 98 cases | The case's `compatibility` excludes release 2020. |
| Skipped: `format-assertion` | 22 cases | The case needs a format implementation. The package ships none (JS-6). |

A file with no checked or refused case fails the law, and so does a case that needs
`externalSchemas`. Of the refused cases, 47 have a `$ref` to another document or to a `$id`, 9 a
nested `$id`, 7 the older `dependencies`, 4 another `$schema`, 5 an unknown keyword, and 1 a
`$ref` to a location that is not a subschema.
The law needs the read-only `suite` directory: `hirsel test . --all --grant Fs --fixture suite=suite`.

`laws.hirsel` holds the cases the suite cannot state, with expectations derived by hand
from DESIGN.md:

- the work units of every keyword, with each lower work and depth bound tried on the same value;
- a `$ref` cycle that reaches the depth bound, nested `oneOf` that reaches the work bound, and the
  depth bound in `compile`;
- `uniqueItems` on long arrays whose equal items are written differently;
- the JSON Pointer of the first error in an instance and in a schema, and the order of the keywords;
- references to other documents, malformed percent escapes, and a root `$id` with a fragment;
- the caller's format check;
- `pattern` refusals, `.` against every ECMA-262 line terminator, ASCII word boundaries and the work
  charge.

Each case gives its value to `check` and to `conforms`, and the two must agree.
