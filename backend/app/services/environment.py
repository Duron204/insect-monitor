# -*- coding: utf-8 -*-
"""环境采样：SHT31（I²C）/ mock，落到 environment_records（BME280 尚未实现）。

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

from app.models import Device, EnvironmentRecord

_MAX_LIMIT_TEMP = (-40.0, 80.0)
_MAX_LIMIT_HUM = (0.0, 100.0)


def _naive_utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _crc8(data: bytes | list[int]) -> int:
    """SHT3x 数据 CRC-8：多项式 0x31、初值 0xFF（datasheet §4.12）。"""
    crc = 0xFF
    for byte in data:
        crc ^= int(byte) & 0xFF
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def _decode_sht31(raw: bytes | list[int]) -> dict[str, float]:
    """把 SHT31 的 6 字节读数（温度 2 + CRC + 湿度 2 + CRC）解码成物理量。"""
    data = bytes(raw)
    if len(data) < 6:
        raise ValueError(f"SHT31 读数长度不足：{len(data)} 字节（应为 6）")
    for offset in (0, 3):
        if _crc8(data[offset : offset + 2]) != data[offset + 2]:
            raise ValueError("SHT31 CRC 校验失败（读数受干扰，丢弃本次采样）")
    temp_raw = (data[0] << 8) | data[1]
    hum_raw = (data[3] << 8) | data[4]
    return {
        "temperature": round(-45 + 175 * temp_raw / 65535.0, 2),
        "humidity": round(100 * hum_raw / 65535.0, 2),
    }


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
    """SHT31-D：0x44/0x45，命令 0x2400 单次高重复度测量（无时钟拉伸）。

    读取必须是一次**纯 I²C 读**（不带寄存器字节）：`SMBus.read_i2c_block_data`
    会先写一个命令字节，对刚完成转换的 SHT31 来说是非法命令。这里用 `i2c_rdwr`
    原始消息：先写 2 字节命令，等转换完成，再直接读 6 字节并校验 CRC。
    """

    def __init__(self, bus: int = 1, address: int = 0x44) -> None:
        self.bus = bus
        self.address = address

    def read(self) -> dict[str, float]:
        try:
            from smbus2 import SMBus, i2c_msg  # type: ignore
        except ImportError as exc:  # pragma: no cover - 无库时给出可执行提示
            raise RuntimeError("缺少 smbus2：pip install smbus2（或把 sensor 设为 mock）") from exc
        with SMBus(self.bus) as smb:
            smb.i2c_rdwr(i2c_msg.write(self.address, [0x24, 0x00]))
            time.sleep(0.02)
            reply = i2c_msg.read(self.address, 6)
            smb.i2c_rdwr(reply)
            raw = bytes(list(reply))
        return _decode_sht31(raw)


def make_sensor(name: str, bus: int, address: int):
    kind = (name or "mock").strip().lower()
    if kind == "mock":
        return MockSensor()
    if kind == "sht31":
        return SHT31Sensor(bus=bus, address=address)
    if kind == "bme280":
        # 以前这里静默复用 SHT31 的读法（寄存器/换算都不同，读出来是错的）。
        # 宁可启动时明确报错，也不要让面板显示一组看起来正常的假数字。
        raise ValueError("不支持的传感器：bme280（驱动尚未实现，请使用 sht31 或 mock）")
    raise ValueError(f"不支持的传感器：{name}")


def resolve_device_id(session: Session, configured: int | None) -> int | None:
    """配置的 device_id 在库里不存在时退化为 None（无归属），避免外键失败。

    新装系统里 devices 表可能还没有 1 号设备（`environment.device_id` 默认 1）；
    环境采样不该因为归属不存在就每轮都抛 IntegrityError 而永远采不进去。
    """
    if configured is None:
        return None
    return configured if session.get(Device, configured) is not None else None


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
        configured_device_id = getattr(self.settings.environment, "device_id", None)
        source = self.settings.environment.sensor
        warned_missing_device = False
        while not self._stop.is_set():
            try:
                session = self.session_factory()()
                try:
                    device_id = resolve_device_id(session, configured_device_id)
                    if (
                        configured_device_id is not None
                        and device_id is None
                        and not warned_missing_device
                    ):
                        logger.warning(
                            "environment.device_id=%s 在 devices 表中不存在，"
                            "环境采样先以无归属设备（device_id=NULL）记录",
                            configured_device_id,
                        )
                        warned_missing_device = True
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
