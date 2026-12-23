import os, uuid
from datetime import datetime, timezone
from pgvector.sqlalchemy import Vector
from sqlalchemy import create_engine, text, ForeignKey, Index, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True, pool_size=3, max_overflow=2)
Session = sessionmaker(engine, expire_on_commit=False)

class Base(DeclarativeBase): pass

def pk(): return mapped_column(primary_key=True, default=uuid.uuid4)
def owner(): return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
def now(): return mapped_column(default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    created_at: Mapped[datetime] = now()

class Document(Base):
    __tablename__ = "documents"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = owner()
    filename: Mapped[str]
    size: Mapped[int]
    storage_path: Mapped[str]
    created_at: Mapped[datetime] = now()

class Chunk(Base):
    __tablename__ = "document_chunks"
    id: Mapped[uuid.UUID] = pk()
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = owner()
    chunk_text: Mapped[str] = mapped_column(Text)
    page_number: Mapped[int | None]
    embedding = mapped_column(Vector(768))
    created_at: Mapped[datetime] = now()
    __table_args__ = (Index("ix_chunk_vec", "embedding", postgresql_using="hnsw",
                            postgresql_ops={"embedding": "vector_cosine_ops"}),)

class Message(Base):
    __tablename__ = "messages"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = owner()
    conversation_id: Mapped[uuid.UUID] = mapped_column(index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = now()

class Usage(Base):
    __tablename__ = "usage_logs"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = owner()
    kind: Mapped[str]
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = now()

def init_db():
    with engine.begin() as c:
        c.execute(text("SELECT pg_advisory_xact_lock(727274)"))
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.create_all(c)
