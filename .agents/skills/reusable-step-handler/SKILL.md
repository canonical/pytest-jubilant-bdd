---
name: reusable-step-handler
description: 'Write a new reusable Gherkin step handler in `src/pytest_jubilant_bdd/_main.py`, paired with feature scenarios and a unit-test class. Use when adding a Given, When, or Then step handler to the pytest-jubilant-bdd plugin.'
argument-hint: 'Path to the pytest-jubilant-bdd repository root, or leave blank to use the current directory.'
---

# Write a reusable Gherkin step handler

This skill covers implementing a new reusable Gherkin step handler in `src/pytest_jubilant_bdd/_main.py`. It is the implementation counterpart to `.agents/skills/unit-testing/SKILL.md` — **read both before starting**. The unit-testing skill handles `Test<Handler>` class structure, fixtures, error-path conventions, and helper-function usage; this skill covers handler implementation, parser selection, context integration, feature-file authoring, and wiring.

## Process

1. **Pick the parser** — Choose `parsers.parse`, `flexible`, or `parsers.re` for the step pattern.
2. **Write the handler** — Implement the handler function with proper error handling. If it uses `flexible`, follow the rules in. If it needs an embedded regex, use `%…%` blocks.
3. **Wire into `_main.py`** — Place the handler under the correct comment block (Given/When/Then/Checkpoint). Ensure it uses `context.get_juju()` for Juju commands and the `cli` helper for host commands, and pushes results to the appropriate stack for `when` steps.
4. **Author feature scenarios** — Add a scenario for each happy-path test to `tests/unit/features/<keyword>.feature`.
5. **Write unit tests** — Follow `.agents/skills/unit-testing/SKILL.md`.
6. **Update `README.md`** — Add a bullet for the new public step.
7. **Run `just unit`**, then `just fmt` and `just lint`.

## Overview

All reusable step handlers live in `src/pytest_jubilant_bdd/_main.py`. The module is organized into three sections: **Given** steps (setup and context building), **When** steps (actions), and **Checkpoint** steps (attestation and verification, registered for `given`, `when`, and `then` alike — see *Checkpoint handlers* below). Each handler is decorated with `@given`, `@when`, or `@then` from `pytest_bdd` — or with all three at once for checkpoint handlers — and accepts a `context: Context` parameter as its first argument.

Before a step reaches its handler, the `pytest_bdd_before_step` hook (also in `_main.py`) substitutes `$runtime.juju_architecture` in the step text with the test runtime's Juju architecture (`amd64` or `arm64`) using `StepTemplate` from `_parsers.py`. Handlers never detect the runtime architecture themselves — feature files inline the placeholder where the value is needed (for example `with constraints 'arch=$runtime.juju_architecture'`), and the handler receives the already-substituted text.

The handler's step pattern determines which parser to use. Three options exist:

| Parser | How to invoke | When to use |
|--------|--------------|-------------|
| `parsers.parse` | `@given(parsers.parse("I add model '{model}'"))` | Single-line, all required, no reordering |
| `flexible` | `@given(flexible("I deploy '{app}' [in model '{model}']"))` | Optional and/or reorderable clauses |
| `parsers.re` | `@then(parsers.re(r"…"))` | Raw regex; branching on a capture group, **no** optional clauses |

## Decision: which parser to use

### parsers.parse

Use for trivial 1–2 capture steps where every clause is required and the order never changes:

```python
@given(parsers.parse("I add model '{model}'"))
def add_model(context: Context, model: str) -> None:
    ...

@given(parsers.parse("I integrate '{app_one}' with '{app_two}'"))
def integrate(context: Context, app_one: str, app_two: str) -> None:
    ...
```

Do **not** use `parsers.parse` if you need optional clauses, reorderable clauses, or `%…%` blocks.

### flexible

**Default choice for any step with more than one optional parameter.** Square brackets `[…]` mark optional clauses. The `flexible` parser allows those clauses to appear in any order — or not at all.

```python
@given(
    flexible(
        "I deploy '{app}' "
        "[in model '{model}'] "
        "[from channel '{channel}'] "
        "[on base '{base}'] "
        "[with '{num_units}' %units?%]"
    ),
    converters={"num_units": lambda v: int(v) if v is not None else 1},
)
def deploy(context, app, model, channel, base, num_units):
    ...
```

