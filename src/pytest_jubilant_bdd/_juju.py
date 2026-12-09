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

"""Track and control Juju primatives in behavior-driven development (BDD) testing contexts."""

from __future__ import annotations

__all__ = ["ControllerInfo", "ControllerSet", "ModelMapping", "attach_juju_data"]

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jubilant import Juju

from ._core import patch_env
from .errors import ExternallyManagedModelError, ModelNotFoundError


class ModelMapping(Mapping[str, Juju]):
    """Track models in a testing context."""

    def __init__(self) -> None:
        self._data: dict[str, Juju] = {}
        self._external: set[str] = set()

    def add(self, model: str) -> None:
        """Add a new model to the testing context.

        Args:
            model: Name of the new model.
        """
        juju = Juju()

        juju.add_model(model)

        self._data[model] = juju

    def add_external(self, model: str, harness: Juju) -> None:
        """Add an externally-provisioned model to the testing context.

        Args:
            model: Name of the externally provisioned model.
            harness: The :class:`Juju` object for interfacing with the external model.

        Warnings:
            - Externally managed models cannot be destroyed directly by ``pytest-jubilant-bdd``.
              They can only be destroyed by the external infrastructure they are managed by.
        """
        self._data[model] = harness
        self._external.add(model)

    def destroy(self, *models: str, **kwargs: Any) -> None:
        """Destroy model(s) in the testing context.

        Args:
            models:
                Names of model(s) to destroy. If no model names are provided,
                then all models will be destroyed.
            kwargs: Keyword arguments to pass to the :meth:`Juju.destroy_model` method.

        Keyword Args:
            destroy_storage: If ``True``, destroy all storage instances in the model(s).
            force: If ``True``, force model destruction and ignore errors.

        Raises:
            ExternallyManagedModelError:
                Raised if any models targetted for destruction are managed externally
                instead of by ``pytest-jubilant-bdd``. For example, this error will be
                raised if this method attempts to destroy a model provisioned by Terragrunt.
        """
        if not models:
            models = tuple(model for model in self.keys() if model not in self._external)

        if external_models := self._external & set(models):
            raise ExternallyManagedModelError(
                f"Cannot destroy externally managed models: {', '.join(external_models)}"
            )

        for model in models:
            self[model].destroy_model(model, **kwargs)

    def __contains__(self, key: object) -> bool:  # noqa D105
        # Arguments are not covariant in Python (you can't narrow their type).
        # We know that `ModelMapping` keys are only ever strings, so return `False`
        # if `key` is not a `str`. The annotation for `key` must be `object` or the
        # type checker will raise "incompatible method override" errors.
        if not isinstance(key, str):
            return False

        return key in self._data

    def __getitem__(self, model: str, /) -> Juju:  # noqa D105
        try:
            return self._data[model]
        except KeyError:
            raise ModelNotFoundError(
                f"Model '{model}' not found. "
                f"Available models: {', '.join(model_ for model_ in self._data)}"
            )

    def __len__(self) -> int:  # noqa D105
        return len(self._data)

    def __iter__(self) -> Iterator[str]:  # noqa D105
        return iter(self._data)


@dataclass(frozen=True)
class ControllerAccountDetails:
    """Account details for the user logged in to the controller.

    Attributes:
        user: Username of the logged-in account.
        access: Access level the user has on the controller.
        password:
            Password for the account. Only present when ``juju show-controller`` is
            invoked with ``--show-password``).
    """

    user: str
    access: str = ""
    password: str = ""

    @classmethod
    def _from_dict(cls, d: dict[str, Any]) -> ControllerAccountDetails:
        return cls(
            user=d["user"],
            access=d.get("access") or "",
            password=d.get("password") or "",
        )


@dataclass(frozen=True)
class ControllerMachineDetails:
    """A machine or K8s node forming part of the controller cluster.

    Attributes:
        id: Machine or node ID.
        instance_id: Cloud instance ID of the machine or node.
        ha_status: HA status of the machine (Juju 3.x only; always ``""`` on Juju 4.x).
        ha_primary:
            Whether the machine is the primary controller machine in HA
            (Juju 3.x only; always ``False`` on Juju 4.x).
    """

    id: str = ""
    instance_id: str = ""
    ha_status: str = ""
    ha_primary: bool = False

    @classmethod
    def _from_dict(cls, d: dict[str, Any]) -> ControllerMachineDetails:
        return cls(
            id=d.get("id") or "",
            instance_id=d.get("instance-id") or "",
            ha_status=d.get("ha-status") or "",
            ha_primary=d.get("ha-primary", False),
        )


