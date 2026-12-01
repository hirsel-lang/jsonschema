# hirsel.ai/jsonschema design

The package validates a JSON value against a JSON Schema draft 2020-12 document at run
time. Schemas are untrusted input that a program loads while it runs. The package is pure
Hirsel, has `authority: []` and depends on `std@1` only. It has one module, `jsonschema`.

Rules are numbered JS-1 to JS-9. The laws cite them.

## JS-1: API

```hirsel
pub type Bounds { depth: u64, work: u64 }
pub type Invalid { path: String, reason: String }
pub type Bound: key = Depth | Work
pub type Failure = Violation(path: String, reason: String) | Exceeded(Bound)
pub opaque type Schema: shareable + send

pub fn defaults() -> Bounds
pub fn compile(schema: std.json.Json, bounds: Bounds) -> Result[Schema, Invalid]
pub fn check(schema: Schema, value: std.json.Json,
    format: Option[scoped fn(String, String) -> bool]) -> Result[(), Failure]
```

A caller parses the schema text with `std.json.parse` and passes the document to `compile`.
`compile` checks the whole document once and returns a `Schema`. A `Schema` is proof that
the document is a schema this package supports. `check` never reports an invalid schema.

A `Schema` owns everything it needs. It borrows nothing from the schema document, so the
document's region can close after `compile` returns. A program compiles a schema once when
it loads it and keeps the `Schema` for every later check. A `Schema` is `shareable + send`.
It holds the bounds it was compiled with.

Schema documents and instances are `std.json.Json` values. The package has no public JSON
type of its own. A `Schema` cannot hold part of a region document, so `compile` copies each
`const` and `enum` value into a private owned form.

`check` applies the schema to one parsed value. The value may be in any region. `check`
returns `Ok(())` when the value is valid. It reports the first error only (JS-8).

## JS-2: Bounds

`defaults()` returns `Bounds(depth: 64, work: 1000000)`. A caller lowers either number by
building its own `Bounds`. A `depth` above 64 is read as 64. `work` has no upper limit.

**Depth.** Applying a schema to a value is one level. The root application is level 1.
Each of `$ref`, `properties`, `additionalProperties`, `items`, `prefixItems`, `allOf`,
`anyOf`, `oneOf` and `not` applies its subschema one level deeper. A `$ref` counts, so a
reference cycle that consumes no input stops at the bound. An application at a level above
`depth` returns `Error(Exceeded(Depth))`.

`compile` uses the same number for the schema document. A subschema nested more than
`depth` subschemas below the root returns `Invalid` at that subschema, with a reason that
names the depth bound.

**Work.** `check` counts units against `work`:

- one for each value in the instance, counted once before the schema is applied (JS-7);
- one for each application of a schema to a value;
- one for each name in a `required` list that is applied, and one for each member of the
  object it is applied to;
- one for each member of an object that `properties` or `additionalProperties` is applied
  to;
- one for each pair of values compared by `const` or `enum`, and one for each member of an
  object compared;
- one for each 256 bytes of a string that `minLength` or `maxLength` counts, or that
  `const` or `enum` compares.

Every loop in `check` pays a unit for each step, so the time of a check is bounded by
`work` whatever the schema and the instance are. The caller's `format` check is not
counted.

The unit that would pass `work` returns `Error(Exceeded(Work))`. Nested `anyOf` and
`oneOf` therefore stop after at most `work` applications.

**No bound changes an answer.** `Exceeded` is not a verdict. A bound reached inside
`anyOf`, `oneOf` or `not` ends the whole check with `Exceeded`; it is never counted as a
branch that failed or passed.

`compile` takes time O(n log n) in the size of the schema document and visits each value in
it a fixed number of times. It needs no work bound. The caller bounds the document's size
when it parses it.

Allocation is charged to the caller's byte limit. A refused allocation raises `Capacity`,
as it does everywhere in Hirsel.

## JS-3: Keywords

A schema is `true`, `false` or an object. `true` and `{}` accept every value. `false`
accepts none.

| Keyword | Value `compile` requires | Applies to |
|---|---|---|
| `type` | one type name, or an array of type names | every value |
| `const` | any value | every value |
| `enum` | an array | every value |
| `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum` | a number | numbers |
| `minLength`, `maxLength` | a non-negative integer | strings |
| `format` | a string | strings (JS-6) |
| `minItems`, `maxItems` | a non-negative integer | arrays |
| `prefixItems` | a non-empty array of schemas | arrays |
| `items` | a schema | arrays |
| `required` | an array of strings | objects |
| `properties` | an object whose values are schemas | objects |
| `additionalProperties` | a schema | objects |
| `$ref` | a string (JS-5) | every value |
| `allOf`, `anyOf`, `oneOf` | a non-empty array of schemas | every value |
| `not` | a schema | every value |
| `$defs`, `definitions` | an object whose values are schemas | nothing; `$ref` targets |

