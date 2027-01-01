# hirsel.ai/jsonschema design

The package validates a JSON value against a JSON Schema draft 2020-12 document at run
time. Schemas are untrusted input that a program loads while it runs. The package is pure
Hirsel, has `authority: []` and depends on `std@1` and `hirsel.ai/regex@2`. It has one module,
`jsonschema`.

Rules are numbered JS-1 to JS-9, with JS-6a for `pattern`. The laws cite them.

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
    format: Option[scoped fn(String, String) -> bool nowait]) -> Result[(), Failure]
pub fn conforms(schema: Schema, value: std.json.Json,
    format: Option[scoped fn(String, String) -> bool nowait]) -> Result[bool, Bound]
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

`conforms` gives the verdict of `check` without the place or the reason. It is the cheaper call
for a value that is refused, since it stops where the value fails. It returns `Ok(true)` for
exactly the values that `check` accepts. When `check` would reach a bound, `conforms` returns that
bound, or `Ok(false)` when it refuses the value before the bound.

## JS-2: Bounds

`defaults()` returns `Bounds(depth: 64, work: 1000000)`. A caller lowers either number by
building its own `Bounds`. A `depth` above 64 is read as 64. `work` has no upper limit.

**Depth.** Applying a schema to a value is one level. The root application is level 1. Each
keyword that applies a subschema (the last two groups of the table in JS-3) applies it one level
deeper. A `$ref` counts, so a reference cycle that consumes no input stops at the bound. An application at a level above
`depth` returns `Error(Exceeded(Depth))`.

`compile` uses the same number for the schema document. A subschema nested more than
`depth` subschemas below the root returns `Invalid` at that subschema, with a reason that
names the depth bound.

**Work.** `check` counts units against `work`:

- one for each value in the instance, counted once before the schema is applied (JS-7);
- one for each application of a schema to a value;
- for `required` and `dependentRequired` together, one for each member of the object. Then one for
  each `required` name up to the first one missing, one for each entry of `dependentRequired`, and
  one for each name that an entry asks for up to the first one missing;
- for `properties`, `patternProperties` and `additionalProperties` together, one for each member;
- for `dependentSchemas`, one for each member and one for each entry;
- for `unevaluatedItems` or `unevaluatedProperties`, one for each item or member. While such a
  keyword waits, one for each 64 of them for each branch that is tried on the same value;
- one for each pair of values compared by `const`, `enum` or `uniqueItems`, and one for each member
  of the instance objects compared;
- for `uniqueItems` on more than 16 items, one for each value in the array. Only items with the
  same digest are then compared;
- one for each 256 bytes of a string that `minLength` or `maxLength` counts, or that `const`,
  `enum` or `uniqueItems` reads; of a number each time a schema is applied to it or `const`, `enum`
  or `uniqueItems` reads it; and of a member name each time its member is paid for above or
  `propertyNames` is applied to it;
- for each `pattern` applied to a string, and each pattern of `patternProperties` applied to a
  name, `(b / 256 + 1) × (s / 1024 + 1)` units, where `b` is the string's byte length and `s` is
  `regex.size` of the compiled pattern. One search takes O((b + 1) × s) steps in the regex package
  (its RE-7), so this bounds it. A pattern that is `^`, text without a special character, and
  perhaps `$` needs no program, and its `s` is 0.

`contains` stops at the item that reaches `minContains`, unless `maxContains` or an
`unevaluatedItems` that waits needs the rest. `anyOf` stops at the first branch that accepts, unless
an `unevaluated` keyword waits. `if` is applied only when there is a `then` or an `else`, or when an
`unevaluated` keyword waits.

Every loop in `check` pays a unit for each step, so the time of a check is bounded by
`work` whatever the schema and the instance are. The caller's `format` check is not
counted.

The unit that would pass `work` returns `Error(Exceeded(Work))`. Nested `anyOf` and
`oneOf` therefore stop after at most `work` applications.

`check` first tries one pass that looks at the value and applies the schema together. It charges
each unit above, or more, before the place where it gives an answer. `check` takes only an
acceptance from it, and starts again with all of `work` and exactly these units otherwise.
`conforms` takes a refusal too. An accepted value is therefore cheap, and one that `check` refuses
costs up to one more pass. This pass is skipped when the caller gives a `format` check and the
schema has a `format`, so the check runs once for each string.

