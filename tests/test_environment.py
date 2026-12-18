"""环境采样：mock 传感器范围、入库 upsert、传感器选择。

用 unittest 写：SQLAlchemy 2 的 `Mapped[int | None]` 需要 Python 3.10+，
所以 Python 3.9 下整文件 skip；3.10+ 可用 `python -m unittest tests.test_environment` 或 pytest 跑。
"""
from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

try:  # 3.9 有 pytest、3.12 没有；两边都能 import 本文件
    import pytest
except ImportError:  # pragma: no cover
    pytest = None  # type: ignore[assignment]

if pytest is not None and sys.version_info < (3, 10):  # pragma: no cover
    pytest.skip("需要 Python 3.10+（SQLAlchemy 2 的联合类型注解）", allow_module_level=True)

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.models import Base, EnvironmentRecord  # noqa: E402
from app.services import environment as env  # noqa: E402


class EnvironmentTest(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def test_mock_sensor_in_physical_range(self) -> None:
        sensor = env.MockSensor()
        for _ in range(20):
            reading = sensor.read()
            self.assertTrue(-40 <= reading["temperature"] <= 80)
            self.assertTrue(0 <= reading["humidity"] <= 100)

    def test_sample_once_inserts_with_device_and_source(self) -> None:
        record = env.sample_once(self.session, sensor=env.MockSensor(), device_id=7, source="mock")
        self.assertIsNotNone(record.id)
        self.assertEqual(record.device_id, 7)
        self.assertEqual(record.source, "mock")
        self.assertTrue(0 <= record.humidity <= 100)

    def test_sample_once_upserts_same_key(self) -> None:
        fixed = datetime(2026, 12, 10, 10, 0, 0)
        with mock.patch.object(env, "_naive_utc_now", return_value=fixed):
            first = env.sample_once(self.session, sensor=env.MockSensor(), device_id=1, source="mock")
            second = env.sample_once(self.session, sensor=env.MockSensor(), device_id=1, source="mock")
        self.assertEqual(first.id, second.id)
        rows = self.session.scalars(select(EnvironmentRecord)).all()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].recorded_at, fixed)

    def test_unknown_sensor_rejected(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            env.make_sensor("dht22", 1, 0x44)
        self.assertIn("不支持", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