@dataclass(frozen=True)
class ControllerModelDetails:
    """Details of a model hosted on the controller.

    Attributes:
        model_uuid: UUID of the model.
        machine_count: Number of machines in the model.
        core_count: Number of cores across the machines in the model.
        unit_count: Number of units in the model.
    """

    model_uuid: str
    machine_count: int = 0
    core_count: int = 0
    unit_count: int = 0

    @classmethod
    def _from_dict(cls, d: dict[str, Any]) -> ControllerModelDetails:
        return cls(
            model_uuid=d["uuid"],
            machine_count=d.get("machine-count") or 0,
            core_count=d.get("core-count") or 0,
            unit_count=d.get("unit-count") or 0,
        )


@dataclass(frozen=True)
class ControllerDetails:
    """Core details of the controller (the ``details`` section of the CLI output).

    Attributes:
        uuid: UUID of the controller.
        api_endpoints: API endpoints running in the controller.
        cloud: Name of the cloud the controller runs in.
        ca_cert: Security certificate for the controller.
        region: Name of the cloud region the controller runs in.
        agent_version: Version of the agent running on the controller.
        agent_git_commit: Git commit hash used to build the controller binary.
        controller_model_version: Version in the controller model config state.
        mongo_version: Version of the Mongo server (Juju 3.x only; ``""`` on Juju 4.x).
        identity_url: Address of an external identity provider, if configured.
        ca_fingerprint: SHA-256 fingerprint of the CA cert.
    """

    uuid: str
    api_endpoints: list[str]
    cloud: str
    ca_cert: str
    region: str = ""
    agent_version: str = ""
    agent_git_commit: str = ""
    controller_model_version: str = ""
    mongo_version: str = ""
    identity_url: str = ""
    ca_fingerprint: str = ""

    @classmethod
    def _from_dict(cls, d: dict[str, Any]) -> ControllerDetails:
        return cls(
            uuid=d["uuid"],
            api_endpoints=list(d["api-endpoints"]),
            cloud=d["cloud"],
            ca_cert=d["ca-cert"],
            region=d.get("region") or "",
            agent_version=d.get("agent-version") or "",
            agent_git_commit=d.get("agent-git-commit") or "",
            controller_model_version=d.get("controller-model-version") or "",
            mongo_version=d.get("mongo-version") or "",
            identity_url=d.get("identity-url") or "",
            ca_fingerprint=d.get("ca-fingerprint") or "",
        )


@dataclass(frozen=True)
class ControllerInfo:
    """Parsed version of the object returned by ``juju show-controller --format json``.

    Attributes:
        name: Name of the controller.
        details: Core details of the controller.
        controller_machines: Machines forming the controller cluster (IAAS controllers).
        controller_nodes: K8s nodes forming the controller cluster (CAAS controllers).
        models: Models hosted on the controller, keyed by model name.
        current_model: Name of the current model for this controller.
        account: Account details for the user logged in to this controller.
        errors: Errors encountered while collecting the controller details.
    """

    name: str
    details: ControllerDetails
    controller_machines: dict[str, ControllerMachineDetails] = field(default_factory=dict)
    controller_nodes: dict[str, ControllerMachineDetails] = field(default_factory=dict)
    models: dict[str, ControllerModelDetails] = field(default_factory=dict)
    current_model: str = ""
    account: ControllerAccountDetails | None = None
    errors: list[str] = field(default_factory=list)

    @classmethod
    def _from_dict(cls, d: dict[str, Any]) -> ControllerInfo:
        """Create from the ``show-controller`` payload for a single controller.

        Warnings:
            - The ``name`` key is not part of the raw ``juju show-controller`` output.
              The controller name exists only as the outer JSON key, so callers must merge it
              into the value of ``d`` before calling this method.
        """
        account = None
        if "account" in d:
            account = ControllerAccountDetails._from_dict(d["account"])  # noqa: SLF001

        return cls(
            name=d["name"],
            details=ControllerDetails._from_dict(d["details"]),  # noqa: SLF001
            controller_machines={
                k: ControllerMachineDetails._from_dict(v)  # noqa: SLF001
                for k, v in d.get("controller-machines", {}).items()
            },
            controller_nodes={
                k: ControllerMachineDetails._from_dict(v)  # noqa: SLF001
                for k, v in d.get("controller-nodes", {}).items()
            },
            models={
                k: ControllerModelDetails._from_dict(v)  # noqa: SLF001
                for k, v in d.get("models", {}).items()
            },
            current_model=d.get("current-model") or "",
            account=account,
            errors=list(d.get("errors", [])),
        )


