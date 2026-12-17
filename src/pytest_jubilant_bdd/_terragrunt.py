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

"""Track and control Terragrunt stacks in behavior-driven development (BDD) testing context."""

__all__ = ["TerragruntStackMapping"]

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from jubilant import Juju

from ._core import cli
from ._juju import ControllerInfo, ControllerSet, attach_juju_data
from .errors import ControllerNotFoundError, TerragruntStackNotFoundError

terragrunt = partial(cli, "terragrunt")
"""Run a ``terragrunt`` CLI command."""


class TerragruntStackMapping(Mapping):
    """Track applied Terragrunt stacks in a testing context."""

    def __init__(self) -> None:
        self._data: dict[str, Path] = {}

    def apply(self, path: Path, *, name: str = "") -> None:
        """Apply a Terragrunt stack in the testing context.

        Args:
            path: Path to Terragrunt stack to apply.
            name:
                Name of the Terragrunt stack. If ``name`` is not provided,
                then the name of the Terragrunt stack's directory will be used.
        """
        if not (path / "terragrunt.stack.hcl").is_file():
            raise FileNotFoundError(
                f"Failed to apply Terragrunt stack. 'terragrunt.stack.hcl' not found in '{path}'"
            ) from None

        terragrunt("stack", "run", "apply", "--non-interactive", f"--working-dir={path}")

        if not name:
            name = path.name

        self._data[name] = path

    def destroy(self, *stacks: str) -> None:
        """Destroy Terragrunt stack(s) in the testing context.

        Args:
            stacks:
                Name of stack(s) to destroy. If no stack names are provided,
                then all stacks will be destroyed.
        """
        for stack in stacks or self.keys():
            terragrunt(
                "stack", "run", "destroy", "--non-interactive", f"--working-dir={self[stack]}"
            )

    def get_models(self, *stacks: str) -> dict[str, Juju]:
        """Get the models deployed in applied Terragrunt stack(s).

        Args:
            stacks:
                Name of stack(s) to pull models from. If no stack names are provided,
                then all models provisioned through Terrgrunt will be returned.

        Raises:
            ControllerNotFoundError: Raised if a controller UUID found in a stack's
                output is not registered with the Juju client.
        """
        outputs = [_load_stack_output(self[stack]) for stack in stacks or self.keys()]

        stack_controllers: set[_TerragruntStackControllerInfo] = set()
        stack_models: set[str] = set()
        for output in outputs:
            stack_controllers |= set(_find_controllers(output))
            stack_models |= set(_find_models(output))

        # If there are no controllers in the output, it must be assumed that the models were
        # created on the current controller.
        if not stack_controllers:
            return _models_on_current_controller(stack_models)

        result: dict[str, Juju] = {}
        for controller in stack_controllers:
            result.update(_models_on_controller(controller, stack_models))

        return result

    def __contains__(self, key: object, /) -> bool:  # noqa: D105
        # Arguments are not covariant in Python (you can't narrow their type).
        # We know that `TerragruntStackMapping` keys are only ever strings, so return `False`
        # if `key` is not a `str`. The annotation for `key` must be `object` or the
        # type checker will raise "incompatible method override" errors.
        if not isinstance(key, str):
            return False

        return key in self._data

    def __getitem__(self, stack: str, /) -> Path:  # noqa: D105
        try:
            return self._data[stack]
        except KeyError:
            raise TerragruntStackNotFoundError(
                f"Terragrunt stack '{stack}' not found. "
                f"Available Terragrunt stacks: {', '.join(stack_ for stack_ in self._data)}"
            )

    def __len__(self) -> int:  # noqa: D105
        return len(self._data)

    def __iter__(self) -> Iterator[str]:  # noqa: D105
        return iter(self._data)


@dataclass(frozen=True, slots=True)
class _TerragruntStackControllerInfo:
    """Captured controller information from Terragrunt stack output.

    Attributes:
        controller_uuid: The controller's UUID.
        juju_data_dir: The controller's ``JUJU_DATA`` directory.
    """

    controller_uuid: str
    juju_data_dir: str


