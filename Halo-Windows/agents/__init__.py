"""Halo Multi-Agent System — 5 agents coordinated by control loop."""

from agents.planner import PlannerAgent
from agents.executor import ExecutorAgent
from agents.critic import CriticAgent
from agents.search import SearchAgent
# Agent 4 (Memory) is in memory.py — shared across all agents

__all__ = ["PlannerAgent", "ExecutorAgent", "CriticAgent", "SearchAgent"]
