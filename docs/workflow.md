# CloudRAG AI Workflow

## A. Document ingestion workflow

```mermaid
flowchart TD
    A[User selects a document] --> B[POST /api/documents/upload]
    B --> C{File size and document limits OK?}
    C -- No --> D[Return validation error]
    C -- Yes --> E[Extract text by file type]
    E --> F{Text extracted?}
    F -- No --> G[Return unsupported or empty document error]
    F -- Yes --> H[Split into overlapping chunks]
    H --> I{Chunk limit OK?}
    I -- No --> J[Return document-too-large error]
    I -- Yes --> K[Add search_document prefix]
    K --> L[Ollama embedding API]
    L --> M[Receive 768-dimensional vectors]
    M --> N[Save document metadata and chunks]
    N --> O[Document ready for questions]
```

### Ingestion details

1. The browser sends the selected file as multipart form data.
2. The API checks the maximum file size and the user's document count.
3. `rag.extract()` reads text and returns `(page_number, text)` pairs.
4. `rag.chunk()` normalizes whitespace and creates chunks of 1,000 characters with 150 characters of overlap by default.
5. Each chunk is embedded with `search_document: ` prepended to its text.
6. The application saves document metadata and chunk records, including the vector and page number.

## B. Question-answering workflow

```mermaid
flowchart TD
    A[User enters a question] --> B[POST /api/chat/ask]
    B --> C[Validate JWT and user]
    C --> D[Add search_query prefix]
    D --> E[Ollama creates question embedding]
    E --> F[PostgreSQL pgvector cosine search]
    F --> G[Filter by owner and optional document IDs]
    G --> H[Apply similarity threshold]
    H --> I{Relevant chunks found?}
    I -- No --> J[Return not-found response]
    I -- Yes --> K[Build prompt with chunks and recent history]
    K --> L[Ollama Llama 3.1 generates answer]
    L --> M[Save conversation and token usage]
    M --> N[Return answer and source references]
    J --> M
```

### Retrieval details

- The question vector is compared against `document_chunks.embedding` using cosine distance.
- The query is restricted to the current user's chunks.
- If `document_ids` is supplied, only those documents are searched.
- `TOP_K` controls the number of nearest candidates (default 5).
- `SIMILARITY_THRESHOLD` controls which candidates are accepted. The code compares `1 - cosine_distance` with this threshold.

### Answer-generation details

The prompt contains:
- Up to four recent question/answer pairs from the same conversation.
- Retrieved document passages.
- The current user question.

The system prompt instructs the LLM to use only the supplied document context and return the configured not-found message if the answer is absent.

## C. User lifecycle

1. Registration validates the email and password, hashes the password with bcrypt, and creates the user.
2. Login checks the password hash and returns a signed JWT.
3. Protected routes decode the JWT and load the corresponding user.
4. Document, chat, and usage data are associated with that user.
5. The frontend stores the access token in `sessionStorage` for the browser session.

## D. Important behavior and boundaries

- Supported input formats are PDF, DOCX, TXT, and Markdown.
- Scanned PDFs need OCR, which is not included.
- DOCX content is represented as page 1 because the current parser does not calculate Word page layout.
- Embedding calls must return exactly 768 dimensions to match the database column.
- The application uses Ollama from the host machine when running in Docker. `host.docker.internal` is used to reach the Windows host.
