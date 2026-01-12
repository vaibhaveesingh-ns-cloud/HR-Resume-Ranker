"""
FastAPI Main Application with Temporal Integration
All endpoints now use Temporal workflows for durability and observability
"""

import os
import json
import base64
from datetime import datetime
from typing import List, Dict, Any

from fastapi import FastAPI, UploadFile, File, Form, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from models import QuestionsDoc
from utils import load_env, extract_github_links
from temporal_app.client import get_temporal_client, close_temporal_client
from temporal_app.workflows import (
    GenerateCriteriaWorkflow,
    GenerateCriteriaWorkflowInput,
    AnalyzeResumesWorkflow,
    AnalyzeResumesWorkflowInput,
    ResumeFile,
    ExtractGithubLinksWorkflow,
    ExtractGithubLinksWorkflowInput,
    TranscribeAudioWorkflow,
    TranscribeAudioWorkflowInput,
)

# Ensure env and data dir
load_env()
DATA_DIR = os.path.join(os.getcwd(), "data")
os.makedirs(DATA_DIR, exist_ok=True)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL_CRITERIA = os.getenv("OPENAI_MODEL_CRITERIA", "gpt-4o-mini")
OPENAI_MODEL_MATCH = os.getenv("OPENAI_MODEL_MATCH", "gpt-4o-mini")
TEMPORAL_TASK_QUEUE = os.getenv("TEMPORAL_TASK_QUEUE", "hr-resume-ranker-queue")