@dataclass(frozen=True)
class ControllerMachines:
    """Active/total count breakdown of the machines or K8s nodes in a controller cluster.

    Attributes:
        active: Number of active controller machines (or nodes).
        total: Total number of controller machines (or nodes).
    """

    active: int
    total: int

    @classmethod
    def _from_dict(cls, d: dict[str, Any]) -> ControllerMachines:
        # The Go struct for this object carries only yaml tags (no json tags),
        # so Go's encoding/json emits the capitalized field names.
        return cls(
            active=d["Active"],
            total=d["Total"],
        )


@dataclass(frozen=True)
class ControllerItem:
    """One controller entry from ``juju controllers --format json``.

    Attributes:
        name: Name of the controller.
        uuid: UUID of the controller.
        api_endpoints: API endpoints running in the controller.
        ca_cert: Security certificate for the controller.
        cloud: Name of the cloud the controller runs in.
        current_model: Name of the current model for this controller.
        user: Username logged in to this controller.
        access: Access level the user has on this controller.
        recent_server: Most recently connected-to API endpoint.
        region: Name of the cloud region the controller runs in.
        agent_version: Version of the agent running on the controller.
        model_count: Number of models in the client store for this controller.
        machine_count: Number of machines in the controller (IAAS controllers).
        controller_machines: Active/total machine breakdown (IAAS controllers).
        node_count: Number of K8s nodes in the controller (CAAS controllers).
        controller_nodes: Active/total node breakdown (CAAS controllers).
    """

    name: str
    uuid: str
    api_endpoints: list[str]
    ca_cert: str
    cloud: str
    current_model: str = ""
    user: str = ""
    access: str = ""
    recent_server: str = ""
    region: str = ""
    agent_version: str = ""
    model_count: int = 0
    machine_count: int = 0
    controller_machines: ControllerMachines | None = None
    node_count: int = 0
    controller_nodes: ControllerMachines | None = None

    @classmethod
    def _from_dict(cls, d: dict[str, Any]) -> ControllerItem:
        """Create from one ``controllers`` entry payload.

        Warnings:
            - The ``name`` key is not part of the raw ``juju controllers`` output.
              The controller name exists only as the ``controllers`` map key, so
              callers must merge it into the value of ``d`` before calling this
              method.
        """
        controller_machines = None
        if "controller-machines" in d:
            controller_machines = ControllerMachines._from_dict(  # noqa: SLF001
                d["controller-machines"]
            )

        controller_nodes = None
        if "controller-nodes" in d:
            controller_nodes = ControllerMachines._from_dict(  # noqa: SLF001
                d["controller-nodes"]
            )

        return cls(
            name=d["name"],
            uuid=d["uuid"],
            api_endpoints=list(d["api-endpoints"]),
            ca_cert=d["ca-cert"],
            cloud=d["cloud"],
            current_model=d.get("current-model") or "",
            user=d.get("user") or "",
            access=d.get("access") or "",
            recent_server=d.get("recent-server") or "",
            region=d.get("region") or "",
            agent_version=d.get("agent-version") or "",
            model_count=d.get("model-count") or 0,
            machine_count=d.get("machine-count") or 0,
            controller_machines=controller_machines,
            node_count=d.get("node-count") or 0,
            controller_nodes=controller_nodes,
        )


@dataclass(frozen=True)
class ControllerSet:
    """Parsed version of the object returned by ``juju controllers --format json``.

    Attributes:
        controllers:
            All controllers known to the client's Juju data directory, keyed by
            controller name.
        current_controller: Name of the current controller (``""`` if none selected).
    """

    controllers: dict[str, ControllerItem] = field(default_factory=dict)
    current_controller: str = ""

    @classmethod
    def _from_dict(cls, d: dict[str, Any]) -> ControllerSet:
        """Create from the full parsed ``juju controllers`` output.

        Warnings:
            - The ``controllers`` key is ``null`` in the raw output when no
              controllers are registered, which is parsed as an empty mapping.
        """
        controllers = {}
        for name, item in (d.get("controllers") or {}).items():
            controllers[name] = ControllerItem._from_dict({"name": name, **item})  # noqa: SLF001

        return cls(
            controllers=controllers,
            current_controller=d.get("current-controller") or "",
        )


def attach_juju_data(juju: Juju, data_dir: str | Path) -> Juju:
    """Attach ``JUJU_DATA`` to :class:`Juju` CLI harness object by patching ``_cli``.

    Args:
        juju: Juju CLI harness to attach ``JUJU_DATA`` value to.
        data_dir: Filesystem path to the Juju data directory.
    """
    original = getattr(juju, "_cli")

    def wrapped_cli(*args, **kwargs):
        with patch_env({"JUJU_DATA": data_dir}):
            return original(*args, **kwargs)

    setattr(juju, "_cli", wrapped_cli)
    return juju
