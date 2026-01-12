"""
Temporal Worker for HR Resume Ranker
Runs all activities and workflows
"""

import asyncio
import os
import sys

from temporalio.client import Client
from temporalio.worker import Worker

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from temporal_app.workflows import (
    GenerateCriteriaWorkflow,
    AnalyzeResumesWorkflow,
    ExtractGithubLinksWorkflow,
    TranscribeAudioWorkflow,
)

from temporal_app.activities import (
    generate_criteria_activity,
    extract_resume_text_activity,
    extract_links_activity,
    fetch_github_stats_activity,
    analyze_resumes_with_openai_activity,
    save_results_activity,
    extract_github_links_debug_activity,
    transcribe_audio_activity,
)


async def main():
    """
    Start Temporal worker
    """
    # Load environment variables
    from utils import load_env
    load_env()
    
    # Connect to Temporal
    temporal_host = os.getenv("TEMPORAL_HOST", "localhost:7233")
    temporal_namespace = os.getenv("TEMPORAL_NAMESPACE", "default")
    task_queue = os.getenv("TEMPORAL_TASK_QUEUE", "hr-resume-ranker-queue")
    
    print(f"Connecting to Temporal at {temporal_host}")
    print(f"Namespace: {temporal_namespace}")
    print(f"Task Queue: {task_queue}")
    
    client = await Client.connect(
        temporal_host,
        namespace=temporal_namespace,
    )
    
    # Create worker
    worker = Worker(
        client,
        task_queue=task_queue,
        workflows=[
            GenerateCriteriaWorkflow,
            AnalyzeResumesWorkflow,
            ExtractGithubLinksWorkflow,
            TranscribeAudioWorkflow,
        ],
        activities=[
            generate_criteria_activity,
            extract_resume_text_activity,
            extract_links_activity,
            fetch_github_stats_activity,
            analyze_resumes_with_openai_activity,
            save_results_activity,
            extract_github_links_debug_activity,
            transcribe_audio_activity,
        ],
    )
    
    print(f"\n{'='*60}")
    print(f"🚀 HR Resume Ranker Temporal Worker Started")
    print(f"{'='*60}")
    print(f"Task Queue: {task_queue}")
    print(f"Workflows: 4")
    print(f"Activities: 8")
    print(f"{'='*60}\n")
    
    # Run worker
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
