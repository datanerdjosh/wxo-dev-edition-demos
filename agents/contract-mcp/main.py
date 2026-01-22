from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel
import requests
from typing import List, Dict, Any, Optional
from pathlib import Path
import os
import re
import json

# Optional: HTTP client for LLM calls
import requests

mcp = FastMCP("contract-mcp-tools")

# ---------- Models ----------


class ContractText(BaseModel):
    contract_id: str
    text: str


class PolicyRule(BaseModel):
    id: str
    description: str
    max_term_months: Optional[int] = None
    require_data_residency_us_eu: Optional[bool] = None
    max_liability_cap_months: Optional[int] = None
    require_audit_rights: Optional[bool] = None
    require_termination_for_cause: Optional[bool] = None
    severity: str = "Medium"  # Low / Medium / High


class PolicyIssue(BaseModel):
    rule_id: str
    severity: str
    description: str
    clause_snippet: str


class ComparisonDiff(BaseModel):
    clause_category: str
    left_snippet: str
    right_snippet: str
    comment: str


class ComparisonResult(BaseModel):
    left_contract_id: str
    right_contract_id: str
    differences: List[ComparisonDiff]

class RiskAnalysisResult(BaseModel):
    metadata: Dict[str, Any]
    issues: List[PolicyIssue]
    risk_rating: str  # "Low" | "Medium" | "High"
    summary: str

class RedlineSuggestion(BaseModel):
    issue_id: str
    severity: str
    current_clause: str
    suggested_language: str
    rationale: str


# ---------- Environment / Paths ----------

HERE = Path(__file__).parent

LLM_MODEL = "gpt-4.1-mini"
LLM_API_BASE = "https://api.openai.com/v1"
LLM_API_KEY = os.getenv("CONTRACT_LLM_API_KEY", "your-openai-api-key-here")


# ---------- Policy loading ----------


def _load_default_policies() -> List[PolicyRule]:
    """
    Load sample_policies.json from this directory, if present.
    """
    policies_path = HERE / "sample_policies.json"
    if not policies_path.exists():
        return []
    data = json.loads(policies_path.read_text(encoding="utf-8"))
    return [PolicyRule(**p) for p in data]


# ---------- Helper regex fallbacks (used by policy checker & diffs) ----------


def _extract_term_months_regex(text: str) -> Optional[int]:
    """
    Regex-only fallback to estimate term length in months.
    Looks for patterns like:
      - sixty (60) months
      - 60 months
      - five (5) years
      - 5 years
    """
    # (60) months
    m = re.search(r"\((\d+)\)\s*months?", text, re.IGNORECASE)
    if m:
        return int(m.group(1))

    # 60 months
    m = re.search(r"\b(\d+)\s+months?", text, re.IGNORECASE)
    if m:
        return int(m.group(1))

    # (5) years
    m = re.search(r"\((\d+)\)\s*years?", text, re.IGNORECASE)
    if m:
        return int(m.group(1)) * 12

    # 5 years
    m = re.search(r"\b(\d+)\s+years?", text, re.IGNORECASE)
    if m:
        return int(m.group(1)) * 12

    return None


def _liability_cap_months_guess(text: str) -> Optional[int]:
    """
    Guess a liability-cap months value from phrases like:
    'twelve (12) months of fees' or '24 months of subscription fees'.
    """
    m = re.search(r"\((\d+)\)\s*months?\s+of\s+fees", text, re.IGNORECASE)
    if m:
        return int(m.group(1))

    m = re.search(r"\b(\d+)\s+months?\s+of\s+fees", text, re.IGNORECASE)
    if m:
        return int(m.group(1))

    m = re.search(r"\((\d+)\)\s*months?\s+of\s+subscription fees", text, re.IGNORECASE)
    if m:
        return int(m.group(1))

    m = re.search(r"\b(\d+)\s+months?\s+of\s+subscription fees", text, re.IGNORECASE)
    if m:
        return int(m.group(1))

    return None


def _find_clause_snippet(text: str, keyword_pattern: str, window: int = 200) -> str:
    """
    Grab a snippet of text around a given keyword or regex.
    """
    m = re.search(keyword_pattern, text, re.IGNORECASE)
    if not m:
        return ""
    start = max(0, m.start() - window)
    end = min(len(text), m.end() + window)
    snippet = text[start:end]
    snippet = re.sub(r"\s+", " ", snippet)
    return snippet.strip()


