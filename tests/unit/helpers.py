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

"""Helper functions used in the ``pytest-jubilant-bdd`` unit tests."""

import json
from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock

# ---
# Mocked `juju status --format json` output for unit tests.
# ---

# JSON template for a single application with a relation to another app.
_STATUS_APP_TEMPLATE = {
    "application-status": {"current": "active"},
    "base": {"channel": "24.04", "name": "ubuntu"},
    "charm": "slurmctld",
    "charm-channel": "latest/stable",
    "charm-name": "slurmctld",
    "charm-origin": "charmhub",
    "charm-rev": 1,
    "exposed": False,
    "units": {
        "slurmctld/0": {
            "juju-status": {"current": "idle"},
            "workload-status": {"current": "active"},
        }
    },
}

# JSON template for the model section of `juju status` output.
_STATUS_MODEL_TEMPLATE = {
    "name": "test-xyz123",
    "type": "iaas",
    "controller": "test-controller",
    "cloud": "localhost",
    "version": "3.6.0",
    "model-status": {"current": "available"},
}


def make_status_json(
    apps: dict[str, dict] | None = None,
    *,
    model_name: str = "test-xyz123",
) -> str:
    """Build a mocked ``juju status --format json`` payload.

    Args:
        apps: Mapping of app name to its status dict. If ``None``, an empty
            applications dict is used.
        model_name: Name of the model in the status payload.
    """
    model = dict(_STATUS_MODEL_TEMPLATE)
    model["name"] = model_name
    return json.dumps(
        {
            "applications": apps or {},
            "machines": {},
            "model": model,
        }
    )


def make_app_with_relation(
    app_name: str = "slurmctld",
    related_app: str = "slurmd",
    interface: str = "slurmd",
) -> dict:
    """Build a status dict for an app that has a relation to another app.

    Args:
        app_name: Name of the application.
        related_app: Name of the related application.
        interface: Name of the relation interface.
    """
    app = json.loads(json.dumps(_STATUS_APP_TEMPLATE))  # deep copy
    app["charm"] = app_name
    app["charm-name"] = app_name
    app["units"] = {
        f"{app_name}/0": {
            "juju-status": {"current": "idle"},
            "workload-status": {"current": "active"},
        }
    }
    app["relations"] = {
        f"{app_name}:server": [
            {
                "related-application": related_app,
                "interface": interface,
            }
        ]
    }
    return app


def make_app_without_relation(app_name: str = "slurmctld") -> dict:
    """Build a status dict for an app with no relations.

    Args:
        app_name: Name of the application.
    """
    app = json.loads(json.dumps(_STATUS_APP_TEMPLATE))  # deep copy
    app["charm"] = app_name
    app["charm-name"] = app_name
    app["units"] = {
        f"{app_name}/0": {
            "juju-status": {"current": "idle"},
            "workload-status": {"current": "active"},
        }
    }
    app["relations"] = {}
    return app


# ---
# Mocked `juju run` / `juju exec` JSON output for unit tests.
# ---

# JSON template for a single `Task` object returned by `juju run` or
# `juju exec`. The outer dict is keyed by the unit or machine name.
_TASK_TEMPLATE = {
    "id": "1",
    "status": "completed",
    "results": {},
}


def make_task_json(
    target: str = "slurmctld/0",
    *,
    task_id: str = "1",
    status: str = "completed",
    return_code: int = 0,
    results: dict | None = None,
) -> str:
    """Build a mocked ``juju run`` / ``juju exec`` JSON payload.

    Args:
        target: Name of the unit or machine that the task ran on. This is
            used as the outer dict key.
        task_id: Task ID string.
        status: Task status (e.g., ``"completed"``, ``"failed"``).
        return_code: Return code from the action/exec command.
        results: Results dict from the action. Defaults to an empty dict.
    """
    task = dict(_TASK_TEMPLATE)
    task["id"] = task_id
    task["status"] = status
    task["results"] = {"return-code": return_code, **(results if results is not None else {})}
    return json.dumps({target: task})


# ---
# Mocked `juju storage --format json` output for unit tests.
# ---


