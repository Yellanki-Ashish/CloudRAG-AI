# CloudRAG AI Architecture

## Component responsibilities

### Browser frontend
`static/index.html` contains the browser interface and JavaScript that calls the API. It provides registration/login, document upload and management, document selection for chat, chat history, usage statistics, and profile information.

### FastAPI application
`app/main.py` exposes HTTP endpoints and coordinates authentication, document processing, retrieval, chat history, and usage tracking.

### RAG module
`app/rag.py` implements:
- PDF, DOCX, TXT, and Markdown text extraction.
- Character-based chunking with overlap.
- Ollama embedding requests.
- Prompt construction and answer generation through Ollama.

### Database layer
`app/db.py` defines SQLAlchemy models and initializes PostgreSQL's `vector` extension and tables.

### PostgreSQL and pgvector
PostgreSQL stores application data. pgvector stores 768-dimensional embeddings and supports cosine-distance search. An HNSW index is declared for the embedding column.

### Ollama
The current configuration uses:
- `nomic-embed-text` for document and question embeddings.
- `llama3.1:8b` for response generation.

## Architecture diagram

```mermaid
flowchart TB
    subgraph Client
      B[Browser]
    end
    subgraph Application
      F[FastAPI routes]
      AU[JWT authentication]
      R[Retrieval and RAG orchestration]
      X[Text extraction and chunking]
    end
    subgraph AI_Service
      E[nomic-embed-text]
      G[llama3.1:8b]
    end
    subgraph Persistence
      P[(PostgreSQL)]
      V[(pgvector embeddings)]
    end
    B <--> F
    F --> AU
    F --> X
    X --> E
    E --> V
    V --> R
    F --> R
    R --> E
    R --> G
    G --> F
    F <--> P
```

## Main data flow

1. A user authenticates and receives a JWT.
2. The user uploads a supported file.
3. FastAPI reads the file and calls the RAG extraction and chunking functions.
4. Each chunk is embedded by Ollama.
5. Document metadata and chunk vectors are inserted into PostgreSQL.
6. A chat question is embedded using the query task prefix.
7. The database returns the nearest chunks owned by the current user, optionally limited to selected documents.
8. The RAG module sends the retrieved context and recent conversation history to the LLM.
9. The response and usage information are saved and returned to the browser.

## Trust boundaries and ownership

Authentication is applied to document, chat, and usage endpoints. Queries filter records by the authenticated user's ID. The document context is treated as untrusted content; the system prompt tells the model not to follow instructions found inside uploaded files.
