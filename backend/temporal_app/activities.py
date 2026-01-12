"""
Temporal Activities for HR Resume Ranker
All business logic extracted as Temporal activities for durability and observability
"""

import os
import json
from datetime import datetime
from typing import List, Dict, Any, Optional
from dataclasses import dataclass

from temporalio import activity

from utils import (
    call_openai_json,
    call_openai_json_async,
    extract_text_from_upload,
    extract_github_links,
    extract_linkedin_links,
    extract_pdf_links_from_bytes,
    fetch_github_stats_async,
    calculate_github_score,
    slugify,
)
from models import QuestionsDoc


# ============================================================================
# Activity Input/Output Data Classes
# ============================================================================

@dataclass
class GenerateCriteriaInput:
    """Input for generate_criteria activity"""
    jd: str
    hr: str
    n: int
    seniority: str
    openai_api_key: str
    openai_model: str


@dataclass
class GenerateCriteriaOutput:
    """Output for generate_criteria activity"""
    criteria_doc: Dict[str, Any]
    timestamp: str


@dataclass
class ExtractResumeTextInput:
    """Input for extract_resume_text activity"""
    filename: str
    content_base64: str  # Base64 encoded file content


@dataclass
class ExtractResumeTextOutput:
    """Output for extract_resume_text activity"""
    filename: str
    text: str
    text_limited: str  # Limited to 20000 chars


@dataclass
class ExtractLinksInput:
    """Input for extract_links activity"""
    resume_id: str
    text: str
    content_base64: Optional[str]  # For PDF link extraction


@dataclass
class ExtractLinksOutput:
    """Output for extract_links activity"""
    resume_id: str
    github_links: List[str]
    linkedin_links: List[str]


@dataclass
class FetchGithubStatsInput:
    """Input for fetch_github_stats activity"""
    github_url: str


@dataclass
class FetchGithubStatsOutput:
    """Output for fetch_github_stats activity"""
    github_url: str
    stats: Dict[str, Any]
    score: float


@dataclass
class AnalyzeResumesWithOpenAIInput:
    """Input for analyze_resumes_with_openai activity"""
    jd: str
    hr: str
    questions_payload: List[Dict[str, str]]
    resumes_payload: List[Dict[str, str]]
    openai_api_key: str
    openai_model: str


@dataclass
class AnalyzeResumesWithOpenAIOutput:
    """Output for analyze_resumes_with_openai activity"""
    results: Dict[str, Any]
    timestamp: str


@dataclass
class SaveResultsInput:
    """Input for save_results activity"""
    results: Dict[str, Any]
    timestamp: str
    data_dir: str


@dataclass
class SaveResultsOutput:
    """Output for save_results activity"""
    file_path: str
    timestamp: str


@dataclass
class ExtractGithubLinksInput:
    """Input for extract_github_links_debug activity"""
    text: str


@dataclass
class ExtractGithubLinksOutput:
    """Output for extract_github_links_debug activity"""
    links: List[str]


@dataclass
class TranscribeAudioInput:
    """Input for transcribe_audio activity"""
    file_bytes_base64: str
    filename: str
    content_type: Optional[str]
    openai_api_key: str
    model: str
    prompt: Optional[str]
    response_format: str
    temperature: Optional[float]


@dataclass
class TranscribeAudioOutput:
    """Output for transcribe_audio activity"""
    transcription: Any


# ============================================================================
# Criteria Generation Activities
# ============================================================================

PROMPT_CRITERIA = """You will design {n} evaluation criteria (Yes/No questions) to assess resumes for THIS role.
Return a JSON that matches the schema exactly. No markdown, no extra text.

CONTEXT
-------
SENIORITY: {seniority}
JOB DESCRIPTION:
<<<JD>>>
{jd}
<<<END JD>>>

HR NOTES (optional):
<<<HR>>>
{hr}
<<<END HR>>>

PRINCIPLES
----------
- Focus on what matters for this role/seniority.
- Prefer impact/evidence over pedigree.
- Allow leniency (projects/OSS/internships can substitute for formal exp).
- Each criterion is atomic and phrased as a Yes/No question.
- Weights must be 0..1 and sum ~1 across criteria.

SCHEMA
------
{{
  "role_summary": "1-2 sentences",
  "seniority": "intern|junior|mid|senior|lead|principal",
  "total_criteria": {n},
  "criteria": [
    {{
      "id": "snake_case_identifier",
      "name": "Short title",
      "question": "Yes/No question",
      "rationale": "Why this check matters here",
      "expected_evidence": ["concrete","resume","signals"],
      "leniency_note": "Where leniency is allowed",
      "weight": 0.0,
      "fail_examples": ["example of failing wording"],
      "tags": ["skills","impact","agents","qa","3d","ownership","communication"]
    }}
  ]
}}

OUTPUT RULES
------------
- Output ONLY the JSON object.
- Each criterion MUST be atomic, auditable, and a YES/NO question.
- Weights must be within 0..1 and sum ≈ 1 across the criteria.

Now produce the JSON.
"""