def make_storage_instance(
    unit: str = "lustre-server/1",
    *,
    status: str = "attached",
    location: str = "/srv/ost/0",
) -> dict:
    """Build a storage instance dictionary for a ``juju storage`` JSON payload.

    Args:
        unit: Name of the unit the storage instance is attached to.
        status: Status of the storage instance (e.g. ``"attached"``, ``"pending"``).
        location: Mount location of the storage instance.
    """
    return {
        "kind": "filesystem",
        "life": "alive",
        "status": {"current": status, "since": "2026-01-01 00:00:00"},
        "persistent": True,
        "attachments": {
            "units": {
                unit: {
                    "machine": "1",
                    "location": location,
                    "life": "alive",
                }
            }
        },
    }


def make_storage_json(instances: dict[str, dict] | None = None) -> str:
    """Build a mocked ``juju storage --format json`` payload.

    Args:
        instances: Mapping of storage ID to storage instance dict. If ``None``,
            a default payload of three ``ost`` instances attached to
            ``lustre-server/1`` is used.
    """
    if instances is None:
        instances = {f"ost/{i}": make_storage_instance(location=f"/srv/ost/{i}") for i in range(3)}
    return json.dumps({"storage": instances})


# ---
# Mocked `juju show-controller --format json` output for unit tests.
# ---

_FULL_SHOW_CONTROLLER_TEMPLATE = {
    "details": {
        "uuid": "82fa1bd2-e1a6-4aeb-87c3-5aaed212d4ff",
        "api-endpoints": ["10.0.0.1:17070", "[fc00::1]:17070"],
        "cloud": "lxd",
        "region": "localhost",
        "agent-version": "3.6.10",
        "agent-git-commit": "abc123def",
        "controller-model-version": "3.6.10",
        "mongo-version": "6.0.17",
        "identity-url": "https://identity.example.com",
        "ca-fingerprint": "SHA256:AbCdEf",
        "ca-cert": "-----BEGIN CERTIFICATE-----\nMIIB...\n-----END CERTIFICATE-----\n",
    },
    "controller-machines": {
        "0": {
            "id": "0",
            "instance-id": "juju-82fa1b-0",
            "ha-status": "ha-enabled",
            "ha-primary": True,
        },
    },
    "controller-nodes": {
        "0": {"id": "0", "instance-id": "juju-82fa1b-0"},
    },
    "models": {
        "controller": {
            "uuid": "910dff48-2bc2-4007-858b-e382d2fcdc0f",
            "machine-count": 1,
            "core-count": 2,
        },
        "admin/test": {
            "uuid": "910dff48-2bc2-4007-858b-e382d2fcdc1f",
            "machine-count": 3,
            "core-count": 6,
            "unit-count": 5,
        },
    },
    "current-model": "admin/test",
    "account": {"user": "admin@local", "access": "superuser"},
    "errors": ["model status incomplete"],
}

# Entry containing only the keys Juju always emits. Realistic for a
# non-superuser account, which gets no models or controller machines.
_MINIMAL_SHOW_CONTROLLER_TEMPLATE = {
    "details": {
        "uuid": "82fa1bd2-e1a6-4aeb-87c3-5aaed212d4ff",
        "api-endpoints": ["10.0.0.1:17070"],
        "cloud": "lxd",
        "ca-cert": "-----BEGIN CERTIFICATE-----\nMIIB...\n-----END CERTIFICATE-----\n",
    },
}


def make_controller_info_json(
    controller: str = "test-controller",
    *,
    minimal: bool = False,
    uuid: str = "82fa1bd2-e1a6-4aeb-87c3-5aaed212d4ff",
    models: dict[str, str] | None = None,
) -> str:
    """Build a mocked ``juju show-controller --format json`` payload.

    Args:
        controller: Name of the controller, used as the outer dict key.
        minimal:
            If ``True``, the returned controller info will contain only the
            keys Juju always emits. Defaults to ``False``.
        uuid: UUID of the controller, overriding the template's value.
        models: Mapping of model name to model UUID, overriding the
            template's ``models`` section. Each model entry carries only the
            ``uuid`` key; ``ControllerModelDetails`` defaults the rest.
    """
    template = _MINIMAL_SHOW_CONTROLLER_TEMPLATE if minimal else _FULL_SHOW_CONTROLLER_TEMPLATE
    payload = json.loads(json.dumps(template))  # deep copy
    payload["details"]["uuid"] = uuid
    if models is not None:
        payload["models"] = {name: {"uuid": model_uuid} for name, model_uuid in models.items()}
    return json.dumps({controller: payload})


