"""
Demo Script: Analyze All 20 Real Resumes
This script processes all resumes in the resumes/ folder through the Temporal workflow
Use this for demonstrating the full pipeline with real candidate data
"""

import asyncio
import base64
import json
import os
from datetime import datetime
from pathlib import Path

from temporalio.client import Client
from dotenv import load_dotenv

from temporal_app.workflows import (
    AnalyzeResumesWorkflow,
    AnalyzeResumesWorkflowInput,
    ResumeFile,
)


async def analyze_all_resumes():
    """Analyze all 20 resumes from the resumes folder"""
    
    print("\n" + "="*70)
    print("       ANALYZING ALL 20 RESUMES - TEMPORAL WORKFLOW")
    print("="*70)
    
    # Load environment
    load_dotenv()
    openai_api_key = os.getenv("OPENAI_API_KEY")
    
    if not openai_api_key:
        print("❌ OPENAI_API_KEY not set in .env file")
        return
    
    # Connect to Temporal
    print("\n🔌 Connecting to Temporal server...")
    client = await Client.connect("localhost:7233")
    print("✅ Connected to Temporal")
    
    # Load all resumes from resumes folder
    resumes_dir = Path(__file__).parent / "resumes"
    resume_files = []
    
    print(f"\n📂 Loading resumes from: {resumes_dir}")
    
    # Get all PDF and TXT files
    pdf_files = sorted(resumes_dir.glob("Resume_*.pdf"))
    txt_files = sorted(resumes_dir.glob("Resume_*.txt"))
    
    # Prefer TXT files (already extracted), fall back to PDF
    processed_ids = set()
    
    for txt_file in txt_files:
        resume_id = txt_file.stem  # e.g., "Resume_1"
        if resume_id not in processed_ids:
            with open(txt_file, 'rb') as f:
                content = f.read()
                content_base64 = base64.b64encode(content).decode('utf-8')
                resume_files.append(ResumeFile(
                    filename=txt_file.name,
                    content_base64=content_base64,
                ))
                processed_ids.add(resume_id)
                print(f"   ✓ Loaded: {txt_file.name}")
    
    print(f"\n📊 Total resumes loaded: {len(resume_files)}")
    
    # Create criteria for AI/ML Engineer role
    criteria = {
        "role_summary": "AI/ML Engineer with Python and LLM experience",
        "seniority": "junior-mid",
        "total_criteria": 5,
        "criteria": [
            {
                "id": "python_skills",
                "name": "Python Programming",
                "question": "Does the candidate have strong Python programming skills?",
                "rationale": "Core requirement for AI/ML development",
                "expected_evidence": ["Python", "programming", "development"],
                "leniency_note": "Academic projects count",
                "weight": 0.25,
                "fail_examples": [],
                "tags": ["skills"]
            },
            {
                "id": "ml_ai_exp",
                "name": "ML/AI Experience",
                "question": "Does the candidate have experience with ML/AI frameworks?",
                "rationale": "Essential for the role",
                "expected_evidence": ["TensorFlow", "PyTorch", "scikit-learn", "ML", "AI", "machine learning"],
                "leniency_note": "Coursework and projects acceptable",
                "weight": 0.25,
                "fail_examples": [],
                "tags": ["skills"]
            },
            {
                "id": "llm_genai",
                "name": "LLM/Generative AI",
                "question": "Does the candidate have experience with LLMs or Generative AI?",
                "rationale": "Key focus area",
                "expected_evidence": ["LLM", "LangChain", "OpenAI", "GPT", "Generative AI", "RAG", "embeddings"],
                "leniency_note": "Recent projects or learning acceptable",
                "weight": 0.25,
                "fail_examples": [],
                "tags": ["skills"]
            },
            {
                "id": "github_presence",
                "name": "GitHub Profile",
                "question": "Does the candidate have a GitHub profile with projects?",
                "rationale": "Shows practical coding experience",
                "expected_evidence": ["GitHub", "github.com", "repositories", "projects"],
                "leniency_note": "Quality over quantity",
                "weight": 0.15,
                "fail_examples": [],
                "tags": ["impact"]
            },
            {
                "id": "education",
                "name": "Relevant Education",
                "question": "Does the candidate have relevant educational background?",
                "rationale": "Foundation for technical work",
                "expected_evidence": ["Computer Science", "Engineering", "B.Tech", "MCA", "degree"],
                "leniency_note": "Self-taught with strong portfolio acceptable",
                "weight": 0.10,
                "fail_examples": [],
                "tags": ["background"]
            }
        ]
    }
    
    # Create workflow ID
    workflow_id = f"analyze-all-resumes-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
    
    print(f"\n🚀 Starting Temporal workflow: {workflow_id}")
    print("📋 Job Description: AI/ML Engineer with Python and LLM experience")
    print("🎯 Criteria: 5 evaluation criteria")
    print("⏳ This will take a few minutes (OpenAI API calls)...\n")
    
    # Start workflow
    result = await client.execute_workflow(
        AnalyzeResumesWorkflow.run,
        AnalyzeResumesWorkflowInput(
            jd="AI/ML Engineer with Python and LLM experience. Must have hands-on experience with LangChain, OpenAI APIs, or similar frameworks.",
            hr="Looking for candidates with practical AI/ML projects, preferably with GitHub profiles.",
            criteria_json=json.dumps(criteria),
            resumes=resume_files,
            require_github=False,
            openai_api_key=openai_api_key,
            openai_model="gpt-4o-mini",
            data_dir="data/all_resumes",
        ),
        id=workflow_id,
        task_queue="hr-resume-ranker-queue",
    )
    
    print("\n" + "="*70)
    print("                    ANALYSIS COMPLETE")
    print("="*70)
    print(f"\n✅ Workflow completed: {workflow_id}")
    print(f"📊 Total resumes analyzed: {len(result.results)}")
    print(f"⏰ Timestamp: {result.timestamp}")
    
    # Group results (must match workflow grouping labels)
    # Workflow currently outputs: strongly_consider, potential_fit, rejected
    strongly_consider = [r for r in result.results if r.group == "strongly_consider"]
    potential_fit = [r for r in result.results if r.group == "potential_fit"]
    rejected = [r for r in result.results if r.group == "rejected"]

    print(f"\n📈 RESULTS SUMMARY:")
    print(f"   🟢 Strongly Consider: {len(strongly_consider)} candidates")
    print(f"   🟡 Potential Fit: {len(potential_fit)} candidates")
    print(f"   🔴 Rejected: {len(rejected)} candidates")

    # Show top candidates
    if strongly_consider:
        print(f"\n⭐ TOP CANDIDATES (Strongly Consider):")
        for r in strongly_consider[:5]:  # Show top 5
            print(f"\n   📄 {r.resume_id}")
            print(f"      ✓ Criteria Met: {r.yes_count}/{r.yes_count + r.no_count}")
            print(f"      🔗 GitHub: {'Yes' if r.has_github else 'No'}")
            if r.has_github:
                print(f"      ⭐ GitHub Score: {r.github_score:.2f}")
            print(f"      💡 {r.group_reason}")
    
    print(f"\n💾 Results saved to: data/all_resumes/results_{result.timestamp.replace(':', '').replace('-', '').replace('.', '')[:15]}Z.json")
    print("="*70)
    
    return result