def _registered_controllers(juju: Juju) -> ControllerSet:
    """Get the controllers registered in the Juju client's data directory."""
    return ControllerSet._from_dict(  # noqa: SLF001
        json.loads(juju.cli("controllers", "--format", "json", include_model=False))
    )


def _controller_name(juju: Juju, controller_uuid: str) -> str:
    """Map a controller UUID to its registered controller name.

    Args:
        juju: Juju CLI harness to query for registered controllers.
        controller_uuid: UUID of the controller to resolve.

    Returns:
        The name of the registered controller with the given UUID.

    Raises:
        ControllerNotFoundError: Raised if no registered controller has the given UUID.
    """
    registered = _registered_controllers(juju)

    # `juju show-controller` does not accept controller UUIDs as an argument, only names.
    for item in registered.controllers.values():
        if item.uuid == controller_uuid:
            return item.name

    raise ControllerNotFoundError(
        f"Controller with UUID '{controller_uuid}' not found. "
        f"Available controllers: {', '.join(registered.controllers)}"
    )


def _models_on_current_controller(models: set[str]) -> dict[str, Juju]:
    """Build Juju harnesses for models assumed to live on the current controller.

    Args:
        models: Names of the models to build harnesses for.
    """
    juju = Juju()
    current_controller = _registered_controllers(juju).current_controller

    result: dict[str, Juju] = {}
    for model in models:
        model_info = juju.show_model(model)
        result[model_info.name] = Juju(model=f"{current_controller}:{model_info.name}")

    return result


def _models_on_controller(
    controller: _TerragruntStackControllerInfo, stack_models: set[str]
) -> dict[str, Juju]:
    """Build Juju harnesses for the models hosted on a stack-provisioned controller.

    Args:
        controller: Controller information captured from a Terragrunt stack's output.
        stack_models: UUIDs of the models provisioned by the queried stack(s).

    Raises:
        ControllerNotFoundError:
            Raised if the controller's UUID is not registered with the Juju client pointed
            at the controller's data directory.
    """
    juju = attach_juju_data(Juju(), controller.juju_data_dir)
    controller_name = _controller_name(juju, controller.controller_uuid)
    result = json.loads(
        juju.cli("show-controller", "--format", "json", controller_name, include_model=False)
    )
    controller_info = ControllerInfo._from_dict(  # noqa: SLF001
        {**result[controller_name], "name": controller_name}
    )

    return {
        name: attach_juju_data(
            Juju(model=f"{controller_info.name}:{name}"), controller.juju_data_dir
        )
        for name, info in controller_info.models.items()
        if info.model_uuid in stack_models
    }


def _find_controllers(data: Any) -> Iterator[_TerragruntStackControllerInfo]:
    """Find all controllers in the Terragrunt stack output.

    Args:
        data: Object to search for controller data.
    """
    if isinstance(data, dict):
        if all(k in data for k in ("controller_uuid", "juju_data_dir")):
            yield _TerragruntStackControllerInfo(
                controller_uuid=data["controller_uuid"], juju_data_dir=data["juju_data_dir"]
            )
        else:
            for value in data.values():
                if isinstance(value, (dict, list)):
                    yield from _find_controllers(value)

    elif isinstance(data, list):
        for item in data:
            if isinstance(item, (dict, list)):
                yield from _find_controllers(item)


def _find_models(data: Any) -> Iterator[str]:
    """Find all models in the Terragrunt stack output.

    Args:
        data: Object to search for model data.
    """
    if isinstance(data, dict):
        for k, v in data.items():
            if k == "model_uuid":
                yield v
            elif isinstance(v, (dict, list)):
                yield from _find_models(v)

    elif isinstance(data, list):
        for item in data:
            if isinstance(item, (dict, list)):
                yield from _find_models(item)


def _load_stack_output(stack: Path) -> dict[str, Any]:
    """Load Terragrunt stack output as a Python object."""
    result = terragrunt("stack", "output", "-json", f"--working-dir={stack}", stream=False)
    return json.loads(result.stdout)
