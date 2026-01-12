"""
Temporal Workflows for HR Resume Ranker
Orchestrates all resume analysis operations with durability and fault tolerance
"""

import asyncio
import base64
from datetime import timedelta
from typing import List, Dict, Any
from dataclasses import dataclass

from temporalio import workflow
from temporalio.common import RetryPolicy

# Import activity types
with workflow.unsafe.imports_passed_through():
    from temporal_app.activities import (
        # Criteria generation
        GenerateCriteriaInput,
        GenerateCriteriaOutput,
        generate_criteria_activity,
        
        # Resume processing
        ExtractResumeTextInput,
        ExtractResumeTextOutput,
        extract_resume_text_activity,
        
        ExtractLinksInput,
        ExtractLinksOutput,
        extract_links_activity,
        
        FetchGithubStatsInput,
        FetchGithubStatsOutput,
        fetch_github_stats_activity,
        
        AnalyzeResumesWithOpenAIInput,
        AnalyzeResumesWithOpenAIOutput,
        analyze_resumes_with_openai_activity,
        
        SaveResultsInput,
        SaveResultsOutput,
        save_results_activity,
        
        # Debug
        ExtractGithubLinksInput,
        ExtractGithubLinksOutput,
        extract_github_links_debug_activity,
        
        # ASR
        TranscribeAudioInput,
        TranscribeAudioOutput,
        transcribe_audio_activity,
    )
    from utils import slugify


# ============================================================================
# Workflow Input/Output Data Classes
# ============================================================================

@dataclass
class GenerateCriteriaWorkflowInput:
    """Input for GenerateCriteriaWorkflow"""
    jd: str
    hr: str
    n: int
    seniority: str
    openai_api_key: str
    openai_model: str = "gpt-4o-mini"


@dataclass
class GenerateCriteriaWorkflowOutput:
    """Output for GenerateCriteriaWorkflow"""
    criteria_doc: Dict[str, Any]
    timestamp: str


@dataclass
class ResumeFile:
    """Represents an uploaded resume file"""
    filename: str
    content_base64: str  # Base64 encoded content


@dataclass
class AnalyzeResumesWorkflowInput:
    """Input for AnalyzeResumesWorkflow"""
    jd: str
    hr: str
    criteria_json: str
    resumes: List[ResumeFile]
    require_github: bool
    openai_api_key: str
    openai_model: str = "gpt-4o-mini"
    data_dir: str = "data"


@dataclass
class ResumeAnalysisResult:
    """Result for a single resume analysis"""
    resume_id: str
    answers: List[Dict[str, Any]]
    yes_count: int
    no_count: int
    has_github: bool
    github_url: str
    github_candidates: List[str]
    github_stats: Dict[str, Any]
    github_score: float
    has_linkedin: bool
    linkedin_url: str
    linkedin_candidates: List[str]
    group: str
    group_reason: str


@dataclass
class AnalyzeResumesWorkflowOutput:
    """Output for AnalyzeResumesWorkflow"""
    results: List[ResumeAnalysisResult]
    timestamp: str


@dataclass
class ExtractGithubLinksWorkflowInput:
    """Input for ExtractGithubLinksWorkflow"""
    text: str


@dataclass
class ExtractGithubLinksWorkflowOutput:
    """Output for ExtractGithubLinksWorkflow"""
    links: List[str]


@dataclass
class TranscribeAudioWorkflowInput:
    """Input for TranscribeAudioWorkflow"""
    file_bytes_base64: str
    filename: str
    content_type: str
    openai_api_key: str
    model: str = "gpt-4o-mini-transcribe"
    prompt: str = None
    response_format: str = "json"
    temperature: float = None


@dataclass
class TranscribeAudioWorkflowOutput:
    """Output for TranscribeAudioWorkflow"""
    transcription: Any


# ============================================================================
# Workflows
# ============================================================================