def _has_data_residency_non_us(text: str) -> bool:
    """
    Very crude check for non-US/EU data residency.
    """
    if re.search(r"data.*(hosted|stored).*outside (the )?United States", text, re.IGNORECASE):
        return True
    if re.search(r"data.*(hosted|stored).*Asia", text, re.IGNORECASE):
        return True
    if re.search(r"Asia[-\s]?Pacific", text, re.IGNORECASE):
        return True
    return False


def _has_audit_rights(text: str) -> bool:
    return bool(re.search(r"audit\s+rights?|right\s+to\s+audit", text, re.IGNORECASE))


def _has_termination_for_cause(text: str) -> bool:
    return bool(re.search(r"termination\s+for\s+cause", text, re.IGNORECASE))

def _call_llm_for_redlines(contract_text: str, issues: List[PolicyIssue]) -> List[RedlineSuggestion]:
    """
    Call an LLM to generate suggested redlines for a list of policy issues.

    Returns a list of RedlineSuggestion objects.
    On any error, returns an empty list (no suggestions).
    """
    if not LLM_API_KEY:
        # No key configured, fail silently with empty list
        return []

    # Convert issues to plain dicts for the prompt
    issues_payload = [i.dict() for i in issues]

    system_prompt = (
        "You are a senior contracts attorney for a regulated regional bank. "
        "You are reviewing a vendor contract and a set of policy issues that have been identified. "
        "For each issue, you will propose concrete redline language that:\n"
        "- Moves the contract toward policy compliance,\n"
        "- Is realistic and reasonably negotiable,\n"
        "- Is written as replacement clause or additional sentence(s), not commentary.\n\n"
        "Return ONLY valid JSON with the following structure:\n"
        "{\n"
        '  "suggestions": [\n'
        "    {\n"
        '      "issue_id": "string (from the input issue id)",\n'
        '      "severity": "High | Medium | Low (copy from input issue severity)",\n'
        '      "current_clause": "short excerpt of the existing clause that is problematic",\n'
        '      "suggested_language": "proposed redline clause or paragraph",\n'
        '      "rationale": "short explanation of why this change addresses the issue"\n'
        "    },\n"
        "    ...\n"
        "  ]\n"
        "}\n"
    )

    user_prompt = (
        "You are given the full contract text and a list of policy issues.\n"
        "For each issue, generate ONE targeted redline suggestion.\n"
        "Focus on the most important issues (especially High and Medium severity).\n\n"
        "CONTRACT TEXT:\n"
        f"{contract_text}\n\n"
        "POLICY ISSUES (JSON):\n"
        f"{json.dumps(issues_payload, indent=2)}\n"
    )

    payload: Dict[str, Any] = {
        "model": "gpt-4.1-mini",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
        "max_completion_tokens": 900,
    }

    headers = {
        "Authorization": f"Bearer {LLM_API_KEY}",
        "Content-Type": "application/json",
    }

    try:
        url = f"{LLM_API_BASE.rstrip('/')}/chat/completions"
        resp = requests.post(url, headers=headers, json=payload, timeout=60)
        resp.raise_for_status()

        data = resp.json()
        content = data["choices"][0]["message"]["content"]

        parsed = json.loads(content)
        raw_suggestions = parsed.get("suggestions") or []

        suggestions: List[RedlineSuggestion] = []
        for item in raw_suggestions:
            try:
                suggestions.append(
                    RedlineSuggestion(
                        issue_id=item.get("issue_id") or "",
                        severity=item.get("severity") or "",
                        current_clause=item.get("current_clause") or "",
                        suggested_language=item.get("suggested_language") or "",
                        rationale=item.get("rationale") or "",
                    )
                )
            except Exception:
                # Skip malformed entries
                continue

        return suggestions

    except Exception as e:
        # For demo robustness, don't blow up the whole tool if redlines fail
        # You can log or print(e) if you want
        # print("Redline LLM failed:", repr(e))
        return []



# ---------- LLM-powered extraction ----------


def _base_metadata_skeleton() -> Dict[str, Any]:
    return {
        "parties": [],
        "effective_date": None,
        "term_months": None,
        "auto_renewal": None,
        "renewal_term_months": None,
        "governing_law": None,
        "pricing_model": None,
        "pricing_currency": None,
        "pricing_summary": None,
        "termination_for_cause": None,
        "termination_for_convenience": None,
        "data_residency_summary": None,
        "data_security_summary": None,
        "raw_clauses": {
            "term_and_renewal": None,
            "fees_and_pricing": None,
            "liability": None,
            "data_security": None,
            "termination": None,
            "governing_law": None,
        },
        "_debug_error": None
    }



