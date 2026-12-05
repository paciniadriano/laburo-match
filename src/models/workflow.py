"""Typed result of the `get_workflow_instructions` tool."""

from pydantic import BaseModel

from src.prompts.workflow import Workflow


class WorkflowInstructions(BaseModel):
    workflow: Workflow
    instructions: str  # the same recipe the prompt of that name gives