Rules for `flexible` handlers are covered in § 3.

### parsers.re

Use only when the step needs branching on a capture group — that is, when the value of a capture determines which code path the handler takes — **and** the step has no optional clauses.

`parsers.re` handlers have no optional clauses and no `%…%` blocks. Every capture group is a named group `(?P<name>…)` in a single raw regex.

## The `flexible` parser — concrete rules

### Optional clauses

Square brackets `[…]` are the **only** way to mark a clause optional. Everything outside brackets is required.

```
"I deploy '{app}' [in model '{model}'] [from channel '{channel}']"
```

Gherkin steps matching this pattern could be:

- `I deploy 'slurmctld'` (required only)
- `I deploy 'slurmctld' in model 'test'`
- `I deploy 'slurmctld' from channel 'latest/edge' in model 'test'`

The order of optional clauses in the Gherkin step does not matter. The parser matches them in any order.

Optional clauses may also be joined with natural conjunctions — whitespace, `and`, a comma, or a combination like `, and`:

- `I deploy 'slurmctld' from channel 'latest/edge' and on base 'ubuntu@24.04'`
- `I deploy 'slurmctld' from channel 'latest/edge', on base 'ubuntu@24.04', and in model 'test'`

The conjunction is consumed by the clause that follows it, so clauses remain reorderable. A dangling conjunction (e.g. a trailing `and` with no clause after it) is rejected.

### Converters

`{name}` placeholders always produce strings. Use the `converters` dict to cast them. **Every converter must handle `None`** because optional clauses return `None` for placeholders inside them when the clause is absent:

```python
converters={
    "num_units": lambda v: int(v) if v is not None else 1,
    "path": make_file,
    "units": make_list,
    "params": make_dict,
}
```

Built-in converters in `_parsers.py`:

- `make_list` — parses `'a', 'b', and 'c'` into `['a', 'b', 'c']`. Returns `[]` for `None`.
- `make_dict` — parses `k=v k2=v2` into `{'k': 'v', 'k2': 'v2'}`. Returns `{}` for `None`.
- `make_path` — converts a path string to a `pathlib.Path`, expanding `~`
  and `$VAR`, and verifies it exists. Raises `FileNotFoundError` when the
  path does not exist. Returns `None` for `None`.
- `make_file` — builds on `make_path` and additionally verifies the path
  is a file. Raises `IsADirectoryError` when it is a directory. Returns
  `None` for `None`.
- `make_dir` — builds on `make_path` and additionally verifies the path
  is a directory. Raises `NotADirectoryError` when it is a file. Returns
  `None` for `None`.
  All three converters run at step-parse time, so a bad path fails the
  step before the handler body runs.

### Testing implications

Because optional clauses can appear in any order, a **single "all optionals" test is sufficient** — do not write a test for every permutation. The same applies to conjunction styles (`and`, `,`, `, and`): exercise them together in one scenario rather than in separate tests. Document this in the test's `Notes:` block.

## The `%…%` block syntax

### What it does

`%…%` embeds a raw regular expression fragment verbatim into the compiled step pattern. The percent signs are stripped by `_STRIP_PERCENT_SIGN_REGEX` in `_parsers.py`; everything between them is inserted as-is into the final regex.

### When to use it

Use `%…%` when a clause needs regex features that `{name}` placeholders cannot express:

- **Quantifiers** on the parenthesized pattern (e.g. `(?:…)+`).
- **Alternation** inside a capture group (e.g. `machines?|units?`).
- **Enum-like capture** from a constant (e.g. `{'|'.join(AGENT_STATUSES)}`).
- **Regex bracket expressions** (e.g. `[^']+`): `_FIND_OPTIONAL_REGEX` in
  `_parsers.py` scans for `[...]` outside `%…%` blocks, so a bare character
  class would be misparsed as an optional clause and corrupt the compiled
  pattern. Always wrap bracket expressions in `%…%`.

### Contrast with `{name}` placeholders

| Syntax | Compiles to |
|--------|------------|
| `{name}` | `(?P<name>[^']+)` — captures anything between single quotes |
| `%…%` | Raw regex — you control the capture group shape entirely |

A `{name}` placeholder automatically wraps the capture in `[^']+`. A `%…%` block gives you full control: you can match multi-word targets, repeated patterns, alternation, and more.

### Naming rule

