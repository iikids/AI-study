"""Independent diagnostic tasks for tests: the demo seed contains worked examples only."""

from sqlalchemy import select

from app.core.database import get_session_factory
from app.models.entities import KnowledgeNode, Problem, User


async def add_assessment_problems(uid: str, phase: int, ratings: list[int]) -> None:
    async with get_session_factory()() as db:
        user = await db.get(User, uid)
        nodes = (await db.execute(
            select(KnowledgeNode).where(
                KnowledgeNode.tenant_id == user.tenant_id,
                KnowledgeNode.is_canonical.is_(True),
                KnowledgeNode.phase == phase,
            ).order_by(KnowledgeNode.sort_order)
        )).scalars().all()
        for idx, rating in enumerate(ratings):
            node = nodes[idx]
            db.add(Problem(
                tenant_id=user.tenant_id, track_id=node.track_id, node_id=node.id,
                pid=f"assess{rating}", slug=f"assess{rating}", title=f"test-{idx}", competition="oi",
                kind="oi_code", audit_status="verified", difficulty_rating=rating, usage_pools=["practice_pool"],
                eval_spec={"testcases": [{"input": "", "output": str(idx)}]},
            ))
        await db.commit()
