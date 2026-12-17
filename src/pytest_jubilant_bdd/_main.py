#!/usr/bin/env python3
# Copyright 2026 Canonical Ltd.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""``pytest-jubilant-bdd`` plugin module."""

__all__ = ["Context"]

import json
import logging
import os
import subprocess
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any, cast

import pytest
from jubilant import Juju, TaskError
from pytest_bdd import given, parsers, then, when
from pytest_bdd.parser import Step

from ._assertions import assertions
from ._constants import (
    AGENT_STATUS_CAPTURE_GROUP,
    DEFAULT_WAIT_TIMEOUT,
    NO_TEARDOWN_FLAG_NAME,
    OPTIONAL_COMPLETION_TIMEOUT_CLAUSE,
    OPTIONAL_MODEL_CLAUSE,
    OPTIONAL_TIMEOUT_CLAUSE,
    WAIT_TIMEOUT_FLAG_NAME,
    WORKLOAD_STATUS_CAPTURE_GROUP,
    AgentStatus,
    WorkloadStatus,
)
from ._context import Context, RuntimeInfo
from ._core import cli, command_as_user
from ._parsers import (
    StepTemplate,
    flexible,
    make_dict,
    make_dir,
    make_file,
    make_list,
    make_storage_directive,
)
from .errors import AppNotFoundError, TooManyDeployedAppsError, UnitNotFoundError

logger = logging.getLogger("pytest-jubilant-bdd")