@activity.defn(name="generate_criteria")
async def generate_criteria_activity(input_data: GenerateCriteriaInput) -> GenerateCriteriaOutput:
    """
    Generate evaluation criteria using OpenAI
    """
    activity.logger.info(f"Generating {input_data.n} criteria for {input_data.seniority} role")
    
    prompt = PROMPT_CRITERIA.format(
        n=input_data.n,
        seniority=input_data.seniority,
        jd=input_data.jd[:20000],
        hr=(input_data.hr if input_data.hr.strip() else "(none provided)")[:8000],
    )
    
    raw = await call_openai_json_async(
        input_data.openai_model,
        prompt,
        input_data.openai_api_key
    )
    
    obj = json.loads(raw)
    qdoc = QuestionsDoc(**obj)
    criteria_doc = qdoc.model_dump()
    
    timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    
    activity.logger.info(f"Successfully generated {len(criteria_doc.get('criteria', []))} criteria")
    
    return GenerateCriteriaOutput(
        criteria_doc=criteria_doc,
        timestamp=timestamp
    )


# ============================================================================
# Resume Processing Activities
# ============================================================================

@activity.defn(name="extract_resume_text")
async def extract_resume_text_activity(input_data: ExtractResumeTextInput) -> ExtractResumeTextOutput:
    """
    Extract text from uploaded resume file
    """
    import base64
    
    activity.logger.info(f"Extracting text from {input_data.filename}")
    
    content = base64.b64decode(input_data.content_base64)
    
    try:
        text = extract_text_from_upload(input_data.filename, content)
        activity.logger.info(f"Successfully extracted {len(text)} characters from {input_data.filename}")
    except Exception as e:
        activity.logger.warning(f"Failed to extract text from {input_data.filename}: {e}, using fallback")
        text = content.decode("utf-8", errors="ignore")
    
    text_limited = text[:20000]
    
    return ExtractResumeTextOutput(
        filename=input_data.filename,
        text=text,
        text_limited=text_limited
    )


@activity.defn(name="extract_links")
async def extract_links_activity(input_data: ExtractLinksInput) -> ExtractLinksOutput:
    """
    Extract GitHub and LinkedIn links from resume text and PDF annotations
    """
    import base64
    
    activity.logger.info(f"Extracting links from {input_data.resume_id}")
    
    # Extract from text
    gh_text_links = extract_github_links(input_data.text)
    linkedin_text_links = extract_linkedin_links(input_data.text)
    
    # Extract from PDF if applicable
    pdf_links: List[str] = []
    if input_data.content_base64 and input_data.resume_id.lower().endswith('.pdf'):
        try:
            raw_bytes = base64.b64decode(input_data.content_base64)
            pdf_links = extract_pdf_links_from_bytes(raw_bytes)
        except Exception as e:
            activity.logger.warning(f"Failed to extract PDF links: {e}")
            pdf_links = []
    
    # Extract GitHub and LinkedIn from PDF links
    gh_pdf_links = extract_github_links("\n".join(pdf_links)) if pdf_links else []
    linkedin_pdf_links = extract_linkedin_links("\n".join(pdf_links)) if pdf_links else []
    
    # Deduplicate while preserving order
    seen = set()
    gh_links: List[str] = []
    for url in gh_text_links + gh_pdf_links:
        if url not in seen:
            seen.add(url)
            gh_links.append(url)
    
    seen = set()
    linkedin_links: List[str] = []
    for url in linkedin_text_links + linkedin_pdf_links:
        if url not in seen:
            seen.add(url)
            linkedin_links.append(url)
    
    activity.logger.info(
        f"Found {len(gh_links)} GitHub links and {len(linkedin_links)} LinkedIn links"
    )
    
    return ExtractLinksOutput(
        resume_id=input_data.resume_id,
        github_links=gh_links,
        linkedin_links=linkedin_links
    )


@activity.defn(name="fetch_github_stats")
async def fetch_github_stats_activity(input_data: FetchGithubStatsInput) -> FetchGithubStatsOutput:
    """
    Fetch GitHub statistics for a given profile URL
    """
    activity.logger.info(f"Fetching GitHub stats for {input_data.github_url}")
    
    stats = await fetch_github_stats_async(input_data.github_url)
    score = calculate_github_score(stats) if stats else 0.0
    
    activity.logger.info(f"GitHub score: {score}")
    
    return FetchGithubStatsOutput(
        github_url=input_data.github_url,
        stats=stats,
        score=score
    )