app = FastAPI(title="HR Resume Ranker API (Temporal-Powered)", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================================
# Lifecycle Events
# ============================================================================

@app.on_event("startup")
async def startup_event():
    """Initialize Temporal client on startup"""
    print("🚀 Initializing Temporal client...")
    await get_temporal_client()
    print("✅ Temporal client ready")


@app.on_event("shutdown")
async def shutdown_event():
    """Close Temporal client on shutdown"""
    print("🛑 Closing Temporal client...")
    await close_temporal_client()
    print("✅ Temporal client closed")


# ============================================================================
# Debug Endpoints
# ============================================================================

class ExtractGithubBody(BaseModel):
    text: str


@app.post("/debug/extract_github")
async def debug_extract_github(body: ExtractGithubBody) -> Dict[str, Any]:
    """
    Debug endpoint to extract GitHub links from text
    Now powered by Temporal workflow
    """
    try:
        if not OPENAI_API_KEY:
            # Fallback to direct extraction if no API key
            links = extract_github_links(body.text or "")
            return {"links": links, "source": "direct"}
        
        client = await get_temporal_client()
        
        # Generate unique workflow ID
        workflow_id = f"extract-github-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
        
        # Start workflow
        result = await client.execute_workflow(
            ExtractGithubLinksWorkflow.run,
            ExtractGithubLinksWorkflowInput(text=body.text),
            id=workflow_id,
            task_queue=TEMPORAL_TASK_QUEUE,
        )
        
        return {"links": result.links, "source": "temporal"}
    except Exception as e:
        return {"error": str(e)}


# ============================================================================
# Criteria Generation
# ============================================================================

class CriteriaRequest(BaseModel):
    jd: str
    hr: str = ""
    n: int = 8
    seniority: str = "intern"


@app.post("/criteria/generate")
async def generate_criteria(req: CriteriaRequest) -> Dict[str, Any]:
    """
    Generate evaluation criteria using Temporal workflow
    Provides durability and retry logic
    """
    if not OPENAI_API_KEY:
        return {"error": "OPENAI_API_KEY not set"}
    
    try:
        client = await get_temporal_client()
        
        # Generate unique workflow ID
        workflow_id = f"generate-criteria-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
        
        # Start workflow
        result = await client.execute_workflow(
            GenerateCriteriaWorkflow.run,
            GenerateCriteriaWorkflowInput(
                jd=req.jd,
                hr=req.hr,
                n=req.n,
                seniority=req.seniority,
                openai_api_key=OPENAI_API_KEY,
                openai_model=OPENAI_MODEL_CRITERIA,
            ),
            id=workflow_id,
            task_queue=TEMPORAL_TASK_QUEUE,
        )
        
        return result.criteria_doc
    except Exception as e:
        return {"error": f"Workflow execution failed: {str(e)}"}


# ============================================================================
# Resume Analysis
# ============================================================================

@app.post("/analyze")
async def analyze(
    jd: str = Form(""),
    hr: str = Form(""),
    criteria_json: str = Form(...),
    resumes: List[UploadFile] = File(...),
    require_github: bool = Form(False),
) -> Dict[str, Any]:
    """
    Analyze resumes using Temporal workflow
    Provides parallel processing, retry logic, and full observability
    """
    if not OPENAI_API_KEY:
        return {"error": "OPENAI_API_KEY not set"}
    
    try:
        # Validate criteria JSON
        try:
            criteria_doc: Dict[str, Any] = json.loads(criteria_json)
        except Exception as e:
            return {"error": f"Invalid criteria_json: {e}"}
        
        # Prepare resume files with base64 encoding
        resume_files: List[ResumeFile] = []
        
        for f in resumes:
            print(f"--- Processing file: {f.filename} ---")
            content = await f.read()
            content_base64 = base64.b64encode(content).decode('utf-8')
            
            resume_files.append(ResumeFile(
                filename=f.filename,
                content_base64=content_base64,
            ))
        
        # Get Temporal client
        client = await get_temporal_client()
        
        # Generate unique workflow ID
        workflow_id = f"analyze-resumes-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
        
        print(f"\n{'='*60}")
        print(f"🚀 Starting Temporal Workflow: {workflow_id}")
        print(f"{'='*60}")
        print(f"Resumes: {len(resume_files)}")
        print(f"Criteria: {len(criteria_doc.get('criteria', []))}")
        print(f"Require GitHub: {require_github}")
        print(f"{'='*60}\n")
        
        # Start workflow
        result = await client.execute_workflow(
            AnalyzeResumesWorkflow.run,
            AnalyzeResumesWorkflowInput(
                jd=jd,
                hr=hr,
                criteria_json=criteria_json,
                resumes=resume_files,
                require_github=require_github,
                openai_api_key=OPENAI_API_KEY,
                openai_model=OPENAI_MODEL_MATCH,
                data_dir=DATA_DIR,
            ),
            id=workflow_id,
            task_queue=TEMPORAL_TASK_QUEUE,
        )
        
        # Convert dataclass results to dict
        results_dict = []
        for r in result.results:
            results_dict.append({
                "resume_id": r.resume_id,
                "answers": r.answers,
                "yes_count": r.yes_count,
                "no_count": r.no_count,
                "has_github": r.has_github,
                "github_url": r.github_url,
                "github_candidates": r.github_candidates,
                "github_stats": r.github_stats,
                "github_score": r.github_score,
                "has_linkedin": r.has_linkedin,
                "linkedin_url": r.linkedin_url,
                "linkedin_candidates": r.linkedin_candidates,
                "group": r.group,
                "group_reason": r.group_reason,
            })
        
        print(f"\n{'='*60}")
        print(f"✅ Workflow Completed: {workflow_id}")
        print(f"{'='*60}")
        print(f"Results: {len(results_dict)}")
        print(f"Timestamp: {result.timestamp}")
        print(f"{'='*60}\n")
        
        return {
            "results": results_dict,
            "timestamp": result.timestamp,
            "workflow_id": workflow_id,
        }
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"error": f"Workflow execution failed: {str(e)}"}


# ============================================================================
# ASR (Speech-to-Text) Endpoints
# ============================================================================