@workflow.defn(name="GenerateCriteriaWorkflow")
class GenerateCriteriaWorkflow:
    """
    Workflow to generate evaluation criteria for a job description
    """
    
    @workflow.run
    async def run(self, input_data: GenerateCriteriaWorkflowInput) -> GenerateCriteriaWorkflowOutput:
        """
        Generate criteria using OpenAI with retry logic
        """
        workflow.logger.info(
            f"Starting criteria generation for {input_data.seniority} role with {input_data.n} criteria"
        )
        
        # Execute criteria generation activity with retry
        result = await workflow.execute_activity(
            generate_criteria_activity,
            GenerateCriteriaInput(
                jd=input_data.jd,
                hr=input_data.hr,
                n=input_data.n,
                seniority=input_data.seniority,
                openai_api_key=input_data.openai_api_key,
                openai_model=input_data.openai_model,
            ),
            start_to_close_timeout=timedelta(seconds=120),
            retry_policy=RetryPolicy(
                initial_interval=timedelta(seconds=1),
                maximum_interval=timedelta(seconds=10),
                maximum_attempts=3,
            ),
        )
        
        workflow.logger.info(f"Criteria generation completed at {result.timestamp}")
        
        return GenerateCriteriaWorkflowOutput(
            criteria_doc=result.criteria_doc,
            timestamp=result.timestamp,
        )


