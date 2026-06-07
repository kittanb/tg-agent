import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import Message
from anthropic import AsyncAnthropic
from dotenv import load_dotenv

import db
from tools import ALL_TOOLS, run_tool

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("tg-agent")

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
ANTHROPIC_BASE_URL = os.getenv("ANTHROPIC_BASE_URL") or None
MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-4-8")
MAX_HISTORY = int(os.getenv("MAX_HISTORY_MESSAGES", "20"))
SYSTEM_PROMPT = os.getenv(
    "SYSTEM_PROMPT",
    "Ты — полезный ассистент в Telegram. Отвечай кратко и по делу на русском. "
    "Используй веб-поиск, когда нужна свежая или фактическая информация.",
)
STREAMING = os.getenv("STREAMING", "1") not in ("0", "false", "False")
MAX_AGENT_STEPS = 8  # safety cap on tool-use / pause_turn loop iterations
TG_LIMIT = 4000  # safe per-message char limit (Telegram hard limit is 4096)
EDIT_INTERVAL = 1.2  # seconds between streamed message edits

client = AsyncAnthropic(api_key=ANTHROPIC_API_KEY, base_url=ANTHROPIC_BASE_URL)
bot = Bot(token=TELEGRAM_BOT_TOKEN)
dp = Dispatcher()


class TelegramStreamer:
    """Renders streamed text into Telegram, editing one message and rolling
    over to a new message when the 4096-char limit is reached."""

    def __init__(self, message: Message):
        self._chat = message
        self._sent: Message | None = None
        self._text = ""
        self._flushed = ""
        self._last_edit = 0.0

    async def add(self, chunk: str) -> None:
        self._text += chunk
        now = asyncio.get_event_loop().time()
        if now - self._last_edit >= EDIT_INTERVAL:
            await self._flush()

    async def _flush(self) -> None:
        if self._text == self._flushed or not self._text.strip():
            return
        # Roll over to a new message once the current one is full.
        while len(self._text) > TG_LIMIT:
            head, self._text = self._text[:TG_LIMIT], self._text[TG_LIMIT:]
            await self._render(head, final=True)
            self._sent = None
            self._flushed = ""
        await self._render(self._text)
        self._flushed = self._text
        self._last_edit = asyncio.get_event_loop().time()

    async def _render(self, text: str, final: bool = False) -> None:
        try:
            if self._sent is None:
                self._sent = await self._chat.answer(text or "…")
            else:
                await self._sent.edit_text(text)
        except TelegramBadRequest:
            pass  # ignore "message is not modified" and similar
        if final:
            self._flushed = text

    async def finish(self) -> None:
        await self._flush()


async def _one_step(messages: list, streamer: TelegramStreamer):
    """Run a single model call. Try streaming; on a stream that yields no
    message (e.g. a proxy that doesn't speak SSE), fall back to a plain call."""
    if STREAMING:
        try:
            async with client.messages.stream(
                model=MODEL,
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=ALL_TOOLS,
                messages=messages,
            ) as stream:
                async for event in stream:
                    if (
                        event.type == "content_block_delta"
                        and event.delta.type == "text_delta"
                    ):
                        await streamer.add(event.delta.text)
                return await stream.get_final_message()
        except Exception as exc:  # noqa: BLE001
            logger.warning("streaming failed (%s); falling back to non-streaming", exc)

    response = await client.messages.create(
        model=MODEL,
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        tools=ALL_TOOLS,
        messages=messages,
    )
    text = "".join(b.text for b in response.content if b.type == "text")
    if text:
        await streamer.add(text)
    return response


async def run_agent(chat_id: int, streamer: TelegramStreamer) -> None:
    """Run the agent's reply, looping over tool use and server-tool pauses."""
    messages = db.get_history(chat_id, MAX_HISTORY)

    for _ in range(MAX_AGENT_STEPS):
        response = await _one_step(messages, streamer)

        assistant_content = [block.model_dump() for block in response.content]
        db.add_message(chat_id, "assistant", assistant_content)
        messages.append({"role": "assistant", "content": assistant_content})

        if response.stop_reason == "end_turn":
            return

        # Server-side tool (e.g. web search) hit its loop cap — resend to resume.
        if response.stop_reason == "pause_turn":
            continue

        if response.stop_reason == "tool_use":
            tool_results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                logger.info("tool_use: %s(%s)", block.name, block.input)
                result = run_tool(block.name, block.input)
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    }
                )
            db.add_message(chat_id, "user", tool_results)
            messages.append({"role": "user", "content": tool_results})
            continue

        # Unexpected stop reason — stop looping.
        return

    await streamer.add("\n\n(Превышен лимит шагов агента.)")


@dp.message(Command("start"))
async def cmd_start(message: Message) -> None:
    await message.answer(
        "Привет! Я агент на базе Claude с веб-поиском. Просто пиши сообщение.\n"
        "/reset — очистить историю диалога."
    )


@dp.message(Command("reset"))
async def cmd_reset(message: Message) -> None:
    db.clear_history(message.chat.id)
    await message.answer("История диалога очищена.")


@dp.message(F.text)
async def handle_message(message: Message) -> None:
    chat_id = message.chat.id
    db.add_message(chat_id, "user", message.text)

    await bot.send_chat_action(chat_id, "typing")
    streamer = TelegramStreamer(message)
    try:
        await run_agent(chat_id, streamer)
    except Exception as exc:  # noqa: BLE001
        logger.exception("agent error")
        await message.answer(f"Ошибка: {exc}")
        return
    finally:
        await streamer.finish()


async def main() -> None:
    db.init_db()
    logger.info("Bot started with model %s", MODEL)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
