# Contract MCP Toolkit

This MCP server provides tools for a **Procurement Contract Analyst** agent in a regional bank context.

## Tools

- `extract_contract_metadata(text: str) -> Dict`
  - Extracts parties, term (months), auto-renewal flag, governing law, and pricing snippets.

- `compare_contracts(base: ContractText, candidate: ContractText) -> ComparisonResult`
  - Groups differences by clause category (term, liability, data security, termination, pricing).

- `check_policy_compliance(contract: ContractText, policies?: List[PolicyRule]) -> List[PolicyIssue]`
  - Applies structured policy rules (from `sample_policies.json` if none provided) to contract text.

- `generate_risk_summary(contract: ContractText, metadata: Dict, issues: List[PolicyIssue]) -> str`
  - Produces a one-page style risk summary for an approvals committee.

## Quickstart

```bash
cd agents/contract-mcp
python3 -m venv .venv
source .venv/bin/activate
pip install "mcp>=1.0.0" "pydantic>=2.0.0"