# ---
# `pytest` hooks.
# ---


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register ``pytest-jubilant-bdd``-specific command-line options.

    Args:
        parser: The :class:`pytest.Parser` object for this ``pytest-jubilant-bdd`` session.

    Notes:
        - Upstream ``pytest_configure`` hook documentation:
          https://docs.pytest.org/en/stable/reference/reference.html#pytest.hookspec.pytest_addoption
    """
    group = parser.getgroup("jubilant-bdd")
    group.addoption(
        NO_TEARDOWN_FLAG_NAME,
        action="store_true",
        default=False,
        help="Skip teardown of model(s) after BDD tests complete.",
    )
    group.addoption(
        WAIT_TIMEOUT_FLAG_NAME,
        action="store",
        type=float,
        default=DEFAULT_WAIT_TIMEOUT,
        help="Set the wait timeout (in seconds) for the BDD testing context.",
    )


# ---
# `pytest` fixtures.
# ---


@pytest.fixture(scope="session")
def context(request: pytest.FixtureRequest) -> Iterator[Context]:
    """Track the testing context of a ``pytest`` session."""
    context = Context(wait_timeout=cast(float, request.config.getoption(WAIT_TIMEOUT_FLAG_NAME)))

    yield context

    if request.session.testsfailed:
        logs = {model: context.get_juju(model).debug_log(limit=1000) for model in context.models}
        print(json.dumps(logs, indent=4, sort_keys=True), end="")

    if not request.config.getoption(NO_TEARDOWN_FLAG_NAME):
        context.models.destroy(destroy_storage=True, force=True)
        context.stacks.destroy()


# ---
# `pytest` hooks.
# ---


@pytest.hookimpl
def pytest_bdd_before_step(step: Step) -> None:
    """Process a step before its arguments are evaluated and its step function is called."""
    runtime = RuntimeInfo()

    substitutions = {"runtime.juju_architecture": runtime.juju_architecture}
    content = StepTemplate(step.name).safe_substitute(substitutions)

    logger.info('current step: "%s"', content)
    step.name = content


# ---
# Gherkin step handlers.
# ---


# Given steps - Setup and context building


@given(
    flexible("I add model '{model}' [with constraints '{constraints}']"),
    converters={"constraints": make_dict},
)
def add_model(context: Context, model: str, constraints: Mapping[str, Any]) -> None:
    """Add a new model.

    Notes:
        - Model constraints are set after the model is created.
        - Model configuration options are set after the model is created.
    """
    context.models.add(model)

    if constraints:
        context.models[model].model_constraints(constraints)

    env_var = model.upper().replace("-", "_") + "_MODEL_CLOUDINIT_USERDATA"
    cloudinit_userdata = Path(os.getenv(env_var, default=""))
    if cloudinit_userdata.is_file():
        logger.info(
            "setting `cloudinit-userdata` for model '%s': '%s' is set to '%s'",
            model,
            env_var,
            cloudinit_userdata,
        )

        try:
            context.models[model].model_config(
                {"cloudinit-userdata": cloudinit_userdata.read_text()}
            )
        except OSError as e:
            logger.warning("failed to read '%s'", cloudinit_userdata)
            logger.debug(e)
    else:
        logger.warning("'%s' is set but '%s' is not a file", env_var, cloudinit_userdata)


_ADD_UNIT_STEP = "I add '{num_units}' %units?% to app '{app}' " + OPTIONAL_MODEL_CLAUSE
_ADD_UNIT_CONVERTERS = {"num_units": int}


@given(flexible(_ADD_UNIT_STEP), converters=_ADD_UNIT_CONVERTERS)  # type: ignore
@when(flexible(_ADD_UNIT_STEP), converters=_ADD_UNIT_CONVERTERS)  # type: ignore
def add_unit(context: Context, num_units: int, app: str, model: str | None) -> None:
    """Add units to a deployed application."""
    juju = context.get_juju(model)

    juju.add_unit(app, num_units=num_units)


@given(
    flexible(
        r"%I add (?:'(?P<num_machines>\d+)' |a )machines?%"
        "[to '{target}'] "
        "[%(?:that )?uses?% base '{base}'] "
        "[with constraints '{constraints}'] "
        "[with disks '{disks}'] " + OPTIONAL_MODEL_CLAUSE
    ),
    converters={
        "num_machines": lambda v: int(v) if v is not None else 1,
        "constraints": make_dict,
    },
)
def add_machine(
    context: Context,
    num_machines: int = 1,
    target: str | None = None,
    base: str | None = None,
    constraints: Mapping[str, Any] | None = None,
    disks: str | None = None,
    model: str | None = None,
) -> None:
    """Add one or more machines to a Juju model.

    Notes:
        - This step handler cannot be used with Kubernetes clouds.
    """
    juju = context.get_juju(model)

    juju.add_machine(
        target,
        base=base,
        constraints=constraints or None,
        disks=disks,
        num_machines=num_machines,
    )


@given(
    flexible(
        "I add storage '{storage}' to unit '{unit}' "
        "[from pool '{pool}'] "
        "[of size '{size}'] "
        "[with '{count}' %instances?%] " + OPTIONAL_MODEL_CLAUSE
    ),
    converters={"count": lambda v: int(v) if v is not None else 1},
)
def add_storage(
    context: Context,
    storage: str,
    unit: str,
    pool: str | None,
    size: str | None,
    count: int,
    model: str | None,
) -> None:
    """Add one or more storage instances to a deployed unit.

    Notes:
        - The storage directive is built from the optional clauses in the order
          recommended by the Juju CLI: ``<pool>,<count>,<size>``. If no count is
          provided, one storage instance is added.
    """
    juju = context.get_juju(model)

    parts: list[str] = []
    if pool is not None:
        parts.append(pool)
    parts.append(str(count))
    if size is not None:
        parts.append(size)

    juju.cli("add-storage", unit, f"{storage}={','.join(parts)}")


_REMOVE_APP_STEP = (
    r"%I\s+(?:(?P<force>forcibly)\s+)?remove% "
    r"%apps? (?P<apps>(?:'([^']+)'(?:, (?:and )?|\s+and )?)+)%"
    " [destroy %(?P<destroy_storage>its|their) storage%] " + OPTIONAL_MODEL_CLAUSE
)
_REMOVE_APP_CONVERTERS = {
    "apps": make_list,
    "force": lambda v: v is not None,
    "destroy_storage": lambda v: v is not None,
}


@given(flexible(_REMOVE_APP_STEP), converters=_REMOVE_APP_CONVERTERS)
@when(flexible(_REMOVE_APP_STEP), converters=_REMOVE_APP_CONVERTERS)
def remove_app(
    context: Context,
    apps: list[str],
    model: str | None,
    force: bool = False,
    destroy_storage: bool = False,
) -> None:
    """Remove one or more applications from a Juju model."""
    juju = context.get_juju(model)

    juju.remove_application(*apps, destroy_storage=destroy_storage, force=force)


_REMOVE_UNIT_STEP = (
    r"I remove %units? (?P<units>(?:'([^']+)'(?:, (?:and )?|\s+and )?)+)%" + OPTIONAL_MODEL_CLAUSE
)
_REMOVE_UNIT_CONVERTERS = {"units": make_list}


@given(flexible(_REMOVE_UNIT_STEP), converters=_REMOVE_UNIT_CONVERTERS)  # type: ignore
@when(flexible(_REMOVE_UNIT_STEP), converters=_REMOVE_UNIT_CONVERTERS)  # type: ignore
def remove_unit(context: Context, units: list[str], model: str | None) -> None:
    """Remove one or more units from a deployed application."""
    juju = context.get_juju(model)

    juju.remove_unit(*units)


@given(
    flexible(
        r"I remove %storage (?P<storages>(?:'([^']+)'(?:, (?:and )?|\s+and )?)+)%"
        + OPTIONAL_MODEL_CLAUSE
    ),
    converters={"storages": make_list},
)
def remove_storage(context: Context, storages: list[str], model: str | None) -> None:
    """Remove one or more storage instances from a Juju model."""
    juju = context.get_juju(model)

    juju.cli("remove-storage", *storages)


@given(
    flexible("I pack %an?% '{app}' charm [from project directory '{project_dir}']"),
)
def pack_charm(context: Context, app: str, project_dir: str | None) -> None:
    """Pack a charm from a project directory using ``charmcraft``.

    If the ``<APP>_CHARM_PATH`` environment variable is set, ``charmcraft
    pack`` is skipped. This allows the ``deploy_local`` step handler to use
    a pre-built ``*.charm`` file instead.

    If ``project_dir`` is not provided, then the current working directory
    is used instead.
    """
    env_var = app.upper().replace("-", "_") + "_CHARM_PATH"
    if env_var in os.environ:
        logger.info("skipping charmcraft pack: '%s' is set to '%s'", env_var, os.environ[env_var])
        return

    project = Path(project_dir) if project_dir else Path.cwd()
    try:
        cli("charmcraft", "-v", "pack", cwd=project, check=True)
    except FileNotFoundError:
        raise FileNotFoundError("'charmcraft' is not installed or not found on PATH") from None

    charms = list(project.glob(f"{app}*.charm"))
    if not charms:
        raise FileNotFoundError(f"No .charm file found for '{app}' in '{project}'")

    charms[0].rename(f"{app}.charm")


@given(
    flexible(
        "I deploy '{app}' "
        "[from channel '{channel}'] "
        "[on base '{base}'] "
        r"[to %machines? (?P<machines>(?:'([^']+)'(?:, (?:and )?|\s+and )?)+)%] "
        "[with '{num_units}' %units?%] "
        "[with name '{name}'] "
        "[with config '{config}'] "
        "[with %constraints?% '{constraints}'] "
        "[with %storage?% '{storage}'] " + OPTIONAL_MODEL_CLAUSE
    ),
    converters={
        "num_units": lambda v: int(v) if v is not None else 1,
        "machines": lambda v: [str(machine) for machine in make_list(v)],
        "config": make_dict,
        "constraints": make_dict,
        "storage": make_storage_directive,
    },
)
def deploy(
    context: Context,
    app: str,
    model: str | None,
    channel: str | None,
    base: str | None,
    machines: list[str] | None,
    num_units: int,
    name: str | None,
    config: Mapping[str, Any],
    constraints: Mapping[str, Any],
    storage: Mapping[str, str],
) -> None:
    """Deploy an application from Charmhub."""
    _deploy(
        context,
        app,
        model=model,
        channel=channel,
        base=base,
        machines=machines,
        num_units=num_units,
        name=name,
        config=config,
        constraints=constraints,
        storage=storage,
    )


@given(
    flexible(
        "I deploy '{app}' from a local charm "
        "[located at '{path}'] "
        "[on base '{base}'] "
        r"[to %machines? (?P<machines>(?:'([^']+)'(?:, (?:and )?|\s+and )?)+)%] "
        "[with '{num_units}' %units?%] "
        "[with name '{name}'] "
        "[with config '{config}'] "
        "[with %constraints?% '{constraints}'] "
        "[with %storage?% '{storage}'] " + OPTIONAL_MODEL_CLAUSE
    ),
    converters={
        "path": make_file,
        "num_units": lambda v: int(v) if v is not None else 1,
        "machines": lambda v: [str(machine) for machine in make_list(v)],
        "config": make_dict,
        "constraints": make_dict,
        "storage": make_storage_directive,
    },
)
def deploy_local(
    context: Context,
    app: str,
    path: Path | None,
    model: str | None,
    base: str | None,
    machines: list[str] | None,
    num_units: int,
    name: str | None,
    config: Mapping[str, Any],
    constraints: Mapping[str, Any],
    storage: Mapping[str, str],
) -> None:
    """Deploy an application from a local ``*.charm`` file."""
    if path is None:
        # Allow the charm path to be resolved from an environment variable
        # if "located at '{path}'" isn't provided in the Gherkin step.
        env_var = app.upper().replace("-", "_") + "_CHARM_PATH"
        try:
            path = cast(Path, make_file(os.environ[env_var]))
            # Explicitly cast to `Path` since `path` cannot be `None` here since `os.environ`
            # raises a `KeyError` if `env_var` is not set instead of returning `None`.
        except KeyError:
            raise FileNotFoundError(
                f"Charm not found: environment variable '{env_var}' is not set. "
                f"Either set the environment variable '{env_var}' to the path of "
                f"the local '*.charm' file, or provide a path in the Gherkin step "
                f"(\"I deploy '{app}' from a local charm located at '<path>'\")"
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

    _deploy(
        context,
        path.resolve(),
        app,
        model=model,
        base=base,
        machines=machines,
        num_units=num_units,
        name=name,
        config=config,
        constraints=constraints,
        storage=storage,
    )


def _deploy(
    context: Context,
    /,
    charm: str | Path,
    app: str | None = None,
    *,
    model: str | None = None,
    channel: str | None = None,
    base: str | None = None,
    machines: list[str] | None = None,
    name: str | None = None,
    num_units: int = 1,
    config: Mapping[str, Any] | None = None,
    constraints: Mapping[str, Any] | None = None,
    storage: Mapping[str, str] | None = None,
) -> None:
    """Deploy an application."""
    juju = context.get_juju(model)

    juju.deploy(
        charm,
        name or app,
        base=base,
        channel=channel,
        num_units=num_units,
        config=config,
        constraints=constraints,
        storage=storage,
        to=machines,
    )


@given(
    flexible(
        "I create offer '{name}' "
        "from app '{app}' "
        "and endpoint '{endpoint}' " + OPTIONAL_MODEL_CLAUSE
    )
)
def create_offer(context: Context, name: str, app: str, endpoint: str, model: str | None) -> None:
    """Create a cross-model offer from a deployed application's endpoint."""
    juju = context.get_juju(model)

    juju.offer(app, endpoint=endpoint, name=name)