**No bound changes an answer.** `Exceeded` is not a verdict. A bound reached inside
`anyOf`, `oneOf`, `not`, `if` or `contains` ends the whole check with `Exceeded`; it is never counted as a
branch that failed or passed.

`compile` takes time O(n log n) in the size of the schema document and visits each value in
it a fixed number of times. It needs no work bound. The caller bounds the document's size
when it parses it.

Allocation is charged to the caller's byte limit. A refused allocation raises `Capacity`,
as it does everywhere in Hirsel. The schema holds the whole automaton of a pattern when it has
at most 2,048 transitions, which is 4 KiB. Another pattern that meets a second string in one
check keeps its `regex.cache` until that check ends.

## JS-3: Keywords

A schema is `true`, `false` or an object. `true` and `{}` accept every value. `false`
accepts none.

| Keyword | Value `compile` requires | Applies to |
|---|---|---|
| `type` | one type name, or a non-empty array of different type names | every value |
| `const` | any value | every value |
| `enum` | an array | every value |
| `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum` | a number | numbers |
| `multipleOf` | a number above 0 with at most 19 digits | numbers |
| `minLength`, `maxLength` | a non-negative integer | strings |
| `pattern` | a string the regex package compiles (JS-6a) | strings |
| `format` | a string | strings (JS-6) |
| `minItems`, `maxItems` | a non-negative integer | arrays |
| `uniqueItems` | a boolean | arrays |
| `minContains`, `maxContains` | a non-negative integer | arrays, beside `contains` |
| `minProperties`, `maxProperties` | a non-negative integer | objects |
| `required` | an array of different strings | objects |
| `dependentRequired` | an object whose values are arrays of different strings | objects |
| `$anchor`, `$dynamicAnchor` | a name (JS-5) | nothing; `$ref` targets |
| `$defs`, `definitions` | an object whose values are schemas | nothing; `$ref` targets |
| **To a part of the value** | | |
| `prefixItems` | a non-empty array of schemas | arrays |
| `items`, `contains`, `unevaluatedItems` | a schema | arrays |
| `properties` | an object whose values are schemas | objects |
| `patternProperties` | an object whose names are patterns (JS-6a) and whose values are schemas | objects |
| `additionalProperties`, `propertyNames`, `unevaluatedProperties` | a schema | objects |
| **To the value itself** | | |
| `$ref`, `$dynamicRef` | a string (JS-5) | every value |
| `allOf`, `anyOf`, `oneOf` | a non-empty array of schemas | every value |
| `not`, `if`, `then`, `else` | a schema | every value |
| `dependentSchemas` | an object whose values are schemas | objects |

The type names are `null`, `boolean`, `object`, `array`, `number`, `string` and `integer`.
A keyword that applies to one kind of value accepts every value of another kind.
`items` applies to the elements after those that `prefixItems` covers.
`additionalProperties` applies to the members that `properties` does not name and no pattern of
`patternProperties` matches. `then` and `else` do nothing without `if`, and neither do
`minContains` and `maxContains` without `contains`.
`unevaluatedItems` and `unevaluatedProperties` apply to the items and members that no other keyword
of the schema, or of a subschema that accepted the same value, applied to (Core §11). A branch that
refuses the value, and anything below `not`, evaluates nothing.
`$ref` applies together with the keywords beside it.
`definitions` is not a 2020-12 keyword. It is accepted as a second name for `$defs`
because documents written for older drafts still use it.

The type names in one `type` array must differ, and so must the names in one `required`
array (Validation §6.1.1 and §6.5.3). Repeated `enum` values are accepted, because the
specification only advises against them. They do not change the result. An empty `enum` is
accepted and matches no value. An empty `type` array is refused, as the 2020-12 meta-schema
requires one name.

Every subschema in the document is compiled, including the ones under `$defs` that no
`$ref` names. A malformed subschema anywhere makes the document invalid.

## JS-4: Refusals

`compile` returns `Invalid` for every document it does not fully support. It never ignores
a keyword that could reject a value.

- **Every other keyword is refused.** The one keyword of 2020-12 among them is `$vocabulary`,
  which belongs in a meta-schema. The rest are keywords the package does not know, including
  misspelled ones, vendor extensions and those of older drafts. The specification lets a validator
  ignore an unknown keyword. This package refuses it, because an ignored misspelling of `maxLength`
  accepts values the author meant to reject. The reason text names the keyword.