Capture-group names inside `%…%` must match the function-parameter names exactly:

```python
# Pattern:
r"%units? (?P<units>(?:'([^']+)'(?:, (?:and )?|and )?)+)%"

# Handler parameter must be named "units":
def run_action(context, action, units: list[str], params, model):
    ...
```

### Trailing-whitespace gotcha

The `_compile` method in `_parsers.py` strips trailing whitespace after `%…%` blocks so the required regex doesn't demand a trailing space when the step is used without optional clauses. **Never add a space after a `%…%` block in the pattern.**

Do this:

```
r"all agents are %'(?P<status>{'|'.join(AGENT_STATUSES)})'%"
```

Not this:

```
r"all agents are %'(?P<status>{'|'.join(AGENT_STATUSES)})'% "   # WRONG
```

### Existing call-sites

Read these in `_main.py` as canonical examples:

- `run_action` — `%units? (?P<units>(?:'([^']+)'(?:, (?:and )?|and )?)+)%` — optional-units list with Oxford-comma support.
- `run_exec` — `%(?P<type_>machines?|units?) (?P<targets>(?:'([^']+)'(?:, (?:and )?|and )?)+)%` — unit/machine alternation + targets list.
- `assert_all_agent_status` — `%'(?P<status>{'|'.join(AGENT_STATUSES)})'%` — enum-backed capture generated from `AGENT_STATUSES` constant, paired with `%(?P<models>…)` for a models list.
- `assert_workload_status` — `%the workload status for (?P<type_>app|unit) '(?P<target>[^']+)'%` and `%'(?P<status>{'|'.join(WORKLOAD_STATUSES)})'%` — alternation and bracket expressions, paired with the optional `OPTIONAL_TIMEOUT_CLAUSE`.
- `assert_workload_status_message` — same shape as `assert_workload_status` with `%'(?P<message>[^']*)'%` for the message capture.

## Checkpoint handlers (Given / When / Then stacking)

Checkpoint-style assertions — for example, waiting until all agents are idle
before running actions — are useful in any stanza of a scenario, not just the
`Then` stanza. In Gherkin, the `And` and `But` conjunctions inherit the keyword
of the **preceding** step, so `pytest-bdd` resolves `And all agents are 'idle'`
written after a `Given` step as a *given* step. To make an assertion usable as
a checkpoint in every stanza, stack all three step decorators on one handler.

Define the step pattern and the `converters` dict once as private module-level
constants, then apply `@given`, `@when`, and `@then` with the same pattern:

```python
_ALL_AGENT_STATUS_STEP = (
    rf"all agents are %'{AGENT_STATUS_CAPTURE_GROUP}'% "
    r"[in %models? (?P<models>(?:'([^']+)'(?:, (?:and )?|\s+and )?)+)%] "
    + OPTIONAL_TIMEOUT_CLAUSE
)
_ALL_AGENT_STATUS_CONVERTERS = {
    "models": make_list,
    "timeout": lambda v: float(v) if v is not None else None,
}


@given(flexible(_ALL_AGENT_STATUS_STEP), converters=_ALL_AGENT_STATUS_CONVERTERS)
@when(flexible(_ALL_AGENT_STATUS_STEP), converters=_ALL_AGENT_STATUS_CONVERTERS)
@then(flexible(_ALL_AGENT_STATUS_STEP), converters=_ALL_AGENT_STATUS_CONVERTERS)
def assert_all_agent_status(context, status, models, timeout=None):
    ...
```

Rules for checkpoint handlers:

- Use the stacked form **only** for verification-style steps that should be
  available in any stanza. Steps that logically belong to one stanza keep a
  single `@given`/`@when`/`@then` decorator.
- Sharing one `flexible(...)` parser instance across the three decorators is
  safe: `flexible` compiles its regexes once in `__init__` and its matching
  methods are read-only.
- `pytest-bdd` registers each decorator as a separate step-definition fixture
  keyed by step type, so the three registrations cannot collide. Every
  decorator returns the handler unchanged, so error-path unit tests can keep
  calling the function directly.
- Place the handler under the `# Checkpoint steps` comment block in `_main.py`
  (after the When steps).

Reference handlers: `assert_all_agent_status`, `assert_workload_status`,
`assert_workload_status_message`, and `assert_storage_attached`.

## Base-function / private-helper pattern