@given(flexible("I consume offer '{offer}' [as '{alias}'] " + OPTIONAL_MODEL_CLAUSE))
def consume_offer(context: Context, offer: str, alias: str | None, model: str | None) -> None:
    """Consume a remote offer into a model."""
    juju = context.get_juju(model)

    juju.consume(offer, alias)


_INTEGRATE_STEP = "I integrate '{app_one}' with '{app_two}' " + OPTIONAL_MODEL_CLAUSE


@given(flexible(_INTEGRATE_STEP))
@when(flexible(_INTEGRATE_STEP))
def integrate(context: Context, app_one: str, app_two: str, model: str | None) -> None:
    """Integrate two applications together."""
    juju = context.get_juju(model)

    juju.integrate(app_one, app_two)


_DISINTEGRATE_STEP = "I disintegrate '{app_one}' and '{app_two}' " + OPTIONAL_MODEL_CLAUSE


@given(flexible(_DISINTEGRATE_STEP))
@when(flexible(_DISINTEGRATE_STEP))
def disintegrate(context: Context, app_one: str, app_two: str, model: str | None) -> None:
    """Disintegrate two applications (remove the relation between them)."""
    juju = context.get_juju(model)

    juju.remove_relation(app_one, app_two)


@given(parsers.parse("model '{model}' exists"))
def model_exists(context: Context, model: str) -> None:
    """Verify that a model exists in the current testing context."""
    assert model in context.models


