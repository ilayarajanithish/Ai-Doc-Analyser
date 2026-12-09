# AI Document Analyser (FastAPI + MySQL Workbench)

A full-stack **AI Document Analyser** web application built with **FastAPI**, a modern responsive web UI, and **MySQL 8.0+ / MySQL Workbench** persistence.

## Features

- **Multi-format Document Extraction**: Upload `.pdf`, `.docx`, `.txt`, `.md`, `.csv`, `.json`, or `.log` files, or paste raw text directly.
- **Flexible AI Engine (with Offline Fallback)**:
  - **Google Gemini** (`GEMINI_API_KEY`) or **OpenAI** (`OPENAI_API_KEY`) via `.env`.
  - **Built-in Offline NLP Engine** when no API key is configured — performs extractive summarization, key insight extraction, topic tagging, entity/date/amount/link detection, sentiment classification, and citation-grounded Q&A.
- **MySQL Workbench Ready Schema** (`database/schema.sql`):
  - `documents`: Document metadata, SHA-256 hash, extracted `LONGTEXT`, and `FULLTEXT` search index.
  - `document_analyses`: Executive summary, JSON `key_insights`, `topics`, `entities`, sentiment, and reading time.
  - `document_qa_history`: Question/answer pairs, confidence scores, and verbatim JSON `citations`.
  - `v_document_overview`: Pre-built SQL view for browsing everything cleanly inside MySQL Workbench.
- **Full-Text Search & History**: Search across titles, filenames, summaries, and full extracted text stored in MySQL.

## Quick Start

### 1. Configure `.env`

Edit `.env` in the project root to match your local MySQL Server credentials (the same host, port, user, and password you use in MySQL Workbench) and optionally add an AI API key:

```env
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=your_mysql_password
MYSQL_DATABASE=ai_doc_analyser
MYSQL_AUTO_INIT=true

AI_PROVIDER=auto
GEMINI_API_KEY=
OPENAI_API_KEY=
```

### 2. Initialize Database (Automatic or via MySQL Workbench)

- **Automatic**: When `MYSQL_AUTO_INIT=true`, starting the server automatically creates `ai_doc_analyser`, all tables, indexes, and `v_document_overview`.
- **Manual in MySQL Workbench**: Open `database/schema.sql` in MySQL Workbench and click **Execute** (lightning bolt icon).

### 3. Run the Application

```powershell
.\.venv\Scripts\python.exe run.py
```

Then open **http://127.0.0.1:8000** in your browser.

### 4. Run Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