When two handlers share most of their CLI call, factor out a private helper. The `deploy` and `deploy_local` handlers both delegate to `_deploy`:

```python
@given(flexible("I deploy '{app}' [in model '{model}'] …"))
def deploy(context, app, model, channel, base, num_units):
    _deploy(context, app, model=model, channel=channel, base=base,
            num_units=num_units)

@given(flexible("I deploy '{app}' from a local charm [located at '{path}'] …"))
def deploy_local(context, app, path, model, base, num_units):
    ...
    _deploy(context, path.resolve(), app, model=model, base=base,
            num_units=num_units)

def _deploy(
    context: Context,
    /,
    charm: str | Path,
    app: str | None = None,
    *,
    model: str | None = None,
    channel: str | None = None,
    base: str | None = None,
    num_units: int = 1,
) -> None:
    juju = context.get_juju(model)
    juju.deploy(charm, app, base=base, channel=channel, num_units=num_units)
```

Rules for private helpers:

- Use positional-only `/` for the first arg and keyword-only `*` after.
- Default values belong on the helper, not on every caller.
- Name the helper with a leading underscore (`_deploy`).
- Do not decorate the helper — only the public handler gets `@given`/`@when`/`@then`.

## Error classes

Use the appropriate error class for each failure mode. All custom errors live in `src/pytest_jubilant_bdd/errors.py`.
ASK FIRST if adding a 

| Error class | When to raise |
|------------|--------------|
| `AppNotFoundError` | `context.get_app()` failed; app not in `juju status` |
| `ModelNotFoundError` | Model name not in `context.models` |
| `ExternallyManagedModelError` | `context.models.destroy()` targeted an externally managed model (for example, provisioned by Terragrunt) |
| `TerragruntStackNotFoundError` | Stack name not in `context.stacks` |
| `ControllerNotFoundError` | Controller UUID from stack output not registered with the Juju client |
| `TooManyDeployedAppsError` | Multiple apps with the same name; tell user to scope by model |
| `AssertionError` (built-in) | Verification-style Given steps (`is_deployed`, `is_integrated`, `model_exists`) |

When wrapping a `KeyError` or `OSError`, use `raise … from None` to keep the traceback readable. When several things can go wrong, give each cause its own `except` branch with a specific message (see `deploy_local` and `apply_terragrunt_stack`):

```python
try:
    path = cast(Path, make_file(os.environ[env_var]))
except KeyError:
    raise FileNotFoundError(
        f"Charm not found: environment variable '{env_var}' is not set. "
        f"Either set the environment variable '{env_var}' to the path of "
        f"the local '*.charm' file, or provide a path in the Gherkin step …"
    ) from None
except FileNotFoundError:
    raise FileNotFoundError(
        f"Charm not found: environment variable '{env_var}' is set to "
        f"non-existent path '{os.environ[env_var]}'"
    ) from None
except IsADirectoryError:
    raise IsADirectoryError(
        f"Invalid charm path provided: environment variable '{env_var}' value "
        f"'{os.environ[env_var]}' is set to a directory, not a file"
    ) from None
```

Do **not** bury error handling in one-liners or ternary expressions:

```python
# Good: explicit
if path is None:
    env_var = app.upper().replace("-", "_") + "_CHARM_PATH"
    try:
        path = cast(Path, make_file(os.environ[env_var]))
    except KeyError:
        raise FileNotFoundError(...) from None
    except FileNotFoundError:
        raise FileNotFoundError(...) from None
    except IsADirectoryError:
        raise IsADirectoryError(...) from None

# Bad: buried
path = Path(os.environ[env_var]) if env_var in os.environ else None
```

When converting library errors to `AssertionError` (for Given verification steps), include a helpful message:

```python
try:
    context.get_app(app, model=model)
except AppNotFoundError:
    raise AssertionError(f"'{app}' is not deployed")
except TooManyDeployedAppsError:
    raise AssertionError(
        f"More than one app is named '{app}'. Provide the model name …"
    )
```

## Fixture / context integration

### Accessing Juju

Use `context.get_juju(model)` to obtain a per-model `jubilant.Juju` instance. It creates one on first access and caches it. **Never** construct `Juju()` directly — the context manages model tracking:

```python
juju = context.get_juju(model)   # model-aware
juju = context.get_juju()        # default (current) model
```

