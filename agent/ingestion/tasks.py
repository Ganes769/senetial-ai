from datetime import datetime, timezone

from sqlalchemy import text

from app.celery_app import celery_app
from app.database import engine


def _start_run():
    started = datetime.now(timezone.utc)
    with engine.begin() as conn:
        run_id = conn.execute(
            text(
                "INSERT INTO agent_runs (started_at, status) "
                "VALUES (:started_at, 'running') RETURNING id"
            ),
            {"started_at": started},
        ).scalar()
    return run_id


def _finish_run(run_id, *, status, fetched, new_items, saved, error=None):
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE agent_runs
                SET finished_at = :finished_at,
                    status = :status,
                    fetched = :fetched,
                    new_items = :new_items,
                    saved = :saved,
                    error = :error
                WHERE id = :id
                """
            ),
            {
                "id": run_id,
                "finished_at": datetime.now(timezone.utc),
                "status": status,
                "fetched": fetched,
                "new_items": new_items,
                "saved": saved,
                "error": error,
            },
        )


@celery_app.task(name="agent.ingestion.tasks.run_news_monitor")
def run_news_monitor():
    run_id = None
    try:
        run_id = _start_run()
        from agent.news_agent import news_graph

        result = news_graph.invoke({})
        fetched = (
            result.get("arxiv_result", {}).get("fetched", 0)
            + result.get("openai_result", {}).get("fetched", 0)
        )
        new_items = len(result.get("new_items") or [])
        saved = result.get("saved_count") or 0
        errors = result.get("errors") or []

        _finish_run(
            run_id,
            status="failed" if errors else "ok",
            fetched=fetched,
            new_items=new_items,
            saved=saved,
            error="; ".join(errors) if errors else None,
        )
        return {
            "run_id": run_id,
            "fetched": fetched,
            "new_items": new_items,
            "saved": saved,
            "errors": errors,
        }
    except Exception as e:
        if run_id:
            _finish_run(
                run_id,
                status="failed",
                fetched=0,
                new_items=0,
                saved=0,
                error=str(e),
            )
        raise


@celery_app.task(name="agent.ingestion.tasks.run_github_monitor")
def run_github_monitor():
    run_id = None
    try:
        run_id = _start_run()
        from agent.ingestion.github.github_agent import github_graph

        result = github_graph.invoke({})
        sync_result = result.get("sync_result") or {}
        fetched = sync_result.get("events_fetched") or len(result.get("events") or [])
        new_items = len(result.get("events") or [])
        saved = result.get("saved_count") or 0
        errors = result.get("errors") or []

        _finish_run(
            run_id,
            status="failed" if errors else "ok",
            fetched=fetched,
            new_items=new_items,
            saved=saved,
            error="; ".join(errors) if errors else None,
        )
        return {
            "run_id": run_id,
            "sync": sync_result,
            "fetched": fetched,
            "new_items": new_items,
            "saved": saved,
            "errors": errors,
        }
    except Exception as e:
        if run_id:
            _finish_run(
                run_id,
                status="failed",
                fetched=0,
                new_items=0,
                saved=0,
                error=str(e),
            )
        raise
