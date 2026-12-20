"""Integration tests: repository methods reject invalid ids before touching the database."""

import pytest

from netpulse.core import ValidationError

INVALID_IDS = [0, -1, -100, "1", "", True, False, None, 1.0, 1.5, [1]]


@pytest.mark.parametrize("bad_id", INVALID_IDS, ids=repr)
class TestInvalidIds:
    def test_device_get(self, device_repo, bad_id):
        with pytest.raises(ValidationError):
            device_repo.get(bad_id)

    def test_device_get_including_archived(self, device_repo, bad_id):
        with pytest.raises(ValidationError):
            device_repo.get(bad_id, include_archived=True)

    def test_device_delete(self, device_repo, bad_id):
        with pytest.raises(ValidationError):
            device_repo.delete(bad_id)

    def test_history_get_history(self, history_repo, bad_id):
        with pytest.raises(ValidationError):
            history_repo.get_history(bad_id)

    def test_history_latest(self, history_repo, bad_id):
        with pytest.raises(ValidationError):
            history_repo.latest(bad_id)


def test_invalid_id_does_not_delete_anything(device_repo, device):
    with pytest.raises(ValidationError):
        device_repo.delete(True)  # True == 1 in Python; must not archive device 1
    assert device_repo.get(device.id).name == device.name


def test_valid_but_unknown_ids_keep_their_existing_behaviour(device_repo, history_repo):
    from netpulse.core import DeviceNotFoundError

    with pytest.raises(DeviceNotFoundError):
        device_repo.get(999)
    with pytest.raises(DeviceNotFoundError):
        device_repo.delete(999)
    assert history_repo.get_history(999) == []
    assert history_repo.latest(999) is None
