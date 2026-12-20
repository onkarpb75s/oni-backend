
import os
import json
import httpx

from typing import TypedDict
from langgraph.graph import StateGraph, END


class VideoState(TypedDict, total=False):
    prompt: str
    title: str
    status: str
    error: str
    analysis: str
    task_type: str
    assigned_agent: str
    agents_required: list


def validate_request(state: VideoState):
    prompt = state.get("prompt", "").strip()

    if len(prompt) < 5:
        return {
            **state,
            "status": "failed",
            "error": "Video prompt is too short"
        }

    return {
        **state,
        "prompt": prompt,
        "status": "validated",
        "error": ""
    }


def analyze_request(state: VideoState):
    api_key = os.getenv("GROQ_API_KEY", "")
    model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

    if not api_key:
        return {
            **state,
            "status": "failed",
            "error": "GROQ_API_KEY is not configured"
        }

    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": """
You are ONI, the central orchestrator of an AI Video Factory.

Analyze the user's video request and return ONLY valid JSON.

Choose a task_type from:
video_creation, educational, marketing, social_media, other.

Choose the agents required from:
script_agent, model_discovery_agent, video_generation_agent,
quality_control_agent, storage_agent, scheduling_agent,
publishing_agent, monitoring_agent.

Return this JSON structure:
{
  "task_type": "marketing",
  "analysis": "Brief explanation of the request",
  "agents_required": ["script_agent", "video_generation_agent"],
  "assigned_agent": "script_agent"
}

Select only agents relevant to the request.
"""
            },
            {
                "role": "user",
                "content": state["prompt"]
            }
        ],
        "temperature": 0.2,
        "stream": False
    }

    try:
        response = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=30
        )

        response.raise_for_status()

        content = response.json()["choices"][0]["message"]["content"]

        # Extract JSON if the model adds surrounding text.
        start = content.find("{")
        end = content.rfind("}")

        if start == -1 or end == -1:
            raise ValueError("Groq did not return valid JSON")

        result = json.loads(content[start:end + 1])

        allowed_agents = {
            "script_agent",
            "model_discovery_agent",
            "video_generation_agent",
            "quality_control_agent",
            "storage_agent",
            "scheduling_agent",
            "publishing_agent",
            "monitoring_agent"
        }

        agents = [
            agent for agent in result.get("agents_required", [])
            if agent in allowed_agents
        ]

        assigned = result.get("assigned_agent", "")

        if assigned not in allowed_agents:
            assigned = agents[0] if agents else "script_agent"

        return {
            **state,
            "status": "analyzed",
            "task_type": result.get("task_type", "other"),
            "analysis": result.get("analysis", ""),
            "agents_required": agents,
            "assigned_agent": assigned,
            "error": ""
        }

    except Exception as exc:
        return {
            **state,
            "status": "failed",
            "error": f"Request analysis failed: {str(exc)[:200]}"
        }


def route_request(state: VideoState):
    if state.get("status") == "failed":
        return state

    return {
        **state,
        "status": "routed"
    }


def create_intake_graph():
    graph = StateGraph(VideoState)

    graph.add_node("validate_request", validate_request)
    graph.add_node("analyze_request", analyze_request)
    graph.add_node("route_request", route_request)

    graph.set_entry_point("validate_request")

    graph.add_conditional_edges(
        "validate_request",
        lambda state: (
            "analyze_request"
            if state.get("status") == "validated"
            else END
        )
    )

    graph.add_edge("analyze_request", "route_request")
    graph.add_edge("route_request", END)

    return graph.compile()


intake_graph = create_intake_graph()


def process_video_request(prompt: str, title: str = ""):
    initial_state = {
        "prompt": prompt,
        "title": title,
        "status": "pending",
        "error": ""
    }

    return intake_graph.invoke(initial_state)
