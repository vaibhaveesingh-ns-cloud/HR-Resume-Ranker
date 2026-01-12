"""
Temporal Client for HR Resume Ranker
Provides easy access to Temporal workflows from FastAPI endpoints
"""

import os
from typing import Optional
from temporalio.client import Client

# Global Temporal client instance
_temporal_client: Optional[Client] = None


async def get_temporal_client() -> Client:
    """
    Get or create Temporal client instance
    """
    global _temporal_client
    
    if _temporal_client is None:
        temporal_host = os.getenv("TEMPORAL_HOST", "localhost:7233")
        temporal_namespace = os.getenv("TEMPORAL_NAMESPACE", "default")
        
        _temporal_client = await Client.connect(
            temporal_host,
            namespace=temporal_namespace,
        )
    
    return _temporal_client


async def close_temporal_client():
    """
    Close Temporal client connection
    """
    global _temporal_client
    
    if _temporal_client is not None:
        await _temporal_client.close()
        _temporal_client = None
