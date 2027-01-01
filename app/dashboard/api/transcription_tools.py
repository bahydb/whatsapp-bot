"""The buttons on the voice page: test the Gemini key, recent results, reset the word list."""

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.auth import require_auth
from app.database import DEFAULT_HIJAZI_STARTER_VOCAB, set_setting
from app.features.transcription.gemini import test_gemini_connection
from app.features.transcription.history import get_transcription_history

router = APIRouter(prefix="/api/settings", tags=["transcription"], dependencies=[Depends(require_auth)])


class KeyTest(BaseModel):
    api_key: Optional[str] = None
    model_id: Optional[str] = None


@router.post("/test-gemini")
async def test_gemini(test: Optional[KeyTest] = None):
    test = test or KeyTest()
    success, message = await test_gemini_connection(api_key=test.api_key, test_model_id=test.model_id)
    return {"success": success, "message": message}


@router.get("/transcription/history")
def get_history():
    return {"history": get_transcription_history()}


@router.post("/transcription/reset-vocab")
def reset_word_list():
    set_setting("transcribe_dialect_vocab", DEFAULT_HIJAZI_STARTER_VOCAB)
    return {
        "message": "تم إعادة ضبط قائمة الكلمات الحجازية والسعودية إلى القائمة الأساسية بنجاح.",
        "transcribe_dialect_vocab": DEFAULT_HIJAZI_STARTER_VOCAB,
    }
