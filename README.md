# Saathi – AI-Powered TNEA Engineering College Counselling Assistant

An intelligent counselling assistant designed to help students explore engineering college options through their TNEA cutoff marks, community, preferred branch and district.

Saathi combines a dataset-driven college recommendation engine with conversational AI and Retrieval-Augmented Generation (RAG) to make engineering counselling information easier to access and understand.

---

## About the Project

Choosing an engineering college through TNEA counselling can be challenging. Students need to compare cutoff marks, communities, branches, districts and college options before making informed decisions.

**Saathi** aims to simplify this process by allowing students to interact with a conversational assistant instead of manually searching through large datasets and documents.

Students can enter their academic marks, calculate their TNEA cutoff and explore matching engineering colleges using available historical counselling data.

## Key Features

### 1. TNEA Cutoff Calculator

Automatically calculates the engineering cutoff based on Mathematics, Physics and Chemistry marks.

**Formula:**

```text
TNEA Cutoff = Mathematics + (Physics / 2) + (Chemistry / 2)
```

Example:

| Subject | Marks |
|---|---:|
| Mathematics | 71 |
| Physics | 88 |
| Chemistry | 69 |
| **Calculated Cutoff** | **149.5 / 200** |

### 2. Intelligent College Recommendations

Finds matching engineering colleges based on:

- TNEA cutoff marks
- Community category (OC, BC, BCM, MBC, SC, SCA, ST)
- Preferred engineering branch
- District preference
- Available historical cutoff records

Recommendations are generated using the project's dataset-driven filtering and ranking engine.

### 3. Conversational AI Assistant

Interact with Saathi using natural-language questions.

Example questions:

- Find colleges for Chemical Engineering in Chennai.
- My cutoff is 149.5 and my community is BC.
- Show engineering colleges near Chennai.
- Compare available college options.
- Explain the TNEA counselling process.

The assistant is designed to maintain relevant information across follow-up questions.

### 4. RAG-Based Knowledge Assistant

Uses Retrieval-Augmented Generation to retrieve relevant information from the available knowledge-base documents.

Features include:

- Document ingestion and processing
- Text chunking
- Semantic retrieval
- BM25 lexical retrieval
- Hybrid document retrieval
- Context-based answer generation
- Source citations

### 5. College Comparison

Helps students explore and compare college options using available college and branch information.

### 6. Document-Based Question Answering

Allows students to ask questions about supported counselling documents and retrieve relevant information from the knowledge base.

---

## Technology Stack

| Component | Technologies |
|---|---|
| Programming Language | Python |
| Frontend | Streamlit |
| Data Processing | Pandas, NumPy |
| Recommendation Engine | Python, Pandas |
| Conversational AI | OpenAI-compatible API / OpenRouter integration |
| Vector Database | ChromaDB |
| Semantic Embeddings | Sentence Transformers |
| Lexical Retrieval | BM25 |
| Document Processing | PyMuPDF, Python-Docx |
| Testing | Python Unittest |
| Deployment | Docker, Render |
| Version Control | Git, GitHub |

---

## System Architecture

```text
                  STUDENT
                     |
                     v
             STREAMLIT FRONTEND
                     |
                     v
           CONVERSATION MANAGEMENT
                     |
          +----------+----------+
          |                     |
          v                     v
   CUTOFF CALCULATOR      QUERY ROUTER
          |                     |
          v                     v
   STUDENT PROFILE       KNOWLEDGE ASSISTANT
          |                     |
          v              +------+------+
   RECOMMENDATION        |             |
      ENGINE             v             v
          |           CHROMADB       BM25
          |              |             |
          |              +------+------+
          |                     |
          v                     v
   COLLEGE RESULTS       RETRIEVED CONTEXT
          |                     |
          |                     v
          |                AI GENERATION
          |                     |
          +----------+----------+
                     |
                     v
                STUDENT RESPONSE
```

---

## Project Structure

The main application is located inside `BOT/tnea_chatbot`.

```text
tnea_final/
│
├── README.md
│
└── BOT/
    └── tnea_chatbot/
        │
        ├── app.py
        ├── chatbot.py
        ├── recommendation_engine.py
        ├── college_data_service.py
        ├── conversation_state.py
        ├── conversation_router.py
        ├── entity_extractor.py
        ├── followup_resolver.py
        ├── slot_filling.py
        ├── knowledge_service.py
        │
        ├── data.txt
        ├── data_cleaned.txt
        ├── college_master.csv
        ├── college_branch_mapping.csv
        │
        ├── knowledge_base/
        ├── rag/
        ├── .streamlit/
        │
        ├── requirements.txt
        ├── .env.example
        ├── Dockerfile
        └── render.yaml
```

