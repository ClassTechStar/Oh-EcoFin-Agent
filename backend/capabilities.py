"""三端能力矩阵（深度优化 §9）。

哪些能力在「浏览器 / Windows 桌面 / Android」上可用、以什么形态可用，只在这里声明一次：
README 能力表、`/api/capabilities`、诊断包与 `scripts/verify_capability_matrix.py` 都以本模块为准。

- `matrix()`：声明矩阵（即方案 §9 的表，面向用户的承诺）。
- `resolve(end, runtime)`：结合运行时事实得到某一端的实际能力。声明矩阵描述的是产品形态；
  源码运行的桌面端、非 Windows 开发机等场景会被诚实降级（例如「跳转 Release」而非一键安装），
  界面与诊断包一律读 `resolve` 的结果，不读声明值。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from typing import Any

from backend.platform import is_android

BROWSER = "browser"
DESKTOP = "desktop"
ANDROID = "android"
ENDS: tuple[str, ...] = (BROWSER, DESKTOP, ANDROID)
END_LABELS = {BROWSER: "浏览器", DESKTOP: "Windows 桌面", ANDROID: "Android"}

#: 支持状态
YES = "yes"
NEEDS_KEY = "needs_key"
OPTIONAL_KEY = "optional_key"
NO = "no"
SUPPORT_LABELS = {YES: "✓", NEEDS_KEY: "需 Key", OPTIONAL_KEY: "可选 Key", NO: "✗"}

#: 可用形态
MODE_STDIO = "stdio"
MODE_INSTALLER = "installer"
MODE_SYSTEM_INSTALLER = "system_installer"
MODE_RELEASE_PAGE = "release_page"
MODE_LABELS = {
    MODE_STDIO: "✓",
    MODE_INSTALLER: "下载+校验+覆盖安装",
    MODE_SYSTEM_INSTALLER: "下载+校验+系统安装器",
    MODE_RELEASE_PAGE: "跳转 Release",
}

#: 能力标识
DEMO_CASSETTE = "demo_cassette"
LLM_AGENT = "llm_agent"
HITHINK_FALLBACK = "hithink_fallback"
MCP_STDIO = "mcp_stdio"
APP_UPDATE = "app_update"
WIN_CREDMAN = "windows_credential_manager"


@dataclass(frozen=True)
class CapabilityCell:
    """矩阵中的一个格子：支持状态 + 形态 + 补充说明。"""

    support: str
    mode: str = ""
    note: str = ""

    @property
    def available(self) -> bool:
        return self.support in (YES, NEEDS_KEY, OPTIONAL_KEY)

    @property
    def text(self) -> str:
        """方案表中的单元格文案。"""
        base = MODE_LABELS.get(self.mode, SUPPORT_LABELS[self.support])
        return f"{base}（{self.note}）" if self.note else base

    def to_dict(self) -> dict[str, Any]:
        return {"support": self.support, "mode": self.mode, "note": self.note,
                "available": self.available, "text": self.text}


@dataclass(frozen=True)
class Capability:
    id: str
    label: str
    cells: dict[str, CapabilityCell] = field(default_factory=dict)

    def cell(self, end: str) -> CapabilityCell:
        if end not in ENDS:
            raise ValueError(f"未知的端：{end!r}（可选：{'/'.join(ENDS)}）")
        return self.cells[end]

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label,
                "cells": {end: self.cells[end].to_dict() for end in ENDS}}


def _all(cell: CapabilityCell) -> dict[str, CapabilityCell]:
    return dict.fromkeys(ENDS, cell)


#: 声明矩阵（方案 §9 表）。顺序即展示顺序。
CAPABILITIES: tuple[Capability, ...] = (
    Capability(DEMO_CASSETTE, "DEMO 卡带", _all(CapabilityCell(YES))),
    Capability(LLM_AGENT, "LLM 智能体", {
        BROWSER: CapabilityCell(NEEDS_KEY),
        DESKTOP: CapabilityCell(NEEDS_KEY),
        ANDROID: CapabilityCell(NEEDS_KEY, note="冷启动后"),
    }),
    Capability(HITHINK_FALLBACK, "同花顺兜底", _all(CapabilityCell(OPTIONAL_KEY))),
    Capability(MCP_STDIO, "MCP stdio", {
        BROWSER: CapabilityCell(NO),
        DESKTOP: CapabilityCell(YES, mode=MODE_STDIO),
        ANDROID: CapabilityCell(NO),
    }),
    Capability(APP_UPDATE, "应用内更新", {
        BROWSER: CapabilityCell(YES, mode=MODE_RELEASE_PAGE),
        DESKTOP: CapabilityCell(YES, mode=MODE_INSTALLER),
        ANDROID: CapabilityCell(YES, mode=MODE_SYSTEM_INSTALLER),
    }),
    Capability(WIN_CREDMAN, "Windows 凭据管理器", {
        BROWSER: CapabilityCell(NO),
        DESKTOP: CapabilityCell(YES),
        ANDROID: CapabilityCell(NO),
    }),
)
BY_ID: dict[str, Capability] = {cap.id: cap for cap in CAPABILITIES}


def matrix() -> list[dict[str, Any]]:
    """声明矩阵（方案 §9 表），供接口、README 对拍与诊断包使用。"""
    return [cap.to_dict() for cap in CAPABILITIES]


@dataclass(frozen=True)
class RuntimeFacts:
    """后端进程的运行时事实（`resolve` 的输入；不在此处 import 应用层，便于单测）。"""

    platform: str = DESKTOP            # 后端所在平台：desktop | android
    packaged: bool = False             # 是否安装包形态（PyInstaller frozen）
    os_name: str = os.name             # nt | posix
    update_supported: bool = False     # 当前后端能否自行下载并安装更新


def current_runtime(*, update_supported: bool) -> RuntimeFacts:
    return RuntimeFacts(
        platform=ANDROID if is_android() else DESKTOP,
        packaged=bool(getattr(sys, "frozen", False)),
        os_name=os.name,
        update_supported=bool(update_supported),
    )


def resolve(end: str, runtime: RuntimeFacts) -> dict[str, CapabilityCell]:
    """某一端在给定运行时事实下的实际能力。

    与声明矩阵的差异（诚实降级）：
    - 应用内更新：桌面端只有安装包形态且后端支持安装时才是一键覆盖安装，否则跳转 Release；
      Android 的系统安装器更新依赖后端确实运行在 Android 上。
    - MCP stdio：是后端所在机器上的本地 stdio 进程，只有桌面端可用，且后端不能跑在 Android 上。
    - Windows 凭据管理器：桌面端且操作系统为 Windows。
    """
    if end not in ENDS:
        raise ValueError(f"未知的端：{end!r}（可选：{'/'.join(ENDS)}）")
    resolved = {cap.id: cap.cell(end) for cap in CAPABILITIES}

    if end == DESKTOP:
        declared = resolved[APP_UPDATE]
        if declared.mode == MODE_INSTALLER and not (runtime.packaged and runtime.update_supported):
            resolved[APP_UPDATE] = CapabilityCell(
                YES, mode=MODE_RELEASE_PAGE, note="源码运行形态：手动下载安装包")
        if runtime.platform != DESKTOP:
            resolved[APP_UPDATE] = CapabilityCell(NO, note="后端未运行在桌面环境")
            resolved[MCP_STDIO] = CapabilityCell(NO, note="后端未运行在桌面环境")
    elif end == ANDROID and runtime.platform != ANDROID:
        resolved[APP_UPDATE] = CapabilityCell(NO, note="需 Android 原生壳")

    if end == DESKTOP and runtime.os_name != "nt":
        resolved[WIN_CREDMAN] = CapabilityCell(NO, note="仅 Windows")

    return resolved


def capability_payload(runtime: RuntimeFacts) -> dict[str, Any]:
    """`/api/capabilities` 响应体：声明矩阵 + 各端在本运行时下的实际能力。"""
    return {
        "ends": {end: {cid: cell.to_dict() for cid, cell in resolve(end, runtime).items()}
                 for end in ENDS},
        "end_labels": END_LABELS,
        "matrix": matrix(),
        "runtime": {
            "platform": runtime.platform, "packaged": runtime.packaged,
            "os_name": runtime.os_name, "update_supported": runtime.update_supported,
        },
    }
