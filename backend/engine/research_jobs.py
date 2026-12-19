"""研究作业模型（深度优化 §5.2，S4-T05/T06）：后台任务 + SSE 事件 + 取消令牌 + 哈希链账本。

事件序列统一过 logmask（S4-T06），只保留脱敏后的 thought 摘要；
取消通过 RunBudget 的取消令牌在下一轮生效；开始/结束/成本写入 governance.ledger。
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from backend.db import Database
from backend.engine.events import SessionStream
from backend.engine.react import ChatTask, ReActEngine
from backend.governance.ledger import Ledger
from backend.security.logmask import mask_text

TERMINAL_EVENTS = {"done"}
SENTINEL_EVENT = "ping"


def _now() -> str:
    from datetime import datetime, timedelta, timezone

    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class ResearchJob:
    job_id: str
    question: str
    session_id: str
    status: str = "queued"
    created_at: str = field(default_factory=_now)
    finished_at: str = ""
    started_monotonic: float = field(default_factory=time.perf_counter)
    events: list[dict] = field(default_factory=list)
    subscribers: list[asyncio.Queue] = field(default_factory=list)
    result: dict | None = None
    error: str = ""
    task: asyncio.Task | None = None

    def snapshot(self) -> dict:
        return {
            "job_id": self.job_id, "question": self.question,
            "session_id": self.session_id, "status": self.status,
            "created_at": self.created_at, "finished_at": self.finished_at,
            "event_count": len(self.events),
            "error": self.error,
            "events": list(self.events),
            "result": self.result,
        }

    def emit(self, payload: dict) -> dict:
        entry = {"seq": len(self.events) + 1, **payload}
        self.events.append(entry)
        for queue in list(self.subscribers):
            queue.put_nowait(entry)
        return entry

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self.subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        if queue in self.subscribers:
            self.subscribers.remove(queue)


class _JobStream(SessionStream):
    """把引擎 SSE 事件转为作业事件序列；thought 摘要统一过 logmask。"""

    def __init__(self, job: ResearchJob):
        super().__init__(session_id=job.job_id)
        self.job = job

    def publish(self, event: str, payload: dict[str, Any]):
        ev = super().publish(event, payload)
        self.job.record_event(event, payload, ev.id)
        return ev


def _record_event(self: ResearchJob, event: str, payload: dict, event_id: int) -> None:
    elapsed_ms = int((time.perf_counter() - self.started_monotonic) * 1000)
    base = {"elapsed_ms": elapsed_ms, "event_id": event_id}
    if event in ("message_delta", "thinking_delta", "note"):
        text = mask_text(str(payload.get("text") or payload.get("message") or ""))
        self.emit({"type": "thought", "channel": event, "text": text[:300], **base})
        return
    if event == "tool_call":
        self.emit({"type": "tool", "name": payload.get("name", ""),
                   "status": payload.get("status", ""), "ms": payload.get("ms", 0), **base})
        return
    if event == "run_state":
        self.emit({"type": "round", "round": payload.get("rounds", 0),
                   "state": payload.get("state", ""), **base})
        return
    if event == "budget":
        self.emit({"type": "budget", "action": payload.get("action", ""), **base})
        return
    if event == "done":
        usage = payload.get("usage") or {}
        cost = payload.get("cost_breakdown") or {}
        self.emit({"type": "done", "rounds": payload.get("rounds", 0),
                   "stop_reason": payload.get("stop_reason", ""),
                   "cost_cents": cost.get("total_cents", 0),
                   "tokens_in": usage.get("tokens_in", 0),
                   "tokens_out": usage.get("tokens_out", 0), **base})
        return
    # error / ask_user / chart 等保留最小脱敏摘要
    self.emit({"type": event, "summary": mask_text(str(payload))[:200], **base})


ResearchJob.record_event = _record_event  # type: ignore[attr-defined]


class ResearchJobManager:
    def __init__(self, db: Database):
        self.db = db
        self.ledger = Ledger(db)
        self.jobs: dict[str, ResearchJob] = {}

    def get(self, job_id: str) -> ResearchJob | None:
        return self.jobs.get(job_id)

    def create_job(self, engine: ReActEngine, question: str, *,
                   mode: str = "chat", session_id: str = "") -> ResearchJob:
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        sid = session_id or f"job_{job_id}"
        job = ResearchJob(job_id=job_id, question=question, session_id=sid)
        self.jobs[job_id] = job
        self.ledger.append("research_job", job_id, {
            "phase": "start", "question_hash": str(abs(hash(question))),
            "mode": mode, "created_at": job.created_at,
        })
        job.emit({"type": "round", "round": 0, "state": "queued", "elapsed_ms": 0})
        job.task = asyncio.create_task(self._run(job, engine, question, mode))
        return job

    async def _run(self, job: ResearchJob, engine: ReActEngine,
                   question: str, mode: str) -> None:
        job.status = "running"
        stream = _JobStream(job)
        task = ChatTask(session_id=job.session_id, user_message=question, mode=mode)
        try:
            result = await engine.run(task, stream)
            job.result = result
            job.status = "cancelled" if result.get("stop_reason") == "cancelled" else "completed"
        except Exception as exc:  # 作业失败必须可见
            job.error = f"{type(exc).__name__}: {exc}"
            job.status = "failed"
            job.emit({"type": "error", "message": mask_text(job.error)[:200]})
        finally:
            job.finished_at = _now()
            if not any(item.get("type") == "done" for item in job.events):
                job.emit({"type": "done", "rounds": 0, "stop_reason": job.status,
                          "cost_cents": 0, "tokens_in": 0, "tokens_out": 0,
                          "elapsed_ms": int((time.perf_counter() - job.started_monotonic) * 1000)})
            result = job.result or {}
            usage = result.get("usage") or {}
            self.ledger.append("research_job", job.job_id, {
                "phase": "end", "status": job.status,
                "stop_reason": result.get("stop_reason", ""),
                "rounds": result.get("rounds", 0),
                "cost_cents": (result.get("cost_breakdown") or {}).get("total_cents", 0),
                "tokens_in": usage.get("tokens_in", 0),
                "tokens_out": usage.get("tokens_out", 0),
                "finished_at": job.finished_at,
            })

    def cancel(self, job_id: str) -> ResearchJob | None:
        job = self.jobs.get(job_id)
        if job is None:
            return None
        if job.status in ("completed", "failed", "cancelled"):
            return job
        job.status = "cancelling"
        job.emit({"type": "cancelled", "message": "收到取消请求，将在下一轮生效"})
        engine = getattr(self, "_engine", None)
        budget = getattr(engine, "budget", None) if engine else None
        if budget is not None and hasattr(budget, "cancel"):
            budget.cancel()
        return job

    def bind_engine(self, engine: ReActEngine) -> None:
        self._engine = engine
