# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from pathlib import Path

import pytest

from supervaizer.deploy.commands.clean import (
    clean_deployment,
    clean_docker_artifacts,
    clean_state_only,
)


class TestCleanDeployment:
    def test_clean_deployment_returns_when_directory_is_missing(
        self,
        tmp_path: Path,
    ) -> None:
        missing_dir = tmp_path / ".deployment"

        clean_deployment(missing_dir)

        assert not missing_dir.exists()


class TestCleanDockerArtifacts:
    def test_clean_docker_artifacts_returns_when_deployment_dir_is_missing(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(tmp_path)

        clean_docker_artifacts()

        assert not (tmp_path / ".deployment").exists()

    def test_clean_docker_artifacts_returns_when_no_artifacts_exist(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".deployment").mkdir()

        clean_docker_artifacts()

        assert (tmp_path / ".deployment").exists()


class TestCleanStateOnly:
    def test_clean_state_only_returns_when_deployment_dir_is_missing(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(tmp_path)

        clean_state_only()

        assert not (tmp_path / ".deployment").exists()

    def test_clean_state_only_returns_when_no_state_files_exist(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(tmp_path)
        deployment_dir = tmp_path / ".deployment"
        deployment_dir.mkdir()
        (deployment_dir / "Dockerfile").write_text("FROM python\n")

        clean_state_only()

        assert (deployment_dir / "Dockerfile").exists()
