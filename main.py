"""
ETL Documentation MCP Server - Hardened Version
================================================
Provides tools to query ETL job documentation from GitLab.
Supports: JOB_FraudDetectionScoring, JOB_InterestCalculation, JOB_TransactionProcessing

Key improvements:
- Robust error handling with detailed logging
- Fetches ALL docs from job directory (README, schema, glossary, data_flow, etc.)
- Better job name matching
- Connection testing on startup
"""

from mcp.server.fastmcp import FastMCP
from gitlab_client import GitLabClient, AVAILABLE_JOBS, JOB_SUMMARIES
import os
import json
import logging

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Create MCP server instance
mcp = FastMCP("etl-docs-mcp")

# Configuration from environment variables
GITLAB_URL = os.environ.get("GITLAB_URL", "http://192.168.1.167:9080")
GITLAB_TOKEN = os.environ.get("GITLAB_TOKEN", "")
GITLAB_PROJECT = os.environ.get("GITLAB_PROJECT", "banking-etl1/documentation")

logger.info(f"MCP Server Configuration:")
logger.info(f"  GITLAB_URL: {GITLAB_URL}")
logger.info(f"  GITLAB_PROJECT: {GITLAB_PROJECT}")
logger.info(f"  GITLAB_TOKEN: {'SET' if GITLAB_TOKEN else 'NOT SET'}")

# Initialize GitLab client
gitlab = GitLabClient(GITLAB_URL, GITLAB_TOKEN if GITLAB_TOKEN else None)


def match_job_name(job_name: str) -> str | None:
    """
    Match user input to an available job name.
    Handles variations like 'interest calculation', 'InterestCalculation', 'JOB_InterestCalculation'
    """
    if not job_name:
        return None
    
    # Normalize input
    normalized = job_name.upper().replace(" ", "").replace("_", "").replace("-", "")
    normalized = normalized.replace("JOB", "")
    
    for job in AVAILABLE_JOBS:
        # Normalize job name for comparison
        job_normalized = job.upper().replace("_", "").replace("JOB", "")
        
        if normalized == job_normalized:
            return job
        if normalized in job_normalized:
            return job
        if job_normalized in normalized:
            return job
    
    return None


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
    logger.info("list_etl_jobs called")
    return json.dumps({
        "available_jobs": AVAILABLE_JOBS,
        "count": len(AVAILABLE_JOBS),
        "hint": "Use get_job_documentation to get full docs, or get_job_summary for quick info"
    }, indent=2)


# -----------------------------------
# Tool 2: Get Job Summary/Metadata
# -----------------------------------
@mcp.tool("get_job_summary")
async def get_job_summary(job_name: str) -> str:
    """
    Get a quick summary and metadata for a specific ETL job.
    
    Args:
        job_name: Name of the ETL job (e.g., "JOB_InterestCalculation" or "interest calculation")
    
    Returns:
        JSON with job name, description, schedule, owner, and status
    """
    logger.info(f"get_job_summary called with: {job_name}")
    
    matched_job = match_job_name(job_name)
    
    if not matched_job:
        return json.dumps({
            "error": f"Job '{job_name}' not found",
            "available_jobs": AVAILABLE_JOBS,
            "hint": "Try 'JOB_InterestCalculation' or just 'interest calculation'"
        }, indent=2)
    
    summary = JOB_SUMMARIES.get(matched_job, {})
    logger.info(f"Returning summary for {matched_job}")
    return json.dumps(summary, indent=2)


# -----------------------------------
# Tool 3: Get Full Job Documentation
# -----------------------------------
@mcp.tool("get_job_documentation")
async def get_job_documentation(job_name: str) -> str:
    """
    Retrieve the full documentation for a specific ETL job from GitLab.
    This includes: README (overview, business rules, calculations), 
    schema, data_flow, glossary, and metadata.
    
    Args:
        job_name: Name of the ETL job (e.g., "JOB_InterestCalculation")
    
    Returns:
        Complete documentation content as markdown text
    """
    logger.info(f"get_job_documentation called with: {job_name}")
    
    matched_job = match_job_name(job_name)
    
    if not matched_job:
        return json.dumps({
            "error": f"Job '{job_name}' not found",
            "available_jobs": AVAILABLE_JOBS,
            "hint": "Try 'JOB_InterestCalculation' or just 'interest calculation'"
        }, indent=2)
    
    logger.info(f"Matched job: {matched_job}")
    
    # Try to fetch README.md first (main documentation)
    readme_path = f"jobs/{matched_job}/README.md"
    logger.info(f"Fetching: {readme_path}")
    
    content = gitlab.get_file_content(GITLAB_PROJECT, readme_path)
    
    if content:
        logger.info(f"Successfully retrieved README for {matched_job} ({len(content)} chars)")
        return f"# Documentation for {matched_job}\n\n{content}"
    else:
        logger.warning(f"Could not fetch README from GitLab for {matched_job}")
        # Return cached summary as fallback
        summary = JOB_SUMMARIES.get(matched_job, {})
        return json.dumps({
            "warning": "Could not fetch live documentation from GitLab",
            "job_name": matched_job,
            "cached_summary": summary,
            "gitlab_url": f"{GITLAB_URL}/{GITLAB_PROJECT}/-/tree/main/jobs/{matched_job}",
            "debug": {
                "gitlab_url_used": GITLAB_URL,
                "project": GITLAB_PROJECT,
                "file_path": readme_path
            },
            "hint": "Check if GitLab is accessible from the MCP server container"
        }, indent=2)