@given(flexible("'{option}' for app '{app}' is set to '{value}' " + OPTIONAL_MODEL_CLAUSE))
def is_app_config_set(
    context: Context,
    option: str,
    app: str,
    value: str,
    model: str | None,
) -> None:
    """Verify that a configuration option for a deployed application is set to a value."""
    juju = context.get_juju(model)
    config = juju.config(app)
    actual = config.get(option)
    if isinstance(actual, bool):
        matches = str(actual).lower() == value.lower()
    else:
        matches = str(actual) == value
    if not matches:
        message = f"Option '{option}' for app '{app}' is not set to '{value}'"
        if model:
            message += f" in model '{model}'"
        raise AssertionError(message)


@given(flexible("'{app_one}' is integrated with '{app_two}' " + OPTIONAL_MODEL_CLAUSE))
def is_integrated(context: Context, app_one: str, app_two: str, model: str | None) -> None:
    """Verify that two applications are integrated."""
    try:
        app = context.get_app(app_one, model=model)
    except AppNotFoundError:
        message = f"'{app_one}' is not deployed"
        if model:
            message += f" in model '{model}'"
        raise AssertionError(message)
    except TooManyDeployedAppsError:
        raise AssertionError(
            f"More than one app is named '{app_one}'. Provide the model name in the "
            f"Gherkin step to check for the integration of a specific app instance. "
            f"(\"'{app_one}' is integrated with '{app_two}' in model '<model>'\")"
        )

    for integrations in app.relations.values():
        for integration in integrations:
            if integration.related_app == app_two:
                return

    message = f"'{app_one}' is not integrated with '{app_two}'"
    if model:
        message += f" in model '{model}'"
    raise AssertionError(message)


@given(flexible("'{app}' is deployed " + OPTIONAL_MODEL_CLAUSE))
def is_deployed(context: Context, app: str, model: str | None) -> None:
    """Verify that an application is deployed."""
    try:
        context.get_app(app, model=model)
    except AppNotFoundError:
        message = f"'{app}' is not deployed"
        if model:
            message += f" in model '{model}'"
        raise AssertionError(message)
    except TooManyDeployedAppsError:
        raise AssertionError(
            f"More than one app is named '{app}'. Provide the model name in the "
            f"Gherkin step to check for the existence of specific app instance. "
            f"(\"'{app}' is deployed in model '<model>'\")"
        )


@given(flexible("application '{app}' exists " + OPTIONAL_MODEL_CLAUSE))
def app_exists(context: Context, app: str, model: str | None) -> None:
    """Verify that an application exists in the deployment."""
    try:
        context.get_app(app, model=model)
    except AppNotFoundError:
        message = f"Application '{app}' does not exist"
        if model:
            message += f" in model '{model}'"
        raise AssertionError(message)
    except TooManyDeployedAppsError:
        raise AssertionError(
            f"More than one app is named '{app}'. Provide the model name in the "
            f"Gherkin step to check for the existence of a specific app instance. "
            f"(\"application '{app}' exists in model '<model>'\")"
        )


