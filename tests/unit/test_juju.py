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

"""Unit tests for the Juju model tracking and controller parsing in ``_juju.py``."""

import json
from unittest.mock import MagicMock

import pytest
from helpers import make_controller_info_json, make_controllers_json
from jubilant import Juju
from pytest_mock import MockerFixture

# ruff: disable[SLF001]
from pytest_jubilant_bdd._juju import (
    ControllerAccountDetails,
    ControllerDetails,
    ControllerInfo,
    ControllerItem,
    ControllerMachineDetails,
    ControllerMachines,
    ControllerModelDetails,
    ControllerSet,
    ModelMapping,
)
from pytest_jubilant_bdd.errors import ExternallyManagedModelError

# ruff: enable[SLF001]


class TestModelMapping:
    """Test the ``ModelMapping`` class."""

    def test_len(self, mock_subprocess_run: MagicMock) -> None:
        """Test that ``len()`` returns the number of tracked models."""
        mapping = ModelMapping()
        assert len(mapping) == 0

        mapping.add("m1")
        mapping.add("m2")

        assert len(mapping) == 2

    @pytest.mark.parametrize(
        "key",
        [
            pytest.param(1, id="int"),
            pytest.param(None, id="none"),
            pytest.param(("m1",), id="tuple"),
            pytest.param(3.14, id="float"),
        ],
    )
    def test_contains_non_string_key(self, key: object) -> None:
        """Test that ``__contains__`` returns ``False`` for a non-string key."""
        assert key not in ModelMapping()

    @pytest.mark.parametrize(
        ("models_to_destroy", "kwargs"),
        [
            pytest.param(("m1",), {}, id="explicit-names"),
            pytest.param((), {}, id="all-models"),
            pytest.param(
                ("m1", "m2"),
                {"force": True, "destroy_storage": True},
                id="with-kwargs",
            ),
        ],
    )
    def test_destroy(
        self,
        mocker: MockerFixture,
        mock_subprocess_run: MagicMock,
        models_to_destroy: tuple[str, ...],
        kwargs: dict[str, bool],
    ) -> None:
        """Test that ``destroy`` calls ``Juju.destroy_model`` for each requested model."""
        mock_destroy_model = mocker.patch.object(Juju, "destroy_model")
        mapping = ModelMapping()
        mapping.add("m1")
        mapping.add("m2")

        mapping.destroy(*models_to_destroy, **kwargs)

        expected_models = list(models_to_destroy) or ["m1", "m2"]
        actual_models = [call.args[0] for call in mock_destroy_model.call_args_list]
        assert actual_models == expected_models
        for call in mock_destroy_model.call_args_list:
            assert call.kwargs == kwargs

    def test_destroy_skips_external_models(
        self, mocker: MockerFixture, mock_subprocess_run: MagicMock
    ) -> None:
        """Test that ``destroy`` skips externally-provisioned models when destroying all."""
        mock_destroy_model = mocker.patch.object(Juju, "destroy_model")
        mapping = ModelMapping()
        mapping.add("m1")
        mapping.add_external("ext-1", Juju())
        mapping.add_external("ext-2", Juju())

        mapping.destroy()

        actual_models = [call.args[0] for call in mock_destroy_model.call_args_list]
        assert actual_models == ["m1"]

    def test_destroy_external_model_raises(
        self, mocker: MockerFixture, mock_subprocess_run: MagicMock
    ) -> None:
        """Test that ``destroy`` raises an error if an external model is named explicitly."""
        mapping = ModelMapping()
        mapping.add("m1")
        mapping.add_external("ext-1", Juju())

        with pytest.raises(
            ExternallyManagedModelError, match="Cannot destroy externally managed models: ext-1"
        ):
            mapping.destroy("ext-1")


