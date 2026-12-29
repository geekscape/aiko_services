---
title: Parser utility (S-expressions)
description: The S-expression generate()/parse() pair that defines the wire
  format of every Aiko Services message — lists, dictionaries, canonical
  length-prefixed symbols and the "0:" None sentinel
type: concept
audience: [developers]
status: work-in-progress
ste: adapted
source:
  - src/aiko_services/main/utilities/parser.py
related: [design_overview, service, actor, share, registrar, graph,
  ../../../constitution/adr/ADR-002_SExpressionWireEncoding]
version: "0.7"
last_updated: 2026-12-30
---

# Parser utility (S-expressions)

## Overview

Source code: [`src/aiko_services/main/utilities/parser.py`](../../../src/aiko_services/main/utilities/parser.py)

The parser utility implements the **wire format of every Aiko Services
message**: an S-expression of the shape `(command parameter ...)`.
`generate()` turns a Python command and parameters into an S-expression
payload string. `parse()` turns a payload string back into a
`(command, parameters)` pair. The two functions are designed to be each
other's inverse:

```
parse(generate(command, parameters)) --> command, parameters
generate(parse("(s expression)"))    --> "(s expression)"
```

Every [Service](../service.md) function call that travels over MQTT is
one of these S-expressions. Examples are an [Actor](../actor.md) command
on `topic_in`, a [Registrar](../registrar.md) add/remove, and an
[ECProducer/ECConsumer](../share.md) update. That makes this small module the single most
load-bearing utility in Aiko Services: the payload grammar described here
is the public contract between all processes.

**Why to use it**: any time you handle a raw MQTT payload or build one.
For example, `ActorImpl._topic_in_handler()` dispatches every incoming
message with one call:

```python
from aiko_services.main.utilities import generate, parse

command, parameters = parse(payload_in)   # "(control log DEBUG)" -->
                                          # "control", ["log", "DEBUG"]
payload_out = generate("invoke", ["item_1", ["item_2a", "item_2b"]])
                                          # "(invoke item_1 (item_2a item_2b))"
```

## For application developers

### Command-line usage

There is no console script. Running the module directly executes a
round-trip self-test over a range of example payloads:

```bash
cd src/aiko_services/main/utilities
./parser.py
# (a 0: b) --> command: a, parameters: [None, 'b']
# a, [None, 'b'] --> payload: (a 0: b)
# ...
```

### Public API

```python
__all__ = [
    "generate", "generate_symbol", "parse", "parse_float", "parse_int",
    "parse_number"
]

def generate(command: str, parameters: Union[Dict, List, Tuple]) -> str
def generate_symbol(element: str) -> str
def parse(payload: str, car_cdr=True, dictionaries_flag=True)
def parse_float(payload: str, default: float=0.0) -> float
def parse_int(payload: str, default: int=0) -> int
def parse_number(payload: str, default: int=0)       # int, else float
```

**Generating.** `generate()` prepends `command` to the parameters
(a dict is flattened to `keyword: value` pairs first) and renders the
whole expression recursively:

```python
generate("add", ["topic", "protocol", "owner", ["a=b", "c=d"]])
# "(add topic protocol owner (a=b c=d))"

generate("topic", {"a": 1, "b": [1, 2]})
# "(topic a: 1 b: (1 2))"

generate("cmd", ["has space", "", None, ["x", "y"]])
# '(cmd 9:has space "" 0: (x y))'
```

**One symbol at a time.** `generate_symbol()` applies the first rendering
rule below to one string, and returns it. `generate()` uses it for each
symbol that it emits. Code that builds an expression by hand must use it
too, for each value that it puts into the expression:

```python
generate_symbol("plain")                       # "plain"
generate_symbol("has space")                   # "9:has space"
generate_symbol("7:seven")                     # "7:7:seven"
```

A hand-built expression that does not do this is not valid as soon as a
value holds a delimiter. The reader then gets a different number of
symbols than the writer sent. `Dependency.__repr__()` is such an
expression (see [Dependency](../dependency.md)).

Rendering rules, in order:

