# -*- coding: utf-8 -*-
"""环境采样：SHT31（I²C）/ BME280 / mock，落到 environment_records。

设计口径：
- 采样线程与 Web 进程同生命周期，配置 `environment.enabled: false` 时完全不启动；
- 采样失败只记日志，不拖垮服务（田里传感器掉线是常态）；
- 时间统一 naive UTC，与全库一致；同一 (device_id, recorded_at) 重复采样做 upsert，
  不新增行（与 POST /api/environment 的语义一致）。
"""
from __future__ import annotations

import math
import random
import threading
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EnvironmentRecord

_MAX_LIMIT_TEMP = (-40.0, 80.0)
_MAX_LIMIT_HUM = (0.0, 100.0)


def _naive_utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class MockSensor:
    """无硬件时的确定性近似：正弦 + 小抖动，低温高湿、午间偏干。"""

    def __init__(self) -> None:
        self._t0 = time.time()

    def read(self) -> dict[str, float]:
        hours = (time.time() - self._t0) / 3600.0
        temp = 23.5 + 3.2 * math.sin(hours * math.pi / 12) + random.uniform(-0.3, 0.3)
        hum = 62.0 - 9.0 * math.sin(hours * math.pi / 12) + random.uniform(-1.2, 1.2)
        return {"temperature": round(temp, 2), "humidity": round(hum, 2)}


class SHT31Sensor:
    """SHT31-D：0x44/0x45，命令 0x2400 单次高重复度测量。"""

    def __init__(self, bus: int = 1, address: int = 0x44) -> None:
        self.bus = bus
        self.address = address

    def read(self) -> dict[str, float]:
        try:
            from smbus2 import SMBus  # type: ignore
        except ImportError as exc:  # pragma: no cover - 无库时给出可执行提示
            raise RuntimeError("缺少 smbus2：pip install smbus2（或把 sensor 设为 mock）") from exc
        with SMBus(self.bus) as smb:
            smb.write_i2c_block_data(self.address, 0x24, [0x00])
            time.sleep(0.02)
            raw = smb.read_i2c_block_data(self.address, 0x00, 6)
        temp_raw = (raw[0] << 8) | raw[1]
        hum_raw = (raw[3] << 8) | raw[4]
        return {
            "temperature": round(-45 + 175 * temp_raw / 65535.0, 2),
            "humidity": round(100 * hum_raw / 65535.0, 2),
        }


def make_sensor(name: str, bus: int, address: int):
    kind = (name or "mock").strip().lower()
    if kind == "mock":
        return MockSensor()
    if kind in {"sht31", "bme280"}:
        # BME280 读数需补偿算法，这里仅复用 SHT31 路径做占位，真机前替换。
        return SHT31Sensor(bus=bus, address=address)
    raise ValueError(f"不支持的传感器：{name}")


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def sample_once(
    session: Session,
    *,
    sensor: Any,
    device_id: int | None,
    source: str,
) -> EnvironmentRecord:
    """读一次并写库；同 (device_id, recorded_at) 已存在则更新，不新增行。"""
    reading = sensor.read()
    temperature = _clamp(float(reading["temperature"]), *_MAX_LIMIT_TEMP)
    humidity = _clamp(float(reading["humidity"]), *_MAX_LIMIT_HUM)
    recorded_at = _naive_utc_now()

    record = session.scalars(
        select(EnvironmentRecord).where(
            EnvironmentRecord.device_id == device_id,
            EnvironmentRecord.recorded_at == recorded_at,
        )
    ).first()
    if record is None:
        record = EnvironmentRecord(device_id=device_id, recorded_at=recorded_at)
        session.add(record)
    record.temperature = temperature
    record.humidity = humidity
    record.pressure = reading.get("pressure")
    record.source = source
    session.commit()
    session.refresh(record)
    return record


class EnvironmentSampler:
    """后台采样线程：start() 起、stop() 收尾；异常只记日志。"""

    def __init__(self, settings: Any, session_factory: Any) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.sensor = make_sensor(
            settings.environment.sensor,
            settings.environment.i2c_bus,
            settings.environment.address,
        )

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="env-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def _run(self) -> None:
        import logging

        logger = logging.getLogger(__name__)
        interval = max(5, int(self.settings.environment.sample_interval_s))
        device_id = getattr(self.settings.environment, "device_id", None)
        source = self.settings.environment.sensor
        while not self._stop.is_set():
            try:
                session = self.session_factory()()
                try:
                    record = sample_once(
                        session, sensor=self.sensor, device_id=device_id, source=source
                    )
                    logger.debug(
                        "环境采样 %s: %.2f℃ / %.2f%%",
                        record.recorded_at,
                        record.temperature,
                        record.humidity,
                    )
                finally:
                    session.close()
            except Exception as exc:  # noqa: BLE001 - 采样失败不能拖垮服务
                logger.warning("环境采样失败：%s", exc)
            self._stop.wait(interval)