@given(flexible("unit '{unit}' exists " + OPTIONAL_MODEL_CLAUSE))
def unit_exists(context: Context, unit: str, model: str | None) -> None:
    """Verify that a unit exists in the deployment."""
    app = unit.split("/", maxsplit=1)[0]

    try:
        context.get_unit(unit, model=model)
    except AppNotFoundError:
        message = f"App '{app}' is not deployed"
        if model:
            message += f" in model '{model}'"
        message += f", so unit '{unit}' cannot exist"
        raise AssertionError(message)
    except UnitNotFoundError:
        message = f"Unit '{unit}' does not exist"
        if model:
            message += f" in model '{model}'"
        raise AssertionError(message)
    except TooManyDeployedAppsError:
        raise AssertionError(
            f"More than one app is named '{app}'. Provide the model name in the "
            f"Gherkin step to check for the existence of a specific unit. "
            f"(\"unit '{unit}' exists in model '<model>'\")"
        )


@given(parsers.parse("environment variable '{env_var}' is set"))
def is_env_var_set(context: Context, env_var: str) -> None:
    """Verify that a required environment variable is set in the test environment."""
    value = os.environ.get(env_var)
    if value is None:
        raise AssertionError(
            f"Environment variable '{env_var}' is not set. "
            f"Export '{env_var}' in the environment running the tests "
            f"(for example, 'export {env_var}=...') before invoking pytest."
        )
    if not value:
        raise AssertionError(
            f"Environment variable '{env_var}' is set to an empty value. "
            f"Export '{env_var}' with a non-empty value in the environment "
            f"running the tests before invoking pytest."
        )


@given(parsers.parse("I set environment variable '{env_var}' to '{value}'"))
def set_env_var(context: Context, env_var: str, value: str) -> None:
    """Set an environment variable in the test environment."""
    os.environ[env_var] = value
    logger.info("setting environment variable '%s'", env_var)


@given(flexible("I reset '{option}' for app '{app}' " + OPTIONAL_MODEL_CLAUSE))
def reset_app_config(
    context: Context,
    option: str,
    app: str,
    model: str | None,
) -> None:
    """Reset a configuration option for a deployed application to its default."""
    juju = context.get_juju(model)

    juju.config(app, reset=option)


@given(flexible("I set '{option}' for app '{app}' to '{value}' " + OPTIONAL_MODEL_CLAUSE))
def set_app_config(
    context: Context,
    option: str,
    app: str,
    value: str,
    model: str | None,
) -> None:
    """Set a configuration option for a deployed application."""
    juju = context.get_juju(model)

    juju.config(app, values={option: value})


@given(parsers.parse("I set '{option}' for model '{model}' to '{value}'"))
def set_model_config(context: Context, option: str, model: str, value: str) -> None:
    """Set a configuration option for a Juju model."""
    if option == "cloudinit-userdata":
        path = Path(value)
        if not path.is_file():
            raise FileNotFoundError(f"Cloud-init user data file not found: '{value}'") from None

        value = path.read_text()

    juju = context.get_juju(model)
    juju.model_config({option: value})


@given(parsers.parse("I reset '{option}' for model '{model}'"))
def reset_model_config(context: Context, option: str, model: str) -> None:
    """Reset a configuration option for a Juju model to its default."""
    juju = context.get_juju(model)
    juju.model_config(reset=option)


@given(parsers.parse("I switch to model '{model}'"))
def switch_model(context: Context, model: str) -> None:
    """Switch the default model for subsequent step handlers.

    All following steps that accept an optional model parameter will use
    this model when no explicit model is provided.
    """
    context.default_model = model


@given(
    flexible("I apply Terragrunt stack '{name}' [located at '{path}']"),
    converters={"path": make_dir},
)
def apply_terragrunt_stack(context: Context, name: str, path: Path | None) -> None:
    """Apply a Terragrunt stack."""
    if path is None:
        env_var = name.upper().replace("-", "_") + "_TERRAGRUNT_STACK_PATH"
        try:
            path = cast(Path, make_dir(os.environ[env_var]))
            # Explicitly cast to `Path` since `path` cannot be `None` here since `os.environ`
            # raises a `KeyError` if `env_var` is not set instead of returning `None`.
        except KeyError:
            raise FileNotFoundError(
                f"Terragrunt stack not found: environment variable '{env_var}' is not set. "
                f"Either set the environment variable '{env_var}' to the path of "
                f"the local Terragrunt stack directory, or provide a path in the Gherkin step "
                f"(\"I apply Terragrunt stack '{name}' located at '<path>'\")"
            ) from None
        except FileNotFoundError:
            raise FileNotFoundError(
                f"Terragrunt stack not found: environment variable '{env_var}' is set to "
                f"non-existent path '{os.environ[env_var]}'"
            ) from None
        except NotADirectoryError:
            raise NotADirectoryError(
                f"Invalid Terragrunt stack path provided: environment variable '{env_var}' value "
                f"'{os.environ[env_var]}' is set to a file, not a directory"
            ) from None

    context.stacks.apply(path, name=name)
    for model, harness in context.stacks.get_models(name).items():
        context.models.add_external(model, harness)