@workflow.defn(name="AnalyzeResumesWorkflow")
class AnalyzeResumesWorkflow:
    """
    Comprehensive workflow to analyze resumes against criteria
    Includes text extraction, link detection, GitHub stats, and OpenAI analysis
    
    TEMPORAL FEATURES DEMONSTRATED:
    - Signals: cancel, add_resume (dynamic input)
    - Queries: get_status, get_progress, get_processed_count
    - Parallel execution with asyncio.gather()
    - Retry policies on activities
    - Structured logging
    """
    
    def __init__(self):
        self._status = "Initializing"
        self._current_step = ""
        self._total_resumes = 0
        self._processed_resumes = 0
        self._should_cancel = False
        self._results: List[ResumeAnalysisResult] = []
    
    # =========================================================================
    # QUERIES - Read workflow state without affecting execution
    # =========================================================================
    
    @workflow.query
    def get_status(self) -> str:
        """Query: Get current workflow status"""
        return self._status
    
    @workflow.query
    def get_progress(self) -> Dict[str, Any]:
        """Query: Get detailed progress information"""
        return {
            "status": self._status,
            "current_step": self._current_step,
            "total_resumes": self._total_resumes,
            "processed_resumes": self._processed_resumes,
            "progress_percent": (self._processed_resumes / self._total_resumes * 100) if self._total_resumes > 0 else 0,
            "is_cancelled": self._should_cancel,
        }
    
    @workflow.query
    def get_processed_count(self) -> int:
        """Query: Get number of processed resumes"""
        return self._processed_resumes
    
    # =========================================================================
    # SIGNALS - Send messages to running workflow
    # =========================================================================
    
    @workflow.signal
    async def cancel(self):
        """Signal: Request graceful cancellation of the workflow"""
        workflow.logger.info("Received cancel signal")
        self._should_cancel = True
        self._status = "Cancellation Requested"
    
    @workflow.signal
    async def add_resume(self, resume: ResumeFile):
        """Signal: Dynamically add a resume to process (advanced pattern)"""
        workflow.logger.info(f"Received signal to add resume: {resume.filename}")
        # Note: This is a demonstration - actual implementation would need queue handling
    
    @workflow.run
    async def run(self, input_data: AnalyzeResumesWorkflowInput) -> AnalyzeResumesWorkflowOutput:
        """
        Orchestrate complete resume analysis pipeline
        """
        self._total_resumes = len(input_data.resumes)
        self._status = "Starting"
        workflow.logger.info(f"Starting analysis of {self._total_resumes} resumes")
        
        # Check for early cancellation
        if self._should_cancel:
            self._status = "Cancelled"
            return AnalyzeResumesWorkflowOutput(results=[], timestamp=workflow.now().isoformat())
        
        # Parse criteria
        import json
        criteria_doc: Dict[str, Any] = json.loads(input_data.criteria_json)
        crit_list = criteria_doc.get("criteria", [])
        questions_payload = [{"id": c["id"], "question": c["question"]} for c in crit_list]
        total_q = len(questions_payload)
        
        # Step 1: Extract text from all resumes in parallel
        self._status = "Extracting Text"
        self._current_step = "Step 1: Text Extraction"
        workflow.logger.info("Step 1: Extracting text from resumes")
        extract_tasks = []
        for resume in input_data.resumes:
            extract_tasks.append(
                workflow.execute_activity(
                    extract_resume_text_activity,
                    ExtractResumeTextInput(
                        filename=resume.filename,
                        content_base64=resume.content_base64,
                    ),
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(
                        initial_interval=timedelta(seconds=1),
                        maximum_attempts=3,
                    ),
                )
            )
        
        extracted_resumes = await asyncio.gather(*extract_tasks)
        workflow.logger.info(f"Extracted text from {len(extracted_resumes)} resumes")
        
        # Step 2: Extract GitHub and LinkedIn links in parallel
        self._status = "Extracting Links"
        self._current_step = "Step 2: Link Extraction"
        workflow.logger.info("Step 2: Extracting GitHub and LinkedIn links")
        link_tasks = []
        resume_lookup = {}
        
        for i, resume in enumerate(input_data.resumes):
            extracted = extracted_resumes[i]
            resume_lookup[resume.filename] = {
                'text': extracted.text,
                'text_limited': extracted.text_limited,
                'content_base64': resume.content_base64,
            }
            
            link_tasks.append(
                workflow.execute_activity(
                    extract_links_activity,
                    ExtractLinksInput(
                        resume_id=resume.filename,
                        text=extracted.text,
                        content_base64=resume.content_base64,
                    ),
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(
                        initial_interval=timedelta(seconds=1),
                        maximum_attempts=3,
                    ),
                )
            )
        
        link_results = await asyncio.gather(*link_tasks)
        
        # Build link maps
        gh_links_map: Dict[str, List[str]] = {}
        linkedin_links_map: Dict[str, List[str]] = {}
        
        for link_result in link_results:
            gh_links_map[link_result.resume_id] = link_result.github_links
            linkedin_links_map[link_result.resume_id] = link_result.linkedin_links
        
        workflow.logger.info("Link extraction completed")
        
        # Step 3: Fetch GitHub stats in parallel for resumes with GitHub links
        self._status = "Fetching GitHub Stats"
        self._current_step = "Step 3: GitHub Statistics"
        workflow.logger.info("Step 3: Fetching GitHub statistics")
        github_tasks = []
        github_task_map = {}
        
        for resume_id, gh_links in gh_links_map.items():
            if gh_links:
                task = workflow.execute_activity(
                    fetch_github_stats_activity,
                    FetchGithubStatsInput(github_url=gh_links[0]),
                    start_to_close_timeout=timedelta(seconds=60),
                    retry_policy=RetryPolicy(
                        initial_interval=timedelta(seconds=2),
                        maximum_attempts=2,
                    ),
                )
                github_tasks.append(task)
                github_task_map[resume_id] = task
        
        if github_tasks:
            github_results = await asyncio.gather(*github_tasks)
            workflow.logger.info(f"Fetched GitHub stats for {len(github_results)} resumes")
        
        # Build GitHub stats map
        github_stats_map: Dict[str, Dict[str, Any]] = {}
        github_score_map: Dict[str, float] = {}
        
        for resume_id, task in github_task_map.items():
            try:
                result = await task
                github_stats_map[resume_id] = result.stats
                github_score_map[resume_id] = result.score
            except Exception as e:
                workflow.logger.warning(f"Failed to fetch GitHub stats for {resume_id}: {e}")
                github_stats_map[resume_id] = {}
                github_score_map[resume_id] = 0.0
        
        # Check for cancellation before expensive OpenAI call
        if self._should_cancel:
            self._status = "Cancelled"
            return AnalyzeResumesWorkflowOutput(results=[], timestamp=workflow.now().isoformat())
        
        # Step 4: Filter resumes for OpenAI analysis
        self._status = "Filtering Resumes"
        self._current_step = "Step 4: Filtering"
        workflow.logger.info("Step 4: Filtering resumes for OpenAI analysis")
        resumes_for_openai = []
        resumes_without_github = []
        
        for resume in input_data.resumes:
            rid = resume.filename
            has_github = len(gh_links_map.get(rid, [])) > 0
            
            if input_data.require_github and not has_github:
                resumes_without_github.append(rid)
            else:
                resumes_for_openai.append({
                    "id": rid,
                    "text": resume_lookup[rid]['text_limited']
                })
        
        workflow.logger.info(
            f"Analyzing {len(resumes_for_openai)} resumes with OpenAI, "
            f"skipping {len(resumes_without_github)} without GitHub"
        )
        
        # Step 5: Analyze resumes with OpenAI
        self._status = "Analyzing with AI"
        self._current_step = "Step 5: OpenAI Analysis"
        openai_results = {}
        timestamp = ""
        
        if resumes_for_openai:
            workflow.logger.info("Step 5: Analyzing resumes with OpenAI")
            analysis_result = await workflow.execute_activity(
                analyze_resumes_with_openai_activity,
                AnalyzeResumesWithOpenAIInput(
                    jd=input_data.jd,
                    hr=input_data.hr,
                    questions_payload=questions_payload,
                    resumes_payload=resumes_for_openai,
                    openai_api_key=input_data.openai_api_key,
                    openai_model=input_data.openai_model,
                ),
                start_to_close_timeout=timedelta(seconds=180),
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=2),
                    maximum_interval=timedelta(seconds=20),
                    maximum_attempts=3,
                ),
            )
            openai_results = analysis_result.results
            timestamp = analysis_result.timestamp
        else:
            from datetime import datetime
            openai_results = {"results": []}
            timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        
        # Step 6: Build final results
        self._status = "Building Results"
        self._current_step = "Step 6: Result Compilation"
        workflow.logger.info("Step 6: Building final results")
        results_out: List[ResumeAnalysisResult] = []
        
        # Build resume ID mapping for normalization
        resume_id_map: Dict[str, str] = {}
        for resume in input_data.resumes:
            resume_id_map[slugify(resume.filename)] = resume.filename
        
        # Process OpenAI results
        for r in openai_results.get("results", []):
            rid_raw = r.get("resume_id") or ""
            rid_norm = slugify(str(rid_raw))
            rid = resume_id_map.get(rid_norm, rid_raw)
            
            answers = r.get("answers", [])
            yes_count = sum(1 for a in answers if str(a.get("answer", "")).lower() == "yes")
            no_count = total_q - yes_count
            
            gh_links = gh_links_map.get(rid, [])
            has_github = len(gh_links) > 0
            github_url = gh_links[0] if has_github else ""
            
            github_stats = github_stats_map.get(rid, {}) if has_github else {}
            github_score = github_score_map.get(rid, 0.0) if has_github else 0.0
            
            # If stats could not be fetched, treat as no valid GitHub
            if has_github and not github_stats:
                has_github = False
                github_url = ""
                github_score = 0.0
            
            # Grouping logic
            from math import ceil
            if input_data.require_github and not has_github:
                group = "rejected"
                group_reason = "Rejected: GitHub missing and GitHub is required."
            elif yes_count == 0:
                group = "rejected"
                group_reason = "Rejected: none of the criteria were met."
            elif yes_count == total_q:
                group = "strongly_consider"
                group_reason = "Strongly consider: all criteria were met."
            elif yes_count >= ceil(total_q / 2):
                group = "potential_fit"
                group_reason = "Potential fit: majority of criteria were met."
            else:
                group = "rejected"
                group_reason = "Rejected: fewer than half of the criteria were met."
            
            linkedin_links = linkedin_links_map.get(rid, [])
            has_linkedin = len(linkedin_links) > 0
            linkedin_url = linkedin_links[0] if has_linkedin else ""
            
            results_out.append(ResumeAnalysisResult(
                resume_id=rid,
                answers=answers,
                yes_count=yes_count,
                no_count=no_count,
                has_github=has_github,
                github_url=github_url,
                github_candidates=gh_links,
                github_stats=github_stats,
                github_score=github_score,
                has_linkedin=has_linkedin,
                linkedin_url=linkedin_url,
                linkedin_candidates=linkedin_links,
                group=group,
                group_reason=group_reason,
            ))
        
        # Process resumes without GitHub that were skipped
        for rid in resumes_without_github:
            gh_links = gh_links_map.get(rid, [])
            linkedin_links = linkedin_links_map.get(rid, [])
            has_linkedin = len(linkedin_links) > 0
            linkedin_url = linkedin_links[0] if has_linkedin else ""
            
            dummy_answers = []
            for q in questions_payload:
                dummy_answers.append({
                    "criterion_id": q["id"],
                    "question": q["question"],
                    "answer": "no",
                    "reasons": ["No GitHub profile found - criteria evaluation skipped"]
                })
            
            results_out.append(ResumeAnalysisResult(
                resume_id=rid,
                answers=dummy_answers,
                yes_count=0,
                no_count=total_q,
                has_github=False,
                github_url="",
                github_candidates=[],
                github_stats={},
                github_score=0.0,
                has_linkedin=has_linkedin,
                linkedin_url=linkedin_url,
                linkedin_candidates=linkedin_links,
                group="rejected",
                group_reason="Rejected: GitHub missing and GitHub is required.",
            ))
        
        # Step 7: Save results to disk
        self._status = "Saving Results"
        self._current_step = "Step 7: Saving to Disk"
        self._processed_resumes = len(results_out)
        workflow.logger.info("Step 7: Saving results to disk")
        
        # Convert results to dict format for saving
        results_dict = {
            "results": [
                {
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
                }
                for r in results_out
            ]
        }
        
        await workflow.execute_activity(
            save_results_activity,
            SaveResultsInput(
                results=results_dict,
                timestamp=timestamp,
                data_dir=input_data.data_dir,
            ),
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(
                initial_interval=timedelta(seconds=1),
                maximum_attempts=3,
            ),
        )
        
        self._status = "Completed"
        self._current_step = "Done"
        workflow.logger.info(f"Analysis workflow completed. Processed {len(results_out)} resumes")
        
        return AnalyzeResumesWorkflowOutput(
            results=results_out,
            timestamp=timestamp,
        )