class TestControllerInfo:
    """Test the ``ControllerInfo`` dataclass."""

    def test_from_dict_full_payload(self) -> None:
        """Test that ``_from_dict`` parses a fully-populated, name-merged payload."""
        output = json.loads(make_controller_info_json("test-controller"))
        name, payload = next(iter(output.items()))
        info = ControllerInfo._from_dict({"name": name, **payload})  # noqa: SLF001

        assert info == ControllerInfo(
            name="test-controller",
            details=ControllerDetails(
                uuid="82fa1bd2-e1a6-4aeb-87c3-5aaed212d4ff",
                api_endpoints=["10.0.0.1:17070", "[fc00::1]:17070"],
                cloud="lxd",
                ca_cert="-----BEGIN CERTIFICATE-----\nMIIB...\n-----END CERTIFICATE-----\n",
                region="localhost",
                agent_version="3.6.10",
                agent_git_commit="abc123def",
                controller_model_version="3.6.10",
                mongo_version="6.0.17",
                identity_url="https://identity.example.com",
                ca_fingerprint="SHA256:AbCdEf",
            ),
            controller_machines={
                "0": ControllerMachineDetails(
                    id="0", instance_id="juju-82fa1b-0", ha_status="ha-enabled", ha_primary=True
                ),
            },
            controller_nodes={"0": ControllerMachineDetails(id="0", instance_id="juju-82fa1b-0")},
            models={
                "controller": ControllerModelDetails(
                    model_uuid="910dff48-2bc2-4007-858b-e382d2fcdc0f",
                    machine_count=1,
                    core_count=2,
                ),
                "admin/test": ControllerModelDetails(
                    model_uuid="910dff48-2bc2-4007-858b-e382d2fcdc1f",
                    machine_count=3,
                    core_count=6,
                    unit_count=5,
                ),
            },
            current_model="admin/test",
            account=ControllerAccountDetails(user="admin@local", access="superuser"),
            errors=["model status incomplete"],
        )

    def test_from_dict_minimal_payload(self) -> None:
        """Test that ``_from_dict`` applies defaults for keys Juju omits."""
        output = json.loads(make_controller_info_json("test-controller", minimal=True))
        name, payload = next(iter(output.items()))
        info = ControllerInfo._from_dict({"name": name, **payload})  # noqa: SLF001

        assert info == ControllerInfo(
            name="test-controller",
            details=ControllerDetails(
                uuid="82fa1bd2-e1a6-4aeb-87c3-5aaed212d4ff",
                api_endpoints=["10.0.0.1:17070"],
                cloud="lxd",
                ca_cert="-----BEGIN CERTIFICATE-----\nMIIB...\n-----END CERTIFICATE-----\n",
            ),
        )
        # Explicitly assert the Juju 3.x-only and optional fields collapsed to defaults.
        assert info.details.mongo_version == ""
        assert info.controller_machines == {}
        assert info.controller_nodes == {}
        assert info.models == {}
        assert info.current_model == ""
        assert info.account is None
        assert info.errors == []

    def test_load_from_cli_output(self, mock_subprocess_run: MagicMock) -> None:
        """Test the documented load path: ``juju.cli`` output loads into ``ControllerInfo``.

        Notes:
            The controller name exists only as the outer JSON key, so the caller
            merges it into the payload before calling ``_from_dict``. This is the
            same pattern jubilant's ``Juju.show_secret`` uses to pass the secret
            URI into ``Secret._from_dict``.
        """
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_controller_info_json("test-controller"), stderr=""
        )
        juju = Juju(model="test-model")

        stdout = juju.cli(
            "show-controller", "--format=json", "test-controller", include_model=False
        )
        output = json.loads(stdout)
        name, payload = next(iter(output.items()))
        info = ControllerInfo._from_dict({"name": name, **payload})  # noqa: SLF001

        assert info.name == "test-controller"
        assert info.details.cloud == "lxd"
        # `include_model=False` must keep `--model` out of the command, because
        # `show-controller` resolves controllers, not models.
        assert mock_subprocess_run.call_args.args[0] == [
            "juju",
            "show-controller",
            "--format=json",
            "test-controller",
        ]