### Running host commands

Commands that do not go through a Juju model (for example `charmcraft
pack`) use the module-level `cli` helper from `_core.py` — never
`subprocess` directly. `cli` is also part of the plugin's public API
(`from pytest_jubilant_bdd import cli`):

```python
from ._core import cli

cli("charmcraft", "-v", "pack", cwd=project, check=True)
```

Key details:

- `cli(root, /, *args, stdin=None, check=True, env=None, cwd=None,
  stream=True)` returns a `subprocess.CompletedProcess[str]`.
- `stream=True` (default): the command inherits the `pytest` process's
  `stdout`/`stderr`, streaming output to the user's console as it runs;
  the completed process's `stdout`/`stderr` are `None`. Prefer this for
  long-running commands whose output users want to watch.
- `stream=False`: output is captured, logged, and returned on the
  completed process.
- `check=True` (default): raises `subprocess.CalledProcessError` on a
  non-zero exit code. A missing root command propagates
  `FileNotFoundError` from `subprocess.run` — catch and re-raise it with
  a friendly message.
- Juju commands still go through `jubilant` (`juju.cli(...)`,
  `juju.run(...)`, ...) on the `Juju` instance from
  `context.get_juju()`.
- For a handler dedicated to one external tool, build a module-level
  partial instead of repeating the root command:
  `terragrunt = partial(cli, "terragrunt")` (see `_terragrunt.py`).

Reference handlers: `pack_charm`, `apply_terragrunt_stack`.

### Accessing application state

`context.get_app(app, model=…)` reads `juju status` and returns an `App` dataclass. It raises:

- `AppNotFoundError` — app not found.
- `TooManyDeployedAppsError` — ambiguous app name (same name in multiple models).

For Given verification steps (`is_deployed` pattern), catch these and convert to `AssertionError` with a user-friendly message (§ 6).

### Pushing action/exec results

For `when` steps that call `juju.run()` or `juju.exec()`, push the resulting `Task` onto the context's result stacks so downstream `then` steps can inspect them:

```python
result = juju.run(unit, action, params=params if params else None)
context.action_results.push(result)
```

```python
result = juju.exec(command, **{type_.rstrip("s"): target})
context.exec_results.push(result)
```

Use the `stack` public API: `push()`, `pop()`, `peek()`, `is_empty()`, `len()`.

### Session-scoped state

The `context` fixture is session-scoped. If your handler introduces new mutable state, it will persist across tests. Document it so the unit-test author can clear it in an autouse fixture:

```python
@pytest.fixture(autouse=True)
def _reset_stacks(context: Context) -> None:
    while not context.action_results.is_empty():
        context.action_results.pop()
```

### Checkpoint-step polling with `context.wait()`

Verification handlers use `context.wait()` to poll a readiness condition until the assertion passes three times consecutively:

```python
@given(flexible(_WORKLOAD_STATUS_STEP), converters=_WORKLOAD_STATUS_CONVERTERS)
@when(flexible(_WORKLOAD_STATUS_STEP), converters=_WORKLOAD_STATUS_CONVERTERS)
@then(flexible(_WORKLOAD_STATUS_STEP), converters=_WORKLOAD_STATUS_CONVERTERS)
def assert_workload_status(context, type_, target, status, timeout):
    match type_:
        case "app":
            context.wait(
                ready=lambda ctx: assertions.app.all_unit_statuses_are(
                    ctx, target, expected=status
                ),
                timeout=timeout,
            )
        case "unit":
            context.wait(
                ready=lambda ctx: assertions.unit.all_statuses_are(
                    ctx, target, expected=status
                ),
                timeout=timeout,
            )
```

Key details:

- The `ready` lambda receives the `Context` object — use the `ctx` parameter, not the outer `context`.
- `wait` polls the lambda until it returns `True` three times in a row, then returns.
- On timeout, `wait` raises `TimeoutError` ("Wait timed out") — do **not** catch this; let pytest surface it.
- Handlers with the optional `within '{timeout}' seconds` clause (from `OPTIONAL_TIMEOUT_CLAUSE`) pass the parsed timeout to `context.wait(timeout=…)`. When the clause is absent, `timeout=None` and `wait` falls back to the global `--juju-bdd-wait-timeout`.
- Assertion helpers live in `src/pytest_jubilant_bdd/_assertions.py`. The three namespaces are `assertions.app`, `assertions.model`, and `assertions.unit`.

