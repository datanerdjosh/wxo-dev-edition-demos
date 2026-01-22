"""
GitLab Client for ETL Documentation MCP Server
Hardened version with robust error handling and logging
"""

import httpx
import json
import logging
from typing import Optional, List, Dict
import urllib.parse

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class GitLabClient:
    """Client for interacting with GitLab repository."""
    
    def __init__(self, base_url: str, private_token: Optional[str] = None):
        self.base_url = base_url.rstrip('/')
        self.headers = {"Accept": "application/json"}
        if private_token:
            self.headers["PRIVATE-TOKEN"] = private_token
        logger.info(f"GitLabClient initialized with base_url: {self.base_url}")
    
    def _encode_path(self, path: str) -> str:
        """URL encode a file path for GitLab API."""
        return urllib.parse.quote(path, safe='')
    
    def _encode_project(self, project_path: str) -> str:
        """URL encode project path for GitLab API."""
        return urllib.parse.quote(project_path, safe='')
    
    def get_file_content(self, project_path: str, file_path: str, ref: str = "main") -> Optional[str]:
        """
        Fetch raw file content from GitLab repository.
        """
        project_id = self._encode_project(project_path)
        encoded_file_path = self._encode_path(file_path)
        
        url = f"{self.base_url}/api/v4/projects/{project_id}/repository/files/{encoded_file_path}/raw"
        params = {"ref": ref}
        
        logger.info(f"Fetching file: {url}")
        
        try:
            with httpx.Client(timeout=30.0, follow_redirects=True) as client:
                response = client.get(url, headers=self.headers, params=params)
                
                if response.status_code == 200:
                    content = response.text
                    logger.info(f"Successfully fetched {file_path} ({len(content)} chars)")
                    return content
                else:
                    logger.error(f"GitLab API error: {response.status_code}")
                    return None
        except Exception as e:
            logger.error(f"Error fetching file: {type(e).__name__}: {e}")
            return None
    
    def list_directory(self, project_path: str, directory_path: str, ref: str = "main") -> List[Dict]:
        """
        List files in a GitLab repository directory.
        """
        project_id = self._encode_project(project_path)
        
        url = f"{self.base_url}/api/v4/projects/{project_id}/repository/tree"
        params = {"path": directory_path, "ref": ref}
        
        try:
            with httpx.Client(timeout=30.0, follow_redirects=True) as client:
                response = client.get(url, headers=self.headers, params=params)
                
                if response.status_code == 200:
                    return response.json()
                else:
                    return []
        except Exception as e:
            logger.error(f"Error listing directory: {e}")
            return []
    
    def get_all_job_docs(self, project_path: str, job_name: str, ref: str = "main") -> Dict[str, str]:
        """
        Fetch all documentation files for a job.
        """
        docs = {}
        directory_path = f"jobs/{job_name}"
        
        files = self.list_directory(project_path, directory_path, ref)
        
        for file_info in files:
            if file_info.get('type') == 'blob':
                file_path = file_info.get('path', '')
                file_name = file_info.get('name', '')
                
                content = self.get_file_content(project_path, file_path, ref)
                if content:
                    docs[file_name] = content
        
        return docs


AVAILABLE_JOBS = [
    "JOB_FraudDetectionScoring",
    "JOB_InterestCalculation", 
    "JOB_TransactionProcessing"
]

JOB_SUMMARIES = {
    "JOB_FraudDetectionScoring": {
        "name": "JOB_FraudDetectionScoring",
        "description": "Analyzes transactions in real-time to detect and score potential fraudulent activity",
        "schedule": "Continuous / Near real-time",
        "owner": "fraud-operations",
        "status": "PROD"
    },
    "JOB_InterestCalculation": {
        "name": "JOB_InterestCalculation",
        "description": "Processes ~2.5M deposit accounts nightly to compute daily interest accruals with support for fixed, variable, and tiered rates",
        "schedule": "Daily 11:30 PM EST",
        "owner": "treasury-operations",
        "status": "PROD"
    },
    "JOB_TransactionProcessing": {
        "name": "JOB_TransactionProcessing",
        "description": "Processes daily transaction batches for posting to accounts and GL reconciliation",
        "schedule": "Daily batch processing",
        "owner": "core-banking-ops",
        "status": "PROD"
    }
}