async def query_workflow_progress(workflow_id: str):
    """Query the progress of a running workflow"""
    client = await Client.connect("localhost:7233")
    handle = client.get_workflow_handle(workflow_id)
    
    try:
        progress = await handle.query(AnalyzeResumesWorkflow.get_progress)
        print(f"\n📊 Workflow Progress:")
        print(f"   Status: {progress.get('status')}")
        print(f"   Current Step: {progress.get('current_step')}")
        print(f"   Progress: {progress.get('progress_percent', 0):.1f}%")
        print(f"   Processed: {progress.get('processed_resumes')}/{progress.get('total_resumes')}")
    except Exception as e:
        print(f"⚠️ Could not query workflow: {e}")


if __name__ == "__main__":
    print("\n" + "="*70)
    print("  HR RESUME RANKER - Analyze All 20 Resumes Demo")
    print("="*70)
    print("\nThis script will:")
    print("  1. Load all 20 resumes from the resumes/ folder")
    print("  2. Start a Temporal workflow to analyze them")
    print("  3. Use OpenAI to evaluate candidates against criteria")
    print("  4. Display results grouped by match quality")
    print("\n⚠️  Make sure:")
    print("  - Temporal server is running (temporal server start-dev)")
    print("  - Worker is running (python start_worker.py)")
    print("  - OPENAI_API_KEY is set in .env")
    print("="*70)
    
    input("\nPress Enter to start analysis...")
    
    asyncio.run(analyze_all_resumes())
