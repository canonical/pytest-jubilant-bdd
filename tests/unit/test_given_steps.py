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

"""Unit tests for reusable *Given* Gherkin steps."""

import json
import os
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock

import pytest
from constants import REUSABLE_GIVEN_STEP_TESTS
from helpers import (
    make_app_without_relation,
    make_controllers_json,
    make_show_model_json,
    make_status_json,
    make_terragrunt_dispatch,
    make_terragrunt_stack_output,
)
from pyfakefs.fake_filesystem import FakeFilesystem
from pytest_bdd import scenario
from pytest_mock import MockerFixture

from pytest_jubilant_bdd import Context

# ruff: disable[SLF001]
from pytest_jubilant_bdd._main import (
    add_machine,
    add_model,
    add_storage,
    add_unit,
    app_exists,
    apply_terragrunt_stack,
    consume_offer,
    create_offer,
    deploy_local,
    disintegrate,
    integrate,
    is_app_config_set,
    is_deployed,
    is_env_var_set,
    is_integrated,
    model_exists,
    pack_charm,
    remove_app,
    remove_storage,
    remove_unit,
    reset_app_config,
    reset_model_config,
    set_app_config,
    set_model_config,
    switch_model,
    unit_exists,
)

# ruff: enable[SLF001]
from pytest_jubilant_bdd.errors import ModelNotFoundError


@pytest.fixture(scope="function")
def fake_packed_charm(fs: FakeFilesystem) -> None:
    """Create fake ``*.charm`` files for ``pack_charm`` tests.

    ``pack_charm`` uses ``Path.cwd()`` when no project directory is
    given, so the fake file must exist at the fake filesystem root. The
    optional-clause test uses ``/path/to/project`` as its project
    directory, so a second fake file is created there.
    """
    fs.create_file(
        "/my-charm_ubuntu-24.04-amd64.charm",
        contents="fake charm contents",
    )
    fs.create_file(
        "/path/to/project/my-charm_ubuntu-24.04-amd64.charm",
        contents="fake charm contents",
    )


@pytest.fixture(scope="function", autouse=True)
def _reset_context(context: Context) -> None:
    """Clear session-scoped state before each test.

    The ``context`` fixture is session-scoped, so the default model
    persists across tests. Clearing it ensures a clean slate.
    """
    context.default_model = None


@pytest.fixture(scope="function")
def mock_config_json(mock_subprocess_run: MagicMock) -> None:
    """Configure ``mock_subprocess_run`` to return a valid config JSON.

    ``is_app_config_set`` calls ``juju.config()`` (which runs
    ``juju config --format json``), so the mock must return a config
    payload for that command.
    """
    mock_subprocess_run.side_effect = _config_side_effect()


def _config_side_effect(
    config_value: bool = True,
) -> Callable[..., MagicMock]:
    """Build a ``subprocess.run`` side effect returning config JSON.

    Args:
        config_value: Value of the ``debug`` option in the ``juju config`` payload.
    """

    def _side_effect(*args: object, **kwargs: object) -> MagicMock:
        cmd = cast(list[str], args[0])
        if cmd[0:2] == ["juju", "config"]:
            return MagicMock(
                stdout=json.dumps(
                    {"settings": {"debug": {"type": "bool", "value": config_value}}}
                ),
                stderr="",
            )
        return MagicMock(stdout="", stderr="")

    return _side_effect


