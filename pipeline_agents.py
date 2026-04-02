import nest_asyncio
nest_asyncio.apply()

import os
import subprocess
import sys
import time
import asyncio
import requests
import logging
from typing import TypedDict
from dotenv import load_dotenv

from langchain_openai import ChatOpenAI
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain.agents import create_agent
from langgraph.graph import StateGraph, END

from langfuse import observe

load_dotenv()

# ---------------------------
# LOGGING
# ---------------------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------------------
# CONFIG
# ---------------------------
MCP_SERVER_URL = "http://localhost:8001/mcp"
WORKSPACE_PATH = r"C:\AGENTICAI\agentic-ai-poc"
MAX_RETRIES = 1
lint_flag = True

# ---------------------------
# SERVER START
# ---------------------------
def wait_for_server(url, timeout=10):
    for _ in range(timeout):
        try:
            requests.get(url)
            logger.info("Server is ready")
            return
        except:
            time.sleep(1)
    raise RuntimeError("MCP server did not start")

def start_server():
    logger.info("Starting MCP server...")

    try:
        requests.get(MCP_SERVER_URL)
        logger.info("Server already running")
        return None
    except:
        pass

    process = subprocess.Popen([sys.executable, "mcp_server.py"])
    wait_for_server(MCP_SERVER_URL)

    logger.info("MCP server started")
    return process

# ---------------------------
# LLM
# ---------------------------
def get_llm():
    model = os.getenv("OPENAI_MODEL_NAME")
    api_key = os.getenv("OPENAI_API_KEY")

    if not model or not api_key:
        raise ValueError("Missing OPENAI_MODEL_NAME or OPENAI_API_KEY")

    return ChatOpenAI(
        model=model,
        temperature=0,
        openai_api_key=api_key
    )

# ---------------------------
# STATE
# ---------------------------
class DevOpsState(TypedDict):
    owner: str
    repo: str
    clone_result: str
    lint_result: str
    test_result: str
    status: str
    retries: int

def get_content(result):
    try:
        if isinstance(result, dict) and "messages" in result:
            last = result["messages"][-1]
            return getattr(last, "content", "") or last.get("content", "")
        return str(result)
    except Exception:
        return str(result)

# ---------------------------
# PIPELINE
# ---------------------------
@observe(name="devops-pipeline")
async def run_pipeline(state: DevOpsState) -> DevOpsState:

    logger.info(f"Pipeline start: {state['repo']} (attempt {state['retries']})")

    client = MultiServerMCPClient({
        "pipeline": {
            "url": MCP_SERVER_URL,
            "transport": "http",
            "headers": {}
        }
    })

    try:
        all_tools = await asyncio.wait_for(client.get_tools(), timeout=10)
    except Exception as e:
        logger.error(f"Tool loading failed: {e}")
        state["status"] = "failed"
        return state

    tool_names = [t.name for t in all_tools]
    logger.info(f"Tools loaded: {tool_names}")

    clone_tools = [t for t in all_tools if t.name == "clone_repo_func"]
    lint_tools  = [t for t in all_tools if t.name == "run_flake8_func"]
    test_tools  = [t for t in all_tools if t.name == "run_pytest_func"]

    if not clone_tools:
        raise RuntimeError("clone_repo_func not found")

    agent_clone = create_agent(get_llm(), clone_tools)
    agent_lint  = create_agent(get_llm(), lint_tools)
    agent_test  = create_agent(get_llm(), test_tools)

    # ---------------------------
    # NODES
    # ---------------------------
    @observe(name="clone")
    async def clone_node(state: DevOpsState) -> DevOpsState:
        try:
            logger.info("Cloning repository...")

            result = await agent_clone.ainvoke({
                "messages": [{
                    "role": "user",
                    "content": f"Clone {state['owner']}/{state['repo']}"
                }]
            })

            state["clone_result"] = get_content(result)
            state["status"] = "cloned" if "success" in state["clone_result"].lower() else "clone_failed"

        except Exception as e:
            logger.error(f"Clone failed: {e}")
            state["status"] = "clone_failed"

        return state

    @observe(name="lint")
    async def lint_node(state: DevOpsState) -> DevOpsState:
        try:
            logger.info("Running lint...")

            result = await agent_lint.ainvoke({
                "messages": [{
                    "role": "user",
                    "content": f"Run flake8 on {state['repo']}"
                }]
            })

            state["lint_result"] = get_content(result)

            if "no issues" in state["lint_result"].lower():
                state["status"] = "lint_pass"
            else:
                state["status"] = "lint_failed"

        except Exception as e:
            logger.error(f"Lint failed: {e}")
            state["status"] = "lint_failed"

        return state

    @observe(name="test")
    async def test_node(state: DevOpsState) -> DevOpsState:
        try:
            logger.info("Running tests...")

            result = await agent_test.ainvoke({
                "messages": [{
                    "role": "user",
                    "content": f"Run pytest on {state['repo']}"
                }]
            })

            state["test_result"] = get_content(result)

            state["status"] = "success" if "failed" not in state["test_result"].lower() else "test_failed"

        except Exception as e:
            logger.error(f"Test failed: {e}")
            state["status"] = "test_failed"

        return state

    # ---------------------------
    # FLOW
    # ---------------------------
    def after_clone(state):
        return "lint" if state["status"] == "cloned" else END

    def after_lint(state):
        if state["status"] == "lint_pass":
            return "test"
        return "test" if lint_flag else END

    def after_test(state):
        return END

    workflow = StateGraph(DevOpsState)
    workflow.add_node("clone", clone_node)
    workflow.add_node("lint", lint_node)
    workflow.add_node("test", test_node)

    workflow.set_entry_point("clone")
    workflow.add_conditional_edges("clone", after_clone)
    workflow.add_conditional_edges("lint", after_lint)
    workflow.add_conditional_edges("test", after_test)

    graph = workflow.compile()
    return await graph.ainvoke(state)

# ---------------------------
# MAIN
# ---------------------------
if __name__ == "__main__":
    # OWNER = "arpitSinghal2804"
    OWNER = "sandeep170813"
    REPO  = "house-price-predictor"

    os.makedirs(WORKSPACE_PATH, exist_ok=True)
    start_server()

    state: DevOpsState = {
        "owner": OWNER,
        "repo": REPO,
        "clone_result": "",
        "lint_result": "",
        "test_result": "",
        "status": "start",
        "retries": 0
    }

    loop = asyncio.get_event_loop()

    for attempt in range(1, MAX_RETRIES + 1):
        state["retries"] = attempt
        logger.info(f"Attempt {attempt}")

        final_state = loop.run_until_complete(run_pipeline(state))

        if final_state["status"] == "success":
            logger.info("Pipeline completed successfully")
            break

        logger.warning(f"Pipeline failed on attempt {attempt}")

    logger.info("FINAL STATE:")
    for k, v in final_state.items():
        logger.info(f"{k}: {v}")