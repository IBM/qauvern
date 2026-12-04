# (C) Copyright IBM 2026
#
# This code is licensed under the Apache License, Version 2.0. You may
# obtain a copy of this license in the LICENSE.txt file in the root directory
# of this source tree or at http://www.apache.org/licenses/LICENSE-2.0.
#
# Any modifications or derivative works of this code must retain this
# copyright notice, and modified files need to carry a notice indicating
# that they have been altered from the originals.

"""End-to-end tests of the over-budget regime through the CLI and the mock API."""

from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner, Result

from qauvern.cli import main
from tests.mock_api import MockIBMQuantumAPIClient

CRN_AT_LIMIT = "crn:v1:bluemix:public:quantum-computing:us-east:a/acc:at-limit::"
CRN_RUNNING = "crn:v1:bluemix:public:quantum-computing:us-east:a/acc:running::"

CONFIG_TEXT = f"""\
account_id: acct-1
plan: internal
minimum_allocation_seconds: 60
instances:
  - name: AtLimit
    crn: '{CRN_AT_LIMIT}'
  - name: Running
    crn: '{CRN_RUNNING}'
"""

CRN_BUSY = "crn:v1:bluemix:public:quantum-computing:us-east:a/acc:busy::"
CRN_IDLE = "crn:v1:bluemix:public:quantum-computing:us-east:a/acc:idle::"

SQUEEZED_CONFIG_TEXT = f"""\
account_id: acct-1
plan: internal
minimum_allocation_seconds: 100
instances:
  - name: Busy
    crn: '{CRN_BUSY}'
  - name: Idle
    crn: '{CRN_IDLE}'
"""


@pytest.fixture
def config_path(tmp_path: Path) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG_TEXT)
    return path


def _over_budget_client() -> MockIBMQuantumAPIClient:
    """Plan-wide usage of 1200s against a 1000s budget; AtLimit cannot run."""
    client = MockIBMQuantumAPIClient()
    client.setup_account(account_id="acct-1", allocation_budget_seconds=1000)
    client.setup_instance(
        CRN_AT_LIMIT, "AtLimit", 500, consumed_seconds=500, limit_seconds=500, account_id="acct-1", consumed_24h=1
    )
    client.setup_instance(CRN_RUNNING, "Running", 500, consumed_seconds=700, account_id="acct-1", consumed_24h=1)
    return client


def _invoke(client: MockIBMQuantumAPIClient, *args: str) -> Result:
    with patch("qauvern.cli.IBMQuantumAPIClient", return_value=client):
        return CliRunner().invoke(main, [*args, "--api-key", "k"])


def test_optimize_applies_changes_over_budget(config_path: Path) -> None:
    client = _over_budget_client()

    result = _invoke(client, "optimize", "--config", str(config_path), "-y")

    assert result.exit_code == 0, result.output
    assert client.instances[CRN_AT_LIMIT].allocation_seconds == 60
    assert client.instances[CRN_RUNNING].allocation_seconds == 700


def test_show_reports_over_budget(config_path: Path) -> None:
    result = _invoke(_over_budget_client(), "show", "--config", str(config_path))

    assert result.exit_code == 0, result.output
    assert "Over budget" in result.stdout


def test_optimize_applies_changes_when_floors_overflow_under_budget(tmp_path: Path) -> None:
    """Usage of 950s is under the 1000s budget, but Busy's usage plus Idle's minimum of 100 is not."""
    config_path = tmp_path / "config.yaml"
    config_path.write_text(SQUEEZED_CONFIG_TEXT)
    client = MockIBMQuantumAPIClient()
    client.setup_account(account_id="acct-1", allocation_budget_seconds=1000)
    client.setup_instance(CRN_BUSY, "Busy", 800, consumed_seconds=950, account_id="acct-1", consumed_24h=1)
    client.setup_instance(CRN_IDLE, "Idle", 200, account_id="acct-1")

    result = _invoke(client, "optimize", "--config", str(config_path), "-y")

    assert result.exit_code == 0, result.output
    # Busy gets what Idle's minimum leaves: 1000 − 100.
    assert client.instances[CRN_BUSY].allocation_seconds == 900
    assert client.instances[CRN_IDLE].allocation_seconds == 100


def test_show_omits_over_budget_line_under_budget(config_path: Path) -> None:
    client = MockIBMQuantumAPIClient()
    client.setup_account(account_id="acct-1", allocation_budget_seconds=10_000)
    client.setup_instance(CRN_AT_LIMIT, "AtLimit", 500, consumed_seconds=100, account_id="acct-1")
    client.setup_instance(CRN_RUNNING, "Running", 500, consumed_seconds=100, account_id="acct-1")

    result = _invoke(client, "show", "--config", str(config_path))

    assert result.exit_code == 0, result.output
    assert "Over budget" not in result.stdout
