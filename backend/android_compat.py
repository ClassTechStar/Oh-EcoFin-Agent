"""Android（Chaquopy）形态的 pydantic v2→v1 兼容层。

背景：pydantic v2 的核心 pydantic-core 是 Rust 扩展，无 Android 构建；
pydantic v1.10 为纯 Python，Chaquopy 可用。本模块在**任何 backend 模块
import pydantic 之前**完成三件事：

1. ModelMetaclass.__new__ 拦截：类体里的 `model_config = ConfigDict(...)`
   （dict）→ v1 原生 Config 类（extra / populate_by_name / env_*）；
2. v2 方法补丁：model_dump / model_dump_json / model_validate /
   model_validate_json / model_copy；ConfigDict / SettingsConfigDict /
   field_validator / model_validator(mode="after") 符号；
3. pydantic.VERSION 伪装 1.10 → fastapi 自动走 v1 codepath。

必须在 patch 后才 import backend.*（见 android_backend_entry.run_server）。
桌面平台不调用本模块（pip 锁 pydantic 2.12.4，行为不变）。
"""

from __future__ import annotations

import pydantic
from pydantic import BaseModel as V1BaseModel

_CFG_KEY_MAP = {
    "populate_by_name": "allow_population_by_field_name",
}


def _fix_field_constraints(namespace: dict) -> None:
    """v2 的 list 字段用 min_length/max_length，v1 的 list 用 min_items/max_items。

    在 ModelField.infer 之前按字段注解转换（backend 全部使用
    `from __future__ import annotations`，注解为字符串形式）。
    """
    anns = namespace.get("__annotations__") or {}
    for fname, ann in anns.items():
        field_info = namespace.get(fname)
        if field_info is None or not hasattr(field_info, "min_length"):
            continue
        ann_text = ann if isinstance(ann, str) else str(ann)
        if not ann_text.lstrip().startswith(("list", "set", "tuple", "frozenset")):
            continue
        if field_info.min_length is not None:
            field_info.min_items = field_info.min_length
            field_info.min_length = None
        if field_info.max_length is not None:
            field_info.max_items = field_info.max_length
            field_info.max_length = None


def _config_body(cfg: dict) -> dict:
    body: dict = {}
    for key, value in cfg.items():
        body[_CFG_KEY_MAP.get(key, key)] = value
    return body


def _patch_metaclass() -> None:
    metaclass = type(V1BaseModel)  # pydantic.main.ModelMetaclass
    orig_new = metaclass.__new__

    def _mm_new(mcs, name, bases, namespace, **kwargs):
        cfg = namespace.get("model_config")
        if isinstance(cfg, dict):
            namespace["Config"] = type("Config", (), _config_body(cfg))
            namespace.pop("model_config", None)
        _fix_field_constraints(namespace)
        return orig_new(mcs, name, bases, namespace, **kwargs)

    metaclass.__new__ = _mm_new


def _patch_base_model() -> None:
    def model_dump(self, *, by_alias: bool = False, exclude_none: bool = False,
                   exclude=None, include=None, mode: str = "python"):
        return self.dict(by_alias=by_alias, exclude_none=exclude_none,
                         exclude=exclude, include=include)

    def model_dump_json(self, *, by_alias: bool = False,
                        exclude_none: bool = False, indent=None,
                        exclude=None, include=None):
        return self.json(by_alias=by_alias, exclude_none=exclude_none,
                         exclude=exclude, include=include, indent=indent)

    @classmethod
    def model_validate(cls, obj):
        return cls.parse_obj(obj)

    @classmethod
    def model_validate_json(cls, raw: str):
        return cls.parse_raw(raw)

    def model_copy(self, *, update: dict | None = None, deep: bool = False):
        return self.copy(update=update, deep=deep)

    V1BaseModel.model_dump = model_dump
    V1BaseModel.model_dump_json = model_dump_json
    V1BaseModel.model_validate = classmethod(model_validate)
    V1BaseModel.model_validate_json = classmethod(model_validate_json)
    V1BaseModel.model_copy = model_copy


class _V2FieldInfo:
    """v2 field_validator 的 info 形参替身：data = v1 values（已验证兄弟字段）。"""

    __slots__ = ("data", "field_name", "context", "config")

    def __init__(self, data, field_name=None):
        self.data = data if isinstance(data, dict) else {}
        self.field_name = field_name
        self.context = None
        self.config = None


def _patch_symbols() -> None:
    import inspect

    pydantic.ConfigDict = dict
    pydantic.SettingsConfigDict = dict

    def field_validator(*fields, **kwargs):
        """v2 field_validator：签名自动适配 v1 validator。

        项目内 validator 均为 (cls, v) 签名；(cls, v, info) 的 v2 签名
        由包装层传 _V2FieldInfo(values)。注意：fn 可能是 @classmethod
        包装对象（Python 3.12 对其 inspect.signature 会抛 TypeError），
        必须先解包 __func__ 再探测签名。
        """
        def deco(fn):
            func = getattr(fn, "__func__", fn)
            params = list(inspect.signature(func).parameters)
            if "info" in params:
                def _with_info(cls, value, values=None, config=None, field=None):
                    name = getattr(field, "name", None)
                    return func(cls, value, _V2FieldInfo(values, name))
                return pydantic.validator(*fields, allow_reuse=True)(_with_info)
            return pydantic.validator(*fields, allow_reuse=True)(func)
        return deco

    pydantic.field_validator = field_validator

    def model_validator(mode: str = "after"):
        """v2 model_validator(mode='after') → v1 root_validator 包装。"""
        def deco(fn):
            from pydantic import root_validator

            @root_validator(allow_reuse=True, skip_on_failure=True)
            @classmethod
            def _wrap(cls, values):  # noqa: N805
                if getattr(pydantic, "_oh_in_root_validator", False):
                    return values
                pydantic._oh_in_root_validator = True  # type: ignore[attr-defined]
                try:
                    inst = cls(**values)
                    result = fn(inst)
                    if result is None:
                        return values
                    if hasattr(result, "dict"):
                        return result.dict()
                    return values
                finally:
                    pydantic._oh_in_root_validator = False  # type: ignore[attr-defined]

            return _wrap

        return deco

    pydantic.model_validator = model_validator


def apply_pydantic_v2_compat() -> None:
    """幂等调用：把 pydantic v1 真包补丁成项目使用的 v2 API 面。"""
    if getattr(pydantic, "_oh_ecofin_v2_compat", False):
        return
    _patch_metaclass()
    _patch_base_model()
    _patch_symbols()
    # fastapi 0.118 读取 pydantic.VERSION 选择 codepath：v1 → 走 v1 分支
    pydantic.VERSION = "1.10.19"
    pydantic._oh_ecofin_v2_compat = True  # type: ignore[attr-defined]