# When steps - Actions


@when(
    flexible(
        r"I run action '{action}' on %units? (?P<units>(?:'([^']+)'(?:, (?:and )?|\s+and )?)+)%"
        "[with parameters '{params}'] "
        + OPTIONAL_MODEL_CLAUSE
        + " "
        + OPTIONAL_COMPLETION_TIMEOUT_CLAUSE
    ),
    converters={
        "units": make_list,
        "params": make_dict,
        "wait": lambda v: float(v) if v is not None else None,
    },
)
def run_action(
    context: Context,
    action: str,
    units: list[str],
    params: Mapping[str, Any],
    model: str | None,
    wait: float | None = None,
) -> None:
    """Run an action on one or more units."""
    juju = context.get_juju(model)

    for unit in units:
        # `Juju.run` performs a `NoneType` check on `params`, but not a zero-value check.
        # Set `params` to `None` if the Gherkin step doesn't include action parameters to
        # avoid the creation of a superfluous temp file.
        try:
            result = juju.run(unit, action, params=params if params else None, wait=wait)
        except TaskError as e:
            result = e.task

        context.action_results.push(result)


@when(
    flexible(
        r"I execute '{command}' on %(?P<type_>machines?|units?) (?P<targets>(?:'([^']+)'(?:, (?:and )?|\s+and )?)+)% "
        r"[as user '{user}'] " + OPTIONAL_MODEL_CLAUSE + " " + OPTIONAL_COMPLETION_TIMEOUT_CLAUSE
    ),
    converters={
        "targets": make_list,
        "wait": lambda v: float(v) if v is not None else None,
    },
)
def run_exec(
    context: Context,
    command: str,
    type_: str,
    targets: list[str | int],
    model: str | None,
    user: str | None = None,
    wait: float | None = None,
) -> None:
    """Run remote commands on provided targets.

    Notes:
        - When the optional ``as user '{user}'`` clause is provided, the command is
          executed as that user with ``sudo``. Runs as root by default.
    """
    juju = context.get_juju(model)
    command = command_as_user(command, user)

    for target in targets:
        try:
            match type_.rstrip("s"):
                case "machine":
                    result = juju.exec(command, machine=target, wait=wait)
                case "unit":
                    result = juju.exec(command, unit=cast(str, target), wait=wait)
        except TaskError as e:
            result = e.task

        context.exec_results.push(result)  # type: ignore[reportPossiblyUnboundVariable] # noqa
        # `result` cannot be unbound because this step handler will always match `type_`
        # to "machine" or "unit". Otherwise, this handler will not match the Gherkin step.


@when(
    flexible(
        r"I ssh into %(?P<type_>machine|unit) '(?P<target>[^']+)'% "
        r"and I execute '{command}' "
        r"[as user '{user}'] "
        r"[%us(?:e|ing) (?:identity|private key)% file '{identity_file}'] "
        + OPTIONAL_MODEL_CLAUSE
        + " "
        + OPTIONAL_COMPLETION_TIMEOUT_CLAUSE
    ),
    converters={"wait": lambda v: float(v) if v is not None else None, "identity_file": make_file},
)
def run_ssh(
    context: Context,
    type_: str,
    target: str | int,
    command: str,
    model: str | None,
    user: str | None,
    wait: float | None,
    identity_file: Path | None,
) -> None:
    """SSH into a machine or unit and execute a command.

    Notes:
        - When the optional ``as user '{user}'`` clause is provided, the command is
          executed as that user with ``sudo``. Runs as the ``ubuntu`` user that ``juju ssh``
          connects as by default.
    """
    juju = context.get_juju(model)

    if type_ == "machine":
        target = int(target)

    ssh_options: list[str] = []
    if identity_file is not None:
        ssh_options.extend(["-i", str(identity_file)])

    result = _ssh_with_timeout(
        juju,
        target=target,
        command=command_as_user(command, user),
        timeout=wait,
        ssh_options=ssh_options,
    )
    context.ssh_results.push(result)


def _ssh_with_timeout(
    juju: Juju,
    /,
    *,
    target: str | int,
    command: str,
    timeout: float | None = None,
    ssh_options: Iterable[str] = (),
) -> str:
    """Run ``juju ssh`` with a client-side wall-clock timeout.

    Args:
        juju: The Juju CLI harness to execute ``command`` through.
        target: Remote target to execute ``command`` on.
        command: Command to execute on ``target``.
        timeout: Optional wait timeout for executed command.
        ssh_options: ``ssh`` client options, for example ``["-i", "/path/to/identity-file"]``

    Warnings:
        - If ``TimeoutError`` is raised, the local ``juju ssh`` process will be killed,
          but the remote process that caused the ``TimeoutError`` to be raised may continue
          running on the machine/unit.

    Raises:
        TimeoutError: Raised if the ssh command does not complete within *timeout* seconds.
    """
    try:
        stdout, _ = juju._cli("ssh", str(target), *ssh_options, command, timeout=timeout)  # noqa: SLF001
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"juju ssh '{command}' did not complete within {timeout}s") from None

    return stdout