Reference handlers: `assert_workload_status`, `assert_workload_status_message`, `assert_all_agent_status`.

## Feature file authoring

Feature files live in `tests/unit/features/<keyword>.feature` (one per step type: `given.feature`, `when.feature`, `then.feature`).

### Scenario naming

Each `@scenario` test method references a scenario by name. Match the existing naming convention:

| Scenario name | Test method |
|--------------|------------|
| `Deploy` | `test_required` |
| `Deploy with all optionals` | `test_with_optionals` |
| `Add unit` | `test_required` |
| `Add unit in model` | `test_with_optionals` |

### Background vs. explicit Given steps

Use a `Background:` block only when **every** scenario in the file shares the same setup step. Otherwise, repeat `Given …` per scenario. The existing `given.feature` file does not use `Background:` — each scenario is self-contained:

```gherkin
Scenario: Deploy
  Given I deploy 'slurmctld'

Scenario: Deploy with all optionals
  Given I add model 'test'
  Given I deploy 'slurmctld' in model 'test' from channel 'latest/edge' on base 'ubuntu@24.04' with '3' units
```

### "All optionals" scenario

Exercise every optional clause in a single scenario. Order them for readability; the `flexible` parser matches them in any order. Do **not** write a separate scenario for each optional clause or for each permutation of clauses.

### New scenarios for branching handlers

Handlers with a `type_` capture group (e.g. `assert_workload_status`, whether `parsers.re` or `flexible` with `%…%` blocks) need **two** scenarios: one for `app` and one for `unit`. These exercise different code paths in the handler's `match` statement.

### Checkpoint conversions need no new scenarios

Converting an existing `@then` handler into a checkpoint handler (stacking `@given`/`@when`/`@then`, see *Checkpoint handlers*) does **not** require new scenarios in `given.feature` or `when.feature`: the stacked decorators reuse the exact same pattern for every step type, and the handler body is already exercised by the existing `then.feature` scenarios. Only add new scenarios when the step text itself changes.

## Cross-reference: unit tests

Do not duplicate test patterns here. After implementing the handler and feature scenarios, follow the unit-testing skill for writing the test class:

- Path: `.agents/skills/unit-testing/SKILL.md`
- Covers: `Test<Handler>` class structure, `@staticmethod @scenario`, error-path `pytest.raises`, fixture setup (`mock_subprocess_run`, `mock_status_json`, `_mock_time`), helper-function usage (`make_status_json`, `make_app_with_relation`, `make_task_json`), and subprocess assertion patterns.
- **The handler and its tests must land in the same change.**
- Converting an existing handler to a checkpoint handler adds no new code paths: the existing `Test<Handler>` class in `test_then_steps.py` continues to cover it (the decorators return the function unchanged), so no new test class is required.

## Updating `README.md`

If the handler is a public-facing Gherkin step, add a bullet under the appropriate section in `README.md` with a one-line description:

```markdown
* `add_unit`: A `given` step handler for adding units to a deployed
  application.
```

Rules:

- Keep bullets alphabetized within each section (Given / When / Checkpoint).
- Use backticks for the handler function name.
- Document checkpoint handlers as "A checkpoint step handler for …" (usable in
  `given`, `when`, or `then` blocks via `And`/`But`), not "A `then` step
  handler for …".
- Skip this step for internal helpers (`_deploy`) that aren't surfaced to Gherkin users.

## Constraints

- DO NOT edit production code (`src/pytest_jubilant_bdd/`) without explicit user approval. If you encounter a bug while writing tests, stop and propose a resolution. Wait for approval before making changes.
- DO NOT edit modules other than `src/pytest_jubilant_bdd/_main.py` without explicit user approval. If you want to modify other modules, stop and provide a justification. Wait for approval before making changes.
- DO NOT add new runtime or test dependencies beyond what is already in `pyproject.toml`. The existing test-time dependencies are `jubilant`, `pytest-bdd`, and `pyfakefs`.
- DO add a PEP 257 docstring to every public handler function.
- DO run `just unit` to verify all tests pass after implementing the handler and tests.
- DO run `just fmt` and `just lint` to ensure code style compliance.
- DO use explicit `raise` statements instead of burying error handling in one-liners or ternary expressions.