"""End-to-end regression for Agent Memory L0 (working memory) slimming.

The individual helpers already have unit tests; these tests exercise the whole
path (adapter -> RunService -> checkpoint rows -> retry/resume metadata ->
worker hydration) so a future change cannot silently reintroduce the two
problems the L0 work set out to fix:

* inlining the growing ``messages`` transcript into ``Checkpoint.state``
* carrying the whole ``graph_state`` blob through ``Run.metadata`` / Redis
"""

from __future__ import annotations

from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.events.bus import InMemoryEventBus
from app.models import Agent, Checkpoint, Message, Run, RunStatus
from app.runtime.memory_metrics import checkpoint_state_bytes
from app.runtime.resume_context import RESUME_META_KEY, parse_resume_context
from app.schemas.run import RunCreate, RunResume, RunRetry
from app.services.run_service import RunService
from app.worker.cancel import InMemoryCancelRegistry
from app.worker.executor import RunExecutor
from app.worker.queue import InMemoryJobQueue, JobLease, RunJob
from app.worker.runner import _process_lease

# A checkpoint holds graph control state only; even a long transcript must not
# push it anywhere near this ceiling.
_MAX_CONTROL_STATE_BYTES = 2048


@pytest_asyncio.fixture(autouse=True)
async def schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def _make_run(
    bus: InMemoryEventBus,
    *,
    name: str,
    config: dict[str, Any],
    adapter: str = "langgraph",
) -> tuple[str, str]:
    async with SessionLocal() as session:
        agent = Agent(name=name, adapter=adapter, config=config)
        session.add(agent)
        await session.commit()
        run = await RunService(session=session, bus=bus).create_run(
            RunCreate(agent_id=agent.id, input={"prompt": "l0-slimming"})
        )
        return agent.id, run.id


def _lease(agent_id: str, run_id: str, adapter: str = "langgraph") -> JobLease:
    return JobLease(
        job=RunJob.new(run_id=run_id, agent_id=agent_id, adapter=adapter),
        token="1700000000000-0",
        delivery_count=1,
    )


async def _checkpoints(run_id: str) -> list[Checkpoint]:
    async with SessionLocal() as session:
        return list(
            (
                await session.scalars(
                    select(Checkpoint)
                    .where(Checkpoint.run_id == run_id)
                    .order_by(Checkpoint.index)
                )
            ).all()
        )


async def _message_rows(run_id: str) -> list[Message]:
    async with SessionLocal() as session:
        return list(
            (
                await session.scalars(
                    select(Message)
                    .where(Message.run_id == run_id)
                    .order_by(Message.index)
                )
            ).all()
        )


@pytest.mark.asyncio
async def test_langgraph_checkpoints_store_control_state_only():
    """A multi-node graph writes a real transcript but never inlines it."""
    bus = InMemoryEventBus()
    _agent_id, run_id = await _make_run(
        bus,
        name="l0-control-state",
        config={
            "graph": {
                "nodes": [
                    {"id": "draft", "type": "model"},
                    {"id": "review", "type": "model"},
                    {"id": "publish", "type": "model"},
                ]
            }
        },
    )

    await RunExecutor(bus=bus).execute(run_id, "langgraph")

    async with SessionLocal() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        assert run.status == RunStatus.SUCCEEDED

    checkpoints = await _checkpoints(run_id)
    messages = await _message_rows(run_id)
    # Each model node emits system + user + assistant turns.
    assert len(messages) >= 6
    assert len(checkpoints) >= 1

    for cp in checkpoints:
        graph = cp.state.get("graph_state", {})
        assert "messages" not in graph
        assert checkpoint_state_bytes(cp.state) < _MAX_CONTROL_STATE_BYTES

    # Retention keeps only the latest checkpoint for a healthy linear graph.
    assert [cp.index for cp in checkpoints] == [checkpoints[-1].index]


