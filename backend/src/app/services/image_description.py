"""Has an image described by the AI model, and never pays twice for the same description.

1. Look for a description that an earlier attempt has saved.
2. Check that the user's daily budget covers the call.
3. Ask the model. The cost guard reserves the highest possible cost first.
4. Save the text at once, before anything else can go wrong.

A crash between 3 and 4 loses the text, although OpenAI may charge it. Nobody can close this
gap completely, because OpenAI and our database cannot share one transaction.
"""

import hashlib
import re
from uuid import UUID

from app.core.logging import get_logger
from app.ingestion.image import CleanImage, UnreadableImageError
from app.llm.base import ChatMessage, ImageInput, LLMResult
from app.llm.prompts import DESCRIBE_IMAGE, get_prompt
from app.services.llm import LLMService
from app.services.media_texts import MediaTexts, TextKey

logger = get_logger(__name__)

OPERATION = "image_description"  # the name in cost reports
# Tells the model that answers questions where the passage comes from.
_LABEL = "This passage describes an image. An AI model wrote it."
_CUT_OFF = "[There is more text, which is missing here.]"
# The form that the prompt asks for. Models like to add ** to such words.
_EXPECTED_START = re.compile(r"[*#\s]*description\b", re.IGNORECASE)
# PostgreSQL cannot store these: the character zero, and halves of characters.
_UNUSABLE = re.compile("[\x00\ud800-\udfff]")


def remove_unusable(text: str) -> str:
    return _UNUSABLE.sub("", text).strip()


def read_description(result: LLMResult) -> str | None:
    """Return the text of the model, or nothing if it has not described anything.

    That is most likely a refusal. It must not be found and cited as if it was a fact.
    """
    text = remove_unusable(result.text)
    if not _EXPECTED_START.match(text):
        logger.warning("nothing_described", finish_reason=result.finish_reason)
        return None
    if result.finish_reason == "length":
        logger.warning("description_cut_off")
        return f"{text}\n{_CUT_OFF}"
    return text


class ImageDescriber:
    def __init__(self, texts: MediaTexts, llm: LLMService) -> None:
        self._texts = texts
        self._llm = llm

    async def describe(self, owner_id: UUID, document_id: UUID, image: CleanImage) -> str:
        """Return the text to search in.

        Raises UnreadableImageError, TooExpensiveError, DailyLimitError or LLMError.
        """
        prompt = get_prompt(DESCRIBE_IMAGE)
        key = TextKey(hashlib.sha256(image.image).hexdigest(), self._llm.model, prompt.label)
        saved = await self._texts.find(owner_id, document_id, key)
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
        text = read_description(result)
        if text is None:
            raise UnreadableImageError("The AI model did not describe this image.")
        content = f"{_LABEL}\n{text}"
        await self._texts.save(document_id, key, content)
        return content