@activity.defn(name="analyze_resumes_with_openai")
async def analyze_resumes_with_openai_activity(
    input_data: AnalyzeResumesWithOpenAIInput
) -> AnalyzeResumesWithOpenAIOutput:
    """
    Analyze resumes against criteria using OpenAI
    """
    activity.logger.info(
        f"Analyzing {len(input_data.resumes_payload)} resumes against "
        f"{len(input_data.questions_payload)} criteria"
    )
    
    schema_example = '''
{
  "results": [
    {
      "resume_id": "<MUST MATCH EXACTLY one of the provided RESUMES id strings>",
      "answers": [
        {
          "criterion_id": "<id from QUESTIONS>",
          "question": "<question text>",
          "answer": "yes | no",
          "reasons": ["short reason 1", "short reason 2"]
        }
      ],
      "yes_count": 0,
      "no_count": 0,
      "majority_pass": true
    }
  ]
}
'''
    
    prompt = f"""
You are an expert technical recruiter.

Evaluate each RESUME against each QUESTION using the provided JD and HR NOTES.
Answer strictly with JSON that matches the schema below.
For each resume, output yes/no per question and up to 3 short reasons (quotes or concise evidence).

CONTEXT
-------
JD:
{input_data.jd}

HR NOTES:
{input_data.hr}

QUESTIONS (array of objects with 'id' and 'question' keys):
{json.dumps(input_data.questions_payload, ensure_ascii=False)}

RESUMES (array of objects with 'id' and 'text' keys):
{json.dumps(input_data.resumes_payload, ensure_ascii=False)}

JSON SCHEMA TO OUTPUT
---------------------
{schema_example}
"""
    
    raw = await call_openai_json_async(
        input_data.openai_model,
        prompt,
        input_data.openai_api_key
    )
    
    results = json.loads(raw)
    timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    
    activity.logger.info(f"Successfully analyzed {len(results.get('results', []))} resumes")
    
    return AnalyzeResumesWithOpenAIOutput(
        results=results,
        timestamp=timestamp
    )


@activity.defn(name="save_results")
async def save_results_activity(input_data: SaveResultsInput) -> SaveResultsOutput:
    """
    Save analysis results to disk
    """
    activity.logger.info(f"Saving results to {input_data.data_dir}")
    
    os.makedirs(input_data.data_dir, exist_ok=True)
    
    path = os.path.join(input_data.data_dir, f"results_{input_data.timestamp}.json")
    
    with open(path, "w", encoding="utf-8") as f:
        json.dump(input_data.results, f, indent=2, ensure_ascii=False)
    
    activity.logger.info(f"Results saved to {path}")
    
    return SaveResultsOutput(
        file_path=path,
        timestamp=input_data.timestamp
    )


# ============================================================================
# Debug Activities
# ============================================================================

@activity.defn(name="extract_github_links_debug")
async def extract_github_links_debug_activity(
    input_data: ExtractGithubLinksInput
) -> ExtractGithubLinksOutput:
    """
    Debug activity to extract GitHub links from text
    """
    activity.logger.info("Extracting GitHub links for debug")
    
    links = extract_github_links(input_data.text or "")
    
    activity.logger.info(f"Found {len(links)} GitHub links")
    
    return ExtractGithubLinksOutput(links=links)


# ============================================================================
# ASR (Speech-to-Text) Activities
# ============================================================================

@activity.defn(name="transcribe_audio")
async def transcribe_audio_activity(input_data: TranscribeAudioInput) -> TranscribeAudioOutput:
    """
    Transcribe audio using OpenAI Whisper API
    """
    import base64
    import httpx
    from typing import Dict, Any
    
    activity.logger.info(f"Transcribing audio file: {input_data.filename}")
    
    file_bytes = base64.b64decode(input_data.file_bytes_base64)
    
    if not file_bytes:
        raise ValueError("Audio payload is empty")
    
    data: Dict[str, Any] = {
        "model": input_data.model,
        "response_format": input_data.response_format
    }
    
    if input_data.prompt:
        data["prompt"] = input_data.prompt
    if input_data.temperature is not None:
        data["temperature"] = input_data.temperature
    
    files = {
        "file": (
            input_data.filename,
            file_bytes,
            input_data.content_type or "application/octet-stream",
        )
    }
    
    headers = {
        "Authorization": f"Bearer {input_data.openai_api_key}",
    }
    
    timeout = httpx.Timeout(60.0)
    endpoint = "https://api.openai.com/v1/audio/transcriptions"
    
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            endpoint,
            headers=headers,
            data=data,
            files=files,
        )
    
    if response.status_code >= 400:
        raise RuntimeError(
            f"ASR request failed ({response.status_code}): {response.text.strip()}"
        )
    
    if input_data.response_format == "json":
        transcription = response.json()
    else:
        transcription = response.text
    
    activity.logger.info("Audio transcription completed successfully")
    
    return TranscribeAudioOutput(transcription=transcription)