# ---
# Mocked `juju controllers --format json` output for unit tests.
# ---

_FULL_CONTROLLERS_TEMPLATE = {
    "current-model": "admin/test",
    "user": "admin",
    "access": "superuser",
    "recent-server": "10.0.0.1:17070",
    "uuid": "82fa1bd2-e1a6-4aeb-87c3-5aaed212d4ff",
    "api-endpoints": ["10.0.0.1:17070", "[fc00::1]:17070"],
    "ca-cert": "-----BEGIN CERTIFICATE-----\nMIIB...\n-----END CERTIFICATE-----\n",
    "cloud": "lxd",
    "region": "localhost",
    "agent-version": "3.6.10",
    "model-count": 2,
    "machine-count": 3,
    "controller-machines": {"Active": 1, "Total": 1},
    "node-count": 3,
    "controller-nodes": {"Active": 2, "Total": 3},
}

# Entry containing only the keys Juju always emits.
_MINIMAL_CONTROLLERS_TEMPLATE = {
    "uuid": "82fa1bd2-e1a6-4aeb-87c3-5aaed212d4ff",
    "api-endpoints": ["10.0.0.1:17070"],
    "ca-cert": "-----BEGIN CERTIFICATE-----\nMIIB...\n-----END CERTIFICATE-----\n",
    "cloud": "lxd",
}


def make_controllers_json(
    controller: str = "test-controller",
    *,
    minimal: bool = False,
    empty: bool = False,
    uuid: str = "82fa1bd2-e1a6-4aeb-87c3-5aaed212d4ff",
) -> str:
    """Build a mocked ``juju controllers --format json`` payload.

    Args:
        controller: Name of the controller, used as the ``controllers`` map key.
        minimal:
            If ``True``, the controller entry contains only the keys Juju
            always emits. Defaults to ``False``.
        empty: If ``True``, emit the empty-store payload (``controllers`` is
            ``null``). Defaults to ``False``.
        uuid: UUID of the controller, overriding the template's value.
    """
    if empty:
        # `juju controllers --format json` succeeds with a null map when no
        # controllers are registered; only the tabular formatter errors out.
        return json.dumps({"controllers": None, "current-controller": ""})

    template = _MINIMAL_CONTROLLERS_TEMPLATE if minimal else _FULL_CONTROLLERS_TEMPLATE
    payload = {**template, "uuid": uuid}
    return json.dumps({"controllers": {controller: payload}, "current-controller": controller})


def make_show_model_json(
    model_name: str,
    model_uuid: str,
    *,
    controller: str = "test-controller",
) -> str:
    """Build a mocked ``juju show-model --format json`` payload.

    Args:
        model_name: Name of the model, used as the outer dict key and as the
            model's ``name``/``short-name``.
        model_uuid: UUID of the model.
        controller: Name of the controller hosting the model.
    """
    return json.dumps(
        {
            model_name: {
                "name": model_name,
                "short-name": model_name,
                "model-uuid": model_uuid,
                "model-type": "iaas",
                "controller-uuid": "82fa1bd2-e1a6-4aeb-87c3-5aaed212d4ff",
                "controller-name": controller,
                "is-controller": False,
                "cloud": "lxd",
                "life": "alive",
            }
        }
    )


# ---
# Mocked `terragrunt stack output -json` output for unit tests.
# ---

_NO_CONTROLLER_MODEL_UUID = "6e41fba1-1101-4c27-8b89-2963e8942577"
_STACK_MODEL_UUID = "2fee4c16-f92c-475a-8e57-66a97058c7cb"
_STACK_CONTROLLER_UUID = "103db8a8-409c-4391-8aa6-2d96824d5459"


