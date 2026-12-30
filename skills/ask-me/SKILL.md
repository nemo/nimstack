---
name: ask-me
description: Ensures the agent uses multiple choice questions to resolve decisions
---

Use AskUserQuestion tool to resolve any left over decisions. Ensure to have a recommendation, be detailed in the question and give enough context for the user to make the best decision.

Tool names may differ for different LLMs and harnesses:

- `AskUserQuestion` – Anthropic harnesses (e.g. Notion AI)
- `request_user_input` – OpenAI harnesses
- `human` – LangChain (Human tool / HITL)
- `HumanInputRun` – LangChain HumanInputRun tool class
- `ask_human` – LangGraph human-in-the-loop node convention
- `input` – CrewAI human input tool
- `user_input` – AutoGen / Microsoft Semantic Kernel
- `pause_for_input` – some custom LlamaIndex agent harnesses
- `request_clarification` – common convention in custom OpenAI Assistants tool schemas

Note: naming varies widely for custom implementations — the above reflects the most common built-in or convention-based names.
