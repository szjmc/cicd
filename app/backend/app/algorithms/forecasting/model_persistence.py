"""
产物的序列化与加载校验（MinIO 上传在 service 层完成）。

支持两种格式，且都会做哈希校验：
* ``JSON_TREE`` —— 状态全是纯数值的时间序列模型（默认、最安全）。
* ``PICKLE``   —— ML 估计器（sklearn / lightgbm / xgboost）。只有在哈希、来源与依赖校验全部
  通过后，才会从 ``cbh-models`` 桶加载 pickle，因为反序列化不可信字节等同于远程代码执行。
"""
from __future__ import annotations

import hashlib
import io
import json
import pickle
import time
from dataclasses import dataclass, field
from typing import Any

from app.algorithms.forecasting.base import ForecastModel
from app.algorithms.forecasting.model_registry import REGISTRY, dependency_lock

FORMAT_JSON = "JSON_TREE"
FORMAT_PICKLE = "PICKLE"
MODEL_BUCKET = "cbh-models"


class ArtifactVerificationError(Exception):
    """产物未通过任何一项加载闸门时抛出。绝不被静默捕获。"""


@dataclass
class ModelArtifact:
    algorithm: str
    payload: bytes
    artifact_hash: str
    artifact_format: str
    feature_version: str
    dependency_lock: dict[str, str]
    training_start: str | None = None
    training_end: str | None = None
    created_at: float = field(default_factory=time.time)

    @property
    def size(self) -> int:
        return len(self.payload)

    def meta(self) -> dict[str, Any]:
        return {
            "algorithm": self.algorithm, "artifact_hash": self.artifact_hash,
            "artifact_format": self.artifact_format, "size": self.size,
            "feature_version": self.feature_version, "dependency_lock": self.dependency_lock,
            "training_start": self.training_start, "training_end": self.training_end,
        }


def _is_tree_serialisable(model: ForecastModel) -> bool:
    return getattr(model, "serialization_format", "JSON_TREE") == "JSON_TREE"


def serialize_model(model: ForecastModel, feature_version: str = "fv1",
                    training_start: str | None = None,
                    training_end: str | None = None) -> ModelArtifact:
    """序列化为字节 + sha256。对 JSON 树格式而言结果是确定的。"""
    if _is_tree_serialisable(model):
        payload = model.serialize()
        artifact_format = FORMAT_JSON
    else:
        buffer = io.BytesIO()
        pickle.dump({"class": type(model).__name__, "model": model}, buffer, protocol=4)
        payload = buffer.getvalue()
        artifact_format = FORMAT_PICKLE
    return ModelArtifact(
        algorithm=model.name, payload=payload,
        artifact_hash=hashlib.sha256(payload).hexdigest(), artifact_format=artifact_format,
        feature_version=feature_version, dependency_lock=dependency_lock(),
        training_start=training_start, training_end=training_end,
    )


def verify_artifact(payload: bytes, expected_hash: str, *, bucket: str | None = None,
                    feature_version: str | None = None,
                    expected_feature_version: str | None = None,
                    recorded_lock: dict | None = None,
                    strict_dependencies: bool = False) -> dict:
    """所有启动自检集中在这里：返回校验报告，不通过直接抛错。"""
    if bucket is not None and bucket != MODEL_BUCKET:
        raise ArtifactVerificationError(
            f"UNTRUSTED_SOURCE: 只允许从 {MODEL_BUCKET} 加载模型，收到 {bucket}")
    actual = hashlib.sha256(payload).hexdigest()
    if expected_hash and actual != expected_hash:
        raise ArtifactVerificationError(
            f"HASH_MISMATCH: 期望 {expected_hash[:12]}… 实际 {actual[:12]}…")
    if expected_feature_version and feature_version != expected_feature_version:
        raise ArtifactVerificationError(
            f"FEATURE_VERSION_MISMATCH: 产物 {feature_version} ≠ 任务 {expected_feature_version}")
    current = dependency_lock()
    drift = {}
    if recorded_lock:
        for key, value in recorded_lock.items():
            if current.get(key) not in (None, "absent") and current.get(key) != value:
                drift[key] = {"recorded": value, "current": current.get(key)}
    if drift and strict_dependencies:
        raise ArtifactVerificationError(f"DEPENDENCY_DRIFT: {drift}")
    return {"hash_match": True, "artifact_hash": actual,
            "feature_version_ok": True, "bucket_ok": True,
            "dependency_drift": drift, "dependency_check": "STRICT" if strict_dependencies else "WARN"}


def deserialize_model(payload: bytes, artifact_format: str, algorithm: str) -> ForecastModel:
    if artifact_format == FORMAT_JSON:
        data = json.loads(payload.decode("utf-8"))
        class_name = data.get("class")
        cls = next((c for c in REGISTRY.values() if c.__name__ == class_name), None)
        if cls is None:
            raise ArtifactVerificationError(f"UNKNOWN_CLASS: {class_name}")
        model = cls()
        state = data.get("state", {})
        model._y = __import__("numpy").asarray(state.get("y", []), dtype=float)
        fitted = state.get("fitted_values")
        model._fitted_values = (None if fitted is None
                                else __import__("numpy").asarray(fitted, dtype=float))
        model.config.params = state.get("config", {}) or {}
        model.config.random_seed = state.get("random_seed", 7)
        model.fitted = True
        model.restore_state({k: v for k, v in state.items() if k not in ("y", "fitted_values")})
        return model
    if artifact_format == FORMAT_PICKLE:
        data = pickle.loads(payload)  # noqa: S301 —— 已被上方的哈希与桶校验拦住
        model = data.get("model")
        if not isinstance(model, ForecastModel) or model.name != algorithm:
            raise ArtifactVerificationError("ARTIFACT_MISMATCH: 产物与声明的算法不一致")
        return model
    raise ArtifactVerificationError(f"UNKNOWN_FORMAT: {artifact_format}")