# -----------------------------------
# Tool 4: Get All Job Files
# -----------------------------------
@mcp.tool("get_all_job_files")
async def get_all_job_files(job_name: str) -> str:
    """
    Retrieve ALL documentation files for a job (README, schema, glossary, data_flow, metadata).
    
    Args:
        job_name: Name of the ETL job (e.g., "JOB_InterestCalculation")
    
    Returns:
        JSON with all file contents
    """
    logger.info(f"get_all_job_files called with: {job_name}")
    
    matched_job = match_job_name(job_name)
    
    if not matched_job:
        return json.dumps({
            "error": f"Job '{job_name}' not found",
            "available_jobs": AVAILABLE_JOBS
        }, indent=2)
    
    docs = gitlab.get_all_job_docs(GITLAB_PROJECT, matched_job)
    
    if docs:
        return json.dumps({
            "job_name": matched_job,
            "files_retrieved": list(docs.keys()),
            "file_count": len(docs),
            "contents": docs
        }, indent=2)
    else:
        return json.dumps({
            "warning": "Could not fetch documentation files from GitLab",
            "job_name": matched_job,
            "cached_summary": JOB_SUMMARIES.get(matched_job, {})
        }, indent=2)


# -----------------------------------
# Tool 5: Get Business Rules
# -----------------------------------
@mcp.tool("get_job_business_rules")
async def get_job_business_rules(job_name: str) -> str:
    """
    Get the business rules section for a specific ETL job.
    
    Args:
        job_name: Name of the ETL job (e.g., "JOB_InterestCalculation")
    
    Returns:
        Business rules with rule IDs, requirements, implementation details, and examples
    """
    logger.info(f"get_job_business_rules called with: {job_name}")
    
    doc = await get_job_documentation(job_name)
    
    if "error" in doc:
        return doc
    
    # Extract business rules section
    if "Business Rules" in doc:
        start = doc.find("## Business Rules")
        if start == -1:
            start = doc.find("Business Rules")
        
        end_markers = ["## Calculations", "## Data Sources", "## Data Targets", "## Configuration", "## Operations"]
        end = len(doc)
        for marker in end_markers:
            pos = doc.find(marker, start + 20)
            if pos != -1 and pos < end:
                end = pos
        
        rules_section = doc[start:end].strip()
        return rules_section
    else:
        return json.dumps({
            "message": f"No Business Rules section found for {job_name}",
            "hint": "Use get_job_documentation to see the full documentation"
        }, indent=2)


# -----------------------------------
# Tool 6: Get Calculations
# -----------------------------------
@mcp.tool("get_job_calculations")
async def get_job_calculations(job_name: str) -> str:
    """
    Get the calculations and formulas used by a specific ETL job.
    
    Args:
        job_name: Name of the ETL job (e.g., "JOB_InterestCalculation")
    
    Returns:
        Calculations with formulas, purposes, and examples
    """
    logger.info(f"get_job_calculations called with: {job_name}")
    
    doc = await get_job_documentation(job_name)
    
    if "error" in doc:
        return doc
    
    if "Calculations" in doc:
        start = doc.find("## Calculations")
        if start == -1:
            start = doc.find("Calculations")
        
        end_markers = ["## Data Sources", "## Data Targets", "## Configuration", "## Operations"]
        end = len(doc)
        for marker in end_markers:
            pos = doc.find(marker, start + 15)
            if pos != -1 and pos < end:
                end = pos
        
        calc_section = doc[start:end].strip()
        return calc_section
    else:
        return json.dumps({
            "message": f"No Calculations section found for {job_name}",
            "hint": "Use get_job_documentation to see the full documentation"
        }, indent=2)


# -----------------------------------
# Tool 7: Search Documentation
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
    """
    logger.info(f"search_job_documentation called with: {job_name}, term: {search_term}")
    
    doc = await get_job_documentation(job_name)
    
    if "error" in doc:
        return doc
    
    search_lower = search_term.lower()
    lines = doc.split('\n')
    matches = []
    
    for i, line in enumerate(lines):
        if search_lower in line.lower():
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
            "results": matches[:10]
        }, indent=2)
    else:
        return json.dumps({
            "job_name": job_name,
            "search_term": search_term,
            "matches_found": 0,
            "message": f"No matches found for '{search_term}'"
        }, indent=2)


# -----------------------------------
# Tool 8: Compare Jobs
# -----------------------------------
@mcp.tool("compare_etl_jobs")
async def compare_etl_jobs(job_name_1: str, job_name_2: str) -> str:
    """
    Compare two ETL jobs side by side.
    
    Args:
        job_name_1: First job name (e.g., "JOB_InterestCalculation")
        job_name_2: Second job name (e.g., "JOB_TransactionProcessing")
    
    Returns:
        Comparison of key attributes between the two jobs
    """
    logger.info(f"compare_etl_jobs called with: {job_name_1}, {job_name_2}")
    
    summary1_str = await get_job_summary(job_name_1)
    summary2_str = await get_job_summary(job_name_2)
    
    summary1 = json.loads(summary1_str)
    summary2 = json.loads(summary2_str)
    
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
# Start MCP server
# --------------------------------
if __name__ == "__main__":
    logger.info("Starting ETL Documentation MCP Server...")
    mcp.run()
