import json

from typing import TypedDict

from sqlalchemy import text

from langchain_openai import ChatOpenAI

from langgraph.graph import StateGraph, START, END

from app.database import engine

from agent.ingestion.github.github_agent import github_investigator


class GitHubAgentState(TypedDict):

    events: list

    investigation: str

    findings: list


def collect_events(state: GitHubAgentState):

    with engine.connect() as connection:

        rows = connection.execute(
            text("""
                SELECT id, event_type, repo_full_name,
                       title, body, url, status,
                       created_at_github
                FROM github_events
                WHERE analysed_at IS NULL
                ORDER BY created_at_github DESC
                LIMIT 30
            """)
        ).mappings().all()

    return {
        "events": [dict(row) for row in rows]
    }


def investigate(state: GitHubAgentState):

    events = state["events"]

    if not events:

        return {
            "investigation": "No new GitHub events to investigate."
        }

    task = f"""
    Investigate these new GitHub events.

    Identify important security issues, CI failures,
    breaking changes, unusual activity, and important releases.

    Use your available tools to investigate relevant events.

    Events:
    {json.dumps(events, default=str)}

    Return a concise investigation report.
    """

    result = github_investigator.invoke({
        "messages": [
            {
                "role": "user",
                "content": task
            }
        ]
    })

    final_message = result["messages"][-1]

    return {
        "investigation": final_message.content
    }


def evaluate(state: GitHubAgentState):

    investigation = state["investigation"]

    evaluator = ChatOpenAI(
        model="gpt-4.1-mini",
        temperature=0
    )

    prompt = f"""
    You are the Sentinel AI alert evaluator.

    Evaluate this GitHub investigation.

    Create discoveries ONLY for genuinely useful findings.

    Severity:
    critical = urgent security or serious operational risk
    warning = important problem requiring attention
    notable = useful information worth highlighting

    Return valid JSON in this exact format:

    {{
      "findings": [
        {{
          "severity": "warning",
          "title": "Short title",
          "summary": "Clear factual explanation",
          "event_ids": [1, 2]
        }}
      ]
    }}

    If nothing is important, return an empty findings list.

    Never invent event IDs.

    Investigation:
    {investigation}
    """

    response = evaluator.invoke(prompt)

    try:

        content = response.content

        if isinstance(content, list):
            content = "".join(
                part.get("text", "")
                for part in content
                if isinstance(part, dict)
            )

        result = json.loads(content)

        return {
            "findings": result.get("findings", [])
        }

    except Exception:

        return {
            "findings": []
        }


def save(state: GitHubAgentState):

    findings = state["findings"]

    event_ids = [
        event["id"]
        for event in state["events"]
    ]

    with engine.begin() as connection:

        for finding in findings:

            connection.execute(
                text("""
                    INSERT INTO github_discoveries (
                        severity,
                        title,
                        summary,
                        source_event_ids
                    )
                    VALUES (
                        :severity,
                        :title,
                        :summary,
                        CAST(:event_ids AS jsonb)
                    )
                """),
                {
                    "severity": finding["severity"],
                    "title": finding["title"],
                    "summary": finding["summary"],
                    "event_ids": json.dumps(
                        finding.get("event_ids", [])
                    )
                }
            )

        if event_ids:

            connection.execute(
                text("""
                    UPDATE github_events
                    SET analysed_at = NOW()
                    WHERE id = ANY(:event_ids)
                """),
                {
                    "event_ids": event_ids
                }
            )

    return {}


def build_graph():

    graph = StateGraph(GitHubAgentState)

    graph.add_node("collect_events", collect_events)

    graph.add_node("investigate", investigate)

    graph.add_node("evaluate", evaluate)

    graph.add_node("save", save)

    graph.add_edge(START, "collect_events")

    graph.add_edge("collect_events", "investigate")

    graph.add_edge("investigate", "evaluate")

    graph.add_edge("evaluate", "save")

    graph.add_edge("save", END)

    return graph.compile()


github_monitoring_agent = build_graph()


def run_github_agent():

    result = github_monitoring_agent.invoke({
        "events": [],
        "investigation": "",
        "findings": []
    })

    return {
        "events_processed": len(result["events"]),
        "findings": result["findings"]
    }