@when(
    flexible(
        r"I copy '{source}' to %(?:machine|unit) '(?P<target>[^']+)'% "
        r"[at '{remote_path}'] "
        r"[%us(?:e|ing) (?:identity|private key)% file '{identity_file}'] " + OPTIONAL_MODEL_CLAUSE
    ),
    converters={"identity_file": make_file},
)
def scp_push(
    context: Context,
    source: str,
    target: str,
    remote_path: str | None,
    model: str | None,
    identity_file: Path | None,
) -> None:
    """Copy a local file or directory to a deployed unit or machine.

    Raises:
        FileNotFoundError: Raised if the local ``source`` path does not exist.

    Notes:
        - When ``at '{remote_path}'`` is omitted, the file is copied into the
          remote user's home directory on the target unit or machine.
        - The transfer always passes ``-r`` to the ``scp`` client, so
          directories are copied recursively; ``-r`` has no effect on plain
          files.
    """
    source_path = Path(source)
    if not source_path.exists():
        raise FileNotFoundError(f"Source not found: '{source}' does not exist") from None

    juju = context.get_juju(model)

    if remote_path is None:
        destination = target
    else:
        destination = f"{target}:{remote_path}"

    scp_options = ["-r"]
    if identity_file is not None:
        scp_options.extend(["-i", str(identity_file)])

    juju.scp(source, destination, scp_options=scp_options)


@when(
    flexible(
        r"I copy '{remote_path}' from %(?:machine|unit) '(?P<target>[^']+)'% "
        r"[to '{local_path}'] "
        r"[%us(?:e|ing) (?:identity|private key)% file '{identity_file}'] " + OPTIONAL_MODEL_CLAUSE
    ),
    converters={"identity_file": make_file},
)
def scp_pull(
    context: Context,
    remote_path: str,
    target: str,
    local_path: str | None,
    model: str | None,
    identity_file: Path | None,
) -> None:
    """Copy a file or directory from a deployed unit or machine.

    Notes:
        - When ``to '{local_path}'`` is omitted, the file is written into
          the working directory using the basename of the remote path.
        - The transfer always passes ``-r`` to the ``scp`` client, so
          directories are copied recursively; ``-r`` has no effect on plain
          files.
    """
    juju = context.get_juju(model)

    if local_path is None:
        local_path = Path(remote_path).name

    scp_options = ["-r"]
    if identity_file is not None:
        scp_options.extend(["-i", str(identity_file)])

    juju.scp(f"{target}:{remote_path}", local_path, scp_options=scp_options)


# Checkpoint steps - Attestation and verification.
#
# Each handler below is registered as a `given`, `when`, and `then` step so
# that checkpoint-style assertions can be used in any stanza of a scenario
# through the `And` and `But` conjunctions.


_ALL_AGENT_STATUS_STEP = (
    rf"all agents are %'{AGENT_STATUS_CAPTURE_GROUP}'% "
    r"[in %models? (?P<models>(?:'([^']+)'(?:, (?:and )?|\s+and )?)+)%] " + OPTIONAL_TIMEOUT_CLAUSE
)
_ALL_AGENT_STATUS_CONVERTERS = {
    "models": make_list,
    "timeout": lambda v: float(v) if v is not None else None,
}


@given(flexible(_ALL_AGENT_STATUS_STEP), converters=_ALL_AGENT_STATUS_CONVERTERS)
@when(flexible(_ALL_AGENT_STATUS_STEP), converters=_ALL_AGENT_STATUS_CONVERTERS)
@then(flexible(_ALL_AGENT_STATUS_STEP), converters=_ALL_AGENT_STATUS_CONVERTERS)
def assert_all_agent_status(
    context: Context, status: AgentStatus, models: list[str], timeout: float | None = None
) -> None:
    """Assert the status for all agents.

    If no model names are provided, then the status of all agents in the current testing context
    will be validated.

    Notes:
        - If a timeout is provided, it overrides the global ``--juju-bdd-wait-timeout``
          for this step.
    """
    context.wait(
        ready=lambda ctx: assertions.model.all_agent_statuses_are(ctx, *models, expected=status),
        timeout=timeout,
    )


_WORKLOAD_STATUS_STEP = (
    r"%the workload status for (?P<type_>app|unit) '(?P<target>[^']+)'%"
    rf" is %'{WORKLOAD_STATUS_CAPTURE_GROUP}'% " + OPTIONAL_TIMEOUT_CLAUSE
)
_WORKLOAD_STATUS_CONVERTERS: dict[str, Callable[[str], object]] = {
    "timeout": lambda v: float(v) if v is not None else None
}