class TestAddModel:
    """Test the ``add_model`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Add model")
    def test_required(context: Context, mock_subprocess_run: MagicMock) -> None:
        """Test ``add_model`` with only the required clause."""
        model = "test"

        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "add-model",
            "--no-switch",
            model,
        ]
        assert model in context.models

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Add model with all optionals")
    def test_with_optionals(context: Context, mock_subprocess_run: MagicMock) -> None:
        """Test ``add_model`` with all optional clauses."""
        model = "test"

        assert model in context.models
        set_model_constraints_calls = [
            call
            for call in mock_subprocess_run.call_args_list
            if call.args[0] and call.args[0][1] == "set-model-constraints"
        ]
        assert len(set_model_constraints_calls) == 1
        assert set_model_constraints_calls[0].args[0] == [
            "juju",
            "set-model-constraints",
            "--model",
            model,
            "arch=amd64",
            "mem=4G",
        ]

    def test_cloudinit_userdata_is_set(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
        fs: FakeFilesystem,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test ``add_model`` when ``<MODEL>_MODEL_CLOUDINIT_USERDATA`` is set."""
        cloudinit_userdata = "/tmp/cloudinit-userdata.yaml"
        fs.create_file("/tmp/cloudinit-userdata.yaml", contents="ppa: slurm-wlm")
        monkeypatch.setenv("TEST_MODEL_CLOUDINIT_USERDATA", cloudinit_userdata)

        add_model(context, "test", {})

        model_config_calls = [
            call
            for call in mock_subprocess_run.call_args_list
            if call.args[0] and call.args[0][1] == "model-config"
        ]
        assert len(model_config_calls) == 1
        assert model_config_calls[0].args[0] == [
            "juju",
            "model-config",
            "--model",
            "test",
            "cloudinit-userdata=ppa: slurm-wlm",
        ]

    def test_cloudinit_userdata_is_set_but_is_not_a_file(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
        fs: FakeFilesystem,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test ``add_model`` when ``<MODEL>_MODEL_CLOUDINIT_USERDATA`` is set but not a file."""
        bad_cloudinit_userdata = "/tmp/config"
        fs.create_dir(bad_cloudinit_userdata)
        monkeypatch.setenv("TEST_MODEL_CLOUDINIT_USERDATA", bad_cloudinit_userdata)

        add_model(context, "test", {})

        assert (
            "'TEST_MODEL_CLOUDINIT_USERDATA' is set but '/tmp/config' is not a file"
            in caplog.messages
        )

    def test_cloudinit_userdata_is_set_but_is_unreable(
        self,
        context,
        mock_subprocess_run: MagicMock,
        fs: FakeFilesystem,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test ``add_model`` when ``<MODEL>_MODEL_CLOUDINIT_USERDATA`` is set but is invalid."""
        bad_cloudinit_userdata = "/tmp/cloudinit-userdata.yaml"
        fs.create_file(bad_cloudinit_userdata)
        monkeypatch.setenv("TEST_MODEL_CLOUDINIT_USERDATA", bad_cloudinit_userdata)
        mocker.patch("pathlib.Path.read_text", side_effect=PermissionError())

        add_model(context, "test", {})

        assert "failed to read '/tmp/cloudinit-userdata.yaml'" in caplog.messages


class TestAddUnit:
    """Test the ``add_unit`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Add unit")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``add_unit`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "add-unit",
            "slurmctld",
            "--num-units",
            "3",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Add unit in model")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``add_unit`` with the ``in model`` optional clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "add-unit",
            "--model",
            "test",
            "slurmctld",
            "--num-units",
            "2",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``add_unit`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            add_unit(context, 3, "slurmctld", "nonexistent")


class TestAddMachine:
    """Test the ``add_machine`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Add machine")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``add_machine`` with the singular ``a`` article form."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "add-machine",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Add machine with all optionals")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``add_machine`` with the counted form and all optional clauses."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "add-machine",
            "--model",
            "test",
            "lxd:25",
            "--base",
            "ubuntu@24.04",
            "--constraints",
            "mem=8G",
            "--constraints",
            "cores=4",
            "--disks",
            "ebs,1T,2",
            "-n",
            "2",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``add_machine`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            add_machine(context, model="nonexistent")


class TestAddStorage:
    """Test the ``add_storage`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Add storage")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``add_storage`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "add-storage",
            "lustre-server/1",
            "ost=1",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Add storage with all optionals")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``add_storage`` with all optional clauses.

        Notes:
            - The ``flexible`` parser matches optional clauses in any order,
              so a single "all optionals" scenario is sufficient.
        """
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "add-storage",
            "--model",
            "test",
            "lustre-server/1",
            "ost=loop,3,1G",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``add_storage`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            add_storage(context, "ost", "lustre-server/1", None, None, 1, "nonexistent")


class TestRemoveUnit:
    """Test the ``remove_unit`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Remove unit")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``remove_unit`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "remove-unit",
            "--no-prompt",
            "slurmctld/0",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Remove unit in model")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``remove_unit`` with all optional clauses."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "remove-unit",
            "--model",
            "test",
            "--no-prompt",
            "slurmctld/0",
            "slurmctld/1",
            "slurmctld/2",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``remove_unit`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            remove_unit(context, ["slurmctld/0"], "nonexistent")


class TestRemoveStorage:
    """Test the ``remove_storage`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Remove storage")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``remove_storage`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "remove-storage",
            "ost/0",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Remove storage in model")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``remove_storage`` with all optional clauses.

        Notes:
            - The ``flexible`` parser matches list elements with any
              conjunction style, so one multi-instance scenario is sufficient.
        """
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "remove-storage",
            "--model",
            "test",
            "ost/0",
            "ost/1",
            "ost/2",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``remove_storage`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            remove_storage(context, ["ost/0"], "nonexistent")


class TestRemoveApplication:
    """Test the ``remove_app`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Remove application")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``remove_app`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "remove-application",
            "--no-prompt",
            "slurmctld",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Remove application in model")
    def test_in_model(mock_subprocess_run: MagicMock) -> None:
        """Test ``remove_app`` with the optional model clause.

        Notes:
            - The ``flexible`` parser matches list elements with any
              conjunction style, so one multi-application scenario is
              sufficient.
        """
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "remove-application",
            "--model",
            "test",
            "--no-prompt",
            "slurmctld",
            "slurmd",
            "mysql",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Remove application forcibly")
    def test_forcibly(mock_subprocess_run: MagicMock) -> None:
        """Test ``remove_app`` with the optional ``forcibly`` clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "remove-application",
            "--no-prompt",
            "slurmd",
            "--force",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Remove application and destroy storage")
    def test_with_destroy_storage(mock_subprocess_run: MagicMock) -> None:
        """Test ``remove_app`` with the optional destroy-storage clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "remove-application",
            "--no-prompt",
            "slurmd",
            "--destroy-storage",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Remove application with all optionals")
    def test_with_all_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``remove_app`` with every optional clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "remove-application",
            "--model",
            "test",
            "--no-prompt",
            "slurmd",
            "slurmctld",
            "--destroy-storage",
            "--force",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``remove_app`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            remove_app(context, ["slurmctld"], "nonexistent")


class TestPackCharm:
    """Test the ``pack_charm`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Pack charm")
    def test_required(
        mock_subprocess_run: MagicMock,
        fake_packed_charm: None,
    ) -> None:
        """Test ``pack_charm`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "charmcraft",
            "-v",
            "pack",
        ]
        assert mock_subprocess_run.call_args[1]["cwd"] == Path("/")

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Pack charm from project directory")
    def test_with_optionals(
        mock_subprocess_run: MagicMock,
        fake_packed_charm: None,
    ) -> None:
        """Test ``pack_charm`` with all optional clauses."""
        assert mock_subprocess_run.call_args[0][0] == [
            "charmcraft",
            "-v",
            "pack",
        ]
        assert mock_subprocess_run.call_args[1]["cwd"] == Path("/path/to/project")

    def test_raises_when_charmcraft_missing(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``pack_charm`` raises when ``charmcraft`` is not on PATH."""
        mock_subprocess_run.side_effect = FileNotFoundError

        with pytest.raises(
            FileNotFoundError,
            match="'charmcraft' is not installed or not found on PATH",
        ):
            pack_charm(context, "my-charm", None)

    def test_raises_when_no_charm_file_found(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
        fs: FakeFilesystem,
    ) -> None:
        """``pack_charm`` raises when no ``*.charm`` file is produced."""
        with pytest.raises(
            FileNotFoundError,
            match="No .charm file found for 'my-charm'",
        ):
            pack_charm(context, "my-charm", "/path/to/project")

    def test_skips_when_env_var_is_set(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """``pack_charm`` skips ``charmcraft pack`` when ``<APP>_CHARM_PATH`` is set."""
        charm_path = "/tmp/prebuilt/slurmctld.charm"
        monkeypatch.setenv("SLURMCTLD_CHARM_PATH", charm_path)

        pack_charm(context, "slurmctld", None)

        mock_subprocess_run.assert_not_called()


class TestDeploy:
    """Test the ``deploy`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Deploy")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``deploy`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "deploy",
            "slurmctld",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Deploy with all optionals")
    def test_with_optionals(context: Context, mock_subprocess_run: MagicMock) -> None:
        """Test ``deploy`` with all optional clauses."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "deploy",
            "--model",
            "test",
            "slurmctld",
            "controller",
            "--base",
            "ubuntu@24.04",
            "--channel",
            "latest/edge",
            "--config",
            "host=10.23.0.1",
            "--config",
            "port=8025",
            "--constraints",
            "virt-type=virtual-machine",
            "--constraints",
            "cores=4",
            "--constraints",
            "mem=5G",
            "--num-units",
            "3",
            "--storage",
            "osd-standalone=loop,2G,3",
            "--storage",
            "pgdata=1,1GB",
            "--to",
            "0,1,2",
        ]
        assert "test" in context.models


class TestDeployLocal:
    """Test the ``deploy_local`` *Given* step handler."""

    CHARM_PATH = "/tmp/fake.charm"
    ENV_VAR = "SLURMCTLD_CHARM_PATH"

    @pytest.fixture(autouse=True)
    def _charm_env(self, fs: FakeFilesystem, monkeypatch: pytest.MonkeyPatch) -> None:
        """Create the fake charm file and set its path environment variable."""
        fs.create_file(self.CHARM_PATH, contents="fake charm contents")
        monkeypatch.setenv(self.ENV_VAR, self.CHARM_PATH)

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Deploy local")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``deploy_local`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "deploy",
            TestDeployLocal.CHARM_PATH,
            "slurmctld",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Deploy local with all optionals")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``deploy_local`` with all optional clauses."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "deploy",
            "--model",
            "test",
            TestDeployLocal.CHARM_PATH,
            "controller",
            "--base",
            "ubuntu@24.04",
            "--config",
            "host=10.23.0.1",
            "--config",
            "port=8025",
            "--constraints",
            "virt-type=virtual-machine",
            "--constraints",
            "cores=4",
            "--constraints",
            "mem=5G",
            "--num-units",
            "3",
            "--storage",
            "osd-standalone=loop,2G,3",
            "--storage",
            "pgdata=1,1GB",
            "--to",
            "0,1,2",
        ]

    def test_raises_when_env_var_missing(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``deploy_local`` raises when ``<APP>_CHARM_PATH`` is not set."""
        monkeypatch.delenv(self.ENV_VAR, raising=False)

        with pytest.raises(
            FileNotFoundError,
            match=f"Charm not found: environment variable '{self.ENV_VAR}' is not set.",
        ):
            deploy_local(context, "slurmctld", None, None, None, None, 1, None, {}, {}, {})

    def test_raises_when_env_var_path_does_not_exist(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that ``deploy_local`` fails when ``<APP>_CHARM_PATH`` points to a missing file."""
        missing_charm = "/tmp/missing.charm"
        monkeypatch.setenv(self.ENV_VAR, missing_charm)

        with pytest.raises(
            FileNotFoundError,
            match=(
                f"Charm not found: environment variable '{self.ENV_VAR}' "
                f"is set to non-existent path '{re.escape(missing_charm)}'"
            ),
        ):
            deploy_local(context, "slurmctld", None, None, None, None, 1, None, {}, {}, {})

    def test_raises_when_env_var_points_to_directory(
        self, context: Context, fs: FakeFilesystem, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that ``deploy_local`` fails when ``<APP>_CHARM_PATH`` points to a directory."""
        charm_dir = "/tmp/charm-dir"
        fs.create_dir(charm_dir)
        monkeypatch.setenv(self.ENV_VAR, charm_dir)

        with pytest.raises(
            IsADirectoryError,
            match=(
                f"Invalid charm path provided: environment variable "
                f"'{self.ENV_VAR}' value '{re.escape(charm_dir)}' "
                f"is set to a directory, not a file"
            ),
        ):
            deploy_local(context, "slurmctld", None, None, None, None, 1, None, {}, {}, {})


class TestCreateOffer:
    """Test the ``create_offer`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Create offer")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``create_offer`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "offer",
            "mysql:db",
            "mysql-offer",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Create offer with all optionals")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``create_offer`` with all optional clauses present.

        Notes:
            ``juju offer`` does not accept a ``--model`` flag; jubilant
            embeds the model in a dotted ``<model>.<app>:<endpoint>``
            argument instead.
        """
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "offer",
            "test.mysql:db",
            "mysql-offer",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``create_offer`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            create_offer(context, "mysql-offer", "mysql", "db", "nonexistent")


class TestConsumeOffer:
    """Test the ``consume_offer`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Consume offer")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``consume_offer`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "consume",
            "othermodel.mysql",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Consume offer with all optionals")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``consume_offer`` with all optional clauses present."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "consume",
            "--model",
            "test",
            "othermodel.mysql",
            "sql",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``consume_offer`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            consume_offer(context, "othermodel.mysql", None, "nonexistent")


class TestIntegrate:
    """Test the ``integrate`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Integrate")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``integrate`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "integrate",
            "slurmctld",
            "slurmd",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Integrate in model")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``integrate`` with the ``in model`` optional clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "integrate",
            "--model",
            "test",
            "slurmctld",
            "slurmd",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``integrate`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            integrate(context, "slurmctld", "slurmd", "nonexistent")


class TestDisintegrate:
    """Test the ``disintegrate`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Disintegrate")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``disintegrate`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "remove-relation",
            "slurmctld",
            "slurmd",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Disintegrate in model")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``disintegrate`` with the ``in model`` optional clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "remove-relation",
            "--model",
            "test",
            "slurmctld",
            "slurmd",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``disintegrate`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            disintegrate(context, "slurmctld", "slurmd", "nonexistent")


class TestModelExists:
    """Test the ``model_exists`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Model exists")
    def test_when_model_exists(context: Context, mock_subprocess_run: MagicMock) -> None:
        """Test ``model_exists`` when the model is present in the context."""
        assert "test" in context.models

    def test_raises_when_missing(self, context: Context) -> None:
        """``model_exists`` raises an ``AssertionError`` when the model is absent."""
        with pytest.raises(AssertionError):
            model_exists(context, "definitely-not-a-real-model")


class TestIsIntegrated:
    """Test the ``is_integrated`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Is integrated")
    def test_when_integrated(
        mock_subprocess_run: MagicMock,
        mock_status_json: None,
    ) -> None:
        """Test ``is_integrated`` when the relation exists.

        Notes:
            - No assertion is needed. The step handler raises ``AssertionError`` if
              the integration is missing. Reaching this point means the assertion passed.
        """

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Is integrated in model")
    def test_with_optionals(mock_subprocess_run: MagicMock, mock_status_json: None) -> None:
        """Test ``is_integrated`` with the ``in model`` optional clause.

        Notes:
            - No assertion is needed. The step handler raises ``AssertionError`` if
              the integration is missing. Reaching this point means the assertion passed.
        """

    def test_raises_when_not_integrated(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``is_integrated`` raises an ``AssertionError`` when the integration is absent."""
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json({"slurmctld": make_app_without_relation("slurmctld")}),
            stderr="",
        )

        with pytest.raises(
            AssertionError,
            match="'slurmctld' is not integrated with 'slurmd'",
        ):
            is_integrated(context, "slurmctld", "slurmd", None)

    def test_raises_when_not_found(self, context: Context, mock_subprocess_run: MagicMock) -> None:
        """``is_integrated`` raises when ``app_one`` is not deployed."""
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json(apps={}),
            stderr="",
        )

        with pytest.raises(AssertionError, match="'slurmctld' is not deployed"):
            is_integrated(context, "slurmctld", "slurmd", None)

    def test_raises_when_not_integrated_in_model(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``is_integrated`` raises with model context when the integration is absent."""
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json({"slurmctld": make_app_without_relation("slurmctld")}),
            stderr="",
        )

        with pytest.raises(
            AssertionError,
            match="'slurmctld' is not integrated with 'slurmd' in model 'test'",
        ):
            is_integrated(context, "slurmctld", "slurmd", "test")


class TestIsDeployed:
    """Test the ``is_deployed`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Is deployed")
    def test_required(
        context: Context,
        mock_subprocess_run: MagicMock,
        mock_status_json: None,
    ) -> None:
        """Test ``is_deployed`` with only the required clause.

        Notes:
            - No assertion is needed: the step handler raises ``AssertionError`` if
              the app is not found. Reaching this point means the assertion passed.
        """

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Is deployed in model")
    def test_with_optionals(
        context: Context,
        mock_subprocess_run: MagicMock,
        mock_status_json: None,
    ) -> None:
        """Test ``is_deployed`` with the ``in model '{model}'`` optional clause.

        Notes:
            - No assertion is needed. The step handler raises ``AssertionError`` if
              the app is not found. Reaching this point means the assertion passed.
        """

    def test_raises_when_not_found(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``is_deployed`` raises when the app is not found."""
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json(apps={}),
            stderr="",
        )

        with pytest.raises(AssertionError, match="'slurmctld' is not deployed"):
            is_deployed(context, "slurmctld", None)

    def test_raises_when_not_found_in_model(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``is_deployed`` raises with model context when the app is missing."""
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json(apps={}),
            stderr="",
        )

        with pytest.raises(
            AssertionError,
            match="'slurmctld' is not deployed in model 'test'",
        ):
            is_deployed(context, "slurmctld", "test")


class TestAppExists:
    """Test the ``app_exists`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Application exists")
    def test_required(
        context: Context,
        mock_subprocess_run: MagicMock,
        mock_status_json: None,
    ) -> None:
        """Test ``app_exists`` with only the required clause.

        Notes:
            - No assertion is needed. The step handler raises ``AssertionError`` if
              the app is missing. Reaching this point means the assertion passed.
        """

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Application exists in model")
    def test_with_optionals(
        context: Context,
        mock_subprocess_run: MagicMock,
        mock_status_json: None,
    ) -> None:
        """Test ``app_exists`` with the ``in model '{model}'`` optional clause.

        Notes:
            - No assertion is needed. The step handler raises ``AssertionError`` if
              the app is missing. Reaching this point means the assertion passed.
        """

    def test_raises_when_app_not_found(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``app_exists`` raises when the app is not deployed."""
        context.models.add("test")
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json(apps={}),
            stderr="",
        )

        with pytest.raises(
            AssertionError,
            match="Application 'slurmctld' does not exist",
        ):
            app_exists(context, "slurmctld", None)

    def test_raises_when_app_not_found_in_model(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``app_exists`` raises with model context when the app is missing."""
        context.models.add("test")
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json(apps={}),
            stderr="",
        )

        with pytest.raises(
            AssertionError,
            match="Application 'slurmctld' does not exist in model 'test'",
        ):
            app_exists(context, "slurmctld", "test")

    def test_raises_when_too_many_apps(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``app_exists`` raises when the app name is ambiguous across models.

        Both tracked models return the same status payload, so the app name
        collides and the handler must ask for a model-scoped search.
        """
        context.models.add("test")
        context.models.add("test2")
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json({"slurmctld": make_app_without_relation("slurmctld")}),
            stderr="",
        )

        with pytest.raises(AssertionError, match="More than one app is named 'slurmctld'"):
            app_exists(context, "slurmctld", None)

        # Remove the extra model from the session-scoped context so later tests
        # that resolve app names across all tracked models do not see
        # 'slurmctld' as ambiguous. `ModelMapping` exposes no public removal API.
        context.models._data.pop("test2")  # noqa: SLF001


class TestUnitExists:
    """Test the ``unit_exists`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Unit exists")
    def test_required(
        context: Context,
        mock_subprocess_run: MagicMock,
        mock_status_json: None,
    ) -> None:
        """Test ``unit_exists`` with only the required clause.

        Notes:
            - No assertion is needed. The step handler raises ``AssertionError`` if
              the unit is missing. Reaching this point means the assertion passed.
        """

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Unit exists in model")
    def test_with_optionals(
        context: Context,
        mock_subprocess_run: MagicMock,
        mock_status_json: None,
    ) -> None:
        """Test ``unit_exists`` with the ``in model '{model}'`` optional clause.

        Notes:
            - No assertion is needed. The step handler raises ``AssertionError`` if
              the unit is missing. Reaching this point means the assertion passed.
        """

    def test_raises_when_unit_not_found(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``unit_exists`` raises when the app is deployed but the unit is missing."""
        context.models.add("test")
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json({"slurmctld": make_app_without_relation("slurmctld")}),
            stderr="",
        )

        with pytest.raises(AssertionError, match="Unit 'slurmctld/1' does not exist"):
            unit_exists(context, "slurmctld/1", None)

    def test_raises_when_unit_not_found_in_model(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``unit_exists`` raises with model context when the unit is missing."""
        context.models.add("test")
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json({"slurmctld": make_app_without_relation("slurmctld")}),
            stderr="",
        )

        with pytest.raises(
            AssertionError,
            match="Unit 'slurmctld/1' does not exist in model 'test'",
        ):
            unit_exists(context, "slurmctld/1", "test")

    def test_raises_when_app_not_found(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``unit_exists`` raises when the app backing the unit is not deployed."""
        context.models.add("test")
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json(apps={}),
            stderr="",
        )

        with pytest.raises(
            AssertionError,
            match="App 'slurmctld' is not deployed, so unit 'slurmctld/0' cannot exist",
        ):
            unit_exists(context, "slurmctld/0", None)

    def test_raises_when_app_not_found_in_model(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``unit_exists`` raises with model context when the backing app is missing."""
        context.models.add("test")
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json(apps={}),
            stderr="",
        )

        with pytest.raises(
            AssertionError,
            match="App 'slurmctld' is not deployed in model 'test', "
            "so unit 'slurmctld/0' cannot exist",
        ):
            unit_exists(context, "slurmctld/0", "test")

    def test_raises_when_too_many_apps(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``unit_exists`` raises when the app name is ambiguous across models.

        Both tracked models return the same status payload, so the app name
        collides and the handler must ask for a model-scoped search.
        """
        context.models.add("test")
        context.models.add("test2")
        mock_subprocess_run.return_value = MagicMock(
            stdout=make_status_json({"slurmctld": make_app_without_relation("slurmctld")}),
            stderr="",
        )

        with pytest.raises(AssertionError, match="More than one app is named 'slurmctld'"):
            unit_exists(context, "slurmctld/0", None)


class TestIsEnvVarSet:
    """Test the ``is_env_var_set`` *Given* step handler."""

    @pytest.fixture(autouse=True)
    def _set_required_env_var(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Set ``AZURE_CLIENT_ID`` before the Gherkin steps run.

        Fixture setup happens before ``@scenario`` executes the Gherkin
        steps, so the happy-path scenario sees the variable as set.
        """
        monkeypatch.setenv("AZURE_CLIENT_ID", "fake-client-id")

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Environment variable is set")
    def test_when_env_var_is_set() -> None:
        """Test ``is_env_var_set`` when the environment variable is set.

        Notes:
            - No assertion is needed. The step handler raises ``AssertionError``
              if the variable is missing or empty. Reaching this point means the
              check passed.
        """

    def test_raises_when_env_var_missing(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``is_env_var_set`` raises when the environment variable is not set."""
        monkeypatch.delenv("AZURE_CLIENT_ID", raising=False)

        with pytest.raises(
            AssertionError,
            match="Environment variable 'AZURE_CLIENT_ID' is not set",
        ):
            is_env_var_set(context, "AZURE_CLIENT_ID")

    def test_raises_when_env_var_empty(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``is_env_var_set`` raises when the environment variable is empty."""
        monkeypatch.setenv("AZURE_CLIENT_ID", "")

        with pytest.raises(
            AssertionError,
            match="Environment variable 'AZURE_CLIENT_ID' is set to an empty value",
        ):
            is_env_var_set(context, "AZURE_CLIENT_ID")


class TestSetEnvVar:
    """Test the ``set_env_var`` *Given* step handler."""

    @pytest.fixture(autouse=True)
    def _restore_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Register the injected variable with ``monkeypatch`` for cleanup."""
        monkeypatch.delenv("AZURE_CLIENT_SECRET", raising=False)

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Set environment variable")
    def test_sets_env_var() -> None:
        """Test ``set_env_var`` injects the value into the environment."""
        assert os.environ["AZURE_CLIENT_SECRET"] == "fake-client-secret"


class TestIsAppConfigSet:
    """Test the ``is_app_config_set`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "App config is set")
    def test_required(mock_subprocess_run: MagicMock, mock_config_json: None) -> None:
        """Test ``is_app_config_set`` with only the required clause.

        Notes:
            - No assertion is needed. The step handler raises ``AssertionError`` if
              the config value does not match. Reaching this point means the
              assertion passed.
        """

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "App config is set in model")
    def test_with_optionals(mock_subprocess_run: MagicMock, mock_config_json: None) -> None:
        """Test ``is_app_config_set`` with the ``in model`` optional clause.

        Notes:
            - No assertion is needed. The step handler raises ``AssertionError`` if
              the config value does not match. Reaching this point means the
              assertion passed.
        """

    def test_raises_when_not_set(self, context: Context, mock_subprocess_run: MagicMock) -> None:
        """``is_app_config_set`` raises when the config value does not match."""
        mock_subprocess_run.side_effect = _config_side_effect(config_value=False)
        with pytest.raises(
            AssertionError,
            match="Option 'debug' for app 'slurmctld' is not set to 'true'",
        ):
            is_app_config_set(context, "debug", "slurmctld", "true", None)


