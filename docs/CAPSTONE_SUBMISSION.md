# Capstone submission guide · IDEA 01 Agentic Ecommerce Platform

## Submission contents

| Required artifact | Evidence |
|---|---|
| Requirements and business outcome | START_HERE.md and README.md describe the shopper, operations reviewer, scope, targets and assumptions. |
| Architecture and workflow | docs/ARCHITECTURE.md and the approval flow in docs/RESPONSIBLE_AI.md |
| Working solution | The isolated demo on port 8010 and expanded storefront on port 8000. No hosted URL was provisioned. |
| Source and README | Python, HTML, JavaScript, CSS, configuration, dependencies and Azure templates |
| Tests, responsible AI and limitations | reports/, docs/TESTING.md, docs/RESPONSIBLE_AI.md and START_HERE.md |
| Demo presentation | docs/CartPilot-Demo.pptx and the tested walkthrough in START_HERE.md |

## Rubric coverage

| Criterion (weight) | How CartPilot addresses it |
|---|---|
| Scoping, business value & impact (10%) | Modelled effort reduction per purchase (live meter + eval), tracking/replenishment accuracy, reusable agent-ready commerce IP |
| Design & architecture (15%) | Orchestrator + phase agents, MCP tool layer, Trusted Surface, Guardian, mandate chain, Azure topology with managed identity and Key Vault |
| Implementation with GenAI/agentic (45%) | LLM planning (structured output), tool-calling loops, constraint extraction, A2A negotiation, autonomous replenishment, proactive alerts, verifier + grounding |
| Quality & completeness (10%) | 91 automated tests, 51 evaluation cases, failure handling, structured logs, IaC, docs |
| Responsible AI, security & governance (10%) | 17 red-team tests, PII redaction, least privilege, signed mandates, HITL queue, hash-chained audit, strict CSP |
| Demo & storytelling (10%) | 10-minute script, live agent trace, effort meter, ops console with time-warp |


See START_HERE.md for the optional approved-model validation and budget boundaries. The evaluator assigns the final rating.