@pytest.mark.asyncio
async def test_resume_metadata_is_slim_and_hydrated_from_checkpoints_table(
    monkeypatch: pytest.MonkeyPatch,
):
    """Pause -> resume enqueues only an index; the worker reads state from DB."""
    monkeypatch.setattr(get_settings(), "worker_mode", "queue")
    bus = InMemoryEventBus()
    queue = InMemoryJobQueue()
    agent_id, run_id = await _make_run(
        bus,
        name="l0-slim-resume",
        config={
            "tools": ["echo"],
            "graph": {
                "nodes": [
                    {"id": "approval", "type": "human"},
                    {"id": "publish", "type": "tool", "tool": "echo"},
                ]
            },
        },
    )

    executor = RunExecutor(bus=bus, cancel_registry=InMemoryCancelRegistry())
    await _process_lease(executor, queue, _lease(agent_id, run_id))

    paused = await _checkpoints(run_id)
    assert paused
    for cp in paused:
        assert "messages" not in cp.state.get("graph_state", {})
    approval_cp = next(
        cp
        for cp in paused
        if cp.state.get("graph_state", {}).get("pending_human") == "approval"
    )

    async with SessionLocal() as session:
        service = RunService(session=session, bus=bus, job_queue=queue)
        await service.resume_run(run_id, RunResume(input={"approval": "approved"}))
        run = await session.get(Run, run_id)
        assert run is not None
        resume_block = run.metadata_[RESUME_META_KEY]

    # No graph_state blob on Run.metadata (would otherwise travel via Redis).
    assert "checkpoint_state" not in resume_block
    assert "graph_state" not in resume_block
    assert resume_block["checkpoint_index"] == approval_cp.index
    assert set(resume_block).issubset({"mode", "checkpoint_index", "human_input"})

    parsed = parse_resume_context({RESUME_META_KEY: resume_block})
    assert parsed is not None
    assert parsed.checkpoint_index == approval_cp.index
    assert parsed.checkpoint_state is None

    async with SessionLocal() as session:
        service = RunService(session=session, bus=bus)
        hydrated = await executor._hydrate_resume_checkpoint(service, run_id, parsed)
        assert hydrated.checkpoint_state == approval_cp.state
        # The transcript comes from the messages table, never from the blob.
        assert parsed.checkpoint_state is None
        assert "messages" not in hydrated.checkpoint_state.get("graph_state", {})

    consumer = queue.consume()
    try:
        lease = await anext(consumer)
    finally:
        await consumer.aclose()
    await _process_lease(executor, queue, lease)
    async with SessionLocal() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        assert run.status == RunStatus.SUCCEEDED
        assert RESUME_META_KEY not in (run.metadata_ or {})


@pytest.mark.asyncio
async def test_retry_metadata_carries_index_only(monkeypatch: pytest.MonkeyPatch):
    """retry_run writes a small _resume block even with checkpoints present."""
    monkeypatch.setattr(get_settings(), "worker_mode", "queue")
    bus = InMemoryEventBus()
    queue = InMemoryJobQueue()
    agent_id, run_id = await _make_run(
        bus,
        name="l0-slim-retry",
        adapter="echo",
        config={"delay": 0, "fail_at_node": "tool"},
    )
    await _process_lease(
        RunExecutor(bus=bus, cancel_registry=InMemoryCancelRegistry()),
        queue,
        _lease(agent_id, run_id, "echo"),
    )
    async with SessionLocal() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        assert run.status == RunStatus.FAILED

    async with SessionLocal() as session:
        service = RunService(session=session, bus=bus, job_queue=queue)
        await service.retry_run(run_id, RunRetry())
        run = await session.get(Run, run_id)
        assert run is not None
        resume_block = run.metadata_[RESUME_META_KEY]

    assert "checkpoint_state" not in resume_block
    assert "graph_state" not in resume_block
    assert set(resume_block).issubset({"mode", "checkpoint_index"})
    assert isinstance(resume_block["checkpoint_index"], int)