def _call_llm_for_metadata(text: str) -> Dict[str, Any]:
    """
    Call an LLM to extract structured metadata from the contract text.

    Uses OpenAI-style JSON mode (response_format = json_object) and a strict prompt.
    On ANY error, returns the base skeleton.
    """
    base = _base_metadata_skeleton()

    if not LLM_API_KEY:
        return base

    system_prompt = (
        "You are a senior contracts attorney for a regulated regional bank. "
        "You are extremely thorough and detail-oriented. "
        "You MUST extract as much information as possible from the contract text. "
        "Only use null when you are genuinely unable to find the information in the text. "
        "If the information is present, do NOT set it to null.\n\n"
        "You MUST return ONLY valid JSON with EXACTLY this structure and keys:\n\n"
        "{\n"
        '  "parties": [string, ...],\n'
        '  "effective_date": string or null,\n'
        '  "term_months": number or null,\n'
        '  "auto_renewal": true/false or null,\n'
        '  "renewal_term_months": number or null,\n'
        '  "governing_law": string or null,\n'
        '  "pricing_model": string or null,\n'
        '  "pricing_currency": string or null,\n'
        '  "pricing_summary": string or null,\n'
        '  "termination_for_cause": true/false or null,\n'
        '  "termination_for_convenience": true/false or null,\n'
        '  "data_residency_summary": string or null,\n'
        '  "data_security_summary": string or null,\n'
        '  "raw_clauses": {\n'
        '    "term_and_renewal": string or null,\n'
        '    "fees_and_pricing": string or null,\n'
        '    "liability": string or null,\n'
        '    "data_security": string or null,\n'
        '    "termination": string or null,\n'
        '    "governing_law": string or null\n'
        "  }\n"
        "}\n\n"
        "Do NOT add or remove top-level keys. "
        "Use short, direct clause snippets in raw_clauses (1–3 sentences per clause).\n"
    )

    user_prompt = (
        "Extract contract metadata from the following contract. "
        "Follow these steps BEFORE you output JSON:\n"
        "1. Identify the parties and write them into the 'parties' array.\n"
        "2. Identify the effective date, term, and any renewal language.\n"
        "3. Identify the governing law.\n"
        "4. Identify fees, pricing model, and currency.\n"
        "5. Identify any termination for cause / convenience rights.\n"
        "6. Identify data residency and security obligations.\n"
        "7. For each clause category, copy a short snippet (1–3 sentences) into raw_clauses.\n"
        "8. THEN output the final JSON object only.\n\n"
        "CONTRACT TEXT:\n"
        f"{text}"
    )

    payload: Dict[str, Any] = {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {
            "type": "json_object"
        },
        "temperature": 0,
        "max_completion_tokens": 800
    }

    headers = {
        "Authorization": f"Bearer {LLM_API_KEY}",
        "Content-Type": "application/json",
    }

    try:
        url = f"{LLM_API_BASE.rstrip('/')}/chat/completions"
        resp = requests.post(url, headers=headers, json=payload, timeout=60)
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"]

        meta = json.loads(content)

        merged = _base_metadata_skeleton()
        for k in merged.keys():
            if k == "raw_clauses":
                rc = meta.get("raw_clauses") or {}
                merged["raw_clauses"].update(rc)
            else:
                if k in meta:
                    merged[k] = meta[k]

        return merged

    except Exception as e:
        base["_debug_error"] = f"{type(e).__name__}: {e}"
        return base





# ---------- Tools ----------


@mcp.tool()
def extract_contract_metadata(text: str) -> Dict[str, Any]:
    meta = _call_llm_for_metadata(text)

    # Allow regex to fill in term_months if missing
    if meta.get("term_months") is None:
        meta["term_months"] = _extract_term_months_regex(text)

    parties = meta.get("parties") or []
    term_months = meta.get("term_months")
    auto_renewal = meta.get("auto_renewal")
    governing_law = meta.get("governing_law")
    pricing_summary = meta.get("pricing_summary") or ""
    raw_clauses = meta.get("raw_clauses") or {}
    debug_error = meta.get("_debug_error")

    pricing_snippets: list[str] = []
    if pricing_summary:
        pricing_snippets.append(pricing_summary)
    if raw_clauses.get("fees_and_pricing"):
        pricing_snippets.append(raw_clauses["fees_and_pricing"])

    return {
        "parties": parties,
        "term_months": term_months,
        "auto_renewal": auto_renewal,
        "governing_law": governing_law,
        "pricing_snippets": pricing_snippets,
        "llm_full_metadata": meta,
        "_debug_source": "llm" if not debug_error else "fallback"
    }



