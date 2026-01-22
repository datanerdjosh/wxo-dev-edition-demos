"""
ETL Documentation MCP Server

Provides tools to query ETL job documentation from a local GitLab repository.
Supports: JOB_FraudDetectionScoring, JOB_InterestCalculation, JOB_TransactionProcessing
"""

from mcp.server.fastmcp import FastMCP
from gitlab_client import GitLabClient, AVAILABLE_JOBS, JOB_SUMMARIES
import os
import json

# Create MCP server instance
mcp = FastMCP("etl-docs-mcp")

# Configuration from environment variables
GITLAB_URL = os.environ.get("GITLAB_URL", "http://host.docker.internal:9080")
GITLAB_TOKEN = os.environ.get("GITLAB_TOKEN", "")  # Optional for public repos
GITLAB_PROJECT = os.environ.get("GITLAB_PROJECT", "banking-etl1/documentation")

# Initialize GitLab client
gitlab = GitLabClient(GITLAB_URL, GITLAB_TOKEN if GITLAB_TOKEN else None)


# -----------------------------------
# Tool 1: List Available ETL Jobs
# -----------------------------------
@mcp.tool("list_etl_jobs")
async def list_etl_jobs() -> str:
    """
    List all available ETL jobs that have documentation.
    Returns a list of job names that can be queried for details.
    
    Example:
        list_etl_jobs() -> ["JOB_FraudDetectionScoring", "JOB_InterestCalculation", "JOB_TransactionProcessing"]
    """
    return json.dumps({
        "available_jobs": AVAILABLE_JOBS,
        "count": len(AVAILABLE_JOBS),
        "hint": "Use get_job_summary or get_job_documentation to learn more about a specific job"
    }, indent=2)


# -----------------------------------
# Tool 2: Get Job Summary/Metadata
# -----------------------------------
@mcp.tool("get_job_summary")
async def get_job_summary(job_name: str) -> str:
    """
    Get a quick summary and metadata for a specific ETL job.
    
    Args:
        job_name: Name of the ETL job (e.g., "JOB_InterestCalculation")
    
    Returns:
        JSON with job name, description, schedule, owner, and status
    
    Example:
        get_job_summary("JOB_InterestCalculation") -> {name, description, schedule, owner, status}
    """
    # Normalize job name
    job_name_upper = job_name.upper()
    matched_job = None
    
    for job in AVAILABLE_JOBS:
        if job.upper() == job_name_upper or job_name_upper in job.upper():
            matched_job = job
            break
    
    if not matched_job:
        return json.dumps({
            "error": f"Job '{job_name}' not found",
            "available_jobs": AVAILABLE_JOBS
        }, indent=2)
    
    summary = JOB_SUMMARIES.get(matched_job, {})
    return json.dumps(summary, indent=2)


# -----------------------------------
# Tool 3: Get Full Job Documentation
# -----------------------------------
@mcp.tool("get_job_documentation")
async def get_job_documentation(job_name: str) -> str:
    """
    Retrieve the full documentation for a specific ETL job from GitLab.
    This includes business context, technical overview, business rules, 
    calculations, data sources, and operational details.
    
    Args:
        job_name: Name of the ETL job (e.g., "JOB_InterestCalculation")
    
    Returns:
        Complete documentation content as markdown text
    
    Example:
        get_job_documentation("JOB_InterestCalculation") -> Full markdown documentation
    """
    # Normalize job name
    matched_job = None
    job_name_check = job_name.upper().replace("JOB_", "")
    
    for job in AVAILABLE_JOBS:
        if job.upper() == job_name.upper() or job_name_check in job.upper():
            matched_job = job
            break
    
    if not matched_job:
        return json.dumps({
            "error": f"Job '{job_name}' not found",
            "available_jobs": AVAILABLE_JOBS,
            "hint": "Try using the exact job name like 'JOB_InterestCalculation'"
        }, indent=2)
    
    # Fetch documentation from GitLab
    # Try different possible file paths
    possible_paths = [
        f"jobs/{matched_job}/README.md",
        f"jobs/{matched_job}/documentation.md",
        f"jobs/{matched_job}.md",
        f"{matched_job}/README.md",
        f"{matched_job}.md"
    ]
    
    content = None
    for path in possible_paths:
        content = gitlab.get_file_content(GITLAB_PROJECT, path)
        if content:
            break
    
    if content:
        return f"# Documentation for {matched_job}\n\n{content}"
    else:
        # Return cached summary if GitLab is unavailable
        summary = JOB_SUMMARIES.get(matched_job, {})
        return json.dumps({
            "warning": "Could not fetch live documentation from GitLab",
            "job_name": matched_job,
            "cached_summary": summary,
            "gitlab_url": f"{GITLAB_URL}/{GITLAB_PROJECT}/-/tree/main/jobs/{matched_job}",
            "hint": "Check if GitLab is running and accessible"
        }, indent=2)