class TestResetAppConfig:
    """Test the ``reset_app_config`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Reset app config")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``reset_app_config`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "config",
            "slurmctld",
            "--reset",
            "debug",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Reset app config in model")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``reset_app_config`` with the ``in model`` optional clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "config",
            "--model",
            "test2",
            "slurmctld",
            "--reset",
            "debug",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``reset_app_config`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            reset_app_config(context, "debug", "slurmctld", "nonexistent")


class TestSetAppConfig:
    """Test the ``set_app_config`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Set app config")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``set_app_config`` with only the required clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "config",
            "slurmctld",
            "debug=true",
        ]

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Set app config in model")
    def test_with_optionals(mock_subprocess_run: MagicMock) -> None:
        """Test ``set_app_config`` with the ``in model`` optional clause."""
        assert mock_subprocess_run.call_args[0][0] == [
            "juju",
            "config",
            "--model",
            "test2",
            "slurmctld",
            "debug=true",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``set_app_config`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            set_app_config(context, "debug", "slurmctld", "true", "nonexistent")


class TestSetModelConfig:
    """Test the ``set_model_config`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Set model config")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``set_model_config`` with the required clauses."""
        model_config_calls = [
            call
            for call in mock_subprocess_run.call_args_list
            if call.args[0] and call.args[0][1] == "model-config"
        ]
        assert len(model_config_calls) == 1
        assert model_config_calls[0].args[0] == [
            "juju",
            "model-config",
            "--model",
            "test",
            "update-status-hook-interval=10s",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``set_model_config`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            set_model_config(context, "update-status-hook-interval", "nonexistent", "10s")

    def test_reads_cloudinit_userdata_file(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
        fs: FakeFilesystem,
    ) -> None:
        """``set_model_config`` reads the file at ``value`` for ``cloudinit-userdata``."""
        cloudinit_path = "/tmp/cloudinit.yaml"
        cloudinit_content = "#cloud-config\npackages:\n  - curl\n"
        fs.create_file(cloudinit_path, contents=cloudinit_content)

        # Add the model directly to the testing context so the handler can
        # resolve a `Juju` harness without going through the `add_model`
        # Gherkin step.
        context.models.add("test")

        set_model_config(context, "cloudinit-userdata", "test", cloudinit_path)

        model_config_calls = [
            call
            for call in mock_subprocess_run.call_args_list
            if call.args[0] and call.args[0][1] == "model-config"
        ]
        assert len(model_config_calls) == 1
        assert model_config_calls[0].args[0] == [
            "juju",
            "model-config",
            "--model",
            "test",
            f"cloudinit-userdata={cloudinit_content}",
        ]

    def test_raises_when_cloudinit_userdata_file_missing(
        self,
        context: Context,
        mock_subprocess_run: MagicMock,
    ) -> None:
        """``set_model_config`` raises ``FileNotFoundError`` when the cloud-init file is missing."""
        # Add the model directly to the testing context so the handler can
        # resolve a `Juju` harness. The file-read error must surface before
        # the subprocess call, so the model lookup is irrelevant.
        context.models.add("test")

        with pytest.raises(
            FileNotFoundError,
            match="Cloud-init user data file not found: '/tmp/missing-cloudinit.yaml'",
        ):
            set_model_config(context, "cloudinit-userdata", "test", "/tmp/missing-cloudinit.yaml")


class TestResetModelConfig:
    """Test the ``reset_model_config`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Reset model config")
    def test_required(mock_subprocess_run: MagicMock) -> None:
        """Test ``reset_model_config`` with the required clauses."""
        model_config_calls = [
            call
            for call in mock_subprocess_run.call_args_list
            if call.args[0] and call.args[0][1] == "model-config"
        ]
        assert len(model_config_calls) == 1
        assert model_config_calls[0].args[0] == [
            "juju",
            "model-config",
            "--model",
            "test",
            "--reset",
            "update-status-hook-interval",
        ]

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``reset_model_config`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            reset_model_config(context, "update-status-hook-interval", "nonexistent")


class TestSwitchModel:
    """Test the ``switch_model`` *Given* step handler."""

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Switch model")
    def test_required(context: Context, mock_subprocess_run: MagicMock) -> None:
        """Test ``switch_model`` with the required clause."""
        assert context.default_model == "test"

    def test_raises_when_model_missing(self, context: Context) -> None:
        """``switch_model`` raises when the model is not in the context."""
        with pytest.raises(ModelNotFoundError, match="Model 'nonexistent' not found"):
            switch_model(context, "nonexistent")


class TestApplyTerragruntStack:
    """Test the ``apply_terragrunt_stack`` *Given* step handler."""

    STACK_DIR = "/stacks/my-stack"
    ENV_VAR = "MY_STACK_TERRAGRUNT_STACK_PATH"
    MODEL_UUID = "6e41fba1-1101-4c27-8b89-2963e8942577"

    @pytest.fixture(autouse=True)
    def _stack_env(self, fs: FakeFilesystem, monkeypatch: pytest.MonkeyPatch) -> None:
        """Create the fake stack directory and set its path environment variable."""
        fs.create_dir(self.STACK_DIR)
        fs.create_file(f"{self.STACK_DIR}/terragrunt.stack.hcl")
        monkeypatch.setenv(self.ENV_VAR, self.STACK_DIR)

    @pytest.fixture(autouse=True)
    def _reset_stacks(self, context: Context) -> Iterator[None]:
        """Clear session-scoped Terragrunt state before and after each test."""
        context.stacks._data.clear()  # noqa: SLF001
        context.models._data.pop("test-model", None)  # noqa: SLF001
        yield
        context.stacks._data.clear()  # noqa: SLF001
        context.models._data.pop("test-model", None)  # noqa: SLF001

    @pytest.fixture(autouse=True)
    def _mock_terragrunt(self, mock_subprocess_run: MagicMock) -> None:
        """Route mocked subprocess calls between terragrunt and juju commands."""
        mock_subprocess_run.side_effect = make_terragrunt_dispatch(
            {self.STACK_DIR: make_terragrunt_stack_output(controller=False)},
            controllers=make_controllers_json(),
            show_model=make_show_model_json("test-model", self.MODEL_UUID),
        )

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Apply Terragrunt stack")
    def test_required(context: Context, mock_subprocess_run: MagicMock) -> None:
        """Test ``apply_terragrunt_stack`` with only the required clause."""
        assert "my-stack" in context.stacks
        apply_calls = [
            call
            for call in mock_subprocess_run.call_args_list
            if call.args[0][:4] == ["terragrunt", "stack", "run", "apply"]
        ]
        assert len(apply_calls) == 1
        assert apply_calls[0].args[0] == [
            "terragrunt",
            "stack",
            "run",
            "apply",
            "--non-interactive",
            f"--working-dir={TestApplyTerragruntStack.STACK_DIR}",
        ]
        # The stack's model is registered in the testing context through
        # `ModelMapping.add_external`, proving the `get_models` loop ran.
        assert "test-model" in context.models

    @staticmethod
    @scenario(REUSABLE_GIVEN_STEP_TESTS, "Apply Terragrunt stack from directory")
    def test_with_optionals(context: Context) -> None:
        """Test ``apply_terragrunt_stack`` with the optional path clause."""
        assert "my-stack" in context.stacks
        assert context.stacks["my-stack"] == Path(TestApplyTerragruntStack.STACK_DIR)

    def test_raises_when_env_var_missing(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``apply_terragrunt_stack`` raises when the stack path env var is not set."""
        monkeypatch.delenv(self.ENV_VAR, raising=False)

        with pytest.raises(
            FileNotFoundError, match=f"environment variable '{self.ENV_VAR}' is not set"
        ):
            apply_terragrunt_stack(context, "my-stack", None)

    def test_raises_when_env_var_path_does_not_exist(
        self, context: Context, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``apply_terragrunt_stack`` raises when the env var points to a missing path."""
        missing_stack = "/stacks/missing-stack"
        monkeypatch.setenv(self.ENV_VAR, missing_stack)

        with pytest.raises(
            FileNotFoundError,
            match=(
                f"environment variable '{self.ENV_VAR}' "
                f"is set to non-existent path '{re.escape(missing_stack)}'"
            ),
        ):
            apply_terragrunt_stack(context, "my-stack", None)

    def test_raises_when_env_var_points_to_file(
        self, context: Context, monkeypatch: pytest.MonkeyPatch, fs: FakeFilesystem
    ) -> None:
        """``apply_terragrunt_stack`` raises when the env var points to a file."""
        stack_file = "/stacks/not-a-stack.hcl"
        fs.create_file(stack_file)
        monkeypatch.setenv(self.ENV_VAR, stack_file)

        with pytest.raises(NotADirectoryError, match="is set to a file, not a directory"):
            apply_terragrunt_stack(context, "my-stack", None)
