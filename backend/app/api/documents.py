from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import DocKind, Document
from ..schemas import DocumentOut
from ..services import cv, llm, policy, storage

router = APIRouter(prefix="/api/documents", tags=["documents"])

MAX_BYTES = 10 * 1024 * 1024
ALLOWED = {".pdf", ".docx", ".txt", ".md"}


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)):
    return db.scalars(select(Document).order_by(Document.created_at.desc())).all()


@router.post("", response_model=DocumentOut)
async def upload(file: UploadFile = File(...), kind: DocKind = Form(DocKind.MASTER_CV),
                 language: str = Form("en"), db: Session = Depends(get_db)):
    name = file.filename or "upload"
    if not any(name.lower().endswith(e) for e in ALLOWED):
        raise HTTPException(400, f"allowed types: {', '.join(sorted(ALLOWED))}")
    if language not in ("en", "es"):
        raise HTTPException(400, "language must be en or es")
    content = await file.read()
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "file too large (10 MB max)")
    is_master = kind == DocKind.MASTER_CV
    path, sha = storage.save(content, name, read_only=is_master)
    if dup := db.scalar(select(Document).where(Document.sha256 == sha, Document.kind == kind)):
        return dup
    try:
        text = cv.extract_text(content, name)
    except Exception as e:  # unreadable file still stored; text extraction reported in meta
        text, meta = None, {"extract_error": str(e)}
    else:
        meta = {"chars": len(text)}
    doc = Document(kind=kind, language=language, filename=name, path=path, sha256=sha,
                   mime=file.content_type, size=len(content), is_master=is_master,
                   extracted_text=text, meta=meta)
    db.add(doc)
    policy.log(db, "documents", "upload", f"documento subido: {name}", data={"sha256": sha})
    db.commit()
    return doc


@router.get("/{doc_id}/file")
def download(doc_id: int, db: Session = Depends(get_db)):
    doc = db.get(Document, doc_id) or _404()
    return FileResponse(doc.path, filename=doc.filename, media_type=doc.mime)


@router.get("/{doc_id}/text")
def text(doc_id: int, db: Session = Depends(get_db)):
    doc = db.get(Document, doc_id) or _404()
    return {"text": doc.extracted_text}


@router.post("/{doc_id}/parse-cv")
def parse_cv(doc_id: int, db: Session = Depends(get_db)):
    """Claude parse of a CV -> proposal for review + grounding warnings. Writes nothing to the profile."""
    doc = db.get(Document, doc_id) or _404()
    if not doc.extracted_text:
        raise HTTPException(400, "no extractable text in this document")
    try:
        parsed = cv.parse(doc.extracted_text)
    except llm.LLMUnavailable as e:
        raise HTTPException(503, str(e))
    doc.meta = {**doc.meta, "parsed": True}
    policy.log(db, "documents", "parse_cv", f"CV leído: {doc.filename}")
    db.commit()
    return {"parsed": parsed.model_dump(), "not_found_in_text": cv.grounding(parsed, doc.extracted_text),
            "ignored_lines": llm.sanitize(doc.extracted_text)[1]}


def _404():
    raise HTTPException(404, "not found")
