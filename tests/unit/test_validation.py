"""Unit tests for shared ID validation and Database timeout validation."""

import pytest

from netpulse.core import ValidationError, validate_id
from netpulse.storage import Database


class TestValidateId:
    @pytest.mark.parametrize("value", [1, 2, 42, 2**40])
    def test_accepts_positive_integers(self, value):
        assert validate_id(value) == value

    @pytest.mark.parametrize(
        "value", [0, -1, -999, "1", "abc", "", True, False, None, 1.0, 2.5, float("nan"), [1], {}]
    )
    def test_rejects_everything_else(self, value):
        with pytest.raises(ValidationError):
            validate_id(value)

    def test_error_names_the_field(self):
        with pytest.raises(ValidationError, match="device_id"):
            validate_id(0, "device_id")

    def test_default_field_name(self):
        with pytest.raises(ValidationError, match="^id "):
            validate_id(-1)

    def test_validation_error_is_a_value_error(self):
        with pytest.raises(ValueError):
            validate_id("x")


class TestDatabaseTimeout:
    @pytest.mark.parametrize("timeout", [0, 0.0, 1, 5, 5.0, 0.05, 30.5])
    def test_accepts_finite_non_negative_numbers(self, tmp_path, timeout):
        assert Database(tmp_path / "x.db", timeout_seconds=timeout)

    def test_default_is_accepted(self, tmp_path):
        assert Database(tmp_path / "x.db")

    @pytest.mark.parametrize(
        "timeout",
        [
            True,
            False,
            "5",
            "",
            None,
            [5],
            float("nan"),
            float("inf"),
            float("-inf"),
            -1,
            -0.001,
            -100.5,
            10**400,
        ],
        ids=repr,
    )
    def test_rejects_invalid_values(self, tmp_path, timeout):
        with pytest.raises(ValidationError):
            Database(tmp_path / "x.db", timeout_seconds=timeout)

    def test_validation_error_is_a_value_error(self, tmp_path):
        with pytest.raises(ValueError):
            Database(tmp_path / "x.db", timeout_seconds=-1)

    def test_zero_timeout_works_for_real_operations(self, tmp_path):
        db = Database(tmp_path / "x.db", timeout_seconds=0)
        db.initialize()
        with db.connection() as conn:
            assert conn.execute("SELECT 1").fetchone()[0] == 1