@mcp.tool()
def compare_contracts(base: ContractText, candidate: ContractText) -> ComparisonResult:
    """
    Very simple comparison between two contracts.
    It groups differences by rough clause categories based on keywords.
    """
    categories = {
        "Term & Renewal": ["term", "auto-renew", "automatically renew", "renewal"],
        "Liability & Indemnity": ["liability", "indemnity"],
        "Data Security & Privacy": ["data", "security", "privacy"],
        "Termination": ["terminate", "termination"],
        "Pricing & Fees": ["fee", "price", "payment", "charges", "subscription"],
    }

    diffs: List[ComparisonDiff] = []

    for category, keywords in categories.items():
        base_snips = []
        cand_snips = []
        for kw in keywords:
            bs = _find_clause_snippet(base.text, kw)
            cs = _find_clause_snippet(candidate.text, kw)
            if bs:
                base_snips.append(bs)
            if cs:
                cand_snips.append(cs)

        if base_snips or cand_snips:
            left = "\n---\n".join(base_snips) if base_snips else "[No matching clause found]"
            right = "\n---\n".join(cand_snips) if cand_snips else "[No matching clause found]"
            comment = f"Review {category} clauses; wording differs between contracts."
            diffs.append(
                ComparisonDiff(
                    clause_category=category,
                    left_snippet=left,
                    right_snippet=right,
                    comment=comment,
                )
            )

    return ComparisonResult(
        left_contract_id=base.contract_id,
        right_contract_id=candidate.contract_id,
        differences=diffs,
    )


@mcp.tool()
def check_policy_compliance(
    contract: ContractText,
    policies: Optional[List[PolicyRule]] = None,
) -> List[PolicyIssue]:
    """
    Check contract text against structured policy rules and return issues.

    If policies is None or empty, loads sample_policies.json by default.
    Uses a mix of LLM-derived metadata (if available via a separate call) and regex.
    """
    if policies is None or len(policies) == 0:
        policies = _load_default_policies()

    issues: List[PolicyIssue] = []
    text = contract.text

    # We can optionally leverage the LLM-extracted metadata to improve checks
    # without forcing the caller to pass it in.
    meta = _call_llm_for_metadata(text)
    term_months = meta.get("term_months") or _extract_term_months_regex(text)
    liability_cap_months = _liability_cap_months_guess(text)
    has_non_us_residency = _has_data_residency_non_us(text)
    has_audit = _has_audit_rights(text)
    has_term_for_cause = _has_termination_for_cause(text)

    for rule in policies:
        # Term length check
        if rule.max_term_months is not None and term_months is not None:
            if term_months > rule.max_term_months:
                issues.append(
                    PolicyIssue(
                        rule_id=rule.id,
                        severity=rule.severity,
                        description=(
                            f"Term is {term_months} months which exceeds allowed "
                            f"maximum of {rule.max_term_months} months."
                        ),
                        clause_snippet=_find_clause_snippet(text, r"term"),
                    )
                )

        # Data residency
        if rule.require_data_residency_us_eu:
            if has_non_us_residency:
                issues.append(
                    PolicyIssue(
                        rule_id=rule.id,
                        severity=rule.severity,
                        description=(
                            "Contract appears to allow hosting or storing data "
                            "outside US/EU."
                        ),
                        clause_snippet=_find_clause_snippet(text, r"data"),
                    )
                )

        # Liability cap
        if (
            rule.max_liability_cap_months is not None
            and liability_cap_months is not None
        ):
            if liability_cap_months > rule.max_liability_cap_months:
                issues.append(
                    PolicyIssue(
                        rule_id=rule.id,
                        severity=rule.severity,
                        description=(
                            f"Liability cap of {liability_cap_months} months of fees "
                            f"exceeds allowed maximum of {rule.max_liability_cap_months} months."
                        ),
                        clause_snippet=_find_clause_snippet(text, r"liability"),
                    )
                )

        # Audit rights
        if rule.require_audit_rights and not has_audit:
            issues.append(
                PolicyIssue(
                    rule_id=rule.id,
                    severity=rule.severity,
                    description="Contract does not clearly provide audit rights.",
                    clause_snippet=_find_clause_snippet(text, r"audit"),
                )
            )

        # Termination for cause
        if rule.require_termination_for_cause and not has_term_for_cause:
            issues.append(
                PolicyIssue(
                    rule_id=rule.id,
                    severity=rule.severity,
                    description=(
                        "Contract does not clearly specify termination-for-cause rights."
                    ),
                    clause_snippet=_find_clause_snippet(text, r"termination"),
                )
            )

    return issues