class TestControllerSet:
    """Test the ``ControllerSet``/``ControllerItem``/``ControllerMachines`` dataclasses."""

    def test_from_dict_full_payload(self) -> None:
        """Test that ``_from_dict`` parses a fully-populated controllers payload."""
        controller_set = ControllerSet._from_dict(  # noqa: SLF001
            json.loads(make_controllers_json())
        )

        assert controller_set == ControllerSet(
            controllers={
                "test-controller": ControllerItem(
                    name="test-controller",
                    uuid="82fa1bd2-e1a6-4aeb-87c3-5aaed212d4ff",
                    api_endpoints=["10.0.0.1:17070", "[fc00::1]:17070"],
                    ca_cert="-----BEGIN CERTIFICATE-----\nMIIB...\n-----END CERTIFICATE-----\n",
                    cloud="lxd",
                    current_model="admin/test",
                    user="admin",
                    access="superuser",
                    recent_server="10.0.0.1:17070",
                    region="localhost",
                    agent_version="3.6.10",
                    model_count=2,
                    machine_count=3,
                    controller_machines=ControllerMachines(active=1, total=1),
                    node_count=3,
                    controller_nodes=ControllerMachines(active=2, total=3),
                ),
            },
            current_controller="test-controller",
        )

    def test_from_dict_minimal_payload(self) -> None:
        """Test that ``_from_dict`` applies defaults for keys Juju omits."""
        controller_set = ControllerSet._from_dict(  # noqa: SLF001
            json.loads(make_controllers_json(minimal=True))
        )

        assert controller_set == ControllerSet(
            controllers={
                "test-controller": ControllerItem(
                    name="test-controller",
                    uuid="82fa1bd2-e1a6-4aeb-87c3-5aaed212d4ff",
                    api_endpoints=["10.0.0.1:17070"],
                    ca_cert="-----BEGIN CERTIFICATE-----\nMIIB...\n-----END CERTIFICATE-----\n",
                    cloud="lxd",
                ),
            },
            current_controller="test-controller",
        )
        # Explicitly assert the optional and cache-derived fields collapsed to defaults.
        item = controller_set.controllers["test-controller"]
        assert item.current_model == ""
        assert item.agent_version == ""
        assert item.model_count == 0
        assert item.machine_count == 0
        assert item.controller_machines is None
        assert item.node_count == 0
        assert item.controller_nodes is None

    def test_from_dict_empty_store(self) -> None:
        """Test that ``_from_dict`` parses the empty-store payload (``controllers: null``).

        Notes:
            With no registered controllers, the JSON formatter succeeds while
            only the tabular formatter errors ("No controllers registered"),
            so this is a reachable production output.
        """
        controller_set = ControllerSet._from_dict(  # noqa: SLF001
            json.loads(make_controllers_json(empty=True))
        )

        assert controller_set == ControllerSet(controllers={}, current_controller="")

    def test_load_from_cli_output(self, mock_subprocess_run: MagicMock) -> None:
        """Test the documented load path: ``juju.cli`` output loads into ``ControllerSet``.

        Notes:
            ``juju controllers`` rejects ``--model`` ("option provided but not
            defined"), so ``include_model=False`` is mandatory to keep
            ``Juju.cli`` from inserting it when ``self.model`` is set.
        """
        mock_subprocess_run.return_value = MagicMock(stdout=make_controllers_json(), stderr="")
        juju = Juju(model="test-model")

        stdout = juju.cli("controllers", "--format", "json", include_model=False)
        controller_set = ControllerSet._from_dict(json.loads(stdout))  # noqa: SLF001

        assert controller_set.current_controller == "test-controller"
        # `include_model=False` must keep `--model` out of the command, because
        # `juju controllers` rejects the flag outright.
        assert mock_subprocess_run.call_args.args[0] == [
            "juju",
            "controllers",
            "--format",
            "json",
        ]