- **Ignored keywords.** `title`, `description`, `$comment`, `default`, `examples`,
  `deprecated`, `readOnly` and `writeOnly` are ignored with any value. So are
  `contentEncoding`, `contentMediaType` and `contentSchema`: in 2020-12 they are annotations
  and do not assert (Validation §8.1), so they can never reject a value. `contentSchema` is
  not compiled.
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
  digits, not counting leading zeros, is invalid (JS-7). So is a `multipleOf` with more than 19
  digits, not counting the zeros at either end, because a remainder by it would not fit a machine
  word.

## JS-5: References

A `$ref` value is `#`, `#` followed by a JSON Pointer (RFC 6901), or `#` followed by an anchor. `#`
names the root schema. `$anchor` and `$dynamicAnchor` give the subschema that holds them a name: a
letter or `_`, then letters, digits, `-`, `_` and `.` (Core §8.2.2). An anchor that two subschemas
have makes the schema invalid. The fragment is percent-decoded first, as RFC 3986 requires. The pointer's `~1` and
`~0` then stand for `/` and `~`.

The pointer must name a subschema: a location that JS-3 compiles as a schema, such as the root, a
value of `properties` or `$defs`, an element of `allOf`, or the value of `items`.
`#/$defs/a`, `#/definitions/a` and `#/properties/a/items` are subschemas. `#/enum/0`,
`#/properties` and a pointer to a missing member are not, and the schema is invalid.

Every other `$ref` is external and makes the schema invalid. That includes a relative or
absolute URI, an empty string, and a URI equal to the root `$id`. A percent escape that is
malformed or decodes to invalid UTF-8 is invalid.

`$dynamicRef` takes the same values and means the same as `$ref`. The two differ only when the
schemas on the way from the root come from more than one document or `$id` (Core §8.2.3.2), and here
there is one.

References are resolved once, in `compile`. A reference cycle is legal. `check` follows it
until the value is consumed or the depth bound stops it (JS-2).

## JS-6: Formats

`format` is an annotation unless the caller passes a check. With `None`, `format` accepts
every value. With `Some(f)`, each `format` keyword applied to a string calls
`f(name, text)`, where `name` is the keyword's value and `text` is the string. `false`
makes the value invalid. `format` never applies to a value that is not a string.

The package ships no format checks. The caller decides what each name means, including
names it does not know.

## JS-6a: Patterns

`pattern` is compiled once, in `compile`, with `hirsel.ai/regex` (Rust `regex` syntax,
leftmost-first, no look-around or backreferences). `check` asks whether the pattern matches
anywhere in the string: `pattern` is not anchored, as the specification says. A string
that does not match is a `Violation` at the string.

The specification asks for ECMA-262 regular expressions. Before compiling, the package
rewrites the ECMA-262 escapes whose meaning differs from Rust's into text with the
ECMA-262 meaning, and copies every other byte. The differences it relies on:

- **`\d`, `\D`.** ECMA-262 `\d` is ASCII `[0-9]`; Rust's is Unicode `Nd`. The package goes
  the ECMA-262 way: `\d` becomes `[0-9]` and `\D` `[^0-9]`.
- **`\w`, `\W`, `\b`, `\B`.** ECMA-262 word characters are `[0-9A-Za-z_]`; Rust's are
  Unicode. The package goes the ECMA-262 way, with ASCII classes and `(?-u:\b)`, `(?-u:\B)`.
- **`\s`, `\S`.** ECMA-262 `\s` is WhiteSpace and LineTerminator, which has U+FEFF; Rust's
  is Unicode `White_Space`, which does not. The package goes the ECMA-262 way with an
  explicit class.
- **`.`.** ECMA-262 `.` excludes the four line terminators `\n`, `\r`, U+2028 and U+2029;
  Rust's excludes only `\n`. The package goes the ECMA-262 way.
- **`\cX`.** ECMA-262 has control escapes; Rust does not. The package writes `\cX` as the
  control character `X mod 32`.
- **`[]`, `[^]`, `[` in a class.** ECMA-262 `[]` matches nothing, `[^]` every code point, and
  `[`, `&` and `~` in a class are literals; Rust nests classes and has set operators. The
  package goes the ECMA-262 way.
- **`^` and `$`.** Without the `m` flag they mean start and end of input in both. No rewrite.
- **Unicode.** Both match code points, as ECMA-262 does with the `u` flag, which JSON
  Schema 2020-12 requires. No rewrite.