def make_terragrunt_stack_output(*, controller: bool) -> str:
    """Build a mocked ``terragrunt stack output -json`` payload.

    Args:
        controller:
            If ``True``, include a ``controller`` key describing a
            Juju controller provisioned by the stack.
    """
    model_uuid = _STACK_MODEL_UUID if controller else _NO_CONTROLLER_MODEL_UUID
    output: dict[str, Any] = {
        "base": {
            "application": {
                "charm": [
                    {
                        "base": "ubuntu@26.04",
                        "channel": "latest/stable",
                        "name": "ubuntu",
                        "revision": 81,
                    }
                ],
                "config": {},
                "constraints": "arch=amd64",
                "machines": ["0"],
                "model_type": "iaas",
                "model_uuid": model_uuid,
                "name": "base",
                "units": 1,
                "unit_numbers": ["0"],
            },
            "provides": {
                "juju_info": {"endpoint": "juju-info", "kind": "endpoint", "name": "base"}
            },
        },
        "model": {"model_uuid": model_uuid},
        "sssd": {
            "application": {
                "charm": [
                    {
                        "base": "ubuntu@26.04",
                        "channel": "2/stable",
                        "name": "sssd",
                        "revision": 52,
                    }
                ],
                "config": {},
                "constraints": "",
                "machines": [],
                "model_type": "iaas",
                "model_uuid": model_uuid,
                "name": "sssd",
                "units": 1,
            },
            "provides": {"ssh-config": "ssh-config"},
            "requires": {
                "juju-info": "juju-info",
                "ldap": "ldap",
                "receive-ca-cert": "receive-ca-cert",
            },
        },
        "sssd_ubuntu_integration": {
            "integration_id": f"{model_uuid}:base:juju-info:sssd:juju-info"
        },
    }
    if controller:
        output["controller"] = {
            "controller_uuid": _STACK_CONTROLLER_UUID,
            "juju_data_dir": "/tmp/terragrunt-test/juju-data",
        }
    return json.dumps(output)


# ---
# Mocked subprocess dispatch for Terragrunt tests.
# ---


def make_terragrunt_dispatch(
    stack_outputs: dict[str, str],
    *,
    controllers: str,
    show_controller: str | None = None,
    show_model: str | None = None,
) -> Callable[..., MagicMock]:
    """Build a ``subprocess.run`` side effect that routes mocked CLI calls.

    Args:
        stack_outputs:
            Mapping of Terragrunt working directory to the mocked
            ``terragrunt stack output -json`` payload for that stack.
        controllers: Mocked ``juju controllers --format json`` output.
        show_controller: Mocked ``juju show-controller --format json`` output.
        show_model: Mocked ``juju show-model --format json`` output.

    Notes:
        - ``pytest-jubilant-bdd``'s Terragrunt support interleaves ``terragrunt`` commands
          (stack apply/destroy/output) with ``juju`` commands (controllers, show-controller,
          show-model), so a single side effect must dispatch between them.

    Returns:
        A side effect suitable for ``mock_subprocess_run.side_effect``.
    """

    def side_effect(*args: Any, **kwargs: Any) -> MagicMock:
        cmd = args[0]
        if cmd[0] == "terragrunt":
            if "output" in cmd:
                working_dir = next(
                    arg for arg in cmd if arg.startswith("--working-dir=")
                ).removeprefix("--working-dir=")
                return MagicMock(stdout=stack_outputs[working_dir], stderr="", returncode=0)

            return MagicMock(stdout="", stderr="", returncode=0)
        if cmd[1] == "controllers":
            return MagicMock(stdout=controllers, stderr="", returncode=0)
        if cmd[1] == "show-controller":
            assert show_controller is not None
            return MagicMock(stdout=show_controller, stderr="", returncode=0)
        if cmd[1] == "show-model":
            assert show_model is not None
            return MagicMock(stdout=show_model, stderr="", returncode=0)

        raise AssertionError(f"Unexpected command dispatched in test: {cmd}")

    return side_effect