@workflow.defn(name="ExtractGithubLinksWorkflow")
class ExtractGithubLinksWorkflow:
    """
    Simple workflow to extract GitHub links from text (debug utility)
    """
    
    @workflow.run
    async def run(self, input_data: ExtractGithubLinksWorkflowInput) -> ExtractGithubLinksWorkflowOutput:
        """
        Extract GitHub links from provided text
        """
        workflow.logger.info("Extracting GitHub links")
        
        result = await workflow.execute_activity(
            extract_github_links_debug_activity,
            ExtractGithubLinksInput(text=input_data.text),
            start_to_close_timeout=timedelta(seconds=10),
            retry_policy=RetryPolicy(
                initial_interval=timedelta(seconds=1),
                maximum_attempts=2,
            ),
        )
        
        workflow.logger.info(f"Found {len(result.links)} GitHub links")
        
        return ExtractGithubLinksWorkflowOutput(links=result.links)


@workflow.defn(name="TranscribeAudioWorkflow")
class TranscribeAudioWorkflow:
    """
    Workflow to transcribe audio using OpenAI Whisper API
    """
    
    @workflow.run
    async def run(self, input_data: TranscribeAudioWorkflowInput) -> TranscribeAudioWorkflowOutput:
        """
        Transcribe audio file with retry logic
        """
        workflow.logger.info(f"Starting audio transcription for {input_data.filename}")
        
        result = await workflow.execute_activity(
            transcribe_audio_activity,
            TranscribeAudioInput(
                file_bytes_base64=input_data.file_bytes_base64,
                filename=input_data.filename,
                content_type=input_data.content_type,
                openai_api_key=input_data.openai_api_key,
                model=input_data.model,
                prompt=input_data.prompt,
                response_format=input_data.response_format,
                temperature=input_data.temperature,
            ),
            start_to_close_timeout=timedelta(seconds=120),
            retry_policy=RetryPolicy(
                initial_interval=timedelta(seconds=2),
                maximum_interval=timedelta(seconds=10),
                maximum_attempts=3,
            ),
        )
        
        workflow.logger.info("Audio transcription completed")
        
        return TranscribeAudioWorkflowOutput(transcription=result.transcription)