Rust syntax that ECMA-262 lacks, such as inline flags, `\A`, `\z` and class set
operators outside the rewrite above, is accepted with its Rust meaning. ECMA-262 syntax
that Rust lacks is refused:

- A pattern the regex package refuses is `Invalid` at the keyword: look-around,
  backreferences, Unicode properties other than `Decimal_Number` and `White_Space` (the
  only ones the package has data for), and anything else outside its syntax.
- A pattern whose compiled program passes the regex package's own size limit
  (10,485,760 bytes, its `TooBig`) is `Invalid` at the keyword.

The package never special-cases a pattern's text beyond the rewrite above. A pattern that
ends with the look-ahead `(?![\s\S])`, meaning end of input, is refused; write `$`.

## JS-7: Values, numbers and equality

The package reads `std.json.Json` directly. A number is its spelling, as `std.json` keeps
it. The package compares numbers as exact decimals. It never converts one to a float.

- **`integer`.** A number is an integer when its value has no fractional part. `1`, `1.0`,
  `1e2` and `1.50e1` are integers. `1.5` and `1e-1` are not.
- **Multiples.** The remainder for `multipleOf` is exact: `0.3` is a multiple of `0.1`, and `1e300`
  is not one of `7`.
- **Order.** `minimum`, `maximum`, `exclusiveMinimum` and `exclusiveMaximum` compare exact
  decimal values, at any size. `18446744073709551616` is above
  `maximum: 18446744073709551615`.
- **Lengths.** `minLength` and `maxLength` count Unicode code points, not bytes or UTF-16
  units. `minItems` and `maxItems` count elements. A limit may be written `2.0`. A limit
  above 2^64 - 1 is read as 2^64 - 1, which no length reaches.
- **Equality** for `const`, `enum` and `uniqueItems` follows the specification. Two numbers are equal when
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
  `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`, `multipleOf`, `minLength`,
  `maxLength`, `pattern`, `format`, `minItems`, `maxItems`, `uniqueItems`, `prefixItems` and `items`
  (elements in order), `contains` with its two limits, `minProperties`, `maxProperties`, `required`
  (names in order), `dependentRequired` (entries in order), `propertyNames` (members in instance
  order), `properties`, `patternProperties` and `additionalProperties` (members in instance order,
  and for each member in that order of keywords), `$ref`, `$dynamicRef`, `allOf`, `anyOf`, `oneOf`,
  `not`, `if` with `then` or `else`, `dependentSchemas` (entries in order), and last
  `unevaluatedItems` or `unevaluatedProperties`.

A violation inside a subschema is reported as the inner violation, with the inner path, but for
these keywords. A failed `anyOf`, `oneOf`, `not` or `contains` is reported at the value they were
applied to; the errors of their branches are dropped, and so are those of `if`. A name that
`propertyNames` refuses is reported at the object, and so is a missing member. A member that
`additionalProperties: false` or `unevaluatedProperties: false` forbids is reported at that member,
and an item that `unevaluatedItems: false` forbids at that item.

## JS-9: Out of scope

- Fetching or registering other schema documents, and `$id` resolution.
- The keywords JS-4 lists as refused.
- ECMA-262 regular expression features the regex package lacks (JS-6a).
- Format checks of any kind (JS-6).
- Other drafts. A `$schema` that names one is refused.
- Annotation collection and the specification's output formats. One error is reported.
- Parsing JSON text. The caller parses with `std.json` and owns its limits.
- Rendering, storing or naming schemas. Those belong to the application.

## Oracle

The JSON-Schema-Test-Suite at `e2a68a15cd490750fd6b95e604e4054d7d978d1f` is the oracle.
Since November 2026 the suite keeps one file per keyword under `validation/tests`, and
each test case names the releases it applies to. `suite.hirsel` reads the cases
that apply to release 2020 from the vendored files at test time. Every such case in a
vendored file is used in one of two ways:

- When the case's schema uses only JS-3 keywords and ignored keywords, each test must give
  the suite's verdict.
- Otherwise `compile` must return `Invalid`. `refusal` in `suite.hirsel` names the refused
  keyword.

`refusal` is its own reading of JS-3 to JS-6a, written apart from `compile`. A
disagreement with `compile` in either direction fails the law. README.md tallies the cases.
