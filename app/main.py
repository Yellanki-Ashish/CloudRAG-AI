import logging, os, uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import bcrypt, jwt
from fastapi import Depends, FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import HTTPBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, func, select, text
from . import rag
from .db import Chunk, Document, Message, Session, Usage, User, init_db

SECRET = os.environ["JWT_SECRET_KEY"]
if len(SECRET) < 32:
    raise RuntimeError("JWT_SECRET_KEY must be at least 32 characters")
BUCKET = os.getenv("GCS_BUCKET_NAME")
log = logging.getLogger("cloudrag")

def limit(name, default): return int(os.getenv(name, default))

@asynccontextmanager
async def lifespan(_):
    init_db()
    yield

app = FastAPI(title="CloudRAG AI", lifespan=lifespan)

class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)

class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: uuid.UUID | None = None
    document_ids: list[uuid.UUID] = []

def db():
    with Session() as s:
        yield s

def current_user(cred=Depends(HTTPBearer()), s=Depends(db)) -> User:
    try:
        uid = uuid.UUID(jwt.decode(cred.credentials, SECRET, algorithms=["HS256"])["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(401, "Please sign in again")
    user = s.get(User, uid)
    if not user:
        raise HTTPException(401, "Please sign in again")
    return user

def token(user):
    exp = datetime.now(timezone.utc) + timedelta(hours=8)
    return {"access_token": jwt.encode({"sub": str(user.id), "exp": exp}, SECRET, "HS256")}

def check_daily(s, user, kind, maximum):
    s.execute(select(User.id).where(User.id == user.id).with_for_update())
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
    used = s.scalar(select(func.count()).select_from(Usage).where(
        Usage.user_id == user.id, Usage.kind == kind, Usage.created_at > since))
    if used >= maximum:
        raise HTTPException(429, "Daily limit reached. Try again tomorrow.")
    row = Usage(user_id=user.id, kind=kind)
    s.add(row)
    s.commit()
    return row

def blob(path):
    from google.cloud import storage
    return storage.Client().bucket(BUCKET).blob(path)

@app.get("/")
def home(): return FileResponse("static/index.html")

@app.get("/health")
def health(): return {"status": "ok"}

@app.get("/ready")
def ready(s=Depends(db)):
    s.execute(text("SELECT 1"))
    return {"status": "ready"}

@app.post("/api/auth/register", status_code=201)
def register(c: Credentials, s=Depends(db)):
    if os.getenv("ALLOW_REGISTRATION", "true").lower() != "true":
        raise HTTPException(403, "Registration is closed")
    if len(c.password.encode()) > 72:
        raise HTTPException(422, "Password is too long")
    if s.scalar(select(User).where(User.email == c.email.lower())):
        raise HTTPException(409, "Email already registered")
    user = User(email=c.email.lower(), password_hash=bcrypt.hashpw(c.password.encode(), bcrypt.gensalt()).decode())
    s.add(user)
    s.commit()
    return token(user)

@app.post("/api/auth/login")
def login(c: Credentials, s=Depends(db)):
    user = s.scalar(select(User).where(User.email == c.email.lower()))
    if not user or not bcrypt.checkpw(c.password.encode()[:72], user.password_hash.encode()):
        raise HTTPException(401, "Wrong email or password")
    return token(user)

@app.get("/api/documents")
def documents(user=Depends(current_user), s=Depends(db)):
    rows = s.scalars(select(Document).where(Document.user_id == user.id).order_by(Document.created_at.desc()))
    return [{"id": d.id, "filename": d.filename, "size": d.size, "created_at": d.created_at} for d in rows]

@app.post("/api/documents/upload", status_code=201)
def upload(file: UploadFile, user=Depends(current_user), s=Depends(db)):
    max_bytes = limit("MAX_UPLOAD_SIZE_MB", 10) * 1024 * 1024
    data = file.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(413, "File is too large")
    count = s.scalar(select(func.count()).select_from(Document).where(Document.user_id == user.id))
    if count >= limit("MAX_DOCUMENTS", 20):
        raise HTTPException(409, "Document limit reached. Delete one first.")
    name = os.path.basename(file.filename or "file")[:200]
    try:
        chunks = rag.chunk(rag.extract(name, data))
    except Exception:
        raise HTTPException(400, "Could not read file. Use a valid PDF, DOCX, TXT or MD.")
    if not chunks:
        raise HTTPException(400, "No text found (scanned PDFs need OCR)")
    if len(chunks) > limit("MAX_CHUNKS_PER_DOCUMENT", 300):
        raise HTTPException(413, "Document has too much text")
    check_daily(s, user, "upload", limit("MAX_DAILY_UPLOADS", 20))
    doc_id = uuid.uuid4()
    path = f"{user.id}/{doc_id}" if BUCKET else ""
    try:
        vectors = [rag.embed(t, "RETRIEVAL_DOCUMENT") for _, t in chunks]
        if BUCKET:
            blob(path).upload_from_string(data)
    except Exception:
        log.exception("Processing failed")
        raise HTTPException(502, "Processing failed. Please retry.")
    s.add(Document(id=doc_id, user_id=user.id, filename=name, size=len(data), storage_path=path))
    s.flush()
    s.add_all(Chunk(document_id=doc_id, user_id=user.id, page_number=p, chunk_text=t, embedding=v)
              for (p, t), v in zip(chunks, vectors))
    s.commit()
    return {"id": doc_id, "chunks": len(chunks)}

@app.delete("/api/documents/{doc_id}", status_code=204)
def remove(doc_id: uuid.UUID, user=Depends(current_user), s=Depends(db)):
    doc = s.get(Document, doc_id)
    if not doc or doc.user_id != user.id:
        raise HTTPException(404, "Document not found")
    if doc.storage_path:
        from google.api_core.exceptions import NotFound
        try:
            blob(doc.storage_path).delete()
        except NotFound:
            pass
    s.delete(doc)
    s.commit()

@app.post("/api/chat/ask")
def ask(a: Ask, user=Depends(current_user), s=Depends(db)):
    usage = check_daily(s, user, "chat", limit("MAX_DAILY_REQUESTS", 50))
    cid = a.conversation_id or uuid.uuid4()
    history = s.execute(select(Message.question, Message.answer).where(
        Message.user_id == user.id, Message.conversation_id == cid)
        .order_by(Message.created_at.desc()).limit(4)).all()[::-1]
    try:
        search = a.question
        distance = Chunk.embedding.cosine_distance(rag.embed(search, "RETRIEVAL_QUERY"))
        query = (select(Chunk, Document.filename, distance).join(Document, Document.id == Chunk.document_id)
                 .where(Chunk.user_id == user.id).order_by(distance).limit(limit("TOP_K", 5)))
        if a.document_ids:
            query = query.where(Chunk.document_id.in_(a.document_ids))
        version = s.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
        if tuple(map(int, version.split(".")[:2])) >= (0, 8):
            s.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
        threshold = float(os.getenv("SIMILARITY_THRESHOLD", "0.05" if rag.MOCK else "0.5"))
        hits = [r for r in s.execute(query) if 1 - r[2] >= threshold]
        reply, tin, tout = (rag.answer(a.question, [r[0].chunk_text for r in hits], history)
                            if hits else (rag.NOT_FOUND, 0, 0))
    except Exception:
        log.exception("Chat failed")
        raise HTTPException(502, "The AI service failed. Please retry.")
    usage.input_tokens, usage.output_tokens = tin, tout
    s.add(Message(user_id=user.id, conversation_id=cid, question=a.question, answer=reply))
    s.commit()
    sources = [] if rag.NOT_FOUND in reply else list(dict.fromkeys((r[1], r[0].page_number) for r in hits))
    return {"answer": reply, "conversation_id": cid,
            "sources": [{"filename": f, "page": p} for f, p in sources]}

@app.get("/api/chat/history")
def history(user=Depends(current_user), s=Depends(db)):
    rows = s.scalars(select(Message).where(Message.user_id == user.id).order_by(Message.created_at.desc()).limit(50))
    return [{"conversation_id": m.conversation_id, "question": m.question, "answer": m.answer} for m in rows]

@app.delete("/api/chat/{conversation_id}", status_code=204)
def clear(conversation_id: uuid.UUID, user=Depends(current_user), s=Depends(db)):
    s.execute(delete(Message).where(Message.user_id == user.id, Message.conversation_id == conversation_id))
    s.commit()

@app.get("/api/usage/summary")
def usage_summary(user=Depends(current_user), s=Depends(db)):
    q = select(func.count(), func.coalesce(func.sum(Usage.input_tokens), 0),
               func.coalesce(func.sum(Usage.output_tokens), 0)).where(Usage.user_id == user.id, Usage.kind == "chat")
    n, i, o = s.execute(q).one()
    cost = (i * float(os.getenv("INPUT_PRICE_PER_MILLION", "0")) +
            o * float(os.getenv("OUTPUT_PRICE_PER_MILLION", "0"))) / 1e6
    return {"requests": n, "input_tokens": i, "output_tokens": o, "estimated_cost_usd": round(cost, 4)}

@app.get("/api/auth/me")
def me(user=Depends(current_user)):
    return {"email": user.email, "created_at": user.created_at,
            "limits": {"Questions per day": limit("MAX_DAILY_REQUESTS", 50),
                       "Uploads per day": limit("MAX_DAILY_UPLOADS", 20),
                       "Documents stored": limit("MAX_DOCUMENTS", 20),
                       "File size (MB)": limit("MAX_UPLOAD_SIZE_MB", 10)}}

@app.get("/api/usage/daily")
def usage_daily(user=Depends(current_user), s=Depends(db)):
    today = datetime.now(timezone.utc).date()
    day = func.date(Usage.created_at)
    rows = s.execute(select(day, func.count(), func.sum(Usage.input_tokens + Usage.output_tokens)).where(
        Usage.user_id == user.id, Usage.kind == "chat",
        Usage.created_at >= today - timedelta(days=13)).group_by(day)).all()
    found = {r[0]: r for r in rows}
    days = [today - timedelta(days=n) for n in range(13, -1, -1)]
    return [{"date": d.isoformat(), "requests": found[d][1] if d in found else 0,
             "tokens": int(found[d][2]) if d in found else 0} for d in days]