Additional tests, reports and deployment documentation are maintained within the project directory.

---

## Installation and Setup

### Prerequisites

Install the following before running the project:

- Python 3.10 or a compatible version supported by the project dependencies
- Git
- Visual Studio Code (recommended)

### Step 1: Clone the Repository

```bash
git clone https://github.com/Gokul99400/tnea_final.git
```

### Step 2: Navigate to the Project Directory

```bash
cd tnea_final/BOT/tnea_chatbot
```

### Step 3: Create a Virtual Environment

**Windows:**

```powershell
python -m venv .venv
```

Activate it:

```powershell
.\.venv\Scripts\activate
```

### Step 4: Install Dependencies

```bash
python -m pip install --upgrade pip setuptools wheel
```

```bash
pip install -r requirements.txt
```

### Step 5: Configure Environment Variables

Create a local `.env` file using the provided example:

```powershell
Copy-Item .env.example .env
```

Configure the required API credentials and application settings inside `.env`, using the variable names documented in `.env.example`.

**Important:** Never upload `.env` or API credentials to GitHub.

### Step 6: Run the Application

```bash
streamlit run app.py
```

Open the application in your browser:

```text
http://localhost:8501
```

---

## Running Tests

Run the project test suite:

```bash
python -m unittest discover -v
```

Run Python compilation checks:

```bash
python -m compileall -q .
```

For the chatbot evaluation harness, run:

```bash
python -u test_harness.py
```

Use the test files and evaluation scripts included in the project for additional component-specific validation.

---

## Dataset and Data Limitations

The recommendation engine uses the available TNEA counselling dataset.

**Current data coverage and limitations:**

- The available cutoff dataset contains 2025 admission records.
- 2026 cutoff records are not currently available in the dataset.
- The official provenance of the 2025 cutoff data has not been independently verified.
- College ownership and autonomous status are not independently verified for every college.
- Some document sources, including the 2026 B.Arch. brochure, require further OCR processing.

Therefore, historical cutoff values should be treated as reference information and not as guaranteed admission predictions.

Recommendations depend on the availability and accuracy of the underlying dataset.

---

## Deployment

The project includes Docker-based deployment configuration for Render.

Main deployment files:

- `Dockerfile`
- `render.yaml`
- `start_production.py`
- `startup_check.py`
- `DEPLOYMENT_GUIDE.md`

The application requires persistent storage for the ChromaDB and BM25 indexes.

Deployment configuration and cloud environment variables must be configured before production use.

**Deployment status:** Public deployment is under troubleshooting. The Render URL should not be considered a stable live demo until HTTP and WebSocket connectivity have been verified.

---

## Security

- Keep API keys in environment variables.
- Never commit `.env` files.
- Validate uploaded documents.
- Avoid exposing student information in logs.
- Keep dependencies updated and reviewed.
- Use secure secret management for production deployment.

---

## Future Enhancements

- Integration of verified and updated TNEA cutoff datasets.
- Improved college and branch matching.
- Better multilingual conversational support.
- More comprehensive college information.
- Advanced college comparison and filtering.
- Improved PDF extraction and document understanding.
- Production monitoring and reliability improvements.
- Enhanced student counselling experience.

---

## Project Objective

The main objective of Saathi is to make engineering college counselling more accessible through conversational AI, structured datasets and intelligent retrieval systems.

The project aims to help students understand their available options and make better-informed decisions during the TNEA counselling process.

---

## Author

**Gokul Kumar**

Computer Science and Engineering – Artificial Intelligence and Machine Learning

Sri Venkateswaraa College of Technology

GitHub: [Gokul99400](https://github.com/Gokul99400)

Portfolio: [View Portfolio](https://gokul99400.github.io/portfolio/#contact)

---

## Disclaimer

Saathi is an educational project intended to assist students in exploring TNEA counselling information.

It is not an official Anna University or TNEA counselling platform. All recommendations depend on available dataset records and should be independently verified using official counselling sources before making admission decisions.

**Built with Python, AI and a goal of making engineering counselling easier for students.**