- Three kinds of string become a **canonical S-expression symbol**: a
  string that contains a delimiter (whitespace, `(`, `)`), a string that
  *starts with* `digits:`, and a string that *starts with* a quote. The
  number of characters prefixes the symbol, so `has space` becomes
  `9:has space`. Text with its quotes, `'q'`, becomes `3:'q'`, because
  `parse()` removes the quotes of `'q'`. A clock time trips the second rule:
  `08:17:40` becomes `8:08:17:40`, which is correct and round-trips, and
  reads badly. A full ISO 8601 date and time does not trip it, because it
  begins `2026-` and not `2026:`
  (see [Canonical S-expressions](https://en.wikipedia.org/wiki/Canonical_S-expressions)).
- A dict becomes alternating `keyword:` / value tokens. A list or tuple
  becomes a nested `( ... )`.
- The empty string becomes `""`.
- `None` becomes the sentinel **`0:`** — a zero-length canonical symbol.
  This is how *None* travels inside S-expressions, and why framework
  CLIs such as the [Category](../category.md) `update` command use `0:`
  to mean "leave unchanged".
- **`0:` is a type, and a protocol's own sentinel is a value.** `0:` says
  "this is None" in Python, and each other language must then choose what
  None is. So a wire form that needs "there is no value here" uses a value
  that each language reads the same way. Aiko Services has three of these,
  and they do different work:

  | Sentinel | Meaning | Where |
  |---|---|---|
  | `0:` | the codec's None, a type | any payload, from `generate(None)` |
  | `*` | "match anything", in a filter | a `ServiceFilter` field, a share filter |
  | `-` | "no value yet", in a field or a share item | `last_error` of an Actor that has had no error |

  The rule has two halves, and a reader needs both. **Read `0:`, and
  never write it into a new wire form.** `generate(None)` still emits it,
  and an older wire form still carries it, so a reader keeps a None of its
  own to read it with. A new wire form uses `-` for an absent value. Thus
  no reader has to make `0:` mean something in a language that has no
  None (project-lead direction, 2026-10-23, with the Go port).

  This is the same posture as the minimum-arity rule for the Registrar's
  `(add ...)`: tolerant where it reads, exact where it writes.
- Everything else (int, float, bool, ...) is emitted through its `str()` form.

**Parsing.** `parse()` scans the payload one time, recursing on `(`,
splitting tokens on whitespace, and recognizing three special token forms:

- `LENGTH:DATA` — canonical symbol: the next `LENGTH` characters are one
  token, delimiters included: `parse("(3:a b 3:c d)")` →
  `("a b", ["c d"])`. `0:` yields `None`.
- `'text'` or `"text"` — a quoted string is one token (quotes stripped):
  `parse("('aloha honua')")` → `("aloha honua", [])`. Note that
  *parse* accepts quoted strings, but *generate* never emits them. It
  always uses the canonical length prefix. Thus quoted input does not
  round-trip to identical text. It round-trips to the canonical form.
- `keyword:` — when the first element of a (sub)list ends with `:`, the
  whole list is converted to a dict by `parse_list_to_dict()`:

```python
parse("(a b: 1 c: (d: 1 e: 2))")  # ("a", {"b": "1", "c": {"d": "1", "e": "2"}})
parse("(a (b: ''))")              # ("a", [{"b": ""}])
```

Mixing positional and keyword parameters is illegal and raises
`ValueError`, as does a keyword without a value:

```python
parse("(a b: 1 b)")    # ValueError: ... must have pairs of keywords and values
```

A payload that is not well formed also raises `ValueError`. There are two
cases. A length prefix `N:` can have fewer than `N` characters after it.
For example, an unquoted `12:30` is read as a prefix of 12. A list can also
have no closing `)`. Thus a caller catches one exception type for every
malformed payload:

```python
parse("(log 12:30 lunch)")  # ValueError: Length prefix "12:" is longer than ...
parse("(text 0 0 hello")    # ValueError: A list has no closing ")"
```

A payload that `generate()` wrote never raises, because `generate()`
length-prefixes each symbol that starts with digits and a colon.

By default the result is split into **car** (the command, first element)
and **cdr** (the parameter list). Two keyword arguments change this:

- `car_cdr=False` returns the single flat list, for example
  `parse("(a b)", car_cdr=False)` → `["a", "b"]` — used by
  [Graph](graph.md)`.traverse()` and the Pipeline definition parser.
- `dictionaries_flag=False` suppresses the list-to-dict conversion,
  leaving `keyword:` tokens as plain strings.

**Type fidelity.** Only `None` (as `0:`) survives a round trip with its
type intact. Numbers and booleans are stringified by `generate()` and come
back as strings from `parse()` — `generate("a", [1])` → `"(a 1)"` →
`("a", ["1"])`. That is what `parse_int()`, `parse_float()` and
`parse_number()` are for: tolerant conversions with a default instead of
an exception, for example, `StreamEvent` handling in `pipeline.py` and parameter
handling in PipelineElements.

**Limits (implemented behavior):**

- Only complete lists parse: `parse("abc def")` does not return the bare
  atoms (a plain trailing token is appended, but the documented contract
  is `Doesn't parse plain symbols, i.e anything not in a (list)`).
- A quoted token containing parentheses fails:
  `parse("(c '(this_is_not_a_list)')")`.
- `parse("")` and `parse("()")` both return `("", [])` — callers test for
  a falsy command.

**Real call sites** (both directions of the contract):

```python
# src/aiko_services/main/actor.py — every Actor command arrives here
command, parameters = parse(payload_in)

# src/aiko_services/main/discovery.py — remote proxy invocation
payload = generate(method_name, arguments)
```

Other parse sites: `process.py:on_registrar()`, `registrar.py`
topic handlers, `share.py` (ECProducer/ECConsumer handlers),
`storage.py`. Many payloads elsewhere are still assembled with f-strings
rather than `generate()` — see the roadmap below.

## For framework developers (internals)

### Design

```
   Python values                         wire payload (MQTT)
   ┌──────────────────────┐  generate()  ┌───────────────────────────┐
   │ command: "update"    │ ───────────► │ (update entries.a 9:has   │
   │ parameters:          │              │  space (x y) 0: b: 1)     │
   │  ["entries.a",       │ ◄─────────── └───────────────────────────┘
   │   "has space",       │   parse()      strings, nested lists,
   │   ["x","y"], None,   │                dicts (keyword:), None (0:)
   │   {"b": 1}]          │
   └──────────────────────┘
```

Design points:

- **One grammar, three notations.** Plain symbols, quoted strings and
  canonical `LENGTH:DATA` symbols coexist in the same payload.
  `generate()` normalizes everything that it emits to plain-or-canonical.
  Thus the canonical form is the *only* escape mechanism on the wire.
- **The `0:` sentinel is grammar, not convention.** It falls out of the
  canonical symbol rule (a zero-length symbol has no value). The whole
  framework relies on it, for example Category/HyperSpace Entry records
  and "leave unchanged" CLI defaults.
- **Dictionaries are positional pairs.** `(a: 1 b: 2)` is just a list
  whose first token ends in `:`. The dict interpretation happens after
  parsing, in `parse_list_to_dict()`, recursively. This keeps the
  scanner simple but is why positional and keyword parameters cannot mix.
- **car/cdr split at the top.** `parse()` returns
  `(command, parameters)` because virtually every consumer is a message
  dispatcher. The To Do list plans to invert this so `parse()` returns
  the plain tree and a new `parse_payload()` does the split.

### Implementation notes

- `_parse_list()` is the scanner of `parse()`. It keeps an index into the
  payload, and copies no part of the payload except the tokens. Thus the
  time is proportional to the size of the message.
- Two special forms are tried only at token boundaries:
  `RE_LENGTH = (\d+):`, where the data can contain newlines, and
  `RE_STRING = (['"])(.*?)\1` (non-greedy, so quotes cannot be nested or
  escaped).
- `generate_s_expression()` length-prefixes a string when
  `RE_DELIMITERS = ^\d+:|^['"]|[\s()]` matches. The two alternatives that
  start with `^` protect data that would otherwise *look like* a length
  prefix or a quoted string.
- The empty string is written as `""`. It round-trips because `RE_STRING`
  matches `""` as an empty token. An empty string that is first in a list
  has a space before it, `( "" x)`, and `parse()` ignores that space.
- `tests/unit/parser_reference.py` is a copy of the parser before it became
  faster. `test_parser.py` compares the two with random payloads.
- `parse_list_to_dict()` validates pairs strictly (even count, string
  keywords, trailing `:`) and raises `ValueError` — callers that handle
  untrusted payloads should be prepared to catch it.
- `parser_wip*.py` files alongside are work-in-progress scratch versions
  — ignore them. `parser.py` is the module exported through
  `utilities/__init__.py`.

### CRC card

The module is purely functions. One row describes the module itself:

| Class | Responsibilities | Collaborators |
|-------|------------------|---------------|
| `parser` (module) | Define the S-expression wire grammar; `generate()` Python values into payloads (canonical escaping, `0:` for None, dict flattening); `parse()` payloads into `(command, parameters)` with dict reconstruction; tolerant numeric conversions (`parse_int/float/number`) | [Service](../service.md) / [Actor](../actor.md) / [Registrar](../registrar.md) / [Share](../share.md) topic handlers (parse); `discovery.py` proxies and [Share](../share.md) (generate); [Graph](graph.md) definitions (`car_cdr=False`) |

## Current limitations and roadmap

**An expression built by hand must escape its own symbols.** `generate()`
is not the only writer of S-expressions. `Dependency.__repr__()`,
`ServiceFilter.__repr__()` and `Category._get_entry_records()` build one
with an f-string. Each of these must use `generate_symbol()` for each
value. `Dependency` does. `ServiceFilter` does not, so a tag that holds a
space becomes two tags. Put a value that holds a space in a URL field, and
not in a tag.

From the source `To Do` list — all planned, none implemented:

- Consolidate `generate(command, parameters)` into `generate(tree)`.
  Move the car/cdr split out of `parse()` into a new
  `parse_payload()` / `generate_payload()` pair. Then *any* S-expression
  round-trips, not only `(command ...)` lists
- Give proper unit tests (there are currently **none** — only the
  `main()` self-test)
- AVRO schema and JSON parsing. Consider the `sexpdata` and `hy` /
  `hyrule` Python modules — **narrowed 2026-08-14**: as helpers *beside*
  this module, never as a replacement for it. The wire grammar is
  canonical S-expressions, fixed by
  [ADR-002](../../../constitution/adr/ADR-002_SExpressionWireEncoding.md), with a second
  implementation in MicroPython (`aiko_engine_mp`) that the ADR cites as
  its existence proof. Hy's reader is a different grammar. To adopt it as
  the codec would change the wire format and break that proof. Hy models
  belong inside the e_05 operator shell and nowhere else. Evidence: the
  Hy assessment of 2026-08-14 [Privately maintained]
- Sweep the code base for hand-assembled payloads that should use
  `generate()` — `process.py` (`_add_service_to_registrar()`) still
  assembles its `(add ...)` with an f-string. These are closed:
  `share.py` (`_update_consumers()`, 2026-10-15), the ProcessManager's
  `list` reply (2026-11-02), and `transport/transport_mqtt.py`. The
  `recorder.py` stores and publishes each record through its ECProducer,
  which encodes it

Known behavioral sharp edges (implemented, but easy to trip over):
numbers and booleans do not round-trip typed. Quoted strings are
parse-only. Quoted tokens cannot contain parentheses. Plain symbols
outside a list are unsupported.

## Related concepts

- [Service](../service.md) / [Actor](../actor.md) — every remote function
  call is a parsed S-expression on `topic_in`
- [Share](../share.md) — ECProducer/ECConsumer state updates ride this
  wire format
- [Registrar](../registrar.md) — service (add)/(remove) records
- [Graph](graph.md) — Pipeline graph definitions are parsed with
  `parse(..., car_cdr=False)`
- [Category](../category.md) — documents the `0:` sentinel in Entry
  records and CLI defaults
