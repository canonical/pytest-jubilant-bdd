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

"""Constants used in ``pytest-jubilant-bdd``."""

from typing import Literal, get_args

NO_TEARDOWN_FLAG_NAME = "--juju-bdd-no-teardown"
WAIT_TIMEOUT_FLAG_NAME = "--juju-bdd-wait-timeout"

DEFAULT_WAIT_TIMEOUT = 3 * 60.0

OPTIONAL_MODEL_CLAUSE = "[in model '{model}']"
OPTIONAL_TIMEOUT_CLAUSE = "[within '{timeout}' seconds]"
OPTIONAL_COMPLETION_TIMEOUT_CLAUSE = "[%(it completes)? %within '{wait}' seconds]"

type AgentStatus = Literal["allocating", "executing", "error", "idle", "lost"]
type WorkloadStatus = Literal["active", "blocked", "error", "maintenance", "waiting"]

AGENT_STATUSES = list(get_args(AgentStatus.__value__))
AGENT_STATUS_CAPTURE_GROUP = rf"(?P<status>{'|'.join(AGENT_STATUSES)})"
WORKLOAD_STATUSES = list(get_args(WorkloadStatus.__value__))
WORKLOAD_STATUS_CAPTURE_GROUP = rf"(?P<status>{'|'.join(WORKLOAD_STATUSES)})"

type SupportedArchitectures = Literal["amd64", "arm64", "riscv64", "ppc64el", "s390x"]
