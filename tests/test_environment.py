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

try:  # 3.9 环境里不一定装了 pytest；缺 pytest 时本文件仍可用 unittest 跑
    import pytest
except ImportError:  # pragma: no cover
    pytest = None  # type: ignore[assignment]

if pytest is not None and sys.version_info < (3, 10):  # pragma: no cover
    pytest.skip("需要 Python 3.10+（SQLAlchemy 2 的联合类型注解）", allow_module_level=True)

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.models import Base, Device, EnvironmentRecord  # noqa: E402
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

    def test_bme280_rejected_explicitly(self) -> None:
        # 以前 bme280 静默复用 SHT31 读法（协议不同、读数是错的）；现在必须显式拒绝
        with self.assertRaises(ValueError) as ctx:
            env.make_sensor("bme280", 1, 0x76)
        self.assertIn("不支持", str(ctx.exception))

    def test_sht31_crc_and_decode(self) -> None:
        # 温度原始值 0x619A、湿度原始值 0x5E4E，CRC 由 SHT3x 多项式 0x31/初值 0xFF 算出
        raw = [0x61, 0x9A, 0xC2, 0x5E, 0x4E, 0x29]
        reading = env._decode_sht31(raw)
        self.assertAlmostEqual(reading["temperature"], 21.72, places=2)
        self.assertAlmostEqual(reading["humidity"], 36.84, places=2)

    def test_sht31_bad_crc_rejected(self) -> None:
        raw = [0x61, 0x9A, 0x00, 0x5E, 0x4E, 0x29]  # 温度 CRC 被改坏
        with self.assertRaises(ValueError) as ctx:
            env._decode_sht31(raw)
        self.assertIn("CRC", str(ctx.exception))

    def test_resolve_device_id_falls_back_to_null_when_missing(self) -> None:
        # 新装库里没有 1 号设备：不能直接拿配置的 1 去插（会触发外键约束失败）
        self.assertIsNone(env.resolve_device_id(self.session, 1))
        device = Device(hardware_id="hw-env-test", name="env", status="active")
        self.session.add(device)
        self.session.commit()
        self.assertEqual(env.resolve_device_id(self.session, device.id), device.id)
        self.assertIsNone(env.resolve_device_id(self.session, None))


if __name__ == "__main__":
    unittest.main()