@given(flexible(_WORKLOAD_STATUS_STEP), converters=_WORKLOAD_STATUS_CONVERTERS)
@when(flexible(_WORKLOAD_STATUS_STEP), converters=_WORKLOAD_STATUS_CONVERTERS)
@then(flexible(_WORKLOAD_STATUS_STEP), converters=_WORKLOAD_STATUS_CONVERTERS)
def assert_workload_status(
    context: Context, type_: str, target: str, status: WorkloadStatus, timeout: float | None = None
) -> None:
    """Assert the workload status of an application or unit.

    Notes:
        - If a timeout is provided, it overrides the global ``--juju-bdd-wait-timeout``
          for this step.
    """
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
                ready=lambda ctx: assertions.unit.all_statuses_are(ctx, target, expected=status),
                timeout=timeout,
            )


_WORKLOAD_STATUS_MESSAGE_STEP = (
    r"%the workload status message for (?P<type_>app|unit) '(?P<target>[^']+)'%"
    r" is %'(?P<message>[^']*)'% " + OPTIONAL_TIMEOUT_CLAUSE
)
_WORKLOAD_STATUS_MESSAGE_CONVERTERS: dict[str, Callable[[str], object]] = {
    "timeout": lambda v: float(v) if v is not None else None
}


@given(flexible(_WORKLOAD_STATUS_MESSAGE_STEP), converters=_WORKLOAD_STATUS_MESSAGE_CONVERTERS)
@when(flexible(_WORKLOAD_STATUS_MESSAGE_STEP), converters=_WORKLOAD_STATUS_MESSAGE_CONVERTERS)
@then(flexible(_WORKLOAD_STATUS_MESSAGE_STEP), converters=_WORKLOAD_STATUS_MESSAGE_CONVERTERS)
def assert_workload_status_message(
    context: Context, type_: str, target: str, message: str, timeout: float | None = None
) -> None:
    """Assert the workload status message of an application or unit.

    Notes:
        - If a timeout is provided, it overrides the global ``--juju-bdd-wait-timeout``
          for this step.
    """
    match type_:
        case "app":
            context.wait(
                ready=lambda ctx: assertions.app.all_unit_status_messages_are(
                    ctx, target, expected=message
                ),
                timeout=timeout,
            )
        case "unit":
            context.wait(
                ready=lambda ctx: assertions.unit.all_status_messages_are(
                    ctx, target, expected=message
                ),
                timeout=timeout,
            )


_STORAGE_ATTACHED_STEP = (
    r"%'(?P<count>\d+)' instances of storage '(?P<storage>[^']+)'"
    r" are attached to unit '(?P<unit>[^']+)'% "
    + OPTIONAL_MODEL_CLAUSE
    + " "
    + OPTIONAL_TIMEOUT_CLAUSE
)
_STORAGE_ATTACHED_CONVERTERS = {
    "count": int,
    "timeout": lambda v: float(v) if v is not None else None,
}


@given(flexible(_STORAGE_ATTACHED_STEP), converters=_STORAGE_ATTACHED_CONVERTERS)
@when(flexible(_STORAGE_ATTACHED_STEP), converters=_STORAGE_ATTACHED_CONVERTERS)
@then(flexible(_STORAGE_ATTACHED_STEP), converters=_STORAGE_ATTACHED_CONVERTERS)
def assert_storage_attached(
    context: Context,
    count: int,
    storage: str,
    unit: str,
    model: str | None,
    timeout: float | None = None,
) -> None:
    """Assert that a number of storage instances are attached to a unit.

    Notes:
        - If a timeout is provided, it overrides the global ``--juju-bdd-wait-timeout``
          for this step.
    """
    context.wait(
        ready=lambda ctx: assertions.storage.instances_are_attached(
            ctx, storage, unit, count=count, model=model
        ),
        timeout=timeout,
    )


_WAIT_STEP = "I wait for '{wait}' seconds"


@given(parsers.parse(_WAIT_STEP))
@when(parsers.parse(_WAIT_STEP))
@then(parsers.parse(_WAIT_STEP))
def wait_for(wait: str) -> None:
    """Pause the current scenario for a fixed number of seconds.

    Args:
        wait:
            Number of seconds to pause the scenario for. Fractional values
            (for example ``'2.5'``) are supported.

    Raises:
        ValueError: Raised if ``wait`` is not a number or is negative.
    """
    try:
        seconds = float(wait)
    except ValueError:
        raise ValueError(
            f"Invalid wait duration: '{wait}' is not a number. Provide the "
            "number of seconds to wait for, for example '10' or '2.5'."
        ) from None

    if seconds < 0:
        raise ValueError(
            f"Invalid wait duration: '{wait}' is negative. The number of "
            "seconds to wait for must be non-negative."
        )

    time.sleep(seconds)