The type names are `null`, `boolean`, `object`, `array`, `number`, `string` and `integer`.
A keyword that applies to one kind of value accepts every value of another kind.
`items` applies to the elements after those that `prefixItems` covers.
`additionalProperties` applies to the members that `properties` does not name.
`$ref` applies together with the keywords beside it.
`definitions` is not a 2020-12 keyword. It is accepted as a second name for `$defs`
because documents written for older drafts still use it.

Repeated type names, repeated `required` names and repeated `enum` values are accepted.
They do not change the result. An empty `enum` and an empty `type` array are accepted and
match no value.

Every subschema in the document is compiled, including the ones under `$defs` that no
`$ref` names. A malformed subschema anywhere makes the document invalid.

## JS-4: Refusals

`compile` returns `Invalid` for every document it does not fully support. It never ignores
a keyword that could reject a value.

- **Every other keyword is refused.** A keyword that is not in the JS-3 table and not in
  the ignored list below makes the schema invalid. This covers the 2020-12 keywords this
  package does not implement: `pattern`, `patternProperties`, `propertyNames`,
  `unevaluatedItems`, `unevaluatedProperties`, `dependentSchemas`, `dependentRequired`,
  `if`, `then`, `else`, `contains`, `minContains`, `maxContains`, `uniqueItems`,
  `multipleOf`, `minProperties`, `maxProperties`, `$anchor`, `$dynamicRef`,
  `$dynamicAnchor`, `$vocabulary`, `contentEncoding`, `contentMediaType` and
  `contentSchema`. It also covers every keyword the package does not know, including
  misspelled keywords and vendor extensions. The specification lets a validator ignore an
  unknown keyword. This package refuses it, because an ignored misspelling of `maxLength`
  accepts values the author meant to reject. The reason text names the keyword.
- **Ignored keywords.** `title`, `description`, `$comment`, `default`, `examples`,
  `deprecated`, `readOnly` and `writeOnly` are ignored with any value.
- **`$schema`** is accepted at the root only, and only with the value
  `https://json-schema.org/draft/2020-12/schema`. A missing `$schema` means 2020-12.
- **`$id`** is accepted at the root only, and only as a string without `#`. It changes
  nothing, because every `$ref` that names a URI is refused (JS-5). `$id` in a subschema
  starts a new resource and is refused.
- **Malformed values.** A keyword whose value does not have the form in the JS-3 table is
  invalid. A schema that is not a boolean or an object is invalid.
- **Repeated member names.** An object anywhere in the schema document that has two members
  with the same name is invalid. RFC 8259 leaves their meaning open.
- **Numbers.** A number anywhere in the schema document whose exponent has more than nine
  digits, not counting leading zeros, is invalid (JS-7).

## JS-5: References

A `$ref` value is `#` or `#` followed by a JSON Pointer (RFC 6901). `#` names the root
schema. The fragment is percent-decoded first, as RFC 3986 requires. The pointer's `~1` and
`~0` then stand for `/` and `~`.

The pointer must name a subschema: a location that JS-3 compiles as a schema. Those are the
root, the values of `properties`, `$defs` and `definitions`, the elements of `prefixItems`,
`allOf`, `anyOf` and `oneOf`, and the values of `additionalProperties`, `items` and `not`.
`#/$defs/a`, `#/definitions/a` and `#/properties/a/items` are subschemas. `#/enum/0`,
`#/properties` and a pointer to a missing member are not, and the schema is invalid.

Every other `$ref` is external and makes the schema invalid. That includes a relative or
absolute URI, an empty string, and a URI equal to the root `$id`. A percent escape that is
malformed or decodes to invalid UTF-8 is invalid.

References are resolved once, in `compile`. A reference cycle is legal. `check` follows it
until the value is consumed or the depth bound stops it (JS-2).

## JS-6: Formats

`format` is an annotation unless the caller passes a check. With `None`, `format` accepts
every value. With `Some(f)`, each `format` keyword applied to a string calls
`f(name, text)`, where `name` is the keyword's value and `text` is the string. `false`
makes the value invalid. `format` never applies to a value that is not a string.