@app.post("/transcribe")
async def transcribe_audio(
    audio: UploadFile = File(...),
    prompt: str = Form(None),
    response_format: str = Form("json"),
    temperature: float = Form(None),
) -> Dict[str, Any]:
    """
    Transcribe audio using Temporal workflow
    Provides retry logic and durability
    """
    if not OPENAI_API_KEY:
        return {"error": "OPENAI_API_KEY not set"}
    
    try:
        # Read audio file
        file_bytes = await audio.read()
        file_bytes_base64 = base64.b64encode(file_bytes).decode('utf-8')
        
        # Get Temporal client
        client = await get_temporal_client()
        
        # Generate unique workflow ID
        workflow_id = f"transcribe-audio-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
        
        # Start workflow
        result = await client.execute_workflow(
            TranscribeAudioWorkflow.run,
            TranscribeAudioWorkflowInput(
                file_bytes_base64=file_bytes_base64,
                filename=audio.filename or "audio",
                content_type=audio.content_type,
                openai_api_key=OPENAI_API_KEY,
                model=os.getenv("OPENAI_ASR_MODEL", "gpt-4o-mini-transcribe"),
                prompt=prompt,
                response_format=response_format,
                temperature=temperature,
            ),
            id=workflow_id,
            task_queue=TEMPORAL_TASK_QUEUE,
        )
        
        return {
            "transcription": result.transcription,
            "workflow_id": workflow_id,
        }
        
    except Exception as e:
        return {"error": f"Transcription failed: {str(e)}"}


# ============================================================================
# Artifact Management
# ============================================================================

@app.get("/artifacts/results")
def list_results() -> Dict[str, Any]:
    """List all saved result files"""
    try:
        files = sorted([
            f for f in os.listdir(DATA_DIR)
            if f.startswith("results_") and f.endswith(".json")
        ])
        return {"files": files}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/artifacts/criteria")
def list_criteria() -> Dict[str, Any]:
    """List all saved criteria files"""
    try:
        files = sorted([
            f for f in os.listdir(DATA_DIR)
            if f.startswith("criteria_final_") and f.endswith(".json")
        ])
        return {"files": files}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/artifacts/download")
def download_artifact(
    kind: str = Query(..., pattern="^(results|criteria)$"),
    file: str = Query(...)
):
    """Download a specific artifact file"""
    fname_prefix = "results_" if kind == "results" else "criteria_final_"
    if not (file.startswith(fname_prefix) and file.endswith(".json")):
        return JSONResponse(status_code=400, content={"error": "invalid file name"})
    
    path = os.path.join(DATA_DIR, file)
    if not os.path.exists(path):
        return JSONResponse(status_code=404, content={"error": "not found"})
    
    return FileResponse(path, media_type="application/json", filename=file)


# ============================================================================
# Workflow Management Endpoints (Signals, Queries, Status)
# ============================================================================

@app.get("/workflow/{workflow_id}/status")
async def get_workflow_status(workflow_id: str) -> Dict[str, Any]:
    """
    Query workflow status using Temporal Query feature
    Demonstrates: Temporal Queries
    """
    try:
        client = await get_temporal_client()
        handle = client.get_workflow_handle(workflow_id)
        
        # Query the workflow
        status = await handle.query(AnalyzeResumesWorkflow.get_status)
        
        return {
            "workflow_id": workflow_id,
            "status": status,
        }
    except Exception as e:
        return {"error": str(e)}


@app.get("/workflow/{workflow_id}/progress")
async def get_workflow_progress(workflow_id: str) -> Dict[str, Any]:
    """
    Query detailed workflow progress
    Demonstrates: Temporal Queries with complex return types
    """
    try:
        client = await get_temporal_client()
        handle = client.get_workflow_handle(workflow_id)
        
        # Query detailed progress
        progress = await handle.query(AnalyzeResumesWorkflow.get_progress)
        
        return {
            "workflow_id": workflow_id,
            "progress": progress,
        }
    except Exception as e:
        return {"error": str(e)}


@app.post("/workflow/{workflow_id}/cancel")
async def cancel_workflow(workflow_id: str) -> Dict[str, Any]:
    """
    Send cancel signal to a running workflow
    Demonstrates: Temporal Signals for graceful cancellation
    """
    try:
        client = await get_temporal_client()
        handle = client.get_workflow_handle(workflow_id)
        
        # Send cancel signal
        await handle.signal(AnalyzeResumesWorkflow.cancel)
        
        return {
            "workflow_id": workflow_id,
            "message": "Cancel signal sent",
        }
    except Exception as e:
        return {"error": str(e)}