@mcp.tool()
def generate_risk_summary(
    contract: ContractText,
    metadata: Dict[str, Any],
    issues: List[PolicyIssue],
) -> str:
    """
    Generate a plain-text risk summary suitable for an approval committee.
    """
    parties = metadata.get("parties") or []
    term_months = metadata.get("term_months")
    auto_renewal = metadata.get("auto_renewal")
    governing_law = metadata.get("governing_law")

    high_issues = [i for i in issues if i.severity.lower() == "high"]
    med_issues = [i for i in issues if i.severity.lower() == "medium"]

    if high_issues:
        risk_rating = "High"
    elif med_issues:
        risk_rating = "Medium"
    else:
        risk_rating = "Low"

    lines = []
    lines.append(f"Contract ID: {contract.contract_id}")
    if parties:
        lines.append(f"Parties: {', '.join(parties)}")
    if term_months:
        lines.append(f"Term: {term_months} months")
    if auto_renewal is not None:
        lines.append(f"Auto-renewal: {'Yes' if auto_renewal else 'No'}")
    if governing_law:
        lines.append(f"Governing Law: {governing_law}")

    lines.append("")
    lines.append(f"Overall Risk Rating: {risk_rating}")
    lines.append("")
    if issues:
        lines.append("Key Issues:")
        for issue in issues:
            lines.append(f"- [{issue.severity}] {issue.description} (Rule: {issue.rule_id})")
    else:
        lines.append("No policy issues detected based on current automated rules.")

    return "\n".join(lines)

@mcp.tool()
def analyze_contract_for_risk(contract: ContractText) -> RiskAnalysisResult:
    """
    High-level tool: analyze a contract for procurement / vendor risk.

    Steps:
      1. Use LLM to extract structured metadata.
      2. Load default policy rules (or use configured ones later).
      3. Run automated policy checks.
      4. Compute an overall risk rating.
      5. Generate a plain-text summary for an approval committee.

    Returns:
      RiskAnalysisResult with metadata, issues, risk_rating, and summary.
    """
    # 1) Extract metadata with the same logic used by extract_contract_metadata
    meta = _call_llm_for_metadata(contract.text)

    # Fallback: ensure term_months is populated if possible
    if meta.get("term_months") is None:
        meta["term_months"] = _extract_term_months_regex(contract.text)

    # 2) Load policies
    policies = _load_default_policies()

    # 3) Run policy checks (reuse existing logic)
    issues = check_policy_compliance(contract=contract, policies=policies)

    # 4) Compute overall risk rating
    high_issues = [i for i in issues if i.severity.lower() == "high"]
    med_issues = [i for i in issues if i.severity.lower() == "medium"]

    if high_issues:
        risk_rating = "High"
    elif med_issues:
        risk_rating = "Medium"
    else:
        risk_rating = "Low"

    # 5) Generate a narrative summary (reuse generate_risk_summary)
    summary_text = generate_risk_summary(
        contract=contract,
        metadata=meta,
        issues=issues,
    )

    return RiskAnalysisResult(
        metadata=meta,
        issues=issues,
        risk_rating=risk_rating,
        summary=summary_text,
    )

@mcp.tool()
def suggest_redlines_for_issues(
    contract: ContractText,
    issues: List[PolicyIssue]
) -> List[RedlineSuggestion]:
    """
    For each identified policy issue, propose concrete redline language
    to bring the clause closer to policy compliance.

    Inputs:
      - contract: full contract text + id
      - issues: list of PolicyIssue objects (from check_policy_compliance)

    Output:
      - List of RedlineSuggestion objects.
    """
    if not issues:
        return []

    suggestions = _call_llm_for_redlines(contract.text, issues)
    return suggestions

# ---------- Entrypoint ----------

if __name__ == "__main__":
    mcp.run()

