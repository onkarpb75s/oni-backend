
from typing import TypedDict, Any
from langgraph.graph import StateGraph, END


class VideoFactoryState(TypedDict, total=False):
    prompt: str
    title: str
    duration_seconds: int
    style: str
    target_platform: str

    script_result: dict
    discovery_result: Any
    quota_result: dict

    eligible_providers: list
    status: str
    current_stage: str
    error: str


def generate_script_node(state: VideoFactoryState):
    from oni.agents.script import create_video_script

    try:
        result = create_video_script(
            prompt=state["prompt"],
            duration_seconds=state.get("duration_seconds", 30),
            style=state.get("style", "cinematic"),
            target_platform=state.get("target_platform", "youtube")
        )

        return {
            "script_result": result,
            "current_stage": "script_completed",
            "error": ""
        }

    except Exception as exc:
        return {
            "status": "failed",
            "current_stage": "script_failed",
            "error": str(exc)[:300]
        }


def discover_models_node(state: VideoFactoryState):
    if state.get("status") == "failed":
        return {}

    from oni.agents.model_discovery import discover_video_models

    try:
        result = discover_video_models()

        return {
            "discovery_result": result,
            "current_stage": "model_discovery_completed"
        }

    except Exception as exc:
        return {
            "status": "failed",
            "current_stage": "model_discovery_failed",
            "error": str(exc)[:300]
        }


def check_quotas_node(state: VideoFactoryState):
    if state.get("status") == "failed":
        return {}

    from oni.agents.quota_manager import check_video_quotas

    try:
        result = check_video_quotas()

        eligible = result.get("eligible_providers", [])

        return {
            "quota_result": result,
            "eligible_providers": eligible,
            "current_stage": "quota_check_completed"
        }

    except Exception as exc:
        return {
            "status": "failed",
            "current_stage": "quota_check_failed",
            "error": str(exc)[:300]
        }


def decide_next_step(state: VideoFactoryState):
    if state.get("status") == "failed":
        return {
            **state,
            "status": "failed"
        }

    eligible = state.get("eligible_providers", [])

    if eligible:
        return {
            **state,
            "status": "awaiting_generation_adapter",
            "current_stage": "provider_available"
        }

    return {
        **state,
        "status": "awaiting_verified_provider",
        "current_stage": "provider_required"
    }


def create_video_factory_graph():
    graph = StateGraph(VideoFactoryState)

    graph.add_node("generate_script", generate_script_node)
    graph.add_node("discover_models", discover_models_node)
    graph.add_node("check_quotas", check_quotas_node)
    graph.add_node("decide_next_step", decide_next_step)

    graph.set_entry_point("generate_script")

    graph.add_conditional_edges(
        "generate_script",
        lambda state: (
            "discover_models"
            if state.get("current_stage") == "script_completed"
            else END
        )
    )

    graph.add_conditional_edges(
        "discover_models",
        lambda state: (
            "check_quotas"
            if state.get("status") != "failed"
            else END
        )
    )

    graph.add_edge("check_quotas", "decide_next_step")
    graph.add_edge("decide_next_step", END)

    return graph.compile()


video_factory_graph = create_video_factory_graph()


def run_video_factory(
    prompt: str,
    title: str = "",
    duration_seconds: int = 30,
    style: str = "cinematic",
    target_platform: str = "youtube"
):
    if not prompt or len(prompt.strip()) < 5:
        raise ValueError("Please provide a valid video prompt.")

    initial_state = {
        "prompt": prompt.strip(),
        "title": title,
        "duration_seconds": duration_seconds,
        "style": style,
        "target_platform": target_platform,
        "status": "processing",
        "current_stage": "starting",
        "error": ""
    }

    return video_factory_graph.invoke(initial_state)

