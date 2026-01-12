# HR Resume Ranker - Temporal Demo Guide

## Quick Start

### Prerequisites
- Temporal server running
- Worker running
- FastAPI server running
- OPENAI_API_KEY set in `.env`

### Running the Full 20-Resume Demo

```bash
# Terminal 1: Temporal Server
temporal server start-dev

# Terminal 2: Worker
cd /Users/apoorva/temporal/HR-Resume-Ranker-main/backend
python start_worker.py

# Terminal 3: FastAPI Server (for signals/queries)
python -m uvicorn main_temporal:app --reload

# Terminal 4: Run Analysis
python analyze_all_resumes.py
```

## What Gets Analyzed

The script processes all 20 real resumes from the `resumes/` folder:
- Resume_1.txt through Resume_20.txt
- Real candidates with AI/ML, LLM, and Python experience
- Includes candidates from: ISRO, NIT AP, IIT Madras, etc.

## Workflow Pipeline

1. **Text Extraction** - Extract text from all 20 resumes (parallel)
2. **Link Detection** - Find GitHub and LinkedIn URLs (parallel)
3. **GitHub Stats** - Fetch repo/star/contribution data for ~15 candidates with GitHub
4. **OpenAI Analysis** - Evaluate each resume against 5 criteria
5. **Results Grouping** - Categorize as: strong_yes, yes, maybe, no
6. **Save Results** - Store in `data/all_resumes/results_*.json`

**Duration:** 3-5 minutes (due to OpenAI API calls)

## Testing Temporal Features

### 1. Test Suite (Fast - 1 minute)
```bash
python test_temporal.py
```
Tests all 4 workflows with sample data:
- GitHub link extraction
- Criteria generation
- Resume analysis
- Signals and queries

### 2. Worker Crash Recovery (Manual Demo)
```bash
# Start workflow
python analyze_all_resumes.py

# In worker terminal, press Ctrl+C to kill it
# Wait 30 seconds
# Restart worker
python start_worker.py

# Workflow automatically resumes!
```

### 3. Signal Cancellation
```bash
# Start workflow
python analyze_all_resumes.py

# Get workflow ID from output, then cancel:
curl -X POST http://localhost:8000/workflow/analyze-all-resumes-XXXXXX/cancel
```

### 4. Query Progress
```bash
# While workflow is running:
curl http://localhost:8000/workflow/analyze-all-resumes-XXXXXX/progress

# Returns JSON with:
# - status, current_step, progress_percent
# - total_resumes, processed_resumes
```

## Expected Output

### analyze_all_resumes.py Output
```
======================================================================
       ANALYZING ALL 20 RESUMES - TEMPORAL WORKFLOW
======================================================================

🔌 Connecting to Temporal server...
✅ Connected to Temporal

📂 Loading resumes from: /Users/apoorva/temporal/HR-Resume-Ranker-main/backend/resumes
   ✓ Loaded: Resume_1.txt
   ✓ Loaded: Resume_2.txt
   ...
   ✓ Loaded: Resume_20.txt

📊 Total resumes loaded: 20

🚀 Starting Temporal workflow: analyze-all-resumes-20260112123045
📋 Job Description: AI/ML Engineer with Python and LLM experience
🎯 Criteria: 5 evaluation criteria
⏳ This will take a few minutes (OpenAI API calls)...

======================================================================
                    ANALYSIS COMPLETE
======================================================================

✅ Workflow completed: analyze-all-resumes-20260112123045
📊 Total resumes analyzed: 20
⏰ Timestamp: 2026-01-12T12:35:20Z

📈 RESULTS SUMMARY:
   🟢 Strong Yes: 8 candidates
   🟡 Yes: 6 candidates
   🟠 Maybe: 4 candidates
   🔴 No: 2 candidates

⭐ TOP CANDIDATES (Strong Yes):

   📄 Resume_5.txt
      ✓ Criteria Met: 5/5
      🔗 GitHub: Yes
      ⭐ GitHub Score: 0.85
      💡 Excellent match - Strong LLM/AI experience with LangChain, RAG systems

   📄 Resume_10.txt
      ✓ Criteria Met: 5/5
      🔗 GitHub: Yes
      ⭐ GitHub Score: 0.78
      💡 Strong match - ChromaDB, FAISS, Gemini Pro experience
```

## Temporal UI

View workflow execution at: http://localhost:8233

You can see:
- Event History (all activities, retries, signals)
- Input/Output for each activity
- Workflow status and progress
- Stack traces if errors occur

## Files Created

- `data/all_resumes/results_*.json` - Full analysis results
- Event history in Temporal server (persisted)

## Troubleshooting

**Worker not picking up tasks:**
- Check task queue name matches: `hr-resume-ranker-queue`
- Restart worker

**OpenAI errors:**
- Check `OPENAI_API_KEY` in `.env`
- Verify API quota/billing

**Temporal connection errors:**
- Ensure server is running: `temporal server start-dev`
- Check port 7233 is available
