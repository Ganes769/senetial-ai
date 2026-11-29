from langchain.tools import tool
from sqlalchemy import text

from app.database import engine


@tool
def get_repository_info(repo_name: str) -> dict:
    """Get information about a GitHub repository."""

    with engine.connect() as connection:
        result = connection.execute(
            text(
                """
                SELECT *
                FROM github_repositories
                WHERE full_name = :repo_name
                """
            ),
            {"repo_name": repo_name},
        ).mappings().first()

    if not result:
        return {"error": "Repository not found"}

    return dict(result)


@tool
def get_repository_events(
    repo_name: str,
    event_type: str = "",
    limit: int = 10,
) -> list:
    """
    Retrieve GitHub events for a repository.

    Event types:
    release, commit, issue, pull_request,
    ci_failure, security_advisory
    """

    limit = max(1, min(limit, 30))

    query = """
        SELECT id, event_type, repo_full_name,
               title, body, url, status,
               created_at_github
        FROM github_events
        WHERE repo_full_name = :repo_name
    """

    params = {
        "repo_name": repo_name,
        "limit": limit,
    }

    if event_type:
        query += " AND event_type = :event_type"
        params["event_type"] = event_type

    query += """
        ORDER BY created_at_github DESC NULLS LAST
        LIMIT :limit
    """

    with engine.connect() as connection:
        rows = connection.execute(text(query), params).mappings().all()

    return [dict(row) for row in rows]


@tool
def get_failed_workflows(repo_name: str) -> list:
    """Retrieve failed GitHub Actions workflow runs."""

    return get_repository_events.invoke(
        {
            "repo_name": repo_name,
            "event_type": "ci_failure",
            "limit": 10,
        }
    )


@tool
def get_security_alerts(repo_name: str) -> list:
    """Retrieve security alerts for a repository."""

    return get_repository_events.invoke(
        {
            "repo_name": repo_name,
            "event_type": "security_advisory",
            "limit": 10,
        }
    )


@tool
def get_recent_releases(repo_name: str) -> list:
    """Retrieve recent repository releases."""

    return get_repository_events.invoke(
        {
            "repo_name": repo_name,
            "event_type": "release",
            "limit": 5,
        }
    )


github_tools = [
    get_repository_info,
    get_repository_events,
    get_failed_workflows,
    get_security_alerts,
    get_recent_releases,
]