The package ships no format checks. The caller decides what each name means, including
names it does not know.

## JS-7: Values, numbers and equality

The package reads `std.json.Json` directly. A number is its spelling, as `std.json` keeps
it. The package compares numbers as exact decimals. It never converts one to a float.

- **`integer`.** A number is an integer when its value has no fractional part. `1`, `1.0`,
  `1e2` and `1.50e1` are integers. `1.5` and `1e-1` are not.
- **Order.** `minimum`, `maximum`, `exclusiveMinimum` and `exclusiveMaximum` compare exact
  decimal values, at any size. `18446744073709551616` is above
  `maximum: 18446744073709551615`.
- **Lengths.** `minLength` and `maxLength` count Unicode code points, not bytes or UTF-16
  units. `minItems` and `maxItems` count elements. A limit may be written `2.0`. A limit
  above 2^64 - 1 is read as 2^64 - 1, which no length reaches.
- **Equality** for `const` and `enum` follows the specification. Two numbers are equal when
  their values are equal, so `1`, `1.0` and `10e-1` are equal. Strings are equal when their
  code points are. Arrays are equal when they have the same length and equal elements in
  order. Objects are equal when they have the same member names and equal values, in any
  order. `true` is not `1`, and `false` is not `0`.

Two kinds of value cannot be judged, in the instance or in the schema document:

- an object with two members of the same name;
- a number whose exponent has more than nine digits, not counting leading zeros.

`std.json.parse` refuses a number that rounds to an infinity, so a number with a long
exponent that reaches this package is a tiny one such as `1e-1234567890`.

`check` looks for them in the whole instance before it applies the schema. It returns a
`Violation` at the first one in document order. `compile` returns `Invalid` for the schema
document in the same way. After that pass, no comparison can fail.

## JS-8: Errors and paths

`Invalid` is an error in the schema. Its `path` is a JSON Pointer into the schema document
to the keyword or value that is wrong. `Violation` is an error in the instance. Its `path`
is a JSON Pointer into the instance to the value that the failing keyword was applied to.
The empty path is the root. Tokens escape `~` as `~0` and `/` as `~1`.

`reason` is English text for a person. Its wording is not part of the contract. Programs
branch on `Invalid`, `Violation` and `Exceeded`, and on `path`.

Each call reports one error: the first one in this order.

- `compile` visits a schema object's keywords in the order its members are written, and
  descends into a subschema when it reaches it. An unresolved `$ref` is reported after the
  whole document has been visited, in document order.
- `check` applies the keywords of one schema in this fixed order: `type`, `const`, `enum`,
  `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`, `minLength`, `maxLength`,
  `format`, `minItems`, `maxItems`, `prefixItems` and `items` (elements in order),
  `required` (names in order), `properties` and `additionalProperties` (members in
  instance order), `$ref`, `allOf`, `anyOf`, `oneOf`, `not`.

A violation inside `$ref`, `allOf`, `properties`, `additionalProperties`, `items` or
`prefixItems` is reported as the inner violation, with the inner path. A failed `anyOf`,
`oneOf` or `not` is reported at the value they were applied to; the errors of their
branches are dropped. A missing `required` member is reported at the object. A member that
`additionalProperties: false` forbids is reported at that member.

## JS-9: Out of scope

- Fetching or registering other schema documents, `$id` resolution and anchors.
- The keywords JS-4 lists as refused. `pattern` needs an ECMA-262 regular expression
  engine, which no Hirsel package provides.
- Format checks of any kind (JS-6).
- Other drafts. A `$schema` that names one is refused.
- Annotation collection and the specification's output formats. One error is reported.
- Parsing JSON text. The caller parses with `std.json` and owns its limits.
- Rendering, storing or naming schemas. Those belong to the application.

## Oracle

The JSON-Schema-Test-Suite at `e2a68a15cd490750fd6b95e604e4054d7d978d1f` is the oracle.
Since November 2026 the suite keeps one file per keyword under `validation/tests`, and
each test case names the releases it applies to. `tools/suite_corpus.py` takes the cases
that apply to release 2020 and writes `corpus.hirsel`. Every such case in a vendored file
is used in one of two ways:

- When the case's schema uses only JS-3 keywords and ignored keywords, each test must give
  the suite's verdict.
- Otherwise `compile` must return `Invalid`. The generator names the refused keyword
  beside the case.

The generator decides which with its own reading of JS-3 to JS-5. A disagreement with
`compile` in either direction fails a law. README.md lists the vendored files.
