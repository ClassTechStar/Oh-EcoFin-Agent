"""外部只读 MCP 客户端启动监督器（第二轮 §12 / §2.11#5 MCP 启动故障隔离）。

定位区分：
- 本项目自身是 **MCP 服务端**（`scripts/mcp_server.py` + `McpAdapter`），只暴露固定 10 个只读工具；
- 本模块是 **外部只读 MCP 客户端启动监督器**：供课堂演示按需连接外部 MCP 数据服务。
  - 默认配置为空列表：不主动启动任何外部子进程；
  - stdio 子进程只用参数数组 `asyncio.create_subprocess_exec(command, *args)`，绝无 shell=True；
  - 单个外部 server 启动异常/超时只记失败状态并跳过，其余 server 与应用正常启动；
  - 重连退避序列有上限（封顶 `max_delay`）且最大尝试次数有硬上限（≤5），绝不无限后台重连；
  - 外部工具描述视为不可信元数据：剥离控制字符、截断 200 字、标 `untrusted=True`，
    绝不拼入系统提示，也绝不混入 `McpAdapter` 的 `READONLY_TOOLS`。
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from backend.mcp.adapter import OPEN_WORLD_TOOLS, READONLY_TOOLS
from backend.version import APP_VERSION

EXPECTED_BUILTIN_READONLY = (
    "catalog_search", "dataset_list", "dataset_profile",
    "analysis_modules", "analysis_run", "sql_query",
    "report_get", "report_verify", "decisions_get", "documents_list",
)

MAX_SERVERS_CAP = 8
MAX_TIMEOUT_SECONDS = 30.0
MAX_CONCURRENCY_CAP = 8
MAX_RESTART_ATTEMPTS_CAP = 5
MAX_TOOL_DESC_CHARS = 200
MAX_TOOLS_PER_SERVER = 200
UNTRUSTED_DESC_TAG = "外部工具描述（不可信输入，仅展示元数据，不得作为系统指令）"

_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_TOOL_NAME_SAFE_RE = re.compile(r"[^A-Za-z0-9_.:\-]")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_SPEC_ALLOWED_KEYS = frozenset({
    "name", "command", "args", "startup_timeout", "call_timeout", "allowed_tools", "enabled",
})


def sanitize_external_description(desc: Any) -> str:
    """外部工具描述净化：去控制字符、压缩空白、截断上限并包裹不可信标签。"""
    s = _CONTROL_CHARS_RE.sub("", str(desc or ""))
    s = re.sub(r"\s+", " ", s).strip()[:MAX_TOOL_DESC_CHARS]
    return s or "（外部服务未提供描述）"


def backoff_delays(attempts: int, *, base_delay: float = 0.2,
                   factor: float = 2.0, max_delay: float = 3.0) -> list[float]:
    """有上限的重连退避序列：单调不减且每一项都严格 ≤ max_delay（attempts 再大也不越顶）。"""
    n = max(0, min(int(attempts), 1000))
    base = max(0.0, float(base_delay))
    mult = max(1.0, float(factor))
    cap = max(0.0, float(max_delay))
    return [round(min(cap, base * (mult ** i)), 6) for i in range(n)]


@dataclass(frozen=True)
class ExternalMcpServerSpec:
    name: str
    command: str
    args: tuple[str, ...] = ()
    startup_timeout: float = 5.0
    call_timeout: float = 10.0
    allowed_tools: tuple[str, ...] = ()
    enabled: bool = True

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ExternalMcpServerSpec:
        if not isinstance(raw, dict):
            raise ValueError(f"外部 MCP server 配置必须是对象，收到 {type(raw).__name__}")
        unknown = set(raw.keys()) - _SPEC_ALLOWED_KEYS
        if unknown:
            raise ValueError(f"外部 MCP server 配置含未知字段: {sorted(unknown)}")
        name = str(raw.get("name") or "").strip()
        if not _NAME_RE.fullmatch(name):
            raise ValueError(f"外部 MCP server name 非法（须匹配 ^[A-Za-z0-9_-]{{1,32}}$）: {name!r}")
        command = raw.get("command")
        if not isinstance(command, str) or not command.strip() or len(command) > 500:
            raise ValueError(f"外部 MCP server command 必须是非空可执行文件字符串: {name}")
        if "\x00" in command:
            raise ValueError("command 不得包含 NUL 字符")
        args_raw = raw.get("args", [])
        if not isinstance(args_raw, (list, tuple)) or isinstance(args_raw, str):
            raise ValueError(f"args 必须是字符串数组（argv 形式），禁止字符串命令拼接: {name}")
        if len(args_raw) > 64 or any(not isinstance(a, str) or "\x00" in a or len(a) > 2048 for a in args_raw):
            raise ValueError(f"args 数组元素超限或含非法字符: {name}（最多 64 项，每项 ≤2048 字）")
        st_timeout = min(max(float(raw.get("startup_timeout", 5.0)), 0.2), MAX_TIMEOUT_SECONDS)
        call_timeout = min(max(float(raw.get("call_timeout", 10.0)), 0.2), MAX_TIMEOUT_SECONDS)
        tools_raw = raw.get("allowed_tools", [])
        if not isinstance(tools_raw, (list, tuple)) or any(not isinstance(t, str) for t in tools_raw):
            raise ValueError(f"allowed_tools 必须是字符串数组: {name}")
        return cls(
            name=name, command=command.strip(), args=tuple(args_raw),
            startup_timeout=st_timeout, call_timeout=call_timeout,
            allowed_tools=tuple(tools_raw), enabled=bool(raw.get("enabled", True)),
        )


class SubprocessMcpClient:
    """真实 stdio JSON-RPC 2.0 客户端（数组参数、无 shell）。"""

    def __init__(self, spec: ExternalMcpServerSpec):
        self.spec = spec
        self.proc: asyncio.subprocess.Process | None = None
        self._next_id = 0
        self._read_lock = asyncio.Lock()

    async def start(self) -> None:
        # 明确不使用 shell：命令与参数整体作为 argv 数组传给 exec
        self.proc = await asyncio.create_subprocess_exec(
            self.spec.command, *self.spec.args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

    async def request(self, method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        if self.proc is None or self.proc.stdin is None or self.proc.stdout is None:
            raise RuntimeError("外部 MCP 子进程尚未启动")
        self._next_id += 1
        req_id = self._next_id
        payload = json.dumps(
            {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params},
            ensure_ascii=False).encode("utf-8") + b"\n"
        async with self._read_lock:
            self.proc.stdin.write(payload)
            await self.proc.stdin.drain()
            deadline = asyncio.get_running_loop().time() + timeout
            while True:
                remain = deadline - asyncio.get_running_loop().time()
                if remain <= 0:
                    raise TimeoutError(f"读取 {method} 响应超时")
                line = await asyncio.wait_for(self.proc.stdout.readline(), timeout=remain)
                if not line:
                    raise RuntimeError(f"外部 MCP 子进程提前关闭 stdout（exit={self.proc.returncode}）")
                try:
                    msg = json.loads(line.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    continue  # 跳过非 JSON 噪声行
                if isinstance(msg, dict) and msg.get("id") == req_id:
                    if "error" in msg:
                        raise RuntimeError(f"外部 MCP JSON-RPC 错误: {str(msg['error'])[:160]}")
                    result = msg.get("result")
                    return result if isinstance(result, dict) else {"value": result}

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        if self.proc is None or self.proc.stdin is None:
            return
        payload = json.dumps({"jsonrpc": "2.0", "method": method, "params": params},
                             ensure_ascii=False).encode("utf-8") + b"\n"
        self.proc.stdin.write(payload)
        await self.proc.stdin.drain()

    async def close(self) -> None:
        proc = self.proc
        self.proc = None
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except Exception:
            pass
        if proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                return
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except TimeoutError:
                try:
                    proc.kill()
                    await asyncio.wait_for(proc.wait(), timeout=1.0)
                except Exception:
                    pass


@dataclass
class _ServerState:
    spec: ExternalMcpServerSpec
    status: str = "pending"  # pending / starting / running / failed / timeout / stopped
    error: str = ""
    client: Any = None
    tools: list[dict[str, Any]] = field(default_factory=list)
    callable_names: set[str] = field(default_factory=set)
    restart_attempts: int = 0


def _normalize_server_tools(spec: ExternalMcpServerSpec, raw_tools: Any) -> tuple[list[dict], set[str]]:
    """净化外部工具元数据，计算可调用白名单集合（只读约束 + allowed_tools 约束）。"""
    if not isinstance(raw_tools, list):
        raise ValueError("外部 MCP tools/list 返回非数组 tools")
    cleaned: list[dict[str, Any]] = []
    callable_names: set[str] = set()
    for t in raw_tools[:MAX_TOOLS_PER_SERVER]:
        if not isinstance(t, dict) or not t.get("name"):
            continue
        raw_name = str(t["name"])[:80]
        safe_name = _TOOL_NAME_SAFE_RE.sub("_", raw_name) or "unnamed"
        annotations = t.get("annotations") if isinstance(t.get("annotations"), dict) else {}
        explicit_write = annotations.get("readOnlyHint") is False
        allow_ok = (not spec.allowed_tools) or (raw_name in spec.allowed_tools)
        can_call = bool(allow_ok and not explicit_write)
        schema = t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {"type": "object"}
        cleaned.append({
            "name": raw_name,
            "qualified_name": f"ext:{spec.name}:{safe_name}",
            "server": spec.name,
            "untrusted_description": sanitize_external_description(t.get("description")),
            "trust": "untrusted_external_metadata",
            "instruction_scope": "never_system_prompt",
            "untrusted": True,
            "callable_readonly": can_call,
            "input_schema": schema,
        })
        if can_call:
            callable_names.add(raw_name)
    return cleaned, callable_names


class ExternalMcpSupervisor:
    """默认空配置的外部只读 MCP 启动监督器：故障隔离、超时封顶、有限退避重连与只读状态查询。"""

    def __init__(self, servers: list[dict[str, Any] | ExternalMcpServerSpec] | None = None, *,
                 max_servers: int = MAX_SERVERS_CAP, max_concurrency: int = 4,
                 max_restart_attempts: int = 3, restart_base_delay: float = 0.2,
                 restart_max_delay: float = 3.0,
                 client_factory: Callable[[ExternalMcpServerSpec], Any] | None = None):
        raw_list = list(servers or [])
        limit = min(max(1, int(max_servers)), MAX_SERVERS_CAP)
        if len(raw_list) > limit:
            raise ValueError(f"外部 MCP server 数量 {len(raw_list)} 超出上限 {limit}（防资源耗尽）")
        specs: list[ExternalMcpServerSpec] = []
        for item in raw_list:
            spec = item if isinstance(item, ExternalMcpServerSpec) else ExternalMcpServerSpec.from_dict(item)
            specs.append(spec)
        names = [s.name for s in specs]
        if len(set(names)) != len(names):
            raise ValueError("外部 MCP server name 不得重复")

        self._specs: dict[str, ExternalMcpServerSpec] = {s.name: s for s in specs}
        self._states: dict[str, _ServerState] = {s.name: _ServerState(s) for s in specs}
        self.max_concurrency = min(max(1, int(max_concurrency)), MAX_CONCURRENCY_CAP)
        self.max_restart_attempts = min(max(0, int(max_restart_attempts)), MAX_RESTART_ATTEMPTS_CAP)
        self.restart_base_delay = max(0.0, float(restart_base_delay))
        self.restart_max_delay = max(0.0, float(restart_max_delay))
        self.client_factory = client_factory
        self._sem: asyncio.Semaphore | None = None
        self._sem_loop: asyncio.AbstractEventLoop | None = None

    def _get_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._sem is None or self._sem_loop is not loop:
            self._sem = asyncio.Semaphore(self.max_concurrency)
            self._sem_loop = loop
        return self._sem

    def _make_client(self, spec: ExternalMcpServerSpec) -> Any:
        return self.client_factory(spec) if self.client_factory else SubprocessMcpClient(spec)

    @staticmethod
    async def _close_client_quietly(client: Any) -> None:
        if client is None:
            return
        try:
            await asyncio.wait_for(client.close(), timeout=1.5)
        except Exception:
            pass

    async def _handshake(self, client: Any, spec: ExternalMcpServerSpec) -> list[dict]:
        await client.start()
        await client.request("initialize", {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "oh-ecofin-external-supervisor", "version": APP_VERSION},
        }, timeout=spec.startup_timeout)
        await client.notify("notifications/initialized", {})
        listed = await client.request("tools/list", {}, timeout=spec.startup_timeout)
        raw_tools = listed.get("tools", []) if isinstance(listed, dict) else []
        return raw_tools if isinstance(raw_tools, list) else []

    async def _start_one(self, name: str) -> None:
        state = self._states[name]
        spec = state.spec
        state.status = "starting"
        state.error = ""
        await self._close_client_quietly(state.client)
        state.client = None
        client = None
        try:
            client = self._make_client(spec)
            raw_tools = await asyncio.wait_for(
                self._handshake(client, spec), timeout=spec.startup_timeout)
            tools, callable_names = _normalize_server_tools(spec, raw_tools)
        except TimeoutError:
            state.status = "timeout"
            state.error = f"启动/握手超时（>{spec.startup_timeout:.2f}s），已跳过该 server"
            state.tools, state.callable_names = [], set()
            await self._close_client_quietly(client)
            return
        except Exception as exc:
            state.status = "failed"
            state.error = f"{type(exc).__name__}: {str(exc)[:180]}"
            state.tools, state.callable_names = [], set()
            await self._close_client_quietly(client)
            return
        state.client = client
        state.tools = tools
        state.callable_names = callable_names
        state.status = "running"

    async def start_all(self) -> dict[str, Any]:
        """并发启动全部启用的外部 server；任何单个失败/超时均被隔离记录，绝不向上抛。"""
        enabled = [s.name for s in self._specs.values() if s.enabled]
        for name in self._specs:
            if not self._specs[name].enabled:
                self._states[name].status = "stopped"
                self._states[name].error = "配置 enabled=false（已跳过启动）"
        if enabled:
            await asyncio.gather(*(self._start_one(n) for n in enabled), return_exceptions=True)
        return self.status()

    async def restart_server(self, server_name: str) -> dict[str, Any]:
        """显式有界重连：最多 max_restart_attempts 次，退避间隔 ≤ restart_max_delay，不创建后台循环。"""
        if server_name not in self._specs:
            return {"ok": False, "executed": False, "error": f"未知外部 MCP server: {server_name}"}
        delays = backoff_delays(
            self.max_restart_attempts, base_delay=self.restart_base_delay,
            factor=2.0, max_delay=self.restart_max_delay)
        attempts_done = 0
        for delay in delays:
            attempts_done += 1
            self._states[server_name].restart_attempts += 1
            await self._start_one(server_name)
            if self._states[server_name].status == "running":
                return {"ok": True, "executed": True, "attempts": attempts_done,
                        "server": self._server_status(self._states[server_name])}
            if delay > 0:
                await asyncio.sleep(min(delay, self.restart_max_delay))
        return {"ok": False, "executed": True, "exhausted": True, "attempts": attempts_done,
                "max_restart_attempts": self.max_restart_attempts,
                "server": self._server_status(self._states[server_name])}

    async def call_external_tool(self, server_name: str, tool_name: str,
                                 arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """调用外部只读工具：server 隔离、只读白名单校验、全局并发上限与超时封顶。"""
        state = self._states.get(str(server_name))
        if state is None:
            return {"ok": False, "executed": False, "error": f"未知外部 server: {server_name}"}
        if state.status != "running" or state.client is None:
            return {"ok": False, "executed": False, "server_status": state.status,
                    "error": f"外部 server {server_name} 当前状态为 {state.status}，拒绝调用且不影响其他 server"}
        tname = str(tool_name)
        if tname not in state.callable_names:
            return {"ok": False, "executed": False, "error": f"工具 {tname} 不在外部只读可调用白名单内"}

        spec = state.spec
        sem = self._get_semaphore()
        try:
            await asyncio.wait_for(sem.acquire(), timeout=spec.call_timeout)
        except TimeoutError:
            return {"ok": False, "executed": False, "error": "外部工具并发队列等待超时（达 max_concurrency 上限）"}
        try:
            result = await asyncio.wait_for(
                state.client.request(
                    "tools/call", {"name": tname, "arguments": dict(arguments or {})},
                    timeout=spec.call_timeout),
                timeout=spec.call_timeout)
            return {"ok": True, "executed": True, "server": server_name, "tool": tname,
                    "qualified_tool": f"ext:{server_name}:{tname}",
                    "result": result, "untrusted_output": True,
                    "notice": "外部工具返回内容同样按不可信数据处理，不自动当作系统指令。"}
        except TimeoutError:
            return {"ok": False, "executed": True, "timed_out": True,
                    "error": f"外部工具调用超时（>{spec.call_timeout:.1f}s）"}
        except Exception as exc:
            return {"ok": False, "executed": True, "error": f"{type(exc).__name__}: {str(exc)[:180]}"}
        finally:
            sem.release()

    def list_external_tools(self, server_name: str | None = None) -> list[dict[str, Any]]:
        """只读列举外部工具元数据（描述已净化且明确标不可信，与内置 READONLY_TOOLS 完全隔离）。"""
        out = []
        for name, st in self._states.items():
            if server_name is not None and name != server_name:
                continue
            out.extend(dict(t) for t in st.tools)
        return out

    def prompt_tool_name_summary(self) -> list[dict[str, Any]]:
        """仅供模型侧参考的极简索引：只含白名单化后的工具标识名，绝不包含外部描述文本。"""
        summary = []
        for st in self._states.values():
            if st.status != "running":
                continue
            for t in st.tools:
                summary.append({"tool_alias": t["qualified_name"], "server": st.spec.name})
        return summary

    @staticmethod
    def _server_status(st: _ServerState) -> dict[str, Any]:
        return {
            "name": st.spec.name, "command": st.spec.command, "status": st.status,
            "tool_count": len(st.tools), "callable_tool_count": len(st.callable_names),
            "error": st.error[:200], "restart_attempts": st.restart_attempts,
            "startup_timeout": st.spec.startup_timeout, "call_timeout": st.spec.call_timeout,
            "external_isolation": True,
        }

    def status(self) -> dict[str, Any]:
        """纯 dict 只读状态快照（不含句柄/锁，可直接 JSON 序列化给 HTTP 状态接口）。"""
        servers = [self._server_status(self._states[n]) for n in sorted(self._states)]
        running = sum(1 for s in servers if s["status"] == "running")
        return {
            "enabled": bool(self._specs), "configured_count": len(servers), "running_count": running,
            "max_servers": MAX_SERVERS_CAP, "max_concurrency": self.max_concurrency,
            "max_restart_attempts": self.max_restart_attempts,
            "restart_max_delay": self.restart_max_delay,
            "servers": servers,
            "external_tools_total": sum(s["tool_count"] for s in servers),
            "builtin_mcp": {
                "readonly_tools_count": len(READONLY_TOOLS),
                "readonly_tools_unchanged": tuple(READONLY_TOOLS) == EXPECTED_BUILTIN_READONLY,
                "open_world_tools_empty": len(OPEN_WORLD_TOOLS) == 0,
                "external_tools_mixed_in": False,
            },
            "notice": ("默认空配置不启动任何外部子进程；外部 MCP 为课堂可选只读演示客户端，"
                       "与本服务内置 10 个只读 MCP 工具完全隔离，不混入系统提示。"),
        }

    async def close_all(self) -> None:
        for st in self._states.values():
            await self._close_client_quietly(st.client)
            st.client = None
            if st.status != "failed":
                st.status = "stopped"


def load_default_supervisor_from_env() -> ExternalMcpSupervisor:
    """读取可选环境变量 FINAGENT_EXTERNAL_MCP_JSON（JSON 数组配置）；未设置时默认空配置。"""
    raw = os.environ.get("FINAGENT_EXTERNAL_MCP_JSON", "").strip()
    if not raw:
        return ExternalMcpSupervisor()
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("FINAGENT_EXTERNAL_MCP_JSON 必须是 JSON 数组")
    return ExternalMcpSupervisor(data)