# -----------------------------------
# Tool 4: Get Business Rules
# -----------------------------------
@mcp.tool("get_job_business_rules")
async def get_job_business_rules(job_name: str) -> str:
    """
    Get the business rules section for a specific ETL job.
    Business rules define the logic applied during data transformation.
    
    Args:
        job_name: Name of the ETL job (e.g., "JOB_InterestCalculation")
    
    Returns:
        Business rules with rule IDs, requirements, implementation details, and examples
    
    Example:
        get_job_business_rules("JOB_InterestCalculation") -> Business rules table
    """
    # Get full documentation first
    doc = await get_job_documentation(job_name)
    
    if "error" in doc:
        return doc
    
    # Extract business rules section
    if "Business Rules" in doc:
        start = doc.find("Business Rules")
        # Find the next major section
        end_markers = ["Calculations", "Data Sources", "Data Targets", "Configuration", "Operations"]
        end = len(doc)
        for marker in end_markers:
            pos = doc.find(marker, start + 20)
            if pos != -1 and pos < end:
                end = pos
        
        rules_section = doc[start:end].strip()
        return f"# Business Rules\n\n{rules_section}"
    else:
        return json.dumps({
            "message": f"No explicit Business Rules section found for {job_name}",
            "hint": "Use get_job_documentation to see the full documentation"
        }, indent=2)


# -----------------------------------
# Tool 5: Get Calculations/Formulas
# -----------------------------------
@mcp.tool("get_job_calculations")
async def get_job_calculations(job_name: str) -> str:
    """
    Get the calculations and formulas used by a specific ETL job.
    
    Args:
        job_name: Name of the ETL job (e.g., "JOB_InterestCalculation")
    
    Returns:
        Calculations with formulas, purposes, and examples
    
    Example:
        get_job_calculations("JOB_InterestCalculation") -> Calculation formulas
    """
    # Get full documentation first
    doc = await get_job_documentation(job_name)
    
    if "error" in doc:
        return doc
    
    # Extract calculations section
    if "Calculations" in doc:
        start = doc.find("Calculations")
        # Find the next major section
        end_markers = ["Data Sources", "Data Targets", "Configuration", "Operations"]
        end = len(doc)
        for marker in end_markers:
            pos = doc.find(marker, start + 15)
            if pos != -1 and pos < end:
                end = pos
        
        calc_section = doc[start:end].strip()
        return f"# Calculations\n\n{calc_section}"
    else:
        return json.dumps({
            "message": f"No explicit Calculations section found for {job_name}",
            "hint": "Use get_job_documentation to see the full documentation"
        }, indent=2)


# -----------------------------------
# Tool 6: Search Documentation
# -----------------------------------
@mcp.tool("search_job_documentation")
async def search_job_documentation(job_name: str, search_term: str) -> str:
    """
    Search for a specific term within a job's documentation.
    
    Args:
        job_name: Name of the ETL job (e.g., "JOB_InterestCalculation")
        search_term: Term to search for (e.g., "promotional rate", "floor", "GL posting")
    
    Returns:
        Relevant excerpts containing the search term
    
    Example:
        search_job_documentation("JOB_InterestCalculation", "promotional rate") -> Matching sections
    """
    doc = await get_job_documentation(job_name)
    
    if "error" in doc:
        return doc
    
    search_lower = search_term.lower()
    lines = doc.split('\n')
    matches = []
    
    for i, line in enumerate(lines):
        if search_lower in line.lower():
            # Get context (2 lines before and after)
            start = max(0, i - 2)
            end = min(len(lines), i + 3)
            context = '\n'.join(lines[start:end])
            matches.append({
                "line_number": i + 1,
                "context": context
            })
    
    if matches:
        return json.dumps({
            "job_name": job_name,
            "search_term": search_term,
            "matches_found": len(matches),
            "results": matches[:10]  # Limit to 10 matches
        }, indent=2)
    else:
        return json.dumps({
            "job_name": job_name,
            "search_term": search_term,
            "matches_found": 0,
            "message": f"No matches found for '{search_term}'"
        }, indent=2)


# -----------------------------------
# Tool 7: Compare Jobs
# -----------------------------------
@mcp.tool("compare_etl_jobs")
async def compare_etl_jobs(job_name_1: str, job_name_2: str) -> str:
    """
    Compare two ETL jobs side by side (summary comparison).
    
    Args:
        job_name_1: First job name (e.g., "JOB_InterestCalculation")
        job_name_2: Second job name (e.g., "JOB_TransactionProcessing")
    
    Returns:
        Comparison of key attributes between the two jobs
    
    Example:
        compare_etl_jobs("JOB_InterestCalculation", "JOB_TransactionProcessing")
    """
    summary1 = json.loads(await get_job_summary(job_name_1))
    summary2 = json.loads(await get_job_summary(job_name_2))
    
    if "error" in summary1:
        return json.dumps(summary1, indent=2)
    if "error" in summary2:
        return json.dumps(summary2, indent=2)
    
    comparison = {
        "comparison": {
            "job_1": summary1,
            "job_2": summary2
        },
        "differences": {
            "schedule": {
                "job_1": summary1.get("schedule"),
                "job_2": summary2.get("schedule")
            },
            "owner": {
                "job_1": summary1.get("owner"),
                "job_2": summary2.get("owner")
            }
        }
    }
    
    return json.dumps(comparison, indent=2)


# --------------------------------
# Start MCP server if run directly
# --------------------------------
if __name__ == "__main__":
    mcp.run()
