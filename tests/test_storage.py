# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import threading
import time
from pathlib import Path
from typing import Any

import pytest
from pytest_mock import MockerFixture

import supervaizer.storage as storage_module
from supervaizer.account import Account
from supervaizer.case import Case, Cases
from supervaizer.job import Job, JobContext, Jobs
from supervaizer.lifecycle import EntityEvents, EntityStatus
from supervaizer.storage import (
    EntityRepository,
    PersistentEntityLifecycle,
    StorageManager,
    create_case_repository,
    create_job_repository,
)


def _clear_storage_singleton() -> None:
    """Clear StorageManager singleton so next StorageManager() gets a fresh instance."""
    storage_get_instance = storage_module.StorageManager
    if (
        hasattr(storage_get_instance, "__closure__")
        and storage_get_instance.__closure__
    ):
        for cell in storage_get_instance.__closure__:
            if hasattr(cell.cell_contents, "clear"):
                cell.cell_contents.clear()


class TestPersistenceOptional:
    """Test optional persistence (default off for Vercel/serverless)."""

    def test_default_uses_in_memory_storage(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With no env set, StorageManager() uses in-memory storage (no file)."""
        monkeypatch.setattr(storage_module, "PERSISTENCE_ENABLED", False)
        _clear_storage_singleton()

        storage = StorageManager()

        assert storage.db_path == Path(":memory:")
        assert type(storage._db.storage).__name__ == "_MemoryStorage"
        storage.save_object("Test", {"id": "x", "name": "y"})
        assert storage.get_object_by_id("Test", "x") == {"id": "x", "name": "y"}

    def test_persistence_enabled_uses_file(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """With SUPERVAIZER_PERSISTENCE=true, StorageManager() uses file storage."""
        monkeypatch.setattr(storage_module, "PERSISTENCE_ENABLED", True)
        monkeypatch.setattr(storage_module, "DATA_STORAGE_PATH", str(tmp_path / "data"))
        _clear_storage_singleton()

        storage = StorageManager()

        assert storage.db_path == tmp_path / "data" / "entities.json"
        assert storage.db_path.exists()
        storage.save_object("Test", {"id": "f", "name": "file"})
        assert storage.get_object_by_id("Test", "f") == {"id": "f", "name": "file"}

    def test_explicit_db_path_uses_file_when_persistence_disabled(
        self, monkeypatch: pytest.MonkeyPatch, temp_db_path: str
    ) -> None:
        """Explicit db_path=... always uses file storage, regardless of env."""
        monkeypatch.setattr(storage_module, "PERSISTENCE_ENABLED", False)
        _clear_storage_singleton()

        storage = StorageManager(db_path=temp_db_path)

        assert Path(temp_db_path).exists()
        storage.save_object("Test", {"id": "e", "name": "explicit"})
        assert storage.get_object_by_id("Test", "e") == {"id": "e", "name": "explicit"}

    def test_db_path_memory_uses_in_memory(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Explicit db_path=':memory:' uses in-memory storage."""
        monkeypatch.setattr(storage_module, "PERSISTENCE_ENABLED", True)
        _clear_storage_singleton()

        storage = StorageManager(db_path=":memory:")

        assert storage.db_path == Path(":memory:")
        assert type(storage._db.storage).__name__ == "_MemoryStorage"


class TestStorageManager:
    def test_storage_manager_init(self, temp_db_path: str) -> None:
        """Test StorageManager initialization."""
        storage = StorageManager(db_path=temp_db_path)
        assert hasattr(storage, "_lock")
        assert hasattr(storage, "_db")
        assert Path(temp_db_path).parent.exists()

    def test_save_object(self, storage_manager: StorageManager) -> None:
        test_obj = {"id": "test-123", "name": "Test Object", "status": "active"}

        storage_manager.save_object("TestType", test_obj)

        retrieved = storage_manager.get_object_by_id("TestType", "test-123")
        assert retrieved == test_obj

    def test_save_object_without_id(self, storage_manager: StorageManager) -> None:
        test_obj = {"name": "Test Object"}

        with pytest.raises(ValueError, match="Object must have an 'id' field"):
            storage_manager.save_object("TestType", test_obj)

    def test_get_objects(self, storage_manager: StorageManager) -> None:
        test_objects = [
            {"id": "test-1", "name": "Object 1"},
            {"id": "test-2", "name": "Object 2"},
        ]

        for obj in test_objects:
            storage_manager.save_object("TestType", obj)

        retrieved = storage_manager.get_objects("TestType")
        assert len(retrieved) == 2
        assert retrieved[0] in test_objects
        assert retrieved[1] in test_objects

    def test_get_object_by_id(self, storage_manager: StorageManager) -> None:
        test_obj = {"id": "test-123", "name": "Test Object"}
        storage_manager.save_object("TestType", test_obj)

        retrieved = storage_manager.get_object_by_id("TestType", "test-123")
        assert retrieved == test_obj

        assert storage_manager.get_object_by_id("TestType", "non-existent") is None

    def test_delete_object(self, storage_manager: StorageManager) -> None:
        test_obj = {"id": "test-123", "name": "Test Object"}
        storage_manager.save_object("TestType", test_obj)

        assert storage_manager.get_object_by_id("TestType", "test-123") is not None

        result = storage_manager.delete_object("TestType", "test-123")
        assert result is True

        assert storage_manager.get_object_by_id("TestType", "test-123") is None

        result = storage_manager.delete_object("TestType", "non-existent")
        assert result is False

    def test_reset_storage(self, storage_manager: StorageManager) -> None:
        storage_manager.save_object("Type1", {"id": "test-1", "name": "Object 1"})
        storage_manager.save_object("Type2", {"id": "test-2", "name": "Object 2"})

        assert len(storage_manager.get_objects("Type1")) == 1
        assert len(storage_manager.get_objects("Type2")) == 1

        storage_manager.reset_storage()

        assert len(storage_manager.get_objects("Type1")) == 0
        assert len(storage_manager.get_objects("Type2")) == 0

    def test_get_cases_for_job(self, storage_manager: StorageManager) -> None:
        cases = [
            {"id": "case-1", "job_id": "job-1", "name": "Case 1"},
            {"id": "case-2", "job_id": "job-1", "name": "Case 2"},
            {"id": "case-3", "job_id": "job-2", "name": "Case 3"},
        ]

        for case in cases:
            storage_manager.save_object("Case", case)

        job1_cases = storage_manager.get_cases_for_job("job-1")
        assert len(job1_cases) == 2
        assert all(case["job_id"] == "job-1" for case in job1_cases)

        job2_cases = storage_manager.get_cases_for_job("job-2")
        assert len(job2_cases) == 1
        assert job2_cases[0]["job_id"] == "job-2"

    def test_thread_safety(self, storage_manager: StorageManager) -> None:
        results = []
        errors = []

        def worker(worker_id: int) -> None:
            try:
                for i in range(10):
                    obj = {"id": f"worker-{worker_id}-{i}", "data": f"data-{i}"}
                    storage_manager.save_object("ThreadTest", obj)
                    time.sleep(0.001)  # Small delay to increase contention
                    retrieved = storage_manager.get_object_by_id(
                        "ThreadTest", obj["id"]
                    )
                    assert retrieved == obj
                results.append(f"worker-{worker_id}-success")
            except Exception as e:
                errors.append(f"worker-{worker_id}-error: {e}")

        threads = []
        for i in range(5):
            thread = threading.Thread(target=worker, args=(i,))
            threads.append(thread)
            thread.start()

        for thread in threads:
            thread.join()

        assert len(errors) == 0, f"Thread safety errors: {errors}"
        assert len(results) == 5

        all_objects = storage_manager.get_objects("ThreadTest")
        assert len(all_objects) == 50  # 5 workers * 10 objects each


class TestEntityRepository:
    def test_repository_init(
        self, storage_manager: StorageManager, mock_entity_class: Any
    ) -> None:
        repo = EntityRepository(mock_entity_class, storage_manager)

        assert repo.entity_class == mock_entity_class
        assert repo.type_name == "MockEntity"
        assert repo.storage == storage_manager

    def test_save_and_get_by_id(
        self, mock_entity_repository: EntityRepository, mock_entity_class: Any
    ) -> None:
        entity = mock_entity_class("test-123", "Test Entity")

        mock_entity_repository.save(entity)

        retrieved = mock_entity_repository.get_by_id("test-123")
        assert retrieved is not None
        assert retrieved.id == entity.id
        assert retrieved.name == entity.name

    def test_get_all(
        self, mock_entity_repository: EntityRepository, mock_entity_class: Any
    ) -> None:
        entities = [
            mock_entity_class("entity-1", "Entity 1"),
            mock_entity_class("entity-2", "Entity 2"),
        ]

        for entity in entities:
            mock_entity_repository.save(entity)

        retrieved = mock_entity_repository.get_all()
        assert len(retrieved) == 2
        assert all(isinstance(e, mock_entity_class) for e in retrieved)

    def test_delete(
        self, mock_entity_repository: EntityRepository, mock_entity_class: Any
    ) -> None:
        entity = mock_entity_class("test-123", "Test Entity")

        mock_entity_repository.save(entity)
        assert mock_entity_repository.get_by_id("test-123") is not None

        result = mock_entity_repository.delete("test-123")
        assert result is True
        assert mock_entity_repository.get_by_id("test-123") is None

        result = mock_entity_repository.delete("non-existent")
        assert result is False


class TestPersistentEntityLifecycle:
    @pytest.fixture
    def mock_entity(self, mocker: MockerFixture) -> Any:
        entity = mocker.MagicMock()
        entity.id = "test-entity-123"
        entity.status = EntityStatus.STOPPED
        entity.to_dict = {"id": "test-entity-123", "status": "stopped"}
        entity.__class__.__name__ = "MockEntity"
        return entity

    def test_persistent_transition(
        self,
        mocker: MockerFixture,
        storage_manager: StorageManager,
        mock_entity: Any,
    ) -> None:
        mock_lifecycle = mocker.patch("supervaizer.lifecycle.EntityLifecycle")
        mock_lifecycle.transition.return_value = (True, "")

        success, error = PersistentEntityLifecycle.transition(
            mock_entity, EntityStatus.IN_PROGRESS, storage_manager
        )

        assert success is True
        assert error == ""
        mock_lifecycle.transition.assert_called_once_with(
            mock_entity, EntityStatus.IN_PROGRESS
        )

        stored = storage_manager.get_object_by_id("MockEntity", "test-entity-123")
        assert stored is not None

    def test_persistent_handle_event(
        self, mocker: MockerFixture, storage_manager: StorageManager, mock_entity: Any
    ) -> None:
        mock_lifecycle = mocker.patch("supervaizer.lifecycle.EntityLifecycle")
        mock_lifecycle.handle_event.return_value = (True, "")

        success, error = PersistentEntityLifecycle.handle_event(
            mock_entity, EntityEvents.START_WORK, storage_manager
        )

        assert success is True
        assert error == ""
        mock_lifecycle.handle_event.assert_called_once_with(
            mock_entity, EntityEvents.START_WORK
        )

        stored = storage_manager.get_object_by_id("MockEntity", "test-entity-123")
        assert stored is not None

    def test_persistent_transition_failure(
        self,
        mocker: MockerFixture,
        storage_manager: StorageManager,
        mock_entity: Any,
    ) -> None:
        mock_lifecycle = mocker.patch("supervaizer.lifecycle.EntityLifecycle")
        mock_lifecycle.transition.return_value = (False, "Invalid transition")

        success, error = PersistentEntityLifecycle.transition(
            mock_entity, EntityStatus.COMPLETED, storage_manager
        )

        assert success is False
        assert error == "Invalid transition"

        stored = storage_manager.get_object_by_id("MockEntity", "test-entity-123")
        assert stored is None


class TestFactoryFunctions:
    def test_create_job_repository(self) -> None:
        repo = create_job_repository()
        assert isinstance(repo, EntityRepository)
        assert repo.type_name == "Job"

    def test_create_case_repository(self) -> None:
        repo = create_case_repository()
        assert isinstance(repo, EntityRepository)
        assert repo.type_name == "Case"


class TestIntegrationWithActualEntities:
    """Integration tests with actual Job and Case entities."""

    def _clear_singletons(self) -> None:
        jobs = Jobs()
        jobs.jobs_by_agent = {}

        cases = Cases()
        cases.cases_by_job = {}

    def test_job_persistence(
        self, storage_manager: StorageManager, test_job_context: JobContext
    ) -> None:
        self._clear_singletons()

        job = Job(
            id="test-job-123",
            name="Test Job",
            agent_name="test-agent",
            status=EntityStatus.STOPPED,
            job_context=test_job_context,
        )

        storage_manager.save_object("Job", job.to_dict)

        stored_data = storage_manager.get_object_by_id("Job", "test-job-123")
        assert stored_data is not None
        assert stored_data["id"] == "test-job-123"
        assert stored_data["name"] == "Test Job"
        assert stored_data["agent_name"] == "test-agent"
        assert stored_data["case_ids"] == []

    def test_case_persistence(
        self,
        mocker: MockerFixture,
        storage_manager: StorageManager,
        account_fixture: Account,
    ) -> None:
        self._clear_singletons()

        # Mock the send_event service to avoid HTTP calls
        mock_send_event = mocker.patch("supervaizer.account_service.send_event_sync")
        mock_send_event.return_value = mocker.MagicMock()

        case = Case.start_sync(
            job_id="test-job-123",
            name="Test Case",
            account=account_fixture,
            description="Test Case Description",
            case_id="test-case-123",
        )

        storage_manager.save_object("Case", case.to_dict)

        stored_data = storage_manager.get_object_by_id("Case", "test-case-123")
        assert stored_data is not None
        assert stored_data["id"] == "test-case-123"
        assert stored_data["job_id"] == "test-job-123"
        assert stored_data["name"] == "Test Case"

    def test_foreign_key_relationships(
        self,
        mocker: MockerFixture,
        storage_manager: StorageManager,
        test_job_context: JobContext,
        account_fixture: Account,
    ) -> None:
        self._clear_singletons()

        # Mock the send_event service to avoid HTTP calls
        mock_send_event = mocker.patch("supervaizer.account_service.send_event_sync")
        mock_send_event.return_value = mocker.MagicMock()

        job = Job(
            id="test-job-123",
            name="Test Job",
            agent_name="test-agent",
            status=EntityStatus.STOPPED,
            job_context=test_job_context,
        )

        # Create case (should automatically add to job's case_ids)
        case = Case.start_sync(
            job_id="test-job-123",
            name="Test Case",
            account=account_fixture,
            description="Test Case Description",
            case_id="test-case-123",
        )

        assert "test-case-123" in job.case_ids
        assert case.job_id == "test-job-123"

        storage_manager.save_object("Job", job.to_dict)
        storage_manager.save_object("Case", case.to_dict)

        job_cases = storage_manager.get_cases_for_job("test-job-123")
        assert len(job_cases) == 1
        assert job_cases[0]["id"] == "test-case-123"
