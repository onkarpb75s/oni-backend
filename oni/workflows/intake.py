
from typing import TypedDict
from langgraph.graph import StateGraph, END


class VideoState(TypedDict):
    prompt: str
    title: str
    status: str
    error: str


def validate_request(state: VideoState):
    prompt = state.get("prompt", "").strip()

    if len(prompt) < 5:
        return {
            "status": "failed",
            "error": "Video prompt is too short"
        }

    return {
        "prompt": prompt,
        "status": "validated",
        "error": ""
    }


def create_intake_graph():
    graph = StateGraph(VideoState)

    graph.add_node("validate_request", validate_request)

    graph.set_entry_point("validate_request")
    graph.add_edge("validate_request", END)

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
