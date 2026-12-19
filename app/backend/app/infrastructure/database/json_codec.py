"""JSON 列的序列化口径（三个引擎共用一份）。

为什么单独抽出来：金额列改成 ``Numeric`` 之后，从库里取回的是 ``Decimal``，
把它再塞回 JSON 列（快照/计算过程/事件 payload）时，标准 ``json.dumps`` 会抛
``TypeError: Object of type Decimal is not JSON serializable``。单库引擎早就用
``default=str`` 兜住了，但双库的两个引擎（MySQL 业务库、PG 分析库）各自
``create_engine`` 时漏了同一个参数 —— 单库跑得通、双库一跑就 500。

口径：``Decimal`` 转字符串保留精度（不转 float，避免又引入二进制浮点尾差）；
``date`` / ``datetime`` / ``Decimal`` 之外的对象同样转字符串。
"""
from __future__ import annotations

import json
from datetime import date, datetime, time
from decimal import Decimal


def json_default(obj):
    """JSON 兜底编码：Decimal 用字符串保精度，时间用 ISO 字符串。"""
    if isinstance(obj, Decimal):
        return format(obj, "f")
    if isinstance(obj, (datetime, date, time)):
        return obj.isoformat()
    if isinstance(obj, (bytes, bytearray)):
        return obj.decode("utf-8", "replace")
    return str(obj)


def json_serializer(obj) -> str:
    """给 ``create_engine(json_serializer=...)`` 用的序列化函数。"""
    return json.dumps(obj, ensure_ascii=False, default=json_default)