@app.get("/workflow/{workflow_id}/result")
async def get_workflow_result(workflow_id: str) -> Dict[str, Any]:
    """
    Get the final result of a completed workflow
    """
    try:
        client = await get_temporal_client()
        handle = client.get_workflow_handle(workflow_id)
        
        # Get result (will wait if not completed)
        result = await handle.result()
        
        # Convert dataclass results to dict
        if hasattr(result, 'results'):
            results_dict = []
            for r in result.results:
                results_dict.append({
                    "resume_id": r.resume_id,
                    "yes_count": r.yes_count,
                    "no_count": r.no_count,
                    "group": r.group,
                    "group_reason": r.group_reason,
                })
            return {
                "workflow_id": workflow_id,
                "results": results_dict,
                "timestamp": result.timestamp,
            }
        
        return {
            "workflow_id": workflow_id,
            "result": str(result),
        }
    except Exception as e:
        return {"error": str(e)}


# ============================================================================
# Async Workflow Endpoints (Start and Poll Pattern)
# ============================================================================

@app.post("/analyze/async")
async def analyze_async(
    jd: str = Form(""),
    hr: str = Form(""),
    criteria_json: str = Form(...),
    resumes: List[UploadFile] = File(...),
    require_github: bool = Form(False),
) -> Dict[str, Any]:
    """
    Start resume analysis workflow asynchronously
    Returns workflow_id immediately for polling
    Demonstrates: Async workflow execution pattern
    """
    if not OPENAI_API_KEY:
        return {"error": "OPENAI_API_KEY not set"}
    
    try:
        # Validate criteria JSON
        try:
            criteria_doc: Dict[str, Any] = json.loads(criteria_json)
        except Exception as e:
            return {"error": f"Invalid criteria_json: {e}"}
        
        # Prepare resume files
        resume_files: List[ResumeFile] = []
        for f in resumes:
            content = await f.read()
            content_base64 = base64.b64encode(content).decode('utf-8')
            resume_files.append(ResumeFile(
                filename=f.filename,
                content_base64=content_base64,
            ))
        
        client = await get_temporal_client()
        workflow_id = f"analyze-resumes-{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
        
        # Start workflow WITHOUT waiting for result
        handle = await client.start_workflow(
            AnalyzeResumesWorkflow.run,
            AnalyzeResumesWorkflowInput(
                jd=jd,
                hr=hr,
                criteria_json=criteria_json,
                resumes=resume_files,
                require_github=require_github,
                openai_api_key=OPENAI_API_KEY,
                openai_model=OPENAI_MODEL_MATCH,
                data_dir=DATA_DIR,
            ),
            id=workflow_id,
            task_queue=TEMPORAL_TASK_QUEUE,
        )
        
        return {
            "workflow_id": workflow_id,
            "status": "started",
            "message": "Workflow started. Poll /workflow/{workflow_id}/progress for status.",
        }
        
    except Exception as e:
        return {"error": str(e)}


# ============================================================================
# Health Check
# ============================================================================

@app.get("/health")
async def health_check() -> Dict[str, Any]:
    """Health check endpoint with Temporal status"""
    try:
        client = await get_temporal_client()
        temporal_status = "connected"
    except Exception as e:
        temporal_status = f"error: {str(e)}"
    
    return {
        "status": "healthy",
        "temporal": temporal_status,
        "openai_configured": bool(OPENAI_API_KEY),
    }


@app.get("/")
async def root():
    """Root endpoint with API information"""
    return {
        "name": "HR Resume Ranker API",
        "version": "2.0.0",
        "powered_by": "Temporal",
        "endpoints": {
            "criteria": "/criteria/generate",
            "analyze": "/analyze",
            "transcribe": "/transcribe",
            "debug": "/debug/extract_github",
            "artifacts": "/artifacts/{results|criteria}",
            "health": "/health",
            "docs": "/docs",
        }
    }
