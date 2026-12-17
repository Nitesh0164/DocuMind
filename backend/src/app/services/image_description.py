"""Has an image described by the AI model, and never pays twice for the same description.

1. Look for a description that an earlier attempt has saved.
2. Check that the user's daily budget covers the call.
3. Ask the model. The cost guard reserves the highest possible cost first.
4. Save the text at once, before anything else can go wrong.

A crash between 3 and 4 loses the text, although OpenAI may charge it. Nobody can close this
gap completely, because OpenAI and our database cannot share one transaction.
"""

import asyncio
import hashlib
import re
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.ingestion.image import CleanImage, UnreadableImageError
from app.llm.base import ChatMessage, ImageInput
from app.llm.prompts import DESCRIBE_IMAGE, get_prompt
from app.repositories.media_text import MediaTextRepository
from app.services.llm import LLMService

logger = get_logger(__name__)

OPERATION = "image_description"  # the name in cost reports
# Tells the model that answers questions where the passage comes from.
_LABEL = "This passage describes an image. An AI model wrote it."
_CUT_OFF = "[The image contains more text, which is missing here.]"
# The form that the prompt asks for. Models like to add ** to such words.
_EXPECTED_START = re.compile(r"[*#\s]*description\b", re.IGNORECASE)
# PostgreSQL cannot store these: the character zero, and halves of characters.
_UNUSABLE = re.compile("[\x00\ud800-\udfff]")


class ImageDescriber:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], llm: LLMService) -> None:
        self._session_factory = session_factory
        self._llm = llm

    async def describe(self, owner_id: UUID, document_id: UUID, image: CleanImage) -> str:
        """Return the text to search in.

        Raises UnreadableImageError, TooExpensiveError, DailyLimitError or LLMError.
        """
        prompt = get_prompt(DESCRIBE_IMAGE)
        input_hash = hashlib.sha256(image.image).hexdigest()
        async with self._session_factory() as session:
            saved = await MediaTextRepository(session).find(
                owner_id,
                document_id,
                input_hash=input_hash,
                model=self._llm.model,
                prompt=prompt.label,
            )
        if saved is not None:
            logger.info("image_description_reused")
            return saved

        messages = [
            ChatMessage("system", prompt.render()),
            ChatMessage("user", "", (ImageInput(image.image, image.width, image.height),)),
        ]
        await self._llm.check_budget(owner_id, messages)
        result = await self._llm.complete(
            messages, operation=OPERATION, user_id=owner_id, prompt=prompt
        )
        text = _UNUSABLE.sub("", result.text).strip()
        if not _EXPECTED_START.match(text):
            # Most likely a refusal. It must not be found and cited as if it was a fact.
            logger.warning("image_not_described", finish_reason=result.finish_reason)
            raise UnreadableImageError("The AI model did not describe this image.")
        if result.finish_reason == "length":
            logger.warning("image_description_cut_off")
            text = f"{text}\n{_CUT_OFF}"
        content = f"{_LABEL}\n{text}"
        # shield: the text is paid for, so it is saved even if the worker is told to stop.
        await asyncio.shield(
            self._save(document_id, input_hash=input_hash, prompt=prompt.label, content=content)
        )
        return content

    async def _save(self, document_id: UUID, *, input_hash: str, prompt: str, content: str) -> None:
        async with self._session_factory() as session:
            await MediaTextRepository(session).add(
                document_id,
                input_hash=input_hash,
                model=self._llm.model,
                prompt=prompt,
                content=content,
            )
            await session.commit()
